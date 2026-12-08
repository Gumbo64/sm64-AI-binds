#!/usr/bin/env python3
"""1T (nice -n 10) Ship-First Builder: seed_v2_in_mgr_c75.m64 (c=75 INSIDE MGR!)
From seed_v2_l4idle_c58_ef+92_w0+2gp+w20.m64 (len=37,820, c=58 at East Tilter (2691.6, 761.9, 2101.4)):
  1. Walk west through Door obj[10] (2099, 819, 1818) -> 2F Balcony -> Door obj[19] (1613, 819, -50)
     -> kill Boo obj[51] (1640, 840, -733) (+5c -> 63c!)
  2. Return through Door obj[19] -> Door obj[10] -> East Yard -> kill obj[78] (+5c -> 68c!)
     -> kill obj[80] (+5c -> 73c!) -> grab obj[36] Red (+2c -> 75c!) -> East Shaft -> East MGR Door -> INSIDE MGR (c=75!)
  3. Trigger MGR BooManager so MGR Boos are active -> save seed_v2_mgr_active_c75.m64!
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
from build_mgr_c70_seed import stick_toward, read_obj
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-3/v027_bbh_100c")
A, B, Z = 0x8000, 0x4000, 0x2000


def find_coin_near(sj, tx, tz, y_lo, y_hi, rad=600.0):
    for idx in range(240):
        a = sj.base + C.JP["gObjectPool"] + idx * 0x260
        af = ctypes.c_uint16.from_address(a + 0x74).value
        if not (af & 1): continue
        it = ctypes.c_uint32.from_address(a + 0x130).value
        if it == 0x10:
            ox = ctypes.c_float.from_address(a + 0xA0).value
            oy = ctypes.c_float.from_address(a + 0xA4).value
            oz = ctypes.c_float.from_address(a + 0xA8).value
            if y_lo <= oy <= y_hi and math.hypot(ox - tx, oz - tz) < rad:
                return (ox, oy, oz)
    return None


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, p_seed = C.load_m64(os.path.join(OUT_DIR, "seed_v2_l4idle_c58_ef+92_w0+2gp+w20.m64"))
    _, us_all = C.load_m64(C.US_M64)

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    # Branch at f=37,783 (flat 2F Coffin Room floor (3190, 819, 962), c=56!) so Mario NEVER falls off East Tilter!
    p_seed = p_seed[:37784]
    for p in p_seed: gj.step_game(p)
    print(f"Start f={len(p_seed)} c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    pads = []

    def walk_to(tx, tz, tol=100.0, max_f=160, jump_stuck=True):
        prev = sj.pos; stuck = 0
        for f in range(max_f):
            if math.hypot(sj.pos[0] - tx, sj.pos[2] - tz) < tol:
                return True
            if math.dist(sj.pos, prev) < 3.5: stuck += 1
            else: stuck = 0
            prev = sj.pos
            sx, sy = stick_toward(sj, tx, tz)
            btn = 0
            if sj.action in (0x00001320, 0x00001321):
                sx, sy, btn = 0, 0, 0
            elif sj.action == 0x00880456:
                btn = A
            elif jump_stuck and stuck >= 3 and sj.action in (0x04000440, 0x0c400201, 0x04000443):
                btn = A; stuck = 0
            p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
        return False

    def kill_boo(boo_idx, coin_idx, target_c, max_f=160):
        for f in range(max_f):
            if sj.coins >= target_c: return True
            bx, by, bz, ba = read_obj(sj, boo_idx)
            if coin_idx is not None:
                cx, cy, cz, ca = read_obj(sj, coin_idx)
                coin_loose = (ba >= 3 or ca >= 1)
                tx, tz = (cx, cz) if coin_loose else (bx, bz)
            else:
                cp = find_coin_near(sj, bx, bz, sj.pos[1] - 200, sj.pos[1] + 400, 600)
                coin_loose = (ba >= 3 or cp is not None)
                tx, tz = (cp[0], cp[2]) if cp else (bx, bz)
            d = math.hypot(tx - sj.pos[0], tz - sj.pos[2])
            sx, sy = stick_toward(sj, tx, tz)
            btn = 0
            if not coin_loose:
                if d < 160 and abs(sj.pos[1] - by) < 120 and sj.action in (0x04000440, 0x0c400201, 0x04000443):
                    btn = A
                elif sj.pos[1] > by + 35 and d < 140 and (sj.action & 0x00000800):
                    btn = Z
            p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
        return sj.coins >= target_c

    # 1. From Coffin Room (3190, 819, 962) walk straight WEST through Door obj[16] (2099, 819, 486) -> Door obj[19] (1613, 819, -50)!
    walk_to(2550, 500, 120, 90, jump_stuck=True)
    walk_to(2200, 486, 90, 80, jump_stuck=False)
    walk_to(1850, 486, 120, 130, jump_stuck=False)  # pushes through Door obj[16] (2099, 819, 486)!
    print(f"1a. Past Door[16]: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    walk_to(1613, 200, 100, 80, jump_stuck=False)
    walk_to(1613, -250, 120, 130, jump_stuck=False)  # pushes through Door obj[19] (1613, 819, -50)!
    print(f"1b. Past Door[19]: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)

    # Kill Boo obj[51] (1640, 840, -733) (+5c -> 61c)!
    # Walk PAST obj[51] to (1640, -950) first so Mario clears any obstacle & can attack from behind!
    walk_to(1850, -550, 120, 70, jump_stuck=True)
    walk_to(1640, -950, 140, 80, jump_stuck=True)
    ok51 = kill_boo(51, None, 61, 180)
    print(f"1c. obj[51]: ok={ok51} +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) o51={tuple(round(x,0) for x in read_obj(sj,51))}", flush=True)
    if not ok51:
        return
    # Grab obj[32] (2600, 815, -380) (+2c -> 63c) right in the same room!
    walk_to(2100, -500, 140, 90, jump_stuck=True)
    walk_to(2600, -380, 60, 100, jump_stuck=True)
    print(f"1d. obj[32]: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)

    # 2. Return south through Door obj[19] (1613, 819, -50) -> Door obj[16] (2099, 819, 486) -> Red#4 (2674, 807, 2149) -> East Yard!
    walk_to(1613, -220, 100, 100, jump_stuck=True)
    walk_to(1613, 200, 120, 130, jump_stuck=False)
    walk_to(1950, 486, 90, 90, jump_stuck=False)
    walk_to(2400, 486, 120, 130, jump_stuck=False)
    print(f"2a. Back in Coffin Room: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    walk_to(2900, 1400, 140, 100, jump_stuck=True)
    walk_to(2674, 2149, 70, 110, jump_stuck=True)
    print(f"2b. Red#4 + East Tilter: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)

    # Jump/dive east off East Tilter into East Yard (3284, 0, 2342)!
    for f in range(60):
        if abs(sj.pos[1]) < 5.0 and sj.pos[0] > 3200:
            break
        sx, sy = stick_toward(sj, 3300.0, 2342.0)
        btn = A if (f == 10) else (B if f == 14 else (A if sj.action == 0x00880456 else 0))
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    print(f"2c. East Yard land: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)

    # Kill obj[78] (+5c)!
    c_now = sj.coins
    ok78 = kill_boo(78, 113, c_now + 5, 160)
    print(f"2d. obj[78]: ok={ok78} +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    if not ok78: return

    # Kill obj[80] (+5c)!
    walk_to(3530, 1300, 120, 90)
    walk_to(3220, 1100, 140, 100)
    walk_to(3150, 520, 100, 100)
    c_now = sj.coins
    ok80 = kill_boo(80, 115, c_now + 5, 160)
    print(f"2e. obj[80]: ok={ok80} +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    if not ok80: return

    # Return to (3283, 2342) -> Lockstep wall/obj36 (+2c -> 75c!) -> jump-dive down East Shaft -> East MGR Door -> INSIDE MGR!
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
    if sj.pos[1] > -200:
        for f in range(60):
            if sj.pos[1] < -100: break
            sx, sy = stick_toward(sj, 2600.0, 1550.0)
            btn = A if (math.hypot(sj.pos[0]-2680, sj.pos[2]-1680) < 160 and sj.action == 0x04000440) else 0
            p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
            if btn == A:
                sx, sy = stick_toward(sj, 2050.0, 869.0)
                p = GamePad(B, sx, sy); gj.step_game(p); pads.append(p)
                break
    dived = False
    for f in range(260):
        if sj.pos[1] < -2400 and sj.pos[0] < 1300 and sj.action not in (0x1320, 0x1321):
            break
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

    print(f"3. INSIDE MGR: +{len(pads)}f len={len(p_seed)+len(pads)} c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    if sj.pos[1] < -2400 and sj.pos[0] < 1300 and sj.coins >= 75:
        out_p = os.path.join(OUT_DIR, f"seed_v2_in_mgr_c{sj.coins}.m64")
        C.save_m64(out_p, hdr_jp, p_seed + pads)
        print(f"*** SAVED {out_p} (len={len(p_seed)+len(pads)}, c={sj.coins})!! ***", flush=True)
        # Walk toward MGR BooManager (-800, 800) until first MGR Boo spawns -> save active seed!
        for tx, tz in [(600, 900), (-400, 900), (-750, 750)]:
            walk_to(tx, tz, 160, 120, jump_stuck=False)
        out_act = os.path.join(OUT_DIR, f"seed_v2_mgr_active_c{sj.coins}.m64")
        C.save_m64(out_act, hdr_jp, p_seed + pads)
        print(f"*** SAVED ACTIVE MGR: {out_act} (len={len(p_seed)+len(pads)}, c={sj.coins})!! ({time.time()-t0:.1f}s) ***", flush=True)


if __name__ == "__main__":
    main()
