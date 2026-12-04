#!/usr/bin/env python3
"""1T (nice -n 10) EXACT FAST=1 ROCKET LAUNCH AT r_rel = 297..303 USING w=72..84 + zh=4 (5 CONSECUTIVE FRAMES AT fv=-622.8)!!
In task-2225, w=65 (r0=182, pos=(504.973,-720.807)) + zh=4, m=(65,30) gave 5 CONSECUTIVE FRAMES at fv=-622.8 at r=268..272!
Now shift r0 later by +20..+35 frames (r0=202..216) using w=72..86 + wait_f=5..15 ->
zh=4, m=(65,30) puts fv=-622.8..-635 RIGHT ON r_rel = 297, 298, 299, 300, 301, 302, 303 at EXACT (504.97,-720.81) ->
ESCAPES IMMEDIATELY ON si=0 -> SMASHES obj[11] -> ACT_IDLE -> JUMP vy=+187.5 u/f!!"""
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
    base_pads = list(fast_pads)
    for r in range(39):
        p = us_pads[123390 + r]; gj.step_game(p); base_pads.append(p)
    snap39 = jc.dump_mutable(jp_gen, gj)
    m_j = jc.JP["gMarioStates"]
    b_obj11 = jc.JP["gObjectPool"] + 11 * 0x260

    # Step 1: Check which w in 70..90 land on obj[11] and lock at (504.93..505.00, -720.8..-721.0) at r0 >= 195!
    locks = []
    for w in range(72, 90):
        jc.restore_mutable(jp_gen, gj, snap39)
        w_pads = list(base_pads)
        for _ in range(w):
            p = GamePad(0x8000, 0, 0); gj.step_game(p); w_pads.append(p)
        for r in range(39, 64):
            p = exact_cam_pad(us_states[r][1], us_states[r][0], sj.lakitu_yaw)
            gj.step_game(p); w_pads.append(p)
        snap64 = jc.dump_mutable(jp_gen, gj)

        for dr in (65, 66, 67, 99):
            jc.restore_mutable(jp_gen, gj, snap64)
            l_pads = list(w_pads)
            landed = False
            for r in range(64, 79):
                u_ly, up = us_states[r]
                p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
                btn = (p.button & ~0x4000) | (0x4000 if r == dr else 0)
                p = GamePad(btn, p.stick_x, p.stick_y)
                gj.step_game(p); l_pads.append(p)
                fl_p = struct.unpack_from("<I", gj.read_memory(m_j + 0x68, 4))[0]
                if fl_p != 0 and struct.unpack_from("<I", gj.read_memory(fl_p + 0x2C, 4))[0] == b_obj11 and abs(sj.pos[1] - struct.unpack_from("<f", gj.read_memory(m_j + 0x70, 4))[0]) < 2.0 and sj.pos[0] < 760.0:
                    landed = True; break
            if not landed:
                continue
            print(f"w={w} dr={dr}: landed obj[11] @abs={len(l_pads)-fast_len} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})", flush=True)
            snap_l = jc.dump_mutable(jp_gen, gj)

            for wf in range(4, 14):
                jc.restore_mutable(jp_gen, gj, snap_l)
                r_pads = list(l_pads)
                ok = True
                for _ in range(wf):
                    p = GamePad(0, 0, 0); gj.step_game(p); r_pads.append(p)
                    if sj.pos[1] < -4560.0: ok = False; break
                if not ok: continue
                snap_w = jc.dump_mutable(jp_gen, gj)

                for yoff in (275, 300, 325):
                    ty = -8218 + yoff
                    for tf in (7, 8):
                        jc.restore_mutable(jp_gen, gj, snap_w)
                        cand = list(r_pads)
                        for k in range(tf):
                            p = steer_yaw(sj, ty, btn=0, mag=127.0 if k >= tf - 2 else 38.0)
                            gj.step_game(p); cand.append(p)
                        if sj.pos[1] < -4560.0: continue
                        p = steer_yaw(sj, ty, btn=0x2000, mag=127.0); gj.step_game(p); cand.append(p)
                        if sj.action != 0x04808459: continue
                        dy = ((sj.yaw - (-8182) + 32768) % 65536) - 32768
                        if abs(dy) > 90: continue
                        p = steer_yaw(sj, ty, btn=0xA006, mag=80.0); gj.step_game(p); cand.append(p)
                        if sj.action != 0x03000888: continue
                        snap_lj = jc.dump_mutable(jp_gen, gj)
                        lj_pads = list(cand)
                        for kb in (8, 9, 10, 11):
                            for byo in (-400, -200, 0):
                                jc.restore_mutable(jp_gen, gj, snap_lj)
                                ac = list(lj_pads)
                                ok479 = False
                                for ur in range(80, 116):
                                    p = exact_cam_pad(us_states[min(ur, 96)][1], us_states[min(ur, 96)][0], sj.lakitu_yaw) if (ur - 80) < kb else steer_yaw(sj, sj.yaw + 32768 + byo, btn=0x2000, mag=105.0)
                                    gj.step_game(p); ac.append(p)
                                    if sj.action == 0x00000479 and abs(sj.pos[1] - (-4407.0)) < 2.0:
                                        ok479 = True; break
                                    if sj.pos[1] < -4520.0: break
                                if not ok479: continue
                                r0 = len(ac) - fast_len
                                d_c = math.hypot(sj.pos[0] - 504.93, sj.pos[2] - (-720.97))
                                if r0 >= 198 and sj.pos[0] >= 504.92 and d_c < 0.5:
                                    print(f"*** LATE LOCK!! r0={r0} pos=({sj.pos[0]:.3f},{sj.pos[2]:.3f}) fy={sj.yaw} w={w} dr={dr} wf={wf} yo={yoff} tf={tf} kb={kb} ***", flush=True)
                                    locks.append((r0, sj.pos[0], sj.pos[2], sj.yaw, jc.dump_mutable(jp_gen, gj), list(ac)))
                                    if len(locks) >= 4: break
                            if len(locks) >= 4: break
                    if len(locks) >= 4: break
                if len(locks) >= 4: break
            if len(locks) >= 4: break
        if len(locks) >= 4: break

    print(f"\nFound {len(locks)} late locks (r0>=198, x>=504.92)!", flush=True)
    # Run zh=4, m=(65, 30..45) on each lock to hit fv in [-680..-580] at r_rel = 297..304 and FIRE!!
    for idx, (r0, x0, z0, fy0, snap_l, ac) in enumerate(locks):
        back0 = fy0 + 32768
        for mld in (30.0, 35.0, 40.0, 45.0, 50.0, 65.0):
            for zh_lim in (4, 3, 2):
                jc.restore_mutable(jp_gen, gj, snap_l)
                bc = list(ac); zh = 0
                for step in range(120):
                    r_cur = len(bc) - fast_len
                    if r_cur > 304: break
                    if sj.action not in (0x00000479, 0x03000888) or abs(sj.pos[0] - x0) > 2.0:
                        break
                    if sj.action == 0x00000479 and 296 <= r_cur <= 304 and -700.0 <= sj.fvel <= -560.0:
                        fv_r = sj.fvel
                        a0, v0 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
                        snap_rel = jc.dump_mutable(jp_gen, gj)
                        for sc in (1.0, 0.92, 1.08, 0.84, 1.16):
                            for tw in (0, -300, 300, -600, 600):
                                jc.restore_mutable(jp_gen, gj, snap_rel)
                                rc = list(bc)
                                max_vy = -999.0; max_y = -9999.0; lf = None; kb_info = None; idle_info = None; trace = []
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
                                if sc == 1.0 and tw == 0:
                                    print(f"  [TRACE r_rel={r_cur} fv={fv_r:.1f} a0={a0:.0f}] kb={kb_info} idle={idle_info} vy={max_vy:.1f} | {trace}", flush=True)
                                elif kb_info is not None or idle_info is not None or max_vy > 100.0:
                                    print(f"  *** HIT r_rel={r_cur} fv={fv_r:.1f} sc={sc} tw={tw} kb={kb_info} idle={idle_info} vy={max_vy:.2f} lf={lf} ***", flush=True)
                                if max_vy > 120.0:
                                    for _ in range(70):
                                        p = GamePad(0x8000, 0, 0); gj.step_game(p); rc.append(p)
                                        if sj.pos[1] > max_y: max_y = sj.pos[1]
                                    out_p = os.path.join(OUT_DIR, "TTC_rocket_launch_only.m64")
                                    jc.save_m64(out_p, hdr, rc)
                                    print(f"\n🚀🚀🚀 BOOM!! FAST=1 ROCKET LAUNCHED!! {out_p} len={len(rc)} launch_f={lf} peak_vy={max_vy:.2f} peak_y={max_y:.2f} 🚀🚀🚀", flush=True)
                                    return
                        jc.restore_mutable(jp_gen, gj, snap_rel)
                    if sj.action == 0x03000888:
                        p = steer_yaw(sj, back0 - 200, btn=0x2000, mag=65.0); zh = 0
                    else:
                        if sj.fvel < -2.0 and zh < zh_lim:
                            p = GamePad(0x2000, 0, 0); zh += 1
                        else:
                            p = steer_yaw(sj, back0 - 200, btn=0xA000, mag=mld); zh = 0
                    gj.step_game(p); bc.append(p)
    print("Done.")


if __name__ == "__main__":
    main()
