#!/usr/bin/env python3
"""1T (nice -n 10) HIT THE EXACT fv = -625..-660 ESCAPE GAP AT r_rel = 203 & 204 -> SMASH obj[11]!!
Discovery from task-2161:
- fv=-602.6 (x1=611.3) and fv=-728.8 (x1=633.8) are BLOCKED on si=0!
- fv=-629.6 (US!) and fv=-633.8 (our task-2072!) land at x1=616.6..617.0 and ESCAPE IMMEDIATELY on si=0!
Now fine-dial m0 (step 2!) on bt=0..5 from r0=178 (AND r0=177!) to hit EVERY fv in [-620, -660]
at EXACTLY r_rel = 203 and r_rel = 204 -> release -> SMASH obj[11] -> ACT_IDLE -> JUMP vy = +187.5 u/f!!"""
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
    snap178 = jc.dump_mutable(jp_gen, gj)
    p178 = list(pads)
    back0 = sj.yaw + 32768

    # Fine-dial fv in [-665, -615] at r_rel = 203, 204, 205!
    # At ke=2, m0=60 gave fv=-602.6 at r=204; m0=127 gave fv=-728.8 at r=204!
    # So m0 in 62..126 with ke=1..5 smoothly sweeps EVERY fv from -602 to -728 at r=204!
    # AND adding 1 Z-decel frame at sk=16..24 gives r=205 too!
    rel_states = {}
    for sk in (-1, 18, 20, 22, 24):
        for ke in (1, 2, 3, 4):
            for m0 in range(60, 128, 3):
                jc.restore_mutable(jp_gen, gj, snap178)
                bc = list(p178)
                for bt in range(29):
                    r_cur = len(bc) - fast_len
                    if r_cur > 205: break
                    if sj.action == 0x00000479 and 203 <= r_cur <= 205 and -665.0 <= sj.fvel <= -615.0:
                        key = (r_cur, int(round(sj.fvel / 2.0)))
                        if key not in rel_states:
                            rel_states[key] = (r_cur, sj.fvel, jc.dump_mutable(jp_gen, gj), list(bc))
                    btn = 0x2000 if (bt == sk) else (0xA000 if sj.action == 0x00000479 else 0x2000)
                    m = float(m0) if bt < ke else 127.0
                    p = steer_yaw(sj, back0 - 600, btn=btn, mag=m)
                    gj.step_game(p); bc.append(p)
                    if sj.pos[1] < -4420.0 or abs(sj.pos[0] - 504.9) > 4.0:
                        break
    print(f"Collected {len(rel_states)} states in fv=[-665,-615] at r=203..205!", flush=True)

    # Check which states ESCAPE IMMEDIATELY on si=0 using US r=123 pad!!
    esc_count = 0
    for k in sorted(rel_states.keys()):
        r_cur, fv_r, snap_r, bc = rel_states[k]
        jc.restore_mutable(jp_gen, gj, snap_r)
        p0 = exact_cam_pad(us_states[123][1], us_states[123][0], sj.lakitu_yaw)
        gj.step_game(p0)
        if sj.action == 0x0100088C:
            esc_count += 1
            x1, z1 = sj.pos[0], sj.pos[2]
            # Trace si=1..7!
            rc = list(bc) + [p0]
            trace = [(r_cur + 1, round(x1, 1), round(z1, 1), round(sj.fvel, 1), hex(sj.action))]
            max_vy = -999.0; lf = None; kb_info = None; idle_info = None
            for si in range(1, 8):
                u_ly, up = us_states[min(123 + si, 130)]
                p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
                if sj.action in (0x0C400201, 0x04000440, 0x04000472, 0x04000471) and sj.fvel > 200.0:
                    idle_info = (si, sj.pos, sj.fvel, sj.action)
                    p7 = exact_cam_pad(us_states[127][1], us_states[127][0], sj.lakitu_yaw)
                    p = GamePad(0x8000, p7.stick_x, p7.stick_y)
                gj.step_game(p); rc.append(p)
                a11, v11 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
                if si <= 4:
                    trace.append((r_cur + si + 1, round(sj.pos[0], 1), round(sj.pos[1], 1), round(sj.pos[2], 1), round(sj.fvel, 1), hex(sj.action), int(a11)))
                if sj.action == 0x010208B0 and sj.fvel > 200.0 and 700.0 <= sj.pos[0] <= 1450.0:
                    kb_info = (si, sj.pos, sj.fvel, r_cur + si + 1)
                if sj.vel[1] > max_vy:
                    max_vy = sj.vel[1]
                    if max_vy > 110.0 and lf is None: lf = len(rc) - 1
            print(f"  ESCAPED!! r_rel={r_cur} fv={fv_r:.2f} kb={kb_info} idle={idle_info} vy={max_vy:.1f} | {trace}", flush=True)
            if max_vy > 120.0:
                max_y = sj.pos[1]
                for _ in range(70):
                    p = GamePad(0x8000, 0, 0); gj.step_game(p); rc.append(p)
                    if sj.pos[1] > max_y: max_y = sj.pos[1]
                out_p = os.path.join(OUT_DIR, "TTC_rocket_launch_only.m64")
                jc.save_m64(out_p, hdr, rc)
                print(f"\n🚀🚀🚀 BOOM!! FAST=1 ROCKET LAUNCHED!! {out_p} len={len(rc)} launch_f={lf} peak_vy={max_vy:.2f} peak_y={max_y:.2f} 🚀🚀🚀", flush=True)
                return
    print(f"Total immediate escapes in [-665,-615]: {esc_count}/{len(rel_states)}")


if __name__ == "__main__":
    main()
