#!/usr/bin/env python3
"""CRACK FAST=1 BLJ LOCK -> obj[11] PENDULUM BONK (fv=+598 -> vy=+187.5 u/f)!!
Test BOTH:
  Shot 1: Wait w=0..120 at r=39 ACT_IDLE (exact US r=39..100 via exact_cam_pad, catching obj[11] at r=73+w!)
  Shot 2: From r=99 ledge-grab, walk onto the x+z=-216.5 line near (498,-714.5), face exact fy=-8218,
          run along -8218 (staying on x+z=-216.5!), Z -> Z+A LONG JUMP pulling backward (+x,-z)
          right into (504.93,-4407.00,-720.97) -> hold US BLJ to fv=-630 -> release into obj[11] at r=204!!"""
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

    # SHOT 1: wait at r=39 ACT_IDLE (w=0..100)!
    gj = jp_gen.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in fast_pads:
        gj.step_game(p)
    for r in range(39):
        gj.step_game(us_pads[123390 + r])
    snap39 = jc.dump_mutable(jp_gen, gj)
    print(f"=== SHOT 1: r=39 wait (pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x}) ===", flush=True)
    for w in range(60, 90):
        jc.restore_mutable(jp_gen, gj, snap39)
        for _ in range(w):
            gj.step_game(GamePad(0, 0, 0))
        for r in range(39, 98):
            _, _, _, u_ly, _, up = us_states[r]
            gj.step_game(exact_cam_pad(up, u_ly, sj.lakitu_yaw))
            if r == 73:
                d73 = math.hypot(sj.pos[0] - 640.24, sj.pos[2] - (-782.84)) + abs(sj.pos[1] - (-4403.5))
                if d73 < 100.0:
                    print(f"  w={w:2d} r73: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x} d73={d73:.1f}", end="", flush=True)
            if r == 96 and d73 < 100.0:
                print(f" -> r96: pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) act=0x{sj.action:x} fy={sj.yaw}", flush=True)

    # SHOT 2: From r=99 ledge-grab, walk onto (497, -714.5) [x+z=-217.5!], turn to exact fy=-8218,
    #         run along -8218 -> Z -> Z+A -> pull backward into (504.93, -4407.00, -720.97)!!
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
    # Walk to (490, -724) -> (502, -719)
    for t in range(25):
        if math.hypot(sj2.pos[0] - 490.0, sj2.pos[2] - (-724.0)) < 5.0: break
        gj2.step_game(steer_to(sj2, 490.0, -724.0, btn=0, mag=35.0))
    for t in range(18):
        if sj2.pos[0] >= 501.5: break
        gj2.step_game(steer_to(sj2, 504.5, -720.5, btn=0, mag=16.0))
    # Turn gently to exact fy=-8218 while staying near (502, -721)!
    for t in range(25):
        dy = ((sj2.yaw - (-8218) + 32768) % 65536) - 32768
        if abs(dy) < 25 and sj2.fvel < 0.3 and sj2.action == 0x0C400201:
            break
        if sj2.fvel > 0.8 or sj2.action != 0x0C400201:
            gj2.step_game(GamePad(0, 0, 0))
        else:
            gj2.step_game(steer_yaw(sj2, -8218, btn=0, mag=8.0 if abs(dy) > 200 else 5.0))
    print(f"\n=== SHOT 2 staged: pos=({sj2.pos[0]:.2f},{sj2.pos[1]:.2f},{sj2.pos[2]:.2f}) x+z={sj2.pos[0]+sj2.pos[2]:.2f} x-z={sj2.pos[0]-sj2.pos[2]:.2f} fy={sj2.yaw} act=0x{sj2.action:x} ===", flush=True)
    snap_s2 = jc.dump_mutable(jp_gen, gj2)

    # Sweep running along -8218 (staying on x+z~-219!) -> Z -> Z+A -> pull backward (24550!) into (504.93, -4407.00, -720.97)!
    best = None
    for wf in (2, 3, 4, 5, 6):
        for back_yaw in (24550, 24300, 24800, 24000, 25100, 23500, 25600):
            for back_mag in (40.0, 65.0, 90.0, 120.0):
                jc.restore_mutable(jp_gen, gj2, snap_s2)
                for _ in range(wf):
                    gj2.step_game(steer_yaw(sj2, -8218, btn=0, mag=80.0))
                gj2.step_game(steer_yaw(sj2, -8218, btn=0x2000, mag=80.0))
                if sj2.action != 0x04808459:
                    continue
                gj2.step_game(steer_yaw(sj2, back_yaw, btn=0xA000, mag=back_mag))
                if sj2.action != 0x03000888:
                    continue
                # Wait up to 35 frames for landing in 0x479 near (504.93, -4407, -720.97)!
                land_t = None
                for t in range(35):
                    if sj2.action == 0x00000479 and abs(sj2.pos[1] - (-4407.0)) < 2.0:
                        land_t = t
                        break
                    if sj2.pos[1] < -4420.0:
                        break
                    gj2.step_game(steer_yaw(sj2, back_yaw, btn=0x2000, mag=back_mag))
                if land_t is None:
                    continue
                lx, ly_p, lz = sj2.pos
                d_c = math.hypot(lx - 504.93, lz - (-720.97))
                # Now hold BLJ alternating Z+A / Z using exact US backward stick (yaw ~ 24550, mag=80)!
                min_fv = sj2.fvel
                for bt in range(30):
                    btn = 0xA000 if (sj2.action == 0x00000479) else 0x2000
                    gj2.step_game(steer_yaw(sj2, 24550, btn=btn, mag=80.0))
                    if sj2.fvel < min_fv:
                        min_fv = sj2.fvel
                    if sj2.pos[1] < -4420.0:
                        break
                if best is None or min_fv < best[0]:
                    best = (min_fv, wf, back_yaw, back_mag, land_t, lx, lz, sj2.pos, sj2.yaw, sj2.action)
                if min_fv < -200.0:
                    print(f"  *** BLJ HIT!! min_fv={min_fv:.1f} wf={wf} by={back_yaw} bm={back_mag} land_t={land_t} land=({lx:.2f},{lz:.2f}) end=({sj2.pos[0]:.2f},{sj2.pos[1]:.2f},{sj2.pos[2]:.2f}) fy={sj2.yaw} ***", flush=True)
                    if min_fv < -580.0:
                        break
            if best and best[0] < -580.0:
                break
        if best and best[0] < -580.0:
            break
    print(f"SHOT 2 best: {best}", flush=True)


if __name__ == "__main__":
    main()
