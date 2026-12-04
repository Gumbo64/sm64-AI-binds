#!/usr/bin/env python3
"""EUREKA!! Test holding GamePad(0x2000, 0, 0) in 0x479 on our EXACT task-2072 seed (pos=(504.97,-720.81),
which ALREADY escapes immediately on si=0 at fv=-633.76 to (617.0,-832.8)->(1051.1,-1252.9)!!)
Hold N = 85..96 frames -> run exact 26f BLJ -> release at r_rel = 297..304 (obj11 = 4784..3508)!!"""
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
    # Rebuild our EXACT task-2072 seed (w=65, wait_f=5, yoff=300, tmag=38.0, turn_f=7, k_br=10, byo=-400, bm=105.0)!
    gj, sj, pads182 = build_corner_lock(jp_gen, us_pads, fast_pads, us_states, w=65, wait_f=5, yoff=300, tmag=38.0, turn_f=7, k_br=10, b_yaw_off=-400, b_mag=105.0)
    print(f"task-2072 seed @r={len(pads182)-fast_len}: pos=({sj.pos[0]:.3f},{sj.pos[2]:.3f}) fv={sj.fvel:.2f} fy={sj.yaw} act=0x{sj.action:x}", flush=True)
    snap182 = jc.dump_mutable(jp_gen, gj)
    back0 = sj.yaw + 32768

    # Step 1: Test holding GamePad(0x2000, 0, 0) for up to 105 frames!
    hold_snaps = {}
    hp = list(pads182)
    for h in range(105):
        if sj.action != 0x00000479:
            print(f"Left 0x479 at h={h}: act=0x{sj.action:x} pos=({sj.pos[0]:.3f},{sj.pos[2]:.3f}) fv={sj.fvel:.2f}")
            break
        if 80 <= h <= 100:
            hold_snaps[h] = (jc.dump_mutable(jp_gen, gj), list(hp))
        p = GamePad(0x2000, 0, 0)
        gj.step_game(p); hp.append(p)
    print(f"Held 0x479 with GamePad(0x2000,0,0) for {len(hp)-len(pads182)} frames! Saved {len(hold_snaps)} snaps (h=80..100).", flush=True)

    # Step 2: From each h in 86..96, run exact task-2072 26f BLJ (off=-200, mlj=127, mld=65 -> fv=-633.76!) ->
    # release at r_rel = 182 + h + 26 = 294..304 -> PRINT TRACE & CATCH ROCKET LAUNCH!!
    for h in sorted(hold_snaps.keys()):
        if not (86 <= h <= 96):
            continue
        snap_h, pads_h = hold_snaps[h]
        jc.restore_mutable(jp_gen, gj, snap_h)
        bc = list(pads_h)
        for bt in range(26):
            btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
            m = 65.0 if (sj.action == 0x00000479) else 127.0
            p = steer_yaw(sj, back0 - 200, btn=btn, mag=m)
            gj.step_game(p); bc.append(p)
        r_rel = len(bc) - fast_len
        fv_rel = sj.fvel
        a0, v0 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
        snap_rel = jc.dump_mutable(jp_gen, gj)
        # First print exact US r=123..128 trace!
        trace = []
        max_vy = -999.0; kb_info = None; idle_info = None
        for si in range(7):
            p = exact_cam_pad(us_states[123 + si][1], us_states[123 + si][0], sj.lakitu_yaw)
            if sj.action in (0x0C400201, 0x04000440, 0x04000472, 0x04000471) and sj.fvel > 200.0:
                idle_info = (si, sj.pos, sj.fvel, sj.action)
                p7 = exact_cam_pad(us_states[127][1], us_states[127][0], sj.lakitu_yaw)
                p = GamePad(0x8000, p7.stick_x, p7.stick_y)
            gj.step_game(p)
            a11, v11 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
            trace.append((r_rel + si + 1, round(sj.pos[0], 1), round(sj.pos[1], 1), round(sj.pos[2], 1), round(sj.fvel, 1), round(sj.vel[1], 1), hex(sj.action), int(a11)))
            if sj.action == 0x010208B0 and sj.fvel > 200.0 and sj.pos[0] < 1450.0:
                kb_info = (si, sj.pos, sj.fvel, int(a11))
            if sj.vel[1] > max_vy:
                max_vy = sj.vel[1]
        print(f"\nh={h} r_rel={r_rel} fv={fv_rel:.2f} obj11=({a0:.0f},{v0:.0f}) kb={kb_info} idle={idle_info} max_vy={max_vy:.1f}", flush=True)
        for tr in trace[:6]:
            print(f"    {tr}")
        if max_vy > 120.0:
            # Re-run and save!
            jc.restore_mutable(jp_gen, gj, snap_rel)
            rc = list(bc); lf = None; max_y = -9999.0
            for si in range(7):
                p = exact_cam_pad(us_states[123 + si][1], us_states[123 + si][0], sj.lakitu_yaw)
                if sj.action in (0x0C400201, 0x04000440, 0x04000472, 0x04000471) and sj.fvel > 200.0:
                    p7 = exact_cam_pad(us_states[127][1], us_states[127][0], sj.lakitu_yaw)
                    p = GamePad(0x8000, p7.stick_x, p7.stick_y)
                gj.step_game(p); rc.append(p)
                if sj.vel[1] > 120.0 and lf is None: lf = len(rc) - 1
                if sj.pos[1] > max_y: max_y = sj.pos[1]
            for _ in range(70):
                p = GamePad(0x8000, 0, 0); gj.step_game(p); rc.append(p)
                if sj.pos[1] > max_y: max_y = sj.pos[1]
            out_p = os.path.join(OUT_DIR, "TTC_rocket_launch_only.m64")
            jc.save_m64(out_p, hdr, rc)
            print(f"\n🚀🚀🚀 BOOM!! FAST=1 ROCKET LAUNCHED!! {out_p} len={len(rc)} launch_f={lf} peak_vy={max_vy:.2f} peak_y={max_y:.2f} 🚀🚀🚀", flush=True)
            return


if __name__ == "__main__":
    main()
