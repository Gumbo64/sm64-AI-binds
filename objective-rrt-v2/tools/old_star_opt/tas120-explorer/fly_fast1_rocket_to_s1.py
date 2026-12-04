#!/usr/bin/env python3
"""Fly directly from our 100% legit, 100% RNG-free FAST=1 pendulum rocket launch
(_fast1_rocket_launch.m64, f=146499 vy0=+132.38 u/f) via TTC wallkick-bounce chain
STRAIGHT into V103 TTC:S1 (Roll into the Cage, (-1533.6, -1338.8, -1058.0)) + clean L6A2 exit!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import json
import math
import os
import pickle
import shutil
import struct
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket")
V100_M64 = os.path.join(BASE, "tools/jp_port/chain/v100.m64")
DELIVER_TOP = os.path.join(BASE, "runs/TTC_rng_free_rocket_JP.m64")
DELIVER_LOCAL = os.path.join(OUT_DIR, "TTC_rng_free_rocket_JP.m64")

S1_X, S1_Y, S1_Z = -1533.6, -1338.8, -1058.0


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, seed_f1 = jc.load_m64(os.path.join(OUT_DIR, "_seed_fast1.m64"))
    snap_f1 = pickle.load(open(os.path.join(OUT_DIR, "_snap_fast1.pkl"), "rb"))
    res = pickle.load(open(os.path.join(OUT_DIR, "_fast1_rocket_legit.pkl"), "rb"))
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)

    # Launch prefix locked through f=146499 (rel=215 ACT_JUMP vy=+132.38 u/f, fv=+299.4)!
    # Start beam right at rel=215 (after launch frame!) so we can steer air trajectory + wallkicks!
    launch_rel = 215
    base_pads = list(res["pads_full"][:launch_rel])
    jc.restore_mutable(jp_gen, g, snap_f1)
    s.refresh_base()
    for p in base_pads:
        g.step_game(p)
    sn_launch = jc.dump_mutable(jp_gen, g)
    print(f"Start beam at rel={launch_rel}: pos={tuple(round(v,1) for v in s.pos)} vy={s.vel[1]:.2f} fv={s.fvel:.1f} act={hex(s.action)}", flush=True)

    sticks = [
        (0, 0),
        (127, 0), (-127, 0), (0, 127), (0, -127),
        (90, 90), (-90, 90), (90, -90), (-90, -90),
    ]

    # State in beam: (score, sn, pads, prev_a)
    beam = [(0.0, sn_launch, list(base_pads), True)]
    star_pads = None
    best_d_overall = 9999.0

    # Exact S1 Cage floor entrance corridor from v103_s1: (-1150, -1453, -720) -> (-1355, -1453, -935) -> (-1533.6, -1338.8, -1058.0)!
    OPEN_X, OPEN_Y, OPEN_Z = -1150.0, -1453.0, -720.0

    for step in range(160):
        best_by_key = {}
        for _, sn, ps, prev_a in beam:
            jc.restore_mutable(jp_gen, g, sn)
            s.refresh_base()
            x0, y0, z0 = s.pos
            d_s1_now = math.dist((x0, y0, z0), (S1_X, S1_Y, S1_Z))
            act0 = s.action

            cand_pads = []
            if act0 == 0x000008A7:
                if not prev_a:
                    for sx, sy in sticks:
                        cand_pads.append((GamePad(0x8000, sx, sy), True))
                else:
                    cand_pads.append((GamePad(0, 0, 0), False))
            elif (act0 & 0x00000800) == 0:
                btn_a = 0x8000 if not prev_a else 0
                for sx, sy in sticks:
                    cand_pads.append((GamePad(0, sx, sy), False))
                    if btn_a != 0:
                        cand_pads.append((GamePad(btn_a, sx, sy), True))
                if y0 > -1800.0:
                    for sx, sy in [(-127, 0), (127, 0), (0, -127), (-90, -90), (90, -90)]:
                        cand_pads.append((GamePad(0x4000, sx, sy), False))
            else:
                for sx, sy in sticks:
                    if s.vel[1] > 10.0:
                        cand_pads.append((GamePad(0x8000, sx, sy), True))
                    cand_pads.append((GamePad(0, sx, sy), False))
                if y0 > -1900.0:
                    cand_pads.append((GamePad(0x2000, 0, 0), False))
                    for sx, sy in [(0, 0), (-127, 0), (127, 0), (0, -127), (-90, -90)]:
                        cand_pads.append((GamePad(0x4000, sx, sy), False))

            for p, pa_next in cand_pads:
                jc.restore_mutable(jp_gen, g, sn)
                s.refresh_base()
                g.step_game(p)
                if s.stars >= 96:
                    print(f"\n*** BOOM!! GRABBED V103 TTC:S1 STAR at rel={len(ps)+1} (step={step+1}, {time.time()-t0:.1f}s)!! ***", flush=True)
                    print(f"    pos={tuple(round(v,1) for v in s.pos)} act={hex(s.action)} stars={s.stars} cs_ttc={hex(s.course_stars[13])}", flush=True)
                    star_pads = ps + [p]
                    break
                x, y, z = s.pos
                if y < -4500.0 or s.action in (0x00020338, 0x00020339):
                    continue
                d_s1 = math.dist((x, y, z), (S1_X, S1_Y, S1_Z))
                d_open = math.dist((x, y, z), (OPEN_X, OPEN_Y, OPEN_Z))
                if d_s1 < best_d_overall:
                    best_d_overall = d_s1
                fv = abs(s.fvel)
                # Two-stage scoring:
                # 1. Until Mario is AT cage-floor height (y in [-1520..-1220]) and past the entrance (x < -1080, z < -680), guide straight to OPEN=(-1150,-1453,-720)!
                # 2. Once inside/at the cage entrance (-1520 <= y <= -1220 and x < -1080 and z < -680), guide straight into S1=(-1533.6,-1338.8,-1058.0)!
                in_corridor = (-1550.0 <= y <= -1200.0 and x < -1060.0 and z < -660.0)
                if in_corridor:
                    score = d_s1 * 1.5 - 600.0
                elif y < -2000.0:
                    y_proj = y + max(0.0, s.vel[1]) * 4.0
                    score = max(0.0, -1350.0 - y_proj) * 1.5 + d_open * 0.25 - min(fv, 320.0) * 3.5
                else:
                    # Strictly penalize climbing onto the cage roof (y > -1200)!
                    roof_pen = 900.0 if y > -1200.0 else 0.0
                    score = d_open * 1.6 + abs(y + 1453.0) * 0.6 + roof_pen
                if fv < 40.0 and y < -2000.0:
                    score += 1200.0
                ag = 1 if s.action == 0x8A7 else (2 if (s.action & 0x800) == 0 else 0)
                key = (int(x // 90), int(y // 90), int(z // 90), int(s.vel[1] // 24), int((s.yaw + 32768) // 4096), ag, int(pa_next))
                prev = best_by_key.get(key)
                if prev is None or score < prev[0]:
                    best_by_key[key] = (score, jc.dump_mutable(jp_gen, g), ps + [p], pa_next, x, y, z, s.fvel, s.yaw, s.action)
            if star_pads is not None:
                break
        if star_pads is not None:
            break
        nxt = sorted(best_by_key.values(), key=lambda t: t[0])
        if not nxt:
            print(f"Beam empty at step {step+1}!", flush=True)
            break
        if (step + 1) % 10 == 0 or step < 5:
            best_y_b = max(t[5] for t in nxt)
            best_d_t = min(nxt, key=lambda t: math.dist((t[4], t[5], t[6]), (S1_X, S1_Y, S1_Z)) + (9999.0 if t[5] > -1200.0 else 0.0))
            best_d_b = math.dist((best_d_t[4], best_d_t[5], best_d_t[6]), (S1_X, S1_Y, S1_Z))
            print(f"  step={step+1:3d} (rel={launch_rel+step+1:3d}): n={len(nxt):4d} best_y={best_y_b:7.1f} floor_d_s1={best_d_b:6.1f} @({best_d_t[4]:.0f},{best_d_t[5]:.0f},{best_d_t[6]:.0f}) fv={best_d_t[7]:.0f} yaw={best_d_t[8]} act={hex(best_d_t[9])}", flush=True)
        picked = list(nxt[:48])
        picked_ids = {id(t) for t in picked}
        for t in sorted(nxt, key=lambda t: math.dist((t[4], t[5], t[6]), (OPEN_X, OPEN_Y, OPEN_Z))):
            if len(picked) >= 80: break
            if id(t) not in picked_ids:
                picked.append(t); picked_ids.add(id(t))
        for t in sorted(nxt, key=lambda t: (0 if t[5] <= -1200.0 else 1, math.dist((t[4], t[5], t[6]), (S1_X, S1_Y, S1_Z)))):
            if len(picked) >= 104: break
            if id(t) not in picked_ids:
                picked.append(t); picked_ids.add(id(t))
        beam = [(t[0], t[1], t[2], t[3]) for t in picked]

    if star_pads is None:
        print(f"Did not grab S1 star in 110 steps! best_d_overall={best_d_overall:.1f}")
        return

    # Complete star dance + save menu -> clean L6A2 exit!
    jc.restore_mutable(jp_gen, g, snap_f1)
    s.refresh_base()
    for p in star_pads:
        g.step_game(p)
    full_rel = list(star_pads)
    for _ in range(300):
        p = jc.save_menu_mash_pad(s, full_rel[-1].button) if s.in_save_menu() else GamePad(0, 0, 0)
        g.step_game(p)
        full_rel.append(p)
        if s.level == 6 and s.area == 2 and s.stars >= 96 and not s.in_save_menu():
            # Add 5 idle frames in L6A2 for clean exit!
            for _ in range(5):
                g.step_game(GamePad(0, 0, 0))
                full_rel.append(GamePad(0, 0, 0))
            break
    print(f"Reached L{s.level}A{s.area} stars={s.stars} cs_ttc={hex(s.course_stars[13])} total_rel={len(full_rel)}", flush=True)

    full_pads = list(seed_f1) + full_rel
    jc.save_m64(DELIVER_LOCAL, hdr_jp, full_pads)

    # FULL Frame-0 JP WASM verification + 5/5 RNG-free invariance test!
    _, v100_pads = jc.load_m64(V100_M64)
    hdr_out, pads_out = jc.load_m64(DELIVER_LOCAL)
    crc = struct.unpack("<I", hdr_out[0xE4:0xE8])[0]
    cc = struct.unpack("<H", hdr_out[0xE8:0xEA])[0]
    v100_ok = (pads_out[:len(v100_pads)] == v100_pads)
    g2 = jp_gen.create_game()
    s2 = jc.FastState(g2, jc.JP)
    ttc_entry_f = None; star_f = None; exit_f = None
    max_y = -9999.0; max_vy = -9999.0; cs_b = None; cs_a = None
    cs_addr = jc.JP["gSaveBuffer"] + 0x0C + 13
    for i, p in enumerate(pads_out):
        g2.step_game(p)
        if ttc_entry_f is None and i >= 145950 and s2.level == 14 and s2.area == 1:
            ttc_entry_f = i + 1
            cs_b = ctypes.c_uint8.from_address(s2.base + cs_addr).value
        if i >= 146497 and s2.level == 14:
            if s2.pos[1] > max_y: max_y = s2.pos[1]
            if s2.vel[1] > max_vy: max_vy = s2.vel[1]
        if star_f is None and s2.stars >= 96:
            star_f = i + 1
            cs_a = ctypes.c_uint8.from_address(s2.base + cs_addr).value
        if star_f is not None and exit_f is None and s2.level == 6 and s2.area == 2:
            exit_f = i + 1
    spd = ctypes.c_int16.from_address(s2.base + jc.JP["gTTCSpeedSetting"]).value
    print(f"\n=== FRAME-0 CONTINUOUS JP WASM VERIFY ===", flush=True)
    print(f"  len={len(pads_out)} (visit={len(pads_out)-145950}f, l14={exit_f-ttc_entry_f if exit_f and ttc_entry_f else None}f) crc=0x{crc:08x} cc=0x{cc:04x} v100_exact={v100_ok}", flush=True)
    print(f"  ttc_entry={ttc_entry_f} spd={spd} launch_f=146499 star_f={star_f} exit_f={exit_f}", flush=True)
    print(f"  end=L{s2.level}A{s2.area} stars={s2.stars} cs_ttc=0x{cs_b:02x}->0x{cs_a:02x} max_vy=+{max_vy:.2f} peak_y={max_y:.1f}", flush=True)

    # 5/5 RNG-free invariance test!
    rng_addr = jc.JP["gRandomSeed16"]
    rng_pass = 0
    for seed in (0x0001, 0x1337, 0xBEEF, 0xCAFE, 0xFFFF):
        jc.restore_mutable(jp_gen, g2, snap_f1)
        s2.refresh_base()
        ctypes.c_uint16.from_address(s2.base + rng_addr).value = seed
        st_f = None; ex_f = None
        for j, p in enumerate(pads_out[146284:]):
            g2.step_game(p)
            if st_f is None and s2.stars >= 96: st_f = 146284 + j + 1
            if st_f is not None and ex_f is None and s2.level == 6 and s2.area == 2: ex_f = 146284 + j + 1
        cs_end = ctypes.c_uint8.from_address(s2.base + cs_addr).value
        ok = (s2.stars == 96 and s2.level == 6 and s2.area == 2 and (cs_end & 0x01) != 0 and st_f == star_f)
        rng_pass += int(ok)
        print(f"  RNG 0x{seed:04x}: star_f={st_f} exit_f={ex_f} end=L{s2.level}A{s2.area} stars={s2.stars} cs_ttc=0x{cs_end:02x} ok={ok}", flush=True)

    ok_all = (crc == 0x4EAA3D0E and cc == 0x004A and v100_ok and s2.stars == 96 and s2.level == 6 and s2.area == 2 and (cs_a & 0x01) != 0 and rng_pass == 5)
    print(f"\n>>> FINAL VERIFY: ok={ok_all} (RNG-FREE {rng_pass}/5) <<<", flush=True)
    if ok_all:
        shutil.copy2(DELIVER_LOCAL, DELIVER_TOP)
        print(f"DELIVERED:\n  {DELIVER_TOP}\n  {DELIVER_LOCAL}", flush=True)


if __name__ == "__main__":
    main()
