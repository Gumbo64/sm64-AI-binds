#!/usr/bin/env python3
"""Fly 100% legit, 100% RNG-free FAST=1 TTC Pendulum Rocket (_fast1_rocket_launch.m64)
via octagonal cylinder wall-kick elevator straight up to the top coin deck y >= +6000!
Saves _fast1_top6200_seed.m64 (landed cleanly on y >= 5200..6219 deck!) for V101 TTC:100c+S6!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import math
import os
import pickle
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket")


def stick_for_yaw(target_yaw, cam_yaw, mag=127):
    diff = (target_yaw - cam_yaw) * (math.pi / 32768.0)
    return max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff)))))


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, seed_f1 = jc.load_m64(os.path.join(OUT_DIR, "_seed_fast1.m64"))
    snap_f1 = pickle.load(open(os.path.join(OUT_DIR, "_snap_fast1.pkl"), "rb"))
    res = pickle.load(open(os.path.join(OUT_DIR, "_fast1_rocket_legit.pkl"), "rb"))
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)

    # Start right at rel=215 (after launch frame f=146499 vy=+132.38, fv=+299.4)
    launch_rel = 215
    base_pads = list(res["pads_full"][:launch_rel])
    jc.restore_mutable(jp_gen, g, snap_f1)
    s.refresh_base()
    for p in base_pads:
        g.step_game(p)
    sn_launch = jc.dump_mutable(jp_gen, g)

    # Relative stick offsets around Mario's current yaw (forward, slight-left, slight-right, left, right, neutral)
    yaw_offsets = [0, 4096, -4096, 8192, -8192, 16384, -16384]

    beam = [(0.0, sn_launch, list(base_pads), True)]
    landed_top = None
    best_y_ever = -9999.0

    for step in range(380):
        best_by_key = {}
        for _, sn, ps, prev_a in beam:
            jc.restore_mutable(jp_gen, g, sn)
            s.refresh_base()
            x0, y0, z0 = s.pos
            act0 = s.action
            yaw0 = s.yaw
            cam0 = s.lakitu_yaw

            cand_pads = []
            if act0 == 0x000008A7:
                # Wall hit -> immediately wallkick with A!
                if not prev_a:
                    for dy in (0, 6144, -6144, 12288, -12288):
                        sx, sy = stick_for_yaw(yaw0 + dy, cam0, 127)
                        cand_pads.append((GamePad(0x8000, sx, sy), True))
                else:
                    cand_pads.append((GamePad(0, 0, 0), False))
            elif (act0 & 0x00000800) == 0:
                # Grounded! Check if landed right on Box #1 deck (-828, 6219, -935) (y >= 6150, d_xz < 550)!
                if y0 >= 6150.0 and math.hypot(x0 + 828.0, z0 + 935.0) < 550.0 and abs(s.fvel) < 45.0:
                    print(f"\n*** BOOM!! LANDED ON BOX #1 DECK y={y0:.1f} at rel={len(ps)} (step={step}, {time.time()-t0:.1f}s)!! ***", flush=True)
                    print(f"    pos={tuple(round(v,1) for v in s.pos)} act={hex(act0)} fv={s.fvel:.1f}", flush=True)
                    landed_top = list(ps)
                    break
                btn_a = 0x8000 if not prev_a else 0
                for dy in (0, 6144, -6144):
                    sx, sy = stick_for_yaw(yaw0 + dy, cam0, 127)
                    cand_pads.append((GamePad(btn_a, sx, sy), btn_a != 0))
                if y0 >= 5800.0:
                    cand_pads.append((GamePad(0, 0, 0), False))
            else:
                for dy in yaw_offsets:
                    sx, sy = stick_for_yaw(yaw0 + dy, cam0, 127)
                    if s.vel[1] > 10.0:
                        cand_pads.append((GamePad(0x8000, sx, sy), True))
                    cand_pads.append((GamePad(0, sx, sy), False))
                if y0 >= 6150.0:
                    cand_pads.append((GamePad(0x2000, 0, 0), False))
                    cand_pads.append((GamePad(0x4000, 0, 0), False))

            for p, pa_next in cand_pads:
                jc.restore_mutable(jp_gen, g, sn)
                s.refresh_base()
                g.step_game(p)
                if s.level != 14 or s.action in (0x00020338, 0x00020339):
                    continue
                x, y, z = s.pos
                if y > best_y_ever:
                    best_y_ever = y
                if y >= 6150.0 and math.hypot(x + 828.0, z + 935.0) < 550.0 and (s.action & 0x00000800) == 0 and abs(s.fvel) < 45.0:
                    print(f"\n*** BOOM!! LANDED CLEANLY ON BOX #1 DECK y={y:.1f} at rel={len(ps)+1} (step={step+1}, {time.time()-t0:.1f}s)!! ***", flush=True)
                    print(f"    pos={tuple(round(v,1) for v in s.pos)} act={hex(s.action)} fv={s.fvel:.1f}", flush=True)
                    landed_top = ps + [p]
                    break
                fv = abs(s.fvel)
                if y < 6100.0 and fv < 90.0:
                    continue
                y_proj = y + max(0.0, s.vel[1]) * 4.0
                if y < 6100.0:
                    score = (6600.0 - y_proj) - min(fv, 320.0) * 6.0
                else:
                    d_top = math.hypot(x + 828.0, z + 935.0)
                    score = d_top * 1.2 + abs(y - 6280.0) * 0.5 - (800.0 if (s.action == 0x008008A9 and d_top < 500.0) else 0.0)
                ag = 1 if s.action == 0x8A7 else (2 if s.action == 0x8008A9 else 0)
                key = (int(x // 250), int(y // 180), int(z // 250), int((s.yaw + 32768) // 4096), ag, int(pa_next))
                prev = best_by_key.get(key)
                if prev is None or score < prev[0]:
                    best_by_key[key] = (score, jc.dump_mutable(jp_gen, g), ps + [p], pa_next, x, y, z, s.fvel, s.yaw, s.action)
            if landed_top is not None:
                break
        if landed_top is not None:
            break
        nxt = sorted(best_by_key.values(), key=lambda t: t[0])
        if not nxt:
            print(f"Beam empty at step {step+1}! best_y_ever={best_y_ever:.1f}", flush=True)
            break
        if (step + 1) % 20 == 0:
            top_y_t = max(nxt, key=lambda t: t[5])
            print(f"  step={step+1:3d} (rel={launch_rel+step+1:3d}): n={len(nxt):4d} best_y={top_y_t[5]:7.1f} @({top_y_t[4]:.0f},{top_y_t[5]:.0f},{top_y_t[6]:.0f}) fv={top_y_t[7]:.0f} yaw={top_y_t[8]} act={hex(top_y_t[9])}", flush=True)
        # Keep top 48 by score + top 24 strictly highest y!
        picked = list(nxt[:48])
        pids = {id(t) for t in picked}
        for t in sorted(nxt, key=lambda t: -t[5]):
            if len(picked) >= 72:
                break
            if id(t) not in pids:
                picked.append(t)
                pids.add(id(t))
        beam = [(t[0], t[1], t[2], t[3]) for t in picked]

    if landed_top is None:
        print(f"Did not land on top deck! best_y_ever={best_y_ever:.1f}")
        return

    # Add 10 settle frames on top deck & save!
    jc.restore_mutable(jp_gen, g, snap_f1)
    s.refresh_base()
    for p in landed_top:
        g.step_game(p)
    for _ in range(10):
        g.step_game(GamePad(0, 0, 0))
        landed_top.append(GamePad(0, 0, 0))
    out_m64 = os.path.join(OUT_DIR, "_fast1_top6200_seed.m64")
    jc.save_m64(out_m64, hdr_jp, list(seed_f1) + landed_top)
    print(f"SAVED {out_m64} (len={len(seed_f1)+len(landed_top)}, rel={len(landed_top)}, pos={tuple(round(v,1) for v in s.pos)}, act={hex(s.action)})!", flush=True)

    # Verify 5/5 RNG-free invariance of the top-6200 climb!
    rng_addr = jc.JP["gRandomSeed16"]
    ok_n = 0
    end_pos = s.pos
    for seed in (0x0001, 0x1337, 0xBEEF, 0xCAFE, 0xFFFF):
        jc.restore_mutable(jp_gen, g, snap_f1)
        s.refresh_base()
        ctypes.c_uint16.from_address(s.base + rng_addr).value = seed
        for p in landed_top:
            g.step_game(p)
        ok = (math.dist(s.pos, end_pos) < 0.01 and s.level == 14)
        ok_n += int(ok)
    print(f"TOP-6200 CLIMB RNG-FREE INVARIANCE: {ok_n}/5 PASS!!", flush=True)


if __name__ == "__main__":
    main()
