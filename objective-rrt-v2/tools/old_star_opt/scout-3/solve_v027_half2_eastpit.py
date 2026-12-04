#!/usr/bin/env python3
"""1T (nice -n 10) Prototype & Verify HALF 2 of V027 on JP WASM:
  rel=1405 (68c on East Tilting Bridge)
  -> Stay on JP Tilter (+10f) -> drop into East Yard (3200, 0, 2054)
  -> Kill East Yard Blue-Coin Boo obj[78] (+5c = 73c)
  -> Grab Red Coin obj[36] (2856, 50, 2144) (+2c = 75c) & drop down Open East Pit!
  -> Land Basement -> Open East MGR Door (1680, -2457, 209) -> INSIDE MGR at rel~1570 with 75c!!
"""
from __future__ import annotations

import ctypes
import math
import os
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


def main():
    t0 = time.time()
    os.makedirs(OUT_DIR, exist_ok=True)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    _, p26 = C.load_m64(os.path.join(BASE, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    _, us_all = C.load_m64(C.US_M64)

    g_jp = jp_gen.create_game(); g_us = us_gen.create_game()
    for p in p26: g_jp.step_game(p)
    for i in range(34685): g_us.step_game(us_all[i])
    all_pads = []
    sess = C.LockstepSession(g_us, 34685, g_jp, us_all, jp_pads_out=all_pads, prev_jp_btn=p26[-1].button, jp_gen=jp_gen)
    while sess.u_idx < 35167: sess.step_once()
    ctypes.c_uint16.from_address(sess.sj.base + C.JP["gRandomSeed16"]).value = sess.su.rng
    while sess.u_idx < 36572: sess.step_once()
    sj = sess.sj
    snap_1405 = C.dump_mutable(jp_gen, g_jp)
    print(f"At rel=1405: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) c={sj.coins}", flush=True)

    # Phase 1: Drop cleanly off JP Tilting Trapdoor onto East Yard (y=0) WITHOUT bonking (no 0x10208b0!),
    # grabbing obj[78] (+5c) and obj[36] (+2c -> 75c) and falling down East Pit (2932, -11, 2009) -> Basement (y < -2300)!
    # Quick beam from rel=1405 -> East Yard -> c>=75 -> y < -2300 (Basement) -> East MGR Door (1519, -2457, 186)!
    # Stage 0: drop to y < 200 (East Yard)
    # Stage 1: get c >= 73 (East Yard Blue-Coin Boo obj[78]!)
    # Stage 2: drop into East Pit (y < -500) with c >= 75 (or >= 73)
    # Stage 3: enter East MGR Door (x < 1450, y < -2300)!
    beam = [(0.0, snap_1405, [], False, 0)]
    best_stg = 0
    for step in range(180):
        by_k = {}
        for _, sn, ps, pa, stg in beam:
            C.restore_mutable(jp_gen, g_jp, sn)
            x0, y0, z0 = sj.pos
            act = sj.action
            bx, by, bz = obj_pos(sj, 78)  # East Yard Blue-Coin Boo!
            if stg == 0:
                tx, tz = 3278.0, 2267.0
            elif stg == 1:
                tx, tz = bx, bz
            elif stg == 2:
                tx, tz = 2856.0, 2144.0 if sj.coins < 75 else 2910.0
                if sj.coins >= 75:
                    tx, tz = 2850.0, 1950.0  # Open East Pit!
            else:
                tx, tz = (1500.0, 186.0) if y0 < -2200.0 else (2115.0, 868.0)

            to_t = math.atan2(tx - x0, tz - z0)
            cands = []
            if (act & 0x800) == 0:
                for da in (0.0, 0.5, -0.5, 1.2, -1.2, math.pi):
                    diff = to_t + da - sj.lakitu_yaw * (math.pi / 32768.0)
                    sx, sy = max(-127, min(127, int(round(127*math.sin(diff))))), max(-127, min(127, int(round(-127*math.cos(diff)))))
                    cands.append((GamePad(0, sx, sy), False))
                    if not pa: cands.append((GamePad(0x8000, sx, sy), True))
                cands.append((steer_to(sj, tx, tz, btn=0x4000), False))
                if not pa: cands.append((steer_to(sj, tx, tz, btn=0xA000), True))
            else:
                for da in (0.0, 0.6, -0.6, 1.5, -1.5, math.pi):
                    diff = to_t + da - sj.lakitu_yaw * (math.pi / 32768.0)
                    sx, sy = max(-127, min(127, int(round(127*math.sin(diff))))), max(-127, min(127, int(round(-127*math.cos(diff)))))
                    cands.append((GamePad(0, sx, sy), False))
                    if sj.vel[1] > 4.0 and pa: cands.append((GamePad(0x8000, sx, sy), True))
                cands.append((steer_to(sj, tx, tz, btn=0x4000), False))
                cands.append((GamePad(0x2000, 0, 0), False))

            for p, npa in cands:
                C.restore_mutable(jp_gen, g_jp, sn)
                g_jp.step_game(p)
                if sj.level != 4:
                    continue
                x, y, z = sj.pos
                nstg = stg
                if nstg == 0 and y < 120.0:
                    nstg = 1
                if nstg == 1 and sj.coins >= 73:
                    nstg = 2
                if nstg == 2 and y < -300.0:
                    nstg = 3
                if nstg == 3 and y < -2300.0 and x < 1420.0:
                    print(f"\n⭐⭐⭐ INSIDE EAST MGR CORRIDOR AT rel={1405+step+1} (vs US 1545 -> {1405+step+1-1545:+d}f!!) pos=({x:.1f},{y:.1f},{z:.1f}) c={sj.coins} act=0x{sj.action:08x} ({time.time()-t0:.1f}s)!! ⭐⭐⭐", flush=True)
                    return
                if nstg > best_stg:
                    best_stg = nstg
                    print(f"  >>> STAGE {nstg} at rel={1405+step+1}: pos=({x:.1f},{y:.1f},{z:.1f}) c={sj.coins} act=0x{sj.action:08x} ({time.time()-t0:.1f}s)", flush=True)
                if nstg == 0:
                    sc = y * 1.2 + math.hypot(x - 3278.0, z - 2267.0) * 0.4
                elif nstg == 1:
                    bx2, _, bz2 = obj_pos(sj, 78)
                    sc = -1000.0 + math.hypot(x - bx2, z - bz2) - sj.coins * 40.0
                elif nstg == 2:
                    sc = -2500.0 + y * 0.8 + math.hypot(x - 2856.0, z - 2050.0) - sj.coins * 90.0
                else:
                    sc = -5000.0 + math.hypot(x - 1400.0, z - 186.0) + max(0.0, y + 2457.0) * 0.4 - sj.coins * 50.0
                k = (nstg, sj.coins, int(x // 90), int(y // 140), int(z // 90), 1 if (sj.action & 0x800) == 0 else 0)
                if k not in by_k or sc < by_k[k][0]:
                    by_k[k] = (sc, C.dump_mutable(jp_gen, g_jp), ps + [p], npa, nstg, x, y, z, sj.coins, sj.action)
        nxt = sorted(by_k.values(), key=lambda t: t[0])
        if not nxt:
            print(f"Beam emptied at step={step}!", flush=True); break
        if (step + 1) % 20 == 0:
            b = nxt[0]
            print(f"  step={step+1:3d} (rel={1405+step+1}): n={len(nxt):3d} stg={b[4]} pos=({b[5]:.0f},{b[6]:.0f},{b[7]:.0f}) c={b[8]} act=0x{b[9]:x} ({time.time()-t0:.1f}s)", flush=True)
        beam = [(t[0], t[1], t[2], t[3], t[4]) for t in nxt[:55]]
        if time.time() - t0 > 55.0:
            break


if __name__ == "__main__":
    main()
