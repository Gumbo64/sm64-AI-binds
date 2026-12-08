#!/usr/bin/env python3
"""4-CORE ZOOM-IN AROUND OUR d_c=6.54u HIT (w=65, dive_r=65, pos=(500.14,-716.52), x+z=-216.38, r=152)!!
Fine-tune:
1. w in 64..67, wait_f in 2..5, tmag in 20..50, turn_f in 6..8, yaw_off in -400..+600 -> exact fy = -8218 (+-120)!
2. Fine air-control sweep (scale/shift on US r=80..96 air frames) -> land at EXACT (503.1..504.93, -4407.00, -719.1..-720.97)
   with fv in [-8, +2] in ACT_LONG_JUMP_LAND (0x479)!
3. Lock BLJ using BOTH exact US r=97..122 camera-rotated pads AND fine blj_yaw sweep -> build fv <= -500 ->
   release into FAST=1 obj[11] bonk window (r=203..206 or 299..302) -> JUMP vy = +187.5 u/f!!"""
from __future__ import annotations

import concurrent.futures
import math
import os
import struct
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-3/ttc_rocket_fast1")
SEED_M64 = os.path.join(BASE, "tools/old_star_opt/scout-3/ttc_fast1_seed.m64")


def exact_cam_pad(up: GamePad, u_ly: int, j_ly: int) -> GamePad:
    if up.stick_x == 0 and up.stick_y == 0:
        return up
    d = (u_ly - j_ly) * (math.pi / 32768.0)
    c, s = math.cos(d), math.sin(d)
    ax, ay = up.stick_x, -up.stick_y
    return GamePad(up.button, max(-127, min(127, int(round(ax * c + ay * s)))), max(-127, min(127, int(round(-(-ax * s + ay * c))))))


def steer_yaw(sj, target_fyaw, btn=0, mag=80.0):
    diff = target_fyaw * (math.pi / 32768.0) - sj.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def try_blj_and_rocket(jp_gen, gj, sj, ac, fast_len, us_states, b_obj11):
    snap_479 = jc.dump_mutable(jp_gen, gj)
    p479 = list(ac)
    best_fv = 0.0
    fy0 = sj.yaw
    back0 = (fy0 + 32768)
    # Try exact US r=95..122 cam-rotated pads AND direct backward stick angles around back0!
    modes = ["US_EXACT"] + [("YAW", back0 + off, mag) for off in (-1200, -600, 0, 600, 1200) for mag in (75.0, 95.0)]
    for slide_w in (0, 1, 2, 3):
        for mode in modes:
            jc.restore_mutable(jp_gen, gj, snap_479)
            bc = list(p479)
            ok_s = True
            for k in range(slide_w):
                p = exact_cam_pad(us_states[95 + min(k, 1)][1], us_states[95 + min(k, 1)][0], sj.lakitu_yaw)
                gj.step_game(p); bc.append(p)
                if sj.action != 0x00000479 or sj.pos[1] < -4410.0:
                    ok_s = False; break
            if not ok_s:
                continue
            for bt in range(130):
                if sj.fvel < best_fv:
                    best_fv = sj.fvel
                if sj.fvel <= -420.0 and sj.action == 0x00000479:
                    ang11, vel11 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
                    if 2800.0 <= ang11 <= 5600.0 and vel11 < -100.0:
                        snap_rel = jc.dump_mutable(jp_gen, gj)
                        for rel_mode in range(4):
                            jc.restore_mutable(jp_gen, gj, snap_rel)
                            rc = list(bc)
                            peak_vy = -999.0
                            peak_y = -9999.0
                            launch_f = None
                            for rr in range(123, 131):
                                u_ly, up = us_states[rr]
                                if rel_mode == 0:
                                    p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
                                elif rel_mode == 1:
                                    if rr == 123:
                                        p = steer_yaw(sj, back0, btn=0x2000, mag=75.0)
                                    else:
                                        p = exact_cam_pad(us_states[rr - 1][1], us_states[rr - 1][0], sj.lakitu_yaw)
                                elif rel_mode == 2:
                                    if rr == 123:
                                        p = steer_yaw(sj, back0 + 8000, btn=0x2000, mag=85.0)
                                    elif rr == 124:
                                        p = steer_yaw(sj, back0 + 8000, btn=0x6000, mag=105.0)
                                    elif rr in (127, 128):
                                        p = GamePad(0x8000, 0, 0)
                                    else:
                                        p = GamePad(0x2000, 0, 0)
                                else:
                                    if rr == 123:
                                        p = GamePad(0x2000, 0, 0)
                                    elif rr == 124:
                                        p = GamePad(0x6000, 0, 0)
                                    elif rr in (126, 127, 128):
                                        p = GamePad(0x8000, 0, 0)
                                    else:
                                        p = GamePad(0, 0, 0)
                                gj.step_game(p); rc.append(p)
                                if sj.vel[1] > peak_vy:
                                    peak_vy = sj.vel[1]
                                    if peak_vy > 100.0 and launch_f is None:
                                        launch_f = len(rc) - 1
                                if sj.pos[1] > peak_y:
                                    peak_y = sj.pos[1]
                            if peak_vy > 100.0:
                                for _ in range(70):
                                    p = GamePad(0x8000, 0, 0)
                                    gj.step_game(p); rc.append(p)
                                    if sj.pos[1] > peak_y:
                                        peak_y = sj.pos[1]
                                return ("ROCKET", rc, launch_f, peak_vy, peak_y, (slide_w, mode, len(bc) - fast_len, rel_mode, ang11, vel11))
                        jc.restore_mutable(jp_gen, gj, snap_rel)
                if mode == "US_EXACT":
                    u_idx = 97 + (bt % 26)
                    # Ensure Z+A on 0x479, Z on 0x3000888!
                    u_ly, up = us_states[u_idx]
                    p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
                    btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
                    p = GamePad(btn, p.stick_x, p.stick_y)
                else:
                    _, by, bmag = mode
                    btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
                    p = steer_yaw(sj, by, btn=btn, mag=bmag)
                gj.step_game(p); bc.append(p)
                if sj.pos[1] < -4420.0:
                    break
    return ("NO_ROCKET", best_fv)


def worker_zoom(tasks, us_states_raw):
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, fast_pads = jc.load_m64(SEED_M64)
    fast_len = len(fast_pads)
    us_states = [(u_ly, GamePad(b, sx, sy)) for (u_ly, b, sx, sy) in us_states_raw]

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

    best = (999.0,)
    best_blj = (0.0,)
    for (w, dive_r) in tasks:
        jc.restore_mutable(jp_gen, gj, snap39)
        w_pads = list(base_pads)
        for _ in range(w):
            p = GamePad(0x8000, 0, 0)
            gj.step_game(p); w_pads.append(p)
        for r in range(39, 64):
            p = exact_cam_pad(us_states[r][1], us_states[r][0], sj.lakitu_yaw)
            gj.step_game(p); w_pads.append(p)
        landed_r = None
        for r in range(64, 78):
            u_ly, up = us_states[r]
            p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
            btn = (p.button & ~0x4000) | (0x4000 if r == dive_r else 0)
            p = GamePad(btn, p.stick_x, p.stick_y)
            gj.step_game(p); w_pads.append(p)
            fl_p = struct.unpack_from("<I", gj.read_memory(m_j + 0x68, 4))[0]
            if fl_p != 0:
                obj_p = struct.unpack_from("<I", gj.read_memory(fl_p + 0x2C, 4))[0]
                if obj_p == b_obj11 and abs(sj.pos[1] - struct.unpack_from("<f", gj.read_memory(m_j + 0x70, 4))[0]) < 2.0:
                    if sj.pos[0] < 745.0:
                        landed_r = r
                        break
        if landed_r is None:
            continue
        snap_land = jc.dump_mutable(jp_gen, gj)

        for wait_f in (2, 3, 4, 5):
            jc.restore_mutable(jp_gen, gj, snap_land)
            r_pads = list(w_pads)
            ok = True
            for _ in range(wait_f):
                p = GamePad(0, 0, 0)
                gj.step_game(p); r_pads.append(p)
                if sj.pos[1] < -4560.0: ok = False; break
            if not ok: continue
            snap_w = jc.dump_mutable(jp_gen, gj)

            for tmag in (28.0, 35.0, 42.0, 50.0):
                for yaw_off in (-400, -200, 0, 200, 400):
                    ty = -8218 + yaw_off
                    for turn_f in (6, 7, 8):
                        jc.restore_mutable(jp_gen, gj, snap_w)
                        cand = list(r_pads)
                        for tf in range(turn_f):
                            mag = 127.0 if tf >= turn_f - 2 else tmag
                            p = steer_yaw(sj, ty, btn=0, mag=mag)
                            gj.step_game(p); cand.append(p)
                        if sj.pos[1] < -4560.0: continue
                        p = steer_yaw(sj, ty, btn=0x2000, mag=127.0)
                        gj.step_game(p); cand.append(p)
                        if sj.action != 0x04808459: continue
                        dy_fy = ((sj.yaw - (-8218) + 32768) % 65536) - 32768
                        if abs(dy_fy) > 1200: continue
                        p = steer_yaw(sj, ty, btn=0xA006, mag=80.0)
                        gj.step_game(p); cand.append(p)
                        if sj.action != 0x03000888: continue
                        snap_lj = jc.dump_mutable(jp_gen, gj)
                        lj_pads = list(cand)

                        # Sweep pull-back start frame k_br in (3..15) and backward pull yaw/mag!
                        for k_br in (99, 4, 6, 8, 10, 12, 14):
                            for b_yaw_off in (0, -800, 800):
                                jc.restore_mutable(jp_gen, gj, snap_lj)
                                ac = list(lj_pads)
                                landed_479 = None
                                for ur in range(80, 112):
                                    t_air = ur - 80
                                    if k_br == 99 or t_air < k_br:
                                        u_idx = min(ur, 96)
                                        p = exact_cam_pad(us_states[u_idx][1], us_states[u_idx][0], sj.lakitu_yaw)
                                    else:
                                        p = steer_yaw(sj, sj.yaw + 32768 + b_yaw_off, btn=0x2000, mag=105.0)
                                    gj.step_game(p); ac.append(p)
                                    if sj.action == 0x00000479 and abs(sj.pos[1] - (-4407.0)) < 2.0:
                                        landed_479 = ur
                                        break
                                    if sj.pos[1] < -4520.0:
                                        break
                                if landed_479 is None:
                                    continue
                                d_c = math.hypot(sj.pos[0] - 504.93, sj.pos[2] - (-720.97))
                                if d_c < best[0]:
                                    best = (d_c, w, dive_r, wait_f, tmag, yaw_off, turn_f, k_br, b_yaw_off, sj.pos, sj.yaw, sj.fvel, len(ac) - fast_len)
                                if d_c < 14.0:
                                    res = try_blj_and_rocket(jp_gen, gj, sj, ac, fast_len, us_states, b_obj11)
                                    if res[0] == "ROCKET":
                                        return ("ROCKET", res[1], res[2], res[3], res[4], (w, dive_r, wait_f, tmag, yaw_off, turn_f, k_br, b_yaw_off, d_c, sj.pos, sj.yaw, res[5]))
                                    if res[1] < best_blj[0]:
                                        best_blj = (res[1], d_c, w, wait_f, tmag, yaw_off, turn_f, k_br, b_yaw_off, sj.pos, sj.yaw, sj.fvel)
                                        if res[1] < -60.0:
                                            print(f"  *** [w={w}] BLJ PROGRESS fv={res[1]:.1f} d_c={d_c:.2f} land=({sj.pos[0]:.2f},{sj.pos[2]:.2f}) fy={sj.yaw} fv0={sj.fvel:.2f} ***", flush=True)
    return ("MISS", best, best_blj)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    gu = us_gen.create_game()
    su = jc.FastState(gu, jc.US)
    for f in range(123390):
        gu.step_game(us_pads[f])
    us_states_raw = []
    for r in range(132):
        up = us_pads[123390 + r]
        us_states_raw.append((su.lakitu_yaw, up.button, up.stick_x, up.stick_y))
        gu.step_game(up)

    chunks = [[(65, 65), (64, 65)], [(66, 65), (65, 66)], [(67, 65), (66, 66)], [(68, 65), (69, 65)]]
    print("Launching 4-core ZOOM-IN around d_c=6.54u hit (w=64..69, dive_r=65/66)...", flush=True)
    with concurrent.futures.ProcessPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(worker_zoom, c, us_states_raw) for c in chunks]
        for fut in concurrent.futures.as_completed(futs):
            res = fut.result()
            if res[0] == "ROCKET":
                _, pads, launch_f, peak_vy, peak_y, meta = res
                print(f"\n*** BOOM!! FAST=1 ROCKET LAUNCHED!! launch_f={launch_f} peak_vy={peak_vy:.2f} peak_y={peak_y:.2f} meta={meta} ***", flush=True)
                hdr, _ = jc.load_m64(SEED_M64)
                out_path = os.path.join(OUT_DIR, "TTC_rng_free_rocket_JP.m64")
                jc.save_m64(out_path, hdr, pads)
                print(f"Saved: {out_path} ({len(pads)} frames)", flush=True)
                ex.shutdown(wait=False, cancel_futures=True)
                return
            else:
                print(f"Worker done: best_d={res[1]} | best_blj={res[2]}", flush=True)


if __name__ == "__main__":
    main()
