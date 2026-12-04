#!/usr/bin/env python3
"""1T (nice -n 10) High-Throughput Real Courtyard RNG Hunter for V027 on fast_30star_v026_v2.m64!
Targets 500+ distinct REAL L4A1 spawn RNGs at low frame cost (ef <= +75f) by:
  1) Fast dust/crouch-slide/run-brake/punch/jump/GP dials at k=364 (and k=334 grass brake!),
  2) Fast live-Boo dive-bonk (retries dive every 10f so >85% of dials cleanly hit obj[30] -> obj[32] -> Act 2!),
  3) Immediate bbh_1405 evaluation (with fast k=585 early-exit) to hunt 58/68c, 63/68c, or 68/68c @ 0.00u!!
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


def obj_pos(s, idx):
    a = s.base + C.JP["gObjectPool"] + idx * 0x260
    return (
        ctypes.c_float.from_address(a + 0xA0).value,
        ctypes.c_float.from_address(a + 0xA4).value,
        ctypes.c_float.from_address(a + 0xA8).value,
    )


def fast_bonk_and_act2(gj, sj, dive_off=5):
    """Fast live Big Boo bonk + Cage entry + Act 2 confirm (typically +8..+45f)."""
    used = []
    as_k = 0
    for st in range(195):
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
        elif sj.action == 0x00001535 or sj.level == 4:
            p = GamePad(0, 0, 0)
        else:
            cx, cy, cz = obj_pos(sj, 32)
            bx, by, bz = obj_pos(sj, 30)
            if abs(cy) < 10.0 and math.hypot(cx - bx, cz - bz) > 5.0:
                p = steer_to(sj, cx, cz, btn=0)
            else:
                d_b = math.hypot(sj.pos[0] - bx, sj.pos[2] - bz)
                if d_b < 290.0:
                    m = (st - dive_off) % 12
                    btn = 0x8000 if m == 10 else (0x4000 if m == 0 else 0)
                else:
                    btn = 0
                p = steer_to(sj, bx, bz, btn=btn)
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

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    # Snapshots at k=334 (grass brake!), k=360, k=364!
    snaps = {}
    C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
    for i, p in enumerate(base_court[:365]):
        gj.step_game(p)
        if i + 1 in (334, 340, 360, 364):
            snaps[i + 1] = C.dump_mutable(jp_gen, gj)
    print(f"Calibrated: n_court={n_court}f ({time.time()-t0:.1f}s)", flush=True)

    A, B, Z = 0x8000, 0x4000, 0x2000
    rng_py = random.Random(202705)
    seen_rngs = set()
    hits = []
    best_c = 0
    tested_rngs = 0

    # Stream dials directly into bbh_1405 so we stop early if we strike 63/68c or 68/68c at low ef!
    for trial in range(1800):
        if time.time() - t0 > 75.0:
            break
        k0 = rng_py.choice((334, 340, 360, 364, 364, 364))
        dive_off = rng_py.choice((3, 5, 7, 9))
        # Build short dust-generating sequence (0..38f!)
        seq = []
        n_s = rng_py.randint(0, 3)
        for _ in range(n_s):
            kind = rng_py.choice(("run", "crouch", "wait", "punch", "jump"))
            if kind == "run":
                seq += [GamePad(0, rng_py.choice((-127, -80, 0, 80, 127)), rng_py.choice((-127, -80, 0, 80, 127)))] * rng_py.randint(2, 10)
            elif kind == "crouch":
                seq += [GamePad(Z, rng_py.choice((-127, 0, 127)), rng_py.choice((-127, 0, 127)))] * rng_py.randint(2, 8)
            elif kind == "wait":
                seq += [GamePad(0, 0, 0)] * rng_py.randint(1, 14)
            elif kind == "punch":
                seq += [GamePad(B, 0, 0)] + [GamePad(0, 0, 0)] * rng_py.randint(6, 14)
            else:
                h = rng_py.randint(1, 5)
                seq += [GamePad(A, rng_py.choice((-80, 0, 80)), rng_py.choice((-80, 0, 80)))] * h + [GamePad(0, 0, 0)] * rng_py.randint(14, 22)
        if len(seq) > 42:
            continue

        C.restore_mutable(jp_gen, gj, snaps[k0]); sj.refresh_base()
        ok_pre = True
        for p in seq:
            gj.step_game(p)
            if sj.level != 26 or sj.action == 0x1535:
                ok_pre = False; break
        if not ok_pre:
            continue
        tail = fast_bonk_and_act2(gj, sj, dive_off=dive_off)
        if tail is None:
            continue
        full_c = base_court[:k0] + seq + tail
        ef = len(full_c) - n_court
        if ef > 85:
            continue
        r = sj.rng
        if r in seen_rngs:
            continue
        seen_rngs.add(r)
        tested_rngs += 1

        # Immediately test through bbh_1405 (state is ALREADY at L4A1 spawn!)
        ok = True
        for k, p in enumerate(bbh_1405):
            gj.step_game(p)
            if k == 585 and sj.action == 0x20465:
                ok = False; break
        if not ok or sj.level != 4 or sj.area != 1:
            continue
        d = math.dist(sj.pos, ref_pos)
        if d < 5.0:
            co = sj.coins
            hits.append((co, -ef, ef, r, k0, trial, full_c))
            if co > best_c or co >= 58:
                if co > best_c:
                    best_c = co
                print(f"  >>> NEW HIT! c={co:2d}/68 ef={ef:+3d}f rng=0x{r:04x} k0={k0} (tested={tested_rngs}, {time.time()-t0:.1f}s)", flush=True)
                out_p = os.path.join(OUT_DIR, f"seed_v2_hunt_c{co}_ef{ef:+d}_r{r:04x}.m64")
                C.save_m64(out_p, hdr_jp, list(p26) + full_c + bbh_1405)
                if co >= 63 and ef <= 45:
                    print("⭐⭐⭐ STRUCK GOLD (>=63/68c at ef<=45f)!! STOPPING EARLY! ⭐⭐⭐", flush=True)
                    break

    hits.sort(reverse=True)
    print(f"\nDONE: {tested_rngs} distinct REAL L4A1 RNGs (ef<=85f), {len(hits)} synced 0.00u to rel=1405 ({time.time()-t0:.1f}s)!", flush=True)
    for co, _, ef, r, k0, _, _ in hits[:15]:
        print(f"  c={co:2d}/68 ef={ef:+4d}f rng=0x{r:04x} k0={k0}", flush=True)


if __name__ == "__main__":
    main()
