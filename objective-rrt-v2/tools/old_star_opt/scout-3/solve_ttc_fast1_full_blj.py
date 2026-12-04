#!/usr/bin/env python3
"""END-TO-END FAST=1 (100% RNG+GT-FREE!) TTC PENDULUM-BONK ROCKET BUILDER:
1. Land on obj[11] (w=64..75, dive_r=99/65, brake=0/1).
2. Ride obj[11] for ride_f=0..8 frames, then run 1-3 frames facing exact fy=-8218 -> Z -> Z+A LONG JUMP
   directly into (504.93, -4407.00, -720.97) using US r=80..96 air control (with tiny steer tweaks)!
3. Lock BLJ at (504.93, -4407.00, -720.97) -> build fv to -630 -> release at FAST=1 obj[11] bonk window
   (abs r=203..206) -> verify ACT_BACKWARD_AIR_KB (fv=+598) -> ACT_IDLE -> JUMP (vy=+187.5 u/f)!!"""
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

    gj = jp_gen.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in fast_pads:
        gj.step_game(p)
    for r in range(39):
        gj.step_game(us_pads[123390 + r])
    snap39 = jc.dump_mutable(jp_gen, gj)
    m_j = jc.JP["gMarioStates"]

    # First check: from each obj[11] landing, replay exact US r=74..100 (or ride_f=0..8 -> US r=78..100)!
    blj_hits = []
    closest = (999.0,)
    for w in range(64, 76):
        jc.restore_mutable(jp_gen, gj, snap39)
        for _ in range(w):
            gj.step_game(GamePad(0x8000, 0, 0))
        for r in range(39, 64):
            gj.step_game(exact_cam_pad(us_states[r][5], us_states[r][3], sj.lakitu_yaw))
        snap64 = jc.dump_mutable(jp_gen, gj)

        for dive_r, brake in ((99, 1), (99, 0), (65, 0)):
            jc.restore_mutable(jp_gen, gj, snap64)
            landed_r = None
            for r in range(64, 78):
                up = us_states[r][5]
                u_ly = us_states[r][3]
                p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
                if dive_r != 67:
                    btn = p.button & ~0x4000
                    if r == dive_r:
                        btn |= 0x4000
                    p = GamePad(btn, p.stick_x, p.stick_y)
                if brake == 1 and r >= 68:
                    p = GamePad(p.button, 0, 0)
                gj.step_game(p)
                fl_p = struct.unpack_from("<I", gj.read_memory(m_j + 0x68, 4))[0]
                if fl_p != 0:
                    obj_p = struct.unpack_from("<I", gj.read_memory(fl_p + 0x2C, 4))[0]
                    if obj_p != 0 and abs(sj.pos[1] - struct.unpack_from("<f", gj.read_memory(m_j + 0x70, 4))[0]) < 2.0:
                        idx = (obj_p - jc.JP["gObjectPool"]) // 0x260
                        if idx == 11 and sj.pos[0] < 730.0:
                            landed_r = r
                            break
            if landed_r is None:
                continue
            snap_land = jc.dump_mutable(jp_gen, gj)

            # Sweep riding obj[11] (ride_f=0..6), then turning & running toward fy=-8218 (run_f=1..3) -> Z -> Z+A ->
            # replay US r=80..98 air steering + US r=97..122 BLJ!!
            for ride_f in range(0, 8):
                for run_f in (1, 2, 3):
                    for yaw_off in (0, -300, 300, -600, 600):
                        jc.restore_mutable(jp_gen, gj, snap_land)
                        for _ in range(ride_f):
                            gj.step_game(GamePad(0, 0, 0))
                        # Walk/run toward fy = -8218 + yaw_off
                        for _ in range(run_f):
                            gj.step_game(steer_yaw(sj, -8218 + yaw_off, btn=0, mag=127.0))
                        # Z crouch-slide
                        gj.step_game(steer_yaw(sj, -8218 + yaw_off, btn=0x2000, mag=127.0))
                        if sj.action != 0x04808459:
                            continue
                        # Z+A long jump (exact US r=79 pad has 0xA006, camera C-right/C-down!)
                        gj.step_game(steer_yaw(sj, -8218 + yaw_off, btn=0xA006, mag=80.0))
                        if sj.action != 0x03000888:
                            continue
                        # Replay US r=80..96 air control via exact_cam_pad!
                        landed_479 = None
                        for ur in range(80, 102):
                            u_idx = min(ur, 96)
                            p = exact_cam_pad(us_states[u_idx][5], us_states[u_idx][3], sj.lakitu_yaw)
                            gj.step_game(p)
                            if sj.action == 0x00000479 and abs(sj.pos[1] - (-4407.0)) < 2.0:
                                landed_479 = ur
                                break
                            if sj.pos[1] < -4520.0:
                                break
                        if landed_479 is None:
                            continue
                        d_c = math.hypot(sj.pos[0] - 504.93, sj.pos[2] - (-720.97))
                        if d_c < closest[0]:
                            closest = (d_c, w, dive_r, brake, ride_f, run_f, yaw_off, sj.pos, sj.yaw, sj.fvel, landed_479)
                        if d_c < 20.0:
                            # Test US r=97..122 BLJ!!
                            min_fv = sj.fvel
                            pinned_frames = 0
                            for ur in range(97, 123):
                                p = exact_cam_pad(us_states[ur][5], us_states[ur][3], sj.lakitu_yaw)
                                gj.step_game(p)
                                if sj.fvel < min_fv:
                                    min_fv = sj.fvel
                                if abs(sj.pos[0] - 504.93) < 2.0 and abs(sj.pos[2] - (-720.97)) < 2.0:
                                    pinned_frames += 1
                                if sj.pos[1] < -4420.0:
                                    break
                            if min_fv < -100.0 or d_c < 8.0:
                                print(f"  HIT w={w} d={dive_r} b={brake} ride={ride_f} run={run_f} yoff={yaw_off}: d_c={d_c:.2f} min_fv={min_fv:.1f} pinned={pinned_frames} end=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) fy={sj.yaw}", flush=True)
                            if min_fv < -500.0:
                                blj_hits.append((min_fv, w, dive_r, brake, ride_f, run_f, yaw_off, sj.pos, sj.yaw))
                                break
                    if blj_hits: break
                if blj_hits: break
            if blj_hits: break
        if blj_hits: break
    print(f"Closest 0x479 landing to (504.93,-720.97): {closest}")
    print(f"BLJ hits (fv<-500): {len(blj_hits)}")


if __name__ == "__main__":
    main()
