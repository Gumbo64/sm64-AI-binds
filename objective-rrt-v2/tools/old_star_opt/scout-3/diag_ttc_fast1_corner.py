#!/usr/bin/env python3
"""Test BOTH FAST=1 BLJ corner entry methods:
Method A: Moving-cube phase wait w=0..140 at r=38 (exact US r=38..128 replay via exact_cam_pad).
Method B: From r=99 ledge-grab (409.57, -4407.00, -780.49), enter (504.93, -4407.00, -720.97)
          facing exact fy=-8218 in ACT_LONG_JUMP_LAND (0x479), hold BLJ to fv=-630,
          release into obj[11] at FAST=1 bonk window (r=203..206 or r=107..110)!!"""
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
    # In SM64: stick_angle = atan2(sx, -sy), world_yaw = lakitu_yaw + atan2(sx, -sy)
    # So we want j_ly + atan2(jx, -jy) = u_ly + atan2(ux, -uy)
    # => atan2(jx, -jy) = atan2(ux, -uy) + (u_ly - j_ly)
    ax = up.stick_x
    ay = -up.stick_y
    jx = ax * c + ay * s
    jy_neg = -ax * s + ay * c
    sx = max(-127, min(127, int(round(jx))))
    sy = max(-127, min(127, int(round(-jy_neg))))
    return GamePad(up.button, sx, sy)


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
        us_states.append((su.pos, su.vel, su.fvel, su.yaw, su.lakitu_yaw, su.action, us_pads[123390 + r]))
        gu.step_game(us_pads[123390 + r])

    gj = jp_gen.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in fast_pads:
        gj.step_game(p)
    for r in range(38):
        gj.step_game(us_pads[123390 + r])
    snap38 = jc.dump_mutable(jp_gen, gj)

    # METHOD A: Moving-cube phase wait w=0..140 at r=38!
    hits = []
    near = []
    for w in range(140):
        jc.restore_mutable(jp_gen, gj, snap38)
        for _ in range(w):
            gj.step_game(GamePad(0, 0, 0))
        ok73 = False
        for r in range(38, 97):
            _, _, _, _, u_ly, _, up = us_states[r]
            p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
            gj.step_game(p)
            if r == 73:
                if abs(sj.pos[1] - (-4403.5)) < 40.0 and math.hypot(sj.pos[0] - 640.2, sj.pos[2] - (-782.8)) < 35.0:
                    ok73 = True
                    near.append((w, sj.pos[1], math.hypot(sj.pos[0] - 640.2, sj.pos[2] - (-782.8))))
            if r == 95:
                d = math.hypot(sj.pos[0] - 504.93, sj.pos[2] - (-720.97)) + abs(sj.pos[1] - (-4407.0))
                if d < 30.0:
                    hits.append((w, d, sj.pos, sj.yaw, sj.action, sj.fvel))
    print(f"=== METHOD A: cube-land hits at r=73: {len(near)}, corner hits at r=95: {len(hits)} ===", flush=True)
    for x in near[:15]:
        print(f"  r73 w={x[0]:3d}: y={x[1]:.1f} d_xz={x[2]:.1f}")
    for h in hits[:15]:
        w, d, pos, fy, act, fv = h
        print(f"  r95 w={w:3d}: d={d:.2f} pos=({pos[0]:.2f},{pos[1]:.2f},{pos[2]:.2f}) fy={fy} fv={fv:.2f} act=0x{act:x} (r95={95+w}, r124={124+w})")

    # METHOD B: Direct BLJ from r=99 ledge-grab!
    # First check exact floor/wall/ceiling around (504.93, -4407.00, -720.97) by walking directly to (504.93, -720.97)!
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
    print(f"\n=== METHOD B: after ledge climb pos=({sj2.pos[0]:.2f},{sj2.pos[1]:.2f},{sj2.pos[2]:.2f}) fy={sj2.yaw} act=0x{sj2.action:x} ===")
    # Walk directly toward (515, -721) at mag=28 and see where Mario hits the corner wall/edge!
    for t in range(35):
        gj2.step_game(steer_to(sj2, 515.0, -721.0, btn=0, mag=28.0))
        if t % 3 == 0 or abs(sj2.pos[0] - 504.93) < 10.0:
            print(f"  walk t={t:2d}: pos=({sj2.pos[0]:.2f},{sj2.pos[1]:.2f},{sj2.pos[2]:.2f}) fv={sj2.fvel:.2f} fy={sj2.yaw} act=0x{sj2.action:x}")
        if sj2.pos[1] < -4410.0:
            break


if __name__ == "__main__":
    main()
