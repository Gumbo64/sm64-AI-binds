#!/usr/bin/env python3
"""4-CORE LASER LOCK ON OUR d_c=1.26u, fv=-97.7 FAST=1 BLJ HIT!!
Exact seed: w=65, dive_r=65, wait_f=4, tmag=42.0, turn_f=7, k_br=8, b_yaw_off=-800
-> landed at (504.11, -4407.00, -720.00), fy=-8442, fv=-1.50, r=181!
Now dial yaw_off so fy hits EXACT -8218 (+-40!) AND sweep fine BLJ stick angle/mag ->
pump fv = -1.50 -> -630 at r=203..206 -> release into obj[11] -> JUMP vy=+187.5 u/f!!"""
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
    back0 = fy0 + 32768

    # First check exact US r=95..122 cam-rotated pads AND fine angle sweep around back0!
    modes = [("US", 0, 0)] + [("YAW", back0 + off, mag) for off in range(-1800, 1801, 200) for mag in (65.0, 85.0, 110.0)]
    for slide_w in (0, 1, 2, 3, 4):
        for mode in modes:
            jc.restore_mutable(jp_gen, gj, snap_479)
            bc = list(p479)
            ok_s = True
            for k in range(slide_w):
                if mode[0] == "US":
                    p = exact_cam_pad(us_states[95 + min(k, 1)][1], us_states[95 + min(k, 1)][0], sj.lakitu_yaw)
                else:
                    p = steer_yaw(sj, mode[1], btn=0x2000, mag=60.0)
                gj.step_game(p); bc.append(p)
                if sj.action != 0x00000479 or sj.pos[1] < -4410.0:
                    ok_s = False; break
            if not ok_s:
                continue

            for bt in range(140):
                if sj.fvel < best_fv:
                    best_fv = sj.fvel
                # Check release into obj[11] whenever fv <= -400!
                if sj.fvel <= -400.0 and sj.action == 0x00000479:
                    ang11, vel11 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
                    if 2500.0 <= ang11 <= 5800.0 and vel11 < -80.0:
                        snap_rel = jc.dump_mutable(jp_gen, gj)
                        for rel_mode in range(6):
                            jc.restore_mutable(jp_gen, gj, snap_rel)
                            rc = list(bc)
                            peak_vy = -999.0
                            peak_y = -9999.0
                            launch_f = None
                            for rr in range(123, 132):
                                u_ly, up = us_states[min(rr, 130)]
                                if rel_mode == 0:
                                    p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
                                elif rel_mode == 1:
                                    if rr == 123:
                                        p = steer_yaw(sj, back0, btn=0x2000, mag=60.0)
                                    else:
                                        p = exact_cam_pad(us_states[min(rr - 1, 130)][1], us_states[min(rr - 1, 130)][0], sj.lakitu_yaw)
                                elif rel_mode == 2:
                                    # Wait 1 extra Z+A / Z cycle? No, steer straight off corner!
                                    if rr == 123:
                                        p = steer_yaw(sj, back0 + 9000, btn=0x2000, mag=90.0)
                                    elif rr == 124:
                                        p = steer_yaw(sj, back0 + 9000, btn=0x6000, mag=110.0)
                                    elif rr in (127, 128):
                                        p = GamePad(0x8000, 0, 0)
                                    else:
                                        p = GamePad(0x2000, 0, 0)
                                elif rel_mode == 3:
                                    if rr == 123:
                                        p = steer_yaw(sj, back0 - 9000, btn=0x2000, mag=90.0)
                                    elif rr == 124:
                                        p = steer_yaw(sj, back0 - 9000, btn=0x6000, mag=110.0)
                                    elif rr in (127, 128):
                                        p = GamePad(0x8000, 0, 0)
                                    else:
                                        p = GamePad(0x2000, 0, 0)
                                elif rel_mode == 4:
                                    if rr == 123:
                                        p = GamePad(0x2000, 0, 0)
                                    elif rr == 124:
                                        p = GamePad(0x6000, 0, 0)
                                    elif rr in (126, 127, 128):
                                        p = GamePad(0x8000, 0, 0)
                                    else:
                                        p = GamePad(0, 0, 0)
                                else:
                                    # Auto-jump on ACT_IDLE (0xc400201) after ACT_BACKWARD_AIR_KB (0x10208b0)!
                                    if rr == 123:
                                        p = exact_cam_pad(us_states[123][1], us_states[123][0], sj.lakitu_yaw)
                                    elif rr == 124:
                                        p = exact_cam_pad(us_states[124][1], us_states[124][0], sj.lakitu_yaw)
                                    elif sj.action == 0x0C400201 and sj.fvel > 300.0:
                                        p = exact_cam_pad(us_states[127][1], us_states[127][0], sj.lakitu_yaw)
                                    else:
                                        p = exact_cam_pad(us_states[min(rr, 126)][1], us_states[min(rr, 126)][0], sj.lakitu_yaw)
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
                                return ("ROCKET", rc, launch_f, peak_vy, peak_y, (slide_w, mode, len(bc) - fast_len, rel_mode, ang11, vel11, sj.fvel))
                        jc.restore_mutable(jp_gen, gj, snap_rel)

                if mode[0] == "US":
                    u_idx = 97 + (bt % 26)
                    u_ly, up = us_states[u_idx]
                    p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
                    btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
                    p = GamePad(btn, p.stick_x, p.stick_y)
                else:
                    btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
                    p = steer_yaw(sj, mode[1], btn=btn, mag=mode[2])
                gj.step_game(p); bc.append(p)
                if sj.pos[1] < -4420.0:
                    break
    return ("NO_ROCKET", best_fv)


def worker_laser(yaw_offs, us_states_raw):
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
    for _ in range(65):
        p = GamePad(0x8000, 0, 0)
        gj.step_game(p); base_pads.append(p)
    for r in range(39, 64):
        p = exact_cam_pad(us_states[r][1], us_states[r][0], sj.lakitu_yaw)
        gj.step_game(p); base_pads.append(p)
    m_j = jc.JP["gMarioStates"]
    b_obj11 = jc.JP["gObjectPool"] + 11 * 0x260
    for r in range(64, 78):
        u_ly, up = us_states[r]
        p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
        btn = (p.button & ~0x4000) | (0x4000 if r == 65 else 0)
        p = GamePad(btn, p.stick_x, p.stick_y)
        gj.step_game(p); base_pads.append(p)
        fl_p = struct.unpack_from("<I", gj.read_memory(m_j + 0x68, 4))[0]
        if fl_p != 0:
            obj_p = struct.unpack_from("<I", gj.read_memory(fl_p + 0x2C, 4))[0]
            if obj_p == b_obj11 and abs(sj.pos[1] - struct.unpack_from("<f", gj.read_memory(m_j + 0x70, 4))[0]) < 2.0 and sj.pos[0] < 745.0:
                break
    snap_land = jc.dump_mutable(jp_gen, gj)
    l_pads = list(base_pads)

    best_blj = (0.0,)
    for wait_f in (4, 3, 5):
        jc.restore_mutable(jp_gen, gj, snap_land)
        r_pads = list(l_pads)
        for _ in range(wait_f):
            p = GamePad(0, 0, 0)
            gj.step_game(p); r_pads.append(p)
        snap_w = jc.dump_mutable(jp_gen, gj)

        for yaw_off in yaw_offs:
            ty = -8218 + yaw_off
            for tmag in (38.0, 40.0, 42.0, 44.0, 46.0):
                for turn_f in (7, 6, 8):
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
                    if abs(dy_fy) > 400: continue
                    p = steer_yaw(sj, ty, btn=0xA006, mag=80.0)
                    gj.step_game(p); cand.append(p)
                    if sj.action != 0x03000888: continue
                    snap_lj = jc.dump_mutable(jp_gen, gj)
                    lj_pads = list(cand)

                    for k_br in (7, 8, 9, 10):
                        for b_yaw_off in (-1200, -1000, -800, -600, -400, 0):
                            for b_mag in (90.0, 105.0, 120.0):
                                jc.restore_mutable(jp_gen, gj, snap_lj)
                                ac = list(lj_pads)
                                landed_479 = None
                                for ur in range(80, 112):
                                    t_air = ur - 80
                                    if t_air < k_br:
                                        u_idx = min(ur, 96)
                                        p = exact_cam_pad(us_states[u_idx][1], us_states[u_idx][0], sj.lakitu_yaw)
                                    else:
                                        p = steer_yaw(sj, sj.yaw + 32768 + b_yaw_off, btn=0x2000, mag=b_mag)
                                    gj.step_game(p); ac.append(p)
                                    if sj.action == 0x00000479 and abs(sj.pos[1] - (-4407.0)) < 2.0:
                                        landed_479 = ur
                                        break
                                    if sj.pos[1] < -4520.0:
                                        break
                                if landed_479 is None:
                                    continue
                                d_c = math.hypot(sj.pos[0] - 504.93, sj.pos[2] - (-720.97))
                                if d_c > 5.0:
                                    continue
                                res = try_blj_and_rocket(jp_gen, gj, sj, ac, fast_len, us_states, b_obj11)
                                if res[0] == "ROCKET":
                                    return ("ROCKET", res[1], res[2], res[3], res[4], (wait_f, yaw_off, tmag, turn_f, k_br, b_yaw_off, b_mag, d_c, sj.yaw, res[5]))
                                if res[1] < best_blj[0]:
                                    best_blj = (res[1], d_c, wait_f, yaw_off, tmag, turn_f, k_br, b_yaw_off, b_mag, sj.pos, sj.yaw, sj.fvel)
                                    if res[1] < -100.0:
                                        print(f"  *** DEEP BLJ fv={res[1]:.1f} d_c={d_c:.2f} fy={sj.yaw} yoff={yaw_off} tmag={tmag} k_br={k_br} ***", flush=True)
    return ("MISS", best_blj)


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

    # Fine yaw_off sweep from -100 to +500 across 4 workers!
    all_y = list(range(-50, 451, 25))
    chunks = [all_y[i::4] for i in range(4)]
    print("Launching 4-core LASER LOCK on FAST=1 BLJ corner (w=65, fy->-8218 exact)...", flush=True)
    with concurrent.futures.ProcessPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(worker_laser, c, us_states_raw) for c in chunks]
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
                print(f"Worker done: best_blj={res[1]}", flush=True)


if __name__ == "__main__":
    main()
