#!/usr/bin/env python3
"""Test clean L6A2 hub+course splices on:
1. WDW: V088_s1 (935f from SL) -> V089_hub (251f) + V087_course (920f)
2. THI: V074 + V075 + V076 + V078 + V079 + V080 from milestone2_v000_v073_78star_jp.m64 (117,867f)
   Also check which THI painting (tiny vs huge, L13A1 vs L13A2) each visit enters!
"""
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools" / "jp_port"))
import jp_core as jc

def main():
    gen_jp = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    gj = gen_jp.create_game()
    sj = jc.FastState(gj, jc.JP)

    # 1. Test V088_s1 -> V089_hub + V087_course
    print("=== 1. WDW: V088_s1 (935f from SL) -> V089_hub + V087_course ===")
    _, pads86 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v086.m64"))
    _, pads88s1 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-1/v088_opt.m64"))
    _, pads87 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v087_wdw_s3_opt.m64"))
    _, pads89 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v089.m64"))

    for i in range(137907):
        gj.step_game(pads86[i])
    snap_sl_exit = jc.dump_mutable(gen_jp, gj)

    # Find exact L11A2 entry frame in pads87[137907:]
    ent87 = None
    for k, p in enumerate(pads87[137907:]):
        gj.step_game(p)
        if ent87 is None and sj.level == 11:
            ent87 = k
            break

    # Run V088_s1 from SL exit
    jc.restore_mutable(gen_jp, gj, snap_sl_exit)
    sj.refresh_base()
    for p in pads88s1[137907:]:
        gj.step_game(p)
    snap_after_88 = jc.dump_mutable(gen_jp, gj)
    print(f"  After V088_s1 ({len(pads88s1)-137907}f): L{sj.level}A{sj.area} act={sj.action:#x} wdw={sj.course_stars[10]:#x} rng={sj.rng:#06x}")

    # Find exact L11A2 entry frame in pads89[139049:]
    v89_slice = pads89[139049:]
    ent89 = None
    for k, p in enumerate(v89_slice):
        gj.step_game(p)
        if ent89 is None and sj.level == 11:
            ent89 = k
            print(f"  V089 WDW->L11A{sj.area} hub={ent89}f (vs V087 SL->L11A2 hub={ent87}f)")
            break

    # Splice V089_hub + V087_course (shift -2..+2 around ent89)
    v87_course = pads87[137907 + ent87:]
    for shift in (-2, -1, 0, 1, 2):
        jc.restore_mutable(gen_jp, gj, snap_after_88)
        sj.refresh_base()
        seq = list(v89_slice[:ent89 + shift]) + list(v87_course)
        for p in seq:
            gj.step_game(p)
        ok = bool(sj.course_stars[10] & 0x04) and sj.level == 6 and sj.action == 0x1926
        print(f"  V089_hub({ent89+shift}f)+V087_course({len(v87_course)}f) = {len(seq)}f -> ok={ok} wdw={sj.course_stars[10]:#x} L{sj.level}A{sj.area} act={sj.action:#x} rng={sj.rng:#06x}")

    # 2. Test milestone2 (117,867f) -> V074 -> V075 -> V076 -> V078 -> V079 -> V080
    print("\n=== 2. Milestone2 (117,867f) -> V074 + THI non-100c ===")
    _, pm2 = jc.load_m64(str(ROOT / "runs/pass2_compile/milestone2_v000_v073_78star_jp.m64"))
    _, pads74 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v074.m64"))
    _, pads75 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v075_thi_s2_opt.m64"))
    _, pads76 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v076.m64"))
    _, pads78 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v078.m64"))
    _, pads79 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v079_thi_s5_opt.m64"))
    _, pads80 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v080_thi_s6_wiggler_opt.m64"))

    g2 = gen_jp.create_game()
    sj2 = jc.FastState(g2, jc.JP)
    for p in pm2:
        g2.step_game(p)
    snap_m2 = jc.dump_mutable(gen_jp, g2)
    print(f"  m2 end ({len(pm2)}f): L{sj2.level}A{sj2.area} act={sj2.action:#x} pos={[round(x,1) for x in sj2.pos]} stars={sj2.stars} rng={sj2.rng:#06x}")

    # Run V074
    for p in pads74[130152:]:
        g2.step_game(p)
    print(f"  +V074 ({len(pads74)-130152}f): L{sj2.level}A{sj2.area} act={sj2.action:#x} stars={sj2.stars} sf_toad={bool(sj2.save_flags & 0x02000000)} rng={sj2.rng:#06x}")
    snap_after_74 = jc.dump_mutable(gen_jp, g2)

    # Check V075 directly from snap_after_74
    for p in pads75[130895:]:
        g2.step_game(p)
    print(f"  +V075 ({len(pads75)-130895}f): L{sj2.level}A{sj2.area} act={sj2.action:#x} stars={sj2.stars} thi={sj2.course_stars[12]:#x} rng={sj2.rng:#06x}")

    # Also check what THI painting V076, V078, V079, V080 enter (area 1=huge, area 2=tiny!)
    # Check using US 7310M hub walks vs JP donors!
    print("\n=== 3. Inspect THI entry areas (L13A1=Huge vs L13A2=Tiny) ===")
    _, pads92 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v092.m64"))
    g3 = gen_jp.create_game()
    sj3 = jc.FastState(g3, jc.JP)
    snaps3 = {}
    for i in range(132743):
        if i in (130811, 131831, 132742):
            snaps3[i] = jc.dump_mutable(gen_jp, g3)
        g3.step_game(pads92[i])

    for name, dp, sf in [
        ("V076_THI_S1", pads76, 130811),
        ("V078_THI_S4", pads78, 131831),
        ("V079_THI_S5", pads79, 132742),
        ("V080_THI_S6", pads80, 132742),
    ]:
        jc.restore_mutable(gen_jp, g3, snaps3[sf])
        sj3.refresh_base()
        as_f = None
        play_f = None
        for k, p in enumerate(dp[sf:]):
            g3.step_game(p)
            if as_f is None and sj3.level == 13:
                as_f = (k + 1, sj3.area, hex(sj3.action))
            if play_f is None and sj3.level == 13 and sj3.action not in (0, 0x1300):
                play_f = (k + 1, sj3.area, hex(sj3.action), [round(x, 1) for x in sj3.pos])
                break
        print(f"  {name}: dur={len(dp)-sf:4d} first_L13={as_f} first_play={play_f}")

if __name__ == "__main__":
    main()
