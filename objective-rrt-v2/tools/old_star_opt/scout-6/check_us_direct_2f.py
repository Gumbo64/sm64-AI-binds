#!/usr/bin/env python3
"""Check:
1. V074 (2F Toad) + V075 (THI:S2) + V076 (THI:S1) + V079 (THI:S5) + V080 (THI:S6) directly from milestone2 (117,867f).
2. V088_s1 (935f from SL) -> V087_s3 (WDW->WDW re-entry + V087 course ~1170f) saving -190f!
3. Also inspect exact US 7310M V074/V075/V076/V079/V087 hub vs course frame counts!
"""
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools" / "jp_port"))
import jp_core as jc

def replay_us_range(gen_us, us_pads, f0, f1):
    g = gen_us.create_game()
    su = jc.FastState(g, jc.US)
    for i in range(f0):
        g.step_game(us_pads[i])
    s0 = (su.level, su.area, hex(su.action), [round(x, 1) for x in su.pos], hex(su.rng))
    ent = None
    for i in range(f0, f1):
        g.step_game(us_pads[i])
        if ent is None and su.level != 6:
            ent = (i - f0 + 1, su.level, su.area, hex(su.action), [round(x, 1) for x in su.pos], hex(su.rng))
    s1 = (su.level, su.area, hex(su.action), [round(x, 1) for x in su.pos], hex(su.rng))
    return s0, ent, s1

def main():
    gen_jp = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    gen_us = jc.SM64GameGenerator.from_file(jc.US_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)

    # Check exact US V074..V080 and V087..V088 entry frames
    print("=== US 7310M hub->course breakdown ===")
    # Single pass through US 91924..108000
    gu = gen_us.create_game()
    su = jc.FastState(gu, jc.US)
    for i in range(91924):
        gu.step_game(us_pads[i])
    splits = [
        ("V074+V075", 91924, 93181),
        ("V076",      93181, 94300),
        ("V077",      94300, 96895),
        ("V078",      96895, 97805),
        ("V079",      97805, 98996),
        ("V080",      98996, 100626),
        ("V081",      100626, 102381),
        ("V082",      102381, 103099),
        ("V087",      105828, 107177),
        ("V088",      107177, 107931),
    ]
    cur = 91924
    for name, a, b in splits:
        while cur < a:
            gu.step_game(us_pads[cur])
            cur += 1
        ent = None
        while cur < b:
            gu.step_game(us_pads[cur])
            cur += 1
            if ent is None and su.level != 6:
                ent = (cur - a, su.level, su.area, hex(su.rng), int(su.gt))
        print(f"  US {name:10s}: total={b-a:4d}f  hub_to_ent={ent}  course={b-a-(ent[0] if ent else 0):4d}f")

    # Now test WDW: V088_s1 (935f from SL) -> WDW->WDW re-entry (from V089!) + V087 course!
    print("\n=== Test WDW: V088_s1 -> V087 (from WDW exit) ===")
    _, pads86 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v086.m64"))
    _, pads88s1 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-1/v088_opt.m64"))
    _, pads87 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v087_wdw_s3_opt.m64"))
    _, pads89 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v089.m64"))

    # Find exact frame in pads87 where L11A1 starts, and exact frame in pads89 where L11A1 starts
    gj = gen_jp.create_game()
    sj = jc.FastState(gj, jc.JP)
    for i in range(137907):
        gj.step_game(pads86[i])
    snap_sl_exit = jc.dump_mutable(gen_jp, gj)

    # Measure pads87 entry into L11A1 (act, pos, water height, act select!)
    ent87 = None
    act_sel_87 = None
    for k in range(137907, len(pads87)):
        gj.step_game(pads87[k])
        if act_sel_87 is None and sj.act_select:
            act_sel_87 = k - 137907
        if ent87 is None and sj.level == 11:
            ent87 = k - 137907
            print(f"  V087_s3: act_sel@{act_sel_87}, L11A{sj.area}@{ent87} act={sj.action:#x} pos={[round(x,1) for x in sj.pos]} course_rem={len(pads87)-k}f")
            break

    # Now run V088_s1 from snap_sl_exit!
    jc.restore_mutable(gen_jp, gj, snap_sl_exit)
    sj.refresh_base()
    for k in range(137907, len(pads88s1)):
        gj.step_game(pads88s1[k])
    print(f"  After V088_s1 ({len(pads88s1)-137907}f): L{sj.level}A{sj.area} act={sj.action:#x} pos={[round(x,1) for x in sj.pos]} wdw={sj.course_stars[10]:#x} rng={sj.rng:#06x}")
    snap_after_88 = jc.dump_mutable(gen_jp, gj)

    # Check V089 hub walk from WDW exit to act_select!
    # In V089 (starts at 139049), find act_sel and L11 entry
    v89_slice = pads89[139049:]
    v87_course_from_as = pads87[137907 + act_sel_87:]
    as89 = None
    for k, p in enumerate(v89_slice):
        gj.step_game(p)
        if as89 is None and sj.act_select:
            as89 = k
            print(f"  V089 WDW->WDW hub walk to act_select: {as89}f (vs V087 SL->WDW {act_sel_87}f!)")
            break

    # Splice V089[:as89] + V087[act_sel_87:] from snap_after_88!
    for shift in (-2, -1, 0, 1, 2):
        jc.restore_mutable(gen_jp, gj, snap_after_88)
        sj.refresh_base()
        seq = list(v89_slice[:as89 + shift]) + list(v87_course_from_as)
        for p in seq:
            gj.step_game(p)
        ok = bool(sj.course_stars[10] & 0x04) and sj.level == 6 and sj.action == 0x1926
        print(f"  Splice V089_hub({as89+shift}f) + V087_from_as({len(v87_course_from_as)}f) = {len(seq)}f -> ok={ok} wdw={sj.course_stars[10]:#x} L{sj.level}A{sj.area} act={sj.action:#x} rng={sj.rng:#06x}")

    # Also test V074 + V075 directly from milestone2_v000_v073_78star_jp.m64!
    print("\n=== Test V074..V080 directly from milestone2_v000_v073_78star_jp.m64 ===")
    _, pm2 = jc.load_m64(str(ROOT / "runs/pass2_compile/milestone2_v000_v073_78star_jp.m64"))
    gj2 = gen_jp.create_game()
    sj2 = jc.FastState(gj2, jc.JP)
    for p in pm2:
        gj2.step_game(p)
    print(f"  milestone2 end ({len(pm2)}f): L{sj2.level}A{sj2.area} act={sj2.action:#x} pos={[round(x,1) for x in sj2.pos]} stars={sj2.stars} rng={sj2.rng:#06x} gt={sj2.gt}")
    snap_m2 = jc.dump_mutable(gen_jp, gj2)

    # Try chain/v074 slice (130152..130895) + scout-3/v075_thi_s2_opt slice (130895..end)
    _, pads74 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v074.m64"))
    _, pads75 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v075_thi_s2_opt.m64"))
    for p in pads74[130152:]:
        gj2.step_game(p)
    print(f"  After V074 ({len(pads74)-130152}f): L{sj2.level}A{sj2.area} act={sj2.action:#x} stars={sj2.stars} sf_toad={bool(sj2.save_flags & 0x02000000)} rng={sj2.rng:#06x}")
    for p in pads75[130895:]:
        gj2.step_game(p)
    print(f"  After V075 ({len(pads75)-130895}f): L{sj2.level}A{sj2.area} act={sj2.action:#x} stars={sj2.stars} thi={sj2.course_stars[12]:#x} rng={sj2.rng:#06x}")

if __name__ == "__main__":
    main()
