#!/usr/bin/env python3
"""1T (nice -n 10) EXACT r_rel = 203..204 FAST=1 ROCKET LAUNCHER!!
Math match:
  US r=123..127: obj11 = 4573 -> 4326 -> 4066 -> 3793 -> 3507 (ACT_IDLE fv=+598 -> JUMP vy=+187.5!)
  FAST=1 r=203..207: obj11 = 4784 -> 4498 -> 4190 -> 3860 -> 3508 (1 s16 unit from US 3507!!)
We already locked (504.95, -4407.00, -720.92) at r0=181 (just 2-4 frames too late to reach fv=-630 at r=203!).
Now sweep w=59..65, wait_f=1..4, turn_f=6..8, tmag=35..65, k_br=6..10 to lock at r0 <= 179 ->
hit fv in [-540..-740] at EXACTLY r_rel = 202, 203, 204 -> release -> BONK obj[11] -> JUMP vy > +140 u/f!!"""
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
        p = us_pads[123390 + r]
        gj.step_game(p); base_pads.append(p)
    snap39 = jc.dump_mutable(jp_gen, gj)
    m_j = jc.JP["gMarioStates"]
    b_obj11 = jc.JP["gObjectPool"] + 11 * 0x260

    early_locks = []
    for w in range(60, 66):
        jc.restore_mutable(jp_gen, gj, snap39)
        w_pads = list(base_pads)
        for _ in range(w):
            p = GamePad(0x8000, 0, 0); gj.step_game(p); w_pads.append(p)
        for r in range(39, 64):
            p = exact_cam_pad(us_states[r][1], us_states[r][0], sj.lakitu_yaw)
            gj.step_game(p); w_pads.append(p)
        snap64 = jc.dump_mutable(jp_gen, gj)

        for dive_r in (65, 64, 66):
            jc.restore_mutable(jp_gen, gj, snap64)
            l_pads = list(w_pads)
            landed_r = None
            for r in range(64, 78):
                u_ly, up = us_states[r]
                p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
                btn = (p.button & ~0x4000) | (0x4000 if r == dive_r else 0)
                p = GamePad(btn, p.stick_x, p.stick_y)
                gj.step_game(p); l_pads.append(p)
                fl_p = struct.unpack_from("<I", gj.read_memory(m_j + 0x68, 4))[0]
                if fl_p != 0:
                    obj_p = struct.unpack_from("<I", gj.read_memory(fl_p + 0x2C, 4))[0]
                    if obj_p == b_obj11 and abs(sj.pos[1] - struct.unpack_from("<f", gj.read_memory(m_j + 0x70, 4))[0]) < 2.0 and sj.pos[0] < 755.0:
                        landed_r = r
                        break
            if landed_r is None:
                continue
            print(f"w={w} dive_r={dive_r}: landed on obj[11] @r={landed_r} (abs={len(l_pads)-fast_len}) pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})", flush=True)
            snap_land = jc.dump_mutable(jp_gen, gj)

            for wait_f in (1, 2, 3, 4):
                jc.restore_mutable(jp_gen, gj, snap_land)
                r_pads = list(l_pads)
                ok = True
                for _ in range(wait_f):
                    p = GamePad(0, 0, 0); gj.step_game(p); r_pads.append(p)
                    if sj.pos[1] < -4560.0: ok = False; break
                if not ok: continue
                snap_w = jc.dump_mutable(jp_gen, gj)

                for tmag in (36.0, 42.0, 50.0, 60.0):
                    for yoff in (200, 275, 350):
                        ty = -8218 + yoff
                        for turn_f in (6, 7, 8):
                            jc.restore_mutable(jp_gen, gj, snap_w)
                            cand = list(r_pads)
                            for tf in range(turn_f):
                                mag = 127.0 if tf >= turn_f - 2 else tmag
                                p = steer_yaw(sj, ty, btn=0, mag=mag); gj.step_game(p); cand.append(p)
                            if sj.pos[1] < -4560.0: continue
                            p = steer_yaw(sj, ty, btn=0x2000, mag=127.0); gj.step_game(p); cand.append(p)
                            if sj.action != 0x04808459: continue
                            dy_fy = ((sj.yaw - (-8218) + 32768) % 65536) - 32768
                            if abs(dy_fy) > 250: continue
                            p = steer_yaw(sj, ty, btn=0xA006, mag=80.0); gj.step_game(p); cand.append(p)
                            if sj.action != 0x03000888: continue
                            snap_lj = jc.dump_mutable(jp_gen, gj)
                            lj_pads = list(cand)

                            for k_br in (6, 7, 8, 9, 10):
                                for b_yaw_off in (-600, -400, -200, 0):
                                    for b_mag in (95.0, 110.0, 127.0):
                                        jc.restore_mutable(jp_gen, gj, snap_lj)
                                        ac = list(lj_pads)
                                        landed_479 = False
                                        for ur in range(80, 112):
                                            t_air = ur - 80
                                            if t_air < k_br:
                                                u_idx = min(ur, 96)
                                                p = exact_cam_pad(us_states[u_idx][1], us_states[u_idx][0], sj.lakitu_yaw)
                                            else:
                                                p = steer_yaw(sj, sj.yaw + 32768 + b_yaw_off, btn=0x2000, mag=b_mag)
                                            gj.step_game(p); ac.append(p)
                                            if sj.action == 0x00000479 and abs(sj.pos[1] - (-4407.0)) < 2.0:
                                                landed_479 = True
                                                break
                                            if sj.pos[1] < -4520.0:
                                                break
                                        if not landed_479:
                                            continue
                                        r0 = len(ac) - fast_len
                                        d_c = math.hypot(sj.pos[0] - 504.93, sj.pos[2] - (-720.97))
                                        if d_c < 2.0 and r0 <= 179:
                                            print(f"  *** EARLY LOCK!! r0={r0} d_c={d_c:.2f} fy={sj.yaw} fv0={sj.fvel:.2f} w={w} dr={dive_r} wf={wait_f} tm={tmag} yo={yoff} tf={turn_f} kb={k_br} byo={b_yaw_off} bm={b_mag} ***", flush=True)
                                            early_locks.append((r0, d_c, sj.yaw, sj.fvel, w, dive_r, wait_f, tmag, yoff, turn_f, k_br, b_yaw_off, b_mag))
                                            # IMMEDIATELY TEST BLJ -> RELEASE AT r_rel = 202..205!!
                                            snap_479 = jc.dump_mutable(jp_gen, gj)
                                            back0 = sj.yaw + 32768
                                            for off in (-600, -400, -200, 0):
                                                for mlj, mld in ((127.0, 65.0), (105.0, 65.0), (85.0, 65.0), (65.0, 65.0), (127.0, 127.0)):
                                                    jc.restore_mutable(jp_gen, gj, snap_479)
                                                    bc = list(ac)
                                                    for bt in range(32):
                                                        r_cur = len(bc) - fast_len
                                                        if r_cur > 206: break
                                                        if sj.action == 0x00000479 and 202 <= r_cur <= 205 and -760.0 <= sj.fvel <= -500.0:
                                                            snap_rel = jc.dump_mutable(jp_gen, gj)
                                                            for sc in (1.0, 0.9, 1.1, 0.75, 0.5, 0.0):
                                                                for tw in (0, -400, 400):
                                                                    jc.restore_mutable(jp_gen, gj, snap_rel)
                                                                    rc = list(bc)
                                                                    max_vy = -999.0; max_y = -9999.0; lf = None; kb_pos = None; kb_fv = 0.0
                                                                    for step_i in range(9):
                                                                        rr = min(123 + step_i, 130)
                                                                        u_ly, up = us_states[rr]
                                                                        p = exact_cam_pad(up, u_ly + (tw if step_i <= 1 else 0), sj.lakitu_yaw)
                                                                        if step_i <= 1 and sc != 1.0:
                                                                            p = GamePad(p.button, max(-127, min(127, int(round(p.stick_x * sc)))), max(-127, min(127, int(round(p.stick_y * sc)))))
                                                                        if sj.action in (0x0C400201, 0x04000440, 0x04000472, 0x04000471) and sj.fvel > 250.0:
                                                                            p7 = exact_cam_pad(us_states[127][1], us_states[127][0], sj.lakitu_yaw)
                                                                            p = GamePad(0x8000, p7.stick_x, p7.stick_y)
                                                                        gj.step_game(p); rc.append(p)
                                                                        if sj.action == 0x010208B0 and sj.fvel > 250.0 and 850.0 <= sj.pos[0] <= 1250.0:
                                                                            kb_fv = sj.fvel; kb_pos = sj.pos
                                                                        if sj.vel[1] > max_vy:
                                                                            max_vy = sj.vel[1]
                                                                            if max_vy > 110.0 and lf is None: lf = len(rc) - 1
                                                                        if sj.pos[1] > max_y: max_y = sj.pos[1]
                                                                    if kb_pos is not None or max_vy > 110.0:
                                                                        print(f"    *** BONK/LAUNCH!! r_rel={r_cur} fv0={sj.fvel:.1f} kb_fv={kb_fv:.1f} kb_pos={kb_pos} vy={max_vy:.2f} lf={lf} sc={sc} tw={tw} ***", flush=True)
                                                                    if max_vy > 120.0:
                                                                        for _ in range(70):
                                                                            p = GamePad(0x8000, 0, 0); gj.step_game(p); rc.append(p)
                                                                            if sj.pos[1] > max_y: max_y = sj.pos[1]
                                                                        out_p = os.path.join(OUT_DIR, "TTC_rocket_launch_only.m64")
                                                                        jc.save_m64(out_p, hdr, rc)
                                                                        print(f"\n🚀🚀🚀 BOOM!! FAST=1 ROCKET LAUNCHED!! {out_p} len={len(rc)} launch_f={lf} peak_vy={max_vy:.2f} peak_y={max_y:.2f} r_rel={r_cur} 🚀🚀🚀", flush=True)
                                                                        return
                                                            jc.restore_mutable(jp_gen, gj, snap_rel)
                                                        btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
                                                        m = mld if (sj.action == 0x00000479) else mlj
                                                        p = steer_yaw(sj, back0 + off, btn=btn, mag=m)
                                                        gj.step_game(p); bc.append(p)
                                                        if sj.pos[1] < -4420.0: break
    print(f"Done. early_locks={len(early_locks)}")


if __name__ == "__main__":
    main()
