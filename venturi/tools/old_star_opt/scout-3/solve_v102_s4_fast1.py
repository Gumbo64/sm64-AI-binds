#!/usr/bin/env python3
"""1T (nice -n 10) FAST=1 Rocket Elevator Climber & Grabber for V102 TTC:S4 (Stomp on the Thwomp)!
Target: S4 = (2200.0, 7300.0, 2210.0), bit 0x08 -> cs_ttc = 0x0c (96*), clean L6A2 exit.
Starts straight from fast1_s5_seed_y2450.m64 (y=+2,716.5, fv=+289.1, f=146,684) -> climbs
to y=+7,100..+7,400 via octagonal wall-kicks + bonus high-speed grounded double-jumps!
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
SEED_Y2450 = os.path.join(WORK_DIR, "fast1_s5_seed_y2450.m64")
OUT_M64 = os.path.join(OUT_ROOT, "v102_ttc_s4_fast1_rocket_opt.m64")

TX, TY, TZ = 2200.0, 7300.0, 2210.0
GRAB_PT = (2250.0, 7150.0, 2200.0)
BIT = 0x08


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
        f"  [v102_s4] SAVED {OUT_M64}: len={len(full)} visit={len(full)-145950}f "
        f"exit_f={exit_f} L{s2.level}A{s2.area} stars={s2.stars} cs_ttc=0x{s2.course_stars[13]:02x}",
        flush=True,
    )
    return full


def try_s4_finish(jp_gen, g, s, sn, ps):
    """Cheap finish tester whenever Mario is near S4 (y >= 6200, d < 1200):
    try Z-gp, B-dive toward S4, and grounded jump/double-jump into S4!
    """
    for mode in ("gp", "dive", "steer", "wk_steer"):
        jc.restore_mutable(jp_gen, g, sn)
        c = list(ps)
        prev_a = False
        for t in range(42):
            if s.stars >= 96 and (s.course_stars[13] & BIT) != 0:
                return c
            if s.stars >= 96 or s.pos[1] < 5800.0:
                break
            gnd = ((s.action & 0x800) == 0)
            if mode == "gp" and t == 0:
                p = GamePad(0x2000, 0, 0)
            elif mode == "dive" and t == 0:
                p = steer_to(s, TX, TZ, btn=0x4000)
            elif s.action == 0x000008A7:
                p = steer_to(s, TX, TZ, btn=0x8000 if not prev_a else 0)
            elif gnd:
                p = steer_to(s, TX, TZ, btn=0x8000 if not prev_a else 0)
            else:
                hold_a = (prev_a and s.vel[1] > 6.0)
                if mode == "steer" and math.hypot(s.pos[0] - TX, s.pos[2] - TZ) < 180.0 and s.pos[1] > 7100.0:
                    p = GamePad(0x2000, 0, 0)
                else:
                    p = steer_to(s, TX, TZ, btn=0x8000 if hold_a else 0)
            g.step_game(p); c.append(p)
            prev_a = (p.button & 0x8000) != 0
        if s.stars >= 96 and (s.course_stars[13] & BIT) != 0:
            return c
    return None


def main():
    t0 = time.time()
    os.makedirs(WORK_DIR, exist_ok=True)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, seed_pads = jc.load_m64(SEED_Y2450)

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    g_t = jp_gen.create_game()
    s_t = jc.FastState(g_t, jc.JP)

    # Collect initial beam from the last 2 wall-kicks of fast1_s5_seed_y2450.m64 (f=146669 & f=146684)!
    init_beam = []
    for i, p in enumerate(seed_pads):
        g.step_game(p)
        if i + 1 in (146654, 146669, 146684):
            print(f"Seed pt f={i+1}: pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) fv={s.fvel:.1f} vy={s.vel[1]:.1f} yaw={s.yaw} act=0x{s.action:08x}", flush=True)
            init_beam.append((0.0, jc.dump_mutable(jp_gen, g), list(seed_pads[: i + 1]), (p.button & 0x8000) != 0, s.pos[0], s.pos[1], s.pos[2], s.fvel, s.yaw))

    beam = init_beam
    best_y = (2716.5, None, None)
    best_d = (99999.0, None, None)
    try_seen = set()

    steer_offs = (0, 6000, -6000, 12000, -12000, 18000, -18000, 26000, -26000, 32768)
    vy_rels = (6.0, 18.0, 34.0, 50.0)

    for leg in range(18):
        by_key = {}
        tries_leg = 0
        for _, sn, ps, pa, x0, y0, z0, fv0, yaw0 in beam:
            delays = (0, 1, 2) if y0 > 5000.0 else (0, 1)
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
                            if s.action != 0x000008A7 and (s.action & 0x800) != 0:
                                ok_start = False; break
                        if not ok_start:
                            continue
                        if s.action == 0x000008A7:
                            if cur_pa:
                                p = GamePad(0, 0, 0); g.step_game(p); c.append(p); cur_pa = False
                            p = steer_fyaw(s, s.yaw + steer_off, btn=0x8000)
                            g.step_game(p); c.append(p); cur_pa = True
                        elif (s.action & 0x800) == 0:
                            # Bonus high-speed grounded rocket jump / double-jump!
                            if cur_pa:
                                p = steer_fyaw(s, s.yaw + steer_off, btn=0); g.step_game(p); c.append(p); cur_pa = False
                            p = steer_fyaw(s, s.yaw + steer_off, btn=0x8000)
                            g.step_game(p); c.append(p); cur_pa = True

                        for step in range(30):
                            if s.stars >= 96 and (s.course_stars[13] & BIT) != 0:
                                print(
                                    f"\n⭐⭐⭐ DIRECT ROCKET GRAB [v102_s4] AT leg={leg+1} f={len(c)} (rel={len(c)-146239}, {time.time()-t0:.1f}s) pos={s.pos}!! ⭐⭐⭐",
                                    flush=True,
                                )
                                finish_star_exit(jp_gen, hdr, c)
                                return
                            if s.stars >= 96:
                                break
                            x, y, z = s.pos
                            d_s4 = math.dist((x, y, z), (TX, TY, TZ))
                            if y > best_y[0] and s.fvel > 80.0:
                                best_y = (y, (x, y, z, s.fvel, s.vel[1], hex(s.action), len(c)), list(c))
                            if d_s4 < best_d[0]:
                                best_d = (d_s4, (x, y, z, s.fvel, s.vel[1], hex(s.action), len(c)), list(c))

                            # Cheap finish test whenever near S4!
                            if y >= 6200.0 and d_s4 < 1400.0:
                                tk = (int(x // 120), int(y // 120), int(z // 120))
                                if tk not in try_seen:
                                    try_seen.add(tk)
                                    tries_leg += 1
                                    got = try_s4_finish(jp_gen, g_t, s_t, jc.dump_mutable(jp_gen, g), c)
                                    if got is not None:
                                        print(
                                            f"\n⭐⭐⭐ BOOOOOOM!! FINISH-GRAB [v102_s4] FROM leg={leg+1} @({x:.0f},{y:.0f},{z:.0f}) -> f={len(got)} (rel={len(got)-146239}, {time.time()-t0:.1f}s)!! ⭐⭐⭐",
                                            flush=True,
                                        )
                                        finish_star_exit(jp_gen, hdr, got)
                                        return

                            act = s.action
                            if act == 0x000008A7 or ((act & 0x800) == 0 and s.fvel > 90.0 and step >= 2):
                                if s.fvel > 95.0 and y >= 2200.0:
                                    key = (
                                        int(x // 240),
                                        int(y // 200),
                                        int(z // 240),
                                        int((s.yaw + 32768) // 4096),
                                        1 if act == 0x8A7 else 0,
                                    )
                                    # Strongly reward climbing up to y=7200 and heading into SE corner (+X, +Z) once high!
                                    y_rem = max(0.0, 7250.0 - y)
                                    se_pen = d_s4 * (0.65 if y > 5200.0 else 0.15)
                                    gnd_bon = -220.0 if (act & 0x800) == 0 else 0.0  # love rocket double-jumps!
                                    score = y_rem * 0.9 + se_pen + gnd_bon - min(s.fvel, 350.0) * 1.4
                                    prev = by_key.get(key)
                                    if prev is None or score < prev[0]:
                                        by_key[key] = (score, jc.dump_mutable(jp_gen, g), list(c), cur_pa, x, y, z, s.fvel, s.yaw, d_s4, act)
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

        picked = list(vals[:18])
        pids = {id(t) for t in picked}
        # Reserve slots for: pure top-y climbers, closest to S4, high-speed grounded bounces, and SE-quadrant states!
        for sort_fn, lim in (
            (lambda t: -t[5], 36),                                        # pure climbers!
            (lambda t: t[9], 52),                                         # closest to S4!
            (lambda t: (0 if (t[10] & 0x800) == 0 else 1, -t[5]), 62),    # grounded rocket-jumpers!
            (lambda t: (0 if (t[4] > 0 and t[6] > 0) else 1, -t[5]), 72), # SE quadrant!
        ):
            for t in sorted(vals, key=sort_fn):
                if len(picked) >= lim:
                    break
                if id(t) not in pids:
                    picked.append(t); pids.add(id(t))

        topy = max(vals, key=lambda t: t[5])
        cl = min(vals, key=lambda t: t[9])
        print(
            f"  leg={leg+1:2d}: cand={len(vals):4d} top_y={topy[5]:6.0f}@({topy[4]:.0f},{topy[6]:.0f},fv={topy[7]:.0f},act=0x{topy[10]:x}) "
            f"| best_d={cl[9]:5.0f}@({cl[4]:.0f},{cl[5]:.0f},{cl[6]:.0f}) | overall_d={best_d[0]:.0f} tries={tries_leg} ({time.time()-t0:.1f}s)",
            flush=True,
        )
        beam = [(t[0], t[1], t[2], t[3], t[4], t[5], t[6], t[7], t[8]) for t in picked]
        if time.time() - t0 > 135.0:
            print("Time cap reached.", flush=True)
            break

    if best_y[2] is not None:
        cp = os.path.join(WORK_DIR, "v102_s4_top_y_seed.m64")
        jc.save_m64(cp, hdr, best_y[2])
        print(f"Saved top_y seed ({best_y[1]}) -> {cp}", flush=True)
    if best_d[2] is not None:
        cp2 = os.path.join(WORK_DIR, "v102_s4_closest_seed.m64")
        jc.save_m64(cp2, hdr, best_d[2])
        print(f"Saved closest S4 seed (d={best_d[0]:.1f}, {best_d[1]}) -> {cp2}", flush=True)


if __name__ == "__main__":
    main()
