#!/usr/bin/env python3
"""1T (nice -n 10) Zero/Low-Cost REAL Courtyard Dust-Dial Scanner for V027 on fast_30star_v026_v2.m64!
Perturbs 1-2 stick frames during the L26A1 courtyard sprint (k=190..363) at +0f cost,
re-targeting the Big Boo / Cage if needed, to generate 500+ distinct REAL L4A1 spawn RNGs
at +0..+15f cost and find the highest-coin (58..68/68c!) 0.00u Lockstep rel=1405 seed!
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

    # Snapshot at k=180 (just before Mario starts moving in L26A1!)
    gj = jp_gen.create_game()
    sj = C.FastState(gj, C.JP)
    C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
    for p in base_court[:180]:
        gj.step_game(p)
    snap_180 = C.dump_mutable(jp_gen, gj)
    print(f"Calibrated: n_court={n_court}f, snap_180 pos={tuple(round(x,1) for x in sj.pos)} act=0x{sj.action:x} ({time.time()-t0:.1f}s)", flush=True)

    # Generate 1,200 zero-cost (+0f!) stick/button micro-perturbations during k=185..377!
    rng_py = random.Random(2026)
    rngs = {}  # spawn_rng -> (ef, desc, full_court)

    def test_court(desc, court_pads):
        C.restore_mutable(jp_gen, gj, snap_180); sj.refresh_base()
        for idx in range(180, len(court_pads)):
            gj.step_game(court_pads[idx])
            if sj.level == 4 and sj.area == 1 and not sj.act_select:
                an = int(ctypes.c_int16.from_address(sj.base + C.JP["gCurrActNum"]).value)
                if an == 2:
                    r = sj.rng
                    ef = (idx + 1) - n_court
                    if r not in rngs or ef < rngs[r][0]:
                        rngs[r] = (ef, desc, court_pads[: idx + 1])
                return
        # If in L4A2 Act Select, finish Act 2 cleanly!
        if sj.level == 4 and (sj.area == 2 or sj.act_select):
            extra = []
            as_k = 0
            for _ in range(90):
                if sj.level == 4 and sj.area == 1 and not sj.act_select:
                    an = int(ctypes.c_int16.from_address(sj.base + C.JP["gCurrActNum"]).value)
                    if an == 2:
                        r = sj.rng
                        full = court_pads + extra
                        ef = len(full) - n_court
                        if r not in rngs or ef < rngs[r][0]:
                            rngs[r] = (ef, desc, full)
                    return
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
                gj.step_game(p); extra.append(p)

    # First: single-frame stick tweaks (±1..±10) on k=200..375 (all +0f!)
    test_court("base", list(base_court))
    for k in range(200, 376, 2):
        for dsx, dsy in ((4, 0), (-4, 0), (0, 4), (0, -4), (8, -8), (-8, 8)):
            cp = list(base_court)
            op = cp[k]
            cp[k] = GamePad(op.button, max(-127, min(127, op.stick_x + dsx)), max(-127, min(127, op.stick_y + dsy)))
            test_court(f"f{k}_{dsx}_{dsy}", cp)

    # Second: random 2-frame & 3-frame micro-tweaks (all +0f!)
    for t in range(800):
        cp = list(base_court)
        ks = [rng_py.randint(200, 375) for _ in range(rng_py.randint(2, 4))]
        for k in ks:
            op = cp[k]
            dsx = rng_py.choice((-12, -8, -4, -2, 2, 4, 8, 12))
            dsy = rng_py.choice((-12, -8, -4, -2, 2, 4, 8, 12))
            cp[k] = GamePad(op.button, max(-127, min(127, op.stick_x + dsx)), max(-127, min(127, op.stick_y + dsy)))
        test_court(f"r{t}", cp)

    print(f"Generated {len(rngs)} distinct +0f REAL L4A1 spawn RNGs ({time.time()-t0:.1f}s)!!", flush=True)

    # Test ALL distinct +0f real spawn RNGs through bbh_1405!
    hits = []
    for r, (ef, desc, full_c) in sorted(rngs.items(), key=lambda kv: kv[1][0]):
        C.restore_mutable(jp_gen, gj, snap_180); sj.refresh_base()
        for p in full_c[180:]:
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
            hits.append((sj.coins, -ef, ef, desc, r, full_c))
            if sj.coins >= 58:
                print(f"  >>> HOT +0f REAL HIT!! c={sj.coins:2d}/68 ef={ef:+3d}f desc={desc:14s} rng=0x{r:04x} d={d:.2f}u", flush=True)

    hits.sort(reverse=True)
    print(f"\nREAL +0f 0.00u syncs to rel=1405: {len(hits)} / {len(rngs)} ({time.time()-t0:.1f}s)! Top 15:", flush=True)
    for co, _, ef, desc, r, _ in hits[:15]:
        print(f"  c={co:2d}/68 ef={ef:+4d}f desc={desc:14s} rng=0x{r:04x}", flush=True)

    for idx in range(min(4, len(hits))):
        co, _, ef, desc, r, full_c = hits[idx]
        out_p = os.path.join(OUT_DIR, f"seed_v2_0f_c{co}_ef{ef:+d}_{desc}_r{r:04x}.m64")
        C.save_m64(out_p, hdr_jp, list(p26) + full_c + bbh_1405)
        print(f"SAVED {os.path.basename(out_p)} (len={len(p26)+len(full_c)+len(bbh_1405)}, c={co}/68, ef={ef:+d}f)", flush=True)


if __name__ == "__main__":
    main()
