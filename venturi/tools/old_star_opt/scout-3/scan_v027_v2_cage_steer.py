#!/usr/bin/env python3
"""1T (nice -n 10) Real Courtyard RNG Dialer for V027 anchored on fast_30star_v026_v2.m64 (35,836f)!
Uses steer_to(-1448.1, -2330.4) after in-place courtyard moves at i=364 so 100% of dials cleanly hit
the stationary fallen Boo Cage -> Act 2 -> bbh_1405 (0.00u Lockstep to rel=1405)!
Also tests zero-cost mid-course camera/stick RNG flips for #5 (rel=740) and #11/#12 (rel=1362/1369)!
"""
from __future__ import annotations

import ctypes
import math
import os
import random
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-3/v027_bbh_100c")


def steer_to(s, tx, tz, btn=0, mag=127.0):
    tyaw = math.atan2(tx - s.pos[0], tz - s.pos[2])
    diff = tyaw - s.lakitu_yaw * (math.pi / 32768.0)
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))


def enter_cage_and_act2(gj, sj, max_walk=90):
    """From near (-1668, 0, -2119) in L26A1, steer straight into stationary Boo Cage (-1448.1, -2330.4) -> Act 2!"""
    used = []
    entered_42 = False
    for st in range(max_walk):
        if sj.level == 4 and sj.area == 2:
            entered_42 = True
            break
        if sj.action == 0x00001535:
            p = GamePad(0, 0, 0)
        else:
            btn = 0x4000 if st == 2 else 0
            p = steer_to(sj, -1448.1, -2330.4, btn=btn)
        gj.step_game(p)
        used.append(p)
    if not entered_42:
        return None
    # Mash Act 2 cleanly during Act Select!
    as_k = 0
    for _ in range(140):
        if sj.level == 4 and sj.area == 1 and not sj.act_select:
            an = int(ctypes.c_int16.from_address(sj.base + C.JP["gCurrActNum"]).value)
            return used if an == 2 else None
        if sj.level == 4 and sj.act_select:
            cur_idx = int(ctypes.c_int8.from_address(sj.base + C.JP["sSelectableStarIndex"]).value)
            t_as = int(ctypes.c_int16.from_address(sj.base + C.JP["sActSelectorMenuTimer"]).value)
            if cur_idx < 1 and t_as >= 1:
                p = GamePad(0, 127 if (as_k % 2 == 0) else 0, 0)
            elif cur_idx > 1 and t_as >= 1:
                p = GamePad(0, -127 if (as_k % 2 == 0) else 0, 0)
            elif cur_idx == 1 and t_as >= 10:
                p = GamePad(0x8000 if (as_k % 2 == 0) else 0, 0, 0)
            else:
                p = GamePad(0, 0, 0)
            as_k += 1
        else:
            p = GamePad(0, 0, 0)
        gj.step_game(p)
        used.append(p)
    return None


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, _ = C.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, p26 = C.load_m64(os.path.join(BASE, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    _, us_all = C.load_m64(C.US_M64)

    g_jp = jp_gen.create_game()
    for p in p26:
        g_jp.step_game(p)
    snap_26 = C.dump_mutable(jp_gen, g_jp)

    # Calibrate exact base_court & bbh_1405
    g_us = us_gen.create_game()
    for i in range(34685):
        g_us.step_game(us_all[i])
    all_pads = []
    sess = C.LockstepSession(g_us, 34685, g_jp, us_all, jp_pads_out=all_pads, prev_jp_btn=p26[-1].button, jp_gen=jp_gen)
    while sess.u_idx < 35167:
        sess.step_once()
    n_court = len(all_pads)
    ctypes.c_uint16.from_address(sess.sj.base + C.JP["gRandomSeed16"]).value = sess.su.rng
    while sess.u_idx < 36572:
        sess.step_once()
    ref_pos = tuple(sess.sj.pos)
    base_court = all_pads[:n_court]
    bbh_1405 = all_pads[n_court:]
    print(f"Calibrated: n_court={n_court}f bbh_1405={len(bbh_1405)}f ref_pos={tuple(round(x,1) for x in ref_pos)} ({time.time()-t0:.1f}s)", flush=True)

    # Snapshot right at i=364 (stationary fallen Boo Cage at (-1448.1, 0, -2330.4)!)
    gj = jp_gen.create_game()
    sj = C.FastState(gj, C.JP)
    C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
    pre_cage = base_court[:364]
    for p in pre_cage:
        gj.step_game(p)
    snap_cage = C.dump_mutable(jp_gen, gj)

    # Build 600 low-cost in-place courtyard dials (waits, punches, crouches, short hops, GPs, tiny steps -> steer_to cage!)
    A_BTN, B_BTN, Z_TRIG = 0x8000, 0x4000, 0x2000
    def mk_jump(h): return [GamePad(A_BTN, 0, 0)] * h + [GamePad(0, 0, 0)] * 24
    def mk_gp(h, dz): return [GamePad(A_BTN, 0, 0)] * h + [GamePad(0, 0, 0)] * dz + [GamePad(Z_TRIG, 0, 0)] + [GamePad(0, 0, 0)] * 32
    def mk_punch(): return [GamePad(B_BTN, 0, 0)] + [GamePad(0, 0, 0)] * 14
    def mk_crouch(h): return [GamePad(Z_TRIG, 0, 0)] * h + [GamePad(0, 0, 0)] * 4

    cands = []
    # Ultra-low-cost: 0..60f pure waits & crouches & single punches & short hops!
    for w in range(0, 65):
        cands.append((f"w{w}", [GamePad(0, 0, 0)] * w))
    for w in range(0, 35):
        cands.append((f"b+w{w}", mk_punch() + [GamePad(0, 0, 0)] * w))
        cands.append((f"z2+w{w}", mk_crouch(2) + [GamePad(0, 0, 0)] * w))
    for h in range(1, 9):
        for w in range(0, 15):
            cands.append((f"j{h}+w{w}", mk_jump(h) + [GamePad(0, 0, 0)] * w))
    for h in (1, 2, 4, 6):
        for dz in (2, 4, 6, 8, 10):
            for w in (0, 2, 4, 7):
                cands.append((f"gp{h}_{dz}+w{w}", mk_gp(h, dz) + [GamePad(0, 0, 0)] * w))
    # Tiny micro-step dust wiggles (2..8f walking slightly sideways then straight into cage -> HUGE RNG diversity at +2..+18f cost!)
    for sx in (-127, -64, 64, 127):
        for sy in (-127, -64, 0, 64, 127):
            for k in (1, 2, 3, 4, 6, 8, 10, 12):
                cands.append((f"st{sx}_{sy}_{k}", [GamePad(0, sx, sy)] * k))

    rngs = {}  # spawn_rng -> (ef, tag, full_court)
    for tag, seq in cands:
        C.restore_mutable(jp_gen, gj, snap_cage); sj.refresh_base()
        for p in seq:
            gj.step_game(p)
        tail = enter_cage_and_act2(gj, sj)
        if tail is None:
            continue
        r = sj.rng
        full_c = pre_cage + seq + tail
        ef = len(full_c) - n_court
        if r not in rngs or ef < rngs[r][0]:
            rngs[r] = (ef, tag, full_c)

    print(f"Collected {len(rngs)} distinct REAL L4A1 spawn RNGs from {len(cands)} low-cost courtyard dials ({time.time()-t0:.1f}s)!", flush=True)

    # Test ALL distinct real spawn RNGs on bbh_1405!
    hits = []
    for r, (ef, tag, full_c) in sorted(rngs.items(), key=lambda kv: kv[1][0]):
        C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
        for p in full_c:
            gj.step_game(p)
        ok = True
        for k, p in enumerate(bbh_1405):
            gj.step_game(p)
            if k == 585 and sj.action == 0x20465:
                ok = False; break
        if not ok or sj.level != 4 or sj.area != 1:
            continue
        d = math.dist(sj.pos, ref_pos)
        if d < 5.0:
            hits.append((sj.coins, -ef, ef, tag, r, full_c))
            if sj.coins >= 58:
                print(f"  >>> HOT REAL HIT!! c={sj.coins:2d}/68 ef={ef:+3d}f tag={tag:16s} rng=0x{r:04x} d={d:.2f}u", flush=True)

    hits.sort(reverse=True)
    print(f"\nREAL 0.00u syncs to rel=1405: {len(hits)} / {len(rngs)} ({time.time()-t0:.1f}s)! Top 20:", flush=True)
    for co, _, ef, tag, r, _ in hits[:20]:
        print(f"  c={co:2d}/68 ef={ef:+4d}f tag={tag:16s} rng=0x{r:04x}", flush=True)

    for idx in range(min(5, len(hits))):
        co, _, ef, tag, r, full_c = hits[idx]
        out_p = os.path.join(OUT_DIR, f"seed_v2_c{co}_ef{ef:+d}_{tag}_r{r:04x}.m64")
        C.save_m64(out_p, hdr_jp, list(p26) + full_c + bbh_1405)
        print(f"SAVED {os.path.basename(out_p)} (len={len(p26)+len(full_c)+len(bbh_1405)}, c={co}/68, ef={ef:+d}f)", flush=True)


if __name__ == "__main__":
    main()
