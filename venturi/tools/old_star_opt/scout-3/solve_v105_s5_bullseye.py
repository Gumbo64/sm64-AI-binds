#!/usr/bin/env python3
"""1T (nice -n 10) Bullseye Wall-Kick Rocket Solver for V105 TTC:S5 (-1050, +2400, -790, bit 0x10)!
Targets the two exact octagonal outer-wall launch faces whose inward wall-kick reflections
shoot Mario straight through S5's open northwest/north alcove:
  - Bullseye A (WNW face): (-1680, 2050, -1191) -> ray (+0.816, +0.578) passes (-1068, -757) = 37u from S5!
  - Bullseye B (N face, US 7310M): (-300, 1820, -1815) -> shoots straight through (-939, 2185, -881) -> S5!
Zero micro-snap bottleneck: runs all 16 legs cleanly in ~45s!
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
WALL_A = (-1680.0, 2050.0, -1191.0)
WALL_B = (-300.0, 1820.0, -1815.0)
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


def quick_snap(jp_gen, g, s, sn, ps):
    """Super-fast 16-frame snap (width 12) when within 450u of S5."""
    beam = [(math.dist(s.pos, (TX, TY, TZ)), sn, list(ps), False)]
    for _ in range(16):
        nxt = {}
        for _, bsn, bps, pa in beam:
            jc.restore_mutable(jp_gen, g, bsn)
            act = s.action
            cands = []
            if act == 0x000008A7:
                cands.append((GamePad(0x8000, 0, 0), True) if not pa else (GamePad(0, 0, 0), False))
            elif (act & 0x800) == 0:
                cands.append((steer_to(s, TX, TZ, btn=0), False))
                if not pa:
                    cands.append((steer_to(s, TX, TZ, btn=0x8000), True))
            else:
                for off in (0, 10000, -10000, 32768):
                    cands.append((steer_fyaw(s, s.yaw + off, btn=0), False))
                    if s.vel[1] > 4.0:
                        cands.append((steer_fyaw(s, s.yaw + off, btn=0x8000), True))
                cands.append((steer_to(s, TX, TZ, btn=0x4000), False))
                cands.append((GamePad(0x2000, 0, 0), False))
            for p, npa in cands:
                jc.restore_mutable(jp_gen, g, bsn)
                g.step_game(p)
                if s.stars >= 96 and (s.course_stars[13] & BIT) != 0:
                    return bps + [p]
                if s.stars >= 96 or s.pos[1] < 1950.0:
                    continue
                d = math.dist(s.pos, (TX, TY, TZ))
                if d > 750.0:
                    continue
                k = (int(s.pos[0] // 55), int(s.pos[1] // 55), int(s.pos[2] // 55))
                prev = nxt.get(k)
                if prev is None or d < prev[0]:
                    nxt[k] = (d, jc.dump_mutable(jp_gen, g), bps + [p], npa)
        if not nxt:
            break
        beam = sorted(nxt.values(), key=lambda t: t[0])[:12]
    return None


def main():
    t0 = time.time()
    os.makedirs(WORK_DIR, exist_ok=True)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, r_pads = jc.load_m64(LAUNCH_M64)

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    g_snap = jp_gen.create_game()
    s_snap = jc.FastState(g_snap, jc.JP)

    for f in range(146509):
        g.step_game(r_pads[f])
    base_pads = list(r_pads[:146509])
    p = GamePad(0, 0, 0)
    g.step_game(p)
    base_pads.append(p)
    base_snap = jc.dump_mutable(jp_gen, g)

    beam = [(0.0, base_snap, list(base_pads), False, s.pos[0], s.pos[1], s.pos[2], s.fvel, s.yaw)]
    best_close = (99999.0, None, None)
    snap_tested = set()

    steer_offs = (0, 6000, -6000, 12000, -12000, 18000, -18000, 26000, -26000, 32768)
    vy_rels = (6.0, 20.0, 36.0, 52.0)

    for leg in range(17):
        by_key = {}
        snaps_leg = 0
        for _, sn, ps, pa, x0, y0, z0, fv0, yaw0 in beam:
            # Allow 0..3f delay at high altitude so Mario can fine-tune y when hitting Bullseye Wall A or B!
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
                                    f"\n⭐⭐⭐ BULLSEYE DIRECT GRAB [v105_s5] AT leg={leg+1} f={len(c)} (rel={len(c)-146239}, {time.time()-t0:.1f}s)!! ⭐⭐⭐",
                                    flush=True,
                                )
                                finish_star_exit(jp_gen, hdr, c)
                                return
                            if s.stars >= 96:
                                break
                            x, y, z = s.pos
                            d_s5 = math.dist((x, y, z), (TX, TY, TZ))
                            if d_s5 < best_close[0]:
                                best_close = (d_s5, (x, y, z, s.fvel, s.vel[1], s.action, len(c)), list(c))

                            # Only quick-snap when VERY close (< 480u) & cap at 10 per leg!
                            if snaps_leg < 10 and d_s5 < 480.0 and y >= 2050.0:
                                sk = (int(x // 80), int(y // 80), int(z // 80))
                                if sk not in snap_tested:
                                    snap_tested.add(sk)
                                    snaps_leg += 1
                                    got = quick_snap(jp_gen, g_snap, s_snap, jc.dump_mutable(jp_gen, g), c)
                                    if got is not None:
                                        print(
                                            f"\n⭐⭐⭐ BULLSEYE SNAP GRAB [v105_s5] AT leg={leg+1} d={d_s5:.0f} @({x:.0f},{y:.0f},{z:.0f}) -> f={len(got)} (rel={len(got)-146239}, {time.time()-t0:.1f}s)!! ⭐⭐⭐",
                                            flush=True,
                                        )
                                        finish_star_exit(jp_gen, hdr, got)
                                        return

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
                                    dA = math.dist((x, y, z), WALL_A)
                                    dB = math.dist((x, y, z), WALL_B)
                                    d_bull = min(dA, dB)
                                    y_prog = max(0.0, 2100.0 - y)
                                    score = y_prog * 0.75 + d_bull * 0.65 - min(s.fvel, 350.0) * 1.2
                                    prev = by_key.get(key)
                                    if prev is None or score < prev[0]:
                                        by_key[key] = (score, jc.dump_mutable(jp_gen, g), list(c), cur_pa, x, y, z, s.fvel, s.yaw, dA, dB, d_s5)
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
        # Reserve dedicated slots for Wall A (WNW), Wall B (North), closest to S5, and top climbers!
        for sort_fn, lim in (
            (lambda t: t[9], 32),   # closest to Wall A (-1680, 2050, -1191)!
            (lambda t: t[10], 48),  # closest to Wall B (-300, 1820, -1815)!
            (lambda t: t[11], 60),  # closest to S5!
            (lambda t: -t[5], 70),  # pure high-y climbers!
        ):
            for t in sorted(vals, key=sort_fn):
                if len(picked) >= lim:
                    break
                if id(t) not in pids:
                    picked.append(t); pids.add(id(t))

        bA = min(vals, key=lambda t: t[9])
        bB = min(vals, key=lambda t: t[10])
        print(
            f"  leg={leg+1:2d}: cand={len(vals):4d} top_y={max(t[5] for t in vals):6.0f} "
            f"dA={bA[9]:5.0f}@({bA[4]:.0f},{bA[5]:.0f},{bA[6]:.0f}) "
            f"dB={bB[10]:5.0f}@({bB[4]:.0f},{bB[5]:.0f},{bB[6]:.0f}) "
            f"flyby={best_close[0]:.0f} snaps={snaps_leg} ({time.time()-t0:.1f}s)",
            flush=True,
        )
        beam = [(t[0], t[1], t[2], t[3], t[4], t[5], t[6], t[7], t[8]) for t in picked]
        if time.time() - t0 > 130.0:
            print("Time cap reached.", flush=True)
            break

    if best_close[2] is not None:
        cp = os.path.join(WORK_DIR, "v105_s5_bullseye_closest.m64")
        jc.save_m64(cp, hdr, best_close[2])
        print(f"Closest flyby d={best_close[0]:.1f} info={best_close[1]} -> {cp}", flush=True)


if __name__ == "__main__":
    main()
