#!/usr/bin/env python3
"""1T (nice -n 10) Fast c=75 Active-MGR Builder (NO obj[80], fast long-jumps/dives!)
From seed_v2_after_obj78_c63.m64 (len=37,921, c=63 in East Yard):
  1. Approach (3283, 2342) cleanly from north -> LockstepSession(36617) -> grab obj[36] (+2c -> 65c!)
     (SKIPS obj[80] completely: -500f saved vs seed_v2_mgr_active_c80!)
  2. Fast dive-rollout / long-jump through Foyer -> Door[23] -> p_trim[41131:41891] Backyard +10c (65 -> 75c!)
  3. Fast long-jump / dive-rollout around West Side -> West Shed Door -> West Elevator -> Basement -> Door[4] -> Door[0] -> Active MGR (c=75)!
"""
from __future__ import annotations

import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as C
from build_mgr_c70_seed import stick_toward
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-3/v027_bbh_100c")
A, B, Z = 0x8000, 0x4000, 0x2000


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, p_seed = C.load_m64(os.path.join(OUT_DIR, "seed_v2_after_obj78_c63.m64"))
    _, p_trim = C.load_m64(os.path.join(BASE, "runs/old_star_opt/tas120-explorer/v027_m1/v027_fast30_32star_trim.m64"))
    _, us_all = C.load_m64(C.US_M64)

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in p_seed: gj.step_game(p)
    pads = []

    def move_to(tx, tz, tol=120.0, max_f=180, fast_lj=False, jump_stuck=True):
        prev = sj.pos; stuck = 0; z_next = False
        for f in range(max_f):
            d = math.hypot(sj.pos[0] - tx, sj.pos[2] - tz)
            if d < tol:
                return True
            if math.dist(sj.pos, prev) < 3.5: stuck += 1
            else: stuck = 0
            prev = sj.pos
            sx, sy = stick_toward(sj, tx, tz)
            btn = 0
            if sj.action in (0x1320, 0x1321):
                sx, sy, btn = 0, 0, 0; z_next = False
            elif sj.action == 0x00880456:
                btn = A; z_next = False
            elif z_next:
                btn = Z | A; z_next = False
            elif fast_lj and d > 420.0 and sj.action == 0x04000440 and (f % 18 == 6):
                btn = Z; z_next = True
            elif jump_stuck and stuck >= 3 and sj.action in (0x04000440, 0x0c400201, 0x04000443):
                btn = A; stuck = 0
            p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
        return False

    # 1. Stay east of pit (x=3440) down to z=2342, then step west to (3300, 2342) -> LockstepSession(36617) over East Wall!
    move_to(3440, 2180, 45, 50, False, False)
    move_to(3440, 2342, 45, 50, False, False)
    move_to(3283, 2342, 22, 60, False, False)
    print(f"1a. At East Wall staging: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})", flush=True)

    gu = us_gen.create_game()
    for i in range(36617): gu.step_game(us_all[i])
    ls_out = []
    s = C.LockstepSession(gu, 36617, gj, us_all, jp_pads_out=ls_out, prev_jp_btn=pads[-1].button, jp_gen=jp_gen)
    while s.u_idx < 36655 and len(ls_out) < 55:
        s.step_once()
        if sj.pos[1] < -500: break
    pads.extend(ls_out)
    print(f"1b. Over East Wall: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    if sj.pos[1] < -200:
        print("Fell in pit! Retrying from slightly further north..."); return

    # Grab obj[36] (+2c -> 65c) -> south wall pit bypass -> Door[14] -> Foyer -> Door[23]!
    move_to(2856, 2144, 60, 80, False, True)
    print(f"1c. obj[36]: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    move_to(2879, 2400, 80, 70, False, False)
    move_to(2160, 2400, 90, 90, False, False)
    move_to(2160, 1459, 90, 100, False, False)
    move_to(1850, 1459, 120, 140, False, False)  # Door[14] -> Foyer
    move_to(120, 640, 100, 140, True, False)     # Long-jump across Foyer!
    for _ in range(100):
        if sj.action in (0x1320, 0x1321): break
        sx, sy = stick_toward(sj, -250.0, 640.0)
        p = GamePad(0, sx, sy); gj.step_game(p); pads.append(p)
    for _ in range(70):
        if sj.action not in (0x1320, 0x1321): break
        p = GamePad(0, 0, 0); gj.step_game(p); pads.append(p)
    print(f"2a. Door[23] exit: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})", flush=True)

    # 2. Replay p_trim[41131:41891] -> Backyard +10c (65 -> 75c!!)!
    for i in range(41131, 41891):
        p = p_trim[i]; gj.step_game(p); pads.append(p)
    print(f"2b. Backyard +10c: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    if sj.coins < 75:
        print(f"Only got {sj.coins}c!"); return

    # 3. FAST long-jump around West Side -> West Shed Door -> West Elevator -> Basement -> Door[4] -> Door[0] -> Active MGR!
    for desc, tx, tz, tol, mf, flj, js in [
        ("W1", -1089, -2685, 220, 100, True, True),
        ("W2", -2625, -1979, 220, 100, True, True),
        ("W3", -2850,  -111, 220, 100, False, True),
        ("W4", -2850,  1765, 220, 100, True, True),
        ("W5", -2495,  3624, 220, 100, True, True),
        ("W_door_pre", -2146, 4480, 110, 90, False, False),
        ("W_door_in",  -2500, 4880, 140, 140, False, False),
        ("W_elev",     -3021, 4980, 130, 110, False, False),
    ]:
        ok = move_to(tx, tz, tol, mf, flj, js)
        if not ok:
            print(f"  WARN {desc} ok={ok} +{len(pads)}f pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})")
    for f in range(160):
        if sj.pos[1] < -2400: break
        sx, sy = stick_toward(sj, -2850.0, 5050.0)
        p = GamePad(0, sx, sy); gj.step_game(p); pads.append(p)
    for desc, tx, tz, tol, mf, flj in [
        ("B1", -1487, 4928, 180, 100, True),
        ("B2_pre", 0, 4850, 120, 100, True),
        ("B_door4", 0, 4300, 140, 140, False),
        ("B_hall", 0, 2350, 140, 120, True),
        ("B_door0", 0, 1750, 140, 140, False),
        ("MGR_trig", -550, 1400, 180, 90, False),
    ]:
        move_to(tx, tz, tol, mf, flj, False)

    print(f"3. ACTIVE MGR: +{len(pads)}f len={len(p_seed)+len(pads)} (saved {40788-(len(p_seed)+len(pads)):+d}f vs c80!) c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    if sj.pos[1] < -2350 and sj.pos[2] < 1800 and sj.coins >= 75:
        out_p = os.path.join(OUT_DIR, f"seed_v2_mgr_active_c{sj.coins}_fast.m64")
        C.save_m64(out_p, hdr_jp, p_seed + pads)
        print(f"*** SAVED {out_p} (len={len(p_seed)+len(pads)}, c={sj.coins}, {time.time()-t0:.1f}s)!! ***", flush=True)


if __name__ == "__main__":
    main()
