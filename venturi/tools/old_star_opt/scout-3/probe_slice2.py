#!/usr/bin/env python3
"""Probe exact LockstepSession behavior on V087 (WDW:S3), V079 (THI:S5), V080 (THI:S6 Wiggler),
V075 (THI:S2), and V038 (Castle:MIPS1+Toad1)."""
from __future__ import annotations

import ctypes
import math
import os
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds.Sm64Game import GamePad

US_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64"
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"
US_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
CHAIN = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain"


def steer(sj, tx, tz, btn=0, mag=80.0):
    mx, _, mz = sj.pos
    diff = math.atan2(tx - mx, tz - mz) - sj.lakitu_yaw * (math.pi / 32768.0)
    sx = max(-127, min(127, int(round(mag * math.sin(diff)))))
    sy = max(-127, min(127, int(round(-mag * math.cos(diff)))))
    return GamePad(btn, sx, sy)


def enter_course_from_chain(gen_jp, chain_m64, target_lv, target_act, paint_xz, extra_wps=None, max_f=500):
    _, pads = jp_core.load_m64(chain_m64)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in pads:
        g.step_game(p)
    out = list(pads)
    wps = list(extra_wps or []) + [(paint_xz[0], paint_xz[1], 120.0, "jump")]
    wi = 0
    for t in range(max_f):
        if sj.level == target_lv and sj.area == 1:
            return g, sj, out, len(out) - len(pads)
        if sj.level == target_lv and sj.area == 2:
            # Select target_act (1..6) on Act Select!
            # Wait: check current selected act via stick or simple right presses
            # In Act Select, default cursor is Act 1; press stick_x=+127 (target_act-1) times?
            # Actually let's check how Lockstep handles Act Select — or step until Act Select settles!
            # For now handle Act 1 directly, and for Act 2/6 press right once/5x
            if target_act == 1:
                p = GamePad(0x8000 if t % 2 == 0 else 0, 0, 0)
            else:
                p = GamePad(0x8000 if (t % 2 == 0 and t > 20) else 0, 127 if (t in (8, 12, 16, 20, 24)[:target_act - 1]) else 0, 0)
            g.step_game(p); out.append(p); continue
        if sj.action == 0x00001327 or sj.dialog != -1:
            p = GamePad(0x8000 if t % 2 == 0 else 0, 0, 0)
            g.step_game(p); out.append(p); continue
        while wi < len(wps) - 1 and math.hypot(sj.pos[0] - wps[wi][0], sj.pos[2] - wps[wi][1]) <= wps[wi][2]:
            wi += 1
        tx, tz, _, m = wps[wi]
        btn = 0x8000 if (m == "jump" and t % 18 < 8) else 0
        p = steer(sj, tx, tz, btn=btn, mag=80.0)
        g.step_game(p); out.append(p)
    return g, sj, out, -1


def probe_us_entry(gen_us, us_pads, u_start, u_end, label):
    g = gen_us.create_game()
    su = jp_core.FastState(g, jp_core.US)
    for i in range(u_start):
        g.step_game(us_pads[i])
    print(f"[US {label}] u={u_start}: L{su.level}A{su.area} act_num={su.act} pos=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f}) action=0x{su.action:08x} stars={su.stars} rng=0x{su.rng:04x}", flush=True)
    # Also check first dialog or area changes in [u_start..u_end]
    prev = (su.level, su.area)
    dlgs = []
    for i in range(u_start, u_end + 1):
        g.step_game(us_pads[i])
        cur = (su.level, su.area)
        if cur != prev:
            print(f"  [US {label}] rel={i-u_start:4d} u={i} -> L{su.level}A{su.area} pos=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f})", flush=True)
            prev = cur
        if su.dialog != -1 and (not dlgs or dlgs[-1][1] != su.dialog):
            dlgs.append((i - u_start, su.dialog))
    print(f"  [US {label}] END u={u_end} dur={u_end-u_start+1}f L{su.level}A{su.area} stars={su.stars} pos=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f}) dlgs={dlgs}", flush=True)


def main():
    gen_us = jp_core.SM64GameGenerator.from_file(US_ROM)
    _, us_pads = jp_core.load_m64(US_M64)
    for label, u0, u1 in [
        ("V087_WDW_S3", 106258, 107176),
        ("V080_THI_S6_Wiggler", 99260, 100625),
        ("V079_THI_S5", 98134, 98995),
        ("V075_THI_S2", 92660, 93180),
        ("V038_MIPS1_Toad1", 52307, 53589),
    ]:
        probe_us_entry(gen_us, us_pads, u0, u1, label)


if __name__ == "__main__":
    main()
