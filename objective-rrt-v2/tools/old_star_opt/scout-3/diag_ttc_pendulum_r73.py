#!/usr/bin/env python3
"""1. Print US r=73 obj[11] angle/vel AND check which FAST=1 r has obj[11] near that angle!
   2. Check what happens if we place/walk Mario to (503, -4407, -719) on FAST=1 and run US r=97..123 BLJ!"""
from __future__ import annotations

import math
import os
import struct
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as jc
import probe_ttc_fast1_rocket as ptf
from sm64_binds import SM64GameGenerator, GamePad


def exact_cam_pad(up: GamePad, u_ly: int, j_ly: int) -> GamePad:
    if up.stick_x == 0 and up.stick_y == 0:
        return up
    d = (u_ly - j_ly) * (math.pi / 32768.0)
    c, s = math.cos(d), math.sin(d)
    ax, ay = up.stick_x, -up.stick_y
    return GamePad(up.button, max(-127, min(127, int(round(ax * c + ay * s)))), max(-127, min(127, int(round(-(-ax * s + ay * c))))))


def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, fast_pads = jc.load_m64(os.path.join(BASE, "tools/old_star_opt/scout-3/ttc_fast1_seed.m64"))

    gu = us_gen.create_game()
    for f in range(123390):
        gu.step_game(us_pads[f])
    for r in range(128):
        if r in (72, 73, 74, 75, 76, 77, 78, 79, 97, 98, 123, 124, 125):
            # read US obj[11]
            b = jc.US["gObjectPool"] + 11 * 0x260
            ang, vel = struct.unpack_from("<ff", gu.read_memory(b + 0xF8, 8))
            print(f"US r={r:3d}: obj[11] ang={ang:8.1f} vel={vel:7.1f}")
        gu.step_game(us_pads[123390 + r])

    gj = jp_gen.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in fast_pads:
        gj.step_game(p)
    print("\n=== FAST=1 obj[11] near US r=73 angle ===")
    snap0 = jc.dump_mutable(jp_gen, gj)
    b_j = jc.JP["gObjectPool"] + 11 * 0x260
    for r in range(220):
        ang, vel = struct.unpack_from("<ff", gj.read_memory(b_j + 0xF8, 8))
        if ang < -3000:
            print(f"  JP r={r:3d}: obj[11] ang={ang:8.1f} vel={vel:7.1f}")
        gj.step_game(GamePad(0, 0, 0))

    # Also test: in US, when Mario is at r=95..124, what if we check JP at r=110 with exact US Mario pos/vel/fy/act (diagnostic ONLY, to see if (504.93,-4407,-720.97) BLJ works on FAST=1 at ANY frame r=100..220!)?
    print("\n=== Verify whether (504.93,-4407.00,-720.97) BLJ is 100% STATIC on FAST=1! ===")
    jc.restore_mutable(jp_gen, gj, snap0)
    for _ in range(170):
        gj.step_game(GamePad(0, 0, 0))
    # Print nearby dynamic objects around (504.93, -4407.00, -720.97) at JP r=170 and US r=97!
    pool_j = jc.JP["gObjectPool"]
    for i in range(240):
        base = pool_j + i * 0x260
        af = struct.unpack_from("<H", gj.read_memory(base + 0x74, 2))[0]
        if not (af & 1): continue
        ox, oy, oz = struct.unpack_from("<fff", gj.read_memory(base + 0xA0, 12))
        if math.hypot(ox - 505, oz - (-721)) < 400 and abs(oy - (-4407)) < 600:
            print(f"  JP r=170 obj[{i:3d}]: pos=({ox:.1f},{oy:.1f},{oz:.1f})")


if __name__ == "__main__":
    main()
