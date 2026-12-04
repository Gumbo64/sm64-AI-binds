#!/usr/bin/env python3
"""1T (nice -n 10) 2-Stage FAST=1 Rocket -> Land near S5 (y>=1650) -> Grab V105 TTC:S5 (bit 0x10) -> L6A2 Exit!"""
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
OUT_M64 = os.path.join(OUT_ROOT, "v105_ttc_s5_fast1_rocket_opt.m64")

TX, TY, TZ = -1050.0, 2400.0, -790.0
BIT = 0x10


def steer_yaw(s, yaw_rad, btn=0, mag=127.0):
    diff = yaw_rad - s.lakitu_yaw * (math.pi / 32768.0)
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))


def steer_to(s, tx, tz, btn=0, mag=127.0):
    return steer_yaw(s, math.atan2(tx - s.pos[0], tz - s.pos[2]), btn=btn, mag=mag)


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


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)

    seeds = [
        os.path.join(WORK_DIR, "fast1_s5_seed_y2450.m64"),
        os.path.join(WORK_DIR, "v105_s5_best_north_flyby.m64"),
        os.path.join(WORK_DIR, "v105_s5_best_any_flyby.m64"),
    ]
    hdr = None
    landed = {}  # cell -> (dist_s5, snap, pads, pos, act)

    # STAGE 1: Probe B-dive / Z-gp / neutral / directional air-brake from every high-altitude frame (f >= 146650)
    # to discover ALL reachable grounded platforms with y >= 1550 near S5!
    print("=== STAGE 1: Discovering grounded landings at y >= 1550 near S5 ===", flush=True)
    for sp in seeds:
        if not os.path.exists(sp):
            continue
        h, pads = jc.load_m64(sp)
        if hdr is None:
            hdr = h
        g = jp_gen.create_game()
        s = jc.FastState(g, jc.JP)
        start_f = max(0, len(pads) - 42)
        for i in range(start_f):
            g.step_game(pads[i])
        snaps = []
        for i in range(start_f, len(pads)):
            g.step_game(pads[i])
            if s.pos[1] >= 1650.0:
                snaps.append((i + 1, jc.dump_mutable(jp_gen, g), list(pads[: i + 1])))

        # From each snapshot, test immediate Z-gp, immediate B-dive in 8 dirs, and 1..6 frames of air-steer + Z-gp/B-dive!
        for fi, sn, ps in snaps:
            for mode in ("gp", "dive_s5", "dive_bar", "dive_w", "dive_nw", "dive_n", "dive_ne", "dive_sw", "air_bar", "air_s5"):
                jc.restore_mutable(jp_gen, g, sn)
                c = list(ps)
                for step in range(45):
                    if s.stars >= 96 and (s.course_stars[13] & BIT) != 0:
                        print(f"\n⭐⭐⭐ INSTANT S5 GRAB IN STAGE 1 ({mode}) at f={len(c)}! ⭐⭐⭐", flush=True)
                        finish_star_exit(jp_gen, hdr, c)
                        return
                    if s.pos[1] < 1500.0 or s.action in (0x00020338, 0x00020339):
                        break
                    # Check if grounded (or ledge grab 0x00000380 / 0x00000381 / 0x00000382)!
                    if (s.action & 0x800) == 0 and s.action != 0x000008A7:
                        d_s5 = math.dist(s.pos, (TX, TY, TZ))
                        k = (int(s.pos[0] // 140), int(s.pos[1] // 140), int(s.pos[2] // 140))
                        prev = landed.get(k)
                        if prev is None or (d_s5 + len(c) * 0.5) < (prev[0] + len(prev[2]) * 0.5):
                            landed[k] = (d_s5, jc.dump_mutable(jp_gen, g), list(c), tuple(s.pos), s.action)
                        break
                    if mode == "gp":
                        p = GamePad(0x2000, 0, 0) if step == 0 else GamePad(0, 0, 0)
                    elif mode == "dive_s5":
                        p = steer_to(s, TX, TZ, btn=0x4000 if step == 0 else 0)
                    elif mode == "dive_bar":
                        p = steer_to(s, -1233.0, -1478.0, btn=0x4000 if step == 0 else 0)
                    elif mode == "dive_w":
                        p = steer_yaw(s, -math.pi / 2, btn=0x4000 if step == 0 else 0)
                    elif mode == "dive_nw":
                        p = steer_yaw(s, -3 * math.pi / 4, btn=0x4000 if step == 0 else 0)
                    elif mode == "dive_n":
                        p = steer_yaw(s, math.pi, btn=0x4000 if step == 0 else 0)
                    elif mode == "dive_ne":
                        p = steer_yaw(s, 3 * math.pi / 4, btn=0x4000 if step == 0 else 0)
                    elif mode == "dive_sw":
                        p = steer_yaw(s, -math.pi / 4, btn=0x4000 if step == 0 else 0)
                    elif mode == "air_bar":
                        p = steer_to(s, -1233.0, -1478.0, btn=0)
                    else:
                        p = steer_to(s, TX, TZ, btn=0)
                    g.step_game(p); c.append(p)

    vals = sorted(landed.values(), key=lambda t: t[0])
    print(f"Found {len(vals)} distinct grounded landing spots at y >= 1500 ({time.time()-t0:.1f}s):", flush=True)
    for v in vals[:20]:
        print(f"  d_s5={v[0]:6.1f} pos=({v[3][0]:7.1f},{v[3][1]:7.1f},{v[3][2]:7.1f}) f={len(v[2])} act=0x{v[4]:08x}", flush=True)

    if not vals:
        print("No grounded landings found!")
        return

    # STAGE 2: From top 25 closest grounded landings (especially on y>=1700!), run a grounded+jump+wallkick+dive beam straight into S5!
    print("\n=== STAGE 2: Platforming beam from grounded landings -> V105 TTC:S5 ===", flush=True)
    beam = []
    for v in vals[:25]:
        # Settle dive-slide if needed, or start directly from landing!
        beam.append((v[0], v[1], v[2], False))

    best_d = (99999.0, None)
    for step in range(220):
        by_key = {}
        for _, sn, ps, pa in beam:
            jc.restore_mutable(jp_gen, g, sn)
            x0, y0, z0 = s.pos
            act = s.action
            to_s5 = math.atan2(TX - x0, TZ - z0)
            cands = []
            if act in (0x00000380, 0x00000381, 0x00000382):  # ledge grab -> climb up!
                cands.append((GamePad(0x8000, 0, 0), True))
                cands.append((steer_to(s, TX, TZ, btn=0x8000), True))
            elif act == 0x000008A7:
                if not pa:
                    cands.append((GamePad(0x8000, 0, 0), True))
                    cands.append((steer_to(s, TX, TZ, btn=0x8000), True))
                else:
                    cands.append((GamePad(0, 0, 0), False))
            elif (act & 0x800) == 0:
                # Grounded! Try walking/running, jumping, sideflipping, long-jumping, diving in key directions!
                for ang in (0.0, 0.45, -0.45, 1.0, -1.0, 1.8, -1.8, math.pi):
                    cands.append((steer_yaw(s, to_s5 + ang, btn=0), False))
                    if not pa:
                        cands.append((steer_yaw(s, to_s5 + ang, btn=0x8000), True))
                if not pa:
                    cands.append((steer_to(s, TX, TZ, btn=0xA000), True))  # Z+A backflip/longjump
                    cands.append((GamePad(0xA000, 0, 0), True))           # standing backflip!
                cands.append((steer_to(s, TX, TZ, btn=0x4000), False))    # dive/rollout
                cands.append((GamePad(0x2000, 0, 0), False))              # crouch
                cands.append((GamePad(0, 0, 0), False))
            else:
                # Airborne!
                for ang in (0.0, 0.5, -0.5, 1.2, -1.2, math.pi):
                    cands.append((steer_yaw(s, to_s5 + ang, btn=0), False))
                    if s.vel[1] > 4.0 and pa:
                        cands.append((steer_yaw(s, to_s5 + ang, btn=0x8000), True))
                cands.append((steer_to(s, TX, TZ, btn=0x4000), False))  # air kick / dive!
                cands.append((GamePad(0x4000, 0, 0), False))            # jump kick for extra height!
                cands.append((GamePad(0, 0, 0), False))

            for p, npa in cands:
                jc.restore_mutable(jp_gen, g, sn)
                g.step_game(p)
                if s.stars >= 96 and (s.course_stars[13] & BIT) != 0:
                    print(
                        f"\n⭐⭐⭐ BOOOOOOM!! [v105_s5] GRABBED S5 AT f={len(ps)+1} (rel={len(ps)+1-146239}, dt={time.time()-t0:.1f}s)!! ⭐⭐⭐",
                        flush=True,
                    )
                    finish_star_exit(jp_gen, hdr, ps + [p])
                    return
                if s.stars >= 96:
                    continue
                x, y, z = s.pos
                if y < 1450.0 or s.action in (0x00020338, 0x00020339):
                    continue
                d3 = math.dist((x, y, z), (TX, TY, TZ))
                if d3 < best_d[0]:
                    best_d = (d3, (x, y, z, s.fvel, s.vel[1], s.action, len(ps) + 1))
                # Reward climbing up toward y=2400 AND moving into S5 alcove (-1050, 2400, -790)!
                is_gnd = ((s.action & 0x800) == 0)
                score = d3 + max(0.0, 2320.0 - y) * 1.3 - (100.0 if is_gnd else 0.0)
                ag = 1 if s.action == 0x8A7 else (2 if is_gnd else 0)
                k = (int(x // 65), int(y // 65), int(z // 65), int(s.vel[1] // 22), ag)
                prev = by_key.get(k)
                if prev is None or score < prev[0]:
                    by_key[k] = (score, jc.dump_mutable(jp_gen, g), ps + [p], npa, d3, x, y, z, s.action)

        nxt = sorted(by_key.values(), key=lambda t: t[0])
        if not nxt:
            print(f"Beam emptied at step={step}!", flush=True)
            break
        if (step + 1) % 15 == 0:
            b = min(nxt, key=lambda t: t[4])
            topy = max(nxt, key=lambda t: t[6])
            print(
                f"  step={step+1:3d}: n={len(nxt):4d} best_now={b[4]:5.1f} @({b[5]:.0f},{b[6]:.0f},{b[7]:.0f}) act=0x{b[8]:x} "
                f"| top_y={topy[6]:.0f} @({topy[5]:.0f},{topy[7]:.0f}) | overall={best_d[0]:.1f} ({time.time()-t0:.1f}s)",
                flush=True,
            )
        picked = list(nxt[:45])
        pids = {id(t) for t in picked}
        for sort_fn, lim in (
            (lambda t: t[4], 75),
            (lambda t: -t[6] + 0.3 * t[4], 95),
        ):
            for t in sorted(nxt, key=sort_fn):
                if len(picked) >= lim:
                    break
                if id(t) not in pids:
                    picked.append(t); pids.add(id(t))
        beam = [(t[0], t[1], t[2], t[3]) for t in picked]
        if time.time() - t0 > 95.0:
            print(f"Time cap reached; overall best_d={best_d}", flush=True)
            break


if __name__ == "__main__":
    main()
