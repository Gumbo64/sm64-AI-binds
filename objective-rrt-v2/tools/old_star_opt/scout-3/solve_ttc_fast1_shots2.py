#!/usr/bin/env python3
"""1. Inspect why Shot 1 w=65..78 missed obj[11] at r=73 (print pos vs obj[11] pos!).
   2. Fix Shot 2: actually turn Mario to exact fy=-8218 (using mag=25 above deadzone!),
      position right along x+z=-217.5 (near (500,-717.5)), and test BLJ into (504.93,-4407.00,-720.97)!!"""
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

    # 1. Inspect Shot 1 w=70 at r=39..76!
    gj = jp_gen.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in fast_pads:
        gj.step_game(p)
    for r in range(39):
        gj.step_game(us_pads[123390 + r])
    snap39 = jc.dump_mutable(jp_gen, gj)
    print("=== Shot 1 diagnostic w=70 ===")
    for _ in range(70):
        gj.step_game(GamePad(0, 0, 0))
    for r in range(39, 76):
        upos, _, _, u_ly, uact, up = us_states[r]
        if r in (39, 40, 45, 50, 60, 65, 70, 72, 73, 74, 75):
            print(f"  r={r:2d}: JP=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x} ly={sj.lakitu_yaw} | US=({upos[0]:.1f},{upos[1]:.1f},{upos[2]:.1f}) act=0x{uact:x} ly={u_ly}")
        gj.step_game(exact_cam_pad(up, u_ly, sj.lakitu_yaw))

    # 2. Shot 2: Walk to (492,-723) -> (502,-721) -> TURN TO EXACT fy=-8218 -> test BLJ!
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
    for t in range(25):
        if math.hypot(sj2.pos[0] - 490.0, sj2.pos[2] - (-724.0)) < 5.0: break
        gj2.step_game(steer_to(sj2, 490.0, -724.0, btn=0, mag=35.0))
    for t in range(18):
        if sj2.pos[0] >= 501.0: break
        gj2.step_game(steer_to(sj2, 504.5, -720.5, btn=0, mag=16.0))
    # Stop cleanly
    for _ in range(5):
        gj2.step_game(GamePad(0, 0, 0))
    # Turn gently to EXACT fy = -8218 (1 frame mag=14..22 while stationary -> rotates yaw with minimal movement!)
    for t in range(12):
        dy = ((sj2.yaw - (-8218) + 32768) % 65536) - 32768
        if abs(dy) < 50:
            break
        gj2.step_game(steer_yaw(sj2, -8218, btn=0, mag=20.0))
        gj2.step_game(GamePad(0, 0, 0))
    print(f"\n=== Shot 2 properly turned: pos=({sj2.pos[0]:.2f},{sj2.pos[1]:.2f},{sj2.pos[2]:.2f}) x+z={sj2.pos[0]+sj2.pos[2]:.2f} x-z={sj2.pos[0]-sj2.pos[2]:.2f} fy={sj2.yaw} act=0x{sj2.action:x} ===")
    snap_s2 = jc.dump_mutable(jp_gen, gj2)

    # Sweep running along -8218 (mag 45..80, wf=2..5) -> Z -> Z+A -> pull backward (yaw 22500..25500, mag 40..120)!
    # Check BOTH landing near (504.93,-720.97) AND BLJ speed!
    best_d = (999.0,)
    best_fv = (0.0,)
    for wf in (2, 3, 4, 5):
        for rmag in (50.0, 70.0, 90.0):
            for byaw in (22500, 23200, 23800, 24400, 25000):
                for bmag in (50.0, 80.0, 110.0):
                    jc.restore_mutable(jp_gen, gj2, snap_s2)
                    for _ in range(wf):
                        gj2.step_game(steer_yaw(sj2, -8218, btn=0, mag=rmag))
                    gj2.step_game(steer_yaw(sj2, -8218, btn=0x2000, mag=rmag))
                    if sj2.action != 0x04808459:
                        continue
                    gj2.step_game(steer_yaw(sj2, byaw, btn=0xA000, mag=bmag))
                    if sj2.action != 0x03000888:
                        continue
                    land_t = None
                    for t in range(38):
                        if sj2.action == 0x00000479 and abs(sj2.pos[1] - (-4407.0)) < 2.0:
                            land_t = t
                            break
                        if sj2.pos[1] < -4420.0:
                            break
                        gj2.step_game(steer_yaw(sj2, byaw, btn=0x2000, mag=bmag))
                    if land_t is None:
                        continue
                    lx, _, lz = sj2.pos
                    d_c = math.hypot(lx - 504.93, lz - (-720.97))
                    if d_c < best_d[0]:
                        best_d = (d_c, wf, rmag, byaw, bmag, land_t, lx, lz, sj2.yaw, sj2.fvel)
                    # Try BLJ holding exact US corner yaw (~23400..24550)!
                    min_fv = sj2.fvel
                    for bt in range(30):
                        btn = 0xA000 if (sj2.action == 0x00000479) else 0x2000
                        gj2.step_game(steer_yaw(sj2, 23400, btn=btn, mag=85.0))
                        if sj2.fvel < min_fv:
                            min_fv = sj2.fvel
                        if sj2.pos[1] < -4420.0:
                            break
                    if min_fv < best_fv[0]:
                        best_fv = (min_fv, d_c, wf, rmag, byaw, bmag, land_t, lx, lz, sj2.pos, sj2.yaw)
                    if min_fv < -200.0:
                        print(f"  *** BLJ LOCK!! min_fv={min_fv:.1f} d_c={d_c:.2f} wf={wf} rm={rmag} by={byaw} bm={bmag} land=({lx:.2f},{lz:.2f}) end=({sj2.pos[0]:.2f},{sj2.pos[1]:.2f},{sj2.pos[2]:.2f}) fy={sj2.yaw} ***", flush=True)
    print(f"Shot 2 closest land to corner: {best_d}")
    print(f"Shot 2 best BLJ fv: {best_fv}")


if __name__ == "__main__":
    main()
