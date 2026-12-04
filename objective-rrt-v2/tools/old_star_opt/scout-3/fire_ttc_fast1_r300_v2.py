#!/usr/bin/env python3
"""1T (nice -n 10) EXACT (504.973, -720.807) HOVER PAST r=305 USING z_hold=8..14 AT |fv|>30 ->
FIRE FAST=1 ROCKET AT EXACT r_rel = 297, 298, 299, 300, 301, 302 (fv=-560..-680)!!"""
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
    snap182 = jc.dump_mutable(jp_gen, gj)
    back0 = sj.yaw + 32768

    # First run our proven mag=(65, 30), z_hold<4 up to r=260, printing (r, fv) at every 0x479!
    # Then test how many consecutive GamePad(0x2000,0,0) frames 0x479 holds at fv ~ -100..-400!
    jc.restore_mutable(jp_gen, gj, snap182)
    hp = list(pads182)
    z_hold = 0
    mid_snaps = []
    for step in range(95):
        r_now = len(hp) - fast_len
        if sj.action not in (0x00000479, 0x03000888) or abs(sj.pos[0] - 504.97) > 2.0:
            break
        if sj.action == 0x00000479 and z_hold == 0 and -500.0 <= sj.fvel <= -20.0:
            mid_snaps.append((r_now, sj.fvel, jc.dump_mutable(jp_gen, gj), list(hp)))
        if sj.action == 0x03000888:
            p = steer_yaw(sj, back0 - 200, btn=0x2000, mag=65.0); z_hold = 0
        else:
            if sj.fvel < -2.0 and z_hold < 4:
                p = GamePad(0x2000, 0, 0); z_hold += 1
            else:
                p = steer_yaw(sj, back0 - 200, btn=0xA000, mag=30.0); z_hold = 0
        gj.step_game(p); hp.append(p)

    print(f"Mid checkpoints ({len(mid_snaps)}): {[(x[0], round(x[1],1)) for x in mid_snaps]}", flush=True)
    # Check max GamePad(0x2000,0,0) hold at mid_snaps[-3] (fv ~ -150)!
    r_m, fv_m, s_m, p_m = mid_snaps[-3]
    jc.restore_mutable(jp_gen, gj, s_m)
    for k in range(30):
        gj.step_game(GamePad(0x2000, 0, 0))
        if sj.action != 0x00000479 or abs(sj.pos[0] - 504.97) > 2.0:
            print(f"At r={r_m} fv={fv_m:.1f}: GamePad(0x2000,0,0) held {k} frames! End fv={sj.fvel:.1f} act=0x{sj.action:x} pos=({sj.pos[0]:.2f},{sj.pos[2]:.2f})", flush=True)
            break

    # Now use dynamic z_hold_max = 12 (when fv < -20) to reach r_rel = 296..304 with fv in [-690, -540]!!
    rel_states = {}
    for z_hi in (6, 8, 10, 12, 15, 18):
        for r_m, fv_m, s_m, p_m in mid_snaps:
            if fv_m > -30.0: continue
            jc.restore_mutable(jp_gen, gj, s_m)
            bc = list(p_m)
            zh = 0
            for step in range(85):
                r_cur = len(bc) - fast_len
                if r_cur > 304: break
                if sj.action not in (0x00000479, 0x03000888) or abs(sj.pos[0] - 504.97) > 2.0:
                    break
                if sj.action == 0x00000479 and 296 <= r_cur <= 304 and -720.0 <= sj.fvel <= -520.0:
                    key = (r_cur, int(round(sj.fvel / 4.0)))
                    if key not in rel_states:
                        rel_states[key] = (r_cur, sj.fvel, jc.dump_mutable(jp_gen, gj), list(bc))
                if sj.action == 0x03000888:
                    p = steer_yaw(sj, back0 - 200, btn=0x2000, mag=127.0); zh = 0
                else:
                    # If we're far from r=298, hold Z up to z_hi frames; if close and fv>-550, pump!
                    if zh < z_hi and (r_cur < 292 or sj.fvel < -650.0):
                        p = GamePad(0x2000, 0, 0); zh += 1
                    else:
                        p = steer_yaw(sj, back0 - 200, btn=0xA000, mag=65.0); zh = 0
                gj.step_game(p); bc.append(p)

    print(f"\n*** COLLECTED {len(rel_states)} EXACT (504.973,-720.807) RELEASE POINTS AT r_rel=296..304, fv=-720..-520!! ***", flush=True)
    for k in sorted(rel_states.keys())[:25]:
        print(f"  r_rel={rel_states[k][0]} fv={rel_states[k][1]:.1f}")

    # FIRE AT EVERY SINGLE COLLECTED POINT!!
    printed_r = set()
    for k in sorted(rel_states.keys()):
        r_cur, fv_r, snap_r, bc = rel_states[k]
        for sc in (1.0, 0.92, 1.08, 0.84, 1.16, 0.72):
            for tw in (0, -250, 250, -500, 500, -800, 800):
                jc.restore_mutable(jp_gen, gj, snap_r)
                rc = list(bc)
                max_vy = -999.0; max_y = -9999.0; lf = None; kb_info = None; idle_info = None
                trace = []
                for si in range(8):
                    u_ly, up = us_states[min(123 + si, 130)]
                    p = exact_cam_pad(up, u_ly + (tw if si <= 1 else 0), sj.lakitu_yaw)
                    if si <= 1 and sc != 1.0:
                        p = GamePad(p.button, max(-127, min(127, int(round(p.stick_x * sc)))), max(-127, min(127, int(round(p.stick_y * sc)))))
                    if sj.action in (0x0C400201, 0x04000440, 0x04000472, 0x04000471) and sj.fvel > 200.0:
                        idle_info = (si, sj.pos, sj.fvel, sj.action)
                        p7 = exact_cam_pad(us_states[127][1], us_states[127][0], sj.lakitu_yaw)
                        p = GamePad(0x8000, p7.stick_x, p7.stick_y)
                    gj.step_game(p); rc.append(p)
                    a11, _ = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
                    if sc == 1.0 and tw == 0 and si <= 4:
                        trace.append((r_cur + si + 1, round(sj.pos[0], 1), round(sj.pos[1], 1), round(sj.pos[2], 1), round(sj.fvel, 1), hex(sj.action), int(a11)))
                    if sj.action == 0x010208B0 and sj.fvel > 200.0 and 700.0 <= sj.pos[0] <= 1450.0:
                        kb_info = (si, sj.pos, sj.fvel, r_cur + si + 1, int(a11))
                    if sj.vel[1] > max_vy:
                        max_vy = sj.vel[1]
                        if max_vy > 110.0 and lf is None: lf = len(rc) - 1
                    if sj.pos[1] > max_y: max_y = sj.pos[1]
                if sc == 1.0 and tw == 0 and r_cur not in printed_r and -660 <= fv_r <= -600:
                    printed_r.add(r_cur)
                    print(f"  [TRACE r_rel={r_cur} fv={fv_r:.1f}] {trace}", flush=True)
                if kb_info is not None or idle_info is not None or max_vy > 100.0:
                    print(f"  *** HIT!! r_rel={r_cur} fv={fv_r:.1f} sc={sc} tw={tw} kb={kb_info} idle={idle_info} vy={max_vy:.2f} lf={lf} ***", flush=True)
                if max_vy > 120.0:
                    for _ in range(70):
                        p = GamePad(0x8000, 0, 0); gj.step_game(p); rc.append(p)
                        if sj.pos[1] > max_y: max_y = sj.pos[1]
                    out_p = os.path.join(OUT_DIR, "TTC_rocket_launch_only.m64")
                    jc.save_m64(out_p, hdr, rc)
                    print(f"\n🚀🚀🚀 BOOM!! FAST=1 ROCKET LAUNCHED!! {out_p} len={len(rc)} launch_f={lf} peak_vy={max_vy:.2f} peak_y={max_y:.2f} r_rel={r_cur} fv={fv_r:.1f} 🚀🚀🚀", flush=True)
                    return
    print("Done.")


if __name__ == "__main__":
    main()
