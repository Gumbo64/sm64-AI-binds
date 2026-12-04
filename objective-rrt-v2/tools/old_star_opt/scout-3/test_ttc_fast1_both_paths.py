#!/usr/bin/env python3
"""Test BOTH fast paths to (504.93, -4407.00, -720.97) BLJ lock on FAST=1:
Path 1: Wait w=50..95 at spawn idle (after Mario lands!) -> replay US r=46..126 via exact_cam_pad!
        (At w=70..76, obj[11] is at ang=-6172..-5500, matching US r=73 ang=-6392!!)
Path 2: From r=99 ledge-grab, walk to (492,-723) -> gently step to (502,-718) -> face exact fy=-8218
        -> short run + crouch-slide + long jump into (504.93, -720.97) -> hold US BLJ!"""
from __future__ import annotations

import math
import os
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

    gu = us_gen.create_game()
    su = jc.FastState(gu, jc.US)
    for f in range(123390):
        gu.step_game(us_pads[f])
    us_states = []
    for r in range(132):
        us_states.append((su.pos, su.fvel, su.yaw, su.lakitu_yaw, su.action, us_pads[123390 + r]))
        gu.step_game(us_pads[123390 + r])

    # Print US r=35..50 to find exact idle/movable frame
    print("=== US r=35..50 ===")
    for r in range(35, 50):
        pos, fv, fy, ly, act, p = us_states[r]
        print(f"  r={r:2d}: pos=({pos[0]:.1f},{pos[1]:.1f},{pos[2]:.1f}) act=0x{act:x} pad=(0x{p.button:x},{p.stick_x},{p.stick_y})")

    # Path 1: wait w frames at r=41 (first controllable frame!)
    gj = jp_gen.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in fast_pads:
        gj.step_game(p)
    r_wait = 42
    for r in range(r_wait):
        gj.step_game(us_pads[123390 + r])
    print(f"JP r={r_wait}: pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) act=0x{sj.action:x} fy={sj.yaw} ly={sj.lakitu_yaw}")
    snap_w = jc.dump_mutable(jp_gen, gj)

    print("\n=== Path 1: w=50..95 at r=42 ===")
    for w in range(50, 96):
        jc.restore_mutable(jp_gen, gj, snap_w)
        for _ in range(w):
            gj.step_game(GamePad(0, 0, 0))
        d73 = 9999.0
        for r in range(r_wait, 100):
            _, _, _, u_ly, _, up = us_states[r]
            p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
            gj.step_game(p)
            if r == 73:
                d73 = math.hypot(sj.pos[0] - 640.24, sj.pos[2] - (-782.84)) + abs(sj.pos[1] - (-4403.5))
                if d73 < 80.0:
                    print(f"  w={w:2d} r73: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x} d73={d73:.1f}", end="", flush=True)
            if r == 95 and d73 < 80.0:
                print(f" -> r95: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x} fy={sj.yaw}", flush=True)

    # Path 2: Walk from r=99 ledge-grab to (492,-723) -> gently toward (503.1,-719.15)!
    gj2 = jp_gen.create_game()
    sj2 = jc.FastState(gj2, jc.JP)
    for p in fast_pads:
        gj2.step_game(p)
    for r in range(65):
        gj2.step_game(us_pads[123390 + r])
    for t in range(25):
        if sj2.action == 0x0800034B: break
        gj2.step_game(steer_to(sj2, 504.93, -690.0, btn=0x8000, mag=80.0))
    gj2.step_game(GamePad(0, 0, 0))
    gj2.step_game(GamePad(0x8000, 0, 0))
    for t in range(40):
        if sj2.action in (0x0C400201, 0x04000440) and abs(sj2.pos[1] - (-4407.0)) < 3.0:
            break
        gj2.step_game(GamePad(0, 0, 0))
    print("\n=== Path 2: Walk to (490,-724) then gently to (504.5,-720.5) ===")
    for t in range(25):
        if math.hypot(sj2.pos[0] - 490.0, sj2.pos[2] - (-724.0)) < 5.0: break
        gj2.step_game(steer_to(sj2, 490.0, -724.0, btn=0, mag=35.0))
    for t in range(25):
        gj2.step_game(steer_to(sj2, 504.5, -720.5, btn=0, mag=16.0))
        print(f"  step t={t:2d}: pos=({sj2.pos[0]:.2f},{sj2.pos[1]:.2f},{sj2.pos[2]:.2f}) x-z={sj2.pos[0]-sj2.pos[2]:.2f} x+z={sj2.pos[0]+sj2.pos[2]:.2f} fv={sj2.fvel:.2f} act=0x{sj2.action:x}")
        if sj2.pos[1] < -4410.0:
            break


if __name__ == "__main__":
    main()
