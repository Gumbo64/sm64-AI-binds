#!/usr/bin/env python3
"""5 FRAMES EARLIER -> EXACT obj[11] BONK AT (1051, -4407, -1253) -> vy = +187.5 u/f!!
In task-2072, releasing at r=208 with fv=-633.76 put Mario at EXACT (1051.06, -4407.00, -1252.94) on r+2=210,
where obj[11] had JUST passed (ang=2320)! At r=203..205, r+2=205..207 has obj[11] RIGHT AT (1049, -4407, -1248) (ang=4190..3508)!!
Strategy:
1. From our exact locked (504.95, -4407.00, -720.92) seeds (r0=181..182), use FULL stick (mag=127) OR
   variable stick magnitude per frame to hit fv in [-600, -680] at EXACTLY r=202, 203, 204, 205!!
2. Also check earlier r0 (w=60..64 or faster landing)!
3. Release via exact US r=123..128 -> VERIFY ACT_BACKWARD_AIR_KB at (1049,-4411,-1248) -> ACT_IDLE fv=+598 -> JUMP vy=+187.5!!"""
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

    gu = us_gen.create_game()
    su = jc.FastState(gu, jc.US)
    for f in range(123390):
        gu.step_game(us_pads[f])
    us_states = []
    for r in range(132):
        us_states.append((su.lakitu_yaw, us_pads[123390 + r]))
        gu.step_game(us_pads[123390 + r])

    b_obj11 = jc.JP["gObjectPool"] + 11 * 0x260

    # Test our two locked 0.05u/0.17u seeds!
    for s_name, s_args in [
        ("r181_y275", dict(w=65, wait_f=4, yoff=275, tmag=38.0, turn_f=8, k_br=9, b_yaw_off=-400, b_mag=105.0)),
        ("r182_y300", dict(w=65, wait_f=5, yoff=300, tmag=38.0, turn_f=7, k_br=10, b_yaw_off=-400, b_mag=105.0)),
        ("r182_y300_w4", dict(w=65, wait_f=4, yoff=300, tmag=38.0, turn_f=8, k_br=9, b_yaw_off=-400, b_mag=105.0)),
    ]:
        gj, sj, pads_479 = build_corner_lock(jp_gen, us_pads, fast_pads, us_states, **s_args)
        r0 = len(pads_479) - fast_len
        print(f"\n=== Seed {s_name}: r0={r0} pos=({sj.pos[0]:.2f},{sj.pos[2]:.2f}) fy={sj.yaw} fv={sj.fvel:.2f} ===", flush=True)
        snap_479 = jc.dump_mutable(jp_gen, gj)
        back0 = sj.yaw + 32768

        # Sweep off & mag_lj & mag_land to hit fv in [-550, -720] at r=201..206 (AND also try pacing to r=298..302!)
        for off in range(-800, 201, 100):
            for mag_lj in (127.0, 115.0, 100.0):
                for mag_land in (127.0, 115.0, 95.0, 65.0):
                    jc.restore_mutable(jp_gen, gj, snap_479)
                    bc = list(pads_479)
                    for bt in range(30):
                        r_cur = len(bc) - fast_len
                        if sj.action == 0x00000479 and 201 <= r_cur <= 207 and -780.0 <= sj.fvel <= -500.0:
                            ang11, vel11 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
                            # Try releasing via exact US r=123..128!!
                            snap_r = jc.dump_mutable(jp_gen, gj)
                            rc = list(bc)
                            max_vy = -999.0; max_y = -9999.0; lf = None; bonk_ok = False
                            for rr in range(123, 130):
                                u_ly, up = us_states[rr]
                                p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
                                if sj.action == 0x0C400201 and sj.fvel > 300.0:
                                    p = GamePad(0x8000, p.stick_x, p.stick_y)
                                gj.step_game(p); rc.append(p)
                                if sj.action == 0x010208B0 and sj.fvel > 300.0 and sj.pos[0] < 1300.0:
                                    bonk_ok = True
                                if sj.vel[1] > max_vy:
                                    max_vy = sj.vel[1]
                                    if max_vy > 100.0 and lf is None:
                                        lf = len(rc) - 1
                                if sj.pos[1] > max_y:
                                    max_y = sj.pos[1]
                            if bonk_ok or max_vy > 100.0:
                                print(f"  *** BONK/LAUNCH!! {s_name} off={off} m=({mag_lj},{mag_land}) r={r_cur} fv0={sj.fvel:.1f} ang11={ang11:.0f} bonk={bonk_ok} max_vy={max_vy:.2f} lf={lf} ***", flush=True)
                            if max_vy > 120.0:
                                for _ in range(70):
                                    p = GamePad(0x8000, 0, 0); gj.step_game(p); rc.append(p)
                                    if sj.pos[1] > max_y: max_y = sj.pos[1]
                                out_p = os.path.join(OUT_DIR, "TTC_rocket_launch_only.m64")
                                jc.save_m64(out_p, hdr, rc)
                                print(f"\n🚀🚀🚀 BOOM!! FAST=1 ROCKET LAUNCHED!! {out_p} len={len(rc)} launch_f={lf} peak_vy={max_vy:.2f} peak_y={max_y:.2f} 🚀🚀🚀", flush=True)
                                return
                            jc.restore_mutable(jp_gen, gj, snap_r)
                        btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
                        m = mag_land if (sj.action == 0x00000479) else mag_lj
                        p = steer_yaw(sj, back0 + off, btn=btn, mag=m)
                        gj.step_game(p); bc.append(p)
                        if sj.pos[1] < -4420.0:
                            break
    print("No hit in r=201..207 yet; printing earliest r where fv <= -550!")
    # Diagnostic: what's the earliest r we reached fv <= -550?
    gj, sj, pads_479 = build_corner_lock(jp_gen, us_pads, fast_pads, us_states, w=65, wait_f=4, yoff=275, tmag=38.0, turn_f=8, k_br=9, b_yaw_off=-400, b_mag=105.0)
    back0 = sj.yaw + 32768
    bc = list(pads_479)
    for bt in range(30):
        r_cur = len(bc) - fast_len
        if bt >= 18:
            ang11, vel11 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
            print(f"  full127 bt={bt:2d} r={r_cur:3d}: fv={sj.fvel:8.2f} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[2]:.1f}) obj11=({ang11:.0f},{vel11:.0f})")
        btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
        p = steer_yaw(sj, back0 - 400, btn=btn, mag=127.0)
        gj.step_game(p); bc.append(p)
        if sj.pos[1] < -4420.0: break


if __name__ == "__main__":
    main()
