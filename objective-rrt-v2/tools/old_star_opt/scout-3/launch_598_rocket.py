#!/usr/bin/env python3
"""WE HIT kb_fv=+598.0 ON FAST=1!! NOW PRESS A -> vy=+187.5 u/f -> TEST V103 (S1 CAGE), V104 (S2), V105 (S5)!!"""
from __future__ import annotations

import math
import os
import struct
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as jc
from fire_ttc_fast1_rocket import exact_cam_pad, steer_yaw, build_corner_lock, OUT_DIR, SEED_M64
from sm64_binds import SM64GameGenerator, GamePad


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    hdr, fast_pads = jc.load_m64(SEED_M64)
    fast_len = len(fast_pads)

    # Load US V103 (S1 Cage: 122801..123390? Let's check exact US V103 start!)
    # Wait: US V104_S2 is 123390..123680 (290f), V105_S5 is 123992..124311 (319f)!
    # Let's find V103_S1 start in US by scanning L14A1 entries!
    gu = us_gen.create_game()
    su = jc.FastState(gu, jc.US)
    for f in range(123390):
        gu.step_game(us_pads[f])
    us_states = []
    for r in range(132):
        us_states.append((su.lakitu_yaw, us_pads[123390 + r]))
        gu.step_game(us_pads[123390 + r])

    # Rebuild our EXACT kb_fv=+598.0 seed: (65, 5, 300, 38.0, 7, 10, -400, 105.0), off=-200, m=(127.0, 65.0), r=208!
    gj, sj, pads_479 = build_corner_lock(jp_gen, us_pads, fast_pads, us_states, w=65, wait_f=5, yoff=300, tmag=38.0, turn_f=7, k_br=10, b_yaw_off=-400, b_mag=105.0)
    back0 = sj.yaw + 32768
    bc = list(pads_479)
    while (len(bc) - fast_len) < 208:
        btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
        m = 65.0 if (sj.action == 0x00000479) else 127.0
        p = steer_yaw(sj, back0 - 200, btn=btn, mag=m)
        gj.step_game(p); bc.append(p)
    print(f"AT RELEASE r={len(bc)-fast_len}: pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) fv={sj.fvel:.2f} act=0x{sj.action:x} fy={sj.yaw} ly={sj.lakitu_yaw}")
    snap_rel = jc.dump_mutable(jp_gen, gj)

    # Trace US exact r=123..132 pads!
    print("\n=== Tracing rm=0 (US r=123..131) ===")
    for rr in range(123, 132):
        u_ly, up = us_states[rr]
        p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
        gj.step_game(p)
        print(f"  rr={rr}: pos=({sj.pos[0]:7.2f},{sj.pos[1]:8.2f},{sj.pos[2]:7.2f}) fv={sj.fvel:7.2f} vy={sj.vel[1]:7.2f} act=0x{sj.action:08x} ly={sj.lakitu_yaw} p=(0x{p.button:04x},{p.stick_x:4d},{p.stick_y:4d})")

    # Now try jumping on EVERY frame where fv > 400 (and check stick/button during ACT_BACKWARD_AIR_KB -> ACT_IDLE!)
    print("\n=== Sweeping jump frame & landing stick after obj[11] bonk! ===")
    for k_bonk_stick in range(5):
        jc.restore_mutable(jp_gen, gj, snap_rel)
        rc = list(bc)
        # Step r=123, r=124, r=125 (bonk!)
        for rr in (123, 124, 125):
            u_ly, up = us_states[rr]
            p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
            gj.step_game(p); rc.append(p)
        # Now Mario is in ACT_BACKWARD_AIR_KB (0x10208b0) with fv=+598.0!!
        # Try different pads for r=126..132!
        snap_kb = jc.dump_mutable(jp_gen, gj)
        kb_pads = list(rc)
        for stick_y in (127, 0, -127, 80, -80):
            for btn126 in (0x2000, 0x0000, 0x8000):
                jc.restore_mutable(jp_gen, gj, snap_kb)
                c = list(kb_pads)
                # Step 126
                p126 = GamePad(btn126, 0, stick_y) if k_bonk_stick > 0 else exact_cam_pad(us_states[126][1], us_states[126][0], sj.lakitu_yaw)
                gj.step_game(p126); c.append(p126)
                # Step 127..134: press A whenever grounded or ACT_IDLE!
                max_vy = -999.0; max_y = -9999.0; lf = None
                for t in range(10):
                    if sj.action in (0x0C400201, 0x04000440, 0x00020339, 0x00020338, 0x04000472, 0x04000471) or (t == 0 and k_bonk_stick == 0):
                        p = exact_cam_pad(us_states[127][1], us_states[127][0], sj.lakitu_yaw)
                        p = GamePad(0x8000, p.stick_x, p.stick_y)
                    else:
                        p = GamePad(0x8000 if max_vy > 100 else 0, 0, 0)
                    gj.step_game(p); c.append(p)
                    if sj.vel[1] > max_vy:
                        max_vy = sj.vel[1]
                        if max_vy > 100.0 and lf is None:
                            lf = len(c) - 1
                    if sj.pos[1] > max_y:
                        max_y = sj.pos[1]
                if max_vy > 100.0:
                    for _ in range(70):
                        p = GamePad(0x8000, 0, 0)
                        gj.step_game(p); c.append(p)
                        if sj.pos[1] > max_y: max_y = sj.pos[1]
                    out_p = os.path.join(OUT_DIR, "TTC_rocket_launch_only.m64")
                    jc.save_m64(out_p, hdr, c)
                    print(f"🚀🚀🚀 LAUNCHED!! k={k_bonk_stick} sy={stick_y} b126=0x{btn126:x} launch_f={lf} peak_vy={max_vy:.2f} peak_y={max_y:.2f} len={len(c)} 🚀🚀🚀", flush=True)
                    return


if __name__ == "__main__":
    main()
