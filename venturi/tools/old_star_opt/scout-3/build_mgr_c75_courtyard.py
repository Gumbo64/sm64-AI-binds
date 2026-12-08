#!/usr/bin/env python3
"""1T (nice -n 10) Deterministic Ship-First Builder -> seed_v2_mgr_active_c75.m64 (c=75 INSIDE ACTIVE MGR!)
From seed_v2_after_obj78_c63.m64 (c=63 in East Yard):
  1. Kill obj[80] (+5c -> 68c)
  2. Cross East Wall via LockstepSession(36617) -> grab obj[36] (+2c -> 70c) inside East Room!
  3. Exit East Room via Door (2099, 0, 1459) -> Foyer -> Front Door (589, 0, 2189) -> Courtyard!
  4. Kill Courtyard Mr. I obj[50] (3419, -204, 5022) (+5c -> 75c!)
  5. Return via Front Door (589, 0, 2189) -> Foyer -> East Door (2099, 0, 1459) -> Jump-dive East Shaft (2643, 0, 1604)
     -> Dry Basement (2050, -2457, 869) -> East MGR Door (1587, -2457, 205) -> INSIDE MGR (c=75!)
  6. Walk into MGR BooManager trigger -> save seed_v2_mgr_active_c75.m64!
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
from build_mgr_c70_seed import stick_toward, read_obj
from build_in_mgr_c75 import find_coin_near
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

    def walk_to(tx, tz, tol=100.0, max_f=180, jump_stuck=True):
        prev = sj.pos; stuck = 0
        for f in range(max_f):
            if math.hypot(sj.pos[0] - tx, sj.pos[2] - tz) < tol:
                return True
            if math.dist(sj.pos, prev) < 3.5: stuck += 1
            else: stuck = 0
            prev = sj.pos
            sx, sy = stick_toward(sj, tx, tz)
            btn = 0
            if sj.action in (0x1320, 0x1321): sx, sy, btn = 0, 0, 0
            elif sj.action == 0x00880456: btn = A
            elif jump_stuck and stuck >= 3 and sj.action in (0x04000440, 0x0c400201, 0x04000443):
                btn = A; stuck = 0
            p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
        return False

    # 1. Kill obj[80] (+5c -> 68c)
    walk_to(3530, 1300, 120, 80)
    walk_to(3220, 1100, 140, 100)
    walk_to(3150, 520, 100, 100)
    for f in range(130):
        if sj.coins >= 68: break
        bx, by, bz, ba = read_obj(sj, 80)
        cx, cy, cz, ca = read_obj(sj, 115)
        coin_loose = (ba >= 3 or ca >= 1)
        tx, tz = (cx, cz) if coin_loose else (bx, bz)
        d = math.hypot(tx - sj.pos[0], tz - sj.pos[2])
        sx, sy = stick_toward(sj, tx, tz)
        btn = 0
        if not coin_loose:
            if d < 160 and sj.pos[1] < 20.0 and sj.action not in (0x018008a9, 0x008008a9): btn = A
            elif sj.pos[1] > 70.0 and d < 140: btn = Z
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    print(f"1. obj[80]: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)

    # 2. Return to (3283, 2342) -> Lockstep wall -> grab obj[36] (+2c -> 70c) while staying on East Room 1F (NOT falling in pit)!
    walk_to(3220, 1150, 130, 90)
    walk_to(3530, 1350, 130, 90)
    walk_to(3283, 2342, 35, 120)
    gu = us_gen.create_game()
    for i in range(36617): gu.step_game(us_all[i])
    ls_out = []
    s = C.LockstepSession(gu, 36617, gj, us_all, jp_pads_out=ls_out, prev_jp_btn=pads[-1].button, jp_gen=jp_gen)
    while s.u_idx < 36655 and len(ls_out) < 55:
        s.step_once()
        if sj.pos[1] < -500: break
    pads.extend(ls_out)
    # Grab obj[36] (2856, 50, 2144) staying east/south of shaft (2643, 1604)!
    walk_to(2856, 2144, 60, 80, jump_stuck=True)
    print(f"2. East Room + obj[36]: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)

    # 3. Stay along south wall (z=2400) -> west wall (x=2160) -> Door (2099, 0, 1459) -> Foyer -> Front Door (589, 0, 2189)!
    walk_to(2879, 2400, 80, 80, jump_stuck=False)
    walk_to(2160, 2400, 90, 90, jump_stuck=False)
    walk_to(2160, 1459, 90, 100, jump_stuck=False)
    walk_to(1850, 1459, 120, 140, jump_stuck=False)  # Door East -> Foyer!
    print(f"3a. Foyer: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    walk_to(650, 1850, 120, 110, jump_stuck=False)
    walk_to(589, 2400, 120, 150, jump_stuck=False)  # Front Door -> Courtyard!
    print(f"3b. Courtyard: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)

    # 4. Walk along south courtyard (z=5900 -> x=-2369) to Boo obj[48] (-2369, -204, 5184) and GP-kill (+5c -> 75c)!
    walk_to(660, 5340, 180, 150)
    walk_to(-1200, 5950, 180, 160)
    walk_to(-2369, 5950, 180, 160)
    walk_to(-2369, 5220, 140, 120)
    print(f"4a. Near Boo obj[48]: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) o48={tuple(round(x,0) for x in read_obj(sj,48))}", flush=True)
    for f in range(180):
        if sj.coins >= 75: break
        bx, by, bz, ba = read_obj(sj, 48)
        cp = find_coin_near(sj, bx, bz, -350, 200, 700)
        coin_loose = (ba >= 3 or cp is not None)
        tx, tz = (cp[0], cp[2]) if cp else (bx, bz)
        d = math.hypot(tx - sj.pos[0], tz - sj.pos[2])
        sx, sy = stick_toward(sj, tx, tz)
        btn = 0
        if not coin_loose:
            if d < 160 and sj.pos[1] < -170.0 and sj.action not in (0x018008a9, 0x008008a9): btn = A
            elif sj.pos[1] > -120.0 and d < 140: btn = Z
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    print(f"4b. After Boo obj[48]: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    if sj.coins < 75: return

    # 5. Return via south courtyard -> Front Door (589, 0, 2189) -> Foyer -> East Door (2099, 0, 1459) -> Jump-dive East Shaft -> Inside MGR (c=75)!
    walk_to(-2369, 5950, 180, 120)
    walk_to(-1200, 5950, 180, 140)
    walk_to(660, 5340, 200, 180)
    walk_to(658, 2500, 120, 160)
    walk_to(589, 1750, 120, 150, jump_stuck=False)  # Front Door!
    walk_to(1850, 1459, 120, 130, jump_stuck=False)
    walk_to(2350, 1459, 120, 150, jump_stuck=False)  # East Door!
    print(f"5a. Back in East Room: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    # Walk slightly south/east of shaft then jump-dive NW down East Shaft (2643, 0, 1604) -> (2050, -2457, 869)!
    walk_to(2720, 1740, 90, 80, jump_stuck=False)
    for f in range(50):
        if sj.pos[1] < -100: break
        sx, sy = stick_toward(sj, 2550.0, 1500.0)
        btn = A if (math.hypot(sj.pos[0]-2680, sj.pos[2]-1680) < 160 and sj.action == 0x04000440) else 0
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
        if btn == A:
            sx, sy = stick_toward(sj, 2050.0, 869.0)
            p = GamePad(B, sx, sy); gj.step_game(p); pads.append(p)
            break
    dived = False
    for f in range(260):
        if sj.pos[1] < -2400 and sj.pos[0] < 1300 and sj.action not in (0x1320, 0x1321): break
        if sj.pos[1] > -2350:
            sx, sy = stick_toward(sj, 2000.0, 869.0)
            btn = B if (not dived and sj.pos[1] < -800 and (sj.action & 0x00000800) and sj.action != 0x0188088a) else 0
            if btn == B: dived = True
        elif sj.pos[1] < -2520:
            sx, sy = stick_toward(sj, 1850.0, 869.0)
            btn = A if (f % 3 == 0) else 0
        else:
            sx, sy = stick_toward(sj, 1680.0, 205.0) if sj.pos[0] > 1750 else stick_toward(sj, 1150.0, 205.0)
            btn = A if sj.action in (0x00880456, 0x00000479) else 0
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)

    print(f"5b. INSIDE MGR: +{len(pads)}f len={len(p_seed)+len(pads)} c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    if sj.pos[1] < -2400 and sj.pos[0] < 1300 and sj.coins >= 75:
        out_p = os.path.join(OUT_DIR, f"seed_v2_in_mgr_c{sj.coins}.m64")
        C.save_m64(out_p, hdr_jp, p_seed + pads)
        print(f"*** SAVED {out_p} (len={len(p_seed)+len(pads)}, c={sj.coins})!! ***", flush=True)
        for tx, tz in [(600, 900), (-400, 900), (-750, 750)]:
            walk_to(tx, tz, 160, 120, jump_stuck=False)
        out_act = os.path.join(OUT_DIR, f"seed_v2_mgr_active_c{sj.coins}.m64")
        C.save_m64(out_act, hdr_jp, p_seed + pads)
        print(f"*** SAVED ACTIVE MGR: {out_act} (len={len(p_seed)+len(pads)}, c={sj.coins})!! ({time.time()-t0:.1f}s) ***", flush=True)


if __name__ == "__main__":
    main()
