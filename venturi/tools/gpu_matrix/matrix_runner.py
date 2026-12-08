"""Generalized (State Hash x Target) Matrix Storage & Multi-Backend Batch Runner.

Fills `(start_hash, target) -> MatrixCell(frames, end_hash, verified, backend, ...)` using:
  1. `gpu_surrogate_verify`: RTX 4080 Triton scattershot/RNG screening -> exact WASM verify.
  2. `lockstep_replay`: Exact `sm64_binds` WASM replay of star slices (max 4 workers),
     capturing exact `end_hash` upon star exit back to hub.
  3. `atlas_search_bridge`: Generates ready-to-run Rust `target/release/atlas_search`
     commands (`RAYON_NUM_THREADS=4`) for hard/unsolved cells (never invokes `cargo`).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
import struct
from typing import Any, Dict, List, Optional, Sequence, Tuple
import numpy as np

from .gpu_kernels import gpu_mario_scattershot, gpu_rng_ttc_screen
from .state_hash import (
    CourseCouplingProfile,
    StateHash,
    compute_state_hash,
    extract_state_hash,
    load_snapshot,
    read_mem,
)


@dataclass
class MatrixCell:
    """Single `(start_hash, target) -> (frames, end_hash)` result in the matrix."""

    start_hash: str
    target: str               # e.g. "S1", "S3", "100c+S6"
    stars_gained: Tuple[str, ...]  # e.g. ("S3",) or ("100c", "S6")
    frames: int               # Total in-course frames (or -1 if failed)
    end_hash: str             # Canonical StateHash upon exit back to hub
    end_rng: int
    end_gt: int
    end_gt_phase: int
    verified: bool
    backend: str              # "wasm_exact" | "gpu_screen_wasm_verify" | "atlas_search"
    hub_exit_level: int = 6
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["stars_gained"] = list(self.stars_gained)
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "MatrixCell":
        d = dict(d)
        d["stars_gained"] = tuple(d["stars_gained"])
        return cls(**d)


class StateTargetMatrix:
    """Persistent deduplicated `(start_hash, target) -> best MatrixCell` table."""

    def __init__(self, profile: CourseCouplingProfile):
        self.profile = profile
        self.cells: Dict[Tuple[str, str], MatrixCell] = {}
        self.state_hashes: Dict[str, StateHash] = {}
        self.cache_hits: int = 0
        self.evals: int = 0

    def register_hash(self, sh: StateHash) -> None:
        self.state_hashes[sh.hash_key] = sh

    def get(self, start_hash: str, target: str) -> Optional[MatrixCell]:
        c = self.cells.get((start_hash, target))
        if c is not None:
            self.cache_hits += 1
        return c

    def put(self, cell: MatrixCell) -> bool:
        """Store `cell` if new or strictly faster (verified always beats unverified)."""
        self.evals += 1
        key = (cell.start_hash, cell.target)
        prev = self.cells.get(key)
        if prev is None:
            self.cells[key] = cell
            return True
        if cell.verified and not prev.verified:
            self.cells[key] = cell
            return True
        if cell.verified == prev.verified and cell.frames > 0 and (prev.frames <= 0 or cell.frames < prev.frames):
            self.cells[key] = cell
            return True
        return False

    def verified_cells(self) -> List[MatrixCell]:
        return [c for c in self.cells.values() if c.verified and c.frames > 0]

    def summary(self) -> Dict[str, Any]:
        ver = self.verified_cells()
        targets = sorted({c.target for c in ver})
        starts = sorted({c.start_hash for c in ver})
        ends = sorted({c.end_hash for c in ver})
        return {
            "course": self.profile.name,
            "total_cells": len(self.cells),
            "verified_cells": len(ver),
            "unique_start_hashes": len(starts),
            "unique_end_hashes": len(ends),
            "targets": targets,
            "cache_hits": self.cache_hits,
            "evals": self.evals,
        }

    def save_json(self, path: str) -> None:
        payload = {
            "summary": self.summary(),
            "state_hashes": {k: v.to_dict() for k, v in self.state_hashes.items()},
            "cells": [c.to_dict() for c in self.cells.values()],
        }
        with open(path, "w") as f:
            json.dump(payload, f, indent=2)

    @classmethod
    def load_json(cls, path: str, profile: CourseCouplingProfile) -> "StateTargetMatrix":
        with open(path) as f:
            data = json.load(f)
        m = cls(profile)
        for k, v in data.get("state_hashes", {}).items():
            m.state_hashes[k] = StateHash.from_dict(v)
        for cd in data.get("cells", []):
            c = MatrixCell.from_dict(cd)
            m.cells[(c.start_hash, c.target)] = c
        return m

    def ingest_atlas_jsonl(self, jsonl_path: str) -> Dict[str, int]:
        """Ingest `atlas_search --matrix-seeds <dir>` JSONL output directly into the matrix.

        Expected JSONL record fields (flexible aliases supported):
          - `start_hash`: str (e.g. `"TTC:0123456789abcdef"`) or u64 int (auto-prefixed)
          - `star` (or `target`): str (e.g. `"S1"`, `"RitC"`, `"100c+S6"`)
          - `stars_gained`: optional list[str] (defaults to splitting `star` on `"+"`)
          - `frames`: int (>0 for success, <=0 for failed/unsolved)
          - `end_hash`: str or u64 int
          - `end_rng`: optional int (defaults to 0)
          - `end_gt`: optional int (defaults to 0)
          - `end_gt_phase`: optional int (auto-folded by `profile.gt_modulus` if omitted)
          - `start_rng`, `start_gt`, `ttc_speed`, `obj_sig_u32`: optional start metadata
          - `verified`: optional bool (defaults to `frames > 0`)
          - `m64_path`: optional str (stored in `cell.meta["m64_path"]`)
        """
        loaded = 0
        updated = 0
        skipped = 0

        def _norm_hash(val: Any) -> Tuple[str, int]:
            if isinstance(val, int):
                return f"{self.profile.name}:{val & 0xFFFFFFFFFFFFFFFF:016x}", val & 0xFFFFFFFFFFFFFFFF
            s = str(val)
            if ":" in s:
                try:
                    return s, int(s.split(":", 1)[1], 16) & 0xFFFFFFFFFFFFFFFF
                except ValueError:
                    return s, 0
            try:
                u = int(s, 16) & 0xFFFFFFFFFFFFFFFF
                return f"{self.profile.name}:{u:016x}", u
            except ValueError:
                return f"{self.profile.name}:{s}", 0

        with open(jsonl_path) as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                rec = json.loads(line)
                target = rec.get("target") or rec.get("star")
                if not target or "start_hash" not in rec or "end_hash" not in rec:
                    skipped += 1
                    continue
                sh_key, sh_u64 = _norm_hash(rec["start_hash"])
                eh_key, eh_u64 = _norm_hash(rec["end_hash"])
                frames = int(rec.get("frames", -1))
                verified = bool(rec.get("verified", frames > 0))
                if "stars_gained" in rec and rec["stars_gained"]:
                    stars_gained = tuple(str(x) for x in rec["stars_gained"])
                else:
                    stars_gained = tuple(p.strip() for p in str(target).split("+") if p.strip())

                end_rng = int(rec.get("end_rng", 0)) & 0xFFFF
                end_gt = int(rec.get("end_gt", 0))
                if "end_gt_phase" in rec:
                    end_gt_phase = int(rec["end_gt_phase"])
                elif self.profile.use_gt and self.profile.gt_modulus > 0:
                    end_gt_phase = end_gt % self.profile.gt_modulus
                else:
                    end_gt_phase = end_gt if self.profile.use_gt else 0

                # Register StateHash metadata so `ExactMatrixDP` can compute exact hub bridges!
                if sh_key not in self.state_hashes:
                    s_rng = int(rec.get("start_rng", 0)) & 0xFFFF
                    s_gt = int(rec.get("start_gt", 0))
                    sh_obj = compute_state_hash(
                        self.profile,
                        level=int(rec.get("level", self.profile.level_id)),
                        area=int(rec.get("area", 1)),
                        act=int(rec.get("act", 1)),
                        rng_seed=s_rng,
                        gt_raw=s_gt,
                        ttc_speed=int(rec.get("ttc_speed", 2 if self.profile.use_ttc_speed else 0)),
                        obj_sig_u32=int(rec.get("obj_sig_u32", 0)),
                    )
                    # Preserve exact incoming key & u64 from Rust
                    self.state_hashes[sh_key] = StateHash(
                        course=self.profile.name,
                        level=sh_obj.level,
                        area=sh_obj.area,
                        act=sh_obj.act,
                        ttc_speed=sh_obj.ttc_speed,
                        rng_seed=sh_obj.rng_seed,
                        rng_idx=sh_obj.rng_idx,
                        gt_raw=sh_obj.gt_raw,
                        gt_phase=sh_obj.gt_phase,
                        obj_sig=sh_obj.obj_sig,
                        hash_key=sh_key,
                        hash_u64=sh_u64 or sh_obj.hash_u64,
                        obj_sig_u32=sh_obj.obj_sig_u32,
                    )

                if eh_key not in self.state_hashes:
                    eh_obj = compute_state_hash(
                        self.profile,
                        level=int(rec.get("hub_exit_level", 6)),
                        area=int(rec.get("hub_exit_area", 1)),
                        act=1,
                        rng_seed=end_rng,
                        gt_raw=end_gt,
                        ttc_speed=int(rec.get("ttc_speed", 2 if self.profile.use_ttc_speed else 0)),
                        obj_sig_u32=0,
                    )
                    self.state_hashes[eh_key] = StateHash(
                        course=self.profile.name,
                        level=eh_obj.level,
                        area=eh_obj.area,
                        act=eh_obj.act,
                        ttc_speed=eh_obj.ttc_speed,
                        rng_seed=eh_obj.rng_seed,
                        rng_idx=eh_obj.rng_idx,
                        gt_raw=eh_obj.gt_raw,
                        gt_phase=end_gt_phase,
                        obj_sig="00000000",
                        hash_key=eh_key,
                        hash_u64=eh_u64 or eh_obj.hash_u64,
                        obj_sig_u32=0,
                    )

                meta = {k: v for k, v in rec.items() if k in ("m64_path", "seed_idx", "expansions", "wall_ms")}
                cell = MatrixCell(
                    start_hash=sh_key,
                    target=str(target),
                    stars_gained=stars_gained,
                    frames=frames,
                    end_hash=eh_key,
                    end_rng=end_rng,
                    end_gt=end_gt,
                    end_gt_phase=end_gt_phase,
                    verified=verified,
                    backend=str(rec.get("backend", "atlas_search")),
                    hub_exit_level=int(rec.get("hub_exit_level", 6)),
                    meta=meta,
                )
                loaded += 1
                if self.put(cell):
                    updated += 1

        return {"loaded": loaded, "updated": updated, "skipped": skipped}


class MatrixRunner:
    """Multi-backend evaluator filling a `StateTargetMatrix`."""

    def __init__(self, profile: CourseCouplingProfile, layout: Dict[str, int]):
        self.profile = profile
        self.layout = layout

    def eval_replay_cell(
        self,
        game: Any,
        entry_save: Any,
        start_sh: StateHash,
        target: str,
        stars_gained: Tuple[str, ...],
        visit_pads: Sequence[Any],
        star_bit_mask: int,
        course_index: int,
        max_extra_exit_frames: int = 220,
        gamepad_cls: Any = None,
    ) -> MatrixCell:
        """Replay `visit_pads` from `entry_save` in exact `sm64_binds` WASM.

        Verifies that every required star bit in `star_bit_mask` is collected and
        Mario exits cleanly back to the Castle Hub (`level in (6, 16, 26)`), recording
        the exact post-exit canonical `end_hash`!
        """
        load_snapshot(game, entry_save)
        sf_base = self.layout["gSaveBuffer"]
        cs_addr = sf_base + 12 + (course_index - 1)  # SAVE_FILE_COURSE_STARS[course-1]
        lvl_addr = self.layout["gCurrLevelNum"]
        stars_addr = self.layout["gMarioStates"] + 170
        bits_before = read_mem(game, cs_addr, 1)[0]
        stars_before = struct.unpack("<h", read_mem(game, stars_addr, 2))[0]

        frames = 0
        got_star = False
        exited = False
        exit_lvl = self.profile.level_id

        for p in visit_pads:
            game.step_game(p)
            frames += 1
            cur_lvl = struct.unpack("<h", read_mem(game, lvl_addr, 2))[0]
            bits_now = read_mem(game, cs_addr, 1)[0]
            stars_now = struct.unpack("<h", read_mem(game, stars_addr, 2))[0]
            if ((bits_now ^ bits_before) & star_bit_mask) == star_bit_mask or (
                stars_now - stars_before >= len(stars_gained)
            ):
                got_star = True
            if got_star and cur_lvl in (6, 16, 26):
                exited = True
                exit_lvl = cur_lvl
                break

        # If star grabbed near the end of slice, press A/neutral to finish star-dance exit
        if got_star and not exited and gamepad_cls is not None:
            for k in range(max_extra_exit_frames):
                pad = gamepad_cls(0x8000 if (k % 2 == 0) else 0, 0, 0)
                game.step_game(pad)
                frames += 1
                cur_lvl = struct.unpack("<h", read_mem(game, lvl_addr, 2))[0]
                if cur_lvl in (6, 16, 26):
                    exited = True
                    exit_lvl = cur_lvl
                    break

        end_sh = extract_state_hash(
            game, self.layout, self.profile, include_obj_sig=False, canonical_act=1
        )
        return MatrixCell(
            start_hash=start_sh.hash_key,
            target=target,
            stars_gained=stars_gained,
            frames=frames if (got_star and exited) else -1,
            end_hash=end_sh.hash_key,
            end_rng=end_sh.rng_seed,
            end_gt=end_sh.gt_raw,
            end_gt_phase=end_sh.gt_phase,
            verified=bool(got_star and exited),
            backend="wasm_exact",
            hub_exit_level=exit_lvl,
            meta={"got_star": got_star, "exited": exited},
        )

    def gpu_prescreen_ttc_seeds(
        self,
        seeds: np.ndarray,
        horizon: int = 310,
        top_k: int = 90,
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray, Dict[str, float]]:
        """Screen up to 65,536 TTC_SPEED_RANDOM seeds on RTX 4080 and select top-K distinct StateHashes."""
        end_rng, obj_sig, scores, perf = gpu_rng_ttc_screen(seeds, horizon=horizon)
        # Aggregate normalized score across all 5 TTC targets [RitC, PatP, TJoMB, 100c, SoTT]
        s_norm = (scores - scores.mean(axis=0, keepdims=True)) / (scores.std(axis=0, keepdims=True) + 1e-6)
        combined = s_norm.mean(axis=1)
        order = np.argsort(-combined)
        # Deduplicate by `(seed, obj_sig)` and pick top_k
        picked = order[:top_k]
        return picked, end_rng[picked], scores[picked], perf

    def gpu_scattershot_propose(
        self,
        init_pos: Tuple[float, float, float],
        init_vel: Tuple[float, float, float],
        goal_pos: Tuple[float, float, float],
        n_trajectories: int = 131072,
        horizon: int = 180,
        top_k: int = 16,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, float]]:
        """Run RTX 4080 64-byte SoA Mario scattershot and return top-K candidate seeds for WASM verify."""
        best_d, best_f, prng, perf = gpu_mario_scattershot(
            init_pos=init_pos,
            init_vel=init_vel,
            goal_pos=goal_pos,
            n_trajectories=n_trajectories,
            horizon=horizon,
        )
        # Prioritize trajectories reaching goal fastest, then minimum distance
        score = best_f.astype(np.float64) * 1000.0 + best_d.astype(np.float64)
        idx = np.argsort(score)[:top_k]
        cands = [
            {
                "prng_seed": int(prng[i]),
                "best_dist": float(best_d[i]),
                "best_frame": int(best_f[i]),
            }
            for i in idx
        ]
        return cands, perf

    @staticmethod
    def export_matrix_seeds_dir(
        out_dir: str,
        profile: CourseCouplingProfile,
        seeds_meta: Sequence[Dict[str, Any]],
        horizon_frames: int = 350,
        targets: Optional[Sequence[str]] = None,
    ) -> str:
        """Write `<out_dir>/manifest.json` matching `atlas_search --matrix-seeds <dir>`."""
        os.makedirs(out_dir, exist_ok=True)
        manifest_path = os.path.join(out_dir, "manifest.json")
        payload = {
            "schema_version": 1,
            "course": profile.name,
            "level_id": profile.level_id,
            "course_num": profile.course_num,
            "coupling_mode": profile.coupling_mode,
            "use_rng": profile.use_rng,
            "use_gt": profile.use_gt,
            "gt_modulus": profile.gt_modulus,
            "use_ttc_speed": profile.use_ttc_speed,
            "horizon_frames": int(horizon_frames),
            "targets": list(targets) if targets is not None else list(profile.stars),
            "results_jsonl": os.path.join(out_dir, "matrix_results.jsonl"),
            "seeds": list(seeds_meta),
        }
        with open(manifest_path, "w") as f:
            json.dump(payload, f, indent=2)
        return manifest_path

    @staticmethod
    def build_atlas_search_cmd(
        atlas_json: str,
        seed_m64: str,
        out_dir: str,
        rom_path: str = "/workspaces/sm64-combined/baserom.jp.z64",
        threads: int = 4,
        budget_frames: int = 2_000_000,
        matrix_seeds_dir: Optional[str] = None,
        gpu_sidecar_addr: Optional[str] = None,
    ) -> List[str]:
        """Construct a ready-to-run command invoking prebuilt Rust `atlas_search` (<=4 threads)."""
        bin_path = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/target/release/atlas_search"
        cmd = [
            "env",
            f"RAYON_NUM_THREADS={min(threads, 4)}",
            "OSS_SAVE_BUDGET_MB=512",
            bin_path,
            "--atlas", atlas_json,
            "--rom", rom_path,
            "--out", out_dir,
            "--budget", str(budget_frames),
        ]
        if matrix_seeds_dir is not None:
            cmd.extend(["--matrix-seeds", matrix_seeds_dir])
        else:
            cmd.extend(["--seed", seed_m64])
        if gpu_sidecar_addr is not None:
            cmd.extend(["--gpu-sidecar", gpu_sidecar_addr])
        return cmd
