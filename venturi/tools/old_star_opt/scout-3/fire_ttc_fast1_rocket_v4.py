#!/usr/bin/env python3
"""COVER EVERY (r_rel=201..208, fv=-350..-800) FROM OUR PROVEN d_c=0.05u FAST=1 BLJ LOCK ->
SMASH obj[11] AT (950..1150, -4407, -1150..-1350) -> ACT_BACKWARD_AIR_KB -> ACT_IDLE -> JUMP vy=+150..+190 u/f!!"""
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


def try_release_bonk(jp_gen, gj, sj, bc, us_states):
    """Release from (504.95, -4407, -720.92) in 0x479 -> freefall -> dive -> BONK obj[11] -> ACT_IDLE -> JUMP!"""
    snap_r = jc.dump_mutable(jp_gen, gj)
    # Try US exact r=123..128 AND slight release stick variations (r123/124) + dive timing!
    # In US: r=123 pad=(0x2000,82,-11) -> r=124 (616,-4407,-831) pad=(0x6000,104,-8) -> r=125 (1049,-4407,-1247)
    #        -> r=126 act=0x10208b0 fv=+598 -> r=127 act=0xc400201 fv=+598 pad=(0x8000,...) -> r=128 JUMP vy=+187.5!!
    for dive_step in (1, 0, 2, -1):  # which step presses B (0x4000) to dive (US: step 1 = rr=124!)
        for stick_mode in (0, 1, 2):  # 0=US exact, 1=neutral, 2=slightly left/right
            jc.restore_mutable(jp_gen, gj, snap_r)
            rc = list(bc)
            max_vy = -999.0; max_y = -9999.0; lf = None; kb_pos = None; kb_fv = 0.0
            for step_i in range(10):
                rr = min(123 + step_i, 130)
                u_ly, up = us_states[rr]
                p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
                if stick_mode == 1 and step_i <= 2:
                    p = GamePad(p.button, 0, 0)
                elif stick_mode == 2 and step_i <= 2:
                    p = GamePad(p.button, int(p.stick_x * 0.5), int(p.stick_y * 0.5))
                if dive_step != 1 and step_i <= 2:
                    btn = p.button & ~0x4000
                    if step_i == dive_step:
                        btn |= 0x4000
                    p = GamePad(btn, p.stick_x, p.stick_y)
                # Whenever Mario hits ACT_IDLE with huge positive fv after bonking obj[11], PRESS A!!
                if sj.action in (0x0C400201, 0x04000440, 0x04000472, 0x04000471) and sj.fvel > 180.0:
                    p = exact_cam_pad(us_states[127][1], us_states[127][0], sj.lakitu_yaw)
                    p = GamePad(0x8000, p.stick_x, p.stick_y)
                gj.step_game(p); rc.append(p)
                if sj.action == 0x010208B0 and sj.fvel > 180.0 and sj.pos[0] < 1450.0:
                    kb_fv = sj.fvel; kb_pos = sj.pos
                if sj.vel[1] > max_vy:
                    max_vy = sj.vel[1]
                    if max_vy > 100.0 and lf is None:
                        lf = len(rc) - 1
                if sj.pos[1] > max_y:
                    max_y = sj.pos[1]
            if max_vy > 110.0:
                for _ in range(70):
                    p = GamePad(0x8000, 0, 0); gj.step_game(p); rc.append(p)
                    if sj.pos[1] > max_y: max_y = sj.pos[1]
                return ("ROCKET", max_vy, max_y, lf, kb_fv, kb_pos, dive_step, stick_mode, rc)
            if kb_pos is not None:
                return ("KB_ONLY", max_vy, max_y, lf, kb_fv, kb_pos, dive_step, stick_mode, rc)
    jc.restore_mutable(jp_gen, gj, snap_r)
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

    # Sweep our locked corner seeds AND slight air-brake variations (k_br=8..11, b_mag=95..120) so we hit r0=179..183
    # AND vary BLJ ramp speed (via mag_lj/mag_land & skipping 1 Z+A early) to hit EVERY fv in [-350..-800] at r=201..207!!
    seed_cfgs = [
        dict(w=65, wait_f=4, yoff=275, tmag=38.0, turn_f=8, k_br=9, b_yaw_off=-400, b_mag=105.0),
        dict(w=65, wait_f=4, yoff=275, tmag=38.0, turn_f=8, k_br=8, b_yaw_off=-400, b_mag=105.0),
        dict(w=65, wait_f=4, yoff=275, tmag=38.0, turn_f=8, k_br=9, b_yaw_off=-400, b_mag=120.0),
        dict(w=65, wait_f=4, yoff=300, tmag=38.0, turn_f=8, k_br=9, b_yaw_off=-400, b_mag=105.0),
        dict(w=65, wait_f=5, yoff=300, tmag=38.0, turn_f=7, k_br=10, b_yaw_off=-400, b_mag=105.0),
        dict(w=65, wait_f=5, yoff=300, tmag=38.0, turn_f=7, k_br=9, b_yaw_off=-400, b_mag=105.0),
        dict(w=65, wait_f=4, yoff=275, tmag=38.0, turn_f=7, k_br=9, b_yaw_off=-400, b_mag=105.0),
    ]
    for idx, s_args in enumerate(seed_cfgs):
        gj, sj, pads_479 = build_corner_lock(jp_gen, us_pads, fast_pads, us_states, **s_args)
        r0 = len(pads_479) - fast_len
        d_c = math.hypot(sj.pos[0] - 504.93, sj.pos[2] - (-720.97))
        print(f"Seed[{idx}] r0={r0} d_c={d_c:.2f} fv0={sj.fvel:.2f} fy={sj.yaw} act=0x{sj.action:x}", flush=True)
        if sj.action != 0x00000479 or d_c > 2.5:
            continue
        snap_479 = jc.dump_mutable(jp_gen, gj)
        back0 = sj.yaw + 32768

        # Also try 0..2 extra frames of Z (0x2000) before starting BLJ (or 1 frame of neutral on bt=2/4 to fine-tune fv!)
        for off in (-600, -400, -200, 0, -800):
            for mag_lj, mag_land in ((127.0, 127.0), (127.0, 100.0), (127.0, 75.0), (127.0, 50.0), (105.0, 127.0), (90.0, 90.0), (75.0, 75.0), (65.0, 65.0)):
                for skip_bt in (-1, 0, 2, 4, 6):  # optionally hold Z (no A) for 1 extra frame at bt=skip_bt to shift parity/fv!
                    jc.restore_mutable(jp_gen, gj, snap_479)
                    bc = list(pads_479)
                    for bt in range(32):
                        r_cur = len(bc) - fast_len
                        if sj.action == 0x00000479 and 200 <= r_cur <= 208 and -850.0 <= sj.fvel <= -340.0:
                            ang11, vel11 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
                            res = try_release_bonk(jp_gen, gj, sj, bc, us_states)
                            if res is not None:
                                tag, max_vy, max_y, lf, kb_fv, kb_pos, ds, sm, rc = res
                                print(f"  *** {tag}!! idx={idx} off={off} m=({mag_lj},{mag_land}) sk={skip_bt} r={r_cur} fv0={sj.fvel:.1f} ang11={ang11:.0f} kb_fv={kb_fv:.1f} kb_pos={kb_pos} vy={max_vy:.2f} y={max_y:.1f} lf={lf} ds={ds} sm={sm} ***", flush=True)
                                if tag == "ROCKET":
                                    out_p = os.path.join(OUT_DIR, "TTC_rocket_launch_only.m64")
                                    jc.save_m64(out_p, hdr, rc)
                                    print(f"\n🚀🚀🚀 BOOM!! FAST=1 ROCKET LAUNCHED!! {out_p} len={len(rc)} launch_f={lf} peak_vy={max_vy:.2f} peak_y={max_y:.2f} 🚀🚀🚀", flush=True)
                                    return
                        if bt == skip_bt:
                            btn = 0x2000
                        else:
                            btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
                        m = mag_land if (sj.action == 0x00000479) else mag_lj
                        p = steer_yaw(sj, back0 + off, btn=btn, mag=m)
                        gj.step_game(p); bc.append(p)
                        if sj.pos[1] < -4420.0:
                            break
    print("Finished sweep.")


if __name__ == "__main__":
    main()
