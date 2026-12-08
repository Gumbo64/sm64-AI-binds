#!/usr/bin/env python3
"""1T (nice -n 10) Build verified ZERO-RAM-EDIT seed_v2_in_mgr_c70.m64 (c=70 INSIDE MGR!)
From seed_v2_after_obj78_c63.m64 (c=63 in East Yard):
  1. Walk north along East Yard -> kill obj[80] (3150, 100, 398, coin 115) (+5c -> 68c!)
  2. Walk south to (3283, 0, 2342) -> LockstepSession(36617..36645) over East Wall grabbing obj[36] Red (+2c -> 70c!)
  3. Drop down Open Pit (2643, 0, 1604) / (2116, -2427, 869) -> East MGR Door (1587, -2457, 205) -> INSIDE MGR (c=70)!
Then kill Mr. I (-1100, -2372, 1100) (+5c -> 75c!) while MGR Boos spawn -> save seed_v2_mgr_active_c75.m64!
"""
from __future__ import annotations

import ctypes
import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as C
from build_mgr_c70_seed import stick_toward, read_obj, kill_boo_gp
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-3/v027_bbh_100c")
A, B, Z = 0x8000, 0x4000, 0x2000


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, p_seed = C.load_m64(os.path.join(OUT_DIR, "seed_v2_after_obj78_c63.m64"))
    _, us_all = C.load_m64(C.US_M64)

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in p_seed: gj.step_game(p)
    pads = []

    def walk_to(tx, tz, tol=100.0, max_f=160, jump_stuck=True):
        prev = sj.pos
        stuck = 0
        for f in range(max_f):
            if math.hypot(sj.pos[0] - tx, sj.pos[2] - tz) < tol:
                return True
            if math.dist(sj.pos, prev) < 3.5: stuck += 1
            else: stuck = 0
            prev = sj.pos
            sx, sy = stick_toward(sj, tx, tz)
            btn = 0
            if jump_stuck and stuck >= 3 and sj.action in (0x04000440, 0x0c400201, 0x04000443):
                btn = A; stuck = 0
            elif sj.action == 0x00880456:
                btn = A
            p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
        return False

    # 1. Go north past fence (3550, 1260) -> (3250, 520) -> kill obj[80] (+5c -> 68c)!
    walk_to(3550, 1260, 130, 90)
    walk_to(3500, 850, 140, 90)
    walk_to(3250, 500, 140, 90)
    ok80 = kill_boo_gp(gj, sj, pads, 80, 115, 68, 160)
    print(f"1. obj[80]: ok={ok80} +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    if not ok80:
        return

    # 2. Return south via (3500, 950) -> (3530, 1350) -> (3283, 2342)!
    walk_to(3500, 950, 140, 90)
    walk_to(3530, 1450, 140, 100)
    walk_to(3283, 2342, 35, 110)
    print(f"2. Back at East Yard: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})", flush=True)

    # 3. Hand off to LockstepSession(36617..36645) to cross wall & grab obj[36] (+2c -> 70c)!
    gu = us_gen.create_game(); su = C.FastState(gu, C.US)
    for i in range(36617): gu.step_game(us_all[i])
    ls_out = []
    s = C.LockstepSession(gu, 36617, gj, us_all, jp_pads_out=ls_out, prev_jp_btn=pads[-1].button, jp_gen=jp_gen)
    while s.u_idx < 36655 and len(ls_out) < 55:
        s.step_once()
        if sj.pos[1] < -500: break
    pads.extend(ls_out)
    print(f"3. After wall/obj36: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) act=0x{sj.action:08x}", flush=True)

    # 4. If on ledge (y ~ 0, around (2500, 0, 1777)), walk into Open Pit (2643, 0, 1604) -> dive onto dry Basement (2100, -2457, 820) -> East MGR Door (1587, -2457, 205) -> INSIDE MGR!
    if sj.pos[1] > -200:
        walk_to(2643, 1604, 80, 90, jump_stuck=False)
        print(f"4a. At shaft: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    # Fall down shaft steering toward dry Basement floor (1950, -2457, 650)!
    dived = False
    for f in range(220):
        if sj.pos[1] < -2400 and sj.pos[0] < 1300:
            break
        if sj.pos[1] < -2650:
            print(f"  Hit water! pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
            break
        if sj.pos[1] > -2350:
            sx, sy = stick_toward(sj, 1950.0, 650.0)
            btn = 0
            if not dived and sj.pos[1] < -1100 and (sj.action & 0x00000800):
                btn = B; dived = True
        else:
            # On dry Basement floor (y=-2457)! Walk to (1720, 205) then push into East MGR Door (1587, 205)!
            if sj.pos[0] > 1750:
                sx, sy = stick_toward(sj, 1700.0, 205.0)
            else:
                sx, sy = stick_toward(sj, 1300.0, 200.0)
            btn = A if sj.action in (0x00880456, 0x00000479) else 0
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)

    print(f"4b. Basement/MGR: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) act=0x{sj.action:08x}", flush=True)
    if sj.pos[1] < -2400 and sj.pos[0] < 1300:
        out_p = os.path.join(OUT_DIR, f"seed_v2_in_mgr_c{sj.coins}.m64")
        C.save_m64(out_p, hdr_jp, p_seed + pads)
        print(f"*** SAVED INSIDE MGR: {out_p} (len={len(p_seed)+len(pads)}, c={sj.coins})!! ***", flush=True)


if __name__ == "__main__":
    main()
