#!/usr/bin/env python3
"""1T (nice -n 10) Build ULTRA-FAST c=75 INSIDE ACTIVE MGR via East Shaft (ZERO Backyard, ZERO West Shed!)
From seed_v2_o135_c53_ef+62.m64 (c=51 at rel=1400 jumping out of Attic):
  1. Midair steer at rel=1400 straight onto BOTH Coffin Room blue coins obj[126] & obj[130] at (2935,819,500) (+10c -> 61c!! ~+0f!)
  2. Fast long-jump south along 2F East Balcony -> grab Red #4 obj[31] (2540,820,2174) (+2c -> 63c!!)
  3. Jump straight off 2F Balcony into East Yard -> kill obj[78] (3164,105,2531) (+5c -> 68c!)
  4. Fast long-jump north in East Yard -> kill obj[80] (3150,100,398, coin 115) (+5c -> 73c!)
  5. Fast long-jump south -> LockstepSession(36617) over East Wall grabbing obj[36] Red (+2c -> 75c!)
  6. Drop straight down East Shaft -> dive onto dry Basement floor -> East MGR Door -> INSIDE MGR (c=75!!)!
Expected len ~ 38,350..38,600 (-1,700..1,900f FASTER than seed_v2_mgr_active_c76_fast.m64 = 40,246!)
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
from build_mgr_c70_seed import stick_toward, kill_boo_gp
from sm64_binds import SM64GameGenerator, GamePad


def read_obj(sj, idx: int):
    a = sj.base + C.JP["gObjectPool"] + idx * 0x260
    af = ctypes.c_uint16.from_address(a + 0x74).value
    pos = (
        ctypes.c_float.from_address(a + 0xA0).value,
        ctypes.c_float.from_address(a + 0xA4).value,
        ctypes.c_float.from_address(a + 0xA8).value,
    )
    act = ctypes.c_int32.from_address(a + 0x14C).value
    tmr = ctypes.c_int32.from_address(a + 0x154).value
    beh = ctypes.c_uint32.from_address(a + 0x20C).value
    return af, pos, act, tmr, beh

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-3/v027_bbh_100c")
A, B, Z = 0x8000, 0x4000, 0x2000


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, p_base = C.load_m64(os.path.join(OUT_DIR, "seed_v2_o135_c53_ef+62.m64"))
    _, us_all = C.load_m64(C.US_M64)

    BRANCH = 36323 + 1400  # f=37723, Mario in midair at (2620, 1804, 574), c=51!
    p_prefix = p_base[:BRANCH]

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in p_prefix: gj.step_game(p)
    pads = []

    def move_to(tx, tz, tol=110.0, max_f=160, fast_lj=False, jump_stuck=True, stop_y_lt=None):
        prev = sj.pos; stuck = 0; z_next = False
        for f in range(max_f):
            if stop_y_lt is not None and sj.pos[1] < stop_y_lt:
                return True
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
            elif fast_lj and d > 380.0 and sj.action == 0x04000440 and (f % 16 == 4):
                btn = Z; z_next = True
            elif jump_stuck and stuck >= 3 and sj.action in (0x04000440, 0x0c400201, 0x04000443):
                btn = A; stuck = 0
            p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
        return False

    # 1. Midair steer right onto obj[126] & obj[130] (~(2935, 819, 500)) until c == 61!
    for f in range(85):
        if sj.coins >= 61:
            break
        # Pick whichever of obj[126], obj[130] is still active!
        tx, tz = 2935.0, 500.0
        for idx in (126, 130):
            af, pos, act, tmr, beh = read_obj(sj, idx)
            if (af & 1) and beh == 0x7f5380:
                tx, tz = pos[0], pos[2]
                break
        sx, sy = stick_toward(sj, tx, tz)
        btn = A if sj.action == 0x00880456 else 0
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    print(f"1. Both Coffin Blue Coins: +{len(pads)}f (len={BRANCH+len(pads)}) c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) act=0x{sj.action:08x}", flush=True)
    if sj.coins < 61:
        print("Failed to grab both Coffin blue coins!"); return

    # 2. Fast move south along 2F East Balcony -> Red #4 (2540, 820, 2174) (+2c -> 63c!)
    for tx, tz, tol, mf in [
        (3220, 820, 100, 65),
        (3220, 1250, 120, 65),
        (3040, 1650, 120, 65),
        (2790, 1970, 120, 65),
    ]:
        move_to(tx, tz, tol, mf, fast_lj=False, jump_stuck=True)
    for f in range(80):
        if sj.coins >= 63: break
        af, pos, act, tmr, beh = read_obj(sj, 31)
        tx, tz = (pos[0], pos[2]) if (af & 1) else (2540.0, 2174.0)
        sx, sy = stick_toward(sj, tx, tz)
        btn = A if (sj.action == 0x00880456 or f % 20 == 14) else 0
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    print(f"2. Red #4 (c=63!): +{len(pads)}f (len={BRANCH+len(pads)}) c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    if sj.coins < 63:
        print("Failed Red #4!"); return

    # 3. Walk to (2695, 2095) on East Tilter -> JUMP (A) east at z=2100 -> midair B-DIVE at x>2945, y<650 (EXACT US u=36588!) -> East Yard (3320, 0, 2320)!
    move_to(2695, 2095, 45, 45, fast_lj=False, jump_stuck=False)
    jumped = False
    dived = False
    for f in range(95):
        if sj.pos[0] > 3270 and -10.0 <= sj.pos[1] < 35.0:
            break
        sx, sy = stick_toward(sj, 3450.0, 2400.0 if dived else 2100.0)
        btn = 0
        if not jumped and sj.pos[0] > 2690 and sj.action in (0x04000440, 0x0c400201, 0x04000443, 0x04000442):
            btn = A; jumped = True
        elif not dived and sj.pos[0] > 2945 and sj.pos[1] < 650 and (sj.action & 0x00000800):
            btn = B; dived = True
        elif sj.action == 0x00880456:
            btn = A
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    print(f"3a. Landed East Yard: +{len(pads)}f (len={BRANCH+len(pads)}) c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) act=0x{sj.action:08x}", flush=True)
    if sj.pos[1] > 100 or sj.pos[1] < -20 or sj.pos[0] < 3250:
        print("Did not land in East Yard!"); return

    # Find obj[78]'s coin index (usually 114 or dynamic, let's check both 78 kill + active blue coin scan!)
    def kill_boo_anycoin(boo_idx: int, target_c: int, max_f: int = 160, min_x: float = -9999.0) -> bool:
        # First approach and ground-pound boo_idx, then grab ANY nearby beh=0x7f5380 blue coin!
        for f in range(max_f):
            if sj.coins >= target_c:
                return True
            af, bp, bact, btmr, bbeh = read_obj(sj, boo_idx)
            # Check if a loose blue coin (beh=0x7f5380) is active within 750u!
            coin_pos = None
            pool = sj.base + C.JP["gObjectPool"]
            for idx in range(240):
                a = pool + idx * 0x260
                caf = ctypes.c_uint16.from_address(a + 0x74).value
                if not (caf & 1): continue
                cbeh = ctypes.c_uint32.from_address(a + 0x20C).value
                if cbeh == 0x007f5380:
                    cx = ctypes.c_float.from_address(a + 0xA0).value
                    cy = ctypes.c_float.from_address(a + 0xA4).value
                    cz = ctypes.c_float.from_address(a + 0xA8).value
                    if math.dist(sj.pos, (cx, cy, cz)) < 750.0:
                        coin_pos = (cx, cy, cz)
                        break
            if coin_pos is not None:
                sx, sy = stick_toward(sj, max(coin_pos[0], min_x), coin_pos[2])
                btn = A if sj.action == 0x00880456 else 0
                p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
                continue
            if not (af & 1):
                p = GamePad(0, 0, 0); gj.step_game(p); pads.append(p)
                continue
            tx = max(bp[0], min_x)
            d = math.hypot(bp[0] - sj.pos[0], bp[2] - sj.pos[2])
            if d < 160.0 and sj.pos[1] < 15.0 and sj.action not in (0x018008a9, 0x008008a9):
                sx, sy = stick_toward(sj, tx, bp[2])
                btn = A
            elif sj.pos[1] > 75.0 and d < 150.0 and (sj.action & 0x00000800) and sj.action != 0x008008a9:
                sx, sy = 0, 0
                btn = Z  # Ground pound!
            else:
                sx, sy = stick_toward(sj, tx, bp[2])
                btn = A if sj.action == 0x00880456 else 0
            p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
        return sj.coins >= target_c

    # Wait/walk east to (3380, 2450) on safe East Yard ground so obj[78] floats east over solid floor!
    move_to(3380, 2450, 60, 40, fast_lj=False, jump_stuck=False)
    ok78 = kill_boo_anycoin(78, 68, 170, min_x=3350.0)
    print(f"3b. obj[78]: ok={ok78} +{len(pads)}f (len={BRANCH+len(pads)}) c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    if not ok78:
        return

    # 4. Fast clean open-corridor path north in East Yard (x=3450..3480 avoids fence!) -> kill obj[80] (+5c -> 73c)!
    move_to(3450, 1850, 100, 60, fast_lj=False, jump_stuck=False)
    move_to(3480, 1300, 110, 65, fast_lj=False, jump_stuck=False)
    move_to(3375, 1000, 110, 55, fast_lj=False, jump_stuck=False)
    move_to(3320, 620, 120, 65, fast_lj=False, jump_stuck=False)
    # Lure obj[80] south (back turned so it drops to y~55 & chases Mario!) then ground-pound it!
    for f in range(30):
        af, bp, bact, btmr, bbeh = read_obj(sj, 80)
        if math.hypot(bp[0] - sj.pos[0], bp[2] - sj.pos[2]) < 150.0 and bp[1] < 75.0:
            break
        sx, sy = stick_toward(sj, 3300.0, 920.0)
        p = GamePad(0, sx, sy); gj.step_game(p); pads.append(p)
    print(f"  Before obj[80] GP: obj80={read_obj(sj, 80)} M=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) +{len(pads)}f", flush=True)
    ok80 = kill_boo_anycoin(80, 73, 180)
    print(f"4. obj[80]: ok={ok80} +{len(pads)}f (len={BRANCH+len(pads)}) c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) obj80={read_obj(sj, 80)}", flush=True)
    if not ok80:
        return

    # 5. Fast return south along open corridor (3375, 1000) -> (3480, 1350) -> (3440, 2342) -> (3283, 2342)!
    move_to(3375, 1000, 120, 65, fast_lj=False, jump_stuck=False)
    move_to(3480, 1450, 120, 65, fast_lj=False, jump_stuck=False)
    move_to(3440, 2342, 55, 95, fast_lj=False, jump_stuck=False)
    move_to(3283, 2342, 22, 65, fast_lj=False, jump_stuck=False)
    print(f"5a. East Wall stage: +{len(pads)}f (len={BRANCH+len(pads)}) c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})", flush=True)

    gu = us_gen.create_game()
    for i in range(36617): gu.step_game(us_all[i])
    ls_out = []
    s = C.LockstepSession(gu, 36617, gj, us_all, jp_pads_out=ls_out, prev_jp_btn=pads[-1].button, jp_gen=jp_gen)
    while s.u_idx < 36655 and len(ls_out) < 55:
        s.step_once()
        if sj.pos[1] < -500: break
    pads.extend(ls_out)
    print(f"5b. Over wall/obj36: +{len(pads)}f (len={BRANCH+len(pads)}) c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) act=0x{sj.action:08x}", flush=True)

    # If obj[36] not yet grabbed and Mario is on y~0 ledge, grab obj[36] first!
    if sj.coins < 75 and sj.pos[1] > -200:
        move_to(2856, 2144, 55, 70, False, True)
        print(f"5c. Grabbed obj[36]: +{len(pads)}f c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)

    # 6. Drop down East Shaft -> midair B dive onto dry Basement floor (1950, -2457, 650) -> East MGR Door (1587, -2457, 205) -> INSIDE MGR!
    if sj.pos[1] > -200:
        move_to(2643, 1604, 80, 90, False, False)
        print(f"6a. At East Shaft: +{len(pads)}f (len={BRANCH+len(pads)}) c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    dived = False
    for f in range(230):
        if sj.pos[1] < -2400 and sj.pos[0] < 1300:
            break
        if sj.pos[1] < -2650:
            print(f"  Hit water! pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
            break
        if sj.pos[1] > -2350:
            sx, sy = stick_toward(sj, 1950.0, 920.0)
            btn = 0
            if not dived and sj.pos[1] < -900 and (sj.action & 0x00000800):
                btn = B; dived = True
        else:
            if sj.pos[0] > 1750:
                sx, sy = stick_toward(sj, 1700.0, 205.0)
            else:
                sx, sy = stick_toward(sj, 1300.0, 200.0)
            btn = A if sj.action in (0x00880456, 0x00000479) else 0
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)

    tot = BRANCH + len(pads)
    print(f"6b. INSIDE MGR: +{len(pads)}f len={tot} (SAVED {40246-tot:+d}f vs c76_fast, {40788-tot:+d}f vs c80!) c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) act=0x{sj.action:08x}", flush=True)
    if sj.pos[1] < -2400 and sj.pos[0] < 1300 and sj.coins >= 75:
        out_p = os.path.join(OUT_DIR, f"seed_v2_in_mgr_c{sj.coins}_eastshaft.m64")
        C.save_m64(out_p, hdr_jp, p_prefix + pads)
        print(f"*** SAVED {out_p} (len={tot}, c={sj.coins}, {time.time()-t0:.1f}s)!! ***", flush=True)


if __name__ == "__main__":
    main()
