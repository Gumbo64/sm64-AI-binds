#!/usr/bin/env python3
"""1T (nice -n 10) FAST=1 Rocket + Midair B-Dive Turn Solver for V105 TTC:S5 (-1050, +2400, -790, bit 0x10)!
Key insight:
  Wall-kick off the North wall (z=-2030, x~-800..-200) or NW wall (-1565, -1305) at y=2000..2700,
  ride fv=288 for 1..6 frames into the open north approach zone (z < -750, d_xz < 1150),
  then press B (0x4000) aimed directly at S5 (-1050, -790) to turn 90 degrees at fv=48 straight into S5!
Testing 1 B-dive rollout costs ~0.2ms, so we check EVERY high-altitude frame across all legs!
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

TX, TY, TZ = -1050.0, 2400.0, -790.0
WALL_NW = (-1565.5, 2240.0, -1305.5)  # 45-deg NW wall -> inward normal shoots straight into S5!
WALL_N  = (-800.0,  2350.0, -2030.0)  # flat North wall -> 2f south + B-dive straight into S5!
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


def try_bdive_turn(jp_gen, g, s, sn, ps):
    """Cheap 28-frame B-dive / Z-gp / steer-in test aimed directly at S5 (-1050, 2400, -790).
    Returns (pads_if_grabbed, min_dist_3d).
    """
    best_d = 99999.0
    # Try 3 aim targets (center of S5, slightly north entrance, slightly low grab) x (B-dive vs neutral-air-steer)
    for ax, az, first_btn in (
        (TX, TZ, 0x4000),
        (-1034.0, -700.0, 0x4000),
        (-1060.0, -860.0, 0x4000),
        (TX, TZ, 0x2000),
    ):
        jc.restore_mutable(jp_gen, g, sn)
        c = list(ps)
        for t in range(30):
            if s.stars >= 96 and (s.course_stars[13] & BIT) != 0:
                return c, 0.0
            if s.stars >= 96 or s.pos[1] < 1900.0:
                break
            d = math.dist(s.pos, (TX, TY, TZ))
            if d < best_d:
                best_d = d
            if t == 0:
                p = steer_to(s, ax, az, btn=first_btn)
            elif (s.action & 0x800) == 0:
                # Landed on alcove/platform/bar! Jump straight into S5!
                p = steer_to(s, TX, TZ, btn=0x8000 if (t % 2 == 1) else 0)
            elif s.action == 0x000008A7:
                p = steer_to(s, TX, TZ, btn=0x8000)
            else:
                p = steer_to(s, ax, az, btn=0)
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
    g_d = jp_gen.create_game()
    s_d = jc.FastState(g_d, jc.JP)

    for f in range(146509):
        g.step_game(r_pads[f])
    base_pads = list(r_pads[:146509])
    p = GamePad(0, 0, 0)
    g.step_game(p)
    base_pads.append(p)
    base_snap = jc.dump_mutable(jp_gen, g)

    beam = [(0.0, base_snap, list(base_pads), False, s.pos[0], s.pos[1], s.pos[2], s.fvel, s.yaw)]
    best_dive = (99999.0, None, None)
    dive_seen = set()

    steer_offs = (0, 6000, -6000, 12000, -12000, 18000, -18000, 26000, -26000, 32768)
    vy_rels = (6.0, 20.0, 36.0, 52.0)

    for leg in range(17):
        by_key = {}
        dives_leg = 0
        for _, sn, ps, pa, x0, y0, z0, fv0, yaw0 in beam:
            delays = (0, 1, 2, 3) if y0 > 1300.0 else ((0, 1, 2) if leg >= 2 else (0, 1))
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
                                    f"\n⭐⭐⭐ DIRECT ROCKET GRAB [v105_s5] AT leg={leg+1} f={len(c)} (rel={len(c)-146239}, {time.time()-t0:.1f}s)!! ⭐⭐⭐",
                                    flush=True,
                                )
                                finish_star_exit(jp_gen, hdr, c)
                                return
                            if s.stars >= 96:
                                break
                            x, y, z = s.pos
                            dxz = math.hypot(x - TX, z - TZ)
                            # Cheap B-dive turn check whenever Mario is in the upper open approach zone!
                            if 2100.0 <= y <= 3150.0 and dxz <= 1250.0 and (z < -650.0 or x < -950.0):
                                dk = (int(x // 95), int(y // 95), int(z // 95))
                                if dk not in dive_seen:
                                    dive_seen.add(dk)
                                    dives_leg += 1
                                    got, dd = try_bdive_turn(jp_gen, g_d, s_d, jc.dump_mutable(jp_gen, g), c)
                                    if got is not None:
                                        print(
                                            f"\n⭐⭐⭐ BOOOOOOM!! B-DIVE TURN GRAB [v105_s5] FROM leg={leg+1} @({x:.0f},{y:.0f},{z:.0f}) -> f={len(got)} (rel={len(got)-146239}, {time.time()-t0:.1f}s)!! ⭐⭐⭐",
                                            flush=True,
                                        )
                                        finish_star_exit(jp_gen, hdr, got)
                                        return
                                    if dd < best_dive[0]:
                                        best_dive = (dd, (x, y, z, s.fvel, s.vel[1], len(c)), list(c))

                            act = s.action
                            if act == 0x000008A7 or ((act & 0x800) == 0 and s.fvel > 120.0 and step >= 2):
                                if s.fvel > 120.0 and y <= 3150.0:
                                    key = (
                                        int(x // 200),
                                        int(y // 160),
                                        int(z // 200),
                                        int((s.yaw + 32768) // 4096),
                                        1 if act == 0x8A7 else 0,
                                    )
                                    dNW = math.dist((x, y, z), WALL_NW)
                                    dN  = math.dist((x, y, z), WALL_N)
                                    d_s5 = math.dist((x, y, z), (TX, TY, TZ))
                                    y_prog = max(0.0, 2200.0 - y)
                                    score = y_prog * 0.75 + min(dNW, dN) * 0.65 - min(s.fvel, 350.0) * 1.2
                                    prev = by_key.get(key)
                                    if prev is None or score < prev[0]:
                                        by_key[key] = (score, jc.dump_mutable(jp_gen, g), list(c), cur_pa, x, y, z, s.fvel, s.yaw, dNW, dN, d_s5)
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
            (lambda t: t[9], 32),   # WALL_NW (-1565, 2240, -1305)
            (lambda t: t[10], 48),  # WALL_N  (-800, 2350, -2030)
            (lambda t: t[11], 60),  # closest to S5
            (lambda t: -t[5], 70),  # highest y
        ):
            for t in sorted(vals, key=sort_fn):
                if len(picked) >= lim:
                    break
                if id(t) not in pids:
                    picked.append(t); pids.add(id(t))

        bNW = min(vals, key=lambda t: t[9])
        bN  = min(vals, key=lambda t: t[10])
        print(
            f"  leg={leg+1:2d}: cand={len(vals):4d} top_y={max(t[5] for t in vals):6.0f} "
            f"dNW={bNW[9]:5.0f}@({bNW[4]:.0f},{bNW[5]:.0f},{bNW[6]:.0f}) "
            f"dN={bN[10]:5.0f}@({bN[4]:.0f},{bN[5]:.0f},{bN[6]:.0f}) "
            f"best_dive={best_dive[0]:.0f} dives={dives_leg} ({time.time()-t0:.1f}s)",
            flush=True,
        )
        beam = [(t[0], t[1], t[2], t[3], t[4], t[5], t[6], t[7], t[8]) for t in picked]
        if time.time() - t0 > 130.0:
            print("Time cap reached.", flush=True)
            break

    if best_dive[2] is not None:
        cp = os.path.join(WORK_DIR, "v105_s5_best_bdive.m64")
        jc.save_m64(cp, hdr, best_dive[2])
        print(f"Best B-dive d={best_dive[0]:.1f} launch={best_dive[1]} -> {cp}", flush=True)


if __name__ == "__main__":
    main()
