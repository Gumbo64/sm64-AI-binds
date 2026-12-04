#!/usr/bin/env python3
"""VERIFY & LAUNCH 100% RNG+GT-FREE FAST=1 BLJ (fv=-630) -> obj[11] BONK (fv=+598) -> JUMP (vy=+187.5)
FOR V104 (TTC:S2) AND V105 (TTC:S5)!!
1. From r=99 (409.57, -4407.00, -780.49), walk onto (504.93, -4407.00, -720.97) [exact corner!],
   turn to exact fy=-8218!
2. Step along fy=-8218 with mag=80 until fv > 14 (5-6f), press Z (ACT_CROUCH_SLIDE) -> Z+A (ACT_LONG_JUMP 0x3000888!)
   pulling BACKWARD (yaw=24550) straight into the (504.93, -4407.00, -720.97) ceiling corner ->
   replay US exact r=96..124 BLJ -> obj[11] BONK at r=203..206 -> verbatim US V104_S2 & V105_S5 rocket flights!!"""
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


def steer_yaw(sj, target_fyaw, btn=0, mag=80.0):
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

    # 1. Ledge-grab onto y=-4407.0 platform -> stand up at r=99 (409.57, -4407.00, -780.49, fy=-8192)!
    for r in range(65):
        up = us_pads[123390 + r]
        gj.step_game(up); out.append(up)
    for t in range(25):
        if sj.action == 0x0800034B: break
        p = steer_to(sj, tx_c, -690.0, btn=0x8000, mag=80.0)
        gj.step_game(p); out.append(p)
    p0 = GamePad(0, 0, 0); gj.step_game(p0); out.append(p0)
    pA = GamePad(0x8000, 0, 0); gj.step_game(pA); out.append(pA)
    for t in range(40):
        if sj.action in (0x0C400201, 0x04000440) and abs(sj.pos[1] - (-4407.0)) < 3.0:
            break
        p = GamePad(0, 0, 0)
        gj.step_game(p); out.append(p)

    # 2. Walk directly to (500.0, -725.0) at mag=35 (fast & stays on y=-4407.0!), then turn to exact fy=-8218!
    for t in range(25):
        d = math.hypot(sj.pos[0] - 500.0, sj.pos[2] - (-725.0))
        if d < 5.0: break
        p = steer_to(sj, 500.0, -725.0, btn=0, mag=35.0 if d > 15.0 else 22.0)
        gj.step_game(p); out.append(p)
    # Brake to ACT_IDLE and turn gently to exact fy=-8218!
    for t in range(15):
        dy = ((sj.yaw - (-8218) + 32768) % 65536) - 32768
        if abs(dy) < 40 and sj.fvel < 0.5 and sj.action == 0x0C400201:
            break
        if sj.fvel > 1.0 or sj.action != 0x0C400201:
            p = GamePad(0, 0, 0)
        else:
            p = steer_yaw(sj, -8218, btn=0, mag=12.0 if abs(dy) > 300 else 6.0)
        gj.step_game(p); out.append(p)
    for _ in range(2):
        p = GamePad(0, 0, 0); gj.step_game(p); out.append(p)
    r_staged = len(out) - len(fast_pads)
    print(f"STAGED @r={r_staged}: pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) fv={sj.fvel:.2f} act=0x{sj.action:x} fy={sj.yaw} ly={sj.lakitu_yaw}", flush=True)
    snap_staged = jc.dump_mutable(jp_gen, gj)
    out_staged = list(out)

    # 3. Sweep running along fy=-8218 (wf=2..6 frames -> fv>14!) -> Z crouch-slide -> Z+A LONG JUMP (0x3000888!)
    #    pulling backward into (504.93, -4407.00, -720.97) -> alternate Z+A / Z to check fv reaching -630!
    best_prime = None
    for wf in (2, 3, 4, 5, 6):
        for back_yaw in (24550, 24000, 25100, 23500):
            for back_mag in (50.0, 80.0, 110.0):
                jc.restore_mutable(jp_gen, gj, snap_staged)
                cand = list(out_staged)
                for _ in range(wf):
                    p = steer_yaw(sj, -8218, btn=0, mag=80.0); gj.step_game(p); cand.append(p)
                # Press Z while running (ACT_CROUCH_SLIDE!)
                p = steer_yaw(sj, -8218, btn=0x2000, mag=80.0); gj.step_game(p); cand.append(p)
                if sj.action != 0x04808459:
                    continue
                # Press Z+A -> ACT_LONG_JUMP (0x3000888)!
                p = steer_yaw(sj, back_yaw, btn=0xA000, mag=back_mag); gj.step_game(p); cand.append(p)
                if sj.action != 0x03000888:
                    continue
                # Wait until Mario lands in 0x479 (ACT_LONG_JUMP_LAND) near (504.93, -4407.00, -720.97)!
                primed_at = None
                for t in range(30):
                    if sj.action == 0x00000479 and abs(sj.pos[1] - (-4407.0)) < 2.0 and math.hypot(sj.pos[0] - tx_c, sj.pos[2] - tz_c) < 12.0:
                        primed_at = t
                        break
                    p = steer_yaw(sj, back_yaw, btn=0x2000, mag=back_mag)
                    gj.step_game(p); cand.append(p)
                if primed_at is None:
                    continue
                # Now verify BLJ builds speed to fv < -500 while pinned in the corner!!
                min_fv = sj.fvel
                for b_t in range(28):
                    btn = 0xA000 if (b_t % 2 == 0) else 0x2000
                    p = steer_yaw(sj, back_yaw, btn=btn, mag=80.0)
                    gj.step_game(p); cand.append(p)
                    if sj.fvel < min_fv:
                        min_fv = sj.fvel
                if min_fv < -200.0:
                    print(f"  *** BLJ WORKS!! wf={wf} by={back_yaw} bm={back_mag} primed_t={primed_at} min_fv={min_fv:.1f} end=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fy={sj.yaw} ***", flush=True)
                    if best_prime is None or min_fv < best_prime[0]:
                        best_prime = (min_fv, wf, back_yaw, back_mag, primed_at)
                        if min_fv < -580.0:
                            break
            if best_prime and best_prime[0] < -580.0:
                break
        if best_prime and best_prime[0] < -580.0:
            break

    if not best_prime:
        print("No BLJ lock yet — tracing wf=4 back_yaw=24550 bm=80!")
        jc.restore_mutable(jp_gen, gj, snap_staged)
        for _ in range(4): gj.step_game(steer_yaw(sj, -8218, btn=0, mag=80.0))
        gj.step_game(steer_yaw(sj, -8218, btn=0x2000, mag=80.0))
        print(f"  after Z: act=0x{sj.action:x} fv={sj.fvel:.1f} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fy={sj.yaw}")
        gj.step_game(steer_yaw(sj, 24550, btn=0xA000, mag=80.0))
        for t in range(20):
            gj.step_game(steer_yaw(sj, 24550, btn=0x2000, mag=80.0))
            print(f"  air t={t:2d}: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} vy={sj.vel[1]:.1f} act=0x{sj.action:x} fy={sj.yaw}")
        return


if __name__ == "__main__":
    main()
