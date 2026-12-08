#!/usr/bin/env python3
"""Shave L6A1 (-9f) and DIALOG_13/142/56 -> STAR 4 off tas120-explorer/v002_opt.m64, and check V002 exit RNGs!"""
import struct, sys, math
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def make_pad(btn, sx, sy):
    p = GamePad()
    p.button = btn; p.stick_x = sx; p.stick_y = sy
    return p

def main():
    _, us = jc.load_m64(jc.US_M64)
    _, v2 = jc.load_m64(f"{BASE}/runs/old_star_opt/tas120-explorer/v002_opt.m64")
    gen_j = SM64GameGenerator.from_file(jc.JP_ROM)
    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)

    # 1. Test replacing v002_opt[4171:4432] (261f) with US L6A1->L5A2 us[4236:4488] (252f, -9f!)
    for p in v2[:4171]: jg.step_game(p)
    sn_4171 = jc.dump_mutable(gen_j, jg)

    # First check exact frame v002_opt enters L5A2 (4432) and L5A1 (4476)
    for p in us[4236:4488]: jg.step_game(p)
    print(f"After US L6A1->L5A2 (252f, -9f!): L{sj.level}A{sj.area} act={sj.action:08x} rng=0x{sj.rng:04x}")
    # Continue with v2[4432:]!
    for p in v2[4432:]: jg.step_game(p)
    print(f"After v2[4432:] spliced onto US 252f L6A1: L{sj.level}A{sj.area} st={sj.stars} c={sj.coins} ccm=0x{sj.course_stars[3]:02x} act={sj.action:08x} rng=0x{sj.rng:04x}")
    if sj.stars == 4 and sj.course_stars[3] == 0x45 and sj.level == 6 and sj.area == 1:
        print("  *** INSTANT -9f FREE WIN!! V002 NOW 2,590f (+28f vs US 2,562f)!! ***")
        v2_fast = list(v2[:4171]) + list(us[4236:4488]) + list(v2[4432:])
    else:
        v2_fast = list(v2)

    # 2. Inspect DIALOG_13 -> DIALOG_142 -> DIALOG_56 -> STAR 4 in v2_fast!
    # Find frame where st becomes 3 (100c star)
    jc.restore_mutable(gen_j, jg, sn_4171)
    st3_i = None
    for i in range(4171, len(v2_fast)):
        jg.step_game(v2_fast[i])
        if st3_i is None and sj.stars == 3:
            st3_i = i
            sn_st3 = jc.dump_mutable(gen_j, jg)
            print(f"\nSTAR 3 (100c) @ f={i} (rel={i-4171})")
        if st3_i is not None and i >= st3_i:
            # Print key transitions
            if (i - st3_i) in (0, 80, 81, 82, 83, 84, 110, 120, 130, 136, 137, 280, 283, 284, 315, 316, 466, 467):
                print(f"  +{i-st3_i:3d} (f={i}): a={sj.action:08x} d={sj.dialog:3d} ts={sj.time_stop:2d} st={sj.stars} pos=({sj.pos[0]:7.1f},{sj.pos[1]:6.1f},{sj.pos[2]:7.1f})")

    # Test optimal A-mash on DIALOG_13 + DIALOG_142!
    jc.restore_mutable(gen_j, jg, sn_st3)
    # Wait until dialog == 13 or ts != 0 after st3_i
    pre_d13 = []
    for k in range(st3_i + 1, len(v2_fast)):
        p = v2_fast[k]; pre_d13.append(p); jg.step_game(p)
        if sj.dialog == 13:
            print(f"DIALOG_13 opened at st3+{len(pre_d13)} (orig closed & opened DIALOG_142 at st3+137)")
            break
    sn_d13 = jc.dump_mutable(gen_j, jg)
    # Try mashing A (0x8000) every 2 frames through DIALOG_13 and DIALOG_142 until ts == 0!
    for phase in [0, 1]:
        jc.restore_mutable(gen_j, jg, sn_d13)
        d142_f = None; ts0_f = None
        for t in range(120):
            p = make_pad(0x8000 if (t + phase) % 2 == 0 else 0, 0, 0)
            jg.step_game(p)
            if d142_f is None and sj.dialog == 142:
                d142_f = len(pre_d13) + t + 1
            if d142_f is not None and sj.time_stop == 0:
                ts0_f = len(pre_d13) + t + 1
                break
        print(f"  fast mash phase={phase}: DIALOG_142 @ st3+{d142_f}, ts=0 @ st3+{ts0_f}")

    # Compare when orig v2_fast reached ts==0 after DIALOG_142!
    jc.restore_mutable(gen_j, jg, sn_st3)
    seen142 = False
    for k in range(st3_i + 1, len(v2_fast)):
        jg.step_game(v2_fast[k])
        if sj.dialog == 142: seen142 = True
        if seen142 and sj.time_stop == 0:
            print(f"  orig v2_fast: ts=0 after DIALOG_142 @ st3+{k - st3_i} (f={k})")
            break

if __name__ == "__main__":
    main()
