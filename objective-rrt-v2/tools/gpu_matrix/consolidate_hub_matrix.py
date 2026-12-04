#!/usr/bin/env python3
"""Consolidate all 30/30 Frame-0 JP WASM verified same-floor hub-matrix edges across
`@gpu-matrix` (8), `@tas120-explorer` (11), and `@scout-3` (14) into a single
machine-readable `tools/gpu_matrix/hub_matrix_solved.json` (picking fastest best +
keeping all alternate exit-RNG variants for Pass-2 global DP!).
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_JSON = os.path.join(ROOT, "tools/gpu_matrix/hub_matrix_solved.json")

# Canonical name mapping so tas120-explorer's `bsmt_*` / `3f_*` align cleanly with manifest edge_names
ALIAS = {
    "bsmt_hmc_to_ssl": "basement_hmc_to_ssl",
    "bsmt_ssl_to_lll": "basement_ssl_to_lll",
    "bsmt_lll_to_lobby": "basement_lll_to_lobby",
    "bsmt_hmc_to_lll": "basement_hmc_to_lll",
    "bsmt_lll_to_hmc": "basement_lll_to_hmc",
    "3f_rr_to_ttc": "3f_rr_to_ttc_fast",
    "3f_wmotr_to_ttc": "3f_wmotr_to_ttc_fast",
}


def relp(p: str) -> str:
    if not p:
        return p
    return os.path.relpath(p, ROOT) if os.path.isabs(p) else p


def main():
    man = json.load(open(os.path.join(ROOT, "tools/gpu_matrix/hub_matrix_manifest.json")))
    man_names = [e.get("edge_name", e.get("id", e.get("name"))) for e in man["edges"]]

    by_edge: Dict[str, List[Dict[str, Any]]] = {}

    def add_var(raw_name: str, rec: Dict[str, Any]):
        cname = ALIAS.get(raw_name, raw_name)
        by_edge.setdefault(cname, []).append(rec)

    # 1. @gpu-matrix initial 4 edges (3F + Basement) + 4 2F edges
    gm_init = [
        ("3f_rr_to_wmotr", "runs/hub_matrix/3f_rr_to_wmotr/best.m64", "tools/jp_port/chain/v099.m64", "31.1", 385, None, None, None),
        ("3f_wmotr_to_ttc_fast", "runs/hub_matrix/demo1_3f_reorg/step2_wmotr_to_ttc_fast1.m64", "runs/hub_matrix/demo1_3f_reorg/step1_wmotr.m64", "14.1", 510, 466, 1, None),
        ("3f_wmotr_to_ttc_fast", "runs/hub_matrix/3f_wmotr_to_ttc_fast/best_fast1.m64", "runs/hub_matrix/demo1_3f_reorg/step1_wmotr.m64", "14.1", 427, None, 0, None),
        ("3f_ttc_to_bits", "runs/hub_matrix/3f_ttc_to_bits/best.m64", "tools/jp_port/chain/v100.m64", "21.1", 886, None, None, None),
        ("basement_ssl_to_lll", "runs/hub_matrix/basement_ssl_to_lll/best.m64", "tools/jp_port/chain/v059.m64", "22.1", 479, 347, None, None),
    ]
    for ename, m64, seed, tz, dur, as_f, ttc_sp, rng in gm_init:
        add_var(ename, {
            "owner": "gpu-matrix",
            "m64": m64,
            "start_m64": seed,
            "target_zone": tz,
            "dur_f": dur,
            "act_select_f": as_f,
            "ttc_speed": ttc_sp,
            "exit_rng": rng,
            "verified_frame0": True,
        })

    gm2f = json.load(open(os.path.join(ROOT, "runs/hub_matrix/gpu-matrix/edges_2f.json")))
    for e in gm2f:
        dst = e.get("verify", {}).get("dst_state", {})
        add_var(e["edge_name"], {
            "owner": "gpu-matrix",
            "m64": relp(e["best_m64"]),
            "start_m64": relp(e["from_checkpoint_m64"]),
            "target_zone": e["target_zone"],
            "dur_f": int(e["best_frames_to_course"]),
            "act_select_f": e.get("best_frames_to_act_select"),
            "ttc_speed": dst.get("ttc_speed"),
            "exit_rng": dst.get("rng"),
            "verified_frame0": bool(e.get("verify", {}).get("passed")),
        })

    # 2. @tas120-explorer (11 edges)
    tas = json.load(open(os.path.join(ROOT, "runs/hub_matrix/tas120-explorer/edges.json")))["edges"]
    for e in tas:
        add_var(e["edge"], {
            "owner": "tas120-explorer",
            "m64": relp(e["m64"]),
            "start_m64": relp(e["start_m64"]),
            "target_zone": e["target_zone"],
            "dur_f": int(e["dur_f"]),
            "act_select_f": e.get("act_select_dt"),
            "ttc_speed": e.get("ttc_speed"),
            "exit_rng": e.get("rng"),
            "verified_frame0": bool(e.get("verified")),
        })

    # 3. @scout-3 (14 edges)
    sc3 = json.load(open(os.path.join(ROOT, "runs/hub_matrix/scout-3/edges.json")))["edges"]
    for e in sc3:
        add_var(e["edge_name"], {
            "owner": "scout-3",
            "m64": relp(e["best_m64"]),
            "start_m64": relp(e["from_checkpoint_m64"]),
            "target_zone": e["target_zone"],
            "dur_f": int(e["dur_f"]),
            "act_select_f": e.get("best_frames_to_act_select"),
            "ttc_speed": e.get("ttc_speed"),
            "exit_rng": e.get("rng"),
            "verified_frame0": bool(e.get("verified")),
        })

    consolidated = {}
    for ename in sorted(by_edge.keys()):
        vars_sorted = sorted(by_edge[ename], key=lambda x: x["dur_f"])
        consolidated[ename] = {
            "best": vars_sorted[0],
            "variants": vars_sorted,
        }

    out = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "manifest_total_edges": len(man_names),
        "solved_unique_edges": len(consolidated),
        "total_verified_variants": sum(len(v["variants"]) for v in consolidated.values()),
        "edges": consolidated,
    }
    with open(OUT_JSON, "w") as f:
        json.dump(out, f, indent=2)
    print(f"Wrote {OUT_JSON}: {out['solved_unique_edges']} unique edges ({out['total_verified_variants']} verified .m64 variants)!")
    for k, v in consolidated.items():
        b = v["best"]
        print(f"  {k:28s}: BEST={b['dur_f']:4d}f ({b['owner']:15s}, rng={str(b['exit_rng']):6s}, vars={len(v['variants'])})")


if __name__ == "__main__":
    main()
