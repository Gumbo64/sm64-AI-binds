#!/usr/bin/env python3
"""NAIL THE 100% RNG+GT-FREE FAST=1 BLJ CORNER (504.93,-4407.00,-720.97) -> obj[11] ROCKET LAUNCH (vy=+187.5 u/f)
FOR V104 (TTC:S2) AND V105 (TTC:S5)!!"""
from __future__ import annotations

import ctypes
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
    print(f"ON PLATFORM @r={len(out)-len(fast_pads)}: pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) fy={sj.yaw} ly={sj.lakitu_yaw}", flush=True)

    # 2. Walk gently from (409.6, -780.5) toward (504.93, -720.97) — stop right BEFORE hitting wall (480, -740)!
    # Notice: (483.56, -713.70) hit the z=-713 wall (0x54c)! So the open floor is on z <= -721 and the wall is on +z/-x!
    # Wait: let's walk to (492, -736) first, then gently slide into (504.93, -720.97)!
    for t in range(35):
        d = math.hypot(sj.pos[0] - 488.0, sj.pos[2] - (-736.0))
        if d < 5.0: break
        p = steer_to(sj, 488.0, -736.0, btn=0, mag=min(36.0, max(14.0, d * 1.4)))
        gj.step_game(p); out.append(p)
    # Stop cleanly (ACT_IDLE) and turn to exact fy=-8218!
    for t in range(15):
        dy = ((sj.yaw - (-8218) + 32768) % 65536) - 32768
        if abs(dy) < 50 and sj.fvel < 0.5 and sj.action == 0x0C400201:
            break
        if sj.fvel > 1.0 or sj.action != 0x0C400201:
            p = GamePad(0, 0, 0)
        else:
            p = steer_yaw(sj, -8218, btn=0, mag=12.0 if abs(dy) > 300 else 6.0)
        gj.step_game(p); out.append(p)
    # Settle into exact ACT_IDLE!
    for _ in range(3):
        p = GamePad(0, 0, 0); gj.step_game(p); out.append(p)
    r_staged = len(out) - len(fast_pads)
    print(f"STAGED IDLE @r={r_staged}: pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) fv={sj.fvel:.2f} act=0x{sj.action:x} fy={sj.yaw} ly={sj.lakitu_yaw}", flush=True)
    snap_staged = jc.dump_mutable(jp_gen, gj)
    out_staged = list(out)

    # 3. Prime BLJ into exact corner (504.93, -4407.00, -720.97) facing fy=-8218!
    # Wait: fy=-8218 points (-x, +z) = (-0.707, +0.707)! Wait: from (488, -736), (+x, +z) is (+17, +15) -> (505, -721)!!
    # So (505, -721) is at angle +45 deg (+8192) from (488, -736), NOT -135 deg (24550)!
    # Let's check BOTH walking into (504.93, -720.97) directly AND long-jumping from (515, -731) -> (504.93, -720.97)!
    # First let's step gently toward (504.93, -720.97) from (488, -736) and see if we seat flush in the corner!
    for t in range(25):
        d = math.hypot(sj.pos[0] - tx_c, sj.pos[2] - tz_c)
        if d < 1.5 and sj.action != 0x54c:
            print(f"  stepped right onto corner t={t}: pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) act=0x{sj.action:x} fy={sj.yaw}", flush=True)
            break
        p = steer_to(sj, tx_c, tz_c, btn=0, mag=min(24.0, max(10.0, d * 1.2)))
        gj.step_game(p)
        if t % 5 == 0 or sj.action == 0x54c or sj.pos[1] < -4410:
            print(f"  walk t={t:2d}: pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) act=0x{sj.action:x} fy={sj.yaw}", flush=True)
            if sj.pos[1] < -4410: break

    # NOW test US's EXACT method: walk from (488,-736) to (520,-736) [where? check US r=79..95!]:
    # In US r=79..95: Mario was at (606, -4446, -765) -> long jumped with fy=-8218 to (504.93, -4407.00, -720.97)!
    # Why did (504.93, -4407.00, -720.97) STOP Mario from moving BACKWARD (+x, -z)?!
    # CHECK THE SIGNS OF sin(-8218) AND cos(-8218)!!
    # sin(-8218 * pi/32768) = -0.708 (NEGATIVE X!)
    # cos(-8218 * pi/32768) = +0.706 (POSITIVE Z!)
    # So FORWARD (fy=-8218) = (-x, +z) -> into the wall!
    # Wait: in US r=96..122, Mario is at (504.93, -720.97), fv = -630 (NEGATIVE!), so BACKWARD = (+x, -z)!
    # When Mario is at (504.93, -720.97) and moves (+x, -z) at r=123, he goes to (616.57, -831.92) -> (1049.02, -1247.81)!
    # THEN WHAT HELD MARIO AT (504.93, -720.97) DURING r=96..122?!
    # A STEP / SLOPED TRIANGLE RIGHT AT (504.93, -4407.00, -720.97) WHERE THE WALL IS AT (+x, -z) OR THE CEILING/WALL AT x=504.93, z=-720.97!
    # Let's test sitting RIGHT AT (504.93, -4407.00, -720.97) facing fy=-8218, starting a long jump (walk 2f along -8218 -> Z -> Z+A + backward!)
    # from (500, -726)!!
    jc.restore_mutable(jp_gen, gj, snap_staged)
    # Walk from (488,-736) -> (505, -721) gently, then turn to fy=-8218!
    out_c = list(out_staged)
    for t in range(18):
        d = math.hypot(sj.pos[0] - tx_c, sj.pos[2] - tz_c)
        if d < 3.0: break
        p = steer_to(sj, tx_c, tz_c, btn=0, mag=min(24.0, max(10.0, d * 1.2)))
        gj.step_game(p); out_c.append(p)
    for _ in range(4):
        p = GamePad(0, 0, 0); gj.step_game(p); out_c.append(p)
    for t in range(12):
        dy = ((sj.yaw - (-8218) + 32768) % 65536) - 32768
        if abs(dy) < 40 and sj.fvel < 0.5: break
        p = GamePad(0, 0, 0) if sj.fvel > 1.5 else steer_yaw(sj, -8218, btn=0, mag=10.0 if abs(dy) > 300 else 5.0)
        gj.step_game(p); out_c.append(p)
    for _ in range(2):
        p = GamePad(0, 0, 0); gj.step_game(p); out_c.append(p)
    r_c = len(out_c) - len(fast_pads)
    print(f"AT CORNER IDLE @r={r_c}: pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) fv={sj.fvel:.2f} act=0x{sj.action:x} fy={sj.yaw} ly={sj.lakitu_yaw}", flush=True)
    snap_c = jc.dump_mutable(jp_gen, gj)

    # Test starting BLJ right here (walk 1-3f forward -> Z -> Z+A -> alternate Z / Z+A pulling BACK toward 24550)!
    for wf in (1, 2, 3):
        jc.restore_mutable(jp_gen, gj, snap_c)
        for _ in range(wf): gj.step_game(steer_yaw(sj, -8218, btn=0, mag=60.0))
        gj.step_game(steer_yaw(sj, -8218, btn=0x2000, mag=60.0))
        # Now alternate Z+A and Z pulling BACKWARD (24550)!
        fvs = []
        for t in range(28):
            btn = 0xA000 if (t % 2 == 0) else 0x2000
            gj.step_game(steer_yaw(sj, 24550, btn=btn, mag=80.0))
            if t in (0, 2, 6, 12, 18, 24, 27):
                fvs.append((t, round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1), round(sj.fvel,1), hex(sj.action)))
        print(f"  BLJ test wf={wf}: {fvs}", flush=True)


if __name__ == "__main__":
    main()
