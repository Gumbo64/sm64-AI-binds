#!/usr/bin/env python3
"""1T (nice -n 10) Fast Octagonal Ping-Pong Rocket Solver for V105 TTC:S5 (-1050, +2400, -790, bit 0x10).
Fixes the leg=11 micro-snap bottleneck (only micro-snap when d < 560 or approaching from north z < -700,
capped at 15 snaps/leg) so legs 11..14 execute cleanly and grab S5 straight in midair -> L6A2 exit!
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
# US 7310M grabs S5 at (-1034.1, 2193.0, -695.4) coming from NORTH wall (-160, 1729, -1815) -> (-553, 1993, -1641) -> (-939, 2185, -881)!
GRAB_X, GRAB_Y, GRAB_Z = -1034.0, 2220.0, -720.0
WAY_X, WAY_Y, WAY_Z = -350.0, 1850.0, -1720.0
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


def try_micro_snap(jp_gen, g, s, sn, ps):
    """Fast 22-frame micro-beam (width 18) to snap into S5 (-1050, 2400, -790)."""
    beam = [(math.dist(s.pos, (GRAB_X, GRAB_Y, GRAB_Z)), sn, list(ps), False)]
    for _ in range(22):
        nxt = {}
        for _, bsn, bps, pa in beam:
            jc.restore_mutable(jp_gen, g, bsn)
            act = s.action
            cands = []
            if act == 0x000008A7:
                if not pa:
                    cands.append((GamePad(0x8000, 0, 0), True))
                    cands.append((steer_to(s, TX, TZ, btn=0x8000), True))
                else:
                    cands.append((GamePad(0, 0, 0), False))
            elif (act & 0x800) == 0:
                cands.append((steer_to(s, TX, TZ, btn=0), False))
                if not pa:
                    cands.append((steer_to(s, TX, TZ, btn=0x8000), True))
                cands.append((steer_to(s, TX, TZ, btn=0x4000), False))
            else:
                for off in (0, 8000, -8000, 16384, -16384, 32768):
                    cands.append((steer_fyaw(s, s.yaw + off, btn=0), False))
                    if s.vel[1] > 4.0:
                        cands.append((steer_fyaw(s, s.yaw + off, btn=0x8000), True))
                cands.append((steer_to(s, TX, TZ, btn=0), False))
                cands.append((steer_to(s, TX, TZ, btn=0x4000), False))
                cands.append((GamePad(0x2000, 0, 0), False))
            for p, npa in cands:
                jc.restore_mutable(jp_gen, g, bsn)
                g.step_game(p)
                if s.stars >= 96 and (s.course_stars[13] & BIT) != 0:
                    return bps + [p]
                if s.stars >= 96 or s.pos[1] < 1850.0:
                    continue
                d = math.dist(s.pos, (GRAB_X, GRAB_Y, GRAB_Z))
                if d > 950.0:
                    continue
                k = (int(s.pos[0] // 55), int(s.pos[1] // 55), int(s.pos[2] // 55), 1 if s.action == 0x8A7 else 0)
                prev = nxt.get(k)
                if prev is None or d < prev[0]:
                    nxt[k] = (d, jc.dump_mutable(jp_gen, g), bps + [p], npa)
        if not nxt:
            break
        beam = sorted(nxt.values(), key=lambda t: t[0])[:18]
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
    best_north = (99999.0, None, None)
    snap_tested = set()

    steer_offs = (0, 5000, -5000, 11000, -11000, 16384, -16384, 24000, -24000, 32768)
    vy_rels = (8.0, 22.0, 38.0, 52.0)

    for leg in range(15):
        by_key = {}
        snaps_this_leg = 0
        for _, sn, ps, pa, x0, y0, z0, fv0, yaw0 in beam:
            delays = (0, 1, 2) if leg >= 2 else (0, 1)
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
                            d_grab = math.dist((x, y, z), (GRAB_X, GRAB_Y, GRAB_Z))
                            if d_grab < best_close[0]:
                                best_close = (d_grab, (x, y, z, s.fvel, s.vel[1], s.action, len(c)), list(c))
                            if z < -680.0 and d_grab < best_north[0]:
                                best_north = (d_grab, (x, y, z, s.fvel, s.vel[1], s.action, len(c)), list(c))

                            # Fast micro-snap only when VERY close (< 560u, or < 720u from open NORTH side z < -700), capped at 16/leg!
                            thresh = 720.0 if z < -700.0 else 520.0
                            if leg >= 9 and snaps_this_leg < 16 and d_grab < thresh and y >= 2000.0:
                                sk = (int(x // 90), int(y // 90), int(z // 90), int(s.yaw // 4096))
                                if sk not in snap_tested:
                                    snap_tested.add(sk)
                                    snaps_this_leg += 1
                                    sn_now = jc.dump_mutable(jp_gen, g)
                                    got = try_micro_snap(jp_gen, g_snap, s_snap, sn_now, c)
                                    if got is not None:
                                        print(
                                            f"\n⭐⭐⭐ MICRO-SNAP ROCKET GRAB [v105_s5] FROM leg={leg+1} d={d_grab:.0f} @({x:.0f},{y:.0f},{z:.0f}) -> f={len(got)} (rel={len(got)-146239}, {time.time()-t0:.1f}s)!! ⭐⭐⭐",
                                            flush=True,
                                        )
                                        finish_star_exit(jp_gen, hdr, got)
                                        return

                            act = s.action
                            if act == 0x000008A7 or ((act & 0x800) == 0 and s.fvel > 120.0 and step >= 2):
                                if s.fvel > 120.0 and y <= 3150.0:
                                    key = (
                                        int(x // 220),
                                        int(y // 180),
                                        int(z // 220),
                                        int((s.yaw + 32768) // 4096),
                                        1 if act == 0x8A7 else 0,
                                    )
                                    d_way = math.dist((x, y, z), (WAY_X, WAY_Y, WAY_Z))
                                    y_err = abs(y - 2250.0) if y > 2050.0 else (2250.0 - y)
                                    # Reward north side (z < -700) once high up!
                                    north_bonus = -350.0 if (y > 1500.0 and z < -900.0) else 0.0
                                    score = y_err * 0.8 + min(d_grab, d_way) * 0.45 + north_bonus - min(s.fvel, 350.0) * 1.4
                                    prev = by_key.get(key)
                                    if prev is None or score < prev[0]:
                                        by_key[key] = (score, jc.dump_mutable(jp_gen, g), list(c), cur_pa, x, y, z, s.fvel, s.yaw, d_grab, d_way)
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
            print(f"  [v105_s5] Beam emptied at leg={leg+1}!", flush=True)
            break

        picked = list(vals[:14])
        pids = {id(t) for t in picked}
        # Strongly preserve: closest to grab, closest to north wall waypoint, highest y, AND north-side states (z < -800)!
        for sort_fn, lim in (
            (lambda t: t[9], 28),
            (lambda t: t[10], 42),
            (lambda t: -t[5], 54),
            (lambda t: (0 if t[6] < -900.0 else 1, t[9]), 66),
        ):
            for t in sorted(vals, key=sort_fn):
                if len(picked) >= lim:
                    break
                if id(t) not in pids:
                    picked.append(t); pids.add(id(t))

        top_y = max(t[5] for t in vals)
        best_d = min(vals, key=lambda t: t[9])
        print(
            f"  [v105_s5] leg={leg+1:2d}: cand={len(vals):4d} beam={len(picked):2d} top_y={top_y:7.1f} "
            f"best_wk_d={best_d[9]:6.0f} @({best_d[4]:.0f},{best_d[5]:.0f},{best_d[6]:.0f}) "
            f"| flyby={best_close[0]:.0f} north={best_north[0]:.0f} snaps={snaps_this_leg} ({time.time()-t0:.1f}s)",
            flush=True,
        )
        beam = [(t[0], t[1], t[2], t[3], t[4], t[5], t[6], t[7], t[8]) for t in picked]
        if time.time() - t0 > 120.0:
            print("  [v105_s5] Time cap (120s) reached.", flush=True)
            break

    if best_north[2] is not None:
        cp = os.path.join(WORK_DIR, "v105_s5_best_north_flyby.m64")
        jc.save_m64(cp, hdr, best_north[2])
        print(f"  [v105_s5] Best NORTH flyby d={best_north[0]:.1f} info={best_north[1]} -> {cp}", flush=True)
    if best_close[2] is not None:
        cp2 = os.path.join(WORK_DIR, "v105_s5_best_any_flyby.m64")
        jc.save_m64(cp2, hdr, best_close[2])
        print(f"  [v105_s5] Best ANY flyby d={best_close[0]:.1f} info={best_close[1]} -> {cp2}", flush=True)


if __name__ == "__main__":
    main()
