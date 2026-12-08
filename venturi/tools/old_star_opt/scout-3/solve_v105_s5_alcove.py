#!/usr/bin/env python3
"""1T (nice -n 10) Exact Alcove-Entry FAST=1 Rocket Solver for V105 TTC:S5 (bit 0x10 -> cs_ttc=0x14)!
Exact US 7310M geometry decoded:
  - S5 alcove floor is at y=2114.0, roof blocks y>~2380!
  - Open alcove entry is from NORTH (z=-1800 -> -1068 -> -881 -> -695) at y=1870..2250!
  - Exact grab point: (-1034.1, 2193.0, -695.4) via Z ground-pound (0x2000) or B-dive onto the y=2114 alcove floor!
  - Exact North-wall reflection point: (-358.2, 1873.0, -2030.0) heading NW -> wall-kick reflects SW straight into (-1034, 2223, -695)!
"""
from __future__ import annotations

import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_ROOT = os.path.join(BASE, "runs/old_star_opt/scout-3")
WORK_DIR = os.path.join(OUT_ROOT, "ttc_rocket_fast1")
LAUNCH_M64 = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket/_fast1_rocket_launch.m64")
OUT_M64 = os.path.join(OUT_ROOT, "v105_ttc_s5_fast1_rocket_opt.m64")

# Exact S5 alcove grab center (below the y~2450 roof!) and exact North-wall launch target!
GX, GY, GZ = -1034.1, 2193.0, -695.4
WALL_US = (-358.2, 1873.0, -2030.0)
WALL_N2 = (-600.0, 1950.0, -2030.0)
BIT = 0x10


def steer_fyaw(sj, target_fyaw, btn=0, mag=127.0):
    diff = target_fyaw * (math.pi / 32768.0) - sj.lakitu_yaw * (math.pi / 32768.0)
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))


def steer_to(sj, tx, tz, btn=0, mag=127.0):
    tyaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
    diff = tyaw - sj.lakitu_yaw * (math.pi / 32768.0)
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))


def finish_star_exit(jp_gen, hdr, star_pads):
    g2 = jp_gen.create_game()
    s2 = jc.FastState(g2, jc.JP)
    for p in star_pads:
        g2.step_game(p)
    full = list(star_pads)
    exit_f = None
    for _ in range(340):
        p = jc.save_menu_mash_pad(s2, full[-1].button) if s2.in_save_menu() else GamePad(0, 0, 0)
        g2.step_game(p)
        full.append(p)
        if s2.level == 6 and s2.area == 2 and s2.stars >= 96 and not s2.in_save_menu():
            exit_f = len(full)
            for _ in range(5):
                g2.step_game(GamePad(0, 0, 0))
                full.append(GamePad(0, 0, 0))
            break
    jc.save_m64(OUT_M64, hdr, full)
    print(
        f"  [v105_s5] SAVED {OUT_M64}: len={len(full)} visit={len(full)-145950}f "
        f"exit_f={exit_f} L{s2.level}A{s2.area} stars={s2.stars} cs_ttc=0x{s2.course_stars[13]:02x}",
        flush=True,
    )
    return full


def try_alcove_finish(jp_gen, g, s, sn, ps):
    """Cheap finish tester from anywhere near the S5 alcove (y=1950..2480, d_xz<1100):
    1) Immediate Z ground-pound (0x2000) -> drop onto y=2114 alcove floor / star!
    2) Immediate B-dive (0x4000) aimed at (-1034, -695) or (-1050, -790) -> land on alcove floor -> jump into S5!
    3) Neutral steer-in into (-1034, -695)!
    """
    best_d = 99999.0
    for mode in ("gp", "dive_g", "dive_s5", "dive_in", "air_g"):
        jc.restore_mutable(jp_gen, g, sn)
        c = list(ps)
        for t in range(32):
            if s.stars >= 96 and (s.course_stars[13] & BIT) != 0:
                return c, 0.0
            if s.stars >= 96 or s.pos[1] < 1850.0:
                break
            d = math.dist(s.pos, (GX, GY, GZ))
            if d < best_d:
                best_d = d
            if mode == "gp":
                if t == 0:
                    p = GamePad(0x2000, 0, 0)
                elif (s.action & 0x800) == 0:
                    # Landed on alcove floor (y=2114)! Steer & jump straight into S5!
                    p = steer_to(s, -1050.0, -790.0, btn=0x8000 if (t % 2 == 1) else 0)
                else:
                    p = GamePad(0, 0, 0)
            elif mode == "dive_g":
                if t == 0:
                    p = steer_to(s, GX, GZ, btn=0x4000)
                elif (s.action & 0x800) == 0:
                    p = steer_to(s, -1050.0, -790.0, btn=0x8000 if (t % 2 == 1) else 0)
                else:
                    p = steer_to(s, GX, GZ, btn=0)
            elif mode == "dive_s5":
                if t == 0:
                    p = steer_to(s, -1050.0, -790.0, btn=0x4000)
                elif (s.action & 0x800) == 0:
                    p = steer_to(s, -1050.0, -790.0, btn=0x8000 if (t % 2 == 1) else 0)
                else:
                    p = steer_to(s, -1050.0, -790.0, btn=0)
            elif mode == "dive_in":
                # Aim slightly north-west at the alcove entrance (-1034, -840) then steer south into star!
                if t == 0:
                    p = steer_to(s, -1034.0, -840.0, btn=0x4000)
                elif (s.action & 0x800) == 0:
                    p = steer_to(s, -1050.0, -790.0, btn=0x8000 if (t % 2 == 1) else 0)
                else:
                    p = steer_to(s, -1050.0, -790.0, btn=0)
            else:
                if (s.action & 0x800) == 0:
                    p = steer_to(s, -1050.0, -790.0, btn=0x8000 if (t % 2 == 1) else 0)
                elif math.hypot(s.pos[0] - GX, s.pos[2] - GZ) < 220.0 and 2120.0 <= s.pos[1] <= 2380.0:
                    p = GamePad(0x2000, 0, 0)
                else:
                    p = steer_to(s, GX, GZ, btn=0)
            g.step_game(p)
            c.append(p)
        if s.stars >= 96 and (s.course_stars[13] & BIT) != 0:
            return c, 0.0
    return None, best_d


def main():
    t0 = time.time()
    os.makedirs(WORK_DIR, exist_ok=True)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, r_pads = jc.load_m64(LAUNCH_M64)

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    g_t = jp_gen.create_game()
    s_t = jc.FastState(g_t, jc.JP)

    for f in range(146509):
        g.step_game(r_pads[f])
    base_pads = list(r_pads[:146509])
    p = GamePad(0, 0, 0)
    g.step_game(p)
    base_pads.append(p)
    base_snap = jc.dump_mutable(jp_gen, g)

    beam = [(0.0, base_snap, list(base_pads), False, s.pos[0], s.pos[1], s.pos[2], s.fvel, s.yaw)]
    best_try = (99999.0, None, None)
    try_seen = set()

    steer_offs = (0, 5000, -5000, 11000, -11000, 16384, -16384, 24000, -24000, 32768)
    vy_rels = (6.0, 20.0, 36.0, 52.0)

    for leg in range(16):
        by_key = {}
        tries_leg = 0
        for _, sn, ps, pa, x0, y0, z0, fv0, yaw0 in beam:
            delays = (0, 1, 2, 3) if y0 > 1200.0 else ((0, 1, 2) if leg >= 2 else (0, 1))
            for delay in delays:
                for steer_off in steer_offs:
                    for vy_rel in vy_rels:
                        jc.restore_mutable(jp_gen, g, sn)
                        c = list(ps)
                        cur_pa = pa
                        ok_start = True
                        for _ in range(delay):
                            p = GamePad(0, 0, 0)
                            g.step_game(p); c.append(p); cur_pa = False
                            if s.action != 0x000008A7:
                                ok_start = False; break
                        if not ok_start:
                            continue
                        if s.action == 0x000008A7:
                            if cur_pa:
                                p = GamePad(0, 0, 0); g.step_game(p); c.append(p); cur_pa = False
                            p = steer_fyaw(s, s.yaw + steer_off, btn=0x8000)
                            g.step_game(p); c.append(p); cur_pa = True
                        elif (s.action & 0x800) == 0:
                            p = steer_fyaw(s, s.yaw + steer_off, btn=0x8000 if not cur_pa else 0)
                            g.step_game(p); c.append(p); cur_pa = (p.button != 0)

                        for step in range(25):
                            if s.stars >= 96 and (s.course_stars[13] & BIT) != 0:
                                print(
                                    f"\n⭐⭐⭐ DIRECT ALCOVE GRAB [v105_s5] AT leg={leg+1} f={len(c)} (rel={len(c)-146239}, {time.time()-t0:.1f}s)!! ⭐⭐⭐",
                                    flush=True,
                                )
                                finish_star_exit(jp_gen, hdr, c)
                                return
                            if s.stars >= 96:
                                break
                            x, y, z = s.pos
                            dxz = math.hypot(x - GX, z - GZ)
                            # Check alcove entry finish at the EXACT alcove altitude band y in [1950..2480]!
                            if 1950.0 <= y <= 2480.0 and dxz <= 1150.0:
                                tk = (int(x // 85), int(y // 70), int(z // 85))
                                if tk not in try_seen:
                                    try_seen.add(tk)
                                    tries_leg += 1
                                    got, dd = try_alcove_finish(jp_gen, g_t, s_t, jc.dump_mutable(jp_gen, g), c)
                                    if got is not None:
                                        print(
                                            f"\n⭐⭐⭐ BOOOOOOM!! ALCOVE-FINISH GRAB [v105_s5] FROM leg={leg+1} @({x:.0f},{y:.0f},{z:.0f}) -> f={len(got)} (rel={len(got)-146239}, {time.time()-t0:.1f}s)!! ⭐⭐⭐",
                                            flush=True,
                                        )
                                        finish_star_exit(jp_gen, hdr, got)
                                        return
                                    if dd < best_try[0]:
                                        best_try = (dd, (x, y, z, s.fvel, s.vel[1], s.yaw, len(c)), list(c))

                            act = s.action
                            if act == 0x000008A7 or ((act & 0x800) == 0 and s.fvel > 120.0 and step >= 2):
                                if s.fvel > 120.0 and y <= 2650.0:  # stay at/below alcove roof!
                                    key = (
                                        int(x // 180),
                                        int(y // 150),
                                        int(z // 180),
                                        int((s.yaw + 32768) // 4096),
                                        1 if act == 0x8A7 else 0,
                                    )
                                    dU = math.dist((x, y, z), WALL_US)
                                    dN = math.dist((x, y, z), WALL_N2)
                                    dG = math.dist((x, y, z), (GX, GY, GZ))
                                    y_err = abs(y - 1900.0) if y > 1700.0 else (1900.0 - y)
                                    score = y_err * 0.8 + min(dU, dN) * 0.7 - min(s.fvel, 350.0) * 1.1
                                    prev = by_key.get(key)
                                    if prev is None or score < prev[0]:
                                        by_key[key] = (score, jc.dump_mutable(jp_gen, g), list(c), cur_pa, x, y, z, s.fvel, s.yaw, dU, dN, dG)
                                break
                            if act in (0x03000886, 0x03000880, 0x03000881, 0x03000882, 0x0100088c):
                                hold_a = (s.vel[1] > vy_rel)
                                p = steer_fyaw(s, s.yaw + steer_off, btn=0x8000 if hold_a else 0)
                                cur_pa = hold_a
                            else:
                                break
                            g.step_game(p); c.append(p)

        vals = sorted(by_key.values(), key=lambda t: t[0])
        if not vals:
            print(f"Beam emptied at leg={leg+1}!", flush=True)
            break

        picked = list(vals[:16])
        pids = {id(t) for t in picked}
        for sort_fn, lim in (
            (lambda t: t[9], 34),   # WALL_US (-358, 1873, -2030)!
            (lambda t: t[10], 50),  # WALL_N2 (-600, 1950, -2030)!
            (lambda t: t[11], 62),  # closest to alcove grab!
            (lambda t: -t[5], 72),  # climb to y=2000!
        ):
            for t in sorted(vals, key=sort_fn):
                if len(picked) >= lim:
                    break
                if id(t) not in pids:
                    picked.append(t); pids.add(id(t))

        bU = min(vals, key=lambda t: t[9])
        print(
            f"  leg={leg+1:2d}: cand={len(vals):4d} top_y={max(t[5] for t in vals):6.0f} "
            f"dUS={bU[9]:5.0f}@({bU[4]:.0f},{bU[5]:.0f},{bU[6]:.0f},yaw={bU[8]}) "
            f"best_try={best_try[0]:.0f} tries={tries_leg} ({time.time()-t0:.1f}s)",
            flush=True,
        )
        beam = [(t[0], t[1], t[2], t[3], t[4], t[5], t[6], t[7], t[8]) for t in picked]
        if time.time() - t0 > 130.0:
            print("Time cap reached.", flush=True)
            break

    if best_try[2] is not None:
        cp = os.path.join(WORK_DIR, "v105_s5_alcove_closest.m64")
        jc.save_m64(cp, hdr, best_try[2])
        print(f"Closest alcove try d={best_try[0]:.1f} launch={best_try[1]} -> {cp}", flush=True)


if __name__ == "__main__":
    main()
