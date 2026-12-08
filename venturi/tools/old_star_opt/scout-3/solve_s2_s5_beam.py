#!/usr/bin/env python3
"""1T (nice -n 10) Targeted micro-beam solver for:
  - V104 TTC:S2 (The Pit and the Pendulums: (-1850.0, +300.0, -950.0), bit 0x02 -> cs_ttc=0x06)
  - V105 TTC:S5 (Timed Jumps on Moving Bars: (-1050.0, +2400.0, -790.0), bit 0x10 -> cs_ttc=0x14)
Uses our 100% legit, 100% RNG+GT-free FAST=1 TTC Rocket Elevator seeds!
"""
from __future__ import annotations

import ctypes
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

STARS = {
    "v104_s2": {
        "seed": os.path.join(WORK_DIR, "fast1_s2_seed_wk7.m64"),
        "target": (-1850.0, 300.0, -950.0),
        "bit": 0x02,
        "out": os.path.join(OUT_ROOT, "v104_ttc_s2_fast1_rocket_opt.m64"),
        "min_y": -600.0,
        "start_back": 35,  # also include wk=5,6,7 frames before end!
    },
    "v105_s5": {
        "seed": os.path.join(WORK_DIR, "fast1_s5_seed_y2450.m64"),
        "target": (-1050.0, 2400.0, -790.0),
        "bit": 0x10,
        "out": os.path.join(OUT_ROOT, "v105_ttc_s5_fast1_rocket_opt.m64"),
        "min_y": 1500.0,
        "start_back": 35,  # also include 1-2 bounces earlier!
    },
}


def steer_to(s, tx, tz, btn=0, mag=127.0):
    dx = tx - s.pos[0]
    dz = tz - s.pos[2]
    tyaw = math.atan2(dx, dz)
    diff = tyaw - s.lakitu_yaw * (math.pi / 32768.0)
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))


def steer_yaw(s, yaw_rad, btn=0, mag=127.0):
    diff = yaw_rad - s.lakitu_yaw * (math.pi / 32768.0)
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))


def finish_star_exit(jp_gen, g, s, hdr, star_pads, out_path, tag):
    """Play from star_pads, mash save menu cleanly to L6A2 + 5f settle, save."""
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


def solve_one(jp_gen, tag, cfg):
    t0 = time.time()
    tx, ty, tz = cfg["target"]
    bit = cfg["bit"]
    hdr, seed_pads = jc.load_m64(cfg["seed"])
    print(f"\n=== [{tag}] Solving target=({tx:.0f},{ty:.0f},{tz:.0f}) bit=0x{bit:02x} from {os.path.basename(cfg['seed'])} (len={len(seed_pads)}) ===", flush=True)

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    # Replay up to start_f, collecting snapshots along the final `start_back` frames (especially 0x8a7 wall-kick frames!)
    start_f = len(seed_pads) - cfg["start_back"]
    for i in range(start_f):
        g.step_game(seed_pads[i])

    # Collect initial beam states from the last start_back frames (every 0x8a7 frame + final frame)
    init_states = []
    for i in range(start_f, len(seed_pads)):
        p = seed_pads[i]
        g.step_game(p)
        if s.action == 0x000008A7 or i == len(seed_pads) - 1 or (i - start_f) % 8 == 0:
            prev_a = (p.button & 0x8000) != 0
            d = math.dist(s.pos, (tx, ty, tz))
            init_states.append((d, jc.dump_mutable(jp_gen, g), list(seed_pads[: i + 1]), prev_a, s.pos[0], s.pos[1], s.pos[2]))
            print(f"  seed_pt f={i+1}: pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) fv={s.fvel:.1f} vy={s.vel[1]:.1f} act=0x{s.action:08x} d={d:.0f}", flush=True)

    # First: try instant direct steer + jump/dive/gp rollouts from each init_state!
    # Also run a fast focused beam search (up to 140 steps, beam width 90)
    beam = [(st[0], st[1], st[2], st[3]) for st in init_states]
    best_dist = (99999.0, None, None)

    # Steering angles relative to target direction
    rel_angles = [0.0, 0.35, -0.35, 0.75, -0.75, 1.3, -1.3, math.pi]

    for step in range(135):
        best_by_key = {}
        for _, sn, ps, prev_a in beam:
            jc.restore_mutable(jp_gen, g, sn)
            x0, y0, z0 = s.pos
            act0 = s.action
            vy0 = s.vel[1]
            fv0 = s.fvel
            to_target = math.atan2(tx - x0, tz - z0)
            d_xz = math.hypot(tx - x0, tz - z0)
            d_3d = math.dist((x0, y0, z0), (tx, ty, tz))

            cands = []
            if act0 == 0x000008A7:
                # Wall-kick frame! Try wall-kick (if not prev_a) AND releasing A AND diving/falling
                if not prev_a:
                    cands.append((GamePad(0x8000, 0, 0), True))
                    cands.append((steer_to(s, tx, tz, btn=0x8000), True))
                else:
                    cands.append((GamePad(0, 0, 0), False))
                    cands.append((steer_to(s, tx, tz, btn=0), False))
                cands.append((GamePad(0x4000, 0, 0), False))  # B-dive off wall!
            elif (act0 & 0x00000800) == 0:
                # Grounded! Steer straight to target, plus jump/long-jump/dive/side-angles
                for ang in (0.0, 0.45, -0.45, 1.0, -1.0, math.pi):
                    cands.append((steer_yaw(s, to_target + ang, btn=0), False))
                    if not prev_a:
                        cands.append((steer_yaw(s, to_target + ang, btn=0x8000), True))
                cands.append((steer_to(s, tx, tz, btn=0x4000), False))  # dive
                if not prev_a:
                    cands.append((steer_to(s, tx, tz, btn=0xA000), True))  # Z+A long jump / backflip
                cands.append((GamePad(0, 0, 0), False))
            else:
                # Airborne!
                for ang in rel_angles:
                    cands.append((steer_yaw(s, to_target + ang, btn=0), False))
                    if vy0 > 5.0 and prev_a:
                        cands.append((steer_yaw(s, to_target + ang, btn=0x8000), True))
                # Neutral / slow-down / B-dive / Z ground-pound (especially when above target!)
                cands.append((GamePad(0, 0, 0), False))
                cands.append((steer_to(s, tx, tz, btn=0x4000), False))  # B kick/dive to brake or redirect!
                cands.append((steer_yaw(s, to_target + math.pi, btn=0x4000), False))  # reverse-B brake!
                if d_xz < 750.0 and y0 > ty - 50.0:
                    cands.append((GamePad(0x2000, 0, 0), False))  # Z ground-pound straight down onto star/platform!
                elif y0 > ty + 180.0 and fv0 > 60.0:
                    cands.append((GamePad(0x2000, 0, 0), False))  # Z ground-pound to kill excess speed/height!

            for p, pa_next in cands:
                jc.restore_mutable(jp_gen, g, sn)
                g.step_game(p)
                if s.stars >= 96 and (s.course_stars[13] & bit) != 0:
                    dt = time.time() - t0
                    print(
                        f"\n*** BOOOOOOM!! [{tag}] GRABBED TARGET STAR (bit=0x{bit:02x}, cs_ttc=0x{s.course_stars[13]:02x}) "
                        f"at f={len(ps)+1} (rel={len(ps)+1-146239}, dt={dt:.1f}s)!! ***",
                        flush=True,
                    )
                    return finish_star_exit(jp_gen, g, s, hdr, ps + [p], cfg["out"], tag)
                if s.stars >= 96:
                    # Wrong star! Skip!
                    continue
                x, y, z = s.pos
                if y < cfg["min_y"] or s.action in (0x00020338, 0x00020339):
                    continue
                d3 = math.dist((x, y, z), (tx, ty, tz))
                dxz = math.hypot(x - tx, z - tz)
                dy = y - ty
                if d3 < best_dist[0]:
                    best_dist = (d3, (x, y, z, s.fvel, s.vel[1], s.action, len(ps) + 1), ps + [p])
                # Score: strongly reward getting close in 3D, staying at or slightly above target height, and landing near target!
                score = d3 + (max(0.0, ty - y) * 1.4) + (len(ps) - len(seed_pads)) * 1.2
                if (s.action & 0x800) == 0 and dxz < 900.0 and abs(dy) < 350.0:
                    score -= 180.0  # bonus for grounded near target!
                ag = 1 if s.action == 0x8A7 else (2 if (s.action & 0x800) == 0 else (3 if s.action == 0x008008A9 else 0))
                key = (
                    int(x // 90),
                    int(y // 90),
                    int(z // 90),
                    int(s.fvel // 45),
                    int(s.vel[1] // 25),
                    ag,
                )
                prev = best_by_key.get(key)
                if prev is None or score < prev[0]:
                    best_by_key[key] = (score, jc.dump_mutable(jp_gen, g), ps + [p], pa_next, d3, x, y, z, s.fvel, s.action)

        nxt = sorted(best_by_key.values(), key=lambda t: t[0])
        if not nxt:
            print(f"  [{tag}] Beam emptied at step={step}!", flush=True)
            break
        if (step + 1) % 10 == 0:
            b = min(nxt, key=lambda t: t[4])
            print(
                f"  [{tag}] step={step+1:3d}: n={len(nxt):4d} best_now_d={b[4]:6.1f} @({b[5]:.0f},{b[6]:.0f},{b[7]:.0f}) fv={b[8]:.0f} act=0x{b[9]:x} | overall_best_d={best_dist[0]:.1f} ({time.time()-t0:.1f}s)",
                flush=True,
            )
        # Keep top 55 by score + top 35 by pure 3D dist + top 15 grounded near target!
        picked = list(nxt[:55])
        pids = {id(t) for t in picked}
        for t in sorted(nxt, key=lambda t: t[4]):
            if len(picked) >= 90:
                break
            if id(t) not in pids:
                picked.append(t)
                pids.add(id(t))
        for t in sorted(nxt, key=lambda t: (0 if (t[9] & 0x800) == 0 else 1, t[4])):
            if len(picked) >= 105:
                break
            if id(t) not in pids:
                picked.append(t)
                pids.add(id(t))
        beam = [(t[0], t[1], t[2], t[3]) for t in picked]

        if time.time() - t0 > 75.0:
            print(f"  [{tag}] Time cap (75s) reached; overall_best_d={best_dist[0]:.1f}", flush=True)
            break

    if best_dist[2] is not None:
        clos_path = os.path.join(WORK_DIR, f"{tag}_closest_beam.m64")
        jc.save_m64(clos_path, hdr, best_dist[2])
        print(f"  [{tag}] Saved closest beam state (d={best_dist[0]:.1f}, info={best_dist[1]}) -> {clos_path}", flush=True)
    return None


def main():
    os.makedirs(WORK_DIR, exist_ok=True)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    targets = sys.argv[1:] if len(sys.argv) > 1 else ["v104_s2", "v105_s5"]
    for t in targets:
        solve_one(jp_gen, t, STARS[t])


if __name__ == "__main__":
    main()
