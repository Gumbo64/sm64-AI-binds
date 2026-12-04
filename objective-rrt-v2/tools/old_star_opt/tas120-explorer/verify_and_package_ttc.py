#!/usr/bin/env python3
"""Clean temporary workspaces under runs/old_star_opt/tas120-explorer/ttc_exact/,
run standalone Frame-0 JP WASM verification + 10/10 RNG & 10/10 RNG+GT invariance tests
on every TTC deliverable, and write ttc_portfolio.json for @gpu-matrix.
"""
import ctypes
import glob
import json
import os
import random
import shutil
import struct
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator

CHAIN_DIR = os.path.join(BASE, "tools/jp_port/chain")
OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_exact")
PASSING_JSON = os.path.join(BASE, "tools/old_star_opt/tas120-explorer/ttc_passing_rngs.json")
START_F = 145950


def main():
    # Rename v101_s6only_stopped3_raw.m64 -> v101_s6only_stopped3_opt.m64 if present
    s6_raw = os.path.join(OUT_DIR, "v101_s6only_stopped3_raw.m64")
    s6_opt = os.path.join(OUT_DIR, "v101_s6only_stopped3_opt.m64")
    if os.path.exists(s6_raw) and not os.path.exists(s6_opt):
        shutil.copy2(s6_raw, s6_opt)

    # Clean ONLY temporary _work_*, _seed_*, _l6a2_*, *_raw.m64 files
    for pat in ["_work_*", "_seed_*", "_seeds_info.json", "_l6a2_*", "*_raw.m64"]:
        for p in glob.glob(os.path.join(OUT_DIR, pat)):
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            else:
                os.remove(p)

    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, v100 = jc.load_m64(os.path.join(CHAIN_DIR, "v100.m64"))
    assert len(v100) == START_F

    passing_data = json.load(open(PASSING_JSON)) if os.path.exists(PASSING_JSON) else {}

    DELIVERABLES = [
        {
            "variant_id": "v101_100c_s6_slow0_opt",
            "visit_idx": 101,
            "visit_name": "V101 TTC:100c+S6",
            "file": "v101_100c_s6_slow0_opt.m64",
            "speed_mode": "SLOW",
            "expected_spd": 0,
            "target_stars": 97,
            "target_mask": 0x64,
            "us_tot": 1738,
            "us_l14": 1426,
            "is_100c": True,
            "passing_key": None,
        },
        {
            "variant_id": "v101_s6only_stopped3_opt",
            "visit_idx": 101,
            "visit_name": "V101 TTC:S6 (no-100c Pareto)",
            "file": "v101_s6only_stopped3_opt.m64",
            "speed_mode": "STOPPED",
            "expected_spd": 3,
            "target_stars": 96,
            "target_mask": 0x24,
            "us_tot": 1738,
            "us_l14": 1426,
            "is_100c": False,
            "passing_key": None,
        },
        {
            "variant_id": "v102_s4_slow0_opt",
            "visit_idx": 102,
            "visit_name": "V102 TTC:S4",
            "file": "v102_s4_slow0_opt.m64",
            "speed_mode": "SLOW",
            "expected_spd": 0,
            "target_stars": 96,
            "target_mask": 0x0C,
            "us_tot": 713,
            "us_l14": 401,
            "is_100c": False,
            "passing_key": "v102_s4",
        },
        {
            "variant_id": "v103_s1_stopped3_opt",
            "visit_idx": 103,
            "visit_name": "V103 TTC:S1",
            "file": "v103_s1_stopped3_opt.m64",
            "speed_mode": "STOPPED",
            "expected_spd": 3,
            "target_stars": 96,
            "target_mask": 0x05,
            "us_tot": 589,
            "us_l14": 277,
            "is_100c": False,
            "passing_key": "v103_s1",
        },
        {
            "variant_id": "v104_s2_slow0_opt",
            "visit_idx": 104,
            "visit_name": "V104 TTC:S2",
            "file": "v104_s2_slow0_opt.m64",
            "speed_mode": "SLOW",
            "expected_spd": 0,
            "target_stars": 96,
            "target_mask": 0x06,
            "us_tot": 602,
            "us_l14": 290,
            "is_100c": False,
            "passing_key": "v104_s2",
        },
        {
            "variant_id": "v105_s5_slow0_opt",
            "visit_idx": 105,
            "visit_name": "V105 TTC:S5",
            "file": "v105_s5_slow0_opt.m64",
            "speed_mode": "SLOW",
            "expected_spd": 0,
            "target_stars": 96,
            "target_mask": 0x14,
            "us_tot": 631,
            "us_l14": 319,
            "is_100c": False,
            "passing_key": "v105_s5",
        },
    ]

    portfolio = []
    all_ok = True
    for d in DELIVERABLES:
        m64_path = os.path.join(OUT_DIR, d["file"])
        hdr, pads = jc.load_m64(m64_path)
        crc, cty = struct.unpack_from("<IH", hdr, 0xE4)
        pref_ok = len(pads) > START_F and all(
            (a.button, a.stick_x, a.stick_y) == (b.button, b.stick_x, b.stick_y)
            for a, b in zip(pads[:START_F], v100)
        )

        # Continuous Frame-0 standalone replay!
        g = jp_gen.create_game()
        sj = jc.FastState(g, jc.JP)
        l14_e = None; spd = None; max_c = 0; pre_load_snap = None; pre_load_idx = None
        for i, p in enumerate(pads):
            pl, pa, pas = sj.level, sj.area, sj.act_select
            if i >= START_F and l14_e is None and sj.level == 14 and sj.area == 2:
                # Track frame right before L14A1 load
                cand_snap = jc.dump_mutable(jp_gen, g)
                cand_idx = i
            g.step_game(p)
            if i >= START_F:
                if l14_e is None and sj.level == 14 and sj.area == 1 and not sj.act_select and (pl != 14 or pa != 1 or pas):
                    l14_e = i + 1
                    spd = int(ctypes.c_int16.from_address(sj.base + jc.JP["gTTCSpeedSetting"]).value)
                    pre_load_snap = cand_snap
                    pre_load_idx = cand_idx
                if sj.level == 14 and sj.coins > max_c:
                    max_c = sj.coins
        sj.refresh_base()
        cs_ttc = sj.course_stars[13]
        tot = len(pads) - START_F
        l14_dur = (len(pads) - l14_e) if l14_e else None
        ok = (
            pref_ok
            and crc == 0x4EAA3D0E
            and cty == 0x004A
            and sj.stars == d["target_stars"]
            and cs_ttc == d["target_mask"]
            and spd == d["expected_spd"]
            and sj.level == 6
            and sj.area == 2
            and not sj.in_save_menu()
            and (not d["is_100c"] or max_c >= 100)
        )
        if not ok:
            all_ok = False

        # 10/10 RNG and 10/10 RNG+GT invariance perturbation test at L14A2 pre-load!
        rng_pass = 0
        rng_gt_pass = 0
        rng_py = random.Random(202600 + d["visit_idx"])
        tail_pads = pads[pre_load_idx:]
        for test_mode in ("rng", "rng_gt"):
            for k in range(10):
                jc.restore_mutable(jp_gen, g, pre_load_snap)
                sj.refresh_base()
                ctypes.c_uint16.from_address(sj.base + jc.JP["gRandomSeed16"]).value = rng_py.randrange(0, 65536)
                if test_mode == "rng_gt":
                    cur_gt = ctypes.c_uint32.from_address(sj.base + jc.JP["gGlobalTimer"]).value
                    ctypes.c_uint32.from_address(sj.base + jc.JP["gGlobalTimer"]).value = (cur_gt + rng_py.randint(1, 5000)) & 0xFFFFFFFF
                mc = 0
                for p in tail_pads:
                    g.step_game(p)
                    if sj.level == 14 and sj.coins > mc:
                        mc = sj.coins
                sj.refresh_base()
                passed = (
                    sj.stars == d["target_stars"]
                    and sj.course_stars[13] == d["target_mask"]
                    and sj.level == 6
                    and sj.area == 2
                    and not sj.in_save_menu()
                    and (not d["is_100c"] or mc >= 100)
                )
                if passed:
                    if test_mode == "rng":
                        rng_pass += 1
                    else:
                        rng_gt_pass += 1

        # Re-read exact exit state from clean run
        jc.restore_mutable(jp_gen, g, pre_load_snap)
        sj.refresh_base()
        for p in tail_pads:
            g.step_game(p)
        sj.refresh_base()

        r2_info = passing_data.get("visits", {}).get(d["passing_key"]) if d["passing_key"] else None
        entry = {
            "variant_id": d["variant_id"],
            "visit_idx": d["visit_idx"],
            "visit_name": d["visit_name"],
            "speed_mode": d["speed_mode"],
            "ttc_speed": spd,
            "rng_free": (rng_pass == 10),
            "gt_independent": (rng_gt_pass == 10),
            "rng_invariance": f"{rng_pass}/10",
            "rng_gt_invariance": f"{rng_gt_pass}/10",
            "rng_coverage": round(rng_pass / 10.0, 2),
            "m64": os.path.relpath(m64_path, BASE),
            "total_frames": len(pads),
            "prefix_m64": "tools/jp_port/chain/v100.m64",
            "prefix_exact": pref_ok,
            "visit_frames": tot,
            "us_total_frames": d["us_tot"],
            "delta_total_f": tot - d["us_tot"],
            "l14a1_frames": l14_dur,
            "us_l14a1_frames": d["us_l14"],
            "delta_l14a1_f": (l14_dur - d["us_l14"]) if l14_dur is not None else None,
            "stars": sj.stars,
            "cs_ttc": f"0x{cs_ttc:02x}",
            "max_coins": max_c,
            "exit_zone": f"{sj.level}.{sj.area}",
            "exit_pos": [round(float(x), 1) for x in sj.pos],
            "exit_act": f"0x{sj.action:x}",
            "exit_rng": f"0x{sj.rng:04x}",
            "rng_basin": {
                "variant_invariance_rng": f"{rng_pass}/10",
                "variant_invariance_rng_gt": f"{rng_gt_pass}/10",
                "random2_7310m_verbatim_65114": (
                    {
                        "verbatim_pass_count": r2_info["verbatim_pass_count"],
                        "verbatim_pass_pct": r2_info["verbatim_pass_pct"],
                        "pendulum_launch_count": r2_info["launch_count"],
                        "unique_us_pre_rng": r2_info["us_pre_rng"],
                        "fwd_ticks_from_v100": r2_info["passing_pre_rngs"][0]["fwd_ticks_from_v100"] if r2_info["passing_pre_rngs"] else None,
                    }
                    if r2_info
                    else None
                ),
            },
            "verified_frame0": ok,
        }
        portfolio.append(entry)
        print(
            f"[{'PASS' if ok else 'FAIL'}] {d['variant_id']:26s} | len={len(pads)} dur={tot:4d}f (Δtot={tot-d['us_tot']:+5d}f, l14={l14_dur:4d}f) "
            f"| spd={spd}({d['speed_mode']:7s}) | st={sj.stars} cs={hex(cs_ttc)} c={max_c:3d} | RNG={rng_pass}/10 RNG+GT={rng_gt_pass}/10 | exit_rng=0x{sj.rng:04x}",
            flush=True,
        )

    out_json = os.path.join(OUT_DIR, "ttc_portfolio.json")
    payload = {
        "source_prefix": "tools/jp_port/chain/v100.m64",
        "prefix_frames": START_F,
        "random2_65114_scan_file": "tools/old_star_opt/tas120-explorer/ttc_passing_rngs.json",
        "variants": portfolio,
    }
    with open(out_json, "w") as f:
        json.dump(payload, f, indent=2)
    print(f"\nALL_OK={all_ok} | Wrote {out_json}", flush=True)
    assert all_ok, "One or more TTC deliverables failed Frame-0 JP WASM verification!"


if __name__ == "__main__":
    main()
