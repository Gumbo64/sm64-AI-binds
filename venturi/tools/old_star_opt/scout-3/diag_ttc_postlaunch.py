#!/usr/bin/env python3
"""1T (nice -n 10) Inspect:
1. Exact US 7310M V104 (S2) & V105 (S5) post-launch flight (how Mario climbs from y=-4411 to +221 & +2193!).
2. Test post-launch jump angles, wall-kicks, and max reachable y from _fast1_rocket_launch.m64's f=146497 (ACT_IDLE fv=+378.6)!"""
from __future__ import annotations

import math
import os
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)

    # 1. Trace US V104 S2 (123390+127 .. +180) and V105 S5 (123992+127 .. +206)
    gu = us_gen.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(123390 + 126):
        gu.step_game(us_pads[f])
    print("=== US V104 S2 post-launch (r=126..179) ===")
    for r in range(126, 180):
        gu.step_game(us_pads[123390 + r])
        if r <= 145 or r % 4 == 0 or su.action in (0x03000886, 0x000008A7, 0x010208B0):
            print(f"  S2 r={r:3d}: pos=({su.pos[0]:7.1f},{su.pos[1]:7.1f},{su.pos[2]:7.1f}) fv={su.fvel:6.1f} vy={su.vel[1]:6.1f} fy={su.yaw:6d} act=0x{su.action:08x}")

    for f in range(123390 + 180, 123992 + 126):
        gu.step_game(us_pads[f])
    print("\n=== US V105 S5 post-launch (r=126..205) ===")
    for r in range(126, 206):
        gu.step_game(us_pads[123992 + r])
        if r <= 145 or r % 5 == 0 or su.action in (0x03000886, 0x000008A7, 0x010208B0):
            print(f"  S5 r={r:3d}: pos=({su.pos[0]:7.1f},{su.pos[1]:7.1f},{su.pos[2]:7.1f}) fv={su.fvel:6.1f} vy={su.vel[1]:6.1f} fy={su.yaw:6d} act=0x{su.action:08x}")

    # 2. Load _fast1_rocket_launch.m64 up to f=146497 (ACT_IDLE fv=+378.6) and sweep launch angles + wall-kick!
    p_r = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket/_fast1_rocket_launch.m64")
    _, r_pads = jc.load_m64(p_r)
    gj = jp_gen.create_game(); sj = jc.FastState(gj, jc.JP)
    for f in range(146497):
        gj.step_game(r_pads[f])
    print(f"\n=== JP FAST=1 f=146497: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} fy={sj.yaw} act=0x{sj.action:08x} ===")
    snap_idle = jc.dump_mutable(jp_gen, gj)

    # Sweep stick on launch frame f=146497 (all 16 directions, A=0x8000!) and see where Mario lands / highest y!
    best_y = []
    for sx in (-127, -80, -40, 0, 40, 80, 127):
        for sy in (-127, -80, -40, 0, 40, 80, 127):
            jc.restore_mutable(jp_gen, gj, snap_idle)
            gj.step_game(GamePad(0x8000, sx, sy))
            vy0 = sj.vel[1]; fv0 = sj.fvel; fy0 = sj.yaw
            max_y = sj.pos[1]; top_info = None
            bonk_f = None
            for t in range(1, 55):
                # Hold A (and try pressing A on AIR_HIT_WALL for wall-kick!)
                btn = 0x8000 if (t < 30 or sj.action == 0x000008A7) else 0
                if sj.action == 0x000008A7:
                    btn = 0x8000
                gj.step_game(GamePad(btn, 0, 0))
                if sj.pos[1] > max_y:
                    max_y = sj.pos[1]
                    top_info = (t, round(sj.pos[0], 1), round(sj.pos[1], 1), round(sj.pos[2], 1), round(sj.vel[1], 1), hex(sj.action))
                if bonk_f is None and sj.action in (0x010208B0, 0x000008A7):
                    bonk_f = (t, round(sj.pos[0], 1), round(sj.pos[1], 1), round(sj.pos[2], 1), hex(sj.action))
            best_y.append((max_y, sx, sy, round(vy0, 1), round(fv0, 1), fy0, top_info, bonk_f))
    best_y.sort(reverse=True)
    print("\n=== Top 12 launch directions from f=146497 (FAST=1) ===")
    for b in best_y[:12]:
        print(f"  max_y={b[0]:7.1f} stick=({b[1]:4d},{b[2]:4d}) vy0={b[3]:5.1f} fv0={b[4]:5.1f} fy0={b[5]:6d} top={b[6]} bonk={b[7]}")


if __name__ == "__main__":
    main()
