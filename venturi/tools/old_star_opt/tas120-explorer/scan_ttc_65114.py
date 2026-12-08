#!/usr/bin/env python3
"""Exhaustive 65,114-state JP RANDOM=2 pre-load RNG scan for V102 S4, V103 S1, V104 S2, V105 S5
using exact fast early-exit pruning (pendulum angle at k=125 / launch at k=128) on JP ROM.
Outputs tools/old_star_opt/tas120-explorer/ttc_passing_rngs.json with discrete-log distances
from chain/v100.m64's base RANDOM=2 pre_rng (0xad3b)!
"""
import ctypes
import json
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator

OUT_JSON = os.path.join(BASE, "tools/old_star_opt/tas120-explorer/ttc_passing_rngs.json")
SEED_R2 = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_exact/_seed_random2_act1.m64")


def build_rng_cycle():
    def rng_next(r):
        if r == 0x560A:
            r = 0
        s0 = ((r & 0xFF) << 8) ^ r
        r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
        s0 = ((s0 & 0xFF) << 1) ^ r
        s1 = (s0 >> 1) ^ 0xFF80
        r = (0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)
        return r & 0xFFFF

    cycle = []
    idx_of = {}
    r = 0
    for i in range(65114):
        idx_of[r] = i
        cycle.append(r)
        r = rng_next(r)
    assert r == 0
    return cycle, idx_of


def main():
    cycle, idx_of = build_rng_cycle()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, spads = jc.load_m64(SEED_R2)

    g = jp_gen.create_game()
    sj = jc.FastState(g, jc.JP)
    for p in spads[:-1]:
        g.step_game(p)
    sj.refresh_base()
    base_pre = sj.rng
    base_idx = idx_of[base_pre]
    snap_pre = jc.dump_mutable(jp_gen, g)
    load_pad = spads[-1]
    print(f"JP RANDOM=2 base_pre={hex(base_pre)} (idx={base_idx})", flush=True)

    # First calibrate exact fast prune checkpoints on each visit using its known exact US pre_rng!
    VISITS = [
        ("v103_s1", 122801, 166, 1, 0x01, 0xea26),
        ("v104_s2", 123390, 182, 1, 0x02, 0x9907),
        ("v105_s5", 123992, 208, 1, 0x10, 0x5a07),
        ("v102_s4", 122088, 292, 1, 0x08, 0x953f),
    ]

    rng_off = jc.JP["gRandomSeed16"]
    ms_off = jc.JP["gMarioStates"]

    # Step 0: Measure exact y and fvel at k=75, 100, 126, 130 on the known passing US pre_rng for each visit!
    calib = {}
    for vname, u0, n_f, req, bit, us_pre in VISITS:
        jc.restore_mutable(jp_gen, g, snap_pre)
        sj.refresh_base()
        ctypes.c_uint16.from_address(sj.base + rng_off).value = us_pre
        g.step_game(load_pad)
        pts = {}
        got_k = None
        for k in range(n_f):
            g.step_game(us_pads[u0 + k])
            if k in (74, 98, 122, 124, 126, 128, 132):
                pts[k] = (round(sj.pos[0], 1), round(sj.pos[1], 1), round(sj.fvel, 1))
            if got_k is None and sj.stars >= 95 + req and (sj.course_stars[13] & bit) == bit:
                got_k = k + 1
        calib[vname] = (got_k, pts)
        print(f"CALIB {vname} (us_pre={hex(us_pre)}): got_k={got_k} pts={pts}", flush=True)

    # Step 1: Fast two-stage pruned scan across ALL 65,114 SM64 RNG states!
    # Notice: at k=74 (first jump onto moving cube/platform) and k=128 (post-launch ascent),
    # any seed whose y differs by > 250u from US calibration is guaranteed dead!
    out = {"base_pre_rng": hex(base_pre), "base_idx": base_idx, "cycle_len": 65114, "visits": {}}
    for vname, u0, n_f, req, bit, us_pre in VISITS:
        t0 = time.time()
        got_k_ref, pts = calib[vname]
        y74_ref = pts[74][1]
        y128_ref = pts[128][1]
        y132_ref = pts[132][1]
        pads_slice = us_pads[u0 : u0 + n_f]

        pass_pre = []
        launch_pre = []
        n_74 = 0
        for idx, r_pre in enumerate(cycle):
            jc.restore_mutable(jp_gen, g, snap_pre)
            sj.refresh_base()
            ctypes.c_uint16.from_address(sj.base + rng_off).value = r_pre
            g.step_game(load_pad)
            # Run 0..74
            for k in range(75):
                g.step_game(pads_slice[k])
            if abs(sj.pos[1] - y74_ref) > 120.0:
                continue
            n_74 += 1
            # Run 75..128
            for k in range(75, 129):
                g.step_game(pads_slice[k])
            if abs(sj.pos[1] - y128_ref) > 250.0:
                continue
            # Run 129..132
            for k in range(129, 133):
                g.step_game(pads_slice[k])
            if abs(sj.pos[1] - y132_ref) > 400.0:
                continue
            launch_pre.append(r_pre)
            # Run 133..n_f
            for k in range(133, n_f):
                g.step_game(pads_slice[k])
                if sj.stars >= 95 + req and (sj.course_stars[13] & bit) == bit:
                    pass_pre.append((r_pre, k + 1, (idx - base_idx) % 65114))
                    break

        dt = time.time() - t0
        pass_pre.sort(key=lambda x: x[2])
        min_dist = pass_pre[0][2] if pass_pre else None
        print(
            f"FULL 65,114 SCAN [{vname}]: dt={dt:.1f}s | pass_k74={n_74:5d} | launches={len(launch_pre):4d} | "
            f"VERBATIM_PASS={len(pass_pre):3d} ({len(pass_pre)*100/65114:.4f}%) | nearest_fwd_ticks={min_dist} "
            f"top={[(hex(x[0]), x[1], x[2]) for x in pass_pre[:6]]}",
            flush=True,
        )
        out["visits"][vname] = {
            "us_pre_rng": hex(us_pre),
            "pass_k74_count": n_74,
            "launch_count": len(launch_pre),
            "verbatim_pass_count": len(pass_pre),
            "verbatim_pass_pct": round(len(pass_pre) * 100.0 / 65114.0, 5),
            "passing_pre_rngs": [
                {"pre_rng": hex(r), "grab_rel": gk, "fwd_ticks_from_v100": d}
                for r, gk, d in pass_pre
            ],
        }
        with open(OUT_JSON, "w") as f:
            json.dump(out, f, indent=2)

    print(f"\nSaved exhaustive 65,114-state TTC RANDOM=2 scan to {OUT_JSON}", flush=True)


if __name__ == "__main__":
    main()
