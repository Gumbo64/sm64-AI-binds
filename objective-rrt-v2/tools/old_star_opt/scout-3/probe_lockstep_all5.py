#!/usr/bin/env python3
"""Live LockstepSession probe on V087 (WDW:S3), V075 (THI:S2), V079 (THI:S5),
V080 (THI:S6 Wiggler), and V038 (Castle:MIPS1+Toad1) from exact chain/ checkpoints."""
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


def advance_to_us(gen_us, us_pads, u_start):
    g = gen_us.create_game()
    for i in range(u_start):
        g.step_game(us_pads[i])
    return g


def run_lockstep_probe(name, gen_us, us_pads, u_start, u_end, gen_jp, g_jp, jp_pads_pre, target_level_exit=6, max_extra=200):
    g_us = advance_to_us(gen_us, us_pads, u_start)
    jp_out = list(jp_pads_pre)
    start_jp_len = len(jp_out)
    ls = jp_core.LockstepSession(g_us, u_start, g_jp, us_pads, jp_pads_out=jp_out, jp_gen=gen_jp)
    su, sj = ls.su, ls.sj
    stars0 = sj.stars
    first_big = None
    us_dur = u_end - u_start + 1
    while ls.u_idx <= u_end and (len(jp_out) - start_jp_len) < us_dur + max_extra:
        ls.step_once()
        if first_big is None and su.level == sj.level and su.area == sj.area and not su.busy() and not sj.busy():
            d = math.dist(su.pos, sj.pos)
            if d > 5.0:
                first_big = (
                    ls.u_idx - u_start,
                    ls.u_idx,
                    round(d, 2),
                    [round(x, 1) for x in su.pos],
                    [round(x, 1) for x in sj.pos],
                    hex(su.action),
                    hex(sj.action),
                )
    jp_dur = len(jp_out) - start_jp_len
    delta = jp_dur - us_dur
    print(
        f"[{name}] stars={stars0}->{sj.stars} (+{sj.stars-stars0}) jp_dur={jp_dur}f vs us={us_dur}f (delta={delta:+d}f) "
        f"end=L{sj.level}A{sj.area} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x} rng=0x{sj.rng:04x}\n"
        f"  first_diff(>5u)={first_big} dlgs_synced={ls.dialogs_synced}",
        flush=True,
    )
    return jp_out, delta, sj.stars - stars0


def main():
    gen_us = jp_core.SM64GameGenerator.from_file(US_ROM)
    gen_jp = jp_core.SM64GameGenerator.from_file(JP_ROM)
    _, us_pads = jp_core.load_m64(US_M64)

    # 1. V075 THI:S2 directly from chain/v074.m64 (ALREADY on L13A2 Act Select!)
    _, p74 = jp_core.load_m64(f"{CHAIN}/v074.m64")
    g74 = gen_jp.create_game()
    for p in p74: g74.step_game(p)
    run_lockstep_probe("V075_THI_S2 (from v074)", gen_us, us_pads, 92660, 93180, gen_jp, g74, p74)

    # 2. V087 WDW:S3 from runs/hub_matrix/scout-3/2f_thi_to_wdw.m64 (stop at exact first L11A2 Act Select!)
    _, p_wdw = jp_core.load_m64("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/hub_matrix/scout-3/2f_thi_to_wdw.m64")
    g_wdw = gen_jp.create_game(); sj_w = jp_core.FastState(g_wdw, jp_core.JP)
    p_wdw_pre = []
    for i, p in enumerate(p_wdw):
        g_wdw.step_game(p); p_wdw_pre.append(p)
        if i >= 134368 and sj_w.level == 11 and sj_w.area == 2:
            break
    run_lockstep_probe("V087_WDW_S3 (from 2f_thi_to_wdw@L11A2)", gen_us, us_pads, 106258, 107176, gen_jp, g_wdw, p_wdw_pre)

    # 4. V080 THI:S6 Wiggler from chain/v078.m64 -> walk south into thi_tiny (-4682,1306,3064) -> L13A2!
    _, p78 = jp_core.load_m64(f"{CHAIN}/v078.m64")
    g78 = gen_jp.create_game(); sj78 = jp_core.FastState(g78, jp_core.JP)
    for p in p78: g78.step_game(p)
    p78_pre = list(p78)
    for t in range(400):
        if sj78.level == 13 and sj78.area == 2:
            print(f"  [V080 entry] hit L13A2 at +{t}f pos=({sj78.pos[0]:.1f},{sj78.pos[1]:.1f},{sj78.pos[2]:.1f})", flush=True)
            break
        if sj78.action == 0x00001327 or sj78.dialog != -1:
            p = GamePad(0x8000 if t % 2 == 0 else 0, 0, 0)
        else:
            btn = 0x8000 if (sj78.pos[2] > 2600 and t % 16 < 6) else 0
            p = steer(sj78, -4682.0, 3150.0, btn=btn, mag=80.0)
        g78.step_game(p); p78_pre.append(p)
    if sj78.level == 13 and sj78.area == 2:
        run_lockstep_probe("V080_THI_S6_Wiggler (from v078)", gen_us, us_pads, 99260, 100625, gen_jp, g78, p78_pre)

    # 5. V079 THI:S5 from chain/v078.m64 -> walk north into thi_huge (-5255,1306,-3241) -> L13A2!
    g78b = gen_jp.create_game(); sj78b = jp_core.FastState(g78b, jp_core.JP)
    for p in p78: g78b.step_game(p)
    p78b_pre = list(p78)
    for t in range(500):
        if sj78b.level == 13 and sj78b.area == 2:
            print(f"  [V079 entry] hit L13A2 at +{t}f pos=({sj78b.pos[0]:.1f},{sj78b.pos[1]:.1f},{sj78b.pos[2]:.1f})", flush=True)
            break
        if sj78b.action == 0x00001327 or sj78b.dialog != -1:
            p = GamePad(0x8000 if t % 2 == 0 else 0, 0, 0)
        else:
            tx, tz = (-4800.0, -3450.0) if sj78b.pos[2] < -2000 else (-4750.0, -2400.0)
            btn = 0x8000 if (sj78b.pos[2] < -2600 and t % 16 < 6) else 0
            p = steer(sj78b, tx, tz, btn=btn, mag=80.0)
        g78b.step_game(p); p78b_pre.append(p)
    if sj78b.level == 13 and sj78b.area == 2:
        run_lockstep_probe("V079_THI_S5 (from v078)", gen_us, us_pads, 98134, 98995, gen_jp, g78b, p78b_pre)


if __name__ == "__main__":
    main()
