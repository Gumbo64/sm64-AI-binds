#!/usr/bin/env python3
"""1T (nice -n 10) Live-Boo Courtyard RNG Dialer for V027 on fast_30star_v026_v2.m64 (35,836f)!
At k=364 (right next to Courtyard Big Boo obj[30]!), executes fast 0..75f dust/crouch/jump/GP/wait
dials, then tracks LIVE obj[30] (Big Boo) -> bonks it -> tracks LIVE obj[32] (Cage) -> enters L4A1 Act 2,
and tests all distinct REAL L4A1 spawn RNGs through bbh_1405 (0.00u Lockstep to rel=1405)!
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


def bonk_boo_and_enter_act2(gj, sj, as_wait=0):
    """Track live obj[30] (Big Boo) -> bonk -> track live obj[32] (Cage) -> L4A1 Act 2."""
    used = []
    as_k = 0
    for st in range(250):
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
        elif sj.action == 0x00001535 or sj.level == 4:
            p = GamePad(0, 0, 0)
        else:
            cx, cy, cz = obj_pos(sj, 32)
            bx, by, bz = obj_pos(sj, 30)
            if abs(cy) < 10.0 and math.hypot(cx - bx, cz - bz) > 5.0:
                p = steer_to(sj, cx, cz, btn=0)
            else:
                d_b = math.hypot(sj.pos[0] - bx, sj.pos[2] - bz)
                if d_b < 240.0 and st % 10 == 0 and (sj.action & 0x800) == 0:
                    btn = 0x8000
                elif d_b < 240.0 and st % 10 == 2:
                    btn = 0x4000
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
    C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
    pre = base_court[:364]
    for p in pre:
        gj.step_game(p)
    snap_364 = C.dump_mutable(jp_gen, gj)
    print(f"Calibrated: n_court={n_court}f bbh_1405={len(bbh_1405)}f ({time.time()-t0:.1f}s)", flush=True)

    # Generate 450 fast low-cost courtyard dust/wait/jump/GP dials right at k=364!
    A, B, Z = 0x8000, 0x4000, 0x2000
    cands = []
    for w in range(0, 45):
        cands.append((f"w{w}", [GamePad(0, 0, 0)] * w))
    for w in range(0, 25):
        cands.append((f"b+w{w}", [GamePad(B, 0, 0)] + [GamePad(0, 0, 0)] * (12 + w)))
        cands.append((f"z+w{w}", [GamePad(Z, 0, 0)] * 3 + [GamePad(0, 0, 0)] * w))
    for h in (1, 2, 3, 5, 7):
        for w in (0, 2, 5, 8, 12):
            cands.append((f"j{h}+w{w}", [GamePad(A, 0, 0)] * h + [GamePad(0, 0, 0)] * (22 + w)))
    for h in (1, 3, 5):
        for dz in (2, 4, 6, 8):
            for w in (0, 3, 6):
                cands.append((f"gp{h}_{dz}+w{w}", [GamePad(A, 0, 0)] * h + [GamePad(0, 0, 0)] * dz + [GamePad(Z, 0, 0)] + [GamePad(0, 0, 0)] * (30 + w)))
    # Short run+brake dust bursts (huge RNG diversity at +4..+24f!)
    rng_py = random.Random(2777)
    for t in range(300):
        n_s = rng_py.randint(1, 3)
        seq = []
        for _ in range(n_s):
            sx = rng_py.choice((-127, -80, 0, 80, 127))
            sy = rng_py.choice((-127, -80, 0, 80, 127))
            btn = rng_py.choice((0, 0, 0, Z, B))
            dur = rng_py.randint(2, 10)
            seq += [GamePad(btn, sx, sy)] * dur
        if len(seq) <= 32:
            cands.append((f"d{t}", seq))

    rngs = {}  # spawn_rng -> (ef, tag, full_court)
    for tag, seq in cands:
        C.restore_mutable(jp_gen, gj, snap_364); sj.refresh_base()
        ok_pre = True
        for p in seq:
            gj.step_game(p)
            if sj.level != 26 or sj.action == 0x1535:
                ok_pre = False; break
        if not ok_pre:
            continue
        tail = bonk_boo_and_enter_act2(gj, sj, as_wait=0)
        if tail is None:
            continue
        r = sj.rng
        full_c = pre + seq + tail
        ef = len(full_c) - n_court
        if ef <= 95 and (r not in rngs or ef < rngs[r][0]):
            rngs[r] = (ef, tag, full_c)

    print(f"Collected {len(rngs)} distinct REAL low-cost (ef<=95f) L4A1 spawn RNGs from {len(cands)} dials ({time.time()-t0:.1f}s)!", flush=True)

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
                print(f"  >>> REAL HIT!! c={sj.coins:2d}/68 ef={ef:+3d}f tag={tag:12s} rng=0x{r:04x} d={d:.2f}u", flush=True)

    hits.sort(reverse=True)
    print(f"\nREAL 0.00u syncs to rel=1405: {len(hits)} / {len(rngs)} ({time.time()-t0:.1f}s)! Top 15:", flush=True)
    for co, _, ef, tag, r, _ in hits[:15]:
        print(f"  c={co:2d}/68 ef={ef:+4d}f tag={tag:12s} rng=0x{r:04x}", flush=True)

    for idx in range(min(5, len(hits))):
        co, _, ef, tag, r, full_c = hits[idx]
        out_p = os.path.join(OUT_DIR, f"seed_v2_live_c{co}_ef{ef:+d}_{tag}_r{r:04x}.m64")
        C.save_m64(out_p, hdr_jp, list(p26) + full_c + bbh_1405)
        print(f"SAVED {os.path.basename(out_p)} (len={len(p26)+len(full_c)+len(bbh_1405)}, c={co}/68, ef={ef:+d}f)", flush=True)


if __name__ == "__main__":
    main()
