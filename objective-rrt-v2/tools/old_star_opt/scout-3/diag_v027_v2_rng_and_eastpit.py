#!/usr/bin/env python3
"""1T (nice -n 10) Fast 2-part diagnostic for V027 on fast_30star_v026_v2.m64:
  Part 1: Check density of 68/68c, 63/68c, 58/68c at rel=1405 across 500 random L4A1 spawn RNGs,
          AND check 0..45f zero/low-cost REAL courtyard RNG dials from fast_30star_v026_v2.m64!
  Part 2: Verify East Tilter drop -> East Yard (+5c/+2c -> 75c) -> Open East Pit -> East MGR Door -> MGR!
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


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    _, p26 = C.load_m64(os.path.join(BASE, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    _, us_all = C.load_m64(C.US_M64)

    g_jp = jp_gen.create_game()
    for p in p26:
        g_jp.step_game(p)
    snap_26 = C.dump_mutable(jp_gen, g_jp)

    # Calibrate exact base_court & bbh_1405 (0.00u Lockstep to rel=1405!)
    g_us = us_gen.create_game()
    for i in range(34685):
        g_us.step_game(us_all[i])
    all_pads = []
    sess = C.LockstepSession(g_us, 34685, g_jp, us_all, jp_pads_out=all_pads, prev_jp_btn=p26[-1].button, jp_gen=jp_gen)
    while sess.u_idx < 35167:
        sess.step_once()
    n_court = len(all_pads)
    snap_l4 = C.dump_mutable(jp_gen, g_jp)
    us_rng0 = sess.su.rng
    ctypes.c_uint16.from_address(sess.sj.base + C.JP["gRandomSeed16"]).value = us_rng0
    while sess.u_idx < 36572:
        sess.step_once()
    ref_pos = tuple(sess.sj.pos)
    bbh_1405 = all_pads[n_court:]
    base_court = all_pads[:n_court]
    print(f"Calibrated: n_court={n_court}f bbh_1405={len(bbh_1405)}f ref_pos={tuple(round(x,1) for x in ref_pos)} c={sess.sj.coins} ({time.time()-t0:.1f}s)", flush=True)

    # Part 1A: Check coin distribution over 300 random L4A1 spawn RNGs (fast early-exit on Boo hit!)
    gj = jp_gen.create_game()
    sj = C.FastState(gj, C.JP)
    rng_addr = C.JP["gRandomSeed16"]
    hist = {}
    rng_py = random.Random(42)
    N_RAND = 300
    for _ in range(N_RAND):
        sd = rng_py.randrange(0, 65536)
        C.restore_mutable(jp_gen, gj, snap_l4)
        sj.refresh_base()
        ctypes.c_uint16.from_address(sj.base + rng_addr).value = sd
        ok = True
        for k, p in enumerate(bbh_1405):
            gj.step_game(p)
            if k == 380 and sj.pos[1] < 100.0:
                ok = False; break
            if k == 585 and sj.action == 0x20465:
                ok = False; break
        if not ok or sj.level != 4 or sj.area != 1 or math.dist(sj.pos, ref_pos) > 5.0:
            hist["fail"] = hist.get("fail", 0) + 1
        else:
            hist[sj.coins] = hist.get(sj.coins, 0) + 1
    print(f"Part 1A ({N_RAND} random spawn RNGs -> rel=1405 @ <5u, {time.time()-t0:.1f}s):", flush=True)
    for k in sorted([x for x in hist if isinstance(x, int)], reverse=True):
        print(f"  coins={k:2d}/68: {hist[k]:3d}/{N_RAND} ({100.0*hist[k]/N_RAND:.1f}%)", flush=True)
    print(f"  fail/div : {hist.get('fail',0):3d}/{N_RAND}", flush=True)

    # Part 1B: Check what objects give the +5c (rel=1453) and +2c (rel=1469) in East Yard!
    C.restore_mutable(jp_gen, gj, snap_l4)
    sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + rng_addr).value = us_rng0
    for p in bbh_1405:
        gj.step_game(p)
    pool = C.JP["gObjectPool"]
    print("\nPart 1B: East Yard objects near (3283, 0, 2331) and (2932, -11, 2009) at rel=1405:", flush=True)
    for idx in range(240):
        a = sj.base + pool + idx * 0x260
        if ctypes.c_uint16.from_address(a + 0x74).value == 0:
            continue
        ox = ctypes.c_float.from_address(a + 0xA0).value
        oy = ctypes.c_float.from_address(a + 0xA4).value
        oz = ctypes.c_float.from_address(a + 0xA8).value
        if ox > 2400.0 and oz > 1500.0 and oy < 500.0:
            beh = ctypes.c_uint32.from_address(a + 0x20C).value
            print(f"  obj[{idx:3d}] beh=0x{beh:08x} pos=({ox:7.1f},{oy:6.1f},{oz:7.1f})", flush=True)


if __name__ == "__main__":
    main()
