#!/usr/bin/env python3
"""Deep, fast scan of 1,500+ REAL reachable L4A1 Act 2 spawn RNGs from runs/pass2_compile/fast_30star_v026.m64 (37,188f)
by doing short grass-walk/skid/jump/GP/wait micro-maneuvers right next to the STATIONARY Boo Cage at cage_f=364
(which advances gRandomSeed16 rapidly on every dust/step/Boo frame!), then walking straight into the cage!
Filters via fast 0.00u Lockstep bbh_1405 (early-exit at k=590!) to find 58c..68c seeds in ~35s (1T nice-10)!
"""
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

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/v027_m1")
os.makedirs(OUT_DIR, exist_ok=True)


def steer_pad(sj, tx, tz, btn=0, mag=80):
    mx, _, mz = sj.pos
    dx, dz = tx - mx, tz - mz
    target_yaw = math.atan2(dx, dz)
    cam_rad = sj.lakitu_yaw * (math.pi / 32768.0)
    diff = target_yaw - cam_rad
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, _ = C.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, p26 = C.load_m64(os.path.join(BASE, "runs/pass2_compile/fast_30star_v026.m64"))
    _, us_all = C.load_m64(C.US_M64)

    g_jp = jp_gen.create_game()
    for p in p26:
        g_jp.step_game(p)
    snap_26 = C.dump_mutable(jp_gen, g_jp)

    g_us = us_gen.create_game()
    for i in range(34685):
        g_us.step_game(us_all[i])
    all_pads = []
    sess = C.LockstepSession(g_us, 34685, g_jp, us_all, jp_pads_out=all_pads, prev_jp_btn=p26[-1].button, jp_gen=jp_gen)
    while sess.u_idx < 35167:
        sess.step_once()
    n_court = len(all_pads)
    ctypes.c_uint16.from_address(sess.sj.base + C.JP["gRandomSeed16"]).value = 0xBA8D
    while sess.u_idx < 36572:
        sess.step_once()
    base_court = all_pads[:n_court]
    bbh_1405 = all_pads[n_court:]
    ref_pos = sess.sj.pos

    # Record exact Boo Cage pos & cage_f
    gj = jp_gen.create_game()
    sj = C.FastState(gj, C.JP)
    C.restore_mutable(jp_gen, gj, snap_26)
    sj.refresh_base()
    enter_42 = None
    cage_f = None
    cage_pos = None
    for i, p in enumerate(base_court):
        if enter_42 is None and 345 <= i <= 390 and cage_f is None and sj.action == 0x0C400201:
            cage_f = i
        prev_pos = sj.pos
        gj.step_game(p)
        if sj.level == 4 and sj.area == 2 and enter_42 is None:
            enter_42 = i
            cage_pos = prev_pos
    pre_cage = base_court[:cage_f]
    C.restore_mutable(jp_gen, gj, snap_26)
    sj.refresh_base()
    for p in pre_cage:
        gj.step_game(p)
    snap_cage = C.dump_mutable(jp_gen, gj)
    print(f"Calibrated ({time.time()-t0:.1f}s): cage_f={cage_f} cage_pos=({cage_pos[0]:.1f},{cage_pos[1]:.1f},{cage_pos[2]:.1f}) ref@1405={tuple(round(v,1) for v in ref_pos)}", flush=True)

    # Check if L4A2 Act Select advances RNG when waiting w_as=0..15 frames!
    A_BTN = 0x8000
    rngs = {}  # spawn_rng -> (extra_f, tag, full_court)

    def enter_cage_and_act2(used_pref):
        # Steer + jump straight into Boo Cage (-1457.6, -2366.2) until ACT_BBH_ENTER_JUMP (0x1535)!
        hit_cage = False
        for k in range(110):
            dx, dz = -1457.6 - sj.pos[0], -2366.2 - sj.pos[2]
            d_xz = math.hypot(dx, dz)
            btn = A_BTN if (d_xz < 220.0 and (k % 24 in (0, 1, 2, 3, 4, 5, 6))) else 0
            p = steer_pad(sj, -1457.6, -2366.2, btn, mag=127)
            gj.step_game(p)
            used_pref.append(p)
            if sj.action == 0x1535 or (sj.level == 4 and sj.area == 2):
                hit_cage = True
                break
        if not hit_cage:
            return None
        # Wait for BBH cage warp spin -> L4A2 Act Select!
        hit = (sj.level == 4 and sj.area == 2)
        if not hit:
            for _ in range(140):
                p = GamePad(0, 0, 0)
                gj.step_game(p)
                used_pref.append(p)
                if sj.level == 4 and sj.area == 2:
                    hit = True
                    break
        if not hit:
            return None
        as_k = 0
        for _ in range(140):
            if sj.level == 4 and sj.area == 1 and not sj.act_select:
                break
            if sj.level == 4 and sj.act_select:
                cur_idx = int(ctypes.c_int8.from_address(sj.base + C.JP["sSelectableStarIndex"]).value)
                t_as = int(ctypes.c_int16.from_address(sj.base + C.JP["sActSelectorMenuTimer"]).value)
                if cur_idx < 1 and t_as >= 1:
                    p = GamePad(0, 127 if (as_k % 2 == 0) else 0, 0)
                elif cur_idx > 1 and t_as >= 1:
                    p = GamePad(0, -127 if (as_k % 2 == 0) else 0, 0)
                elif cur_idx == 1 and t_as >= 10:
                    p = GamePad(A_BTN if (as_k % 2 == 0) else 0, 0, 0)
                else:
                    p = GamePad(0, 0, 0)
                as_k += 1
            else:
                p = GamePad(0, 0, 0)
            gj.step_game(p)
            used_pref.append(p)
        if sj.level == 4 and sj.area == 1 and not sj.act_select:
            an = int(ctypes.c_int16.from_address(sj.base + C.JP["gCurrActNum"]).value)
            if an == 2:
                return sj.rng
        return None

    # Generate 2,000 short grass-skid / walk-away-and-back / dive / jump / GP sequences (extra_f <= 85f)!
    py_rng = random.Random(2027001)
    trials = []
    # 1. Pure walk away for d1=1..14f in 12 directions, optional skid/wait/jump/B, then steer back!
    dirs = [(127,0),(-127,0),(0,127),(0,-127),(90,90),(-90,90),(90,-90),(-90,-90),(127,50),(-127,50),(50,-127),(-50,-127)]
    for di, (sx, sy) in enumerate(dirs):
        for d1 in range(2, 16):
            for wait0 in (0, 2, 5, 9):
                seq = [GamePad(0, 0, 0)] * wait0 + [GamePad(0, sx, sy)] * d1
                trials.append((f"w{wait0}_d{di}_n{d1}", seq))
            # Add reverse skid (dust!) for 3..6f
            for d2 in (3, 5):
                seq = [GamePad(0, sx, sy)] * d1 + [GamePad(0, -sx, -sy)] * d2
                trials.append((f"sk_d{di}_{d1}_{d2}", seq))
    # 2. Random short combos (2-segment walk/skid/dive/jump/wait <= 55f)
    for idx in range(1200):
        seq = []
        nseg = py_rng.randint(2, 4)
        for _ in range(nseg):
            kind = py_rng.randint(0, 4)
            if kind == 0:
                sx, sy = py_rng.choice(dirs)
                seq += [GamePad(0, sx, sy)] * py_rng.randint(2, 12)
            elif kind == 1:
                seq += [GamePad(0, 0, 0)] * py_rng.randint(1, 10)
            elif kind == 2:
                sx, sy = py_rng.choice(dirs)
                seq += [GamePad(0x8000, sx, sy)] * py_rng.randint(1, 5) + [GamePad(0, sx, sy)] * py_rng.randint(2, 8)
            elif kind == 3:
                sx, sy = py_rng.choice(dirs)
                seq += [GamePad(0x4000, sx, sy)] + [GamePad(0, 0, 0)] * py_rng.randint(4, 12)
            else:
                seq += [GamePad(0x8000, 0, 0)] * 2 + [GamePad(0, 0, 0)] * 3 + [GamePad(0x2000, 0, 0)] + [GamePad(0, 0, 0)] * 18
        if len(seq) <= 65:
            trials.append((f"r{idx}", seq))

    print(f"Testing {len(trials)} short courtyard maneuvers (max_extra<=95f)...", flush=True)
    # Test bbh_1405 inline ONLY for each NEW distinct spawn_rng!
    results = []
    tested_bbh = 0
    for ti, (tag, seq) in enumerate(trials):
        C.restore_mutable(jp_gen, gj, snap_cage)
        sj.refresh_base()
        used = []
        for p in seq:
            gj.step_game(p)
            used.append(p)
        r = enter_cage_and_act2(used)
        if r is None:
            continue
        ef = len(used) - (len(base_court) - cage_f)
        if ef > 240:
            continue
        if r in rngs:
            if ef < rngs[r][0]:
                rngs[r] = (ef, tag, pre_cage + used)
            continue
        rngs[r] = (ef, tag, pre_cage + used)
        # Immediately test bbh_1405 from current gj state (already AT L4A1 Act 2 spawn!! ZERO extra replay!!)
        tested_bbh += 1
        ok_sync = True
        for k, p in enumerate(bbh_1405):
            gj.step_game(p)
            if k == 585 and sj.action == 0x20465:
                ok_sync = False
                break
        if ok_sync and sj.level == 4 and sj.area == 1:
            d = math.dist(sj.pos, ref_pos)
            if d < 5.0:
                results.append((sj.coins, -ef, ef, tag, r))
                if sj.coins >= 53:
                    print(f"  >>> HIT!! c={sj.coins:2d}/68 ef={ef:+3d}f tag={tag:14s} rng=0x{r:04x} (tested={tested_bbh}, {time.time()-t0:.1f}s)", flush=True)
                    if sj.coins >= 63:
                        # Save immediately & stop if >=63c!!
                        full_c = rngs[r][2]
                        out_p = os.path.join(OUT_DIR, f"_seed_rel1405_c{sj.coins}_ef{ef}_{tag}_r{r:04x}.m64")
                        C.save_m64(out_p, hdr_jp, list(p26) + full_c + bbh_1405)
                        print(f"*** JACKPOT SAVED {out_p} (c={sj.coins}/68, ef={ef:+d}f)!! ***", flush=True)
                        if sj.coins == 68:
                            break
        if (ti + 1) % 400 == 0:
            best_c = max((x[0] for x in results), default=0)
            print(f"  [{ti+1}/{len(trials)}] distinct_rngs={len(rngs)} syncs={len(results)} best_c={best_c}/68 ({time.time()-t0:.1f}s)", flush=True)

    results.sort(reverse=True)
    print(f"\nDone in {time.time()-t0:.1f}s! distinct_rngs={len(rngs)} syncs={len(results)} Top 15:", flush=True)
    for co, _, ef, tag, r in results[:15]:
        print(f"  c={co:2d}/68 ef={ef:+4d}f tag={tag:14s} rng=0x{r:04x}", flush=True)
    for co, _, ef, tag, r in results[:3]:
        full_c = rngs[r][2]
        out_p = os.path.join(OUT_DIR, f"_seed_rel1405_c{co}_ef{ef}_{tag}_r{r:04x}.m64")
        if not os.path.exists(out_p):
            C.save_m64(out_p, hdr_jp, list(p26) + full_c + bbh_1405)
            print(f"SAVED {os.path.basename(out_p)} (len={len(p26)+len(full_c)+len(bbh_1405)}, c={co}, ef={ef:+d}f)", flush=True)


if __name__ == "__main__":
    main()
