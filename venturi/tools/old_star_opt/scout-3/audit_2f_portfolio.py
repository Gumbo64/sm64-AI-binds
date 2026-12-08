#!/usr/bin/env python3
"""Standalone Frame-0 JP WASM verification & #211 coverage audit for all scout-3 #232 2F deliverables:
  1. V075 THI:S2      -> runs/old_star_opt/scout-3/v075_thi_s2_opt.m64 (from chain/v074.m64, +80f; + -1f aligned 520f verbatim tail!)
  2. V080 THI:S6      -> runs/old_star_opt/scout-3/v080_thi_s6_wiggler_opt.m64 (from chain/v078.m64, -21f SUB-ZERO!!)
  3. V087 WDW:S3      -> runs/old_star_opt/scout-3/v087_wdw_s3_opt.m64 (from chain/v086.m64, +1f total / +0f in-course!)
  4. V087 WDW:S3 (v88)-> runs/old_star_opt/scout-3/v087_wdw_s3_from_v088_opt.m64 (from chain/v088.m64, +1f total!)
Writes runs/old_star_opt/scout-3/portfolio_2f.json for @gpu-matrix ingestion."""
from __future__ import annotations

import ctypes
import json
import os
import random
import struct
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3")
import jp_core
import solve_v087_wdw_s3 as sv87
import solve_v080_wiggler as sv80
import solve_v075_thi_s2 as sv75

JP_ROM = sv87.JP_ROM
US_M64 = sv87.US_M64
CHAIN = sv87.CHAIN
OUT_DIR = sv87.OUT_DIR


def eval_cov_generic(gen_jp, m64_path: str, snap_frame: int, expect_stars: int, n_trials: int = 20):
    _, mp = jp_core.load_m64(m64_path)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in mp[:snap_frame]:
        g.step_game(p)
    snap = jp_core.dump_mutable(gen_jp, g)
    tail = mp[snap_frame:]
    rp, rgp = 0, 0
    rr = random.Random(42)
    for _ in range(n_trials):
        jp_core.restore_mutable(gen_jp, g, snap)
        ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rr.randrange(65536)
        for p in tail:
            g.step_game(p)
            if sj.level == 6 and sj.area == 2:
                break
        if sj.level == 6 and sj.area == 2 and sj.stars == expect_stars:
            rp += 1

        jp_core.restore_mutable(gen_jp, g, snap)
        ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rr.randrange(65536)
        ga = sj.base + jp_core.JP["gGlobalTimer"]
        ctypes.c_uint32.from_address(ga).value = (ctypes.c_uint32.from_address(ga).value + rr.randint(1, 63)) & 0xFFFFFFFF
        for p in tail:
            g.step_game(p)
            if sj.level == 6 and sj.area == 2:
                break
        if sj.level == 6 and sj.area == 2 and sj.stars == expect_stars:
            rgp += 1
    return rp, rgp


def main():
    gen_jp = jp_core.SM64GameGenerator.from_file(JP_ROM)
    _, us_pads = jp_core.load_m64(US_M64)

    # 1. V075 THI:S2
    p75 = f"{OUT_DIR}/v075_thi_s2_opt.m64"
    s74 = f"{CHAIN}/v074.m64"
    v75 = sv75.verify_v075_frame0(p75, s74)
    rp75, rgp75 = eval_cov_generic(gen_jp, p75, v75["first_a1"], 78, n_trials=20)
    print(f"[V075 THI:S2] VERIFY={v75} cov=rng:{rp75}/20 rng+gt:{rgp75}/20", flush=True)

    # Save V075 aligned -1f (520f) verbatim tail JSON + sample passing (rng, dgt) basin for @gpu-matrix Pass-2!
    aligned_tail = list(us_pads[92660:92660 + 82]) + list(us_pads[92660 + 83:93181])
    _, sp74 = jp_core.load_m64(s74)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in sp74: g.step_game(p)
    for p in aligned_tail[:43]: g.step_game(p)
    snap_a1 = jp_core.dump_mutable(gen_jp, g)
    rr = random.Random(42)
    pass_rng, pass_rg = 0, 0
    for _ in range(40):
        jp_core.restore_mutable(gen_jp, g, snap_a1)
        ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rr.randrange(65536)
        for p in aligned_tail[43:]:
            g.step_game(p)
            if sj.level == 6 and sj.area == 2: break
        if sj.level == 6 and sj.area == 2 and sj.stars == 78: pass_rng += 1
        jp_core.restore_mutable(gen_jp, g, snap_a1)
        ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rr.randrange(65536)
        ga = sj.base + jp_core.JP["gGlobalTimer"]
        ctypes.c_uint32.from_address(ga).value = (ctypes.c_uint32.from_address(ga).value + rr.randint(1, 63)) & 0xFFFFFFFF
        for p in aligned_tail[43:]:
            g.step_game(p)
            if sj.level == 6 and sj.area == 2: break
        if sj.level == 6 and sj.area == 2 and sj.stars == 78: pass_rg += 1
    tail_json_path = f"{OUT_DIR}/v075_aligned_520_tail.json"
    with open(tail_json_path, "w") as f:
        json.dump(
            {
                "visit": "V075",
                "course": "THI:S2",
                "us_window": [92660, 93180],
                "us_dur": 521,
                "jp_dur": len(aligned_tail),
                "delta_vs_us": len(aligned_tail) - 521,
                "note": "JP exits ACT_SPAWN_NO_SPIN_LANDING (0x1325) at rel=81 vs US rel=82; dropping 1 frame at rel=82 aligns Slope BLJ verbatim at 520f (-1f SUB-ZERO!).",
                "basin_40trials": {"rng": f"{pass_rng}/40", "rng_gt": f"{pass_rg}/40"},
                "pads": [[p.button, p.stick_x, p.stick_y] for p in aligned_tail],
            },
            f,
        )
    print(f"[V075 -1f ALIGNED 520f TAIL] saved {tail_json_path} basin_40=rng:{pass_rng}/40 rng+gt:{pass_rg}/40", flush=True)

    # 2. V080 THI:S6 (Wiggler)
    p80 = f"{OUT_DIR}/v080_thi_s6_wiggler_opt.m64"
    s78 = f"{CHAIN}/v078.m64"
    v80 = sv80.verify_v080_frame0(p80, s78)
    rp80, rgp80 = eval_cov_generic(gen_jp, p80, v80["first_a2"], 80, n_trials=20)
    print(f"[V080 THI:S6] VERIFY={v80} cov=rng:{rp80}/20 rng+gt:{rgp80}/20", flush=True)

    # 3. V087 WDW:S3 (from chain/v086)
    p87 = f"{OUT_DIR}/v087_wdw_s3_opt.m64"
    s86 = f"{CHAIN}/v086.m64"
    v87 = sv87.verify_v087_frame0(p87, s86, expected_stars=86, expected_wdw_bit=0x04)
    rp87, rgp87 = eval_cov_generic(gen_jp, p87, v87["first_a2"], 86, n_trials=20)
    print(f"[V087 WDW:S3 (v086)] VERIFY={v87} cov=rng:{rp87}/20 rng+gt:{rgp87}/20", flush=True)

    # 4. V087 WDW:S3 (from chain/v088, backup variant)
    p87b = f"{OUT_DIR}/v087_wdw_s3_from_v088_opt.m64"
    s88 = f"{CHAIN}/v088.m64"
    v87b = sv87.verify_v087_frame0(p87b, s88, expected_stars=87, expected_wdw_bit=0x04)
    rp87b, rgp87b = eval_cov_generic(gen_jp, p87b, v87b["first_a2"], 87, n_trials=20)
    print(f"[V087 WDW:S3 (v088)] VERIFY={v87b} cov=rng:{rp87b}/20 rng+gt:{rgp87b}/20", flush=True)

    assert v75["passed"] and v80["passed"] and v87["passed"] and v87b["passed"], "AUDIT FAILED!"

    portfolio = {
        "agent": "scout-3",
        "assignment": "#232 (2F exact reconvergence + Wiggler boss dialog save)",
        "rom": "baserom.jp.z64",
        "visits": [
            {
                "visit": "V075",
                "course": "THI:S2",
                "status": "PASS",
                "m64": "runs/old_star_opt/scout-3/v075_thi_s2_opt.m64",
                "prefix_m64": "tools/jp_port/chain/v074.m64",
                "prefix_match": v75["prefix_match"],
                "len": v75["len"],
                "visit_dur": v75["visit_dur"],
                "us_dur": 521,
                "delta_vs_us": v75["delta_vs_us_521"],
                "stars": v75["stars"],
                "course_mask": v75["thi_mask"],
                "exit_pos": v75["exit_pos"],
                "exit_act": v75["exit_act"],
                "exit_rng": v75["exit_rng"],
                "rng_coverage": f"{rp75}/20",
                "rng_gt_coverage": f"{rgp75}/20",
                "pass2_aligned_subzero_tail": "runs/old_star_opt/scout-3/v075_aligned_520_tail.json",
                "pass2_aligned_delta": -1,
                "pass2_aligned_basin_40": {"rng": f"{pass_rng}/40", "rng_gt": f"{pass_rg}/40"},
            },
            {
                "visit": "V080",
                "course": "THI:S6 (Wiggler)",
                "status": "PASS_SUBZERO",
                "m64": "runs/old_star_opt/scout-3/v080_thi_s6_wiggler_opt.m64",
                "prefix_m64": "tools/jp_port/chain/v078.m64",
                "prefix_match": v80["prefix_match"],
                "len": v80["len"],
                "visit_dur": v80["visit_dur"],
                "us_dur": 1366,
                "delta_vs_us": v80["delta_vs_us_1366"],
                "stars": v80["stars"],
                "course_mask": v80["thi_mask"],
                "exit_pos": v80["exit_pos"],
                "exit_act": v80["exit_act"],
                "exit_rng": v80["exit_rng"],
                "rng_coverage": f"{rp80}/20",
                "rng_gt_coverage": f"{rgp80}/20",
            },
            {
                "visit": "V087",
                "course": "WDW:S3",
                "status": "PASS",
                "m64": "runs/old_star_opt/scout-3/v087_wdw_s3_opt.m64",
                "prefix_m64": "tools/jp_port/chain/v086.m64",
                "prefix_match": v87["prefix_match"],
                "len": v87["len"],
                "visit_dur": v87["visit_dur"],
                "in_course_dur": v87["in_course_dur"],
                "us_dur": 919,
                "delta_vs_us": v87["delta_vs_us_919"],
                "delta_in_course": v87["delta_ic_vs_876"],
                "stars": v87["stars"],
                "course_mask": v87["wdw_mask"],
                "exit_pos": v87["exit_pos"],
                "exit_act": v87["exit_act"],
                "exit_rng": v87["exit_rng"],
                "rng_coverage": f"{rp87}/20",
                "rng_gt_coverage": f"{rgp87}/20",
                "alt_from_v088_m64": "runs/old_star_opt/scout-3/v087_wdw_s3_from_v088_opt.m64",
                "alt_from_v088_delta": v87b["delta_vs_us_919"],
                "alt_from_v088_cov": f"rng:{rp87b}/20 rng+gt:{rgp87b}/20",
            },
        ],
    }
    out_j = f"{OUT_DIR}/portfolio_2f.json"
    with open(out_j, "w") as f:
        json.dump(portfolio, f, indent=2)
    print(f"\nALL 4 DELIVERABLES FRAME-0 VERIFIED! Wrote {out_j}", flush=True)


if __name__ == "__main__":
    main()
