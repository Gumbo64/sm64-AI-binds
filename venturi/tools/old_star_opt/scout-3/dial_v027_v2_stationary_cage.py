#!/usr/bin/env python3
"""1T (nice -n 10) Drop Courtyard Big Boo Cage cleanly -> dial 500+ REAL L4A1 spawn RNGs
at low cost from runs/pass2_compile/fast_30star_v026_v2.m64 -> find highest-coin (58..68/68c)
0.00u Lockstep rel=1405 seed!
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


def get_obj_pos(s, idx):
    a = s.base + C.JP["gObjectPool"] + idx * 0x260
    return (
        ctypes.c_float.from_address(a + 0xA0).value,
        ctypes.c_float.from_address(a + 0xA4).value,
        ctypes.c_float.from_address(a + 0xA8).value,
    )


def enter_stationary_cage_act2(gj, sj, cx, cz, as_wait=0):
    used = []
    entered_42 = False
    for st in range(110):
        if sj.level == 4 and sj.area == 2:
            entered_42 = True
            break
        if sj.action == 0x00001535:
            p = GamePad(0, 0, 0)
        else:
            p = steer_to(sj, cx, cz, btn=0)
        gj.step_game(p); used.append(p)
    if not entered_42:
        return None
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
            elif cur_idx == 1 and t_as >= 10 + as_wait:
                p = GamePad(0x8000 if (as_k % 2 == 0) else 0, 0, 0)
            else:
                p = GamePad(0, 0, 0)
            as_k += 1
        else:
            p = GamePad(0, 0, 0)
        gj.step_game(p); used.append(p)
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

    # Step 1: Drop the Boo Cage onto the floor WITHOUT immediately entering it!
    # At k=377, Big Boo has just dropped the cage at (-1447, 0, -2330); try steering away on k=375..377 or punching Big Boo from side!
    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    # Test hitting Big Boo at k=375..377 and landing at (-1750, 0, -2100) while obj[32] cage sits stationary at y=0!
    dropped_snap = None; dropped_pads = None; cage_xz = None
    for split_k in (364, 368, 372, 374, 375, 376, 377):
        for away_btn in (0, 0x2000, 0x8000, 0x4000):
            C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
            c = list(base_court[:split_k])
            for p in c: gj.step_game(p)
            # Hit Big Boo if not yet dropped, then steer AWAY to (-1800, -1900) so we don't enter cage!
            for st in range(60):
                cx, cy, cz = get_obj_pos(sj, 32)
                if sj.action == 0x00001535 or sj.level != 26:
                    break
                if cy >= -5.0 and abs(cy) < 5.0:
                    # Cage is on the floor! Land away from it!
                    if (sj.action & 0x800) == 0 and math.hypot(sj.pos[0] - cx, sj.pos[2] - cz) > 220.0:
                        dropped_snap = C.dump_mutable(jp_gen, gj)
                        dropped_pads = list(c)
                        cage_xz = (cx, cz)
                        print(f"DROPPED STATIONARY CAGE! split_k={split_k} btn=0x{away_btn:x} f={len(c)} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) cage=({cx:.1f},{cy:.1f},{cz:.1f}) rng=0x{sj.rng:04x}", flush=True)
                        break
                    p = steer_to(sj, -1850.0, -1850.0, btn=away_btn if st == 0 else 0)
                else:
                    # Still need to bonk Big Boo at obj[30]!
                    bx, by, bz = get_obj_pos(sj, 30)
                    p = steer_to(sj, bx, bz, btn=0x4000 if st == 2 else 0)
                gj.step_game(p); c.append(p)
            if dropped_snap is not None:
                break
        if dropped_snap is not None:
            break

    if dropped_snap is None:
        print("Failed to drop stationary cage cleanly!")
        return

    cx, cz = cage_xz
    # Step 2: From dropped_snap (standing right next to stationary cage!), generate 600+ distinct REAL L4A1 spawn RNGs
    # via fast dust-generating actions (run+brake 0x479, crouch-slide 0x4808459, ground-pound, jump+land, punch)!
    rngs = {}  # spawn_rng -> (ef, tag, full_court)
    rng_py = random.Random(2027)

    # Generate diverse short dust-dial sequences (length 0..110f):
    # Running back and forth spawns 0x479 braking dust (=1 RNG step EVERY frame!), and crouch-slide / GP spawns burst dust!
    seqs = [("base", [])]
    # Pure run-away + brake + run-back (ultra fast: 4..35f!)
    for d1 in range(2, 36, 2):
        for ang in (-1850.0, -1600.0, -2100.0):
            seqs.append((f"rb_{int(ang)}_{d1}", ("run_brake", ang, -1850.0, d1)))
    # Random combos of short runs, brakes, crouch-slides (Z), jumps (A), punches (B), GPs!
    for t in range(650):
        n_seg = rng_py.randint(1, 4)
        segs = []
        tot_f = 0
        for _ in range(n_seg):
            kind = rng_py.choice(("run", "crouch", "gp", "jump", "punch", "wait"))
            if kind == "run":
                dur = rng_py.randint(3, 14)
                sx = rng_py.choice((-127, -90, 0, 90, 127))
                sy = rng_py.choice((-127, -90, 0, 90, 127))
                segs.append(("pad", GamePad(0, sx, sy), dur))
            elif kind == "crouch":
                dur = rng_py.randint(2, 10)
                sx = rng_py.choice((-127, 0, 127))
                sy = rng_py.choice((-127, 0, 127))
                segs.append(("pad", GamePad(0x2000, sx, sy), dur))
            elif kind == "gp":
                h = rng_py.randint(1, 5)
                segs.append(("pad", GamePad(0x8000, 0, 0), h))
                segs.append(("pad", GamePad(0x2000, 0, 0), 2))
                segs.append(("pad", GamePad(0, 0, 0), 22))
                dur = h + 24
            elif kind == "jump":
                h = rng_py.randint(1, 6)
                sx = rng_py.choice((-100, 0, 100))
                sy = rng_py.choice((-100, 0, 100))
                segs.append(("pad", GamePad(0x8000, sx, sy), h))
                segs.append(("pad", GamePad(0, sx, sy), 18))
                dur = h + 18
            elif kind == "punch":
                segs.append(("pad", GamePad(0x4000, 0, 0), 1))
                segs.append(("pad", GamePad(0, 0, 0), 12))
                dur = 13
            else:
                dur = rng_py.randint(1, 10)
                segs.append(("pad", GamePad(0, 0, 0), dur))
            tot_f += dur
        if tot_f <= 95:
            seqs.append((f"c{t}", ("segs", segs)))

    for tag, spec in seqs:
        C.restore_mutable(jp_gen, gj, dropped_snap); sj.refresh_base()
        seq_pads = []
        aborted = False
        if spec == []:
            pass
        elif spec[0] == "run_brake":
            _, ax, az, d1 = spec
            for _ in range(d1):
                p = steer_to(sj, ax, az, btn=0); gj.step_game(p); seq_pads.append(p)
                if sj.action == 0x1535 or sj.level != 26: aborted = True; break
        else:
            for _, pad, dur in spec[1]:
                for _ in range(dur):
                    gj.step_game(pad); seq_pads.append(pad)
                    if sj.action == 0x1535 or sj.level != 26: aborted = True; break
                if aborted: break
        if aborted:
            continue
        tail = enter_stationary_cage_act2(gj, sj, cx, cz)
        if tail is None:
            continue
        r = sj.rng
        full_c = dropped_pads + seq_pads + tail
        ef = len(full_c) - n_court
        if r not in rngs or ef < rngs[r][0]:
            rngs[r] = (ef, tag, full_c)

    print(f"Collected {len(rngs)} distinct REAL L4A1 spawn RNGs from stationary cage ({time.time()-t0:.1f}s)!", flush=True)

    # Test ALL distinct real spawn RNGs through bbh_1405!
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
            if sj.coins >= 53:
                print(f"  >>> REAL HIT! c={sj.coins:2d}/68 ef={ef:+3d}f tag={tag:14s} rng=0x{r:04x} d={d:.2f}u", flush=True)

    hits.sort(reverse=True)
    print(f"\nREAL 0.00u syncs to rel=1405: {len(hits)} / {len(rngs)} ({time.time()-t0:.1f}s)! Top 15:", flush=True)
    for co, _, ef, tag, r, _ in hits[:15]:
        print(f"  c={co:2d}/68 ef={ef:+4d}f tag={tag:14s} rng=0x{r:04x}", flush=True)

    for idx in range(min(5, len(hits))):
        co, _, ef, tag, r, full_c = hits[idx]
        out_p = os.path.join(OUT_DIR, f"seed_v2_cage_c{co}_ef{ef:+d}_{tag}_r{r:04x}.m64")
        C.save_m64(out_p, hdr_jp, list(p26) + full_c + bbh_1405)
        print(f"SAVED {os.path.basename(out_p)} (len={len(p26)+len(full_c)+len(bbh_1405)}, c={co}/68, ef={ef:+d}f)", flush=True)


if __name__ == "__main__":
    main()
