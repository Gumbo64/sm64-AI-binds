#!/usr/bin/env python3
"""1T (nice -n 10) FINE AIR-CONTROL DIAL ON w=62, dr=64 -> x >= 504.93 AT r0 <= 179 ->
IMMEDIATE si=0 ESCAPE AT r_rel = 202, 203, 204, 205 (fv=-580..-680) -> CHECK FAST=1 obj[11] BONK & ACT_IDLE!!"""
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
        if fl_p != 0 and struct.unpack_from("<I", gj.read_memory(fl_p + 0x2C, 4))[0] == b_obj11 and abs(sj.pos[1] - struct.unpack_from("<f", gj.read_memory(m_j + 0x70, 4))[0]) < 2.0 and sj.pos[0] < 755.0:
            break
    for _ in range(3):
        p = GamePad(0, 0, 0); gj.step_game(p); pads.append(p)
    snap_w3 = jc.dump_mutable(jp_gen, gj)
    p_w3 = list(pads)

    # Also test BOTH fy ~ -8182 AND fy ~ -8218..-8320 (remember _fast1_corner_8300!)
    locks = []
    for yoff in (160, 200, 240, 270, 300):  # covers fy ~ -8310 .. -8170!
        ty = -8218 + yoff
        jc.restore_mutable(jp_gen, gj, snap_w3)
        cand = list(p_w3)
        for k in range(8):
            p = steer_yaw(sj, ty, btn=0, mag=127.0 if k >= 6 else 38.0); gj.step_game(p); cand.append(p)
        p = steer_yaw(sj, ty, btn=0x2000, mag=127.0); gj.step_game(p); cand.append(p)
        if sj.action != 0x04808459: continue
        p = steer_yaw(sj, ty, btn=0xA006, mag=80.0); gj.step_game(p); cand.append(p)
        if sj.action != 0x03000888: continue
        snap_lj = jc.dump_mutable(jp_gen, gj)
        lj_pads = list(cand)
        for kb in (5, 6, 7, 8):
            for byo in range(-800, 401, 100):
                for bm in range(80, 128, 6):
                    jc.restore_mutable(jp_gen, gj, snap_lj)
                    ac = list(lj_pads)
                    ok479 = False
                    for ur in range(80, 112):
                        p = exact_cam_pad(us_states[min(ur, 96)][1], us_states[min(ur, 96)][0], sj.lakitu_yaw) if (ur - 80) < kb else steer_yaw(sj, sj.yaw + 32768 + byo, btn=0x2000, mag=float(bm))
                        gj.step_game(p); ac.append(p)
                        if sj.action == 0x00000479 and abs(sj.pos[1] - (-4407.0)) < 2.0:
                            ok479 = True; break
                        if sj.pos[1] < -4520.0: break
                    if not ok479: continue
                    r0 = len(ac) - fast_len
                    # Check if x >= 504.92 and z in [-721.2, -720.6]!
                    if r0 <= 179 and sj.pos[0] >= 504.92 and -721.2 <= sj.pos[2] <= -720.6:
                        print(f"*** LOCK!! r0={r0} pos=({sj.pos[0]:.3f},{sj.pos[2]:.3f}) fy={sj.yaw} fv0={sj.fvel:.2f} yo={yoff} kb={kb} byo={byo} bm={bm} ***", flush=True)
                        locks.append((r0, sj.pos[0], sj.pos[2], sj.yaw, jc.dump_mutable(jp_gen, gj), list(ac)))
                        break
                if len(locks) >= 8: break
            if len(locks) >= 8: break

    print(f"\nTesting immediate-escape release at r_rel=202..205 on {len(locks)} locks (x>=504.92)!", flush=True)
    for idx, (r0, x0, z0, fy0, snap_l, ac) in enumerate(locks):
        back0 = fy0 + 32768
        rel_states = {}
        for sk in (-1, 14, 16, 18, 20, 22):
            for ke in (1, 2, 3, 4):
                for m0 in (40.0, 60.0, 80.0, 95.0, 110.0, 127.0):
                    for off_b in (-600, -400, -200, 0):
                        jc.restore_mutable(jp_gen, gj, snap_l)
                        bc = list(ac)
                        for bt in range(29):
                            r_cur = len(bc) - fast_len
                            if r_cur > 205: break
                            if sj.action == 0x00000479 and 202 <= r_cur <= 205 and -700.0 <= sj.fvel <= -560.0:
                                key = (r_cur, int(round(sj.fvel / 4.0)))
                                if key not in rel_states:
                                    rel_states[key] = (r_cur, sj.fvel, jc.dump_mutable(jp_gen, gj), list(bc))
                            btn = 0x2000 if (bt == sk) else (0xA000 if sj.action == 0x00000479 else 0x2000)
                            m = m0 if bt < ke else 127.0
                            p = steer_yaw(sj, back0 + off_b, btn=btn, mag=m)
                            gj.step_game(p); bc.append(p)
                            if sj.pos[1] < -4420.0 or abs(sj.pos[0] - x0) > 3.0: break
        print(f"Lock[{idx}] (r0={r0}, x={x0:.3f}, fy={fy0}): {len(rel_states)} states at r_rel=202..205", flush=True)
        for k in sorted(rel_states.keys()):
            r_cur, fv_r, snap_r, bc = rel_states[k]
            jc.restore_mutable(jp_gen, gj, snap_r)
            p0 = exact_cam_pad(us_states[123][1], us_states[123][0], sj.lakitu_yaw)
            gj.step_game(p0)
            if sj.action != 0x0100088C:
                continue
            # ESCAPED ON si=0!! Sweep si=1 dive stick & trace!!
            for sc in (1.0, 0.9, 1.1, 0.75, 1.25):
                for tw in (0, -300, 300, -600, 600):
                    jc.restore_mutable(jp_gen, gj, snap_r)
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
                        print(f"  ESC r_rel={r_cur} fv={fv_r:.1f} fy={fy0} kb={kb_info} idle={idle_info} vy={max_vy:.1f} | {trace}", flush=True)
                    elif kb_info is not None or idle_info is not None or max_vy > 100.0:
                        print(f"  *** HIT r_rel={r_cur} fv={fv_r:.1f} fy={fy0} sc={sc} tw={tw} kb={kb_info} idle={idle_info} vy={max_vy:.1f} lf={lf} ***", flush=True)
                    if max_vy > 120.0:
                        for _ in range(70):
                            p = GamePad(0x8000, 0, 0); gj.step_game(p); rc.append(p)
                            if sj.pos[1] > max_y: max_y = sj.pos[1]
                        out_p = os.path.join(OUT_DIR, "TTC_rocket_launch_only.m64")
                        jc.save_m64(out_p, hdr, rc)
                        print(f"\n🚀🚀🚀 BOOM!! FAST=1 ROCKET LAUNCHED!! {out_p} len={len(rc)} launch_f={lf} peak_vy={max_vy:.2f} peak_y={max_y:.2f} 🚀🚀🚀", flush=True)
                        return
    print("Done.")


if __name__ == "__main__":
    main()
