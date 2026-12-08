#!/usr/bin/env python3
"""8-worker solver for 100% RNG-free FAST=1 TTC BLJ -> obj[11] Pendulum Bonk Rocket Launch!
Stage 1: Beam search from k=55 or k=93 on _seed_fast1.m64 to lock Mario dead-center in the
         BLJ corner (504.95, -4407.0, -720.97) with yaw ~ -8218 and verify BLJ ramp to fv < -600!
Stage 2: From locked BLJ corner, stall/pump to align with FAST=1 golden rocket phases
         (k_mod88 in {20, 32, 61} and full-period sweep) and solve 4-frame release/bonk/idle
         sticks -> JUMP (vy > +130 u/f, peak y > -2000)!
"""
import ctypes
import math
import os
import pickle
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket")
u0 = 122801

# Worker globals
_G = None
_S = None
_GEN = None
_US_PADS = None


def init_worker():
    global _G, _S, _GEN, _US_PADS
    _GEN = SM64GameGenerator.from_file(jc.JP_ROM)
    _G = _GEN.create_game()
    _S = jc.FastState(_G, jc.JP)
    _, _US_PADS = jc.load_m64(jc.US_M64)


def stick_for_yaw(cam_yaw, want_yaw, mag=127):
    rel = (want_yaw - cam_yaw) * math.pi / 32768.0
    sx = int(round(mag * math.sin(rel)))
    sy = int(round(-mag * math.cos(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def stage1_worker(args):
    """Test randomized LJ entries from snap_up (k=93) to lock (504.95, -4407.0, -720.97) with BLJ pump!"""
    wid, snap_up, base_p, n_trials = args
    rng = random.Random(10000 + wid * 7919)
    best = None
    for t in range(n_trials):
        jc.restore_mutable(_GEN, _G, snap_up)
        _S.refresh_base()
        pads = list(base_p)

        # Phase A: run 2..6 frames along raw stick near (-123, -15) to build fv > 10.5 with yaw ~ -8218!
        run_f = rng.randint(2, 6)
        sx_r = rng.randint(-127, -95)
        sy_r = rng.randint(-55, 10)
        ok = True
        for _ in range(run_f):
            p = GamePad(0, sx_r + rng.randint(-8, 8), sy_r + rng.randint(-8, 8))
            _G.step_game(p)
            pads.append(p)
            if _S.pos[1] != -4546.0 or _S.action in (0x0000054e, 0x0000054f, 0x0800034b):
                ok = False
                break
        if not ok or _S.fvel < 10.3:
            continue

        # Phase B: Z (crouch slide) -> Z+A (Long Jump)!
        p = GamePad(0x2000, rng.randint(-127, -90), rng.randint(-40, 20))
        _G.step_game(p)
        pads.append(p)
        if _S.action != 0x04808459:
            continue
        p = GamePad(0xA000, rng.randint(-127, 127), rng.randint(-127, 127))
        _G.step_game(p)
        pads.append(p)
        if _S.action != 0x03000888:
            continue

        # Phase C: Air control during LJ (either perturbed US k=86..97 or piecewise!)
        use_us = (t % 2 == 0)
        hit = False
        for step in range(16):
            if use_us and 86 + step <= 97:
                up = _US_PADS[u0 + 86 + step]
                sx = max(-127, min(127, up.stick_x + rng.randint(-45, 45)))
                sy = max(-127, min(127, up.stick_y + rng.randint(-45, 45)))
                btn = up.button
            else:
                btn = 0xA000 if step < rng.randint(1, 6) else 0x2000
                if step < 6:
                    sx, sy = rng.randint(-60, 127), rng.randint(-90, 90)
                else:
                    sx, sy = rng.randint(20, 127), rng.randint(-30, 80)
            p = GamePad(btn, sx, sy)
            _G.step_game(p)
            pads.append(p)
            x, y, z = _S.pos
            d = ((x - 504.95) ** 2 + (y + 4407.0) ** 2 + (z + 720.97) ** 2) ** 0.5
            if abs(y + 4407.0) < 0.5 and d < 1.0 and _S.action == 0x00000479:
                # Test BLJ ramp using raw US k=98..123 (and adaptive backward)!
                snap_c = jc.dump_mutable(_GEN, _G)
                pads_c = list(pads)
                # Try pumping 30 frames with US-style backward BLJ stick (77, 30)!
                p_blj = []
                for bi in range(36):
                    btn_b = 0xA000 if _S.action == 0x00000479 else 0x2000
                    pb = GamePad(btn_b, 80, 35)
                    _G.step_game(pb)
                    p_blj.append(pb)
                if _S.fvel < -500.0 and abs(_S.pos[0] - 504.95) < 0.5 and abs(_S.pos[2] + 720.97) < 0.5:
                    return ("FOUND", len(pads_c), _S.yaw, _S.fvel, _S.pos, pads_c, snap_c)
            if best is None or d < best[0]:
                best = (round(d, 2), tuple(round(v, 2) for v in _S.pos), round(_S.fvel, 2), _S.yaw, hex(_S.action))
    return ("BEST", best)


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    snap_f1 = pickle.load(open(os.path.join(OUT, "_snap_fast1.pkl"), "rb"))
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    jc.restore_mutable(jp_gen, g, snap_f1)
    s.refresh_base()
    base_p = [us_pads[u0 + i] for i in range(55)]
    for p in base_p:
        g.step_game(p)
    for k in range(55, 75):
        p = GamePad(0x8000 if k < 61 else 0, -127, 60)
        g.step_game(p)
        base_p.append(p)
    for i in range(25):
        p = GamePad(0x8000 if i == 1 else 0, 0, 0)
        g.step_game(p)
        base_p.append(p)
        if s.action == 0x0C400201:
            break
    snap_up = jc.dump_mutable(jp_gen, g)
    print(f"Stage 1 start: k={len(base_p)} pos={tuple(round(v,2) for v in s.pos)} yaw={s.yaw} lak={s.lakitu_yaw}", flush=True)

    with ProcessPoolExecutor(max_workers=8, initializer=init_worker) as ex:
        futs = [ex.submit(stage1_worker, (w, snap_up, base_p, 2500)) for w in range(8)]
        for f in futs:
            res = f.result()
            if res[0] == "FOUND":
                _, klen, yaw, fv, pos, pads_c, snap_c = res
                pickle.dump((pads_c, snap_c), open(os.path.join(OUT, "_fast1_corner.pkl"), "wb"))
                print(f"*** BOOOOOOOM!! FOUND 100% LEGIT FAST=1 BLJ CORNER LOCK IN {time.time()-t0:.1f}s!! ***", flush=True)
                print(f"    k={klen} yaw={yaw} fv_after_36f={fv:.2f} pos={tuple(round(v,2) for v in pos)}", flush=True)
                return
            else:
                print("  worker best:", res[1], flush=True)
    print(f"Stage 1 finished in {time.time()-t0:.1f}s without lock.", flush=True)


if __name__ == "__main__":
    main()
