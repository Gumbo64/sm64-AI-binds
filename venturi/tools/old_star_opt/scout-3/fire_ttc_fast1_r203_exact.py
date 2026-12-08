#!/usr/bin/env python3
"""1T (nice -n 10) EXACT r_rel = 203 & 204, fv = -540..-665 -> SMASH obj[11] AT (1049,-4407,-1248)!!
From our proven r0=178, d_c=0.11, fy=-8182 lock:
- Holding 1 extra Z frame (at bt = k1) flips 0x479 parity from EVEN (204) to ODD (203)!
- Varying stick mag & extra Z frame dials fv continuously from -540 to -665 right at r_rel = 203 and 204!
- Release at r_rel=203 -> r=204 (617,-833) -> r=205 (1049,-1248, obj11=4190) -> r=206 (obj11=3860) -> r=207 (obj11=3508 == US 3507!!)"""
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
    ty = -8218 + 270
    for k in range(8):
        p = steer_yaw(sj, ty, btn=0, mag=127.0 if k >= 6 else 38.0); gj.step_game(p); pads.append(p)
    p = steer_yaw(sj, ty, btn=0x2000, mag=127.0); gj.step_game(p); pads.append(p)
    p = steer_yaw(sj, ty, btn=0xA006, mag=80.0); gj.step_game(p); pads.append(p)
    for ur in range(80, 112):
        p = exact_cam_pad(us_states[min(ur, 96)][1], us_states[min(ur, 96)][0], sj.lakitu_yaw) if (ur - 80) < 6 else steer_yaw(sj, sj.yaw + 32768 - 200, btn=0x2000, mag=95.0)
        gj.step_game(p); pads.append(p)
        if sj.action == 0x00000479 and abs(sj.pos[1] - (-4407.0)) < 2.0:
            break
    print(f"LOCKED r0={len(pads)-fast_len}: pos=({sj.pos[0]:.2f},{sj.pos[2]:.2f}) fy={sj.yaw} fv={sj.fvel:.2f}", flush=True)
    snap178 = jc.dump_mutable(jp_gen, gj)
    p178 = list(pads)
    back0 = sj.yaw + 32768

    # Collect unique (r_rel in 203..205, fv in -665..-500) states by varying (sk1, mag_lj, mag_land, off)!
    rel_states = {}
    for off in (-600, -500, -400):
        for sk1 in (-1, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22):
            for mlj, mld in ((127.0, 127.0), (127.0, 100.0), (127.0, 75.0), (110.0, 110.0), (95.0, 95.0), (80.0, 80.0), (65.0, 65.0)):
                jc.restore_mutable(jp_gen, gj, snap178)
                bc = list(p178)
                for bt in range(30):
                    r_cur = len(bc) - fast_len
                    if r_cur > 205: break
                    if sj.action == 0x00000479 and 202 <= r_cur <= 205 and -665.0 <= sj.fvel <= -500.0:
                        key = (r_cur, int(round(sj.fvel / 3.0)))
                        if key not in rel_states:
                            rel_states[key] = (r_cur, sj.fvel, jc.dump_mutable(jp_gen, gj), list(bc))
                    btn = 0x2000 if (bt == sk1) else (0xA000 if sj.action == 0x00000479 else 0x2000)
                    m = mld if (sj.action == 0x00000479) else mlj
                    p = steer_yaw(sj, back0 + off, btn=btn, mag=m)
                    gj.step_game(p); bc.append(p)
                    if sj.pos[1] < -4420.0 or abs(sj.pos[0] - 504.9) > 4.0:
                        break
    print(f"Collected {len(rel_states)} distinct (r_rel, fv) launch points across r=202..205, fv=-665..-500!", flush=True)
    for k in sorted(rel_states.keys()):
        r_cur, fv_r, _, _ = rel_states[k]
        print(f"  avail: r_rel={r_cur} fv={fv_r:.2f}")

    # Test EVERY collected (r_rel, fv) point with fine release stick sweep (r123/r124)!
    for k in sorted(rel_states.keys()):
        r_cur, fv_r, snap_r, bc = rel_states[k]
        for sc in (1.0, 0.9, 1.1, 0.8, 1.2, 0.6, 0.4, 0.0):
            for tw in (0, -300, 300, -600, 600, -1000, 1000):
                for dive_s in (1, 0, 2):
                    jc.restore_mutable(jp_gen, gj, snap_r)
                    rc = list(bc)
                    max_vy = -999.0; max_y = -9999.0; lf = None; kb_info = None; idle_info = None
                    for step_i in range(9):
                        rr = min(123 + step_i, 130)
                        u_ly, up = us_states[rr]
                        p = exact_cam_pad(up, u_ly + (tw if step_i <= 1 else 0), sj.lakitu_yaw)
                        if step_i <= 1 and sc != 1.0:
                            p = GamePad(p.button, max(-127, min(127, int(round(p.stick_x * sc)))), max(-127, min(127, int(round(p.stick_y * sc)))))
                        if dive_s != 1 and step_i <= 2:
                            btn = (p.button & ~0x4000) | (0x4000 if step_i == dive_s else 0)
                            p = GamePad(btn, p.stick_x, p.stick_y)
                        if sj.action in (0x0C400201, 0x04000440, 0x04000472, 0x04000471) and sj.fvel > 200.0:
                            idle_info = (step_i, sj.pos, sj.fvel, sj.action)
                            p7 = exact_cam_pad(us_states[127][1], us_states[127][0], sj.lakitu_yaw)
                            p = GamePad(0x8000, p7.stick_x, p7.stick_y)
                        gj.step_game(p); rc.append(p)
                        if sj.action == 0x010208B0 and sj.fvel > 200.0 and 700.0 <= sj.pos[0] <= 1450.0:
                            kb_info = (step_i, sj.pos, sj.fvel, r_cur + step_i + 1)
                        if sj.vel[1] > max_vy:
                            max_vy = sj.vel[1]
                            if max_vy > 110.0 and lf is None: lf = len(rc) - 1
                        if sj.pos[1] > max_y: max_y = sj.pos[1]
                    if kb_info is not None or idle_info is not None or max_vy > 100.0:
                        print(f"  *** HIT!! r_rel={r_cur} fv={fv_r:.1f} sc={sc} tw={tw} ds={dive_s} kb={kb_info} idle={idle_info} vy={max_vy:.2f} lf={lf} ***", flush=True)
                    if max_vy > 120.0:
                        for _ in range(70):
                            p = GamePad(0x8000, 0, 0); gj.step_game(p); rc.append(p)
                            if sj.pos[1] > max_y: max_y = sj.pos[1]
                        out_p = os.path.join(OUT_DIR, "TTC_rocket_launch_only.m64")
                        jc.save_m64(out_p, hdr, rc)
                        print(f"\n🚀🚀🚀 BOOM!! FAST=1 ROCKET LAUNCHED!! {out_p} len={len(rc)} launch_f={lf} peak_vy={max_vy:.2f} peak_y={max_y:.2f} r_rel={r_cur} fv={fv_r:.1f} 🚀🚀🚀", flush=True)
                        return
    print("Finished release sweep.")


if __name__ == "__main__":
    main()
