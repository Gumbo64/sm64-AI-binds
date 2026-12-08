#!/usr/bin/env python3
"""CRUSH V104 (TTC:S2) & V105 (TTC:S5) WITH 100% RNG+GT-FREE FAST=1 PENDULUM-BONK ROCKET!!
Walk gently on y=-4407.0 from (409.6, -780.5) to exact BLJ corner (504.93, -4407.00, -720.97),
align fy=-8218, prime ACT_LONG_JUMP_LAND (0x479) pinned at (504.93, -4407.00, -720.97),
then replay US exact 28-frame BLJ timed to FAST=1 obj[11] (r=203..206) -> fv=+598 -> vy=+187.5 ->
exact US V104_S2 & V105_S5 wall-kick rocket flights!!"""
from __future__ import annotations

import math
import os
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as jc
import solve_v087_wdw_s3 as sv87
import probe_ttc_fast1_rocket as ptf
from sm64_binds import SM64GameGenerator, GamePad


def steer_to(sj, tx, tz, btn=0, mag=80.0):
    mx, _, mz = sj.pos
    diff = math.atan2(tx - mx, tz - mz) - sj.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def steer_yaw(sj, target_fyaw, btn=0, mag=40.0):
    diff = target_fyaw * (math.pi / 32768.0) - sj.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    hdr_jp, fast_pads = jc.load_m64(os.path.join(BASE, "tools/old_star_opt/scout-3/ttc_fast1_seed.m64"))
    v100_len = 145950
    tx_c, tz_c = 504.93, -720.97

    gj = jp_gen.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in fast_pads:
        gj.step_game(p)
    out = list(fast_pads)

    # 1. Reach y=-4407.0 platform at r=99 (409.57, -4407.00, -780.49) via r=81 ledge grab!
    for r in range(65):
        up = us_pads[123390 + r]
        gj.step_game(up); out.append(up)
    for t in range(25):
        if sj.action == 0x0800034B:
            break
        p = steer_to(sj, tx_c, -690.0, btn=0x8000, mag=80.0)
        gj.step_game(p); out.append(p)
    p0 = GamePad(0, 0, 0); gj.step_game(p0); out.append(p0)
    pA = GamePad(0x8000, 0, 0); gj.step_game(pA); out.append(pA)
    for t in range(40):
        if sj.action in (0x0C400201, 0x04000440) and abs(sj.pos[1] - (-4407.0)) < 3.0:
            break
        p = GamePad(0, 0, 0)
        gj.step_game(p); out.append(p)

    # 2. Walk gently (mag=32) straight to (492.0, -710.0) staying strictly on y=-4407.0!
    for t in range(45):
        d = math.hypot(sj.pos[0] - 492.0, sj.pos[2] - (-710.0))
        if d < 5.0 and sj.fvel < 5.0:
            break
        p = steer_to(sj, 492.0, -710.0, btn=0, mag=min(32.0, max(12.0, d * 1.2)))
        gj.step_game(p); out.append(p)
    # Stop & turn to exact fy=-8218!
    for t in range(18):
        dy = ((sj.yaw - (-8218) + 32768) % 65536) - 32768
        if abs(dy) < 40 and sj.fvel < 0.5:
            break
        if sj.fvel > 2.5:
            p = GamePad(0, 0, 0)
        else:
            p = steer_yaw(sj, -8218, btn=0, mag=12.0 if abs(dy) > 300 else 7.0)
        gj.step_game(p); out.append(p)
    for _ in range(2):
        p = GamePad(0, 0, 0); gj.step_game(p); out.append(p)
    r_staged = len(out) - len(fast_pads)
    print(f"STAGED ON STONE @r={r_staged}: pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) fv={sj.fvel:.2f} act=0x{sj.action:x} fy={sj.yaw} ly={sj.lakitu_yaw}", flush=True)
    snap_staged = jc.dump_mutable(jp_gen, gj)
    out_staged = list(out)

    # 3. Prime into exact corner (504.93, -4407.00, -720.97) in ACT_LONG_JUMP_LAND (0x479) facing fy=-8218!
    # Walk forward along fy=-8218, crouch-slide (Z), long-jump (Z+A) while pulling BACKWARD (+x, -z -> yaw=24550) into corner!
    prime_cfg = None
    for walk_f in (2, 3, 4, 5):
        for back_mag in (30.0, 50.0, 75.0, 100.0):
            jc.restore_mutable(jp_gen, gj, snap_staged)
            cand = list(out_staged)
            for _ in range(walk_f):
                p = steer_yaw(sj, -8218, btn=0, mag=45.0); gj.step_game(p); cand.append(p)
            p = steer_yaw(sj, -8218, btn=0x2000, mag=45.0); gj.step_game(p); cand.append(p)
            p = steer_yaw(sj, 24550, btn=0xA000, mag=back_mag); gj.step_game(p); cand.append(p)
            for t in range(30):
                d_c = math.hypot(sj.pos[0] - tx_c, sj.pos[2] - tz_c)
                if sj.action == 0x00000479 and abs(sj.pos[1] - (-4407.0)) < 2.0 and d_c < 3.0:
                    print(f"  *** PRIMED IN CORNER!! wf={walk_f} bm={back_mag} @r={len(cand)-len(fast_pads)} pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) fv={sj.fvel:.2f} fy={sj.yaw} d={d_c:.2f} ***", flush=True)
                    prime_cfg = (walk_f, back_mag, len(cand) - len(fast_pads))
                    break
                p = steer_yaw(sj, 24550, btn=0x2000, mag=back_mag)
                gj.step_game(p); cand.append(p)
            if prime_cfg:
                break
            elif walk_f == 3:
                print(f"  [dbg wf=3 bm={back_mag}] end pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} act=0x{sj.action:x} fy={sj.yaw}", flush=True)
        if prime_cfg:
            break

    if not prime_cfg:
        # Print 15 frames of wf=3 bm=50 to see exact corner wall!
        jc.restore_mutable(jp_gen, gj, snap_staged)
        for _ in range(3): gj.step_game(steer_yaw(sj, -8218, btn=0, mag=45.0))
        gj.step_game(steer_yaw(sj, -8218, btn=0x2000, mag=45.0))
        for t in range(18):
            gj.step_game(steer_yaw(sj, 24550, btn=0xA000 if t == 0 else 0x2000, mag=50.0))
            print(f"    t={t:2d} pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) fv={sj.fvel:.2f} act=0x{sj.action:x} fy={sj.yaw}")
        return

    walk_f, back_mag, r_blj0 = prime_cfg
    # 4. Sweep waiting w frames at snap_staged -> prime into corner -> replay EXACT US BLJ + ROCKET FLIGHT for V104 & V105!
    for name, u_sp, u_ex, add_mask in (("V104_S2", 123390, 123680, 0x02), ("V105_S5", 123992, 124311, 0x10)):
        gu = us_gen.create_game()
        su = jc.FastState(gu, jc.US)
        for f in range(u_sp + 96):
            gu.step_game(us_pads[f])
        snap_u96 = jc.dump_mutable(us_gen, gu)
        w_center = max(0, 204 - 28 - r_blj0)
        print(f"\n=== LAUNCHING FAST=1 ROCKET FOR {name} (r_blj0={r_blj0}, target bonk r=203..206 -> w~{w_center}) ===", flush=True)
        for w in range(max(0, w_center - 15), w_center + 25):
            jc.restore_mutable(jp_gen, gj, snap_staged)
            jc.restore_mutable(us_gen, gu, snap_u96)
            out_w = list(out_staged)
            for _ in range(w):
                p0 = GamePad(0, 0, 0); gj.step_game(p0); out_w.append(p0)
            for _ in range(walk_f):
                p = steer_yaw(sj, -8218, btn=0, mag=45.0); gj.step_game(p); out_w.append(p)
            p = steer_yaw(sj, -8218, btn=0x2000, mag=45.0); gj.step_game(p); out_w.append(p)
            p = steer_yaw(sj, 24550, btn=0xA000, mag=back_mag); gj.step_game(p); out_w.append(p)
            for t in range(30):
                if sj.action == 0x00000479 and abs(sj.pos[1] - (-4407.0)) < 2.0 and math.hypot(sj.pos[0] - tx_c, sj.pos[2] - tz_c) < 3.0:
                    break
                p = steer_yaw(sj, 24550, btn=0x2000, mag=back_mag)
                gj.step_game(p); out_w.append(p)

            hit_kb = None; hit_rocket = None; max_y = -9999.0
            for r in range(96, u_ex - u_sp):
                up = us_pads[u_sp + r]
                jp = ptf.exact_cam_pad(up, su.lakitu_yaw, sj.lakitu_yaw)
                gu.step_game(up); gj.step_game(jp); out_w.append(jp)
                if sj.level == 14 and sj.pos[1] > max_y: max_y = sj.pos[1]
                if hit_kb is None and sj.action == 0x010208B0 and sj.fvel > 350.0:
                    hit_kb = (len(out_w) - len(fast_pads), round(sj.fvel, 1))
                if hit_rocket is None and sj.vel[1] > 120.0:
                    hit_rocket = (len(out_w) - len(fast_pads), round(sj.vel[1], 1))
                if sj.level == 6 and sj.area == 2:
                    break
            if hit_kb is not None or hit_rocket is not None or sj.stars >= 96 or max_y > -3000.0:
                dur = len(out_w) - v100_len
                print(
                    f"  [w={w:3d}] kb={hit_kb} rocket={hit_rocket} max_y={max_y:.0f} "
                    f"end=L{sj.level}A{sj.area} st={sj.stars} ttc=0x{sj.course_stars[13]:02x} dur={dur}f (delta={dur-(u_ex-(u_sp-312)):+d}f)",
                    flush=True,
                )
                if sj.level == 6 and sj.area == 2 and sj.stars == 96 and (sj.course_stars[13] & add_mask):
                    out_p = os.path.join(BASE, f"runs/old_star_opt/scout-3/{name.lower()}_fast1_rocket_opt.m64")
                    sv87.save_jp_m64(out_p, hdr_jp, out_w)
                    print(f"    *** BOOM!! 100% RNG-FREE ROCKET SOLVE SAVED: {out_p} (dur={dur}f)!! ***", flush=True)
                    break


if __name__ == "__main__":
    main()
