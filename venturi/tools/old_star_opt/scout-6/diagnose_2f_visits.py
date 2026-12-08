#!/usr/bin/env python3
"""Diagnose:
1. RNG-only vs GT-only sensitivity of V074, V075, V079, V080, V087.
2. Exact hub/course split of V074, V075, V076, V079, V080, V087, V088_s1 vs US 7310M.
3. How L6A2 wait/dust before V089/V090/V092 scrambles exit RNG (for dialing V091/V081/V077!).
"""
import json
import struct
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools" / "jp_port"))
sys.path.insert(0, str(ROOT / "runs" / "old_star_opt" / "scout-6" / "v091_exact_rng"))

import jp_core as jc
from apply_v091_exact import get_v091_req_rngs

def build_rng_table():
    r = 0
    idx = {}
    seq = []
    while r not in idx:
        idx[r] = len(seq)
        seq.append(r)
        if r == 0x560A:
            r = 0
        s0 = ((r & 0xFF) << 8) ^ r
        r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
        s0 = ((s0 & 0xFF) << 1) ^ r
        s1 = (s0 >> 1) ^ 0xFF80
        if (s0 & 1) == 0:
            r = 0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
        else:
            r = s1 ^ 0x8180
        r &= 0xFFFF
    return idx, seq

RNG_IDX, RNG_SEQ = build_rng_table()

def main():
    gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    _, pads92 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v092.m64"))
    _, pads74 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v074.m64"))

    needed = [130152, 130811, 132742, 137907, 139049, 139672, 140473]
    snaps = {}
    g = gen.create_game()
    sj = jc.FastState(g, jc.JP)
    for i in range(max(needed)):
        if i in needed:
            snaps[i] = jc.dump_mutable(gen, g)
        g.step_game(pads92[i])
    snaps[max(needed)] = jc.dump_mutable(gen, g)

    # Also v074@130895
    jc.restore_mutable(gen, g, snaps[130811])
    for i in range(130811, 130895):
        g.step_game(pads74[i])
    snaps["v74"] = jc.dump_mutable(gen, g)

    # 1. RNG-only vs GT-only sensitivity for V074, V075, V079, V080, V087
    tests = [
        ("V074_2FToad", "tools/jp_port/chain/v074.m64", 130152, None, 0x02000000, 13),
        ("V075_THI_S2", "runs/old_star_opt/scout-3/v075_thi_s2_opt.m64", "v74", 12, 0x02, 6),
        ("V079_THI_S5", "runs/old_star_opt/scout-3/v079_thi_s5_opt.m64", 132742, 12, 0x10, 6),
        ("V080_THI_S6", "runs/old_star_opt/scout-3/v080_thi_s6_wiggler_opt.m64", 132742, 12, 0x20, 6),
        ("V087_WDW_S3", "runs/old_star_opt/scout-3/v087_wdw_s3_opt.m64", 137907, 10, 0x04, 6),
    ]
    print("=== 1. RNG-only vs GT-only sensitivity (10 samples each) ===")
    for name, dm, sk, cidx, bit, end_lv in tests:
        _, dp = jc.load_m64(str(ROOT / dm))
        sf = 130895 if sk == "v74" else sk
        dur = len(dp) - sf
        jc.restore_mutable(gen, g, snaps[sk])
        sj.refresh_base()
        base_rng = int(sj.rng)
        base_gt = int(sj.gt)

        rng_ok = 0
        gt_ok = 0
        for idx_s in range(10):
            # RNG only
            jc.restore_mutable(gen, g, snaps[sk])
            sj.refresh_base()
            trng = RNG_SEQ[(RNG_IDX[base_rng] + (idx_s + 1) * 5557) % len(RNG_SEQ)]
            jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", trng))
            for k in range(dur):
                g.step_game(dp[sf + k])
            ok = (bool(int(sj.save_flags) & bit) if cidx is None else bool(int(sj.course_stars[cidx]) & bit)) and sj.level == end_lv
            if ok:
                rng_ok += 1

            # GT only
            jc.restore_mutable(gen, g, snaps[sk])
            sj.refresh_base()
            jc.write_bytes(g, jc.JP["gGlobalTimer"], struct.pack("<I", (base_gt + (idx_s + 1) * 37) & 0xFFFFFFFF))
            for k in range(dur):
                g.step_game(dp[sf + k])
            ok = (bool(int(sj.save_flags) & bit) if cidx is None else bool(int(sj.course_stars[cidx]) & bit)) and sj.level == end_lv
            if ok:
                gt_ok += 1
        print(f"  {name:15s}: RNG-only={rng_ok:2d}/10, GT-only={gt_ok:2d}/10 (base_rng={base_rng:#06x}, base_gt={base_gt})")

    # 2. Test how L6A2 idle waits (GT shift) vs L6A2 RNG shifts affect V089/V090/V092 exit RNG!
    print("\n=== 2. Exit RNG scrambling in V089 (WDW:S4, 623f) & V090 (WDW:S6, 801f) & V092 (WDW:S2, 770f) ===")
    for name, dm, sf, bit in [
        ("V089", "tools/jp_port/chain/v089.m64", 139049, 0x08),
        ("V090", "tools/jp_port/chain/v090.m64", 139672, 0x20),
        ("V092", "tools/jp_port/chain/v092.m64", 140473, 0x02),
    ]:
        _, dp = jc.load_m64(str(ROOT / dm))
        dur = len(dp) - sf
        jc.restore_mutable(gen, g, snaps[sf])
        sj.refresh_base()
        b_rng, b_gt = int(sj.rng), int(sj.gt)

        # Idle wait w=0..15f (same start RNG, different GT!)
        wait_exits = []
        for w in range(16):
            jc.restore_mutable(gen, g, snaps[sf])
            sj.refresh_base()
            # idle wait w frames in L6A2 (wait: at sf Mario is in act 0x1926 landing, neutral pad!)
            zpad = jc.GamePad(0, 0, 0)
            for _ in range(w):
                g.step_game(zpad)
            for k in range(dur):
                g.step_game(dp[sf + k])
            ok = bool(int(sj.course_stars[10]) & bit) and sj.level == 6 and int(sj.action) == 0x1926
            wait_exits.append((w, ok, int(sj.rng), RNG_IDX[int(sj.rng)] % 4))
        uniq_wait = len(set(r for _, ok, r, _ in wait_exits if ok))
        mods_wait = sorted(set(m for _, ok, _, m in wait_exits if ok))

        # +4t..+60t start RNG shift (same GT!)
        rng_exits = []
        for step in range(16):
            jc.restore_mutable(gen, g, snaps[sf])
            sj.refresh_base()
            trng = RNG_SEQ[(RNG_IDX[b_rng] + step * 4) % len(RNG_SEQ)]
            jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", trng))
            for k in range(dur):
                g.step_game(dp[sf + k])
            ok = bool(int(sj.course_stars[10]) & bit) and sj.level == 6 and int(sj.action) == 0x1926
            rng_exits.append((step * 4, ok, int(sj.rng), RNG_IDX[int(sj.rng)] % 4))
        uniq_rng = len(set(r for _, ok, r, _ in rng_exits if ok))
        mods_rng = sorted(set(m for _, ok, _, m in rng_exits if ok))
        print(f"  {name}: wait(0..15f) ok={sum(ok for _,ok,_,_ in wait_exits)}/16 uniq_rng={uniq_wait} mods4={mods_wait}")
        print(f"        +4t*(0..15)  ok={sum(ok for _,ok,_,_ in rng_exits)}/16 uniq_rng={uniq_rng} mods4={mods_rng}")
        print(f"        sample wait exits: {[(w, hex(r), m) for w, ok, r, m in wait_exits[:6] if ok]}")

if __name__ == "__main__":
    main()
