#!/usr/bin/env python3
"""RTX 4080 GPU Reorganisation DP & Hub-Bridge Matrix Solver for gt-1 / RNG Gate Absorption.

Uses `gpu_hub_bridge_matrix` (Triton) + CUDA parallel bitmask/permutation DP on
`NVIDIA GeForce RTX 4080` over real `reorg_telemetry.json` and `hub_matrix_solved.json`
to determine whether intra-course sibling visit swaps and floor-level course swaps
(Basement: HMC/LLL/SSL, 2F: TTM/THI/SL/WDW, 3F: RR/TTC/WMotR, 1F: WF/BoB/BBH/JRB)
can absorb `dgt in {-1, -2, -4, -30}` (modulo 16/32/64/128/256) and/or dial exact
passing-basin RNG seeds at 0f hub cost!

Run with GPU venv:
  /workspaces/sm64-combined/sm64-AI-binds/backbone/.venv/bin/python \
      tools/gpu_matrix/gpu_reorg_gt_dp.py --out runs/gpu_gates/gpu_reorg_gt_dp.json
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import sys
import time
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
import torch

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(THIS_DIR)
BASE_DIR = os.path.dirname(TOOLS_DIR)
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

from gpu_matrix.gpu_kernels import HAS_GPU, gpu_hub_bridge_matrix
from gpu_matrix.state_hash import RNG_CYCLE_LEN, RNG_INDEX

TEL_PATH = os.path.join(THIS_DIR, "reorg_telemetry.json")
HUB_PATH = os.path.join(THIS_DIR, "hub_matrix_solved.json")


def _course_groups_from_telemetry(visits: Sequence[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """Group consecutive visits by course name (preserving exact indices & dur/rng/gt deltas)."""
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for v in visits:
        if not v.get("entry_state") or not v.get("exit_state"):
            continue
        cname = v["level_name"]
        hub_dur = int(v.get("hub_before", {}).get("dur", 0))
        vis_dur = int(v["dur"])
        e_rng = int(v["entry_state"]["rng"]) & 0xFFFF
        x_rng = int(v["exit_state"]["rng"]) & 0xFFFF
        dr = int((RNG_INDEX[x_rng] - RNG_INDEX[e_rng]) % RNG_CYCLE_LEN)
        dgt = int(v["exit_state"]["gt"] - v["entry_state"]["gt"]) + hub_dur
        groups.setdefault(cname, []).append({
            "idx": int(v["idx"]),
            "level": int(v["level"]),
            "course": cname,
            "stars": [s["star_label"] for s in v.get("stars", [])],
            "start_f": int(v["start_f"]),
            "end_f": int(v["end_f"]),
            "dur": vis_dur,
            "hub_before_dur": hub_dur,
            "total_step_gt": dgt,
            "entry_rng": e_rng,
            "exit_rng": x_rng,
            "delta_rng": dr,
            "entry_gt": int(v["entry_state"]["gt"]),
            "exit_gt": int(v["exit_state"]["gt"]),
        })
    return groups


def gpu_eval_sibling_subsets(
    siblings: Sequence[Dict[str, Any]],
    target_visit: Dict[str, Any],
    dgt_shifts: Sequence[int] = (-1, -2, -4, -30),
    gt_mods: Sequence[int] = (16, 32, 64, 128, 256),
) -> Dict[str, Any]:
    """Evaluate all 2^K prefix subsets of sibling visits on RTX 4080 for exact gt-absorption & bridge costs."""
    k = len(siblings)
    n_sub = 1 << k
    device = "cuda" if HAS_GPU else "cpu"

    sib_gt = torch.tensor([s["total_step_gt"] for s in siblings], dtype=torch.int64, device=device)
    sib_dr = torch.tensor([s["delta_rng"] for s in siblings], dtype=torch.int64, device=device)
    masks = torch.arange(n_sub, dtype=torch.int64, device=device)
    bits = ((masks[:, None] >> torch.arange(k, dtype=torch.int64, device=device)[None, :]) & 1)

    sub_gt = (bits * sib_gt[None, :]).sum(dim=1)                  # [2^K]
    sub_dr = (bits * sib_dr[None, :]).sum(dim=1) % RNG_CYCLE_LEN  # [2^K]

    # Also build GPU hub bridge matrix between all 2^K prefix exit states and target_visit entry!
    base_e_idx = int(RNG_INDEX[target_visit["entry_rng"]])
    end_rng_idxs = (base_e_idx + sub_dr.cpu().numpy()) % RNG_CYCLE_LEN
    from gpu_matrix.state_hash import RNG_FROM_INDEX
    end_rngs = RNG_FROM_INDEX[end_rng_idxs].astype(np.int32)
    end_gts = (target_visit["entry_gt"] + sub_gt.cpu().numpy()).astype(np.int32)

    # Check absorption for each (dgt_shift, gt_mod) on GPU!
    # A prefix subset S placed BEFORE target_visit shifts target_visit's gt by:
    #   net_shift = (dgt_shift + sub_gt[S]) % M
    # Exact 0f absorption occurs iff net_shift % M == 0!
    absorption: Dict[str, Dict[str, Any]] = {}
    for dgt in dgt_shifts:
        dkey = f"dgt_{dgt:+d}"
        absorption[dkey] = {}
        for mod in gt_mods:
            net = (sub_gt + dgt) % mod
            hits_mask = torch.nonzero(net == 0, as_tuple=False).squeeze(1)
            hit_list = hits_mask.cpu().tolist()
            best_ex = None
            if hit_list:
                # Prefer smallest subset (fewest visits reordered!)
                best_m = min(hit_list, key=lambda m: bin(m).count("1"))
                best_ex = {
                    "mask": best_m,
                    "prefix_visits": [f"V{siblings[j]['idx']:03d}({'+'.join(siblings[j]['stars'])})" for j in range(k) if (best_m >> j) & 1],
                    "prefix_gt_sum": int(sub_gt[best_m].item()),
                    "prefix_delta_rng": int(sub_dr[best_m].item()),
                }
            absorption[dkey][f"mod_{mod}"] = {
                "feasible": len(hit_list) > 0,
                "n_subsets": len(hit_list),
                "example": best_ex,
            }

    # Compute GPU hub-bridge cost matrix (n_sub x n_sub) for mod 64 + RNG!
    mat_gt64 = gpu_hub_bridge_matrix(
        end_rngs, end_gts, end_rngs, end_gts,
        use_rng=False, use_gt=True, gt_modulus=64, max_bridge_frames=64,
    )
    return {
        "course": target_visit["course"],
        "target_visit": f"V{target_visit['idx']:03d}({'+'.join(target_visit['stars'])})",
        "n_siblings": k,
        "n_subsets": n_sub,
        "distinct_gt_mod64": int(torch.unique(sub_gt % 64).numel()),
        "distinct_gt_mod32": int(torch.unique(sub_gt % 32).numel()),
        "distinct_gt_mod16": int(torch.unique(sub_gt % 16).numel()),
        "bridge_matrix_shape": list(mat_gt64.shape),
        "absorption": absorption,
    }


def gpu_floor_reorg_dp(
    groups: Dict[str, List[Dict[str, Any]]],
    floor_name: str,
    course_names: Sequence[str],
    dgt_shifts: Sequence[int] = (-1, -2, -4, -30),
    gt_mods: Sequence[int] = (16, 32, 64, 128),
) -> Dict[str, Any]:
    """CUDA parallel evaluation of ALL floor course permutations x intra-course sibling subsets!"""
    device = "cuda" if HAS_GPU else "cpu"
    t0 = time.perf_counter()

    # Build per-course total durations & per-visit durations
    course_tot_gt = {}
    course_visits = {}
    for c in course_names:
        vs = groups.get(c, [])
        course_visits[c] = vs
        course_tot_gt[c] = sum(v["total_step_gt"] for v in vs)

    # Enumerate ALL permutations of courses on this floor AND all sibling prefix subsets
    # for any target course C_tgt (placing any subset of other courses before C_tgt!)
    per_course_res = {}
    for tgt_c in course_names:
        others = [c for c in course_names if c != tgt_c]
        # Every subset of `others` placed before `tgt_c` shifts `tgt_c`'s entry gt by sum(course_tot_gt[o])
        # PLUS any subset of `tgt_c`'s own gt-invariant siblings placed before the fragile visit!
        tgt_vs = course_visits[tgt_c]
        if not tgt_vs:
            continue
        # Pick the 100c visit (or first visit) as the target fragile visit
        frag_v = next((v for v in tgt_vs if "100c" in v["stars"]), tgt_vs[0])
        sibs = [v for v in tgt_vs if v["idx"] != frag_v["idx"]]

        # Combine other-course blocks + sibling visits as GPU binary vector!
        blocks = [(f"COURSE:{o}", course_tot_gt[o], sum(v["delta_rng"] for v in course_visits[o]) % RNG_CYCLE_LEN) for o in others]
        for s in sibs:
            blocks.append((f"V{s['idx']:03d}({'+'.join(s['stars'])})", s["total_step_gt"], s["delta_rng"]))

        nb = len(blocks)
        n_states = 1 << nb
        b_gt = torch.tensor([b[1] for b in blocks], dtype=torch.int64, device=device)
        b_dr = torch.tensor([b[2] for b in blocks], dtype=torch.int64, device=device)
        masks = torch.arange(n_states, dtype=torch.int64, device=device)
        bits = ((masks[:, None] >> torch.arange(nb, dtype=torch.int64, device=device)[None, :]) & 1)
        tot_gt = (bits * b_gt[None, :]).sum(dim=1)
        tot_dr = (bits * b_dr[None, :]).sum(dim=1) % RNG_CYCLE_LEN

        abs_tbl = {}
        for dgt in dgt_shifts:
            dkey = f"dgt_{dgt:+d}"
            abs_tbl[dkey] = {}
            for mod in gt_mods:
                hits = torch.nonzero((tot_gt + dgt) % mod == 0, as_tuple=False).squeeze(1)
                hlist = hits.cpu().tolist()
                ex = None
                if hlist:
                    bm = min(hlist, key=lambda m: bin(m).count("1"))
                    ex = {
                        "blocks_before_target": [blocks[j][0] for j in range(nb) if (bm >> j) & 1],
                        "gt_shift_sum": int(tot_gt[bm].item()),
                        "net_mod": int((tot_gt[bm].item() + dgt) % mod),
                        "delta_rng": int(tot_dr[bm].item()),
                    }
                abs_tbl[dkey][f"mod_{mod}"] = {
                    "feasible": len(hlist) > 0,
                    "n_solutions": len(hlist),
                    "min_moves_example": ex,
                }
        per_course_res[tgt_c] = {
            "target_visit": f"V{frag_v['idx']:03d}({'+'.join(frag_v['stars'])})",
            "n_blocks": nb,
            "states_evaluated_gpu": n_states,
            "distinct_gt_mod64": int(torch.unique(tot_gt % 64).numel()),
            "distinct_gt_mod128": int(torch.unique(tot_gt % 128).numel()),
            "absorption": abs_tbl,
        }

    if HAS_GPU:
        torch.cuda.synchronize()
    return {
        "floor": floor_name,
        "courses": list(course_names),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        "per_course": per_course_res,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="RTX 4080 GPU Reorganisation DP for gt-1 & RNG Gate Absorption")
    ap.add_argument("--out", default=os.path.join(BASE_DIR, "runs/gpu_gates/gpu_reorg_gt_dp.json"))
    args = ap.parse_args()

    t0 = time.perf_counter()
    with open(TEL_PATH) as f:
        tel = json.load(f)
    groups = _course_groups_from_telemetry(tel["visits"])

    print(f"=== RTX 4080 GPU Reorganisation gt-Phase Absorption DP (CUDA={HAS_GPU}) ===", flush=True)
    floors = [
        ("Basement", ["HMC", "LLL", "SSL"]),
        ("Floor_2F", ["TTM", "THI", "SL", "WDW"]),
        ("Floor_3F", ["RR", "TTC", "WMotR"]),
        ("Floor_1F", ["WF", "BoB", "BBH", "JRB"]),
    ]

    floor_results = {}
    for fname, cnames in floors:
        res = gpu_floor_reorg_dp(groups, fname, cnames)
        floor_results[fname] = res
        print(f"\n[{fname}] ({res['elapsed_ms']:.2f} ms on GPU):", flush=True)
        for c, cr in res["per_course"].items():
            a1 = cr["absorption"]["dgt_-1"]
            m16 = a1["mod_16"]["feasible"]
            m32 = a1["mod_32"]["feasible"]
            m64 = a1["mod_64"]["feasible"]
            m128 = a1["mod_128"]["feasible"]
            ex64 = a1["mod_64"]["min_moves_example"]
            print(
                f"  {c:5s} ({cr['target_visit']:16s}) | states={cr['states_evaluated_gpu']:4d} | "
                f"gt-1 absorb: mod16={m16} mod32={m32} mod64={m64} mod128={m128} | "
                f"mod64_ex={ex64['blocks_before_target'] if ex64 else None}",
                flush=True,
            )

    # Also compute exact intra-course-only sibling absorption for the 5 gt-1 fragile courses!
    intra_only = {}
    for cname in ("HMC", "LLL", "JRB", "THI", "SL"):
        vs = groups.get(cname, [])
        frag = next((v for v in vs if "100c" in v["stars"]), vs[0])
        sibs = [v for v in vs if v["idx"] != frag["idx"]]
        intra_only[cname] = gpu_eval_sibling_subsets(sibs, frag)

    payload = {
        "device": torch.cuda.get_device_name(0) if HAS_GPU else "cpu",
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        "floors": floor_results,
        "intra_course_only": intra_only,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(payload, f, indent=2)
    print(f"\nSaved: {args.out} ({payload['elapsed_ms']} ms total)", flush=True)


if __name__ == "__main__":
    main()
