#!/usr/bin/env python3
"""1T (nice -n 10) Finish V105 TTC:S5 from our d=265/d=369 high-altitude FAST=1 flyby seeds!"""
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


def steer_to(s, tx, tz, btn=0, mag=127.0):
    tyaw = math.atan2(tx - s.pos[0], tz - s.pos[2])
    diff = tyaw - s.lakitu_yaw * (math.pi / 32768.0)
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))


def steer_yaw(s, yaw_rad, btn=0, mag=127.0):
    diff = yaw_rad - s.lakitu_yaw * (math.pi / 32768.0)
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


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)

    seeds = [
        os.path.join(WORK_DIR, "v105_s5_best_north_flyby.m64"),
        os.path.join(WORK_DIR, "v105_s5_best_any_flyby.m64"),
        os.path.join(WORK_DIR, "fast1_s5_seed_y2450.m64"),
    ]
    hdr = None
    init_beam = []
    for sp in seeds:
        if not os.path.exists(sp):
            continue
        h, pads = jc.load_m64(sp)
        if hdr is None:
            hdr = h
        g = jp_gen.create_game()
        s = jc.FastState(g, jc.JP)
        start_i = max(0, len(pads) - 22)
        for i in range(start_i):
            g.step_game(pads[i])
        for i in range(start_i, len(pads)):
            p = pads[i]
            g.step_game(p)
            if i == len(pads) - 1 or s.action == 0x000008A7 or (i - start_i) % 3 == 0:
                d = math.dist(s.pos, (TX, TY, TZ))
                init_beam.append((d, jc.dump_mutable(jp_gen, g), list(pads[: i + 1]), (p.button & 0x8000) != 0))
                if i == len(pads) - 1:
                    print(f"Seed {os.path.basename(sp)} end f={i+1}: pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) fv={s.fvel:.1f} vy={s.vel[1]:.1f} yaw={s.yaw} act=0x{s.action:08x} d={d:.1f}", flush=True)

    beam = init_beam
    best_d = (99999.0, None)
    rel_angs = (0.0, 0.4, -0.4, 0.9, -0.9, 1.5, -1.5, 2.3, -2.3, math.pi)

    for step in range(95):
        by_key = {}
        for _, sn, ps, pa in beam:
            jc.restore_mutable(jp_gen, g, sn)
            x0, y0, z0 = s.pos
            act = s.action
            to_t = math.atan2(TX - x0, TZ - z0)
            cands = []
            if act == 0x000008A7:
                if not pa:
                    cands.append((GamePad(0x8000, 0, 0), True))
                    cands.append((steer_to(s, TX, TZ, btn=0x8000), True))
                else:
                    cands.append((GamePad(0, 0, 0), False))
                    cands.append((steer_to(s, TX, TZ, btn=0), False))
                cands.append((GamePad(0x4000, 0, 0), False))
            elif (act & 0x800) == 0:
                for a in (0.0, 0.5, -0.5, 1.1, -1.1, 2.0, -2.0, math.pi):
                    cands.append((steer_yaw(s, to_t + a, btn=0), False))
                    if not pa:
                        cands.append((steer_yaw(s, to_t + a, btn=0x8000), True))
                cands.append((steer_to(s, TX, TZ, btn=0x4000), False))
                if not pa:
                    cands.append((steer_to(s, TX, TZ, btn=0xA000), True))
                cands.append((GamePad(0, 0, 0), False))
            else:
                for a in rel_angs:
                    cands.append((steer_yaw(s, to_t + a, btn=0), False))
                    if s.vel[1] > 4.0 and pa:
                        cands.append((steer_yaw(s, to_t + a, btn=0x8000), True))
                cands.append((GamePad(0, 0, 0), False))
                cands.append((steer_to(s, TX, TZ, btn=0x4000), False))
                cands.append((steer_yaw(s, to_t + math.pi, btn=0x4000), False))
                cands.append((GamePad(0x2000, 0, 0), False))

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
                if y < 1700.0 or s.action in (0x00020338, 0x00020339):
                    continue
                d3 = math.dist((x, y, z), (TX, TY, TZ))
                if d3 < best_d[0]:
                    best_d = (d3, (x, y, z, s.fvel, s.vel[1], s.action, len(ps) + 1))
                # Reward grounded states near S5 (so Mario can land on the bars/platform and jump in!)
                is_gnd = ((s.action & 0x800) == 0)
                score = d3 + max(0.0, 2250.0 - y) * 1.1 - (260.0 if is_gnd and d3 < 900.0 else 0.0)
                ag = 1 if s.action == 0x8A7 else (2 if is_gnd else 0)
                k = (int(x // 60), int(y // 60), int(z // 60), int(s.fvel // 40), int(s.vel[1] // 22), ag)
                prev = by_key.get(k)
                if prev is None or score < prev[0]:
                    by_key[k] = (score, jc.dump_mutable(jp_gen, g), ps + [p], npa, d3, x, y, z, s.fvel, s.action)

        nxt = sorted(by_key.values(), key=lambda t: t[0])
        if not nxt:
            print(f"Beam emptied at step={step}!", flush=True)
            break
        if (step + 1) % 10 == 0:
            b = min(nxt, key=lambda t: t[4])
            gnd_n = sum(1 for t in nxt if (t[9] & 0x800) == 0)
            print(f"  step={step+1:2d}: n={len(nxt):4d} gnd={gnd_n:3d} best_now={b[4]:5.1f} @({b[5]:.0f},{b[6]:.0f},{b[7]:.0f}) fv={b[8]:.0f} act=0x{b[9]:x} | overall={best_d[0]:.1f} ({time.time()-t0:.1f}s)", flush=True)
        picked = list(nxt[:50])
        pids = {id(t) for t in picked}
        for sort_fn, lim in (
            (lambda t: t[4], 85),
            (lambda t: (0 if (t[9] & 0x800) == 0 else 1, t[4]), 110),
        ):
            for t in sorted(nxt, key=sort_fn):
                if len(picked) >= lim:
                    break
                if id(t) not in pids:
                    picked.append(t); pids.add(id(t))
        beam = [(t[0], t[1], t[2], t[3]) for t in picked]
        if time.time() - t0 > 55.0:
            print(f"Time cap reached; overall best_d={best_d}", flush=True)
            break


if __name__ == "__main__":
    main()
