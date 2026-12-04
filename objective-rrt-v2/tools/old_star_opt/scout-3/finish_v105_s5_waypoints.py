#!/usr/bin/env python3
"""1T (nice -n 10) Exact 3-Waypoint Roof-to-Alcove Finisher for V105 TTC:S5 (bit 0x10 -> cs_ttc=0x14)!
Starts from our FAST=1 rocket landing on the y=2626 roof (f=146801) AND also tests direct landing
from f=146765 onto Waypoint 1 (-1120, 2114, -1190) / obj[20] (-1141, 1970, -1386):
  WP1: (-1120, 2114, -1190) [static/bar entry ledge]
  WP2: (-1279, 2114,  -991) [NW open doorway of S5 alcove]
  WP3: (-1128, 2279,  -871) -> S5 (-1050, 2400, -790) [bit 0x10]!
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
SEED_M64 = os.path.join(WORK_DIR, "v105_s5_alcove_closest.m64")
OUT_M64 = os.path.join(OUT_ROOT, "v105_ttc_s5_fast1_rocket_opt.m64")

WP1 = (-1120.0, 2114.0, -1190.0)
WP2 = (-1279.0, 2114.0,  -991.0)
WP3 = (-1128.0, 2279.0,  -871.0)
BIT = 0x10


def steer_yaw(s, yaw_rad, btn=0, mag=127.0):
    diff = yaw_rad - s.lakitu_yaw * (math.pi / 32768.0)
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))


def steer_fyaw(sj, target_fyaw, btn=0, mag=127.0):
    return steer_yaw(sj, target_fyaw * (math.pi / 32768.0), btn=btn, mag=mag)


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
    hdr, pads = jc.load_m64(SEED_M64)
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)

    for i in range(146765):
        g.step_game(pads[i])
    sn65 = jc.dump_mutable(jp_gen, g)

    # Gather diverse starting states on the y=2626 roof (including (-1267, 2626, -897) & (-989, 2626, -1026) & (-818, 2626, -855))!
    init_beam = []
    seen_r = set()
    for off in (0, -4000, -8000, -12000, 4000):
        for ah in (6, 7, 8, 9, 10):
            jc.restore_mutable(jp_gen, g, sn65)
            c = list(pads[:146765])
            p = steer_fyaw(s, s.yaw + off, btn=0x8000); g.step_game(p); c.append(p)
            for t in range(30):
                p = steer_fyaw(s, s.yaw + off, btn=0x8000 if t < ah else 0); g.step_game(p); c.append(p)
                if s.pos[1] >= 2550.0 and (s.action & 0x800) == 0:
                    for _ in range(25):
                        if (s.action & 0xFF) in (0x45, 0x4b, 0x4e, 0x4f):
                            p2 = GamePad(0x8000, 0, 0); g.step_game(p2); c.append(p2)
                        else:
                            break
                    rk = (int(s.pos[0] // 80), int(s.pos[2] // 80))
                    if rk not in seen_r:
                        seen_r.add(rk)
                        init_beam.append((0.0, jc.dump_mutable(jp_gen, g), list(c), False, 0))  # stage=0 (on roof -> WP1)
                        print(f"  Roof seed: pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) f={len(c)} act=0x{s.action:08x}", flush=True)
                    break

    beam = init_beam
    best_stage = 0
    best_wp3 = 99999.0

    for step in range(180):
        by_key = {}
        for _, sn, ps, pa, stg in beam:
            jc.restore_mutable(jp_gen, g, sn)
            x0, y0, z0 = s.pos
            act = s.action
            tgt = WP1 if stg == 0 else (WP2 if stg == 1 else WP3)
            to_t = math.atan2(tgt[0] - x0, tgt[2] - z0)

            cands = []
            if act == 0x0800034B:
                cands.append((GamePad(0x8000, 0, 0), True))
            elif act == 0x000008A7:
                cands.append((GamePad(0x8000, 0, 0), True) if not pa else (GamePad(0, 0, 0), False))
                cands.append((steer_to(s, tgt[0], tgt[2], btn=0x8000 if not pa else 0), not pa))
            elif (act & 0x800) == 0:
                for da in (0.0, 0.45, -0.45, 1.0, -1.0, 2.0, -2.0, math.pi):
                    cands.append((steer_yaw(s, to_t + da, btn=0), False))
                    if not pa:
                        cands.append((steer_yaw(s, to_t + da, btn=0x8000), True))
                if not pa:
                    cands.append((steer_to(s, tgt[0], tgt[2], btn=0xA000), True))  # long jump / backflip!
                cands.append((steer_to(s, tgt[0], tgt[2], btn=0x4000), False))
                cands.append((GamePad(0, 0, 0), False))
            else:
                for da in (0.0, 0.5, -0.5, 1.2, -1.2, 2.2, -2.2, math.pi):
                    cands.append((steer_yaw(s, to_t + da, btn=0), False))
                    if s.vel[1] > 4.0 and pa:
                        cands.append((steer_yaw(s, to_t + da, btn=0x8000), True))
                cands.append((steer_to(s, tgt[0], tgt[2], btn=0x4000), False))
                cands.append((GamePad(0x2000, 0, 0), False))  # Z ground-pound onto WP1/WP2!
                cands.append((GamePad(0, 0, 0), False))

            for p, npa in cands:
                jc.restore_mutable(jp_gen, g, sn)
                g.step_game(p)
                if s.stars >= 96 and (s.course_stars[13] & BIT) != 0:
                    print(
                        f"\n⭐⭐⭐ BOOOOOOM!! [v105_s5] WAYPOINT GRAB AT f={len(ps)+1} (rel={len(ps)+1-146239}, dt={time.time()-t0:.1f}s) pos={s.pos}!! ⭐⭐⭐",
                        flush=True,
                    )
                    finish_star_exit(jp_gen, hdr, ps + [p])
                    return
                if s.stars >= 96:
                    continue
                x, y, z = s.pos
                if y < 1520.0 or s.action in (0x00020338, 0x00020339):
                    continue
                nstg = stg
                d1 = math.dist((x, y, z), WP1)
                d2 = math.dist((x, y, z), WP2)
                d3 = math.dist((x, y, z), WP3)
                is_gnd = ((s.action & 0x800) == 0)
                # Advance stage once Mario lands on y~1970..2160 near WP1/obj[20], or reaches WP2!
                if nstg == 0 and y < 2300.0 and (d1 < 260.0 or (is_gnd and y >= 1580.0 and math.hypot(x - (-1150.0), z - (-1250.0)) < 380.0)):
                    nstg = 1
                if nstg == 1 and d2 < 170.0 and y >= 2050.0:
                    nstg = 2
                if nstg > best_stage:
                    best_stage = nstg
                    print(f"  >>> REACHED STAGE {nstg} at step={step+1} pos=({x:.1f},{y:.1f},{z:.1f}) act=0x{s.action:08x} f={len(ps)+1} ({time.time()-t0:.1f}s)!!", flush=True)
                if nstg >= 1 and d3 < best_wp3:
                    best_wp3 = d3

                if nstg == 0:
                    # Reward getting horizontally over WP1 (-1120, -1190) and dropping off the roof!
                    score = math.hypot(x - WP1[0], z - WP1[2]) + (0.0 if y < 2580.0 else 180.0) + max(0.0, 1950.0 - y) * 1.5
                elif nstg == 1:
                    score = -1000.0 + d2 + max(0.0, 2100.0 - y) * 1.5 - (120.0 if is_gnd else 0.0)
                else:
                    score = -2200.0 + d3 - (80.0 if is_gnd else 0.0)

                ag = 1 if s.action == 0x8A7 else (2 if is_gnd else 0)
                k = (nstg, int(x // 55), int(y // 55), int(z // 55), int(s.vel[1] // 22), ag)
                prev = by_key.get(k)
                if prev is None or score < prev[0]:
                    by_key[k] = (score, jc.dump_mutable(jp_gen, g), ps + [p], npa, nstg, x, y, z, d1, d2, d3, s.action)

        nxt = sorted(by_key.values(), key=lambda t: t[0])
        if not nxt:
            print(f"Beam emptied at step={step}!", flush=True)
            break
        if (step + 1) % 15 == 0:
            b = nxt[0]
            print(
                f"  step={step+1:3d}: n={len(nxt):4d} best_stg={best_stage} top=stg{b[4]}@({b[5]:.0f},{b[6]:.0f},{b[7]:.0f}) "
                f"d1={b[8]:.0f} d2={b[9]:.0f} d3={b[10]:.0f} act=0x{b[11]:x} ({time.time()-t0:.1f}s)",
                flush=True,
            )
        picked = list(nxt[:55])
        pids = {id(t) for t in picked}
        # Reserve slots for highest stage + closest to WP1/WP2/WP3 + grounded low!
        for sort_fn, lim in (
            (lambda t: (-t[4], t[10]), 85),
            (lambda t: (0 if (t[11] & 0x800) == 0 and t[6] < 2450.0 else 1, t[9]), 105),
        ):
            for t in sorted(nxt, key=sort_fn):
                if len(picked) >= lim:
                    break
                if id(t) not in pids:
                    picked.append(t); pids.add(id(t))
        beam = [(t[0], t[1], t[2], t[3], t[4]) for t in picked]
        if time.time() - t0 > 75.0:
            print(f"Time cap reached; best_stage={best_stage} best_wp3={best_wp3:.1f}", flush=True)
            break


if __name__ == "__main__":
    main()
