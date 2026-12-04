#!/usr/bin/env python3
"""1T (nice -n 10) TRACE WALL-KICK AT f=146509 (Stage 1, y=-3038.5, fv=+284.5) AND
WALL-KICK AT Stage 2 Double-Jump (y=-3130.5, fv=+227.2) + SWEEP AIR-STEERING TO FIND
EVERY PLATFORM LANDING -> DOUBLE/TRIPLE JUMP CHAIN UP THE TTC TOWER!!"""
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
    m_j = jc.JP["gMarioStates"]

    gj = jp_gen.create_game(); sj = jc.FastState(gj, jc.JP)
    for f in range(146498):
        gj.step_game(r_pads[f])
    snap498 = jc.dump_mutable(jp_gen, gj)

    # TEST 1: Hold A for f=146498..146507, release A on f=146508 (1f before wall!), press A on f=146509 (0x8a7)!!
    print("=== TEST 1: Hold A through f=146507, release A on f=146508, wall-kick on f=146509! ===")
    for f in range(146498, 146508):
        gj.step_game(r_pads[f])
    gj.step_game(GamePad(0, 0, 0))  # f=146508: release A!
    print(f"  f=146509 (0x8a7?): pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} vy={sj.vel[1]:.1f} act=0x{sj.action:08x}")
    snap509 = jc.dump_mutable(jp_gen, gj)
    for wk_d in (0, 1, 2, 3, 4):
        jc.restore_mutable(jp_gen, gj, snap509)
        for _ in range(wk_d):
            gj.step_game(GamePad(0, 0, 0))
        gj.step_game(GamePad(0x8000, 0, 0))  # WALL KICK!!
        print(f"  wk_d={wk_d} AFTER WK: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} vy={sj.vel[1]:.1f} fy={sj.yaw} act=0x{sj.action:08x}")
        for t in range(1, 22):
            p = GamePad(0x8000 if (sj.action in (0x04000470, 0x04000471, 0x04000472, 0x000008A7)) else 0, 0, 0)
            gj.step_game(p)
            fl_h = struct.unpack_from("<f", gj.read_memory(m_j + 0x70, 4))[0]
            if wk_d == 0 or sj.action in (0x04000470, 0x04000471, 0x04000472, 0x000008A7, 0x03000881, 0x03000882):
                print(f"    t={t:2d}: pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:7.1f}) flH={fl_h:7.1f} fv={sj.fvel:6.1f} vy={sj.vel[1]:6.1f} act=0x{sj.action:08x}")

    # TEST 2: Stage-2 double-jump from (-1143,-3492,828) -> release A on t=1 -> WALL-KICK on t=2 (0x8a7)!
    print("\n=== TEST 2: Stage-2 Double-Jump -> release A on t=1 -> WALL-KICK on t=2! ===")
    jc.restore_mutable(jp_gen, gj, snap498)
    gj.step_game(GamePad(0x8000, -60, -60))
    for t in range(1, 10):
        gj.step_game(GamePad(0x8000 if t < 6 else 0, 0, 0))
    # Land #1: (-1143, -3492, 828), fv=290.0, act=0x4000470
    gj.step_game(GamePad(0x8000, 0, 0))  # t=0: DOUBLE JUMP!
    gj.step_game(GamePad(0, 0, 0))       # t=1: release A!
    print(f"  After DJ t=1: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} vy={sj.vel[1]:.1f} act=0x{sj.action:08x}")
    for t in range(2, 22):
        p = GamePad(0x8000 if sj.action in (0x000008A7, 0x04000470, 0x04000471, 0x04000472) else 0, 0, 0)
        gj.step_game(p)
        fl_h = struct.unpack_from("<f", gj.read_memory(m_j + 0x70, 4))[0]
        print(f"    t={t:2d}: pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:7.1f}) flH={fl_h:7.1f} fv={sj.fvel:6.1f} vy={sj.vel[1]:6.1f} act=0x{sj.action:08x}")


if __name__ == "__main__":
    main()
