#!/usr/bin/env python3
"""4-CORE FAST=1 (100% RNG+GT-FREE!) TTC PENDULUM-BONK ROCKET LAUNCHER (#250)!
From ttc_fast1_seed.m64 (or _seed_fast1.m64):
1. Land on obj[11] (w=64..76, dive_r=99/65/66/67/68, brake=0/1/2).
2. Let Mario settle to ACT_IDLE (fv==0) on obj[11] -> 1f stick snaps fy INSTANTLY to EXACT -8218!
3. Z -> Z+A LONG JUMP at exact fy=-8218 straight into (504.93, -4407.00, -720.97) corner!
4. Lock BLJ at (504.93, -4407.00, -720.97) until fv <= -600 AND abs_r hits FAST=1 obj[11] bonk window (203..206 or 299..302)!
5. Release via US r=123..128 -> obj[11] BONK (fv=+598) -> ACT_IDLE -> JUMP vy=+187.5 u/f up the tower!!
6. Immediately save runs/old_star_opt/scout-3/ttc_rocket_fast1/TTC_rng_free_rocket_JP.m64 and verify Frame-0 + 5/5 RNG!"""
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


def worker_search(w_list, us_states_raw):
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, fast_pads = jc.load_m64(SEED_M64)
    us_states = [(u_ly, GamePad(b, sx, sy)) for (u_ly, b, sx, sy) in us_states_raw]

    gj = jp_gen.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in fast_pads:
        gj.step_game(p)
    base_pads = list(fast_pads)
    for r in range(39):
        p = us_pads[123390 + r]
        gj.step_game(p)
        base_pads.append(p)
    snap39 = jc.dump_mutable(jp_gen, gj)
    m_j = jc.JP["gMarioStates"]
    pool_j = jc.JP["gObjectPool"]
    b_obj11 = pool_j + 11 * 0x260

    best_info = (999.0,)
    for w in w_list:
        jc.restore_mutable(jp_gen, gj, snap39)
        w_pads = list(base_pads)
        for _ in range(w):
            p = GamePad(0x8000, 0, 0)
            gj.step_game(p); w_pads.append(p)
        for r in range(39, 64):
            p = exact_cam_pad(us_states[r][1], us_states[r][0], sj.lakitu_yaw)
            gj.step_game(p); w_pads.append(p)
        snap64 = jc.dump_mutable(jp_gen, gj)

        for dive_r, brake in ((99, 1), (99, 0), (99, 2), (65, 0), (66, 0), (67, 1), (67, 2)):
            jc.restore_mutable(jp_gen, gj, snap64)
            l_pads = list(w_pads)
            landed_r = None
            for r in range(64, 79):
                u_ly, up = us_states[r]
                p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
                if dive_r != 67:
                    btn = p.button & ~0x4000
                    if r == dive_r:
                        btn |= 0x4000
                    p = GamePad(btn, p.stick_x, p.stick_y)
                if brake == 1 and r >= 68:
                    p = GamePad(p.button, 0, 0)
                elif brake == 2 and r >= 68:
                    p = GamePad(p.button, -p.stick_x, -p.stick_y)
                gj.step_game(p); l_pads.append(p)
                fl_p = struct.unpack_from("<I", gj.read_memory(m_j + 0x68, 4))[0]
                if fl_p != 0:
                    obj_p = struct.unpack_from("<I", gj.read_memory(fl_p + 0x2C, 4))[0]
                    if obj_p == b_obj11 and abs(sj.pos[1] - struct.unpack_from("<f", gj.read_memory(m_j + 0x70, 4))[0]) < 2.0:
                        if sj.pos[0] < 735.0:
                            landed_r = r
                            break
            if landed_r is None:
                continue
            snap_land = jc.dump_mutable(jp_gen, gj)

            # Wait on obj[11] until ACT_IDLE (or ride_f = 1..14 frames with neutral stick!)
            for ride_f in range(1, 16):
                jc.restore_mutable(jp_gen, gj, snap_land)
                r_pads = list(l_pads)
                still_on = True
                for _ in range(ride_f):
                    p = GamePad(0, 0, 0)
                    gj.step_game(p); r_pads.append(p)
                    if sj.pos[1] < -4560.0:
                        still_on = False
                        break
                if not still_on or sj.action not in (0x0C400201, 0x04000440, 0x04000472, 0x04000471):
                    continue
                if sj.fvel > 4.0:
                    continue
                snap_idle = jc.dump_mutable(jp_gen, gj)

                # Snap fy directly to -8218 (+ small offset) -> run 1f -> Z crouch-slide -> Z+A long jump!
                for yaw_off in (0, -200, 200, -500, 500):
                    ty = -8218 + yaw_off
                    for run_f in (1, 2):
                        for rmag in (80.0, 110.0, 127.0):
                            jc.restore_mutable(jp_gen, gj, snap_idle)
                            cand = list(r_pads)
                            for _ in range(run_f):
                                p = steer_yaw(sj, ty, btn=0, mag=rmag)
                                gj.step_game(p); cand.append(p)
                            # Z crouch-slide
                            p = steer_yaw(sj, ty, btn=0x2000, mag=127.0)
                            gj.step_game(p); cand.append(p)
                            if sj.action != 0x04808459:
                                continue
                            # Check fy is close to -8218!
                            dy_fy = ((sj.yaw - (-8218) + 32768) % 65536) - 32768
                            if abs(dy_fy) > 1500:
                                continue
                            # Z+A long jump!
                            p = steer_yaw(sj, ty, btn=0xA006, mag=80.0)
                            gj.step_game(p); cand.append(p)
                            if sj.action != 0x03000888:
                                continue
                            snap_lj = jc.dump_mutable(jp_gen, gj)
                            lj_pads = list(cand)

                            # Test air-control modes: (0) exact US r=80..96, (1..4) steer backward early/late!
                            for air_mode in (0, 1, 2, 3, 4):
                                jc.restore_mutable(jp_gen, gj, snap_lj)
                                ac = list(lj_pads)
                                landed_479 = None
                                for ur in range(80, 108):
                                    if air_mode == 0:
                                        u_idx = min(ur, 96)
                                        p = exact_cam_pad(us_states[u_idx][1], us_states[u_idx][0], sj.lakitu_yaw)
                                    elif air_mode == 1:
                                        # Steer forward until x < 530, then pull backward (23500)!
                                        if sj.pos[0] > 530.0:
                                            p = steer_yaw(sj, ty, btn=0xA000, mag=80.0)
                                        else:
                                            p = steer_yaw(sj, 23500, btn=0x2000, mag=85.0)
                                    elif air_mode == 2:
                                        if sj.pos[0] > 518.0:
                                            p = steer_yaw(sj, ty, btn=0xA000, mag=80.0)
                                        else:
                                            p = steer_yaw(sj, 23800, btn=0x2000, mag=90.0)
                                    elif air_mode == 3:
                                        if sj.pos[0] > 542.0:
                                            p = steer_yaw(sj, ty, btn=0xA000, mag=100.0)
                                        else:
                                            p = steer_yaw(sj, 23400, btn=0x2000, mag=75.0)
                                    else:
                                        # Neutral until x < 515 then pull back
                                        if sj.pos[0] > 515.0:
                                            p = GamePad(0xA000, 0, 0)
                                        else:
                                            p = steer_yaw(sj, 24000, btn=0x2000, mag=80.0)
                                    gj.step_game(p); ac.append(p)
                                    if sj.action == 0x00000479 and abs(sj.pos[1] - (-4407.0)) < 2.0:
                                        landed_479 = ur
                                        break
                                    if sj.pos[1] < -4520.0:
                                        break
                                if landed_479 is None:
                                    continue
                                d_c = math.hypot(sj.pos[0] - 504.93, sj.pos[2] - (-720.97))
                                if d_c < best_info[0]:
                                    best_info = (d_c, w, dive_r, brake, ride_f, yaw_off, run_f, rmag, air_mode, sj.pos, sj.yaw, sj.fvel, len(ac) - len(fast_pads))
                                if d_c > 25.0:
                                    continue

                                # TRY LOCKING BLJ AT (504.93, -4407.00, -720.97)!!
                                # First let Mario slide up to 6 frames in 0x479 if x<504.8, or jump immediately with US r=97..122!
                                snap_479 = jc.dump_mutable(jp_gen, gj)
                                p479 = list(ac)
                                for slide_w in (0, 1, 2, 3):
                                    for blj_yaw in (23400, 23800, 24200, 24550):
                                        jc.restore_mutable(jp_gen, gj, snap_479)
                                        bc = list(p479)
                                        ok_s = True
                                        for _ in range(slide_w):
                                            p = steer_yaw(sj, blj_yaw, btn=0x2000, mag=75.0)
                                            gj.step_game(p); bc.append(p)
                                            if sj.action != 0x00000479 or sj.pos[1] < -4410.0:
                                                ok_s = False; break
                                        if not ok_s:
                                            continue
                                        # Now BLJ up to 90 frames! Check every time fv <= -500 AND abs_r is near obj[11] bonk window!
                                        min_fv = sj.fvel
                                        for bt in range(110):
                                            cur_r = len(bc) - len(fast_pads)
                                            # Check if ready to release into obj[11]!!
                                            if sj.fvel <= -500.0 and sj.action == 0x00000479:
                                                ang11, vel11 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
                                                if 3200.0 <= ang11 <= 5400.0 and vel11 < -150.0:
                                                    # TEST RELEASE RIGHT NOW!!
                                                    snap_rel = jc.dump_mutable(jp_gen, gj)
                                                    for rel_mode in range(3):
                                                        jc.restore_mutable(jp_gen, gj, snap_rel)
                                                        rc = list(bc)
                                                        peak_vy = -999.0
                                                        peak_y = -9999.0
                                                        launch_f = None
                                                        for rr in range(123, 130):
                                                            u_ly, up = us_states[rr]
                                                            if rel_mode == 0:
                                                                p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
                                                            elif rel_mode == 1:
                                                                if rr == 123:
                                                                    p = steer_yaw(sj, sj.yaw + 32768 + 8000, btn=0x2000, mag=85.0)
                                                                elif rr == 124:
                                                                    p = steer_yaw(sj, sj.yaw + 32768 + 8000, btn=0x6000, mag=105.0)
                                                                elif rr == 127:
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
                                                            # Coast 65 frames up the tower!
                                                            for _ in range(65):
                                                                p = GamePad(0x8000, 0, 0)
                                                                gj.step_game(p); rc.append(p)
                                                                if sj.pos[1] > peak_y:
                                                                    peak_y = sj.pos[1]
                                                            return ("ROCKET", rc, launch_f, peak_vy, peak_y, (w, dive_r, brake, ride_f, yaw_off, run_f, rmag, air_mode, slide_w, blj_yaw, cur_r, rel_mode))
                                                    jc.restore_mutable(jp_gen, gj, snap_rel)

                                            # Keep pumping BLJ!
                                            btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
                                            p = steer_yaw(sj, blj_yaw, btn=btn, mag=85.0)
                                            gj.step_game(p); bc.append(p)
                                            if sj.fvel < min_fv:
                                                min_fv = sj.fvel
                                            if sj.pos[1] < -4420.0:
                                                break
                                        if min_fv < -200.0:
                                            print(f"  [w={w}] BLJ min_fv={min_fv:.1f} d_c={d_c:.2f} fy={sj.yaw} end=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})", flush=True)
    return ("MISS", best_info)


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

    # Split w=64..79 across 4 workers!
    chunks = [[64, 68, 72, 76], [65, 69, 73, 77], [66, 70, 74, 78], [67, 71, 75, 79]]
    print(f"Launching 4-core FAST=1 rocket blitz across w=64..79...", flush=True)
    with concurrent.futures.ProcessPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(worker_search, c, us_states_raw) for c in chunks]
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
                print(f"Worker finished: best={res[1]}", flush=True)


if __name__ == "__main__":
    main()
