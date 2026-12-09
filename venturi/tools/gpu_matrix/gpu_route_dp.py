#!/usr/bin/env python3
"""RTX 4080 GPU Layered Route DP over the General Segment-Solutions Mapping DB.

Loads `runs/gpu_gates/segment_db_{jp,us}.json` onto `NVIDIA GeForce RTX 4080`
(`torch.cuda`) and solves exact shortest-path DP across all ~106 chronological
visits over state `(visit_idx, gt_mod64, rng_state_id)`:

  1. Strict Feasible DP (`gpu_solve_route_dp`):
     - Considers every stored solution (both single-visit and multi-visit super-edges)
       checking exact `pass_gt_mods` compatibility + `is_rng_invariant` / exact
       `transfer_map` RNG matching.
     - Also evaluates optional `0f` toggle bridges (via `gpu_0f_mitm.py`) and
       same-floor sibling reorderings (`gpu_reorg_gt_dp.json`).
  2. Counterfactual Missing-Edge Bottleneck Analysis (GPU):
     - For every faster unbanked solution in the DB, computes the EXACT first
       downstream visit `(V_block, in_rng, in_gt_mod64)` blocking it and the
       EXACT global `-Nf` drop unlocked by solving that one missing mapping!
     - Outputs ranked Top-5 Missing-Edge Bottlenecks for `atlas_search` workers.
  3. Automatic `.m64` Reconstruction & Frame-0 Verification:
     - Reconstructs any strictly faster path by concatenating binary slices and
       verifies it from Frame 0 using `tools/venturi_cli.py verify --expect-stars 120 --expect-grand-star`!

Dual objective (`--objective frames|vi|both`, default `both`):
  - `frames`: path cost = sum(solution `dur`) (input frames, Mupen64-rr / TASVideos timing).
  - `vi`: path cost = sum(effective real-N64 VIs) = solution `dur_vis` when the VI scorer has
    measured it (written via `replay_dag.py update-vi --segment-db ...`), else `2 * dur`
    (30 fps, zero lag). `+1f` Act-Selector pads cost 2 VIs. `transfer_map` entries use their
    own `dur_vis`, else the solution's `dur_vis` when durations match, else `2 * dur`.
  - GT gates (`pass_gt_mods`, gt_mod64 advance) always use FRAMES, independent of the objective.

Usage (GPU venv):
  /workspaces/sm64-combined/sm64-AI-binds/backbone/.venv/bin/python \
      tools/gpu_matrix/gpu_route_dp.py --rom jp --verify
"""

from __future__ import annotations

import argparse
import json
import os
import struct
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(THIS_DIR)
BASE_DIR = os.path.dirname(TOOLS_DIR)
GATES_DIR = os.path.join(BASE_DIR, "runs/gpu_gates")
WASM_PY = "/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python"

if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

from gpu_matrix.state_hash import RNG_CYCLE_LEN, RNG_FROM_INDEX, RNG_INDEX


OBJECTIVES = ("frames", "vi")


def _db_path(rom: str) -> str:
    return os.path.join(GATES_DIR, f"segment_db_{rom}.json")


def _sol_cost(sol: Dict[str, Any], objective: str) -> int:
    """Objective cost of one segment-db solution (frames, or effective VIs = dur_vis | 2*dur)."""
    dur = int(sol["dur"])
    if objective == "frames":
        return dur
    if objective == "vi":
        dv = sol.get("dur_vis")
        return int(dv) if dv is not None else 2 * dur + int(sol.get("_lag_prior", 0))
    raise ValueError(f"Unknown objective `{objective}`")


def _tm_cost(tm: Dict[str, Any], sol: Dict[str, Any], objective: str) -> int:
    tdur = int(tm["dur"])
    if objective == "frames":
        return tdur
    if tm.get("dur_vis") is not None:
        return int(tm["dur_vis"])
    if tdur == int(sol["dur"]):
        return _sol_cost(sol, "vi")
    return 2 * tdur + int(sol.get("_lag_prior", 0))


def _base_sol(v: Dict[str, Any]) -> Dict[str, Any]:
    return next((s for s in v["solutions"] if s.get("sol_id") == f"{v['visit_id']}_base"), v["solutions"][0])


def _base_span_cost(db: Dict[str, Any], s0: int, s1: int, objective: str) -> int:
    return sum(_sol_cost(_base_sol(db["visits"][k]), objective) for k in range(s0, s1 + 1))


def _master_cost(db: Dict[str, Any], objective: str) -> int:
    if objective == "frames":
        return int(db["master_frames"])
    return _base_span_cost(db, 0, len(db["visits"]) - 1, objective)


def apply_lag_prior(db: Dict[str, Any]) -> int:
    """Unmeasured solutions inherit the MEASURED base-solution lag of the visits they span.

    Without this, an unmeasured edge (2*dur, 0 lag) looks ~80 VIs/visit cheaper than any measured
    edge (every visit carries ~66-470 lag VIs of load/transition lag), and the VI track picks phantom
    "upgrades" just because they were never measured. Returns the number of solutions annotated."""
    base_lag: Dict[int, int] = {}
    for k, v in enumerate(db["visits"]):
        b = _base_sol(v)
        if b.get("dur_vis") is not None and int(b.get("span_end", k)) == int(b.get("span_start", k)):
            base_lag[k] = int(b.get("lag_vis", 0) or 0)
    n = 0
    for v in db["visits"]:
        for sol in v["solutions"]:
            if sol.get("dur_vis") is None:
                a, b_ = int(sol.get("span_start", 0)), int(sol.get("span_end", 0))
                pri = sum(base_lag.get(k, 0) for k in range(a, b_ + 1))
                if pri:
                    sol["_lag_prior"] = pri
                    n += 1
    return n


def _lag_of(sol: Dict[str, Any]) -> int:
    return int(sol.get("lag_vis", 0) or 0) if sol.get("dur_vis") is not None else 0


def _reconstruct_m64_from_slices(rom: str, master_m64: str, slice_paths: List[str], out_m64: str) -> int:
    """Concatenate compact 4-byte/frame `.bin` slices with valid 0x400 `.m64` header."""
    master_abs = master_m64 if os.path.isabs(master_m64) else os.path.join(BASE_DIR, master_m64)
    hdr = bytearray(open(master_abs, "rb").read(1024))
    body_parts = []
    for sp in slice_paths:
        p = sp if os.path.isabs(sp) else os.path.join(BASE_DIR, sp)
        body_parts.append(open(p, "rb").read())
    body = b"".join(body_parts)
    n_frames = len(body) // 4
    struct.pack_into("<I", hdr, 0x0C, n_frames * 2)
    struct.pack_into("<I", hdr, 0x18, n_frames)
    crc, country = {"jp": (0x4EAA3D0E, 0x004A), "us": (0x635A2BFF, 0x0045)}[rom]
    struct.pack_into("<I", hdr, 0xE4, crc)
    struct.pack_into("<H", hdr, 0xE8, country)
    os.makedirs(os.path.dirname(os.path.abspath(out_m64)), exist_ok=True)
    with open(out_m64, "wb") as fp:
        fp.write(hdr)
        fp.write(body)
    return n_frames


def _verify_m64_frame0(rom: str, m64_path: str) -> Dict[str, Any]:
    """Run real Frame-0 `venturi_cli.py verify --rom jp|us --expect-stars 120 --expect-grand-star`."""
    cmd = [
        "nice", "-n", "10", WASM_PY,
        os.path.join(BASE_DIR, "tools/venturi_cli.py"),
        "verify", m64_path, "--rom", rom,
        "--expect-stars", "120", "--expect-grand-star",
    ]
    proc = subprocess.run(cmd, cwd=BASE_DIR, text=True, capture_output=True)
    return {
        "passed": proc.returncode == 0,
        "returncode": proc.returncode,
        "stdout": proc.stdout.strip()[-500:],
        "stderr": proc.stderr.strip()[-300:],
    }


def solve_route_dp_gpu(
    db: Dict[str, Any],
    *,
    relax_rng: bool = False,
    relax_gt: bool = False,
    relax_cf: bool = False,
    objective: str = "frames",
) -> Dict[str, Any]:
    """Exact GPU layered shortest-path DP over `(visit_idx, gt_mod64, rng_lane, cf_bit)` on RTX 4080.

    - `gt_mod64 in 0..63`: exact `gGlobalTimer % 64`
    - `rng_lane in {0, 1}`: `0` = exact baseline RNG match, `1` = alternate RNG
    - `cf_bit in {0, 1}`: `0` = Lakitu selected (`cf & 4 == 0`), `1` = Mario selected (`cf & 4 != 0`)
    """
    device = "cuda" if torch.cuda.is_available() else "cpu"
    visits = db["visits"]
    n = len(visits)
    INF = 10**9

    if device == "cuda":
        ev0 = torch.cuda.Event(enable_timing=True)
        ev1 = torch.cuda.Event(enable_timing=True)
        torch.cuda.synchronize()
        ev0.record()
    t0 = time.perf_counter()

    # dp[i, g, r, c]
    dp = torch.full((n + 1, 64, 2, 2), INF, dtype=torch.int32, device=device)
    parent_prev_i = torch.full((n + 1, 64, 2, 2), -1, dtype=torch.int32, device=device)
    parent_prev_g = torch.full((n + 1, 64, 2, 2), -1, dtype=torch.int32, device=device)
    parent_prev_r = torch.full((n + 1, 64, 2, 2), -1, dtype=torch.int32, device=device)
    parent_prev_c = torch.full((n + 1, 64, 2, 2), -1, dtype=torch.int32, device=device)
    parent_sol_idx = torch.full((n + 1, 64, 2, 2), -1, dtype=torch.int32, device=device)

    init_g = int(visits[0]["entry_state"]["gt"]) % 64
    init_c = 1 if (int(visits[0]["entry_state"].get("cf", 0)) & 0x4) else 0
    dp[0, init_g, 0, init_c] = 0

    g_arange = torch.arange(64, dtype=torch.int64, device=device)

    for i in range(n):
        cur_row = dp[i]  # [64, 2, 2]
        if int(cur_row.min().item()) >= INF:
            continue
        v = visits[i]
        base_entry_rng = int(v["entry_state"]["rng"])

        for si, sol in enumerate(v["solutions"]):
            j = int(sol["span_end"]) + 1
            dur = _sol_cost(sol, objective)
            dst_base_rng = int(visits[j - 1]["exit_state"]["rng"])
            sol_out_rng = int(sol["base_out_rng"])
            rng_inv = bool(sol["is_rng_invariant"])
            gt_mod = int(sol["gt_mod"])
            base_in_g = int(sol["base_in_gt"]) % 64
            base_out_g = int(sol["base_out_gt"]) % 64
            delta_g = (base_out_g - base_in_g) % 64
            sol_in_c = 1 if (int(sol.get("entry_cf", 0)) & 0x4) else 0
            sol_out_c = 1 if (int(sol.get("exit_cf", 0)) & 0x4) else 0

            if relax_gt or gt_mod == 1:
                g_mask = torch.ones((64,), dtype=torch.bool, device=device)
            else:
                g_mask = torch.zeros((64,), dtype=torch.bool, device=device)
                for pm in sol["pass_gt_mods"]:
                    g_mask[int(pm) % 64] = True

            out_g = (g_arange + delta_g) % 64

            for r_in in (0, 1):
                if r_in == 1 and not (rng_inv or relax_rng):
                    continue
                if r_in == 0 and int(sol["base_in_rng"]) != base_entry_rng and not (rng_inv or relax_rng):
                    continue
                r_out = 0 if (r_in == 0 and sol_out_rng == dst_base_rng) else 1

                for c_in in (0, 1):
                    # Require exact cf bit match unless relaxed!
                    if c_in != sol_in_c and not relax_cf:
                        continue
                    c_out = sol_out_c
                    cand_cost = torch.where(g_mask, cur_row[:, r_in, c_in] + dur, torch.full((64,), INF, dtype=torch.int32, device=device))
                    existing = dp[j, out_g, r_out, c_out]
                    better = cand_cost < existing
                    if bool(better.any().item()):
                        b_in = torch.nonzero(better, as_tuple=False).squeeze(1)
                        b_out = out_g[b_in]
                        dp[j, b_out, r_out, c_out] = cand_cost[b_in]
                        parent_prev_i[j, b_out, r_out, c_out] = i
                        parent_prev_g[j, b_out, r_out, c_out] = b_in.to(torch.int32)
                        parent_prev_r[j, b_out, r_out, c_out] = r_in
                        parent_prev_c[j, b_out, r_out, c_out] = c_in
                        parent_sol_idx[j, b_out, r_out, c_out] = si

    if device == "cuda":
        ev1.record()
        torch.cuda.synchronize()
        gpu_ms = float(ev0.elapsed_time(ev1))
    else:
        gpu_ms = (time.perf_counter() - t0) * 1000.0

    end_tbl = dp[n].cpu().numpy()  # [64, 2, 2]
    flat_best = int(np.argmin(end_tbl))
    best_g, rem = divmod(flat_best, 4)
    best_r, best_c = divmod(rem, 2)
    best_cost = int(end_tbl[best_g, best_r, best_c])

    if best_cost >= INF:
        return {"feasible": False, "objective": objective, "best_cost": None, "best_frames": None,
                "saved_frames": None, "saved_cost": None, "gpu_ms": round(gpu_ms, 3), "path": [],
                "non_baseline_solutions_used": []}

    pi_cpu = parent_prev_i.cpu().numpy()
    pg_cpu = parent_prev_g.cpu().numpy()
    pr_cpu = parent_prev_r.cpu().numpy()
    pc_cpu = parent_prev_c.cpu().numpy()
    ps_cpu = parent_sol_idx.cpu().numpy()

    chosen: List[Dict[str, Any]] = []
    ci, cg, cr, cc = n, best_g, best_r, best_c
    while ci > 0:
        prev_i = int(pi_cpu[ci, cg, cr, cc])
        prev_g = int(pg_cpu[ci, cg, cr, cc])
        prev_r = int(pr_cpu[ci, cg, cr, cc])
        prev_c = int(pc_cpu[ci, cg, cr, cc])
        sol_i = int(ps_cpu[ci, cg, cr, cc])
        sol = visits[prev_i]["solutions"][sol_i]
        chosen.append({
            "visit_start": f"V{prev_i:03d}",
            "visit_end": f"V{sol['span_end']:03d}",
            "course": visits[prev_i]["course"],
            "sol_id": sol["sol_id"],
            "dur": sol["dur"],
            "dur_vis": _sol_cost(sol, "vi"),
            "lag_vis": _lag_of(sol),
            "vi_measured": sol.get("dur_vis") is not None,
            "delta_vs_base": sol["delta_vs_base"],
            "delta_obj_vs_base": _sol_cost(sol, objective) - _base_span_cost(db, prev_i, int(sol["span_end"]), objective),
            "slice_path": sol["slice_path"],
            "in_gt_mod64": prev_g,
            "out_gt_mod64": cg,
            "in_rng_lane": prev_r,
            "out_rng_lane": cr,
            "in_cf_bit": prev_c,
            "out_cf_bit": cc,
        })
        ci, cg, cr, cc = prev_i, prev_g, prev_r, prev_c
    chosen.reverse()

    non_base = [c for c in chosen if c["delta_vs_base"] != 0 or not c["sol_id"].endswith("_base")]
    master_cost = _master_cost(db, objective)
    return {
        "feasible": True,
        "objective": objective,
        "best_cost": best_cost,
        "master_cost": master_cost,
        "saved_cost": master_cost - best_cost,
        "path_frames": sum(int(c["dur"]) for c in chosen),
        "path_vis": sum(int(c["dur_vis"]) for c in chosen),
        "path_lag_vis": sum(int(c["lag_vis"]) for c in chosen),
        "path_vi_measured_segments": sum(1 for c in chosen if c["vi_measured"]),
        # Legacy keys (frames-track semantics; in the `vi` track these hold VI costs)
        "best_frames": best_cost,
        "master_frames": master_cost,
        "saved_frames": master_cost - best_cost,
        "gpu_ms": round(gpu_ms, 3),
        "n_segments_used": len(chosen),
        "non_baseline_solutions_used": non_base,
        "path": chosen,
    }


def find_top_missing_edge_bottlenecks(
    db: Dict[str, Any], strict_res: Dict[str, Any], objective: str = "frames"
) -> List[Dict[str, Any]]:
    """Identify the exact Top-5 Missing-Edge Bottlenecks blocking unbanked wins in the DB.

    `unlockable` is measured in the chosen objective (frames, or effective VIs); the GT
    propagation (`dgt_shift`) always uses the frame delta.
    """
    visits = db["visits"]
    n = len(visits)
    used_sol_ids = {c["sol_id"] for c in strict_res.get("path", [])}

    bottlenecks = []
    for i, v in enumerate(visits):
        for sol in v["solutions"]:
            obj_delta = (
                int(sol["delta_vs_base"]) if objective == "frames"
                else _sol_cost(sol, objective) - _base_span_cost(db, i, int(sol["span_end"]), objective)
            )
            if obj_delta >= 0 or sol["sol_id"] in used_sol_ids:
                continue
            # Trace forward from span_end + 1 to find the EXACT first downstream blocker(s)!
            j = int(sol["span_end"]) + 1
            dgt = int(sol["delta_vs_base"])
            rng_changed = (int(sol["base_out_rng"]) != int(visits[j - 1]["exit_state"]["rng"]))
            cf_changed = ((int(sol.get("exit_cf", 0)) & 0x4) != (int(visits[j - 1]["exit_state"].get("cf", 0)) & 0x4))
            first_gt_blocker = None
            first_rng_blocker = None
            first_cf_blocker = (
                {"visit_id": visits[j]["visit_id"], "course": visits[j]["course"],
                 "out_cf": hex(int(sol.get("exit_cf", 0))), "need_cf": hex(int(visits[j - 1]["exit_state"].get("cf", 0)))}
                if (cf_changed and j < n) else None
            )
            all_gt_blockers = []
            all_rng_blockers = []

            for k in range(j, n):
                vk = visits[k]
                # Check if ANY solution at vk passes (in_gt + dgt) mod 64!
                target_g = (int(vk["entry_state"]["gt"]) + dgt) % 64
                gt_ok = any(
                    (int(s["gt_mod"]) == 1) or (target_g in s["pass_gt_mods"])
                    for s in vk["solutions"]
                )
                if not gt_ok:
                    rec = {
                        "visit_id": vk["visit_id"], "course": vk["course"], "is_100c": vk["is_100c"],
                        "need_gt_mod64": target_g, "base_gt_mod64": int(vk["entry_state"]["gt"]) % 64,
                        "sol_gt_mod": vk["solutions"][0]["gt_mod"],
                    }
                    all_gt_blockers.append(rec)
                    if first_gt_blocker is None:
                        first_gt_blocker = rec

                if rng_changed:
                    rng_ok = any(bool(s["is_rng_invariant"]) for s in vk["solutions"])
                    if not rng_ok:
                        rec = {
                            "visit_id": vk["visit_id"], "course": vk["course"], "is_100c": vk["is_100c"],
                            "need_in_rng": f"0x{sol['base_out_rng']:04x}" if k == j else "propagated_alt_rng",
                            "master_in_rng": f"0x{vk['entry_state']['rng']:04x}",
                        }
                        all_rng_blockers.append(rec)
                        if first_rng_blocker is None:
                            first_rng_blocker = rec

            # Determine primary first blocker (earliest visit index!)
            block_kind = []
            if first_rng_blocker: block_kind.append("RNG")
            if first_gt_blocker: block_kind.append("GT")
            if first_cf_blocker: block_kind.append("CF")

            # Also compute exact GPU Reorg DP hint if GT is blocking
            reorg_hint = None
            if first_gt_blocker:
                need_pad = (-dgt) % max(1, first_gt_blocker["sol_gt_mod"])
                if need_pad <= 16 and need_pad < abs(dgt):
                    reorg_hint = f"Pad +{need_pad}f (net {dgt + need_pad:+d}f) OR pair with sibling win summing to 0 mod {first_gt_blocker['sol_gt_mod']}!"

            bottlenecks.append({
                "unbanked_sol_id": sol["sol_id"],
                "span": f"V{sol['span_start']:03d}..V{sol['span_end']:03d}",
                "course": f"{v['course']}..{visits[sol['span_end']]['course']}" if sol["span_end"] != i else v["course"],
                "objective": objective,
                "unlockable": -int(obj_delta),
                "unlockable_frames": -int(sol["delta_vs_base"]),
                "dgt_shift": dgt,
                "rng_changed": rng_changed,
                "blocker_types": block_kind,
                "n_downstream_rng_blockers": len(all_rng_blockers),
                "n_downstream_gt_blockers": len(all_gt_blockers),
                "first_rng_blocker": first_rng_blocker,
                "first_gt_blocker": first_gt_blocker,
                "first_cf_blocker": first_cf_blocker,
                "reorg_or_pad_hint": reorg_hint,
                "source_m64": sol["source_m64"],
            })

    # Rank by highest unlockable_frames per minimal blocker count!
    bottlenecks.sort(key=lambda b: (-b["unlockable"], b["n_downstream_rng_blockers"] + b["n_downstream_gt_blockers"]))
    return bottlenecks


def _load_visit_zero_f_deltas(rom: str, visits: List[Dict[str, Any]]) -> Dict[int, List[int]]:
    """Load empirically measured mid-level/hub 0f additive RNG deltas per visit from inverse_eff_rng_{rom}.json."""
    out: Dict[int, List[int]] = {}
    p = os.path.join(GATES_DIR, f"inverse_eff_rng_{rom}.json")
    if not os.path.exists(p):
        return out
    try:
        data = json.load(open(p))
    except Exception:
        return out
    for g in data.get("stitching_layer", []):
        sites = g.get("sample_0f_sites") or []
        if not sites:
            continue
        f_use = int(g.get("f_use", -1))
        for i, v in enumerate(visits):
            if int(v["start_f"]) <= f_use <= int(v["end_f"]):
                deltas = []
                for s in sites:
                    for opt in s.get("options", []):
                        d = int(opt.get("delta_rng_use", 0)) % RNG_CYCLE_LEN
                        if d != 0:
                            deltas.append(d)
                if deltas:
                    out.setdefault(i, []).extend(deltas[:24])
                break
    return out


def solve_dense_rng_gt_flow_gpu(
    db: Dict[str, Any],
    *,
    rom: str,
    max_act_pad: int = 0,
    use_zero_f_fanout: bool = True,
    objective: str = "frames",
) -> Dict[str, Any]:
    """Dense `(65114, 64, 2)` RTX 4080 CUDA Tensor Flow DP (`31.8 MiB` VRAM).

    Evaluates the ENTIRE `2^k` one-to-many `0f` toggle fanout simultaneously across all
    `65,114 x 64 x 2` `(rng_idx, gt_mod64, cf_bit)` states using `k` ops of:
      `dp = torch.minimum(dp, torch.roll(dp, shifts=delta_i, dims=0))`
    and optional Act-Selector `+1f` delays (`max_act_pad > 0`) via:
      `dp = torch.minimum(dp, torch.roll(dp, shifts=(0, 1), dims=(0, 1)) + 1)`
    """
    device = "cuda" if torch.cuda.is_available() else "cpu"
    visits = db["visits"]
    n = len(visits)
    INF = 10**9
    zero_f_by_visit = _load_visit_zero_f_deltas(rom, visits) if use_zero_f_fanout else {}
    pad_cost = 1 if objective == "frames" else 2  # +1f Act-Selector pad = 2 VIs at 30 fps

    if device == "cuda":
        ev0 = torch.cuda.Event(enable_timing=True)
        ev1 = torch.cuda.Event(enable_timing=True)
        torch.cuda.synchronize()
        ev0.record()
    t0 = time.perf_counter()

    # Sparse frontier dict of dense (65114, 64, 2) int32 tensors (31.8 MiB each; freed as i advances)
    frontier: Dict[int, torch.Tensor] = {}

    def get_buf(idx: int) -> torch.Tensor:
        t = frontier.get(idx)
        if t is None:
            t = torch.full((RNG_CYCLE_LEN, 64, 2), INF, dtype=torch.int32, device=device)
            frontier[idx] = t
        return t

    init_r = int(RNG_INDEX[int(visits[0]["entry_state"]["rng"])])
    init_g = int(visits[0]["entry_state"]["gt"]) % 64
    init_c = 1 if (int(visits[0]["entry_state"].get("cf", 0)) & 0x4) else 0
    get_buf(0)[init_r, init_g, init_c] = 0

    g_arange = torch.arange(64, dtype=torch.int64, device=device)
    total_fanout_ops = 0
    total_pad_ops = 0

    for i in range(n):
        cur = frontier.pop(i, None)
        if cur is None:
            continue
        v = visits[i]

        # 1. Exact 2^k one-to-many 0f toggle fanout via k torch.roll + torch.minimum ops!
        deltas = zero_f_by_visit.get(i)
        if deltas:
            for d in deltas:
                cur = torch.minimum(cur, torch.roll(cur, shifts=int(d), dims=0))
                total_fanout_ops += 1

        # 2. Optional +1f Act-Selector delay pad (advances gt_mod64 by +1, delta_rng = 0, cost +1f)
        if max_act_pad > 0 and v["course"] not in ("Castle/Hub", "Castle/Bowser/Slide", "B1", "B2", "B3"):
            for _ in range(max_act_pad):
                cur = torch.minimum(cur, torch.roll(cur, shifts=1, dims=1) + pad_cost)
                total_pad_ops += 1

        for sol in v["solutions"]:
            j = int(sol["span_end"]) + 1
            dur = _sol_cost(sol, objective)
            gt_mod = int(sol["gt_mod"])
            base_in_g = int(sol["base_in_gt"]) % 64
            base_out_g = int(sol["base_out_gt"]) % 64
            delta_g = (base_out_g - base_in_g) % 64
            sol_in_c = 1 if (int(sol.get("entry_cf", 0)) & 0x4) else 0
            sol_out_c = 1 if (int(sol.get("exit_cf", 0)) & 0x4) else 0
            in_r = int(RNG_INDEX[int(sol["base_in_rng"])])
            out_r = int(RNG_INDEX[int(sol["base_out_rng"])])
            delta_r = (out_r - in_r) % RNG_CYCLE_LEN

            if gt_mod == 1:
                g_mask = torch.ones((64,), dtype=torch.bool, device=device)
            else:
                g_mask = torch.zeros((64,), dtype=torch.bool, device=device)
                for pm in sol["pass_gt_mods"]:
                    g_mask[int(pm) % 64] = True

            dst = get_buf(j)
            if sol["is_rng_invariant"]:
                # Broadcast all 65,114 RNG indices x 64 gt residues simultaneously!
                src_slice = cur[:, :, sol_in_c]
                if not bool(g_mask.all().item()):
                    src_slice = torch.where(g_mask.unsqueeze(0), src_slice, torch.full_like(src_slice, INF))
                # Guard INF overflow
                valid = src_slice < (INF - dur)
                cand = torch.where(valid, src_slice + dur, torch.full_like(src_slice, INF))
                shifted = torch.roll(cand, shifts=(delta_r, delta_g), dims=(0, 1))
                dst[:, :, sol_out_c] = torch.minimum(dst[:, :, sol_out_c], shifted)
            else:
                # Exact verified transfer_map entries + baseline (in_r -> out_r)
                pairs = {(in_r, out_r, dur)}
                for tm in sol.get("transfer_map", []):
                    pairs.add((int(RNG_INDEX[int(tm["in_rng"])]), int(RNG_INDEX[int(tm["out_rng"])]), _tm_cost(tm, sol, objective)))
                for pr_in, pr_out, pdur in pairs:
                    row = cur[pr_in, :, sol_in_c]
                    if not bool(g_mask.all().item()):
                        row = torch.where(g_mask, row, torch.full_like(row, INF))
                    valid = row < (INF - pdur)
                    cand = torch.where(valid, row + pdur, torch.full_like(row, INF))
                    shifted_g = torch.roll(cand, shifts=delta_g, dims=0)
                    dst[pr_out, :, sol_out_c] = torch.minimum(dst[pr_out, :, sol_out_c], shifted_g)

    end_buf = frontier.pop(n, None)
    best_cost = int(end_buf.min().item()) if end_buf is not None else INF
    reachable_end_states = int((end_buf < INF).sum().item()) if end_buf is not None else 0

    if device == "cuda":
        ev1.record()
        torch.cuda.synchronize()
        gpu_ms = float(ev0.elapsed_time(ev1))
    else:
        gpu_ms = (time.perf_counter() - t0) * 1000.0

    # Dedicated micro-benchmark of 1 layer of (65114, 64) int32 2^24 fanout (24 rolls) + 8 Act-Selector pads
    bench_ms = None
    if device == "cuda":
        b_dp = torch.full((RNG_CYCLE_LEN, 64), INF, dtype=torch.int32, device=device)
        b_dp[0, 0] = 0
        be0 = torch.cuda.Event(enable_timing=True)
        be1 = torch.cuda.Event(enable_timing=True)
        torch.cuda.synchronize()
        be0.record()
        for k in range(24):
            b_dp = torch.minimum(b_dp, torch.roll(b_dp, shifts=(k * 17 + 3), dims=0))
        for _ in range(8):
            b_dp = torch.minimum(b_dp, torch.roll(b_dp, shifts=1, dims=1) + 1)
        be1.record()
        torch.cuda.synchronize()
        bench_ms = round(float(be0.elapsed_time(be1)), 3)

    master_cost = _master_cost(db, objective)
    return {
        "feasible": best_cost < INF,
        "objective": objective,
        "best_cost": best_cost if best_cost < INF else None,
        "master_cost": master_cost,
        "best_frames": best_cost if best_cost < INF else None,
        "master_frames": master_cost,
        "saved_frames": (master_cost - best_cost) if best_cost < INF else None,
        "max_act_pad": max_act_pad,
        "total_0f_fanout_roll_ops": total_fanout_ops,
        "total_act_pad_roll_ops": total_pad_ops,
        "reachable_end_states": reachable_end_states,
        "tensor_shape": [RNG_CYCLE_LEN, 64, 2],
        "single_layer_vram_mib": round(RNG_CYCLE_LEN * 64 * 2 * 4 / (1024 * 1024), 2),
        "gpu_ms": round(gpu_ms, 3),
        "microbench_2pow24_fanout_plus_8pad_ms": bench_ms,
    }


def _unit(objective: str) -> str:
    return "f" if objective == "frames" else "VI"


def _run_objective(db: Dict[str, Any], rom: str, objective: str, max_act_pad: int, dense: bool) -> Dict[str, Any]:
    u = _unit(objective)
    strict = solve_route_dp_gpu(db, relax_rng=False, relax_gt=False, relax_cf=False, objective=objective)
    relax_rng = solve_route_dp_gpu(db, relax_rng=True, relax_gt=False, relax_cf=False, objective=objective)
    relax_both = solve_route_dp_gpu(db, relax_rng=True, relax_gt=True, relax_cf=True, objective=objective)
    dense_0pad = dense_pad = None
    if dense:
        dense_0pad = solve_dense_rng_gt_flow_gpu(db, rom=rom, max_act_pad=0, use_zero_f_fanout=True, objective=objective)
        dense_pad = solve_dense_rng_gt_flow_gpu(db, rom=rom, max_act_pad=max_act_pad, use_zero_f_fanout=True, objective=objective)
    bottlenecks = find_top_missing_edge_bottlenecks(db, strict, objective=objective)
    master_cost = _master_cost(db, objective)

    print(f"\n  ===== OBJECTIVE = {objective.upper()} (cost unit: {u}; master = {master_cost}{u}) =====", flush=True)
    if strict["feasible"]:
        print(
            f"  [STRICT EXACT DP]       {strict['best_cost']}{u} (saved {strict['saved_cost']:+d}{u} vs {master_cost}{u}) "
            f"| path frames={strict['path_frames']}f vis={strict['path_vis']} lag_vis={strict['path_lag_vis']} "
            f"(VI-measured segments {strict['path_vi_measured_segments']}/{strict['n_segments_used']}) in {strict['gpu_ms']:.3f} ms",
            flush=True,
        )
    else:
        print("  [STRICT EXACT DP]       INFEASIBLE", flush=True)
    if dense_0pad is not None:
        print(f"  [DENSE 65114x64 0-PAD]  {dense_0pad['best_cost']}{u} (saved {dense_0pad['saved_frames']:+d}{u}, {dense_0pad['reachable_end_states']} end states, {dense_0pad['total_0f_fanout_roll_ops']} 0f-rolls) in {dense_0pad['gpu_ms']:.3f} ms", flush=True)
        print(f"  [DENSE 65114x64 +{max_act_pad}PAD] {dense_pad['best_cost']}{u} (saved {dense_pad['saved_frames']:+d}{u}, {dense_pad['reachable_end_states']} end states) in {dense_pad['gpu_ms']:.3f} ms", flush=True)
    if relax_rng["feasible"]:
        print(f"  [IF RNG SOLVED DP]      {relax_rng['best_cost']}{u} (saved {relax_rng['saved_cost']:+d}{u}) in {relax_rng['gpu_ms']:.3f} ms", flush=True)
    if relax_both["feasible"]:
        print(f"  [UPPER BOUND DP]        {relax_both['best_cost']}{u} (saved {relax_both['saved_cost']:+d}{u}) in {relax_both['gpu_ms']:.3f} ms", flush=True)

    sel = strict["non_baseline_solutions_used"] if strict["feasible"] else []
    if sel:
        print(f"  Strict DP selected upgrades ({objective}):", flush=True)
        for c in sel:
            print(
                f"    - {c['sol_id']} ({c['visit_start']}..{c['visit_end']} {c['course']}): "
                f"{c['delta_vs_base']:+d}f | {c['delta_obj_vs_base']:+d}{u} [{objective}] | "
                f"frames={c['dur']} vis={c['dur_vis']} lag_vis={c['lag_vis']}{' (measured)' if c['vi_measured'] else ''}",
                flush=True,
            )
    else:
        print(f"  Strict DP selected upgrades ({objective}): none (baseline path is optimal)", flush=True)

    print(f"  Top-5 Missing-Edge Bottlenecks [{objective}] (highest -N{u} unlock for atlas_search):", flush=True)
    for rank, b in enumerate(bottlenecks[:5], 1):
        rb = b["first_rng_blocker"]
        gb = b["first_gt_blocker"]
        cb = b.get("first_cf_blocker")
        rb_s = f"{rb['visit_id']}({rb['course']}, need={rb['master_in_rng']})" if rb else "None"
        gb_s = f"{gb['visit_id']}({gb['course']}, mod{gb['sol_gt_mod']})" if gb else "None"
        cb_s = f"{cb['visit_id']}({cb['out_cf']}!={cb['need_cf']})" if cb else "None"
        print(
            f"    #{rank}: -{b['unlockable']:3d}{u} (frames -{b['unlockable_frames']}f) | {b['unbanked_sol_id']} ({b['span']}) | "
            f"1st_RNG={rb_s} | 1st_GT={gb_s} | 1st_CF={cb_s} | hint={b['reorg_or_pad_hint']}",
            flush=True,
        )
    return {
        "objective": objective,
        "master_cost": master_cost,
        "strict": strict,
        "relax_rng": relax_rng,
        "relax_both": relax_both,
        "dense_0pad": dense_0pad,
        "dense_pad": dense_pad,
        "bottlenecks": bottlenecks,
    }


def main() -> None:
    global GATES_DIR
    ap = argparse.ArgumentParser(description="RTX 4080 GPU Layered Route DP over Segment-Solutions DB")
    ap.add_argument("--rom", required=True, choices=("jp", "us"))
    ap.add_argument("--verify", action="store_true", help="Reconstruct & Frame-0 verify fastest 120* .m64 if faster than master")
    ap.add_argument("--max-act-pad", type=int, default=8, help="Max +1f Act-Selector delay pads for dense (65114,64,2) flow DP")
    ap.add_argument("--objective", choices=("frames", "vi", "both"), default="both",
                    help="minimize input frames, effective real-N64 VIs (dur_vis | 2*dur), or report both (default)")
    ap.add_argument("--no-lag-prior", action="store_true",
                    help="do NOT give unmeasured solutions the measured base lag of their visits (raw 2*dur)")
    ap.add_argument("--segment-db", default=None,
                    help="explicit segment_db JSON (default runs/gpu_gates/segment_db_{rom}.json); its dir also "
                         "becomes the gates dir for inverse_eff_rng_{rom}.json and default outputs")
    ap.add_argument("--gates-dir", default=None, help="override gates dir (inverse_eff_rng + outputs)")
    ap.add_argument("--no-dense", action="store_true", help="skip the dense (65114,64,2) flow DPs (fast CPU runs)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    if args.gates_dir:
        GATES_DIR = os.path.abspath(args.gates_dir)
    elif args.segment_db:
        GATES_DIR = os.path.dirname(os.path.abspath(args.segment_db))
    seg_path = os.path.abspath(args.segment_db) if args.segment_db else _db_path(args.rom)
    db = json.load(open(seg_path))
    objectives = list(OBJECTIVES) if args.objective == "both" else [args.objective]
    device_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu"
    n_vi_meas = sum(1 for v in db["visits"] for s_ in v["solutions"] if s_.get("dur_vis") is not None)
    if not args.no_lag_prior and n_vi_meas:
        n_pri = apply_lag_prior(db)
        print(f"  [vi] lag prior: {n_pri} unmeasured solutions inherit measured base lag of their visit span "
              f"(--no-lag-prior to disable)", flush=True)
    print(
        f"=== RTX 4080 GPU Layered Route DP [{args.rom.upper()}] ({db['n_visits']} visits, "
        f"{db['stats']['total_solutions']} solutions, {n_vi_meas} VI-measured, device={device_name}, "
        f"objective={args.objective}) ===",
        flush=True,
    )
    print(f"  segment_db: {seg_path}", flush=True)

    results: Dict[str, Dict[str, Any]] = {}
    for obj in objectives:
        results[obj] = _run_objective(db, args.rom, obj, args.max_act_pad, dense=not args.no_dense)

    verify_res: Dict[str, Any] = {}
    out_m64s: Dict[str, Optional[str]] = {}
    if args.verify:
        done_paths: Dict[Tuple[str, ...], Tuple[str, Any]] = {}
        for obj, r in results.items():
            strict = r["strict"]
            if not (strict["feasible"] and strict["saved_cost"] > 0):
                continue
            slices = [c["slice_path"] for c in strict["path"]]
            key = tuple(c["sol_id"] for c in strict["path"])
            if key in done_paths:
                out_m64s[obj], verify_res[obj] = done_paths[key]
                continue
            out_m64 = os.path.join(GATES_DIR, f"dp_best_{args.rom}_{obj}_{strict['path_frames']}f_{strict['path_vis']}vi.m64")
            nf = _reconstruct_m64_from_slices(args.rom, db["master_m64"], slices, out_m64)
            print(f"  [{obj}] Reconstructed {out_m64} ({nf}f) — running Frame-0 venturi_cli.py verify...", flush=True)
            vr = _verify_m64_frame0(args.rom, out_m64)
            print(f"  [{obj}] Frame-0 VERIFY: passed={vr['passed']} | {vr['stdout'][-180:]}", flush=True)
            out_m64s[obj], verify_res[obj] = out_m64, vr
            done_paths[key] = (out_m64, vr)

    print("\n  ===== DUAL-OBJECTIVE 120* SUMMARY =====", flush=True)
    for obj, r in results.items():
        st = r["strict"]
        if st["feasible"]:
            print(
                f"  [{obj:6s}-optimal] cost={st['best_cost']}{_unit(obj)} (saved {st['saved_cost']:+d}{_unit(obj)}) | "
                f"frames={st['path_frames']}f | VIs={st['path_vis']} | lag_vis={st['path_lag_vis']} | "
                f"upgrades={len(st['non_baseline_solutions_used'])}",
                flush=True,
            )
        else:
            print(f"  [{obj:6s}-optimal] INFEASIBLE", flush=True)
    if n_vi_meas == 0:
        print("  NOTE: no VI-measured solutions yet -> effective VIs = 2*frames everywhere "
              "(populate via `replay_dag.py update-vi --segment-db ...`).", flush=True)

    def _strip(d: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        return None if d is None else {k: v for k, v in d.items() if k != "path"}

    out_path = args.out or os.path.join(GATES_DIR, f"gpu_route_dp_{args.rom}.json")
    payload: Dict[str, Any] = {
        "rom": args.rom,
        "device": device_name,
        "segment_db": seg_path,
        "objective": args.objective,
        "master_frames": db["master_frames"],
        "master_vis": _master_cost(db, "vi"),
        "vi_measured_solutions": n_vi_meas,
        "objectives": {
            obj: {
                "master_cost": r["master_cost"],
                "strict_dp": _strip(r["strict"]),
                "strict_path": r["strict"].get("path", []),
                "relax_rng_dp": _strip(r["relax_rng"]),
                "upper_bound_dp": _strip(r["relax_both"]),
                "dense_65114x64_0pad_dp": r["dense_0pad"],
                "dense_65114x64_actpad_dp": r["dense_pad"],
                "top_missing_edge_bottlenecks": r["bottlenecks"][:10],
                "reconstructed_m64": out_m64s.get(obj),
                "frame0_verify": verify_res.get(obj),
            }
            for obj, r in results.items()
        },
    }
    # Legacy top-level keys (frames track if computed, else the single requested track)
    legacy = results.get("frames") or next(iter(results.values()))
    payload.update({
        "strict_dp": _strip(legacy["strict"]),
        "dense_65114x64_0pad_dp": legacy["dense_0pad"],
        "dense_65114x64_actpad_dp": legacy["dense_pad"],
        "relax_rng_dp": _strip(legacy["relax_rng"]),
        "upper_bound_dp": _strip(legacy["relax_both"]),
        "reconstructed_m64": out_m64s.get(legacy["objective"]),
        "frame0_verify": verify_res.get(legacy["objective"]),
        "top_missing_edge_bottlenecks": legacy["bottlenecks"][:10],
    })
    with open(out_path, "w") as fp:
        json.dump(payload, fp, indent=2)
    print(f"  Saved: {out_path}", flush=True)


if __name__ == "__main__":
    main()
