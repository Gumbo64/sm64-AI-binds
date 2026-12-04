#!/usr/bin/env python3
"""1T (nice -n 10) Measure true rel=1405 coin density AND dial a REAL (zero-RAM-edit)
63..68c 0.00u Lockstep rel=1405 seed from runs/pass2_compile/fast_30star_v026_v2.m64 (35,836f)!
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

    # Part 1: True coin distribution over 250 random L4A1 spawn RNGs!
    gj = jp_gen.create_game()
    sj = C.FastState(gj, C.JP)
    rng_addr = C.JP["gRandomSeed16"]
    hist = {}
    rng_py = random.Random(42)
    N_RAND = 250
    for _ in range(N_RAND):
        sd = rng_py.randrange(0, 65536)
        C.restore_mutable(jp_gen, gj, snap_l4)
        sj.refresh_base()
        ctypes.c_uint16.from_address(sj.base + rng_addr).value = sd
        ok = True
        for k, p in enumerate(bbh_1405):
            gj.step_game(p)
            if k == 585 and sj.action == 0x20465:
                ok = False; break
        if not ok or sj.level != 4 or sj.area != 1 or math.dist(sj.pos, ref_pos) > 5.0:
            hist["fail"] = hist.get("fail", 0) + 1
        else:
            hist[sj.coins] = hist.get(sj.coins, 0) + 1
    print(f"\nPart 1 ({N_RAND} random spawn RNGs -> rel=1405 @ <5u, {time.time()-t0:.1f}s):", flush=True)
    for k in sorted([x for x in hist if isinstance(x, int)], reverse=True):
        print(f"  coins={k:2d}/68: {hist[k]:3d}/{N_RAND} ({100.0*hist[k]/N_RAND:.1f}%)", flush=True)
    print(f"  fail/div : {hist.get('fail',0):3d}/{N_RAND}", flush=True)

    # Part 2: Generate REAL low-cost L4A1 spawn RNGs from fast_30star_v026_v2.m64!
    # Find stationary cage idle frame in base_court
    C.restore_mutable(jp_gen, gj, snap_26)
    sj.refresh_base()
    enter_42 = None; cage_f = None
    for i, p in enumerate(base_court):
        gj.step_game(p)
        if sj.level == 4 and sj.area == 2 and enter_42 is None:
            enter_42 = i
        if 345 <= i <= 395 and cage_f is None and sj.action == 0x0C400201:
            cage_f = i + 1
    if cage_f is None:
        cage_f = 364
    pre_cage = base_court[:cage_f]
    post_cage = base_court[cage_f : enter_42 + 6]
    C.restore_mutable(jp_gen, gj, snap_26)
    sj.refresh_base()
    for p in pre_cage:
        gj.step_game(p)
    snap_cage = C.dump_mutable(jp_gen, gj)
    print(f"\nPart 2: enter_42={enter_42}, cage_f={cage_f}, pos={tuple(round(x,1) for x in sj.pos)} act=0x{sj.action:x} rng=0x{sj.rng:04x}", flush=True)

    A_BTN, B_BTN, Z_TRIG = 0x8000, 0x4000, 0x2000
    def mk_jump(h): return [GamePad(A_BTN, 0, 0)] * h + [GamePad(0, 0, 0)] * 26
    def mk_gp(h, dz): return [GamePad(A_BTN, 0, 0)] * h + [GamePad(0, 0, 0)] * dz + [GamePad(Z_TRIG, 0, 0)] + [GamePad(0, 0, 0)] * 36
    def mk_punch(): return [GamePad(B_BTN, 0, 0)] + [GamePad(0, 0, 0)] * 16
    def mk_crouch(h): return [GamePad(Z_TRIG, 0, 0)] * h + [GamePad(0, 0, 0)] * 6

    # Build low-cost dials (0..70f!) + act_select extra waits (0..8f!) -> HUGE real RNG coverage at tiny frame cost!
    base_dials = [("base", [])]
    for w in range(1, 20):
        base_dials.append((f"w{w}", [GamePad(0, 0, 0)] * w))
    for h in range(1, 9):
        base_dials.append((f"z{h}", mk_crouch(h)))
        base_dials.append((f"j{h}", mk_jump(h)))
        for dz in (2, 4, 6, 8, 10):
            base_dials.append((f"gp{h}_{dz}", mk_gp(h, dz)))
    base_dials.append(("b", mk_punch()))
    for w in (1, 2, 3, 4, 5, 7, 10):
        base_dials.append((f"b+w{w}", mk_punch() + [GamePad(0, 0, 0)] * w))
        base_dials.append((f"j2+w{w}", mk_jump(2) + [GamePad(0, 0, 0)] * w))
        base_dials.append((f"j5+w{w}", mk_jump(5) + [GamePad(0, 0, 0)] * w))
        base_dials.append((f"gp3_5+w{w}", mk_gp(3, 5) + [GamePad(0, 0, 0)] * w))
    for h1 in (1, 3, 5):
        for h2 in (1, 3, 5):
            base_dials.append((f"j{h1}+b+z{h2}", mk_jump(h1) + mk_punch() + mk_crouch(h2)))
            base_dials.append((f"b+j{h1}+w{h2}", mk_punch() + mk_jump(h1) + [GamePad(0, 0, 0)] * h2))

    # Also test Act-Select wait offsets (as_extra = 0..10f) on top of fast dials!
    rngs = {}  # spawn_rng -> (extra_f, tag, full_court)
    for tag, wait_seq in base_dials:
        C.restore_mutable(jp_gen, gj, snap_cage)
        sj.refresh_base()
        used = []
        for p in wait_seq:
            gj.step_game(p); used.append(p)
        hit = False
        for p in post_cage:
            gj.step_game(p); used.append(p)
            if sj.level == 4 and sj.area == 2:
                hit = True; break
        if not hit:
            continue
        sn_42 = C.dump_mutable(jp_gen, gj)
        # Sweep Act-Select confirm delay as_w in (0, 2, 4, 6, 8) for ultra-cheap extra RNGs!
        as_ws = (0, 1, 2, 3, 4, 6, 8, 10) if len(wait_seq) <= 35 else (0, 2, 4)
        for as_w in as_ws:
            C.restore_mutable(jp_gen, gj, sn_42)
            sj.refresh_base()
            tail = []
            as_k = 0
            for _ in range(150):
                if sj.level == 4 and sj.area == 1 and not sj.act_select:
                    break
                if sj.level == 4 and sj.act_select:
                    cur_idx = int(ctypes.c_int8.from_address(sj.base + C.JP["sSelectableStarIndex"]).value)
                    t_as = int(ctypes.c_int16.from_address(sj.base + C.JP["sActSelectorMenuTimer"]).value)
                    if cur_idx < 1 and t_as >= 1:
                        p = GamePad(0, 127 if (as_k % 2 == 0) else 0, 0)
                    elif cur_idx > 1 and t_as >= 1:
                        p = GamePad(0, -127 if (as_k % 2 == 0) else 0, 0)
                    elif cur_idx == 1 and t_as >= 10 + as_w:
                        p = GamePad(A_BTN if (as_k % 2 == 0) else 0, 0, 0)
                    else:
                        p = GamePad(0, 0, 0)
                    as_k += 1
                else:
                    p = GamePad(0, 0, 0)
                gj.step_game(p); tail.append(p)
            if sj.level == 4 and sj.area == 1 and not sj.act_select:
                an = int(ctypes.c_int16.from_address(sj.base + C.JP["gCurrActNum"]).value)
                if an != 2:
                    continue
                r = sj.rng
                full_c = pre_cage + used + tail
                ef = len(full_c) - len(base_court)
                if r not in rngs or ef < rngs[r][0]:
                    rngs[r] = (ef, f"{tag}_as{as_w}", full_c)

    print(f"Collected {len(rngs)} distinct REAL low-cost L4A1 spawn RNGs ({time.time()-t0:.1f}s)!", flush=True)

    # Test all collected REAL spawn RNGs through bbh_1405!
    hits = []
    for r, (ef, tag, full_c) in rngs.items():
        C.restore_mutable(jp_gen, gj, snap_26)
        sj.refresh_base()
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
            if sj.coins >= 60:
                print(f"  >>> HOT REAL HIT!! c={sj.coins:2d}/68 ef={ef:+3d}f tag={tag:14s} rng=0x{r:04x} d={d:.2f}u", flush=True)

    hits.sort(reverse=True)
    print(f"\nREAL 0.00u syncs to rel=1405: {len(hits)} / {len(rngs)} ({time.time()-t0:.1f}s)! Top 20:", flush=True)
    for co, _, ef, tag, r, _ in hits[:20]:
        print(f"  c={co:2d}/68 ef={ef:+4d}f tag={tag:14s} rng=0x{r:04x}", flush=True)

    # Save top 3 distinct highest-coin / lowest-ef seeds!
    saved = 0
    for co, _, ef, tag, r, full_c in hits:
        if saved >= 3:
            break
        out_p = os.path.join(OUT_DIR, f"seed_v2_rel1405_c{co}_ef{ef:+d}_{tag}_r{r:04x}.m64")
        C.save_m64(out_p, hdr_jp, list(p26) + full_c + bbh_1405)
        print(f"SAVED {os.path.basename(out_p)} (len={len(p26)+len(full_c)+len(bbh_1405)}, c={co}/68, ef={ef:+d}f)", flush=True)
        saved += 1


if __name__ == "__main__":
    main()
