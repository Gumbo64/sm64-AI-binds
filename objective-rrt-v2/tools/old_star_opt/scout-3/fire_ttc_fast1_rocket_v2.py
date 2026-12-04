#!/usr/bin/env python3
"""FIRE THE FAST=1 (100% RNG+GT-FREE!) TTC PENDULUM-BONK ROCKET RIGHT NOW!!
We ALREADY have Mario locked at (504.95, -4407.00, -720.92), fy=-8182, r=181, pumping to fv=-1736!
With mag=65, fv=-517 hit at r=207 (just 3 frames after obj11's 4498->4190 window at r=204..205!).
Now tune BLJ stick mag/angle + starting fv (and w=62..66 / wait_f=2..4) so fv in [-520..-780] arrives
at EXACTLY r=203..205 -> release -> obj[11] BONK -> ACT_BACKWARD_AIR_KB -> ACT_IDLE -> JUMP vy=+187.5 u/f!!"""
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


def test_release(jp_gen, gj, sj, bc, us_states, back0):
    snap_rel = jc.dump_mutable(jp_gen, gj)
    # Try multiple release sticks (how US slides off (504.93,-720.97) on r=123..128):
    # US r=123: act=0x479 pad=(0x2000, 82, -11) [ly=-6042 -> world_yaw ~ +12000 = sideways/right!]
    # US r=124: act=0x100088c (FREEFALL!) pos=(616,-4407,-831) pad=(0x6000, 104, -8) [B+Z -> DIVE! 0x188088a!]
    # US r=125: act=0x188088a pos=(1049,-4407,-1247) -> BONKS obj[11] -> r=126 act=0x10208b0 fv=+598!
    # US r=127: act=0xc400201 fv=+598 -> pad=(0x8000, ...) -> r=128 JUMP vy=+187.5!!
    for rel_mode in range(6):
        jc.restore_mutable(jp_gen, gj, snap_rel)
        rc = list(bc)
        max_vy = -999.0; max_y = -9999.0; lf = None; kb_fv = 0.0; kb_act = 0
        for step_i in range(10):
            rr = 123 + step_i
            if rel_mode == 0:
                u_ly, up = us_states[min(rr, 130)]
                p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
            elif rel_mode == 1:
                u_ly, up = us_states[min(rr, 130)]
                p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
                if sj.action == 0x0C400201 and sj.fvel > 200.0:
                    p = GamePad(0x8000, p.stick_x, p.stick_y)
            elif rel_mode == 2:
                # 123: neutral Z; 124: Z+B dive; then wait for ACT_IDLE -> A!
                if step_i == 0: p = steer_yaw(sj, back0 + 16384, btn=0x2000, mag=85.0)
                elif step_i == 1: p = steer_yaw(sj, back0 + 16384, btn=0x6000, mag=105.0)
                elif sj.action == 0x0C400201 and sj.fvel > 200.0: p = GamePad(0x8000, 0, 0)
                else: p = GamePad(0x2000, 0, 0)
            elif rel_mode == 3:
                if step_i == 0: p = steer_yaw(sj, back0 - 16384, btn=0x2000, mag=85.0)
                elif step_i == 1: p = steer_yaw(sj, back0 - 16384, btn=0x6000, mag=105.0)
                elif sj.action == 0x0C400201 and sj.fvel > 200.0: p = GamePad(0x8000, 0, 0)
                else: p = GamePad(0x2000, 0, 0)
            elif rel_mode == 4:
                # Dive on step_i==0 or step_i==1 with zero stick
                if step_i == 0: p = GamePad(0x2000, 0, 0)
                elif step_i == 1: p = GamePad(0x6000, 0, 0)
                elif sj.action == 0x0C400201 and sj.fvel > 200.0: p = GamePad(0x8000, 0, 0)
                else: p = GamePad(0x2000, 0, 0)
            else:
                # No dive (stay in 0x100088c freefall) -> check if bonks obj[11]!
                if step_i == 0: p = GamePad(0x2000, 0, 0)
                elif sj.action == 0x0C400201 and sj.fvel > 200.0: p = GamePad(0x8000, 0, 0)
                else: p = GamePad(0, 0, 0)
            gj.step_game(p); rc.append(p)
            if sj.fvel > kb_fv:
                kb_fv = sj.fvel; kb_act = sj.action
            if sj.vel[1] > max_vy:
                max_vy = sj.vel[1]
                if max_vy > 100.0 and lf is None:
                    lf = len(rc) - 1
            if sj.pos[1] > max_y:
                max_y = sj.pos[1]
        if kb_fv > 200.0 or max_vy > 100.0:
            if max_vy > 100.0:
                for _ in range(70):
                    p = GamePad(0x8000, 0, 0); gj.step_game(p); rc.append(p)
                    if sj.pos[1] > max_y: max_y = sj.pos[1]
            return (max_vy, max_y, lf, kb_fv, kb_act, rel_mode, rc)
    jc.restore_mutable(jp_gen, gj, snap_rel)
    return None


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

    # Sweep our locked corner seed with mag=70..127 (faster BLJ ramp!) AND w=63..66 / wait_f=3..4!
    seeds = [
        (65, 4, 275, 38.0, 8, 9, -400, 105.0),
        (65, 5, 300, 38.0, 7, 10, -400, 105.0),
        (65, 3, 275, 38.0, 8, 9, -400, 105.0),
        (64, 4, 275, 38.0, 8, 9, -400, 105.0),
        (63, 4, 275, 38.0, 8, 9, -400, 105.0),
        (65, 4, 300, 38.0, 8, 9, -400, 105.0),
    ]
    for s_cfg in seeds:
        w, wait_f, yoff, tmag, turn_f, k_br, byo, bm = s_cfg
        gj, sj, pads_479 = build_corner_lock(jp_gen, us_pads, fast_pads, us_states, w=w, wait_f=wait_f, yoff=yoff, tmag=tmag, turn_f=turn_f, k_br=k_br, b_yaw_off=byo, b_mag=bm)
        d_c = math.hypot(sj.pos[0] - 504.93, sj.pos[2] - (-720.97))
        r0 = len(pads_479) - fast_len
        print(f"Seed {s_cfg[:4]}: r0={r0} d_c={d_c:.2f} pos=({sj.pos[0]:.2f},{sj.pos[2]:.2f}) fy={sj.yaw} fv={sj.fvel:.2f} act=0x{sj.action:x}", flush=True)
        if sj.action != 0x00000479 or d_c > 2.0:
            continue
        snap_479 = jc.dump_mutable(jp_gen, gj)
        back0 = sj.yaw + 32768

        # Try varying BLJ stick magnitude (75..127 -> ramps faster!) and angle off (-1000..+400)!
        # ALSO try pulsing mag=127 on 0x3000888 and mag=127 on 0x479 -> reaches fv=-630 in 20..24 frames (r=201..205!)!
        for off in (-600, -400, -800, -200, 0, -1000):
            for mag_lj in (85.0, 105.0, 127.0):
                for mag_land in (127.0, 105.0, 80.0, 65.0):
                    jc.restore_mutable(jp_gen, gj, snap_479)
                    bc = list(pads_479)
                    for bt in range(34):
                        r_cur = len(bc) - fast_len
                        ang11, vel11 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
                        if sj.action == 0x00000479 and -950.0 <= sj.fvel <= -350.0 and 2200.0 <= ang11 <= 5800.0 and vel11 < -50.0:
                            res = test_release(jp_gen, gj, sj, bc, us_states, back0)
                            if res is not None:
                                max_vy, max_y, lf, kb_fv, kb_act, rm, rc = res
                                print(f"  *** HIT!! s={s_cfg[:3]} off={off} m=({mag_lj},{mag_land}) r={r_cur} fv={sj.fvel:.1f} ang11={ang11:.0f} rm={rm} kb_fv={kb_fv:.1f} max_vy={max_vy:.2f} max_y={max_y:.1f} lf={lf} ***", flush=True)
                                if max_vy > 120.0:
                                    out_p = os.path.join(OUT_DIR, "TTC_rocket_launch_only.m64")
                                    jc.save_m64(out_p, hdr, rc)
                                    print(f"\n🚀🚀🚀 BOOM!! SAVED {out_p} len={len(rc)} launch_f={lf} peak_vy={max_vy:.2f} peak_y={max_y:.2f} 🚀🚀🚀", flush=True)
                                    return
                        btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
                        m = mag_land if (sj.action == 0x00000479) else mag_lj
                        p = steer_yaw(sj, back0 + off, btn=btn, mag=m)
                        gj.step_game(p); bc.append(p)
                        if sj.pos[1] < -4420.0:
                            break
    print("Done sweep.")


if __name__ == "__main__":
    main()
