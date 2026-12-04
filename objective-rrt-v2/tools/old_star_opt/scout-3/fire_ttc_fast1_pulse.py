#!/usr/bin/env python3
"""INFINITE 0.000u FREEZE-PULSE HOVER AT (504.973, -4407.00, -720.807) ->
EXACT task-2072 RELEASE AT r_rel = 297, 298, 299, 300, 301, 302 -> SMASH obj[11] -> vy = +187.5 u/f!!"""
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
    gj, sj, pads182 = build_corner_lock(jp_gen, us_pads, fast_pads, us_states, w=65, wait_f=5, yoff=300, tmag=38.0, turn_f=7, k_br=10, b_yaw_off=-400, b_mag=105.0)
    print(f"task-2072 seed @r={len(pads182)-fast_len}: pos=({sj.pos[0]:.3f},{sj.pos[2]:.3f}) fv={sj.fvel:.2f} fy={sj.yaw}", flush=True)
    snap182 = jc.dump_mutable(jp_gen, gj)
    back0 = sj.yaw + 32768

    # Build checkpoints at EVERY r in 268..282 by hovering at fv in [-25..-8] using GamePad(0x2000,0,0) when fv<-12
    # and steer_yaw(back0-200, 0xA000, 65) + steer_yaw(back0-200, 0x2000, 127) pulse whenever fv >= -12 (or z_hold >= 4)!
    jc.restore_mutable(jp_gen, gj, snap182)
    hp = list(pads182)
    base_snaps = {}
    z_hold = 0
    for step in range(115):
        r_now = len(hp) - fast_len
        if sj.action != 0x00000479 and sj.action != 0x03000888:
            print(f"Hover left at step={step} r={r_now}: act=0x{sj.action:x} pos=({sj.pos[0]:.3f},{sj.pos[2]:.3f}) fv={sj.fvel:.2f}")
            break
        if abs(sj.pos[0] - 504.97) > 2.0:
            print(f"Hover drifted at step={step} r={r_now}: pos=({sj.pos[0]:.3f},{sj.pos[2]:.3f}) fv={sj.fvel:.2f} act=0x{sj.action:x}")
            break
        if sj.action == 0x00000479 and 262 <= r_now <= 284 and r_now not in base_snaps:
            base_snaps[r_now] = (jc.dump_mutable(jp_gen, gj), list(hp), sj.fvel)
            # Also capture +1..+3 frames of GamePad(0x2000,0,0) for every consecutive integer r!
            sc = jc.dump_mutable(jp_gen, gj); pc = list(hp)
            for dh in range(1, 5):
                p = GamePad(0x2000, 0, 0); gj.step_game(p); pc.append(p)
                if sj.action == 0x00000479 and abs(sj.pos[0] - 504.97) < 2.0 and (r_now + dh) not in base_snaps:
                    base_snaps[r_now + dh] = (jc.dump_mutable(jp_gen, gj), list(pc), sj.fvel)
            jc.restore_mutable(jp_gen, gj, sc)
        if sj.action == 0x03000888:
            p = steer_yaw(sj, back0 - 200, btn=0x2000, mag=65.0)
            z_hold = 0
        else:
            # In 0x479: hold GamePad(0x2000,0,0) for up to 4 frames (z_hold < 4) while fv < -2.0 -> reaches r=280+ cleanly!
            if sj.fvel < -2.0 and z_hold < 4:
                p = GamePad(0x2000, 0, 0)
                z_hold += 1
            else:
                p = steer_yaw(sj, back0 - 200, btn=0xA000, mag=45.0)
                z_hold = 0
        gj.step_game(p); hp.append(p)

    print(f"\nSaved {len(base_snaps)} EXACT integer-frame checkpoints: {sorted(base_snaps.keys())}", flush=True)

    # Now from EVERY r_start in 268..282, ramp exact task-2072 BLJ (off=-200, mlj=127, mld=65) ->
    # test releasing at r_rel = 297..303 (fv in -550..-680) -> SMASH obj[11]!!
    for r_start in sorted(base_snaps.keys()):
        snap_s, pads_s, fv_s = base_snaps[r_start]
        for off in (-200, -400, -600):
            for mlj, mld in ((127.0, 65.0), (110.0, 65.0), (90.0, 65.0), (127.0, 95.0), (127.0, 127.0)):
                jc.restore_mutable(jp_gen, gj, snap_s)
                bc = list(pads_s)
                for bt in range(32):
                    r_cur = len(bc) - fast_len
                    if r_cur > 304: break
                    if sj.action == 0x00000479 and 297 <= r_cur <= 303 and -690.0 <= sj.fvel <= -540.0:
                        fv_rel = sj.fvel
                        a0, v0 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
                        snap_rel = jc.dump_mutable(jp_gen, gj)
                        # Test US exact release + small tweaks!
                        for sc_s in (1.0, 0.9, 1.1, 0.8, 1.2):
                            for tw in (0, -300, 300, -600, 600):
                                jc.restore_mutable(jp_gen, gj, snap_rel)
                                rc = list(bc)
                                max_vy = -999.0; max_y = -9999.0; lf = None; kb_info = None; idle_info = None
                                trace = []
                                for si in range(8):
                                    u_ly, up = us_states[min(123 + si, 130)]
                                    p = exact_cam_pad(up, u_ly + (tw if si <= 1 else 0), sj.lakitu_yaw)
                                    if si <= 1 and sc_s != 1.0:
                                        p = GamePad(p.button, max(-127, min(127, int(round(p.stick_x * sc_s)))), max(-127, min(127, int(round(p.stick_y * sc_s)))))
                                    if sj.action in (0x0C400201, 0x04000440, 0x04000472, 0x04000471) and sj.fvel > 200.0:
                                        idle_info = (si, sj.pos, sj.fvel, sj.action)
                                        p7 = exact_cam_pad(us_states[127][1], us_states[127][0], sj.lakitu_yaw)
                                        p = GamePad(0x8000, p7.stick_x, p7.stick_y)
                                    gj.step_game(p); rc.append(p)
                                    a11, _ = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
                                    if sc_s == 1.0 and tw == 0 and si <= 4:
                                        trace.append((r_cur + si + 1, round(sj.pos[0], 1), round(sj.pos[1], 1), round(sj.pos[2], 1), round(sj.fvel, 1), hex(sj.action), int(a11)))
                                    if sj.action == 0x010208B0 and sj.fvel > 200.0 and 700.0 <= sj.pos[0] <= 1450.0:
                                        kb_info = (si, sj.pos, sj.fvel, r_cur + si + 1, int(a11))
                                    if sj.vel[1] > max_vy:
                                        max_vy = sj.vel[1]
                                        if max_vy > 110.0 and lf is None: lf = len(rc) - 1
                                    if sj.pos[1] > max_y: max_y = sj.pos[1]
                                if kb_info is not None or idle_info is not None or max_vy > 100.0:
                                    print(f"  *** HIT!! r_rel={r_cur} fv={fv_rel:.1f} a0={a0:.0f} sc={sc_s} tw={tw} kb={kb_info} idle={idle_info} vy={max_vy:.1f} lf={lf} ***", flush=True)
                                elif sc_s == 1.0 and tw == 0 and off == -200 and mlj == 127.0 and mld == 65.0:
                                    print(f"  [r_rel={r_cur} fv={fv_rel:.1f} a0={a0:.0f}] {trace}", flush=True)
                                if max_vy > 120.0:
                                    for _ in range(70):
                                        p = GamePad(0x8000, 0, 0); gj.step_game(p); rc.append(p)
                                        if sj.pos[1] > max_y: max_y = sj.pos[1]
                                    out_p = os.path.join(OUT_DIR, "TTC_rocket_launch_only.m64")
                                    jc.save_m64(out_p, hdr, rc)
                                    print(f"\n🚀🚀🚀 BOOM!! FAST=1 ROCKET LAUNCHED!! {out_p} len={len(rc)} launch_f={lf} peak_vy={max_vy:.2f} peak_y={max_y:.2f} r_rel={r_cur} fv={fv_rel:.1f} 🚀🚀🚀", flush=True)
                                    return
                        jc.restore_mutable(jp_gen, gj, snap_rel)
                    btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
                    m = mld if (sj.action == 0x00000479) else mlj
                    p = steer_yaw(sj, back0 + off, btn=btn, mag=m)
                    gj.step_game(p); bc.append(p)
                    if sj.pos[1] < -4420.0 or abs(sj.pos[0] - 504.97) > 3.0: break
    print("Done.")


if __name__ == "__main__":
    main()
