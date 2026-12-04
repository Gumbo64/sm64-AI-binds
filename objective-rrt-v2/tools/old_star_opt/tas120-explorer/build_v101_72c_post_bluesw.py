#!/usr/bin/env python3
"""Build a >= 70..75c POST-BLUE-SWITCH seed at y=-19 from our 100% legit FAST=1 rocket:
  1) From p15[:146966] (7c right after Box 6316 popped): sweep remaining 4 coins -> 11c!
  2) Drop onto y=4475 platform under Box 4783 (0,4783,0), smash it & sweep all 10 coins -> 21c!
  3) Longjump to (-400, 3318, 1880), smash Box 3600 & sweep all 10 coins -> 31c!
  4) Drop onto (277, -19, 1540), smash Box 300 South (520,300,1500) (+3c -> 34c) & Box 300 East (+3c -> 37c if quick)!
  5) Beam-walk to Blue Switch (-1203,-19,-170), pound it & sweep all 7 Blue Coins (+35c) -> 69..72c at y=-19!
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


def steer(s, tx, tz, btn=0, mag=127):
    diff = math.atan2(tx - s.pos[0], tz - s.pos[2]) - s.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def nearby_coins(s, y_min, y_max, max_d=1400.0):
    pool = jc.JP["gObjectPool"]
    mx, my, mz = s.pos
    out = []
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value:
            continue
        if (ctypes.c_uint32.from_address(a + 0x130).value & 0x0010) == 0:
            continue
        x = ctypes.c_float.from_address(a + 0xA0).value
        y = ctypes.c_float.from_address(a + 0xA4).value
        z = ctypes.c_float.from_address(a + 0xA8).value
        if y_min <= y <= y_max:
            d = math.hypot(x - mx, z - mz)
            if d <= max_d:
                out.append((d, x, y, z))
    out.sort()
    return out


def greedy_sweep(g, s, pads, y_min, y_max, max_frames=200, target_coins=999, stay_x=0.0, stay_z=0.0, max_r=650.0):
    last_gain = 0
    for k in range(max_frames):
        if s.coins >= target_coins:
            break
        coins = nearby_coins(s, y_min, y_max, max_d=max_r + 300)
        safe = [c for c in coins if math.hypot(c[1] - stay_x, c[3] - stay_z) <= max_r]
        if not safe:
            if k - last_gain > 22:
                break
            p = steer(s, stay_x, stay_z, 0, 50)
        else:
            d, cx, cy, cz = safe[0]
            btn = 0x8000 if (cy > s.pos[1] + 95 and (s.action & 0x800) == 0 and k % 8 == 0) else 0
            p = steer(s, cx, cz, btn, 127 if d > 80 else 80)
        cb = s.coins
        g.step_game(p)
        pads.append(p)
        if s.coins > cb:
            last_gain = k
        if s.pos[1] < y_min - 200:
            break


def box_oact(s, bx, by, bz):
    pool = jc.JP["gObjectPool"]
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value:
            continue
        if ctypes.c_uint32.from_address(a + 0x20C).value == 0x007F6E20:
            x = ctypes.c_float.from_address(a + 0xA0).value
            y = ctypes.c_float.from_address(a + 0xA4).value
            z = ctypes.c_float.from_address(a + 0xA8).value
            if abs(x - bx) < 80 and abs(y - by) < 80 and abs(z - bz) < 80:
                return ctypes.c_int32.from_address(a + 0x14C).value
    return 99


def bs_oact(s):
    pool = jc.JP["gObjectPool"]
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value:
            continue
        if ctypes.c_uint32.from_address(a + 0x20C).value == 0x007F7150:
            return ctypes.c_int32.from_address(a + 0x14C).value
    return 99


def active_blue_coins(s):
    pool = jc.JP["gObjectPool"]
    res = []
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value:
            continue
        if ctypes.c_uint32.from_address(a + 0x20C).value == 0x007F7170:
            res.append((ctypes.c_float.from_address(a + 0xA0).value, ctypes.c_float.from_address(a + 0xA8).value))
    return res


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    snap = pickle.load(open(os.path.join(OUT_DIR, "_snap_fast1.pkl"), "rb"))
    hdr_jp, p15 = jc.load_m64(os.path.join(OUT_DIR, "_v101_fast1_stage1.m64"))
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)

    # ===== STEP 1: From f=146966 (7c on Box 6316 deck), sweep remaining 4 coins -> 10..11c! =====
    pads = list(p15[:146966])
    jc.restore_mutable(jp_gen, g, snap)
    s.refresh_base()
    for p in pads[146284:]:
        g.step_game(p)
    sn = jc.dump_mutable(jp_gen, g)

    best1 = None
    for mr in (600.0, 800.0, 1000.0):
        for w0 in (0, 8, 16):
            jc.restore_mutable(jp_gen, g, sn)
            s.refresh_base()
            dp = []
            for _ in range(w0):
                p = steer(s, -850.0, -1050.0, 0, 70)
                g.step_game(p); dp.append(p)
            greedy_sweep(g, s, dp, 5850.0, 6500.0, max_frames=180, target_coins=11, stay_x=-780.0, stay_z=-1020.0, max_r=mr)
            if s.pos[1] >= 5850:
                cand = (-s.coins, len(dp), s.coins, tuple(round(v, 1) for v in s.pos), dp)
                if best1 is None or cand[:2] < best1[:2]:
                    best1 = cand
    pads += best1[4]
    print(f"STEP 1 BOX_6316 FULL SWEEP: c={best1[2]} len={len(pads)} pos={best1[3]}", flush=True)

    # ===== STEP 2: Drop onto (0, 4475, 0) under Box 4783, smash it & sweep all 10 coins -> 21c! =====
    jc.restore_mutable(jp_gen, g, snap)
    s.refresh_base()
    for p in pads[146284:]:
        g.step_game(p)
    sn1 = jc.dump_mutable(jp_gen, g)

    best2 = None
    for j0 in (0, 10, 20):
        for tx, tz in [(0.0, 0.0), (50.0, -50.0), (-50.0, 50.0)]:
            jc.restore_mutable(jp_gen, g, sn1)
            s.refresh_base()
            dp = []
            # Drop onto y=4475 platform under (0, 4783, 0)
            landed = False
            for k in range(180):
                b = 0x8000 if k in (j0, j0 + 1, j0 + 2) else 0
                d = math.hypot(s.pos[0] - tx, s.pos[2] - tz)
                if (s.action & 0x800) != 0 and 4550 <= s.pos[1] <= 5100 and d < 180:
                    b = 0x2000
                p = steer(s, tx, tz, b, 127 if d > 60 else 40)
                g.step_game(p); dp.append(p)
                if s.pos[1] < 4200:
                    break
                if (s.action & 0x800) == 0 and 4400 <= s.pos[1] <= 4600 and math.hypot(s.pos[0], s.pos[2]) < 500:
                    landed = True
                    break
            if not landed:
                continue
            # Walk directly under (0, 4783, 0) and jump to smash it!
            for k in range(45):
                d = math.hypot(s.pos[0], s.pos[2])
                b = 0x8000 if (d < 130 and k % 14 < 10) else 0
                p = steer(s, 0.0, 0.0, b, 100 if d > 35 else 30)
                g.step_game(p); dp.append(p)
                if box_oact(s, 0.0, 4783.0, 0.0) >= 3:
                    break
            if box_oact(s, 0.0, 4783.0, 0.0) < 3:
                continue
            # Land & greedy sweep all 10 coins on y=4475!
            for _ in range(25):
                p = steer(s, 0.0, 0.0, 0, 50)
                g.step_game(p); dp.append(p)
                if (s.action & 0x800) == 0 and s.pos[1] >= 4400:
                    break
            greedy_sweep(g, s, dp, 4350.0, 4950.0, max_frames=210, target_coins=best1[2] + 10, stay_x=0.0, stay_z=0.0, max_r=620.0)
            if s.pos[1] >= 4400:
                cand = (-s.coins, len(dp), s.coins, tuple(round(v, 1) for v in s.pos), dp)
                if best2 is None or cand[:2] < best2[:2]:
                    best2 = cand
    assert best2 is not None, "Failed Step 2 (Box 4783)!"
    pads += best2[4]
    print(f"STEP 2 BOX_4783 FULL SWEEP: c={best2[2]} len={len(pads)} pos={best2[3]}", flush=True)

    # ===== STEP 3: Reposition to (-230, 4475, -350), longjump -> (-482, 3318, 1924) -> smash Box 3600 -> +10c! =====
    jc.restore_mutable(jp_gen, g, snap)
    s.refresh_base()
    for p in pads[146284:]:
        g.step_game(p)
    # Walk back to (-230, 4475, -350) runway on the flat y=4475 deck so longjump clears the gap cleanly!
    for _ in range(55):
        d = math.hypot(s.pos[0] + 230.0, s.pos[2] + 350.0)
        if d < 70.0:
            break
        p = steer(s, -230.0, -350.0, 0, 127)
        g.step_game(p); pads.append(p)
    sn2 = jc.dump_mutable(jp_gen, g)

    best3 = None
    for wait_f in range(10, 38, 3):
        for ax in (-550.0, -450.0, -400.0, -300.0):
            jc.restore_mutable(jp_gen, g, sn2)
            s.refresh_base()
            dp = []
            # Longjump south toward (-400, 1880)
            on_ledge = False
            for k in range(180):
                b = 0
                if k == wait_f: b = 0x2000
                elif k in (wait_f + 1, wait_f + 2): b = 0xA000
                elif k > wait_f + 20 and (s.action & 0x800) != 0 and 3500 <= s.pos[1] <= 4100 and math.hypot(s.pos[0] + 400, s.pos[2] - 1880) < 280:
                    b = 0x2000
                p = steer(s, ax, 1880.0, b, 127)
                g.step_game(p); dp.append(p)
                if s.pos[1] < 3200:
                    break
                if (s.action & 0x800) == 0 and 3250 <= s.pos[1] <= 3450 and math.hypot(s.pos[0] + 400, s.pos[2] - 1880) < 420:
                    on_ledge = True
                    break
                # If landed on y=4475 intermediate south ledge (z > 1200), walk off toward (-400, 1880)!
                if (s.action & 0x800) == 0 and s.pos[1] >= 4400 and s.pos[2] > 1200 and k > wait_f + 15:
                    for _ in range(70):
                        d_xz = math.hypot(s.pos[0] + 400, s.pos[2] - 1880)
                        bb = 0x2000 if ((s.action & 0x800) != 0 and 3500 <= s.pos[1] <= 4000 and d_xz < 250) else 0
                        pp = steer(s, -400.0, 1880.0, bb, 127 if d_xz > 60 else 40)
                        g.step_game(pp); dp.append(pp)
                        if s.pos[1] < 3200:
                            break
                        if (s.action & 0x800) == 0 and 3250 <= s.pos[1] <= 3450 and d_xz < 420:
                            on_ledge = True
                            break
                    break
            if not on_ledge:
                continue
            # Smash Box 3600!
            for k in range(35):
                d = math.hypot(s.pos[0] + 400.0, s.pos[2] - 1880.0)
                b = 0x8000 if (d < 150 and k % 12 < 8) else 0
                p = steer(s, -400.0, 1880.0, b, 100 if d > 35 else 30)
                g.step_game(p); dp.append(p)
                if box_oact(s, -400.0, 3600.0, 1880.0) >= 3:
                    break
            if box_oact(s, -400.0, 3600.0, 1880.0) < 3:
                continue
            for _ in range(25):
                p = steer(s, -400.0, 1880.0, 0, 50)
                g.step_game(p); dp.append(p)
                if (s.action & 0x800) == 0 and s.pos[1] >= 3250:
                    break
            greedy_sweep(g, s, dp, 3200.0, 3850.0, max_frames=200, target_coins=best2[2] + 10, stay_x=-400.0, stay_z=1880.0, max_r=550.0)
            if s.pos[1] >= 3250:
                cand = (-s.coins, len(dp), s.coins, tuple(round(v, 1) for v in s.pos), dp)
                if best3 is None or cand[:2] < best3[:2]:
                    best3 = cand
    assert best3 is not None, "Failed Step 3 (Box 3600)!"
    pads += best3[4]
    print(f"STEP 3 BOX_3600 FULL SWEEP: c={best3[2]} len={len(pads)} pos={best3[3]}", flush=True)
    jc.save_m64(os.path.join(OUT_DIR, "_v101_31c_post_box3600.m64"), hdr_jp, pads)

    # ===== STEP 4: Drop from Box 3600 deck -> (277, -19, 1540) -> smash Box 300 South (+3c!) -> Blue Switch -> 7 Blue Coins (+35c) -> ~69..72c! =====
    jc.restore_mutable(jp_gen, g, snap)
    s.refresh_base()
    for p in pads[146284:]:
        g.step_game(p)
    sn3 = jc.dump_mutable(jp_gen, g)

    # 4a: Drop onto y=-19 south deck near Box 300 South (520, 300, 1500)
    best4a = None
    for wf in range(4, 34, 4):
        for tx, tz in [(520.0, 1500.0), (400.0, 1550.0), (650.0, 1450.0)]:
            jc.restore_mutable(jp_gen, g, sn3)
            s.refresh_base()
            dp = []
            for k in range(210):
                b = 0
                if k == wf: b = 0x2000
                elif k in (wf + 1, wf + 2): b = 0xA000
                d = math.hypot(s.pos[0] - tx, s.pos[2] - tz)
                if (s.action & 0x800) != 0 and -50 <= s.pos[1] <= 800 and d < 250:
                    b = 0x2000
                p = steer(s, tx, tz, b, 127 if d > 60 else 50)
                g.step_game(p); dp.append(p)
                if s.pos[1] < -200:
                    break
                if (s.action & 0x800) == 0 and -60 <= s.pos[1] <= 400 and math.hypot(s.pos[0] - 520.0, s.pos[2] - 1500.0) < 600:
                    cand = (math.hypot(s.pos[0] - 520.0, s.pos[2] - 1500.0), len(dp), tuple(round(v, 1) for v in s.pos), dp)
                    if best4a is None or cand[0] < best4a[0]:
                        best4a = cand
                    break
    assert best4a is not None, "Failed Step 4a (drop to y=-19)!"
    pads += best4a[3]
    print(f"STEP 4a LANDED y=-19 SOUTH: d={best4a[0]:.1f} len={len(pads)} pos={best4a[2]}", flush=True)

    # 4a2: Grab Box 300 South (520, 300, 1500) (+3c!) right above Mario via backflip!
    jc.restore_mutable(jp_gen, g, snap)
    s.refresh_base()
    for p in pads[146284:]:
        g.step_game(p)
    sn4a0 = jc.dump_mutable(jp_gen, g)
    best_b300 = None
    for walk_f in range(0, 35, 5):
        jc.restore_mutable(jp_gen, g, sn4a0)
        s.refresh_base()
        dp = []
        for k in range(55):
            if k < walk_f: p = steer(s, 520.0, 1500.0, 0, 100)
            elif k < walk_f + 4: p = GamePad(0x2000, 0, 0)
            elif k < walk_f + 22: p = steer(s, 520.0, 1500.0, 0xA000, 80)
            else: p = steer(s, 520.0, 1500.0, 0, 70)
            g.step_game(p); dp.append(p)
            if box_oact(s, 520.0, 300.0, 1500.0) >= 3:
                break
        if box_oact(s, 520.0, 300.0, 1500.0) >= 3:
            greedy_sweep(g, s, dp, -80.0, 450.0, max_frames=120, target_coins=best3[2] + 3, stay_x=520.0, stay_z=1500.0, max_r=500.0)
            if s.pos[1] >= -80 and s.coins > best3[2]:
                cand = (-s.coins, len(dp), s.coins, tuple(round(v, 1) for v in s.pos), dp)
                if best_b300 is None or cand[:2] < best_b300[:2]:
                    best_b300 = cand
    if best_b300 is not None:
        pads += best_b300[4]
        print(f"STEP 4a2 BOX_300_SOUTH: c={best_b300[2]} len={len(pads)} pos={best_b300[3]}", flush=True)
    else:
        print("STEP 4a2 BOX_300_SOUTH: skipped (still plenty of coins!)", flush=True)

    # 4b: Walk/jump to Blue Switch (-1203, -19, -170) and POUND IT!
    jc.restore_mutable(jp_gen, g, snap)
    s.refresh_base()
    for p in pads[146284:]:
        g.step_game(p)
    sn4a = jc.dump_mutable(jp_gen, g)

    # First beam to approach (-1203, -19, -170) and pound it directly!
    beam = [(9999.0, sn4a, [], s.coins, tuple(round(v, 1) for v in s.pos))]
    pressed = None
    for step in range(42):
        nxt = {}
        for _, sn_b, ps_b, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b)
            s.refresh_base()
            ang_bs = math.atan2(-1203.0 - s.pos[0], -170.0 - s.pos[2])
            d_bs0 = math.hypot(s.pos[0] + 1203.0, s.pos[2] + 170.0)
            if d_bs0 < 450:
                angs = [ang_bs, ang_bs + 0.4, ang_bs - 0.4, ang_bs + math.pi]
                btns = [(0, 127), (0, 60), (0x8000, 127), (0x2000, 0)]
                clen = 6
            else:
                angs = [math.radians(a) for a in range(0, 360, 45)]
                btns = [(0, 127), (0x8000, 127), (0xA000, 127), (0x4000, 127)]
                clen = 10
            for rad in angs:
                for btn0, mag in btns:
                    jc.restore_mutable(jp_gen, g, sn_b)
                    s.refresh_base()
                    if btn0 == 0x2000 and (s.action & 0x800) == 0:
                        continue
                    chunk = []
                    ok = True
                    for j in range(clen):
                        ax = s.pos[0] + 1000 * math.sin(rad)
                        az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000:
                            b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        else:
                            b = btn0 if j < 2 else 0
                        p = steer(s, ax, az, b, mag) if mag > 0 else GamePad(b, 0, 0)
                        g.step_game(p); chunk.append(p)
                        if s.pos[1] < -350 or s.level != 14:
                            ok = False; break
                        if bs_oact(s) >= 1:
                            pressed = (len(ps_b) + len(chunk), s.coins, tuple(round(v, 1) for v in s.pos), ps_b + chunk)
                            break
                    if pressed: break
                    if not ok: continue
                    d_bs = math.hypot(s.pos[0] + 1203.0, s.pos[2] + 170.0)
                    sc = d_bs - s.coins * 15.0 + (abs(s.pos[1] - 40.0) * 0.25 if d_bs < 500 else 0.0)
                    gxy = 120 if d_bs < 450 else 200
                    key = (int(s.pos[0] // gxy), int(s.pos[1] // 150), int(s.pos[2] // gxy), int(s.action == 0x8008A9))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, tuple(round(v, 1) for v in s.pos))
                if pressed: break
            if pressed: break
        if pressed: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:40]
        if step % 8 == 0 and beam:
            print(f"  4b step={step:2d} best={beam[0][0]:.0f} c={beam[0][3]} pos={beam[0][4]}", flush=True)
    assert pressed is not None, "Failed Step 4b (pound Blue Switch)!"
    pads += pressed[3]
    print(f"STEP 4b POUNDED BLUE SWITCH!! c={pressed[1]} (+{pressed[0]}f, len={len(pads)}) pos={pressed[2]}", flush=True)

    # 4c: Sweep all 7 Blue Coins (+35c)!
    jc.restore_mutable(jp_gen, g, snap)
    s.refresh_base()
    for p in pads[146284:]:
        g.step_game(p)
    sn4b = jc.dump_mutable(jp_gen, g)
    c_pre_bs = s.coins
    goal_bs = c_pre_bs + 35

    beam = [(0.0, sn4b, [], s.coins, tuple(round(v, 1) for v in s.pos))]
    done_bs = None
    for step in range(34):
        nxt = {}
        for _, sn_b, ps_b, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b)
            s.refresh_base()
            bcs = active_blue_coins(s)
            bcs.sort(key=lambda c: math.hypot(c[0] - s.pos[0], c[1] - s.pos[2]))
            angs = [math.atan2(bx - s.pos[0], bz - s.pos[2]) for bx, bz in bcs[:2]]
            if s.pos[2] > -1200:
                angs.append(math.atan2(-850.0 - s.pos[0], -1200.0 - s.pos[2]))
                angs.append(math.atan2(-450.0 - s.pos[0], -1400.0 - s.pos[2]))
            for deg in range(0, 360, 90):
                angs.append(math.radians(deg))
            for rad in angs:
                for btn0 in (0, 0x8000, 0xA000, 0x4000):
                    jc.restore_mutable(jp_gen, g, sn_b)
                    s.refresh_base()
                    chunk = []
                    ok = True
                    for j in range(8):
                        ax = s.pos[0] + 1000 * math.sin(rad)
                        az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000:
                            b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        else:
                            b = btn0 if j < 2 else 0
                        p = steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.pos[1] < -200 or s.level != 14:
                            ok = False; break
                        if s.coins >= goal_bs:
                            done_bs = (s.coins, ps_b + chunk, tuple(round(v, 1) for v in s.pos))
                            break
                    if done_bs: break
                    if not ok: continue
                    rem = active_blue_coins(s)
                    md = min((math.hypot(c[0] - s.pos[0], c[1] - s.pos[2]) for c in rem), default=0.0)
                    sc = -s.coins * 600.0 + md
                    key = (s.coins, int(s.pos[0] // 180), int(s.pos[2] // 180))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, tuple(round(v, 1) for v in s.pos))
                if done_bs: break
            if done_bs: break
        if done_bs: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:36]
    assert done_bs is not None, f"Failed Step 4c (best={beam[0][3] if beam else None})"
    pads += done_bs[1]
    out = os.path.join(OUT_DIR, "_v101_66c_plus_post_bluesw.m64")
    jc.save_m64(out, hdr_jp, pads)
    print(f"\n>>> BOOOOOOOM!! SAVED {out}: len={len(pads)} coins={done_bs[0]} pos={done_bs[2]} (dt={time.time()-t0:.1f}s) <<<", flush=True)


if __name__ == "__main__":
    main()
