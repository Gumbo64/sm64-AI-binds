#!/usr/bin/env python3
"""1T (nice -n 10) Leg-by-leg FAST=1 TTC Rocket Ping-Pong Direct Midair Grab Solver!
Solves BOTH:
  - V104 TTC:S2 (The Pit and the Pendulums: (-1850, +300, -950), bit 0x02 -> cs_ttc=0x06)
  - V105 TTC:S5 (Timed Jumps on Moving Bars: (-1050, +2400, -790), bit 0x10 -> cs_ttc=0x14)
by steering wall-kick reflection angles across the octagonal TTC cylinder shaft to hit
the exact open-air approach corridors (west rim for S2, north wall for S5)!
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

TARGETS = {
    "v104_s2": {
        "pos": (-1850.0, 300.0, -950.0),
        "way": (-1660.0, 120.0, -50.0),   # US west-rim corridor waypoint!
        "bit": 0x02,
        "max_legs": 10,
        "y_cap": 900.0,
        "out": os.path.join(OUT_ROOT, "v104_ttc_s2_fast1_rocket_opt.m64"),
    },
    "v105_s5": {
        "pos": (-1050.0, 2400.0, -790.0),
        "way": (-350.0, 1850.0, -1720.0), # US north-wall corridor waypoint!
        "bit": 0x10,
        "max_legs": 14,
        "y_cap": 3100.0,
        "out": os.path.join(OUT_ROOT, "v105_ttc_s5_fast1_rocket_opt.m64"),
    },
}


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


def finish_star_exit(jp_gen, hdr, star_pads, out_path, tag):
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
    jc.save_m64(out_path, hdr, full)
    print(
        f"  [{tag}] SAVED {out_path}: len={len(full)} visit={len(full)-145950}f "
        f"exit_f={exit_f} L{s2.level}A{s2.area} stars={s2.stars} cs_ttc=0x{s2.course_stars[13]:02x}",
        flush=True,
    )
    return full


def try_micro_snap(jp_gen, g, s, sn, ps, tx, ty, tz, bit):
    """When Mario passes within ~750u of target star, do a 25-frame micro-beam to snap straight into the star!"""
    beam = [(math.dist(s.pos, (tx, ty, tz)), sn, list(ps), False)]
    for step in range(28):
        nxt = {}
        for _, bsn, bps, pa in beam:
            jc.restore_mutable(jp_gen, g, bsn)
            act = s.action
            cands = []
            if act == 0x000008A7:
                if not pa:
                    cands.append((GamePad(0x8000, 0, 0), True))
                    cands.append((steer_to(s, tx, tz, btn=0x8000), True))
                else:
                    cands.append((GamePad(0, 0, 0), False))
            elif (act & 0x800) == 0:
                cands.append((steer_to(s, tx, tz, btn=0), False))
                if not pa:
                    cands.append((steer_to(s, tx, tz, btn=0x8000), True))
                cands.append((steer_to(s, tx, tz, btn=0x4000), False))
            else:
                for off in (0, 6000, -6000, 14000, -14000, 32768):
                    cands.append((steer_fyaw(s, s.yaw + off, btn=0), False))
                    if s.vel[1] > 4.0:
                        cands.append((steer_fyaw(s, s.yaw + off, btn=0x8000), True))
                cands.append((steer_to(s, tx, tz, btn=0), False))
                cands.append((steer_to(s, tx, tz, btn=0x4000), False))
                cands.append((GamePad(0x2000, 0, 0), False))
            for p, npa in cands:
                jc.restore_mutable(jp_gen, g, bsn)
                g.step_game(p)
                if s.stars >= 96 and (s.course_stars[13] & bit) != 0:
                    return bps + [p]
                if s.stars >= 96 or s.pos[1] < ty - 500.0:
                    continue
                d = math.dist(s.pos, (tx, ty, tz))
                if d > 1100.0:
                    continue
                k = (int(s.pos[0] // 55), int(s.pos[1] // 55), int(s.pos[2] // 55), 1 if s.action == 0x8A7 else 0)
                prev = nxt.get(k)
                if prev is None or d < prev[0]:
                    nxt[k] = (d, jc.dump_mutable(jp_gen, g), bps + [p], npa)
        if not nxt:
            break
        beam = sorted(nxt.values(), key=lambda t: t[0])[:28]
    return None


def solve_target(jp_gen, hdr, base_snap, base_pads, tag, cfg):
    t0 = time.time()
    tx, ty, tz = cfg["pos"]
    wx, wy, wz = cfg["way"]
    bit = cfg["bit"]
    print(f"\n=== [{tag}] Octagonal Ping-Pong Rocket Solver -> ({tx:.0f},{ty:.0f},{tz:.0f}) bit=0x{bit:02x} ===", flush=True)

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    g_snap = jp_gen.create_game()
    s_snap = jc.FastState(g_snap, jc.JP)

    # Beam element: (score, snap, pads, prev_a, x, y, z, fv, yaw)
    jc.restore_mutable(jp_gen, g, base_snap)
    beam = [(0.0, base_snap, list(base_pads), False, s.pos[0], s.pos[1], s.pos[2], s.fvel, s.yaw)]
    best_close = (99999.0, None, None)
    snap_tested = set()

    steer_offs = (0, 5000, -5000, 11000, -11000, 16384, -16384, 24000, -24000, 32768)
    vy_rels = (8.0, 22.0, 38.0, 52.0)

    for leg in range(cfg["max_legs"]):
        by_key = {}
        for _, sn, ps, pa, x0, y0, z0, fv0, yaw0 in beam:
            # Try wall-kick delays (0, 1, 2 frames) + steer offsets + vy release thresholds!
            delays = (0, 1, 2) if leg >= 1 else (0, 1)
            for delay in delays:
                for steer_off in steer_offs:
                    for vy_rel in vy_rels:
                        jc.restore_mutable(jp_gen, g, sn)
                        c = list(ps)
                        cur_pa = pa
                        # Execute optional delay frames before kicking off 0x8a7
                        ok_start = True
                        for _ in range(delay):
                            p = GamePad(0, 0, 0)
                            g.step_game(p)
                            c.append(p)
                            cur_pa = False
                            if s.action != 0x000008A7:
                                ok_start = False
                                break
                        if not ok_start:
                            continue
                        if s.action == 0x000008A7:
                            if cur_pa:
                                p = GamePad(0, 0, 0); g.step_game(p); c.append(p); cur_pa = False
                            p = steer_fyaw(s, s.yaw + steer_off, btn=0x8000)
                            g.step_game(p); c.append(p); cur_pa = True
                        elif (s.action & 0x800) == 0:
                            # Grounded! Rocket-jump!
                            p = steer_fyaw(s, s.yaw + steer_off, btn=0x8000 if not cur_pa else 0)
                            g.step_game(p); c.append(p); cur_pa = (p.button != 0)

                        # Fly up to 24 frames until next 0x8a7 or high-speed landing!
                        for step in range(24):
                            if s.stars >= 96 and (s.course_stars[13] & bit) != 0:
                                print(
                                    f"\n⭐⭐⭐ DIRECT ROCKET GRAB [{tag}] AT leg={leg+1} f={len(c)} (rel={len(c)-146239}, {time.time()-t0:.1f}s)!! ⭐⭐⭐",
                                    flush=True,
                                )
                                return finish_star_exit(jp_gen, hdr, c, cfg["out"], tag)
                            if s.stars >= 96:
                                break
                            x, y, z = s.pos
                            d_star = math.dist((x, y, z), (tx, ty, tz))
                            if d_star < best_close[0]:
                                best_close = (d_star, (x, y, z, s.fvel, s.vel[1], s.action, len(c)), list(c))
                            # If we fly within 720u of the star at good height, immediately try micro-snap!
                            if d_star < 720.0 and y >= ty - 380.0:
                                sk = (int(x // 80), int(y // 80), int(z // 80), int(s.yaw // 2048))
                                if sk not in snap_tested:
                                    snap_tested.add(sk)
                                    sn_now = jc.dump_mutable(jp_gen, g)
                                    got = try_micro_snap(jp_gen, g_snap, s_snap, sn_now, c, tx, ty, tz, bit)
                                    if got is not None:
                                        print(
                                            f"\n⭐⭐⭐ MICRO-SNAP ROCKET GRAB [{tag}] FROM leg={leg+1} d={d_star:.0f} @({x:.0f},{y:.0f},{z:.0f}) -> f={len(got)} (rel={len(got)-146239}, {time.time()-t0:.1f}s)!! ⭐⭐⭐",
                                            flush=True,
                                        )
                                        return finish_star_exit(jp_gen, hdr, got, cfg["out"], tag)

                            act = s.action
                            if act == 0x000008A7 or ((act & 0x800) == 0 and s.fvel > 120.0 and step >= 2):
                                # Reached next wall-kick or high-speed bounce floor!
                                if s.fvel > 130.0 and y <= cfg["y_cap"]:
                                    # Diversity key: spatial cell + yaw sector + action type
                                    key = (
                                        int(x // 220),
                                        int(y // 180),
                                        int(z // 220),
                                        int((s.yaw + 32768) // 4096),
                                        1 if act == 0x8A7 else 0,
                                    )
                                    # Score: climb toward ty, AND reward angular/spatial diversity near waypoint & star!
                                    d_way = math.dist((x, y, z), (wx, wy, wz))
                                    y_err = abs(y - (ty - 200.0)) if y > ty - 400.0 else (ty - 200.0 - y)
                                    score = y_err * 0.8 + min(d_star, d_way) * 0.45 - min(s.fvel, 350.0) * 1.5
                                    prev = by_key.get(key)
                                    if prev is None or score < prev[0]:
                                        by_key[key] = (score, jc.dump_mutable(jp_gen, g), list(c), cur_pa, x, y, z, s.fvel, s.yaw, d_star, d_way)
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
            print(f"  [{tag}] Beam emptied at leg={leg+1}!", flush=True)
            break

        # Pick diverse beam:
        #   - Top 14 by composite score
        #   - Top 12 closest to star
        #   - Top 12 closest to corridor waypoint
        #   - Top 12 highest y (pure climbers)
        #   - Top 10 distinct yaw sectors!
        picked = list(vals[:14])
        pids = {id(t) for t in picked}
        for sort_fn, lim in (
            (lambda t: t[9], 26),
            (lambda t: t[10], 38),
            (lambda t: -t[5], 50),
        ):
            for t in sorted(vals, key=sort_fn):
                if len(picked) >= lim:
                    break
                if id(t) not in pids:
                    picked.append(t); pids.add(id(t))
        seen_yaw = set()
        for t in vals:
            ys = int((t[8] + 32768) // 4096)
            if ys not in seen_yaw and id(t) not in pids:
                seen_yaw.add(ys)
                picked.append(t); pids.add(id(t))
                if len(picked) >= 60:
                    break

        top_y = max(t[5] for t in vals)
        best_d = min(vals, key=lambda t: t[9])
        print(
            f"  [{tag}] leg={leg+1:2d}: cand={len(vals):4d} beam={len(picked):2d} top_y={top_y:7.1f} "
            f"best_wk_d={best_d[9]:6.0f} @({best_d[4]:.0f},{best_d[5]:.0f},{best_d[6]:.0f}) yaw={best_d[8]} "
            f"| closest_flyby={best_close[0]:.0f} snaps={len(snap_tested)} ({time.time()-t0:.1f}s)",
            flush=True,
        )
        beam = [(t[0], t[1], t[2], t[3], t[4], t[5], t[6], t[7], t[8]) for t in picked]
        if time.time() - t0 > 95.0:
            print(f"  [{tag}] Time cap (95s) reached.", flush=True)
            break

    if best_close[2] is not None:
        cp = os.path.join(WORK_DIR, f"{tag}_best_flyby.m64")
        jc.save_m64(cp, hdr, best_close[2])
        print(f"  [{tag}] Best flyby d={best_close[0]:.1f} info={best_close[1]} -> {cp}", flush=True)
    return None


def main():
    os.makedirs(WORK_DIR, exist_ok=True)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, r_pads = jc.load_m64(LAUNCH_M64)

    # Advance to first 0x8a7 at f=146509 + 1 frame A-release -> ready for leg 1 wall-kick!
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for f in range(146509):
        g.step_game(r_pads[f])
    base_pads = list(r_pads[:146509])
    p = GamePad(0, 0, 0)
    g.step_game(p)
    base_pads.append(p)
    print(f"Base 0x8a7 f={len(base_pads)}: pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) fv={s.fvel:.1f} yaw={s.yaw} act=0x{s.action:08x}", flush=True)
    base_snap = jc.dump_mutable(jp_gen, g)

    targets = sys.argv[1:] if len(sys.argv) > 1 else ["v104_s2", "v105_s5"]
    for t in targets:
        solve_target(jp_gen, hdr, base_snap, base_pads, t, TARGETS[t])


if __name__ == "__main__":
    main()
