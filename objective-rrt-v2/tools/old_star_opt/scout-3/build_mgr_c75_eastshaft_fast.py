#!/usr/bin/env python3
"""1T (nice -n 10) Fast-movement (dive-rollout 48 u/f!) version of build_mgr_c75_eastshaft.py!
Targets len <= 38,400 (-280f+ faster than seed_v2_in_mgr_c75_eastshaft.m64 = 38,679!) at EXACT East MGR Door (1294,-2457,195)!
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
from build_mgr_c70_seed import stick_toward
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-3/v027_bbh_100c")
A, B, Z = 0x8000, 0x4000, 0x2000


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


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, p_base = C.load_m64(os.path.join(OUT_DIR, "seed_v2_o135_c53_ef+62.m64"))
    _, us_all = C.load_m64(C.US_M64)

    BRANCH = 36323 + 1400  # f=37723, Mario in midair at (2620, 1804, 574), c=51
    p_prefix = p_base[:BRANCH]

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in p_prefix: gj.step_game(p)
    pads = []

    def move_to(tx, tz, tol=110.0, max_f=160, dive_roll=False, jump_stuck=False):
        prev = sj.pos; stuck = 0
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
                sx, sy, btn = 0, 0, 0
            elif sj.action in (0x00880456, 0x00000479):
                btn = A  # instant dive rollout!
            elif dive_roll and d > 210.0 and sj.action == 0x04000440 and f >= 3:
                # Only dive once Mario is roughly facing target (within ~25 deg)!
                tyaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
                myaw = sj.yaw * math.pi / 32768.0
                ang_err = abs((tyaw - myaw + math.pi) % (2 * math.pi) - math.pi)
                if ang_err < 0.35:
                    btn = B
            elif jump_stuck and stuck >= 3 and sj.action in (0x04000440, 0x0c400201, 0x04000443):
                btn = A; stuck = 0
            p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
        return False

    # 1. Midair steer right onto obj[126] & obj[130] (~(2935, 819, 500)) until c == 61!
    for f in range(85):
        if sj.coins >= 61: break
        tx, tz = 2935.0, 500.0
        for idx in (126, 130):
            af, pos, act, tmr, beh = read_obj(sj, idx)
            if (af & 1) and beh == 0x7f5380:
                tx, tz = pos[0], pos[2]; break
        sx, sy = stick_toward(sj, tx, tz)
        btn = A if sj.action == 0x00880456 else 0
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    print(f"1. Both Coffin Blue Coins: +{len(pads)}f (len={BRANCH+len(pads)}) c={sj.coins}", flush=True)

    # 2. Exact proven 2F East Balcony -> Red #4 (+141f, len=37864, c=63!)
    for tx, tz, tol, mf in [
        (3220, 820, 100, 65),
        (3220, 1250, 120, 65),
        (3040, 1650, 120, 65),
        (2790, 1970, 120, 65),
    ]:
        move_to(tx, tz, tol, mf, dive_roll=False, jump_stuck=True)
    for f in range(80):
        if sj.coins >= 63: break
        af, pos, act, tmr, beh = read_obj(sj, 31)
        tx, tz = (pos[0], pos[2]) if (af & 1) else (2540.0, 2174.0)
        sx, sy = stick_toward(sj, tx, tz)
        btn = A if (sj.action == 0x00880456 or f % 20 == 14) else 0
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    print(f"2. Red #4 (c=63!): +{len(pads)}f (len={BRANCH+len(pads)}) c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    if sj.coins < 63: return

    # 3. Exact proven East Tilter -> JUMP + B-DIVE over East Wall into East Yard (+215f, len=37938)!
    move_to(2695, 2095, 45, 45, dive_roll=False, jump_stuck=False)
    jumped = dived = False
    for f in range(95):
        if sj.pos[0] > 3270 and -10.0 <= sj.pos[1] < 35.0: break
        sx, sy = stick_toward(sj, 3450.0, 2400.0 if dived else 2100.0)
        btn = 0
        if not jumped and sj.pos[0] > 2690 and sj.action in (0x04000440, 0x0c400201, 0x04000443, 0x04000442):
            btn = A; jumped = True
        elif not dived and sj.pos[0] > 2945 and sj.pos[1] < 650 and (sj.action & 0x00000800):
            btn = B; dived = True
        elif sj.action == 0x00880456:
            btn = A
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    print(f"3a. Landed East Yard: +{len(pads)}f (len={BRANCH+len(pads)}) c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    if sj.pos[1] > 100 or sj.pos[1] < -20 or sj.pos[0] < 3250: return

    def kill_boo_anycoin(boo_idx: int, target_c: int, max_f: int = 160, min_x: float = -9999.0) -> bool:
        for f in range(max_f):
            if sj.coins >= target_c: return True
            af, bp, bact, btmr, bbeh = read_obj(sj, boo_idx)
            coin_pos = None
            pool = sj.base + C.JP["gObjectPool"]
            for idx in range(240):
                a = pool + idx * 0x260
                if not (ctypes.c_uint16.from_address(a + 0x74).value & 1): continue
                if ctypes.c_uint32.from_address(a + 0x20C).value == 0x007f5380:
                    cx = ctypes.c_float.from_address(a + 0xA0).value
                    cy = ctypes.c_float.from_address(a + 0xA4).value
                    cz = ctypes.c_float.from_address(a + 0xA8).value
                    if math.dist(sj.pos, (cx, cy, cz)) < 750.0:
                        coin_pos = (cx, cy, cz); break
            if coin_pos is not None:
                sx, sy = stick_toward(sj, max(coin_pos[0], min_x), coin_pos[2])
                btn = A if sj.action in (0x00880456, 0x00000479) else 0
                p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
                continue
            if not (af & 1):
                p = GamePad(0, 0, 0); gj.step_game(p); pads.append(p); continue
            tx = max(bp[0], min_x)
            d = math.hypot(bp[0] - sj.pos[0], bp[2] - sj.pos[2])
            if d < 160.0 and sj.pos[1] < 15.0 and sj.action not in (0x018008a9, 0x008008a9):
                sx, sy = stick_toward(sj, tx, bp[2]); btn = A
            elif sj.pos[1] > 75.0 and d < 150.0 and (sj.action & 0x00000800) and sj.action != 0x008008a9:
                sx, sy = 0, 0; btn = Z
            else:
                sx, sy = stick_toward(sj, tx, bp[2])
                btn = A if sj.action in (0x00880456, 0x00000479) else 0
            p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
        return sj.coins >= target_c

    move_to(3380, 2450, 60, 40, dive_roll=False, jump_stuck=False)
    ok78 = kill_boo_anycoin(78, 68, 170, min_x=3350.0)
    print(f"3b. obj[78]: ok={ok78} +{len(pads)}f (len={BRANCH+len(pads)}) c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    if not ok78: return

    # 4. FAST DIVE-ROLLOUT north along open corridor -> obj[80]!
    move_to(3460, 1850, 130, 50, dive_roll=True, jump_stuck=False)
    move_to(3475, 1300, 130, 50, dive_roll=True, jump_stuck=False)
    move_to(3375, 1000, 130, 45, dive_roll=True, jump_stuck=False)
    move_to(3310, 620, 140, 50, dive_roll=True, jump_stuck=False)
    # Lure obj[80] briefly south (only until d < 150 and y < 75!)
    for f in range(24):
        af, bp, bact, btmr, bbeh = read_obj(sj, 80)
        if math.hypot(bp[0] - sj.pos[0], bp[2] - sj.pos[2]) < 155.0 and bp[1] < 80.0: break
        sx, sy = stick_toward(sj, 3300.0, 920.0)
        p = GamePad(A if sj.action == 0x00880456 else 0, sx, sy); gj.step_game(p); pads.append(p)
    ok80 = kill_boo_anycoin(80, 73, 160)
    print(f"4. obj[80]: ok={ok80} +{len(pads)}f (len={BRANCH+len(pads)}) c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
    if not ok80: return

    # 5. FAST DIVE-ROLLOUT south back to East Wall (3440, 2342) -> (3283, 2342)!
    move_to(3375, 1020, 130, 50, dive_roll=True, jump_stuck=False)
    move_to(3475, 1450, 130, 50, dive_roll=True, jump_stuck=False)
    move_to(3455, 2240, 120, 70, dive_roll=True, jump_stuck=False)
    move_to(3283, 2342, 22, 55, dive_roll=False, jump_stuck=False)
    print(f"5a. East Wall stage: +{len(pads)}f (len={BRANCH+len(pads)}) c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})", flush=True)

    gu = us_gen.create_game()
    for i in range(36617): gu.step_game(us_all[i])
    ls_out = []
    s = C.LockstepSession(gu, 36617, gj, us_all, jp_pads_out=ls_out, prev_jp_btn=pads[-1].button, jp_gen=jp_gen)
    while s.u_idx < 36655 and len(ls_out) < 55:
        s.step_once()
        if sj.pos[1] < -500: break
    pads.extend(ls_out)
    if sj.coins < 75 and sj.pos[1] > -200:
        move_to(2856, 2144, 55, 70, False, True)
    print(f"5c. Over wall + obj36: +{len(pads)}f (len={BRANCH+len(pads)}) c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)

    if sj.pos[1] > -200:
        move_to(2643, 1604, 80, 90, True, False)
    dived = False
    for f in range(230):
        if sj.pos[1] < -2400 and sj.pos[0] < 1300: break
        if sj.pos[1] < -2650:
            print(f"  Hit water! pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})"); return
        if sj.pos[1] > -2350:
            sx, sy = stick_toward(sj, 1950.0, 920.0)
            btn = B if (not dived and sj.pos[1] < -900 and (sj.action & 0x00000800)) else 0
            if btn == B: dived = True
        else:
            sx, sy = stick_toward(sj, 1700.0 if sj.pos[0] > 1750 else 1300.0, 205.0)
            btn = A if sj.action in (0x00880456, 0x00000479) else 0
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)

    tot = BRANCH + len(pads)
    print(f"6b. INSIDE MGR: +{len(pads)}f len={tot} (SAVED {38679-tot:+d}f vs prev eastshaft!) c={sj.coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) act=0x{sj.action:08x}", flush=True)
    if sj.pos[1] < -2400 and sj.pos[0] < 1300 and sj.coins >= 75:
        out_p = os.path.join(OUT_DIR, f"seed_v2_in_mgr_c{sj.coins}_eastshaft_fast.m64")
        C.save_m64(out_p, hdr_jp, p_prefix + pads)
        print(f"*** SAVED {out_p} (len={tot}, c={sj.coins}, {time.time()-t0:.1f}s)!! ***", flush=True)


if __name__ == "__main__":
    main()
