#!/usr/bin/env python3
"""1T (nice -n 10) TEST FAST=1 MULTI-STAGE ROCKET WALL-KICK CHAIN!!
Stage 1: Launch from f=146497 (ACT_IDLE fv=+377.5 -> JUMP vy=+132.4, fv=+299.4)
Stage 2: Hit wall at (-1584, -3038, 1264) -> WALL-KICK (ACT_WALL_KICK_AIR, fv=+288, vy=+58!)
         -> land on (-1520, -2899.2, 1185.8) in ACT_JUMP_LAND (0x04000470, fv=+288!)
Stage 3: DOUBLE-JUMP #2 (vy=+124 u/f, fv=+230!) -> fly across TTC tower to y=-1627 -> Stage 4 -> S2 (+221) & S5 (+2193)!!"""
from __future__ import annotations

import math
import os
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    p_r = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket/_fast1_rocket_launch.m64")
    _, r_pads = jc.load_m64(p_r)

    gj = jp_gen.create_game(); sj = jc.FastState(gj, jc.JP)
    for f in range(146495):
        gj.step_game(r_pads[f])
    for f in range(146495, 146514):
        gj.step_game(r_pads[f])
        print(f"f={f}: pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:7.1f}) fv={sj.fvel:6.1f} vy={sj.vel[1]:6.1f} fy={sj.yaw:6d} act=0x{sj.action:08x} pad=(0x{r_pads[f].button:x},{r_pads[f].stick_x},{r_pads[f].stick_y})")

    # Snapshot right before wall hit (f=146507) AND right before launch (f=146497)!
    gj2 = jp_gen.create_game(); sj2 = jc.FastState(gj2, jc.JP)
    for f in range(146498):
        gj2.step_game(r_pads[f])
    print(f"\nAt f=146498 (before launch?): pos={sj2.pos} fv={sj2.fvel} act=0x{sj2.action:x}")
    # Replay to f=146506 and test releasing A before wall hit -> pressing A on AIR_HIT_WALL (0x8a7) -> wall-kick!!
    for f in range(146498, 146506):
        gj2.step_game(r_pads[f])
    snap506 = jc.dump_mutable(jp_gen, gj2)

    print("\n=== Sweeping wall-kick at f=146506..146515! ===")
    for k_rel_a in range(6):  # release A on f=146506+k_rel_a
        for sx in (0, -80, 80, 127, -127):
            for sy in (0, -80, 80, 127, -127):
                jc.restore_mutable(jp_gen, gj2, snap506)
                wk_f = None; land_f = None; max_y = -9999.0; dj_vy = 0.0
                for t in range(45):
                    if sj2.action == 0x000008A7:
                        p = GamePad(0x8000, sx, sy)  # WALL KICK!!
                        wk_f = 146506 + t
                    elif sj2.action in (0x04000470, 0x04000471, 0x04000472) and sj2.fvel > 120.0:
                        # DOUBLE JUMP!!
                        if land_f is None: land_f = (146506 + t, round(sj2.pos[0], 1), round(sj2.pos[1], 1), round(sj2.pos[2], 1), round(sj2.fvel, 1))
                        p = GamePad(0x8000, 0, 0)
                    elif t < k_rel_a:
                        p = GamePad(0x8000, 0, 0)
                    elif wk_f is None:
                        p = GamePad(0, sx, sy)
                    else:
                        p = GamePad(0x8000 if sj2.vel[1] > 0 else 0, 0, 0)
                    gj2.step_game(p)
                    if sj2.pos[1] > max_y: max_y = sj2.pos[1]
                    if land_f is not None and sj2.vel[1] > dj_vy: dj_vy = sj2.vel[1]
                if wk_f is not None or land_f is not None or max_y > -2500.0:
                    print(f"  k={k_rel_a} s=({sx:4d},{sy:4d}): wk_f={wk_f} land={land_f} dj_vy={dj_vy:.1f} max_y={max_y:.1f} end=({sj2.pos[0]:.1f},{sj2.pos[1]:.1f},{sj2.pos[2]:.1f}) fv={sj2.fvel:.1f} act=0x{sj2.action:x}")
                    if max_y > -1800.0:
                        break


if __name__ == "__main__":
    main()
