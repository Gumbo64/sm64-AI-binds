#!/usr/bin/env python3
"""EUREKA TEST: Wait w frames at r=39 ACT_IDLE, mask out the held-from-r38 A button (0x8000) on r=39..49
so Mario reproduces US r=39..72 BIT-FOR-BIT (0.000u!) and lands directly on obj[11] at r=73+w ->
long-jumps BIT-FOR-BIT into (504.93, -4407.00, -720.97) -> BLJ to fv=-630 -> obj[11] BONK -> vy=+187.5!!"""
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


def exact_cam_pad(up: GamePad, u_ly: int, j_ly: int, mask_a: bool = False) -> GamePad:
    btn = (up.button & ~0x8000) if mask_a else up.button
    if up.stick_x == 0 and up.stick_y == 0:
        return GamePad(btn, 0, 0)
    d = (u_ly - j_ly) * (math.pi / 32768.0)
    c, s = math.cos(d), math.sin(d)
    ax, ay = up.stick_x, -up.stick_y
    return GamePad(btn, max(-127, min(127, int(round(ax * c + ay * s)))), max(-127, min(127, int(round(-(-ax * s + ay * c))))))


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

    # Check which frames r=39..72 in US actually need A!
    # r=38 held A through r=59? Let's print r=38..72 button & action!
    for r in range(38, 74):
        pos, fv, fy, ly, act, p = us_states[r]
        if r == 38 or (p.button != us_states[r-1][5].button) or (act != us_states[r-1][4]):
            print(f"  US r={r:2d}: act=0x{act:08x} btn=0x{p.button:04x} pos=({pos[0]:.1f},{pos[1]:.1f},{pos[2]:.1f})")

    # Wait at r=39! Notice: if we instead wait at r=37 (BEFORE r=38 A-press? No, r=37 is spawn cutscene!),
    # at r=39 ACT_IDLE, masking A ONLY until US releases A (find first r>=39 where (btn & 0x8000) == 0)!
    first_a_release = next(r for r in range(39, 90) if (us_states[r][5].button & 0x8000) == 0)
    print(f"US first A release after r=39: r={first_a_release}")

    gj = jp_gen.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in fast_pads:
        gj.step_game(p)
    for r in range(39):
        gj.step_game(us_pads[123390 + r])
    snap39 = jc.dump_mutable(jp_gen, gj)

    # Sweep w = 0..105! (Period of FAST=1 obj[11] is 96 frames!)
    print("\n=== SWEEP w=0..105 at r=39 ACT_IDLE (masking held A for r=39..first_a_release-1) ===", flush=True)
    hits = []
    for w in range(106):
        jc.restore_mutable(jp_gen, gj, snap39)
        for _ in range(w):
            gj.step_game(GamePad(0x8000, 0, 0))
        d73 = 9999.0
        for r in range(39, 100):
            _, _, _, u_ly, _, up = us_states[r]
            gj.step_game(exact_cam_pad(up, u_ly, sj.lakitu_yaw, mask_a=False))
            if r == 73:
                d73 = math.hypot(sj.pos[0] - 640.24, sj.pos[2] - (-782.84)) + abs(sj.pos[1] - (-4403.5))
                if d73 < 60.0:
                    print(f"  w={w:3d} r73(abs={73+w:3d}): pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x} d73={d73:.1f}", end="", flush=True)
            if r == 97 and d73 < 60.0:
                d97 = math.hypot(sj.pos[0] - 504.93, sj.pos[2] - (-720.97)) + abs(sj.pos[1] - (-4407.0))
                print(f" -> r97(abs={97+w:3d}): pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) act=0x{sj.action:x} fy={sj.yaw} d97={d97:.2f}", flush=True)
                if d97 < 15.0:
                    hits.append((w, d73, d97, sj.pos, sj.yaw, sj.action))
    print(f"\nTotal corner hits: {len(hits)}")


if __name__ == "__main__":
    main()
