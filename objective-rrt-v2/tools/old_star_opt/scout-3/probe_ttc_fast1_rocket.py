#!/usr/bin/env python3
"""FAST (3-second!) sweep of FAST=1 obj[11] Pendulum-Bonk rocket launch for V104 (TTC:S2) & V105 (TTC:S5)!
Uses tools/old_star_opt/scout-3/ttc_fast1_seed.m64 (hub_dur=334f, +22f vs US, 100% RNG-free!)
and snapshots US ONCE per visit!"""
from __future__ import annotations

import ctypes
import math
import os
import struct
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as jc
import solve_v087_wdw_s3 as sv87
from sm64_binds import SM64GameGenerator, GamePad


def exact_cam_pad(up, su_lyaw, sj_lyaw):
    mag = math.hypot(up.stick_x, up.stick_y)
    if mag < 0.5:
        return GamePad(up.button, 0, 0)
    us_rel = math.atan2(up.stick_x, -up.stick_y)
    jp_rel = us_rel + ((su_lyaw - sj_lyaw + 32768) % 65536 - 32768) * (math.pi / 32768.0)
    return GamePad(
        up.button,
        max(-127, min(127, int(round(mag * math.sin(jp_rel))))),
        max(-127, min(127, int(round(-mag * math.cos(jp_rel))))),
    )


def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    hdr_jp, fast_pads = jc.load_m64(os.path.join(BASE, "tools/old_star_opt/scout-3/ttc_fast1_seed.m64"))
    v100_len = 145950

    g = jp_gen.create_game()
    sj = jc.FastState(g, jc.JP)
    for p in fast_pads:
        g.step_game(p)
    snap_l14 = jc.dump_mutable(jp_gen, g)
    print(f"Loaded FAST=1 seed len={len(fast_pads)} (hub={len(fast_pads)-v100_len}f) L{sj.level}A{sj.area} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})", flush=True)

    for name, u_sp, u_ex, add_mask in (("V104_S2", 123390, 123680, 0x02), ("V105_S5", 123992, 124311, 0x10)):
        gu = us_gen.create_game()
        su = jc.FastState(gu, jc.US)
        for f in range(u_sp):
            gu.step_game(us_pads[f])
        # Find exact first ACT_IDLE on US & snapshot BOTH US and JP there!
        idle_rel = None
        for r in range(60):
            gu.step_game(us_pads[u_sp + r])
            if idle_rel is None and su.action == 0x0C400201:
                idle_rel = r + 1
                break
        snap_u_idle = jc.dump_mutable(us_gen, gu)

        jc.restore_mutable(jp_gen, g, snap_l14)
        out_idle = list(fast_pads)
        for r in range(idle_rel):
            up = us_pads[u_sp + r]
            g.step_game(up); out_idle.append(up)
        snap_j_idle = jc.dump_mutable(jp_gen, g)
        print(f"\n=== {name} [{u_sp}..{u_ex}] (us_l14={u_ex-u_sp}f, idle_rel={idle_rel}) ===", flush=True)

        # Print US bonk frame & rocket frame!
        gu_dbg = us_gen.create_game(); su_dbg = jc.FastState(gu_dbg, jc.US)
        jc.restore_mutable(us_gen, gu_dbg, snap_u_idle)
        for r in range(idle_rel, 140):
            gu_dbg.step_game(us_pads[u_sp + r])
            if (su_dbg.action == 0x010208B0 and su_dbg.fvel > 300) or su_dbg.vel[1] > 120:
                print(f"  US event r={r:3d}: pos=({su_dbg.pos[0]:.1f},{su_dbg.pos[1]:.1f},{su_dbg.pos[2]:.1f}) fv={su_dbg.fvel:.1f} vy={su_dbg.vel[1]:.1f} act=0x{su_dbg.action:x} fyaw={su_dbg.yaw}", flush=True)

        # Sweep waiting w = 0..70 frames at ACT_IDLE on FAST=1!
        for w in range(0, 70):
            jc.restore_mutable(jp_gen, g, snap_j_idle)
            jc.restore_mutable(us_gen, gu, snap_u_idle)
            out = list(out_idle)
            for _ in range(w):
                p0 = GamePad(0, 0, 0); g.step_game(p0); out.append(p0)
            max_y = -9999.0
            hit_kb = None
            hit_rocket = None
            for r in range(idle_rel, u_ex - u_sp):
                up = us_pads[u_sp + r]
                jp = exact_cam_pad(up, su.lakitu_yaw, sj.lakitu_yaw)
                gu.step_game(up); g.step_game(jp); out.append(jp)
                if sj.level == 14 and sj.pos[1] > max_y:
                    max_y = sj.pos[1]
                if hit_kb is None and sj.action == 0x010208B0 and sj.fvel > 350.0:
                    hit_kb = (r + w, round(sj.fvel, 1), [round(x, 1) for x in sj.pos])
                if hit_rocket is None and sj.vel[1] > 120.0:
                    hit_rocket = (r + w, round(sj.vel[1], 1), [round(x, 1) for x in sj.pos])
                if sj.level == 6 and sj.area == 2:
                    break
            if hit_kb is not None or hit_rocket is not None or sj.stars >= 96:
                dur = len(out) - v100_len
                print(
                    f"  [HIT!! w={w:2d}] kb={hit_kb} rocket={hit_rocket} max_y={max_y:.0f} "
                    f"end=L{sj.level}A{sj.area} st={sj.stars} ttc=0x{sj.course_stars[13]:02x} dur={dur}f (delta={dur-(u_ex-(u_sp-312)):+d}f)",
                    flush=True,
                )
                if sj.level == 6 and sj.area == 2 and sj.stars == 96 and (sj.course_stars[13] & add_mask):
                    out_p = os.path.join(BASE, f"runs/old_star_opt/scout-3/{name.lower()}_fast1_rocket_opt.m64")
                    sv87.save_jp_m64(out_p, hdr_jp, out)
                    print(f"    >>> SAVED INSTANT ROCKET SOLVE {out_p}!!", flush=True)


if __name__ == "__main__":
    main()
