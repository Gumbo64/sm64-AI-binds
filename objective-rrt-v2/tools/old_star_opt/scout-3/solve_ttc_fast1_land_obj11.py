#!/usr/bin/env python3
"""LAND ON obj[11] ON FAST=1 (100% RNG+GT-FREE!) -> EXACT (504.93,-4407.00,-720.97) BLJ -> obj[11] BONK -> vy=+187.5 u/f!!
Sweep w=64..82 (AND earlier cycle w=-26..0? wait: w=0..15 checks r=47 cycle!!)
+ tiny dive timing / stick brake at r=64..72 so Mario lands squarely on obj[11] (ang=-6172),
then rides obj[11] -> crouch-slide -> long-jump directly into (504.93, -4407.00, -720.97)!!"""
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
    su = jc.FastState(gu, jc.US)
    for f in range(123390):
        gu.step_game(us_pads[f])
    us_states = []
    for r in range(132):
        us_states.append((su.pos, su.fvel, su.yaw, su.lakitu_yaw, su.action, us_pads[123390 + r]))
        gu.step_game(us_pads[123390 + r])

    gj = jp_gen.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in fast_pads:
        gj.step_game(p)
    for r in range(39):
        gj.step_game(us_pads[123390 + r])
    snap39 = jc.dump_mutable(jp_gen, gj)
    m_j = jc.JP["gMarioStates"]

    # Sweep w in 64..82 AND dive frame d_shift in (-2, -1, 0, +1, +2) (shifting r=67 B-dive!) + ground-pound / brake!
    hits = []
    for w in range(64, 83):
        jc.restore_mutable(jp_gen, gj, snap39)
        for _ in range(w):
            gj.step_game(GamePad(0x8000, 0, 0))
        for r in range(39, 64):
            gj.step_game(exact_cam_pad(us_states[r][5], us_states[r][3], sj.lakitu_yaw))
        snap64 = jc.dump_mutable(jp_gen, gj)

        for dive_r in (65, 66, 67, 68, 99):
            for brake in (0, 1, 2, 3):  # brake=1: neutral stick on r=68..73; 2: reverse stick; 3: Z ground-pound on r=71/72!
                jc.restore_mutable(jp_gen, gj, snap64)
                landed_obj = None
                for r in range(64, 78):
                    up = us_states[r][5]
                    u_ly = us_states[r][3]
                    p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
                    # Override dive timing
                    if dive_r != 67:
                        btn = p.button & ~0x4000
                        if r == dive_r:
                            btn |= 0x4000
                        p = GamePad(btn, p.stick_x, p.stick_y)
                    if brake == 1 and r >= 68:
                        p = GamePad(p.button, 0, 0)
                    elif brake == 2 and r >= 68:
                        p = GamePad(p.button, -p.stick_x, -p.stick_y)
                    elif brake == 3 and r in (70, 71):
                        p = GamePad(0x2000, 0, 0)
                    gj.step_game(p)
                    # Check if Mario landed on obj[11] (floor->object == obj[11]!)
                    fl_p = struct.unpack_from("<I", gj.read_memory(m_j + 0x68, 4))[0]
                    if fl_p != 0:
                        obj_p = struct.unpack_from("<I", gj.read_memory(fl_p + 0x2C, 4))[0]
                        if obj_p != 0 and abs(sj.pos[1] - struct.unpack_from("<f", gj.read_memory(m_j + 0x70, 4))[0]) < 2.0:
                            idx = (obj_p - jc.JP["gObjectPool"]) // 0x260
                            if idx == 11 and sj.pos[0] < 730.0:
                                landed_obj = (r, sj.pos, sj.action, sj.yaw)
                                break
                if landed_obj:
                    r_land, pos, act, fy = landed_obj
                    hits.append((w, dive_r, brake, r_land, pos, act, fy))
                    print(f"  *** LANDED ON obj[11]!! w={w:2d} dive_r={dive_r:2d} brake={brake} @r={r_land} (abs={r_land+w}) pos=({pos[0]:.1f},{pos[1]:.1f},{pos[2]:.1f}) act=0x{act:x} ***", flush=True)
                    break
            if len(hits) >= 20:
                break
        if len(hits) >= 20:
            break
    print(f"Total obj[11] landings found: {len(hits)}")


if __name__ == "__main__":
    main()
