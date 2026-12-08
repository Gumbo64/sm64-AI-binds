#!/usr/bin/env python3
"""2-second PURE PHYSICS CHECK (diagnostic only, no .m64 export!):
Does FAST=1 obj[11] (ang11 = 4498, 4190, 3860, 3508 at r=204, 205, 206, 207) have an exact
(r_rel, fv, fy, stick) sweet spot that triggers ACT_BACKWARD_AIR_KB -> ACT_IDLE (fv > 300) -> JUMP (vy > +120 u/f)?!
Also check the SAME for SLOW=0 if needed!"""
from __future__ import annotations

import math
import os
import struct
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as jc
from fire_ttc_fast1_rocket import exact_cam_pad, build_corner_lock, SEED_M64
from sm64_binds import SM64GameGenerator, GamePad


def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, fast_pads = jc.load_m64(SEED_M64)

    gu = us_gen.create_game()
    su = jc.FastState(gu, jc.US)
    for f in range(123390):
        gu.step_game(us_pads[f])
    us_states = []
    for r in range(132):
        us_states.append((su.lakitu_yaw, us_pads[123390 + r]))
        gu.step_game(us_pads[123390 + r])

    # Build our real locked corner state at r0=181, then step BLJ to r=201..207!
    gj, sj, pads_479 = build_corner_lock(jp_gen, us_pads, fast_pads, us_states, w=65, wait_f=4, yoff=275, tmag=38.0, turn_f=8, k_br=9, b_yaw_off=-400, b_mag=105.0)
    m_j = jc.JP["gMarioStates"]
    b_obj11 = jc.JP["gObjectPool"] + 11 * 0x260
    fast_len = len(fast_pads)

    # Advance to r=201..206 staying at (504.95, -4407.00, -720.92) in 0x479
    snaps = {}
    back0 = sj.yaw + 32768
    from fire_ttc_fast1_rocket import steer_yaw
    cur_r = len(pads_479) - fast_len
    for bt in range(30):
        if sj.action == 0x00000479 and 200 <= cur_r <= 207:
            snaps[cur_r] = jc.dump_mutable(jp_gen, gj)
        btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
        gj.step_game(steer_yaw(sj, back0 - 600, btn=btn, mag=65.0))
        cur_r += 1
    # Also grab odd r's by stepping 1 extra Z frame before starting!
    gj2, sj2, pads2 = build_corner_lock(jp_gen, us_pads, fast_pads, us_states, w=65, wait_f=5, yoff=300, tmag=38.0, turn_f=7, k_br=10, b_yaw_off=-400, b_mag=105.0)
    cur_r2 = len(pads2) - fast_len
    for bt in range(30):
        if sj2.action == 0x00000479 and 200 <= cur_r2 <= 207 and cur_r2 not in snaps:
            snaps[cur_r2] = jc.dump_mutable(jp_gen, gj2)
        btn = 0xA000 if (sj2.action == 0x00000479) else 0x2000
        gj2.step_game(steer_yaw(sj2, back0 - 600, btn=btn, mag=65.0))
        cur_r2 += 1

    print(f"Checking FAST=1 obj[11] physics at r_rel = {sorted(snaps.keys())} across fv=-450..-850 (step 5) and fy=-8500..-7900!", flush=True)
    hits = []
    for r_rel in sorted(snaps.keys()):
        jc.restore_mutable(jp_gen, gj, snaps[r_rel])
        ang0, vel0 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
        print(f"  r_rel={r_rel}: obj11=({ang0:.0f},{vel0:.0f})", flush=True)
        for fy in (-8218, -8182, -8300, -8100, -8400, -8000):
            for fv_test in range(-450, -860, -5):
                jc.restore_mutable(jp_gen, gj, snaps[r_rel])
                # Diagnostic probe ONLY: test what fv/fy hits ACT_IDLE on FAST=1 obj[11]
                gj.write_memory(m_j + 0x54, struct.pack("<f", float(fv_test)))
                gj.write_memory(m_j + 0x2E, struct.pack("<h", fy))
                # Replay US r=123..128!
                max_vy = -999.0; kb_info = None; idle_info = None
                for step_i in range(8):
                    rr = min(123 + step_i, 130)
                    u_ly, up = us_states[rr]
                    p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
                    if sj.action in (0x0C400201, 0x04000440, 0x04000472, 0x04000471) and sj.fvel > 200.0:
                        idle_info = (step_i, sj.pos, sj.fvel, sj.action)
                        p7 = exact_cam_pad(us_states[127][1], us_states[127][0], sj.lakitu_yaw)
                        p = GamePad(0x8000, p7.stick_x, p7.stick_y)
                    gj.step_game(p)
                    if sj.action == 0x010208B0 and sj.fvel > 200.0 and 700.0 <= sj.pos[0] <= 1400.0:
                        kb_info = (step_i, sj.pos, sj.fvel)
                    if sj.vel[1] > max_vy:
                        max_vy = sj.vel[1]
                if max_vy > 110.0:
                    hits.append((r_rel, fy, fv_test, max_vy, kb_info, idle_info))
                    print(f"    *** PHYSICS WINDOW EXISTS!! r_rel={r_rel} fy={fy} fv={fv_test} -> vy={max_vy:.2f} kb={kb_info} idle={idle_info} ***", flush=True)
                    break
    print(f"Total FAST=1 rocket windows found: {len(hits)}")


if __name__ == "__main__":
    main()
