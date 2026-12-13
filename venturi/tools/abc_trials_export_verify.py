#!/usr/bin/env python3
"""Export and dual-verify the deepest 0xA ABC Trials cell from an atlas_search run.

Reads an ``atlas_search`` archive (``cells.jsonl`` + ``tree.bin`` + optional
``objectives.json`` / ``schema.json``), ranks candidates using the 64 spatial
milestones in ``engine/atlases/abc_trials_0xa.json``, replays top candidates on
``sm64_headless_abc_trials.wasm`` to measure exact float32 progress and enforce
0 A-presses, writes a canonical power-on single-controller M64 v3 movie, and
dual-verifies bit-for-bit parity on BOTH WASM and real ``abc_trials.z64`` via
``libmupen64plus`` (fresh blank EEPROM, zero RAM edits).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shlex
import struct
import sys
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from abc_trials_verify import ATLAS as DEFAULT_ATLAS
from abc_trials_verify import first_crossings, records, replay, samples, summarize

DEFAULT_RSP = Path("/usr/lib/x86_64-linux-gnu/mupen64plus/mupen64plus-rsp-hle.so")
ABC_ROM_NAME = b"SM64 THE ABC TRIALS".ljust(32, b"\0")
# Raw big-endian CRC1 bytes FD 4F 4F B8 stored as little-endian u32 at M64+0xE4.
ABC_ROM_CRC1_LE = 0xB84F4FFD
ABC_ROM_COUNTRY = 0x0045
ACT_FLAG_AIR = 0x00000800
ACT_LEDGE_LOCKED = frozenset({0x0800034B, 0x0000054C, 0x0000054D, 0x0000054E, 0x0000054F})
ASCENT_LENS_RE = re.compile(r"^Ascent(\d+)$")

# Exact first-crossing Mupen64Plus polls from Jongyon's 0xA reference trace
# (verified against jongyon_trace.bin and docs/ASTRA_ABC_TRIALS_PORT.md).
# Poll 0 = neutral boot; poll 1 = input 0; poll (frame + 1) observes frame inputs.
JONGYON_MILESTONE_POLLS: dict[int, int] = {
    1: 22,
    2: 143,
    3: 188,
    4: 267,
    5: 464,
    6: 788,
    7: 893,
    8: 2617,
    9: 2665,
    10: 2879,
    11: 3200,
    12: 3449,
    13: 3498,
    14: 3895,
    15: 4483,
    16: 5366,
    17: 5768,
    18: 6588,
    19: 6786,
    20: 7608,
    21: 8450,
    22: 8675,
    23: 8805,
    24: 9545,
    25: 9672,
    26: 9761,
    27: 9841,
    28: 9962,
    29: 10044,
    30: 10178,
    31: 10232,
    32: 10333,
    33: 10455,
    34: 10501,
    35: 10565,
    36: 10602,
    37: 11224,
    38: 11437,
    39: 11877,
    40: 12916,
    41: 13156,
    42: 13321,
    43: 13377,
    44: 13543,
    45: 13773,
    46: 15736,
    47: 16746,
    48: 17057,
    49: 17867,
    50: 17958,
    51: 19941,
    52: 21407,
    53: 22767,
    54: 23491,
    55: 23551,
    56: 24747,
    57: 25126,
    58: 30783,
    59: 31114,
    60: 31948,
    61: 35608,
    62: 51204,
    63: 54189,
    64: 54512,
}


def s10(val: int) -> int:
    """Sign-extend a 10-bit integer (matching scattershot::objectives::util::unpack_pos)."""
    v = val & 0x3FF
    return v - 1024 if v >= 512 else v


def unpack_pos(packed: int) -> tuple[int, int, int]:
    """Unpack a packed `(qx << 20) | (qy << 10) | qz` position key."""
    return (s10(packed >> 20), s10(packed >> 10), s10(packed))


def resolve_run_dir(path: Path) -> Path:
    """Accept either an archive ``run/`` directory or its parent ``--out`` directory."""
    if (path / "cells.jsonl").is_file() and (path / "tree.bin").is_file():
        return path
    nested = path / "run"
    if (nested / "cells.jsonl").is_file() and (nested / "tree.bin").is_file():
        return nested
    raise FileNotFoundError(
        f"Expected cells.jsonl and tree.bin in {path} or {nested}"
    )


def load_atlas_milestones(atlas_path: Path = DEFAULT_ATLAS) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Return sorted milestone steps (1..64) and Trials grid parameters from the atlas JSON."""
    doc = json.loads(atlas_path.read_text())
    atlas = doc["atlas"]
    stage = next(c for c in atlas["children"] if c.get("kind") == "Stage" and c.get("name") == "Trials")
    params = stage["params"]
    steps = sorted(params["progress"]["steps"], key=lambda s: s["bonus"])
    grid = {
        "grid_log2": int(params.get("grid_log2", 8)),
        "y_grid_log2": int(params.get("y_grid_log2", params.get("grid_log2", 8))),
    }
    return steps, grid


def count_a_presses(raw_inputs: bytes) -> tuple[int, list[int]]:
    """Return ``(count, sample_indices)`` of inputs holding A (bit 0x80 of byte 0)."""
    if len(raw_inputs) % 4 != 0:
        raise ValueError(f"Input payload length {len(raw_inputs)} is not a multiple of 4")
    hits = [i for i, b0 in enumerate(raw_inputs[0::4]) if b0 & 0x80]
    return len(hits), hits


def build_abc_m64(
    raw_inputs: bytes,
    *,
    rom_crc_le: int = ABC_ROM_CRC1_LE,
    rom_name: bytes = ABC_ROM_NAME,
    country: int = ABC_ROM_COUNTRY,
    strict_0xa: bool = True,
) -> bytes:
    """Build a canonical power-on single-controller M64 v3 file for ABC Trials."""
    if not raw_inputs or len(raw_inputs) % 4 != 0:
        raise ValueError("raw_inputs must be non-empty and 4-byte aligned")
    if strict_0xa:
        a_count, hits = count_a_presses(raw_inputs)
        if a_count:
            raise ValueError(f"A button held on {a_count} input(s), first at input {hits[0]}")
    n_inputs = len(raw_inputs) // 4
    hdr = bytearray(1024)
    hdr[0:4] = b"M64\x1a"
    struct.pack_into("<I", hdr, 0x04, 3)
    struct.pack_into("<I", hdr, 0x0C, n_inputs * 2)
    hdr[0x15] = 1
    struct.pack_into("<I", hdr, 0x18, n_inputs)
    struct.pack_into("<H", hdr, 0x1C, 2)
    struct.pack_into("<I", hdr, 0x20, 1)
    hdr[0xC4:0xE4] = rom_name[:32].ljust(32, b"\0")
    struct.pack_into("<I", hdr, 0xE4, rom_crc_le)
    struct.pack_into("<H", hdr, 0xE8, country)
    movie = bytes(hdr) + raw_inputs
    # Round-trip check through abc_trials_verify.samples when strict_0xa is enabled.
    if strict_0xa:
        verified_count = samples(movie)
        if verified_count != n_inputs:
            raise ValueError(f"M64 header mismatch: wrote {n_inputs}, parsed {verified_count}")
    return movie


class TreeBin:
    """Read-only random-access reader for Venturi ``tree.bin`` input trees."""

    def __init__(self, data: bytes):
        if len(data) < 4:
            raise ValueError("tree.bin too short")
        self.data = data
        (self.count,) = struct.unpack_from("<I", data, 0)
        offs: list[int] = []
        pos = 4
        for idx in range(self.count):
            if pos + 8 > len(data):
                raise ValueError(f"Truncated tree.bin header at node {idx}")
            offs.append(pos)
            _, ln = struct.unpack_from("<iI", data, pos)
            end = pos + 8 + 4 * ln
            if end > len(data):
                raise ValueError(f"Truncated tree.bin payload at node {idx}")
            pos = end
        self.offs = offs

    @classmethod
    def from_file(cls, path: Path) -> "TreeBin":
        return cls(path.read_bytes())

    def lineage(self, node: int) -> bytes:
        """Reconstruct raw 4-byte M64 input frames from root to ``node``."""
        if not (0 <= node < self.count):
            raise ValueError(f"node {node} out of range [0, {self.count})")
        parts: list[bytes] = []
        seen: set[int] = set()
        cur = node
        while cur >= 0:
            if cur in seen:
                raise ValueError(f"Cycle detected in tree.bin at node {cur}")
            if cur >= self.count:
                raise ValueError(f"Invalid parent node {cur} in tree.bin")
            seen.add(cur)
            off = self.offs[cur]
            parent, ln = struct.unpack_from("<iI", self.data, off)
            parts.append(self.data[off + 8 : off + 8 + 4 * ln])
            cur = parent
        return b"".join(reversed(parts))


def _estimate_milestone_from_bounds(
    level: int, area: int, x_hi: float, y_hi: float, steps: list[dict[str, Any]]
) -> int:
    if level == 25:
        return 65
    if (level, area) != (9, 1):
        return 0
    best = 0
    for step in steps:
        if y_hi >= step["min_y"] and x_hi >= step.get("min_x", float("-inf")):
            best = max(best, int(step["bonus"]))
    return best


def scan_archive(
    run_dir: Path,
    steps: list[dict[str, Any]],
    default_grid: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Scan ``cells.jsonl`` and return parsed cell summaries + archive telemetry."""
    run_dir = resolve_run_dir(run_dir)
    oid_name: dict[int, str] = {}
    trials_oid = 2
    grid_log2 = (default_grid or {}).get("grid_log2", 8)
    y_grid_log2 = (default_grid or {}).get("y_grid_log2", 7)

    schema_path = run_dir / "schema.json"
    if schema_path.is_file():
        try:
            schema = json.loads(schema_path.read_text())
            stage = next(
                (
                    c
                    for c in schema.get("atlas", {}).get("children", [])
                    if c.get("kind") == "Stage" and c.get("name") == "Trials"
                ),
                None,
            )
            if stage:
                p = stage.get("params", {})
                grid_log2 = int(p.get("grid_log2", grid_log2))
                y_grid_log2 = int(p.get("y_grid_log2", grid_log2))
        except (json.JSONDecodeError, KeyError, TypeError):
            pass

    objs_path = run_dir / "objectives.json"
    if objs_path.is_file():
        objs = json.loads(objs_path.read_text())
        for obj in objs:
            oid = int(obj["id"])
            oid_name[oid] = str(obj.get("name", f"oid_{oid}"))
            if obj.get("kind") == "Stage" and obj.get("name") == "Trials":
                trials_oid = oid

    xz_step = 1 << grid_log2
    y_step = 1 << y_grid_log2

    cells: list[dict[str, Any]] = []
    levels_seen: set[int] = set()
    ascent_lens_stats: dict[int, dict[str, Any]] = {}
    max_qy: int | None = None

    with (run_dir / "cells.jsonl").open("r", encoding="utf-8") as fp:
        for idx, line in enumerate(fp):
            line = line.strip()
            if not line:
                continue
            raw = json.loads(line)
            lv_ar = 0
            keys = 0
            stars = 0
            pos_q: tuple[int, int, int] | None = None
            lenses: set[str] = set()
            max_ascent_lens = 0

            for entry in raw.get("key", []):
                oid, fld, val = int(entry[0]), int(entry[1]), int(entry[2])
                name = oid_name.get(oid)
                if name and name not in ("ABCTrials", "Boot", "Trials"):
                    lenses.add(name)
                    m = ASCENT_LENS_RE.match(name)
                    if m:
                        max_ascent_lens = max(max_ascent_lens, int(m.group(1)))
                if oid == 0:
                    if fld == 0:
                        lv_ar = val
                    elif fld == 1:
                        keys = val
                    elif fld == 2:
                        stars = val
                elif oid == trials_oid and fld == 0:
                    pos_q = unpack_pos(val)

            level = lv_ar >> 8
            area = lv_ar & 0xFF
            levels_seen.add(level)
            frames = int(raw.get("frames", 0))

            if pos_q is not None:
                qx, qy, qz = pos_q
                if max_qy is None or qy > max_qy:
                    max_qy = qy
                x_hi = (qx + 1) * xz_step
                y_hi = (qy + 1) * y_step
                est_ms = _estimate_milestone_from_bounds(level, area, x_hi, y_hi, steps)
            else:
                est_ms = 65 if level == 25 else 0

            cell_rec = {
                "cell": idx,
                "id": int(raw.get("id", idx)),
                "node": int(raw.get("node", -1)),
                "frames": frames,
                "level": level,
                "area": area,
                "stars": stars,
                "keys": keys,
                "busy": bool(raw.get("busy", False)),
                "pos_q": pos_q,
                "est_milestone": est_ms,
                "max_ascent_lens": max_ascent_lens,
                "lenses": sorted(lenses),
            }
            cells.append(cell_rec)

            if max_ascent_lens > 0:
                st = ascent_lens_stats.setdefault(
                    max_ascent_lens,
                    {"count": 0, "min_frames": frames, "max_qy": pos_q[1] if pos_q else None},
                )
                st["count"] += 1
                if frames < st["min_frames"]:
                    st["min_frames"] = frames
                if pos_q is not None and (st["max_qy"] is None or pos_q[1] > st["max_qy"]):
                    st["max_qy"] = pos_q[1]

    return {
        "run_dir": str(run_dir),
        "total_cells": len(cells),
        "trials_oid": trials_oid,
        "grid_log2": grid_log2,
        "y_grid_log2": y_grid_log2,
        "xz_step": xz_step,
        "y_step": y_step,
        "levels_seen": sorted(levels_seen),
        "max_qy": max_qy,
        "max_y_bin_upper": ((max_qy + 1) * y_step) if max_qy is not None else None,
        "ascent_lens_stats": ascent_lens_stats,
        "cells": cells,
    }


def select_candidate_cells(scan: dict[str, Any], top_k: int = 256) -> list[dict[str, Any]]:
    """Pick a diverse, high-progress subset of unique-node cells for exact WASM replay."""
    cells = scan["cells"]
    if not cells:
        return []
    chosen: dict[int, dict[str, Any]] = {}

    def add_sorted(subset: list[dict[str, Any]], key_fn: Any, limit: int) -> None:
        added = 0
        for c in sorted(subset, key=key_fn):
            node = c["node"]
            if node < 0 or node in chosen:
                continue
            chosen[node] = c
            added += 1
            if added >= limit:
                break

    # 1. Any L25 ending or star-collecting cells always included.
    ending_or_stars = [c for c in cells if c["level"] == 25 or c["stars"] > 0]
    add_sorted(ending_or_stars, lambda c: (-(c["level"] == 25), -c["stars"], c["frames"], c["cell"]), 64)

    # 2. Highest estimated milestone / highest qy / fewest frames.
    l9_cells = [c for c in cells if c["pos_q"] is not None]
    add_sorted(
        l9_cells,
        lambda c: (-c["est_milestone"], -c["pos_q"][1], c["frames"], c["cell"]),
        max(64, top_k // 2),
    )

    # 3. Highest AscentNN lens cells (to catch and audit lens triggers).
    lens_cells = [c for c in cells if c["max_ascent_lens"] > 0]
    add_sorted(
        lens_cells,
        lambda c: (
            -c["max_ascent_lens"],
            -(c["pos_q"][1] if c["pos_q"] else -9999),
            c["frames"],
            c["cell"],
        ),
        max(32, top_k // 4),
    )

    # 4. Fastest cells in the top two quantized Y tiers (catches earliest milestone hits & grounded seeds).
    max_qy = scan["max_qy"]
    if max_qy is not None:
        high_y = [c for c in l9_cells if c["pos_q"][1] >= max_qy - 1]
        add_sorted(high_y, lambda c: (c["frames"], -c["pos_q"][1], c["cell"]), max(48, top_k // 4))
        # Also include lowest-Z frontier cells at high Y.
        add_sorted(high_y, lambda c: (c["pos_q"][2], -c["pos_q"][1], c["frames"], c["cell"]), 32)

    # 5. Fallback if archive only has Boot/Root cells.
    if not chosen:
        add_sorted(cells, lambda c: (-c["frames"], c["cell"]), min(top_k, len(cells)))

    return list(chosen.values())


def _import_wasm_runtime():
    jp_port = TOOLS_DIR / "jp_port"
    if str(jp_port) not in sys.path:
        sys.path.insert(0, str(jp_port))
    import jp_core as jc
    from sm64_binds import SM64GameGenerator

    return jc, SM64GameGenerator


def eval_wasm_lineage(
    gen: Any,
    jc: Any,
    raw_inputs: bytes,
    steps: list[dict[str, Any]],
) -> dict[str, Any]:
    """Replay raw M64 input bytes from Frame 0 on WASM and compute exact milestones & end state."""
    a_count, a_hits = count_a_presses(raw_inputs)
    game = gen.create_game()
    st = jc.FastState(game, jc.US)

    n_inputs = len(raw_inputs) // 4
    max_y = float("-inf")
    max_y_frame: int | None = None
    max_y_pos: tuple[float, float, float] | None = None
    max_stars = 0
    first_star_frame: int | None = None

    # Track milestones incrementally (steps sorted ascending by bonus 1..64).
    crossed: dict[int, dict[str, Any]] = {}
    remaining_steps = list(steps)

    # Track Grand Star warp: transition to action==0 near (1840, 28713, -6752) followed by L25 within 40 frames.
    prev_action = 0
    grand_star_candidates: list[int] = []
    grand_star_frame: int | None = None

    for idx, (btn, sx, sy) in enumerate(struct.iter_unpack(">Hbb", raw_inputs)):
        game.step_game(jc.GamePad(btn, sx, sy))
        frame = idx + 1  # inputs consumed; corresponds to Mupen poll = frame + 1
        lvl = int(st.level)
        area = int(st.area)
        act = int(st.action)
        pos = tuple(float(v) for v in st.pos)
        stars = int(st.stars)

        if (lvl, area) == (9, 1):
            if pos[1] > max_y:
                max_y = pos[1]
                max_y_frame = frame
                max_y_pos = pos
            if stars > max_stars:
                max_stars = stars
                if first_star_frame is None:
                    first_star_frame = frame
            if (
                act == 0
                and prev_action != 0
                and abs(pos[1] - 28713.0) <= 200.0
                and (pos[0] - 1840.0) ** 2 + (pos[2] + 6752.0) ** 2 <= 210.0**2
            ):
                grand_star_candidates.append(frame)

            if remaining_steps:
                still_left = []
                fv = float(st.fvel)
                for step in remaining_steps:
                    if pos[1] >= step["min_y"] and pos[0] >= step.get("min_x", float("-inf")):
                        bonus = int(step["bonus"])
                        crossed[bonus] = {
                            "milestone": bonus,
                            "name": f"Ascent{bonus:02d}",
                            "min_y": step["min_y"],
                            "min_x": step.get("min_x"),
                            "frame": frame,
                            "poll": frame + 1,
                            "pos": pos,
                            "action": hex(act),
                            "fv": fv,
                        }
                    else:
                        still_left.append(step)
                remaining_steps = still_left
        elif lvl == 25 and grand_star_frame is None:
            for cand_f in grand_star_candidates:
                if 0 < frame - cand_f <= 40:
                    grand_star_frame = cand_f
                    break
        prev_action = act

    end_pos = tuple(float(v) for v in st.pos)
    end_vel = tuple(float(v) for v in st.vel)
    end_act = int(st.action)
    end_lvl = int(st.level)
    end_area = int(st.area)
    milestone_reached = 64 if grand_star_frame is not None else max(crossed.keys(), default=0)
    ms_min_y = (
        next((s["min_y"] for s in steps if int(s["bonus"]) == milestone_reached), float("-inf"))
        if milestone_reached > 0
        else float("-inf")
    )
    end_grounded = (
        end_lvl == 9
        and end_area == 1
        and (end_act & ACT_FLAG_AIR) == 0
        and end_act not in ACT_LEDGE_LOCKED
        and end_pos[1] >= ms_min_y - 1.0
    )

    return {
        "inputs": n_inputs,
        "a_presses": a_count,
        "a_press_indices": a_hits[:10],
        "max_y": None if max_y == float("-inf") else max_y,
        "max_y_frame": max_y_frame,
        "max_y_poll": (max_y_frame + 1) if max_y_frame is not None else None,
        "max_y_pos": max_y_pos,
        "milestone_reached": milestone_reached,
        "milestones": [crossed[k] for k in sorted(crossed)],
        "stars": max_stars,
        "first_star_frame": first_star_frame,
        "grand_star": grand_star_frame is not None,
        "grand_star_frame": grand_star_frame,
        "grand_star_poll": (grand_star_frame + 1) if grand_star_frame is not None else None,
        "end_grounded": end_grounded,
        "end_state": {
            "level": end_lvl,
            "area": end_area,
            "stars": int(st.stars),
            "pos": end_pos,
            "vel": end_vel,
            "fv": float(st.fvel),
            "yaw": int(st.yaw),
            "action": hex(end_act),
            "action_int": end_act,
            "rng": int(st.rng),
            "gt": int(st.gt),
            "holding": bool(st.held_obj),
        },
    }


def _selection_key(ev: dict[str, Any], mode: str) -> tuple[Any, ...]:
    cell = ev["archive_cell"]
    w = ev["wasm"]
    max_y = w["max_y"] if w["max_y"] is not None else float("-inf")
    end_y = w["end_state"]["pos"][1]
    ms = w["milestone_reached"]
    gs = int(w["grand_star"])
    frames = w["inputs"]
    cell_idx = cell["cell"] if cell["cell"] is not None else -1

    if mode == "deepest":
        return (gs, ms, max_y, end_y, -frames, -cell_idx)
    if mode == "fastest-milestone":
        ms_frame = w["milestones"][-1]["frame"] if w["milestones"] else frames
        return (gs, ms, -ms_frame, -frames, max_y, -cell_idx)
    if mode == "grounded":
        return (int(w["end_grounded"]), gs, ms, end_y, -frames, -cell_idx)
    if mode == "lens":
        return (cell.get("max_ascent_lens", 0), gs, ms, max_y, -frames, -cell_idx)
    raise ValueError(f"Unknown selection mode: {mode}")


def pick_best_evaluation(
    evaluated: list[dict[str, Any]],
    mode: str = "deepest",
    strict_0xa: bool = True,
) -> dict[str, Any]:
    """Choose the winning evaluated candidate according to ``mode``."""
    pool = [e for e in evaluated if (not strict_0xa or e["wasm"]["a_presses"] == 0)]
    if not pool:
        raise ValueError("No 0xA-clean candidate cells found in archive")
    return max(pool, key=lambda e: _selection_key(e, mode))


def compute_reference_polls(reference_trace: Path | None, steps: list[dict[str, Any]]) -> dict[int, int]:
    """Return Jongyon's first-crossing poll map (from trace file if supplied, else built-in)."""
    if reference_trace is None:
        return dict(JONGYON_MILESTONE_POLLS)
    rows = records(reference_trace.read_bytes())
    return {int(bonus): int(row[0]) for bonus, row in first_crossings(rows, steps)}


def build_milestone_table(
    milestones_reached: list[dict[str, Any]],
    ref_polls: dict[int, int],
) -> list[dict[str, Any]]:
    """Attach Jongyon poll comparisons and deltas to each crossed milestone."""
    table = []
    for m in milestones_reached:
        idx = int(m["milestone"])
        jongyon_poll = ref_polls.get(idx)
        our_poll = int(m["poll"])
        delta = (our_poll - jongyon_poll) if jongyon_poll is not None else None
        table.append(
            {
                "milestone": idx,
                "name": m["name"],
                "min_y": m["min_y"],
                "min_x": m.get("min_x"),
                "frame": int(m["frame"]),
                "poll": our_poll,
                "jongyon_poll": jongyon_poll,
                "delta_vs_jongyon": delta,
                "pos": m["pos"],
                "action": m["action"],
                "fv": m["fv"],
            }
        )
    return table


def build_seed_command(
    out_m64: Path,
    n_inputs: int,
    rom_path: Path,
    wasm_path: Path,
    atlas_path: Path = DEFAULT_ATLAS,
    next_run_name: str = "abc_trials_0xa_stage_next",
) -> str:
    """Format a ready-to-paste AGENTS.md-compliant ``venturi_cli.py run`` --seed command."""
    try:
        atlas_arg = str(atlas_path.resolve().relative_to(TOOLS_DIR.parent))
    except ValueError:
        atlas_arg = str(atlas_path)
    parts = [
        "python3",
        "tools/venturi_cli.py",
        "run",
        atlas_arg,
        "10",
        "--rom",
        "us",
        "--rom-file",
        str(rom_path),
        "--wasm-override",
        str(wasm_path),
        "--threads",
        "16",
        "--forbid-buttons",
        "A",
        "--seed",
        str(out_m64),
        "--trial-from",
        str(n_inputs),
        "--trial-goal",
        "zone:25.1",
        "--out",
        f"runs/{next_run_name}",
        "--",
        "--no-auto-speed",
        "--max-save-mb",
        "256",
        "--ts-frontier",
    ]
    return " ".join(shlex.quote(p) for p in parts)


def format_markdown_report(report: dict[str, Any]) -> str:
    """Render a crisp Markdown report for terminal output or docs."""
    sel = report["selected"]
    w = sel["wasm"]
    es = w["end_state"]
    arch = report["archive"]
    n64 = report.get("n64_verification")
    parity = report.get("parity")

    lines = [
        f"# ABC Trials 0xA Export & Verification Report",
        "",
        f"- **Archive:** `{arch['run_dir']}` ({arch['total_cells']:,} cells, {arch['tree_nodes']:,} tree nodes)",
        f"- **Selection mode:** `{report['select_mode']}` -> `cell={sel['archive_cell']['cell']}` `node={sel['archive_cell']['node']}` (`{w['inputs']}` inputs)",
        f"- **Exported `.m64`:** `{report['out_m64']}` (SHA-256 `{report['out_sha256']}`)",
        f"- **0xA Check:** `a_presses={w['a_presses']}` ({'PASS' if w['a_presses'] == 0 else 'FAIL'})",
        f"- **Deepest Spatial Milestone:** `Ascent{w['milestone_reached']:02d}` (Grand Star: `{w['grand_star']}`)",
        f"- **Max Y (L9A1):** `{w['max_y']:.3f}` @ frame `{w['max_y_frame']}` (poll `{w['max_y_poll']}`)",
        (
            f"- **End State:** `L{es['level']}A{es['area']}` "
            f"`pos=({es['pos'][0]:.3f}, {es['pos'][1]:.3f}, {es['pos'][2]:.3f})` "
            f"`vel=({es['vel'][0]:.2f}, {es['vel'][1]:.2f}, {es['vel'][2]:.2f})` "
            f"`fv={es['fv']:.2f}` `action={es['action']}` `yaw={es['yaw']}` "
            f"`rng={es['rng']:#06x}` `gt={es['gt']}` `grounded={w['end_grounded']}`"
        ),
    ]

    if n64 and parity:
        ok = parity["exact_match"] and n64["a_presses"] == 0
        lines.append(
            f"- **Real N64 `libmupen64plus` + WASM Parity:** **{'PASS' if ok else 'FAIL'}** "
            f"({parity['exact_xyz_action']}/{parity['inputs']} exact float32 XYZ + action + RNG + GT + yaw + level + stars + holding; "
            f"differences: `{len(parity['first_differences'])}`; fresh blank EEPROM, 0 RAM edits)"
        )
    else:
        lines.append("- **Real N64 `libmupen64plus` Parity:** skipped (`--no-n64`)")

    for warn in report.get("warnings", []):
        lines.append(f"- **WARNING:** {warn}")

    lines += [
        "",
        "## Milestone Progress vs Jongyon (0xA)",
        "",
        "| Milestone | Min Y | Frame | Mupen Poll | Jongyon Poll | Delta | End XYZ at Crossing | Action | fv |",
        "|---|---:|---:|---:|---:|---:|---|---|---:|",
    ]
    for row in report["milestone_table"]:
        delta_s = f"{row['delta_vs_jongyon']:+d}f" if row["delta_vs_jongyon"] is not None else "n/a"
        jp_s = str(row["jongyon_poll"]) if row["jongyon_poll"] is not None else "n/a"
        px, py, pz = row["pos"]
        lines.append(
            f"| {row['name']} | {row['min_y']} | {row['frame']} | {row['poll']} | {jp_s} | "
            f"**{delta_s}** | ({px:.2f}, {py:.2f}, {pz:.2f}) | `{row['action']}` | {row['fv']:.2f} |"
        )

    highlights = report.get("highlights", {})
    if highlights:
        lines += [
            "",
            "## Archive Highlights",
            "",
            "| Category | Cell | Node | Inputs | Milestone | Max Y | End Pos | Action | Grounded |",
            "|---|---:|---:|---:|---|---:|---|---|---|",
        ]
        for label, item in highlights.items():
            cw = item["wasm"]
            ce = cw["end_state"]
            ep = ce["pos"]
            my = f"{cw['max_y']:.2f}" if cw["max_y"] is not None else "n/a"
            lines.append(
                f"| {label} | {item['archive_cell']['cell']} | {item['archive_cell']['node']} | "
                f"{cw['inputs']} | Ascent{cw['milestone_reached']:02d} | {my} | "
                f"({ep[0]:.1f}, {ep[1]:.1f}, {ep[2]:.1f}) | `{ce['action']}` | {cw['end_grounded']} |"
            )

    lines += [
        "",
        "## Next Stage `--seed` Command",
        "",
        "```bash",
        report["seed_command"],
        "```",
    ]
    return "\n".join(lines)


def export_and_verify(
    *,
    run_dir: Path,
    rom_path: Path | None,
    wasm_path: Path,
    out_m64: Path,
    atlas_path: Path = DEFAULT_ATLAS,
    reference_trace: Path | None = None,
    select_mode: str = "deepest",
    cell_index: int | None = None,
    node_id: int | None = None,
    top_k: int = 256,
    trace_out: Path | None = None,
    rsp_path: Path = DEFAULT_RSP,
    run_n64: bool = True,
    strict_0xa: bool = True,
) -> dict[str, Any]:
    """End-to-end export + dual WASM/N64 verification library entry point."""
    resolved_run = resolve_run_dir(run_dir)
    steps, default_grid = load_atlas_milestones(atlas_path)
    scan = scan_archive(resolved_run, steps, default_grid)
    tree = TreeBin.from_file(resolved_run / "tree.bin")

    jc, SM64GameGenerator = _import_wasm_runtime()
    gen = SM64GameGenerator(wasm_path.read_bytes())

    if cell_index is not None:
        match = [c for c in scan["cells"] if c["cell"] == cell_index]
        if not match:
            raise ValueError(f"cell {cell_index} not found in {resolved_run / 'cells.jsonl'}")
        candidates = match
    elif node_id is not None:
        match = [c for c in scan["cells"] if c["node"] == node_id]
        candidates = match[:1] if match else [
            {
                "cell": None,
                "id": None,
                "node": node_id,
                "frames": None,
                "level": None,
                "area": None,
                "stars": 0,
                "keys": 0,
                "busy": False,
                "pos_q": None,
                "est_milestone": 0,
                "max_ascent_lens": 0,
                "lenses": [],
            }
        ]
    else:
        candidates = select_candidate_cells(scan, top_k=top_k)

    evaluated: list[dict[str, Any]] = []
    for c in candidates:
        raw_inputs = tree.lineage(c["node"])
        ev = eval_wasm_lineage(gen, jc, raw_inputs, steps)
        evaluated.append({"archive_cell": c, "wasm": ev, "_raw_inputs": raw_inputs})

    if cell_index is not None or node_id is not None:
        selected = evaluated[0]
        if strict_0xa and selected["wasm"]["a_presses"] > 0:
            raise ValueError(
                f"Selected cell/node holds A on {selected['wasm']['a_presses']} input(s)"
            )
    else:
        selected = pick_best_evaluation(evaluated, mode=select_mode, strict_0xa=strict_0xa)

    movie_bytes = build_abc_m64(selected["_raw_inputs"], strict_0xa=strict_0xa)
    out_m64.parent.mkdir(parents=True, exist_ok=True)
    out_m64.write_bytes(movie_bytes)
    out_sha256 = hashlib.sha256(movie_bytes).hexdigest()

    warnings: list[str] = []
    highest_lens = max(scan["ascent_lens_stats"].keys(), default=0)
    true_ms = selected["wasm"]["milestone_reached"]
    if highest_lens > true_ms:
        lens_step = next((s for s in steps if int(s["bonus"]) == highest_lens), None)
        req_y = lens_step["min_y"] if lens_step else "?"
        warnings.append(
            f"Archive lens Ascent{highest_lens:02d} fired in cells.jsonl "
            f"({scan['ascent_lens_stats'][highest_lens]['count']} cell(s), earliest f{scan['ascent_lens_stats'][highest_lens]['min_frames']}), "
            f"but NO evaluated cell reached the true spatial milestone Ascent{highest_lens:02d} (min_y={req_y}); "
            f"true max_y={selected['wasm']['max_y']:.2f} (Ascent{true_ms:02d})."
        )
    if not selected["wasm"]["end_grounded"]:
        warnings.append(
            f"Exported cell ends airborne/ungrounded (action={selected['wasm']['end_state']['action']}, "
            f"y={selected['wasm']['end_state']['pos'][1]:.2f}, vy={selected['wasm']['end_state']['vel'][1]:.2f}). "
            f"Consider --select grounded if you want a standing/controllable --seed."
        )

    highlights: dict[str, Any] = {}
    if cell_index is None and node_id is None:
        for label, mode in [
            ("deepest", "deepest"),
            ("fastest_milestone", "fastest-milestone"),
            ("best_grounded_seed", "grounded"),
            ("highest_ascent_lens", "lens"),
        ]:
            item = pick_best_evaluation(evaluated, mode=mode, strict_0xa=strict_0xa)
            highlights[label] = {
                "archive_cell": item["archive_cell"],
                "wasm": item["wasm"],
            }

    n64_summary = None
    parity_report = None
    if run_n64:
        if rom_path is None:
            raise ValueError("--rom is required unless --no-n64 is set")
        from abc_trials_parity import compare as parity_compare

        n64_rows = replay(out_m64, rom_path, trace_out, rsp_path)
        n64_summary = summarize(n64_rows, steps)
        p_res, _ = parity_compare(wasm_path, out_m64, n64_rows)
        summary_match = (
            n64_summary["trial_reached"] == selected["wasm"]["milestone_reached"]
            and n64_summary["grand_star"] == selected["wasm"]["grand_star"]
            and n64_summary["a_presses"] == 0
        )
        exact_match = (
            p_res["first_differences"] == {}
            and p_res["exact_xyz_action"] == p_res["inputs"]
            and summary_match
        )
        parity_report = {
            **p_res,
            "summary_match": summary_match,
            "exact_match": exact_match,
            "n64_polls": len(n64_rows),
        }

    ref_polls = compute_reference_polls(reference_trace, steps)
    milestone_table = build_milestone_table(selected["wasm"]["milestones"], ref_polls)

    seed_cmd = build_seed_command(
        out_m64=out_m64,
        n_inputs=selected["wasm"]["inputs"],
        rom_path=rom_path or Path("abc_trials.z64"),
        wasm_path=wasm_path,
        atlas_path=atlas_path,
    )

    report = {
        "archive": {
            "run_dir": scan["run_dir"],
            "total_cells": scan["total_cells"],
            "tree_nodes": tree.count,
            "evaluated_candidates": len(evaluated),
            "levels_seen": scan["levels_seen"],
            "max_qy": scan["max_qy"],
            "max_y_bin_upper": scan["max_y_bin_upper"],
            "highest_ascent_lens": highest_lens,
            "ascent_lens_stats": scan["ascent_lens_stats"],
        },
        "select_mode": (
            f"cell:{cell_index}"
            if cell_index is not None
            else (f"node:{node_id}" if node_id is not None else select_mode)
        ),
        "out_m64": str(out_m64),
        "out_sha256": out_sha256,
        "selected": {
            "archive_cell": selected["archive_cell"],
            "wasm": selected["wasm"],
        },
        "highlights": highlights,
        "milestone_table": milestone_table,
        "n64_verification": n64_summary,
        "parity": parity_report,
        "warnings": warnings,
        "seed_command": seed_cmd,
    }
    return report


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--run-dir", type=Path, required=True, help="atlas_search run/ (or parent) directory")
    p.add_argument("--rom", type=Path, help="Path to abc_trials.z64 (required unless --no-n64)")
    p.add_argument("--wasm", type=Path, required=True, help="Path to sm64_headless_abc_trials.wasm")
    p.add_argument("--out", type=Path, required=True, help="Output canonical M64 path")
    p.add_argument("--atlas", type=Path, default=DEFAULT_ATLAS, help="Path to abc_trials_0xa.json")
    p.add_argument("--reference-trace", type=Path, help="Optional Jongyon trace.bin for poll deltas")
    p.add_argument(
        "--select",
        choices=("deepest", "fastest-milestone", "grounded", "lens"),
        default="deepest",
        help="Cell selection objective (default: deepest)",
    )
    p.add_argument("--cell", type=int, help="Export a specific cells.jsonl line index")
    p.add_argument("--node", type=int, help="Export a specific tree.bin node id")
    p.add_argument("--top-k", type=int, default=256, help="Max pre-filtered archive candidates to replay on WASM")
    p.add_argument("--trace", type=Path, help="Optional output path for libmupen64plus binary trace")
    p.add_argument("--rsp", type=Path, default=DEFAULT_RSP, help="Mupen64Plus HLE RSP plugin path")
    p.add_argument("--no-n64", action="store_true", help="Skip real N64 libmupen64plus replay (WASM-only)")
    p.add_argument("--json", action="store_true", help="Print JSON report to stdout instead of Markdown")
    p.add_argument("--json-out", type=Path, help="Also write full JSON report to this path")
    p.add_argument("--markdown-out", type=Path, help="Also write Markdown report to this path")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.cell is not None and args.node is not None:
        raise SystemExit("Pass at most one of --cell or --node")
    report = export_and_verify(
        run_dir=args.run_dir,
        rom_path=args.rom,
        wasm_path=args.wasm,
        out_m64=args.out,
        atlas_path=args.atlas,
        reference_trace=args.reference_trace,
        select_mode=args.select,
        cell_index=args.cell,
        node_id=args.node,
        top_k=args.top_k,
        trace_out=args.trace,
        rsp_path=args.rsp,
        run_n64=not args.no_n64,
        strict_0xa=True,
    )
    md = format_markdown_report(report)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2) + "\n")
    if args.markdown_out:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(md + "\n")
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(md)
    parity = report.get("parity")
    if parity is not None and not parity["exact_match"]:
        return 1
    if report["selected"]["wasm"]["a_presses"] != 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
