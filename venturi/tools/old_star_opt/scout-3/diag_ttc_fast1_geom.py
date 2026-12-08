#!/usr/bin/env python3
"""1. Walk directly from r=99 ledge-grab to (502, -718) [x+z=-216!], turn to exact fy=-8218,
      and test BLJ RIGHT AT (503, -719) / (504.93, -720.97)!
   2. Also check which object in US r=73 was at (640.24, -4403.50, -782.84) and its FAST=1 trajectory!"""
from __future__ import annotations

import math
import os
import struct
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as jc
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
    _, fast_pads = jc.load_m64(os.path.join(BASE, "tools/old_star_opt/scout-3/ttc_fast1_seed.m64"))

    # 1. Check US r=73 moving platform + JP FAST=1 objects near (640, -4403, -783)
    gu = us_gen.create_game()
    for f in range(123390 + 73):
        gu.step_game(us_pads[f])
    pool_u = jc.US["gObjectPool"]
    print("=== US objects near (640, -4403, -783) at r=73 ===")
    for i in range(240):
        base = pool_u + i * 0x260
        af = struct.unpack_from("<H", gu.read_memory(base + 0x74, 2))[0]
        if not (af & 1): continue
        ox, oy, oz = struct.unpack_from("<fff", gu.read_memory(base + 0xA0, 12))
        if math.hypot(ox - 640, oz - (-783)) < 350 and abs(oy - (-4403)) < 400:
            print(f"  US obj[{i:3d}]: pos=({ox:.1f},{oy:.1f},{oz:.1f})")

    # 2. Walk from r=99 ledge-grab to (480, -700) first, then to (502, -718)!
    gj = jp_gen.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in fast_pads:
        gj.step_game(p)
    for r in range(65):
        gj.step_game(us_pads[123390 + r])
    for t in range(25):
        if sj.action == 0x0800034B: break
        gj.step_game(steer_to(sj, 504.93, -690.0, btn=0x8000, mag=80.0))
    gj.step_game(GamePad(0, 0, 0))
    gj.step_game(GamePad(0x8000, 0, 0))
    for t in range(40):
        if sj.action in (0x0C400201, 0x04000440) and abs(sj.pos[1] - (-4407.0)) < 3.0:
            break
        gj.step_game(GamePad(0, 0, 0))

    # Walk to (475, -700) first (keeping x-z < 1200!), then toward (505, -721)!
    print("\n=== Walk to (475, -700) then (505, -721) ===")
    for t in range(30):
        if math.hypot(sj.pos[0] - 475.0, sj.pos[2] - (-700.0)) < 8.0: break
        gj.step_game(steer_to(sj, 475.0, -700.0, btn=0, mag=40.0))
    print(f"  waypoint1: pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) act=0x{sj.action:x}")
    for t in range(30):
        gj.step_game(steer_to(sj, 508.0, -724.0, btn=0, mag=20.0))
        if t % 2 == 0 or sj.pos[0] > 498.0:
            print(f"  w2 t={t:2d}: pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) x-z={sj.pos[0]-sj.pos[2]:.2f} x+z={sj.pos[0]+sj.pos[2]:.2f} fv={sj.fvel:.2f} act=0x{sj.action:x}")
        if sj.pos[1] < -4410.0:
            break

    # Also check what happens when Mario starts at (485, -705) -> runs along -8218 -> long-jumps backward toward (504.93, -720.97)
    # WAIT: Look at US r=85..95! Mario was at (525, -4326, -739) moving (-x, +z) toward (503, -4407, -719)!
    # Can Mario jump from (475, -700) toward (503, -719) directly, OR what IS the ceiling at (504.93, -720.97)?!
    # Let's check Mario's ceilHeight & floorHeight at US r=97 vs JP (475, -700)!
    gu2 = us_gen.create_game()
    for f in range(123390 + 97):
        gu2.step_game(us_pads[f])
    m_u = jc.US["gMarioStates"]
    fl_h, cl_h = struct.unpack_from("<ff", gu2.read_memory(m_u + 0x70, 8))
    print(f"\n=== US r=97 (504.93,-4407.00,-720.97): floorHeight={fl_h:.2f}, ceilHeight={cl_h:.2f} (diff={cl_h-fl_h:.2f}) ===")
    # Also check US r=95, 96, 98, 123, 124
    for rr in range(97, 125):
        if rr in (97, 98, 99, 122, 123, 124):
            fl_h, cl_h = struct.unpack_from("<ff", gu2.read_memory(m_u + 0x70, 8))
            mx, my, mz = struct.unpack_from("<fff", gu2.read_memory(m_u + 0x3C, 12))
            wall_ptr = struct.unpack_from("<I", gu2.read_memory(m_u + 0x60, 4))[0]
            ceil_ptr = struct.unpack_from("<I", gu2.read_memory(m_u + 0x64, 4))[0]
            fl_ptr = struct.unpack_from("<I", gu2.read_memory(m_u + 0x68, 4))[0]
            print(f"  US r={rr:3d}: pos=({mx:.2f},{my:.2f},{mz:.2f}) fl={fl_h:.2f} cl={cl_h:.2f} wall=0x{wall_ptr:08x} ceil=0x{ceil_ptr:08x} flp=0x{fl_ptr:08x}")
        gu2.step_game(us_pads[123390 + rr])


if __name__ == "__main__":
    main()
