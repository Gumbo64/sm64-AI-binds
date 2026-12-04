#!/usr/bin/env python3
"""2-stage 100% legit, 100% RNG-free FAST=1 TTC Pendulum Rocket -> V103 TTC:S1 + L6A2 exit!
Stage 1: Rocket launch (f=146499 vy0=+132.38 u/f) -> wallkick-bounce chain -> land near S1 Cage entrance or roof.
Stage 2: Closed-loop steer_pad + micro-beam through exact S1 Cage corridor (-1102,-1453,-750)->(-1533.6,-1338.8,-1058.0)!
Stage 3: Star dance -> L6A2 exit -> Frame-0 JP WASM verify + 5/5 RNG-free invariance -> deliver!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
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


def steer_pad(s, tx, tz, btn=0):
    mx, _, mz = s.pos
    dx, dz = tx - mx, tz - mz
    target_yaw = math.atan2(dx, dz)
    cam_rad = s.lakitu_yaw * (math.pi / 32768.0)
    diff = target_yaw - cam_rad
    sx = int(round(127 * math.sin(diff)))
    sy = int(round(-127 * math.cos(diff)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))


def try_finish_corridor(jp_gen, g, s, sn, ps):
    """From a state near S1 Cage entrance or roof, steer straight into S1 star!"""
    # Try multiple waypoint scripts (drop from roof OR walk on y=-1453 floor OR jump across gap)
    scripts = [
        # Script A: walk/drop onto (-1102, -1453, -750), then straight through cage corridor -> jump at star!
        [(-1102.0, -750.0, 90.0), (-1230.0, -750.0, 90.0), (-1355.0, -935.0, 90.0), (-1505.0, -1075.0, 75.0), (S1_X, S1_Z, 30.0)],
        # Script B: walk east off roof to (-1050, -750) then drop into corridor
        [(-1040.0, -740.0, 90.0), (-1180.0, -730.0, 90.0), (-1355.0, -935.0, 90.0), (-1505.0, -1075.0, 75.0), (S1_X, S1_Z, 30.0)],
        # Script C: jump into corridor from south (-1150, -680) -> (-1355, -935) -> star
        [(-1150.0, -680.0, 90.0), (-1250.0, -780.0, 90.0), (-1380.0, -960.0, 90.0), (-1510.0, -1080.0, 75.0), (S1_X, S1_Z, 30.0)],
    ]
    for si, wps in enumerate(scripts):
        for jump_en in (False, True):
            jc.restore_mutable(jp_gen, g, sn)
            s.refresh_base()
            out = list(ps)
            wp_i = 0
            prev_a = False
            for step in range(180):
                if s.stars >= 96:
                    return out
                if s.pos[1] < -1700.0:
                    break
                tx, tz, tol = wps[wp_i]
                d_xz = math.hypot(tx - s.pos[0], tz - s.pos[2])
                if d_xz < tol and wp_i < len(wps) - 1:
                    # Only advance past drop waypoint once at cage floor height (y < -1300)!
                    if wp_i > 0 or s.pos[1] < -1250.0:
                        wp_i += 1
                        tx, tz, tol = wps[wp_i]
                        d_xz = math.hypot(tx - s.pos[0], tz - s.pos[2])
                btn = 0
                d_star_xz = math.hypot(S1_X - s.pos[0], S1_Z - s.pos[2])
                if d_star_xz < 130.0 and s.pos[1] < -1380.0 and (s.action & 0x800) == 0:
                    btn = 0x8000 if not prev_a else 0
                elif jump_en and wp_i == 0 and (s.action & 0x800) == 0 and step % 16 == 4:
                    btn = 0x8000 if not prev_a else 0
                elif (s.action & 0x800) != 0 and prev_a and s.vel[1] > 10.0:
                    btn = 0x8000
                p = steer_pad(s, tx, tz, btn)
                g.step_game(p)
                out.append(p)
                prev_a = (btn & 0x8000) != 0
                if s.stars >= 96:
                    return out
    return None


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, seed_f1 = jc.load_m64(os.path.join(OUT_DIR, "_seed_fast1.m64"))
    snap_f1 = pickle.load(open(os.path.join(OUT_DIR, "_snap_fast1.pkl"), "rb"))
    res = pickle.load(open(os.path.join(OUT_DIR, "_fast1_rocket_legit.pkl"), "rb"))
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    g_try = jp_gen.create_game()
    s_try = jc.FastState(g_try, jc.JP)

    launch_rel = 215
    base_pads = list(res["pads_full"][:launch_rel])
    jc.restore_mutable(jp_gen, g, snap_f1)
    s.refresh_base()
    for p in base_pads:
        g.step_game(p)
    sn_launch = jc.dump_mutable(jp_gen, g)

    sticks = [
        (0, 0),
        (127, 0), (-127, 0), (0, 127), (0, -127),
        (90, 90), (-90, 90), (90, -90), (-90, -90),
    ]

    beam = [(0.0, sn_launch, list(base_pads), True)]
    star_pads = None
    tested_land = set()

    for step in range(200):
        best_by_key = {}
        for _, sn, ps, prev_a in beam:
            jc.restore_mutable(jp_gen, g, sn)
            s.refresh_base()
            x0, y0, z0 = s.pos
            act0 = s.action

            # Whenever Mario is grounded (or diving/landing) near the cage roof or entrance corridor, try instant steer_pad finish!
            if -1550.0 <= y0 <= -900.0 and x0 < -900.0 and z0 < -400.0:
                lkey = (int(x0 // 80), int(y0 // 80), int(z0 // 80))
                if lkey not in tested_land:
                    tested_land.add(lkey)
                    got = try_finish_corridor(jp_gen, g_try, s_try, sn, ps)
                    if got is not None:
                        print(f"\n*** BOOOOOOM!! STEER-FINISHED V103 TTC:S1 from step={step} @({x0:.0f},{y0:.0f},{z0:.0f}) -> star at rel={len(got)} ({time.time()-t0:.1f}s)!! ***", flush=True)
                        star_pads = got
                        break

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
                    for sx, sy in [(-127, 0), (0, -127), (-90, -90), (90, -90)]:
                        cand_pads.append((GamePad(0x4000, sx, sy), False))
            else:
                for sx, sy in sticks:
                    if s.vel[1] > 10.0:
                        cand_pads.append((GamePad(0x8000, sx, sy), True))
                    cand_pads.append((GamePad(0, sx, sy), False))
                if y0 > -1900.0:
                    cand_pads.append((GamePad(0x2000, 0, 0), False))
                    for sx, sy in [(0, 0), (-127, 0), (0, -127), (-90, -90), (90, -90)]:
                        cand_pads.append((GamePad(0x4000, sx, sy), False))

            for p, pa_next in cand_pads:
                jc.restore_mutable(jp_gen, g, sn)
                s.refresh_base()
                g.step_game(p)
                if s.stars >= 96:
                    print(f"\n*** BOOOOOOM!! DIRECT ROCKET GRAB V103 TTC:S1 at rel={len(ps)+1} ({time.time()-t0:.1f}s)!! ***", flush=True)
                    star_pads = ps + [p]
                    break
                x, y, z = s.pos
                if y < -4500.0 or s.action in (0x00020338, 0x00020339):
                    continue
                d_s1 = math.dist((x, y, z), (S1_X, S1_Y, S1_Z))
                fv = abs(s.fvel)
                y_proj = y + max(0.0, s.vel[1]) * 4.0
                if y < -2000.0:
                    score = max(0.0, -1250.0 - y_proj) * 1.5 + d_s1 * 0.15 - min(fv, 320.0) * 3.5
                else:
                    score = d_s1 * 1.5 + max(0.0, -1350.0 - y) * 1.2
                if fv < 40.0 and y < -2000.0:
                    score += 1200.0
                ag = 1 if s.action == 0x8A7 else (2 if (s.action & 0x800) == 0 else 0)
                key = (int(x // 120), int(y // 120), int(z // 120), int(s.vel[1] // 22), int((s.yaw + 32768) // 2048), ag, int(pa_next))
                prev = best_by_key.get(key)
                if prev is None or score < prev[0]:
                    best_by_key[key] = (score, jc.dump_mutable(jp_gen, g), ps + [p], pa_next, x, y, z, s.fvel, s.yaw, s.action)
            if star_pads is not None:
                break
        if star_pads is not None:
            break
        nxt = sorted(best_by_key.values(), key=lambda t: t[0])
        if not nxt:
            break
        if (step + 1) % 10 == 0:
            best_y_b = max(t[5] for t in nxt)
            best_d_t = min(nxt, key=lambda t: math.dist((t[4], t[5], t[6]), (S1_X, S1_Y, S1_Z)))
            best_d_b = math.dist((best_d_t[4], best_d_t[5], best_d_t[6]), (S1_X, S1_Y, S1_Z))
            print(f"  step={step+1:3d}: n={len(nxt):4d} best_y={best_y_b:7.1f} best_d_s1={best_d_b:6.1f} @({best_d_t[4]:.0f},{best_d_t[5]:.0f},{best_d_t[6]:.0f}) tested={len(tested_land)}", flush=True)
        picked = list(nxt[:40])
        picked_ids = {id(t) for t in picked}
        for t in sorted(nxt, key=lambda t: math.dist((t[4], t[5], t[6]), (S1_X, S1_Y, S1_Z))):
            if len(picked) >= 76: break
            if id(t) not in picked_ids:
                picked.append(t); picked_ids.add(id(t))
        for t in sorted(nxt, key=lambda t: (0 if (not (-8700 <= t[8] <= -7700) and not (23900 <= t[8] <= 25300)) else 1, math.dist((t[4], t[5], t[6]), (S1_X, S1_Y, S1_Z)))):
            if len(picked) >= 96: break
            if id(t) not in picked_ids:
                picked.append(t); picked_ids.add(id(t))
        for t in sorted(nxt, key=lambda t: -t[5] if abs(t[7]) > 120 else 99999):
            if len(picked) >= 112: break
            if id(t) not in picked_ids:
                picked.append(t); picked_ids.add(id(t))
        beam = [(t[0], t[1], t[2], t[3]) for t in picked]

    if star_pads is None:
        print("Did not finish S1!")
        return

    # Complete star dance + save menu -> clean L6A2 exit!
    jc.restore_mutable(jp_gen, g, snap_f1)
    s.refresh_base()
    for p in star_pads:
        g.step_game(p)
    full_rel = list(star_pads)
    for _ in range(320):
        p = jc.save_menu_mash_pad(s, full_rel[-1].button) if s.in_save_menu() else GamePad(0, 0, 0)
        g.step_game(p)
        full_rel.append(p)
        if s.level == 6 and s.area == 2 and s.stars >= 96 and not s.in_save_menu():
            for _ in range(5):
                g.step_game(GamePad(0, 0, 0))
                full_rel.append(GamePad(0, 0, 0))
            break
    print(f"Reached L{s.level}A{s.area} stars={s.stars} cs_ttc={hex(s.course_stars[13])} total_rel={len(full_rel)}", flush=True)

    full_pads = list(seed_f1) + full_rel
    jc.save_m64(DELIVER_LOCAL, hdr_jp, full_pads)

    # FULL Frame-0 continuous JP WASM verification + 5/5 RNG-free invariance test!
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
