#!/usr/bin/env python3
"""1T (nice -n 10) LASER DIAL ON OUR r0=176..178 EARLY LOCK (w=62, dr=64, wf=3) -> fy=-8182 EXACT ->
PUMP fv=-630 AT EXACT r_rel=202, 203, 204 -> RELEASE INTO obj[11] (r_bonk=205/206, obj11=4190/3860 -> 3508)!!"""
from __future__ import annotations

import math
import os
import struct
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as jc
from fire_ttc_fast1_rocket import exact_cam_pad, steer_yaw, OUT_DIR, SEED_M64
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

    gj = jp_gen.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in fast_pads:
        gj.step_game(p)
    pads = list(fast_pads)
    for r in range(39):
        p = us_pads[123390 + r]; gj.step_game(p); pads.append(p)
    for _ in range(62):
        p = GamePad(0x8000, 0, 0); gj.step_game(p); pads.append(p)
    for r in range(39, 64):
        p = exact_cam_pad(us_states[r][1], us_states[r][0], sj.lakitu_yaw)
        gj.step_game(p); pads.append(p)
    m_j = jc.JP["gMarioStates"]
    b_obj11 = jc.JP["gObjectPool"] + 11 * 0x260
    for r in range(64, 78):
        u_ly, up = us_states[r]
        p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
        btn = (p.button & ~0x4000) | (0x4000 if r == 64 else 0)
        p = GamePad(btn, p.stick_x, p.stick_y)
        gj.step_game(p); pads.append(p)
        fl_p = struct.unpack_from("<I", gj.read_memory(m_j + 0x68, 4))[0]
        if fl_p != 0:
            obj_p = struct.unpack_from("<I", gj.read_memory(fl_p + 0x2C, 4))[0]
            if obj_p == b_obj11 and abs(sj.pos[1] - struct.unpack_from("<f", gj.read_memory(m_j + 0x70, 4))[0]) < 2.0 and sj.pos[0] < 755.0:
                break
    for _ in range(3):
        p = GamePad(0, 0, 0); gj.step_game(p); pads.append(p)
    snap_w3 = jc.dump_mutable(jp_gen, gj)
    p_w3 = list(pads)

    # Dial yoff in 160..340 (step 15) around tm=38..46, tf=7..8, kb=7..10 -> exact fy=-8182 (+-50) at r0=176..179!
    locked = []
    for yoff in range(180, 341, 15):
        ty = -8218 + yoff
        for tm in (38.0, 42.0, 46.0):
            for tf in (7, 8):
                jc.restore_mutable(jp_gen, gj, snap_w3)
                cand = list(p_w3)
                for k in range(tf):
                    mag = 127.0 if k >= tf - 2 else tm
                    p = steer_yaw(sj, ty, btn=0, mag=mag); gj.step_game(p); cand.append(p)
                if sj.pos[1] < -4560.0: continue
                p = steer_yaw(sj, ty, btn=0x2000, mag=127.0); gj.step_game(p); cand.append(p)
                if sj.action != 0x04808459: continue
                dy = ((sj.yaw - (-8182) + 32768) % 65536) - 32768
                if abs(dy) > 90: continue
                p = steer_yaw(sj, ty, btn=0xA006, mag=80.0); gj.step_game(p); cand.append(p)
                if sj.action != 0x03000888: continue
                snap_lj = jc.dump_mutable(jp_gen, gj)
                lj_pads = list(cand)
                for kb in (6, 7, 8, 9, 10):
                    for byo in (-400, -200, 0, 200):
                        for bm in (95.0, 105.0, 115.0, 127.0):
                            jc.restore_mutable(jp_gen, gj, snap_lj)
                            ac = list(lj_pads)
                            ok479 = False
                            for ur in range(80, 112):
                                t_air = ur - 80
                                if t_air < kb:
                                    u_idx = min(ur, 96)
                                    p = exact_cam_pad(us_states[u_idx][1], us_states[u_idx][0], sj.lakitu_yaw)
                                else:
                                    p = steer_yaw(sj, sj.yaw + 32768 + byo, btn=0x2000, mag=bm)
                                gj.step_game(p); ac.append(p)
                                if sj.action == 0x00000479 and abs(sj.pos[1] - (-4407.0)) < 2.0:
                                    ok479 = True; break
                                if sj.pos[1] < -4520.0: break
                            if not ok479: continue
                            d_c = math.hypot(sj.pos[0] - 504.93, sj.pos[2] - (-720.97))
                            r0 = len(ac) - fast_len
                            if d_c < 0.8 and r0 <= 179:
                                print(f"*** EXACT LOCK r0={r0} d_c={d_c:.2f} fy={sj.yaw} fv0={sj.fvel:.2f} yoff={yoff} tm={tm} tf={tf} kb={kb} byo={byo} bm={bm} ***", flush=True)
                                locked.append((r0, d_c, sj.yaw, jc.dump_mutable(jp_gen, gj), list(ac)))
                                if len(locked) >= 6: break
                        if len(locked) >= 6: break
                    if len(locked) >= 6: break
            if len(locked) >= 6: break
        if len(locked) >= 6: break

    print(f"\nTesting BLJ + release on {len(locked)} exact r0<=179 locks (fy~-8182)!", flush=True)
    for idx, (r0, d_c, fy0, snap_479, ac) in enumerate(locked):
        back0 = fy0 + 32768
        for off in (-600, -400, -200, 0):
            for mlj, mld in ((65.0, 65.0), (85.0, 65.0), (105.0, 65.0), (127.0, 65.0), (105.0, 105.0), (127.0, 127.0)):
                for sk in (-1, 0, 2, 4, 6):
                    jc.restore_mutable(jp_gen, gj, snap_479)
                    bc = list(ac)
                    for bt in range(32):
                        r_cur = len(bc) - fast_len
                        if r_cur > 206: break
                        if sj.action == 0x00000479 and 201 <= r_cur <= 206 and -800.0 <= sj.fvel <= -450.0:
                            fv_rel = sj.fvel
                            ang11, vel11 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
                            snap_rel = jc.dump_mutable(jp_gen, gj)
                            # Trace US exact release AND variations!
                            for sc in (1.0, 0.9, 1.1, 0.75, 1.25, 0.5, 0.0):
                                for tw in (0, -400, 400, -800, 800):
                                    jc.restore_mutable(jp_gen, gj, snap_rel)
                                    rc = list(bc)
                                    max_vy = -999.0; max_y = -9999.0; lf = None; kb_info = None; idle_info = None
                                    trace = []
                                    for step_i in range(9):
                                        rr = min(123 + step_i, 130)
                                        u_ly, up = us_states[rr]
                                        p = exact_cam_pad(up, u_ly + (tw if step_i <= 1 else 0), sj.lakitu_yaw)
                                        if step_i <= 1 and sc != 1.0:
                                            p = GamePad(p.button, max(-127, min(127, int(round(p.stick_x * sc)))), max(-127, min(127, int(round(p.stick_y * sc)))))
                                        if sj.action in (0x0C400201, 0x04000440, 0x04000472, 0x04000471) and sj.fvel > 200.0:
                                            idle_info = (step_i, sj.pos, sj.fvel, sj.action)
                                            p7 = exact_cam_pad(us_states[127][1], us_states[127][0], sj.lakitu_yaw)
                                            p = GamePad(0x8000, p7.stick_x, p7.stick_y)
                                        gj.step_game(p); rc.append(p)
                                        if sc == 1.0 and tw == 0 and step_i < 6:
                                            trace.append((r_cur + step_i + 1, round(sj.pos[0], 1), round(sj.pos[1], 1), round(sj.pos[2], 1), round(sj.fvel, 1), hex(sj.action)))
                                        if sj.action == 0x010208B0 and sj.fvel > 200.0 and 700.0 <= sj.pos[0] <= 1450.0:
                                            kb_info = (step_i, sj.pos, sj.fvel)
                                        if sj.vel[1] > max_vy:
                                            max_vy = sj.vel[1]
                                            if max_vy > 110.0 and lf is None: lf = len(rc) - 1
                                        if sj.pos[1] > max_y: max_y = sj.pos[1]
                                    if kb_info is not None or idle_info is not None or max_vy > 100.0:
                                        print(f"  *** HIT!! idx={idx} r_rel={r_cur} fv_rel={fv_rel:.1f} ang11={ang11:.0f} sc={sc} tw={tw} kb={kb_info} idle={idle_info} vy={max_vy:.2f} lf={lf} ***", flush=True)
                                    if max_vy > 120.0:
                                        for _ in range(70):
                                            p = GamePad(0x8000, 0, 0); gj.step_game(p); rc.append(p)
                                            if sj.pos[1] > max_y: max_y = sj.pos[1]
                                        out_p = os.path.join(OUT_DIR, "TTC_rocket_launch_only.m64")
                                        jc.save_m64(out_p, hdr, rc)
                                        print(f"\n🚀🚀🚀 BOOM!! FAST=1 ROCKET LAUNCHED!! {out_p} len={len(rc)} launch_f={lf} peak_vy={max_vy:.2f} peak_y={max_y:.2f} r_rel={r_cur} 🚀🚀🚀", flush=True)
                                        return
                                    if sc == 1.0 and tw == 0 and idx == 0 and off == -600 and mlj == 65.0 and sk == -1:
                                        print(f"  [diag r_rel={r_cur} fv={fv_rel:.1f} ang11={ang11:.0f}] {trace}", flush=True)
                            jc.restore_mutable(jp_gen, gj, snap_rel)
                        btn = 0x2000 if bt == sk else (0xA000 if sj.action == 0x00000479 else 0x2000)
                        m = mld if (sj.action == 0x00000479) else mlj
                        p = steer_yaw(sj, back0 + off, btn=btn, mag=m)
                        gj.step_game(p); bc.append(p)
                        if sj.pos[1] < -4420.0: break
    print("Done.")


if __name__ == "__main__":
    main()
