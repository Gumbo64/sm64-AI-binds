#!/usr/bin/env python3
"""Probe THI non-100c (V074, V075, V076, V078, V079, V080) + SL non-100c (V082..V086) + WDW (V088->V087)
directly from milestone2_v000_v073_78star_jp.m64 (117,867f, 78*, TTM 7/7).
Also diagnose V079 RNG-sensitivity and test US V074+V075 / US V079 hub walks!
"""
import struct
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools" / "jp_port"))
import jp_core as jc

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
    gen_jp = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    _, pm2 = jc.load_m64(str(ROOT / "runs/pass2_compile/milestone2_v000_v073_78star_jp.m64"))
    _, pads74 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v074.m64"))
    _, pads75 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v075_thi_s2_opt.m64"))
    _, pads76 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v076.m64"))
    _, pads78 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v078.m64"))
    _, pads79 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v079_thi_s5_opt.m64"))
    _, pads80 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v080_thi_s6_wiggler_opt.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    g = gen_jp.create_game()
    sj = jc.FastState(g, jc.JP)
    for p in pm2:
        g.step_game(p)
    snap_m2 = jc.dump_mutable(gen_jp, g)

    # 1. Inspect V079 RNG pass rate across 50 random RNGs!
    # First get THI exit snapshot via V074 + V076_course (from v074@130811 -> v076)
    # Wait: test V074 + V075 with 0..20 RNG shifts (+4t) to see V075 pass rate and if US V075 (521f) works!
    print("=== 1. Test V074 + V075 from milestone2 ===")
    v74_s = pads74[130152:]
    v75_s = pads75[130895:]
    # Find when V074 finishes Toad & hits ACT_IDLE in L6A2 before walking to THI
    jc.restore_mutable(gen_jp, g, snap_m2)
    sj.refresh_base()
    for p in v74_s:
        g.step_game(p)
    snap_v74_end = jc.dump_mutable(gen_jp, g)
    r0 = sj.rng
    passed_75 = []
    for k in range(30):
        jc.restore_mutable(gen_jp, g, snap_v74_end)
        sj.refresh_base()
        trng = RNG_SEQ[(RNG_IDX[r0] + k * 4) % len(RNG_SEQ)]
        jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", trng))
        for p in v75_s:
            g.step_game(p)
        if (sj.course_stars[12] & 0x02) and sj.level == 6 and sj.action == 0x192d:
            passed_75.append((k*4, hex(trng), hex(sj.rng)))
    print(f"  V075_s3 (601f) passed {len(passed_75)}/30 (+4t steps): first 5 = {passed_75[:5]}")

    # Also test US V075 course (us_pads[91924+736 : 93181] = 521f!) on those same RNGs!
    # Wait: check exact L13A2 frame in US V074+V075 (91924+735..93181) vs v74_s end!
    us_v75_course = us_pads[91924 + 735 : 93181]
    passed_us75 = 0
    for shift in (-2, -1, 0, 1, 2):
        jc.restore_mutable(gen_jp, g, snap_v74_end)
        sj.refresh_base()
        jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", 0x82ad))  # exact US L13A2 rng!
        seq = us_pads[91924 + 735 + shift : 93181]
        for p in seq:
            g.step_game(p)
        ok = bool(sj.course_stars[12] & 0x02) and sj.level == 6
        if ok:
            passed_us75 += 1
        print(f"  US V075 course (shift={shift:+d}, {len(seq)}f, rng=0x82ad): ok={ok} thi={sj.course_stars[12]:#x} L{sj.level}A{sj.area} act={sj.action:#x} pos={[round(x,1) for x in sj.pos]}")

    # Get a clean THI exit snapshot (L6A2 0x192d [-4693, 2157, 1828])
    jc.restore_mutable(gen_jp, g, snap_v74_end)
    sj.refresh_base()
    jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", int(passed_75[0][1], 16)))
    for p in v75_s:
        g.step_game(p)
    snap_thi_exit = jc.dump_mutable(gen_jp, g)
    print(f"\nAnchored THI exit: L{sj.level}A{sj.area} act={sj.action:#x} pos={[round(x,1) for x in sj.pos]} thi={sj.course_stars[12]:#x} rng={sj.rng:#06x}")

    # 2. Test V078_hub (264f) + V076_course (855f) = 1119f!
    v78_s = pads78[131831:]
    v78_hub_tiny = v78_s[:263]  # let's check exact L13A2 frame in v78_s
    jc.restore_mutable(gen_jp, g, snap_thi_exit)
    sj.refresh_base()
    for k, p in enumerate(v78_s):
        g.step_game(p)
        if sj.level == 13:
            ent78 = k
            break
    print(f"  V078 Tiny hub length to L13A2: {ent78}f (total v78={len(v78_s)}f)")

    # Extract V076 course from L13A2 (ent76 = 164 in pads76[130811:])
    v76_s = pads76[130811:]
    v76_course = v76_s[164:]
    for shift in (-1, 0, 1):
        jc.restore_mutable(gen_jp, g, snap_thi_exit)
        sj.refresh_base()
        seq = list(v78_s[:ent78 + shift]) + list(v76_course)
        for p in seq:
            g.step_game(p)
        ok = bool(sj.course_stars[12] & 0x01) and sj.level == 6 and sj.action == 0x192d
        print(f"  V078_hub({ent78+shift})+V076_course({len(v76_course)}) = {len(seq)}f -> ok={ok} thi={sj.course_stars[12]:#x}")

    # 3. Test V078_hub (263f) + V080_course (1344f) = 1607f (-23f vs US 1630f!!)!
    v80_s = pads80[132742:]
    v80_course = v80_s[290:]
    ok80 = 0
    for k in range(20):
        jc.restore_mutable(gen_jp, g, snap_thi_exit)
        sj.refresh_base()
        trng = RNG_SEQ[(RNG_IDX[int(sj.rng)] + k * 4) % len(RNG_SEQ)]
        jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", trng))
        seq = list(v78_s[:ent78]) + list(v80_course)
        for p in seq:
            g.step_game(p)
        if (sj.course_stars[12] & 0x20) and sj.level == 6 and sj.action == 0x192d:
            ok80 += 1
    print(f"  V078_hub({ent78})+V080_course({len(v80_course)}) = {ent78+len(v80_course)}f (-{1630-(ent78+len(v80_course))}f vs US 1630f!): passed {ok80}/20 (+4t steps)!")

    # 4. Diagnose V079 (THI:S5): test US V079 hub (329f, pads_us[97805:98134]) + V079_course (862f) across 40 RNGs!
    v79_s = pads79[132742:]
    v79_course = v79_s[420:]
    us_v79_hub = us_pads[97805 : 97805 + 329]
    # Check if us_v79_hub enters L13A1 from snap_thi_exit!
    jc.restore_mutable(gen_jp, g, snap_thi_exit)
    sj.refresh_base()
    us79_ent = None
    for k, p in enumerate(us_v79_hub):
        g.step_game(p)
        if us79_ent is None and sj.level == 13:
            us79_ent = k
            print(f"  US V079 Huge hub enters L13A{sj.area} at frame {us79_ent} (vs scout-3 hub 420f = -{420-us79_ent}f!!)")
            break
    if us79_ent is None:
        print(f"  US V079 Huge hub did NOT enter L13: ended L{sj.level}A{sj.area} act={sj.action:#x} pos={[round(x,1) for x in sj.pos]}")
    else:
        # Test US V079 hub + V079_course across 50 RNGs!
        ok79 = []
        for k in range(50):
            jc.restore_mutable(gen_jp, g, snap_thi_exit)
            sj.refresh_base()
            trng = RNG_SEQ[(RNG_IDX[0x5c03] + k * 7919) % len(RNG_SEQ)] if k > 0 else 0x5c03
            # Also try exact US L6A2 rng before V079 (0x3a33 from US timeline!)
            if k == 0:
                trng = 0x3a33
            elif k == 1:
                trng = 0xa5e5
            jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", trng))
            seq = list(us_v79_hub[:us79_ent]) + list(v79_course)
            for p in seq:
                g.step_game(p)
            if (sj.course_stars[12] & 0x10) and sj.level == 6 and sj.action == 0x192d:
                ok79.append((k, hex(trng), hex(sj.rng)))
            elif k < 3:
                print(f"    V079 k={k} rng={trng:#06x} FAIL: L{sj.level}A{sj.area} act={sj.action:#x} thi={sj.course_stars[12]:#x} pos={[round(x,1) for x in sj.pos]}")
        print(f"  US_hub({us79_ent})+V079_course({len(v79_course)}) = {us79_ent+len(v79_course)}f: passed {len(ok79)}/50 -> {ok79[:5]}")

if __name__ == "__main__":
    main()
