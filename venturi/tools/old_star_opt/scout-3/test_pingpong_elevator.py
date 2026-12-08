#!/usr/bin/env python3
"""1T (nice -n 10) TEST THE FAST=1 PING-PONG CYLINDER WALL-KICK ROCKET ELEVATOR!!
Starting from _fast1_rocket_launch.m64 f=146509 (0x8a7, y=-3038.5, fv=+284.5):
On EVERY 0x8a7 wall hit: release A for 1f -> press & hold A -> +510 vertical units per wall-kick!
Watch Mario climb straight past y=+221 (V104 S2!) and y=+2193 (V105 S5!) in ~120 frames, 100% RNG+GT-FREE!!"""
from __future__ import annotations

import math
import os
import struct
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    p_r = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket/_fast1_rocket_launch.m64")
    hdr, r_pads = jc.load_m64(p_r)

    gj = jp_gen.create_game(); sj = jc.FastState(gj, jc.JP)
    for f in range(146509):
        gj.step_game(r_pads[f])
    out = list(r_pads[:146509])
    # f=146509: release A on 0x8a7 (already entered 0x8a7 on f=146509! Wait: f=146509 BEFORE was 0x3000880, AFTER step 146509 with 0 is 0x8a7!)
    p = GamePad(0, 0, 0); gj.step_game(p); out.append(p)
    print(f"START f={len(out)}: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} act=0x{sj.action:08x}")

    prev_a = False
    wk_count = 0
    for step in range(220):
        # If in 0x8a7: if A was held on previous frame, release A for 1 frame; else PRESS A to wall-kick!
        # Even better: when vy <= 8.0, release A early so we're ALWAYS ready for a frame-1 wall-kick on 0x8a7!
        if sj.action == 0x000008A7:
            if prev_a:
                p = GamePad(0, 0, 0); prev_a = False
            else:
                p = GamePad(0x8000, 0, 0); prev_a = True; wk_count += 1
        elif sj.action == 0x03000886:
            # Hold A + FORWARD stick (maintain high fv!) until vy <= 4.0 so we gain the FULL +510u per wall-kick!
            diff = sj.yaw * (math.pi / 32768.0) - sj.lakitu_yaw * (math.pi / 32768.0)
            sx = max(-127, min(127, int(round(127 * math.sin(diff)))))
            sy = max(-127, min(127, int(round(-127 * math.cos(diff)))))
            if sj.vel[1] > 10.0:
                p = GamePad(0x8000, sx, sy); prev_a = True
            else:
                p = GamePad(0, sx, sy); prev_a = False
        elif sj.action in (0x04000470, 0x04000471, 0x04000472, 0x04000440, 0x0C400201):
            p = GamePad(0x8000, 0, 0); prev_a = True
        else:
            p = GamePad(0, 0, 0); prev_a = False
        gj.step_game(p); out.append(p)
        if sj.action in (0x000008A7, 0x04000470, 0x04000471, 0x04000472, 0x010208B0) or step % 15 == 0:
            print(f"  step={step:3d} f={len(out)} wk={wk_count}: pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:7.1f}) fv={sj.fvel:6.1f} vy={sj.vel[1]:6.1f} fy={sj.yaw:6d} act=0x{sj.action:08x}")
        if sj.pos[1] > 2500.0 or sj.fvel < 50.0:
            if sj.fvel < 50.0 and step > 5:
                print(f"  STOPPED at step={step}: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} act=0x{sj.action:08x}")
                break


if __name__ == "__main__":
    main()
