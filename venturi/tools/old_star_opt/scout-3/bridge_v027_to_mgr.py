#!/usr/bin/env python3
"""1T (nice -n 10) Deterministic JP East Tilter -> East Yard Boo (78) -> East Fence Wall-Kick ->
Red Coin (36) -> Open East Pit -> East MGR Door (2) -> Inside MGR Room (1287, -2457, 195) bridge!
Bridges JP obj[90] East Tilter (+10..15f vs US) cleanly onto US 7310M's u=36602..36727 Lockstep!
"""
from __future__ import annotations

import ctypes
import math
import os
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

A, B, Z = 0x8000, 0x4000, 0x2000


def stick_toward(sj, tx: float, tz: float, mag: int = 127) -> tuple[int, int]:
    dx = tx - sj.pos[0]
    dz = tz - sj.pos[2]
    world_ang = math.atan2(dx, dz)
    cam_yaw = C.read_i16(sj.base, C.JP["gLakituState"] + C.LAKITU_yaw) * math.pi / 32768.0
    rel = world_ang - cam_yaw
    return max(-128, min(127, int(round(math.sin(rel) * mag)))), max(-128, min(127, int(round(-math.cos(rel) * mag))))


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    _, us_all = C.load_m64(C.US_M64)

    # Load +5f seed at rel=1405 (pos=(2691.6, 761.9, 2101.4))
    seed_path = os.path.join(BASE, "runs/old_star_opt/scout-3/v027_bbh_100c/seed_v2_inflight_c53_ef+5.m64")
    hdr_jp, p_seed = C.load_m64(seed_path)

    g_jp = jp_gen.create_game(); sj = C.FastState(g_jp, C.JP)
    for p in p_seed: g_jp.step_game(p)
    snap_1405 = C.dump_mutable(jp_gen, g_jp)
    c0 = sj.coins
    print(f"Start: len={len(p_seed)} c={c0} pos={tuple(round(x,1) for x in sj.pos)} act=0x{sj.action:08x}")

    # Step 1: Tilt JP obj[90] and jump/dive cleanly into East Yard (x>3150, y==0, z~2250..2400)!
    # Remember: US jumped at rel=1406 and bounced off tilted obj[90] at rel=1417.
    # On JP, walk east onto obj[90] (x~2880..2980) so obj[90] tilts east, then jump/dive east into East Yard!
    best_land = None
    for walk_f in range(6, 22):
        for act_m in ("jump_dive", "dive", "walk_fall"):
            C.restore_mutable(jp_gen, g_jp, snap_1405); sj.refresh_base()
            pads = []
            # Walk toward (3100, 2100) for walk_f frames
            for _ in range(walk_f):
                sx, sy = stick_toward(sj, 3150.0, 2120.0, 127)
                p = GamePad(0, sx, sy); g_jp.step_game(p); pads.append(p)
            if act_m == "jump_dive":
                sx, sy = stick_toward(sj, 3283.0, 2342.0, 127)
                p = GamePad(A, sx, sy); g_jp.step_game(p); pads.append(p)
                for _ in range(3):
                    sx, sy = stick_toward(sj, 3283.0, 2342.0, 127)
                    p = GamePad(0, sx, sy); g_jp.step_game(p); pads.append(p)
                sx, sy = stick_toward(sj, 3283.0, 2342.0, 127)
                p = GamePad(B, sx, sy); g_jp.step_game(p); pads.append(p)
            elif act_m == "dive":
                sx, sy = stick_toward(sj, 3283.0, 2342.0, 127)
                p = GamePad(B, sx, sy); g_jp.step_game(p); pads.append(p)
            # Guide air/land toward East Yard solid floor (3320, 0, 2342)
            for _ in range(48):
                if abs(sj.pos[1]) <= 2.0 and sj.pos[0] > 3220.0 and sj.pos[2] > 2100.0:
                    d_t = math.hypot(sj.pos[0] - 3283.0, sj.pos[2] - 2342.0)
                    cand = (len(pads), d_t, walk_f, act_m, tuple(round(x,1) for x in sj.pos), pads)
                    if best_land is None or (d_t < 150 and len(pads) < best_land[0]) or (best_land[1] >= 150 and d_t < best_land[1]):
                        best_land = cand
                    break
                sx, sy = stick_toward(sj, 3360.0, 2342.0, 127)
                p = GamePad(0, sx, sy); g_jp.step_game(p); pads.append(p)

    if best_land:
        print(f"Best East Yard land: +{best_land[0]}f (vs US +27f..+45f) d_target={best_land[1]:.1f}u walk_f={best_land[2]} mode={best_land[3]} pos={best_land[4]}")
    else:
        print("Failed to land in East Yard! Checking obj[90] pitch:")
        C.restore_mutable(jp_gen, g_jp, snap_1405); sj.refresh_base()
        for f in range(30):
            sx, sy = stick_toward(sj, 3150.0, 2100.0, 127)
            g_jp.step_game(GamePad(0, sx, sy))
            addr = sj.base + C.JP["gObjectPool"] + 90 * 0x260
            pitch = ctypes.c_int32.from_address(addr + 0xC8).value
            print(f"  f={f:2d} M=({sj.pos[0]:6.1f},{sj.pos[1]:6.1f},{sj.pos[2]:6.1f}) act=0x{sj.action:08x} p90={pitch}")
        return

    # Step 2: From East Yard landing, steer right to (3283, 0, 2342) & hand off to US Lockstep u=36617 -> 36727 (East MGR Door)!
    g_us = us_gen.create_game(); su = C.FastState(g_us, C.US)
    for i in range(36617): g_us.step_game(us_all[i])
    snap_u_yard = C.dump_mutable(us_gen, g_us)
    print(f"US at u=36617 (rel=1450): pos={tuple(round(x,1) for x in su.pos)} act=0x{su.action:08x}")

    C.restore_mutable(jp_gen, g_jp, snap_1405); sj.refresh_base()
    pads = list(best_land[5])
    for p in pads: g_jp.step_game(p)
    # Wait/walk onto (3283.1, 0.0, 2342.1) and stop!
    for _ in range(35):
        d = math.hypot(sj.pos[0] - 3283.1, sj.pos[2] - 2342.1)
        if d < 12.0 and sj.pos[1] < 2.0 and sj.action in (0x04000440, 0x0C400201, 0x00000444):
            break
        mag = min(127, max(35, int(d * 2.0)))
        sx, sy = stick_toward(sj, 3283.1, 2342.1, mag)
        p = GamePad(0, sx, sy); g_jp.step_game(p); pads.append(p)
    print(f"At East Yard sync: +{len(pads)}f (vs US +45f) c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)} act=0x{sj.action:08x}")

    # Hand off to LockstepSession u=36617 -> 36727!
    C.restore_mutable(us_gen, g_us, snap_u_yard)
    tail = []
    sess = C.LockstepSession(g_us, 36617, g_jp, us_all, jp_pads_out=tail, prev_jp_btn=0, jp_gen=jp_gen)
    while sess.u_idx < 36727 and len(tail) < 150:
        sess.step_once()
        if sess.u_idx in (36620, 36635, 36672, 36692, 36712, 36727):
            print(f"  LS u={sess.u_idx} +{len(pads)+len(tail):3d}f c={sj.coins} (+{sj.coins-c0}) M=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) U=({su.pos[0]:6.1f},{su.pos[1]:7.1f},{su.pos[2]:6.1f}) act=0x{sj.action:08x}")


if __name__ == "__main__":
    main()
