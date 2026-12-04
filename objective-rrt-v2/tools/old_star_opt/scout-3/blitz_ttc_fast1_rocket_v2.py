#!/usr/bin/env python3
"""4-CORE FAST=1 (100% RNG+GT-FREE!) TTC PENDULUM-BONK ROCKET BLITZ v2 (#250 + #251)!
Fix from task-2026:
- Mario landed on obj[11] at (658.2, -4406.2, -768.2) and slid to x=612 (hitting pendulum arm wall 0x54e!).
- Instead, brake immediately on landing (or replay US r=74..100 directly from landing!) so Mario stays at
  x=625..665 (clear of pendulum arm!), snaps fy=-8218 -> Z -> Z+A LONG JUMP directly into (504.93, -4407.00, -720.97)
  -> BLJ to fv <= -550 -> release at FAST=1 obj[11] bonk window -> JUMP vy=+187.5 u/f!!"""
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
    """Given Mario in ACT_LONG_JUMP_LAND (0x479) near (504.93,-4407,-720.97), lock BLJ & fire rocket!"""
    snap_479 = jc.dump_mutable(jp_gen, gj)
    p479 = list(ac)
    best_fv = 0.0
    for slide_w in (0, 1, 2, 3, 4):
        for blj_yaw in (23400, 23800, 24200, 24550, 23000):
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
            for bt in range(130):
                if sj.fvel < best_fv:
                    best_fv = sj.fvel
                # Check if ready to release into obj[11]!!
                if sj.fvel <= -450.0 and sj.action == 0x00000479:
                    ang11, vel11 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
                    if 3000.0 <= ang11 <= 5600.0 and vel11 < -120.0:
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
                                    # Wait 1 frame then US r=123..
                                    if rr == 123:
                                        p = steer_yaw(sj, blj_yaw, btn=0x2000, mag=75.0)
                                    else:
                                        p = exact_cam_pad(us_states[rr - 1][1], us_states[rr - 1][0], sj.lakitu_yaw)
                                elif rel_mode == 2:
                                    if rr == 123:
                                        p = steer_yaw(sj, sj.yaw + 32768 + 8000, btn=0x2000, mag=85.0)
                                    elif rr == 124:
                                        p = steer_yaw(sj, sj.yaw + 32768 + 8000, btn=0x6000, mag=105.0)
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
                                return ("ROCKET", rc, launch_f, peak_vy, peak_y, (slide_w, blj_yaw, len(bc) - fast_len, rel_mode, ang11, vel11))
                        jc.restore_mutable(jp_gen, gj, snap_rel)
                btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
                p = steer_yaw(sj, blj_yaw, btn=btn, mag=85.0)
                gj.step_game(p); bc.append(p)
                if sj.pos[1] < -4420.0:
                    break
    return ("NO_ROCKET", best_fv)


def worker_search(w_list, us_states_raw):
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
                        if sj.pos[0] < 745.0:
                            landed_r = r
                            break
            if landed_r is None:
                continue
            snap_land = jc.dump_mutable(jp_gen, gj)

            # Strategy A: Brake right away (+x,-z = yaw +12000!) for br_f=0..6 frames so Mario stays at x=625..665!
            for br_f in range(0, 7):
                for wait_f in range(0, 8):
                    jc.restore_mutable(jp_gen, gj, snap_land)
                    r_pads = list(l_pads)
                    ok = True
                    for _ in range(br_f):
                        # Push opposite of landing direction (+x, +z -> yaw ~ +12000) to stop sliding at x~635!
                        p = steer_yaw(sj, 12000, btn=0, mag=100.0)
                        gj.step_game(p); r_pads.append(p)
                        if sj.pos[1] < -4560.0: ok = False; break
                    if not ok: continue
                    for _ in range(wait_f):
                        p = GamePad(0, 0, 0)
                        gj.step_game(p); r_pads.append(p)
                        if sj.pos[1] < -4560.0: ok = False; break
                    if not ok or sj.pos[0] < 615.0:
                        continue
                    snap_ready = jc.dump_mutable(jp_gen, gj)

                    # Now turn & run along fy=-8218 (+offset) -> Z crouch-slide -> Z+A LONG JUMP!!
                    for yaw_off in (0, -300, 300, -700, 700, -1200, 1200):
                        ty = -8218 + yaw_off
                        for run_f in (1, 2, 3):
                            jc.restore_mutable(jp_gen, gj, snap_ready)
                            cand = list(r_pads)
                            for _ in range(run_f):
                                p = steer_yaw(sj, ty, btn=0, mag=127.0)
                                gj.step_game(p); cand.append(p)
                            p = steer_yaw(sj, ty, btn=0x2000, mag=127.0)
                            gj.step_game(p); cand.append(p)
                            if sj.action != 0x04808459:
                                continue
                            dy_fy = ((sj.yaw - (-8218) + 32768) % 65536) - 32768
                            if abs(dy_fy) > 2200:
                                continue
                            p = steer_yaw(sj, ty, btn=0xA006, mag=80.0)
                            gj.step_game(p); cand.append(p)
                            if sj.action != 0x03000888:
                                continue
                            snap_lj = jc.dump_mutable(jp_gen, gj)
                            lj_pads = list(cand)

                            for air_mode in (0, 1, 2, 3, 4):
                                jc.restore_mutable(jp_gen, gj, snap_lj)
                                ac = list(lj_pads)
                                landed_479 = None
                                for ur in range(80, 108):
                                    if air_mode == 0:
                                        u_idx = min(ur, 96)
                                        p = exact_cam_pad(us_states[u_idx][1], us_states[u_idx][0], sj.lakitu_yaw)
                                    elif air_mode == 1:
                                        p = steer_yaw(sj, ty, btn=0xA000, mag=80.0) if sj.pos[0] > 530.0 else steer_yaw(sj, 23600, btn=0x2000, mag=85.0)
                                    elif air_mode == 2:
                                        p = steer_yaw(sj, ty, btn=0xA000, mag=90.0) if sj.pos[0] > 518.0 else steer_yaw(sj, 24000, btn=0x2000, mag=90.0)
                                    elif air_mode == 3:
                                        p = steer_yaw(sj, ty, btn=0xA000, mag=110.0) if sj.pos[0] > 545.0 else steer_yaw(sj, 23400, btn=0x2000, mag=75.0)
                                    else:
                                        p = GamePad(0xA000, 0, 0) if sj.pos[0] > 515.0 else steer_yaw(sj, 24200, btn=0x2000, mag=80.0)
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
                                    best_info = (d_c, w, dive_r, brake, br_f, wait_f, yaw_off, run_f, air_mode, sj.pos, sj.yaw, sj.fvel, len(ac) - fast_len)
                                if d_c < 22.0:
                                    res = try_blj_and_rocket(jp_gen, gj, sj, ac, fast_len, us_states, b_obj11)
                                    if res[0] == "ROCKET":
                                        return ("ROCKET", res[1], res[2], res[3], res[4], (w, dive_r, brake, br_f, wait_f, yaw_off, run_f, air_mode, d_c, res[5]))
                                    elif res[1] < -150.0:
                                        print(f"  [w={w}] NEAR BLJ fv={res[1]:.1f} d_c={d_c:.2f} pos=({sj.pos[0]:.1f},{sj.pos[2]:.1f}) fy={sj.yaw}", flush=True)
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

    chunks = [[64, 68, 72, 76], [65, 69, 73, 77], [66, 70, 74, 78], [67, 71, 75, 79]]
    print("Launching 4-core FAST=1 rocket blitz v2 across w=64..79...", flush=True)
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
