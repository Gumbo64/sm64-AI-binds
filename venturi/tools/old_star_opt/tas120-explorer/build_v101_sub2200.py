#!/usr/bin/env python3
"""Build an ultra-tight <=2,200f 4-box FAST=1 V101 TTC:100c+S6 seed directly from
_fast1_direct_box6316.m64 (len=146806, visit=856f, 20/20 RNG-free landing on BOX 6316 deck!):
  1) BOX 6316 (10c!)
  2) BOX 4783 (20c!)
  3) BOX 5600 (30c!)
  4) BOX 3600 (39..40c! -> guarantees 74..75c after Blue Switch so ZERO Bob-omb needed!)
  5) South-wall wallkick -> direct air-drop GP onto BLUE SWITCH (-1203,-19,-170)
  6) All 7 Blue Coins (+35c -> 74..75c!)
  7) Direct air-drop onto East Red Coin (1780,-3300,1000)
  8) STRICT ORDERED 7-Red-Coin sweep -> BOX -4920 (+10c -> 98..99c, 1 RC left!)
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket")
START_M64 = os.path.join(OUT_DIR, "_fast1_direct_box6316.m64")


def steer(s, tx, tz, btn=0, mag=127):
    diff = math.atan2(tx - s.pos[0], tz - s.pos[2]) - s.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def box_oact(s, bx, by, bz):
    pool = jc.JP["gObjectPool"]
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value: continue
        if ctypes.c_uint32.from_address(a + 0x20C).value == 0x007F6E20:
            if abs(ctypes.c_float.from_address(a + 0xA0).value - bx) < 80 and abs(ctypes.c_float.from_address(a + 0xA4).value - by) < 80 and abs(ctypes.c_float.from_address(a + 0xA8).value - bz) < 80:
                return ctypes.c_int32.from_address(a + 0x14C).value
    return 99


def bs_oact(s):
    pool = jc.JP["gObjectPool"]
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value: continue
        if ctypes.c_uint32.from_address(a + 0x20C).value == 0x007F7150:
            return ctypes.c_int32.from_address(a + 0x14C).value
    return 99


def active_blue_coins(s):
    pool = jc.JP["gObjectPool"]
    res = []
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value: continue
        if ctypes.c_uint32.from_address(a + 0x20C).value == 0x007F7170:
            res.append((ctypes.c_float.from_address(a + 0xA0).value, ctypes.c_float.from_address(a + 0xA8).value))
    return res


def active_reds(s):
    pool = jc.JP["gObjectPool"]
    out = []
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value: continue
        if ctypes.c_uint32.from_address(a + 0x20C).value == 0x007F8A90:
            out.append((ctypes.c_float.from_address(a + 0xA0).value, ctypes.c_float.from_address(a + 0xA4).value, ctypes.c_float.from_address(a + 0xA8).value))
    return out


def nearby_coins(s, y_min, y_max, max_d=1400.0):
    pool = jc.JP["gObjectPool"]
    mx, my, mz = s.pos
    out = []
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value: continue
        if (ctypes.c_uint32.from_address(a + 0x130).value & 0x0010) == 0: continue
        if ctypes.c_uint32.from_address(a + 0x20C).value == 0x007F8A90: continue
        x = ctypes.c_float.from_address(a + 0xA0).value
        y = ctypes.c_float.from_address(a + 0xA4).value
        z = ctypes.c_float.from_address(a + 0xA8).value
        if y_min <= y <= y_max:
            d = math.hypot(x - mx, z - mz)
            if d <= max_d:
                out.append((d, x, y, z))
    out.sort()
    return out


def beam_box(jp_gen, g, s, sn0, bx, by, bz, want_gain, min_y, max_y, steps=30, clen=7, width=38, wp=None):
    jc.restore_mutable(jp_gen, g, sn0); s.refresh_base()
    c0 = s.coins
    goal_c = c0 + want_gain
    beam = [(9999.0, sn0, [], c0, tuple(round(v, 1) for v in s.pos))]
    done = None
    best_any = None
    for step in range(steps):
        nxt = {}
        for _, sn_b, ps_b, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            br = (box_oact(s, bx, by, bz) >= 3)
            angs = []
            if br:
                cs = nearby_coins(s, min_y - 100, max_y + 300, 1200.0)
                for _, cx, cy, cz in cs[:2]:
                    angs.append(math.atan2(cx - s.pos[0], cz - s.pos[2]))
            else:
                tx, tz = wp if (wp is not None and math.hypot(s.pos[0] - bx, s.pos[2] - bz) > 1300) else (bx, bz)
                angs.append(math.atan2(tx - s.pos[0], tz - s.pos[2]))
                angs.append(math.atan2(bx - s.pos[0], bz - s.pos[2]))
            for deg in range(0, 360, 60): angs.append(math.radians(deg))
            for rad in angs:
                btns = [0, 0x8000, 0xA000, 0x4000]
                if not br and math.hypot(s.pos[0] - bx, s.pos[2] - bz) < 420.0:
                    btns.append(0x2000)
                for btn0 in btns:
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    chunk = []; ok = True
                    for j in range(clen):
                        ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000:
                            b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                            p = steer(s, ax, az, b, 127)
                        elif btn0 == 0x2000:
                            if (s.action & 0x800) != 0 and s.pos[1] > by + 40.0:
                                p = GamePad(0x2000 if j < 2 else 0, 0, 0)
                            else:
                                # Backflip straight up under floating box!
                                b = 0x2000 if j == 0 else (0xA000 if j in (1, 2, 3, 4) else 0)
                                p = GamePad(b, 0, 0) if j < 2 else steer(s, bx, bz, b, 90)
                        elif btn0 == 0x8000:
                            b = 0x8000 if j < 5 else 0
                            p = steer(s, ax, az, b, 127)
                        else:
                            b = btn0 if j < 3 else 0
                            p = steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.pos[1] < min_y or s.level != 14: ok = False; break
                        if s.coins >= goal_c and s.pos[1] >= min_y:
                            done = (s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                            break
                    if done: break
                    if not ok: continue
                    br2 = (box_oact(s, bx, by, bz) >= 3)
                    if br2:
                        cs2 = nearby_coins(s, min_y - 100, max_y + 300, 1400.0)
                        md = cs2[0][0] if cs2 else 0.0
                        sc = -(s.coins - c0) * 1000.0 - 600.0 + md
                    else:
                        sc = -(s.coins - c0) * 1000.0 + math.hypot(s.pos[0] - bx, s.pos[2] - bz) + max(0.0, (by - 400.0) - s.pos[1]) * 1.4 + max(0.0, s.pos[1] - (by + 150.0)) * 0.45
                    if best_any is None or s.coins > best_any[0]:
                        best_any = (s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                    key = (s.coins, int(br2), int(s.pos[0] // 220), int(s.pos[1] // 220), int(s.pos[2] // 220))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, tuple(round(v, 1) for v in s.pos))
                if done: break
            if done: break
        if done: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:width]
    return done if done else best_any


def beam_point(jp_gen, g, s, sn0, tx, ty, tz, tol_xy=140.0, tol_y=150.0, min_y=-5350.0, steps=22, clen=6, width=36, want_coin_gain=0):
    jc.restore_mutable(jp_gen, g, sn0); s.refresh_base()
    c0 = s.coins
    beam = [(9999.0, sn0, [], c0, tuple(round(v, 1) for v in s.pos))]
    done = None
    best = None
    for step in range(steps):
        nxt = {}
        for _, sn_b, ps_b, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            ang0 = math.atan2(tx - s.pos[0], tz - s.pos[2])
            angs = [ang0, ang0 + 0.45, ang0 - 0.45, ang0 + 1.0, ang0 - 1.0, ang0 + math.pi]
            for rad in angs:
                for btn0 in (0, 0x8000, 0xA000, 0x4000):
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    chunk = []; ok = True
                    for j in range(clen):
                        ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        elif btn0 == 0x8000: b = 0x8000 if j < 5 else 0
                        else: b = btn0 if j < 3 else 0
                        p = steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.pos[1] < min_y or s.level != 14 or s.action in (0x20338, 0x20339):
                            ok = False; break
                        if want_coin_gain > 0 and s.coins >= c0 + want_coin_gain:
                            done = (s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                            break
                        if want_coin_gain == 0 and math.hypot(s.pos[0] - tx, s.pos[2] - tz) < tol_xy and abs(s.pos[1] - ty) < tol_y:
                            done = (s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                            break
                    if done: break
                    if not ok: continue
                    d3 = math.sqrt((s.pos[0] - tx) ** 2 + ((s.pos[1] - ty) * 1.2) ** 2 + (s.pos[2] - tz) ** 2)
                    sc = d3 - (s.coins - c0) * 600.0
                    if best is None or sc < best[0]:
                        best = (sc, s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                    key = (s.coins, int(s.pos[0] // 160), int(s.pos[1] // 160), int(s.pos[2] // 160))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, tuple(round(v, 1) for v in s.pos))
                if done: break
            if done: break
        if done: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:width]
    if done: return done
    return best[1:] if best else None


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, pads = jc.load_m64(START_M64)
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in pads: g.step_game(p)
    sn = jc.dump_mutable(jp_gen, g)
    print(f"Start @ len={len(pads)} (visit={len(pads)-145950}f): c={s.coins} pos={tuple(round(v,1) for v in s.pos)}", flush=True)

    # 1) BOX 6316 (0 -> 10c!)
    r1 = beam_box(jp_gen, g, s, sn, -780.0, 6316.0, -1020.0, 10, 5900.0, 6600.0, steps=22, clen=6, width=36)
    assert r1 and r1[0] >= 9, f"BOX 6316 failed: {r1[0] if r1 else None}"
    pads += r1[1]; sn = r1[2]
    print(f"1) BOX 6316: c={r1[0]:2d} (+{len(r1[1]):3d}f, visit={len(pads)-145950:4d}f) pos={r1[3]}", flush=True)

    # 2) BOX 4783 (10 -> 20c!)
    r2 = beam_box(jp_gen, g, s, sn, 0.0, 4783.0, 0.0, 10, 4400.0, 6400.0, steps=26, clen=7, width=38)
    assert r2 and r2[0] >= r1[0] + 9, f"BOX 4783 failed: {r2[0] if r2 else None}"
    pads += r2[1]; sn = r2[2]
    print(f"2) BOX 4783: c={r2[0]:2d} (+{len(r2[1]):3d}f, visit={len(pads)-145950:4d}f) pos={r2[3]}", flush=True)

    # 3) BOX 5600 (20 -> 30c!)
    r3 = beam_box(jp_gen, g, s, sn, 2350.0, 5600.0, 2350.0, 10, 4300.0, 6200.0, steps=34, clen=7, width=40, wp=(1160.0, 1050.0))
    assert r3 and r3[0] >= r2[0] + 9, f"BOX 5600 failed: {r3[0] if r3 else None}"
    pads += r3[1]; sn = r3[2]
    print(f"3) BOX 5600: c={r3[0]:2d} (+{len(r3[1]):3d}f, visit={len(pads)-145950:4d}f) pos={r3[3]}", flush=True)

    # 4) BOX 3600 (30 -> 39..40c!)
    r4 = beam_box(jp_gen, g, s, sn, -400.0, 3600.0, 1880.0, 10, 3200.0, 6000.0, steps=32, clen=7, width=40)
    assert r4 and r4[0] >= 38, f"BOX 3600 failed: {r4[0] if r4 else None}"
    pads += r4[1]; sn = r4[2]
    print(f"4) BOX 3600: c={r4[0]:2d} (+{len(r4[1]):3d}f, visit={len(pads)-145950:4d}f) pos={r4[3]}", flush=True)
    jc.save_m64(os.path.join(OUT_DIR, "_v101_tight_39c_box3600.m64"), hdr_jp, pads)

    # 5a) South-wall wallkick escape from Box 3600 alcove!
    escaped = None
    for wf in range(2, 24, 2):
        jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
        dp = []
        for _ in range(18):
            if (s.action & 0x800) == 0: break
            p = steer(s, -390.0, 1850.0, 0, 100); g.step_game(p); dp.append(p)
        wk = False
        for k in range(55):
            if s.action == 0x8A7: wk = True; p = steer(s, -1203.0, -170.0, 0x8000, 127)
            elif wk: p = steer(s, -1203.0, -170.0, 0x8000 if s.vel[1] > 0 else 0, 127)
            elif k < wf: p = steer(s, -390.0, 2050.0, 0, 127)
            else: p = steer(s, -390.0, 2050.0, 0x8000 if k in (wf, wf+1, wf+2, wf+3, wf+4) else 0, 127)
            g.step_game(p); dp.append(p)
            if s.pos[2] < 1600.0:
                escaped = (dp, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                break
        if escaped: break
    assert escaped is not None, "Escape failed!"
    pads += escaped[0]; sn = escaped[1]
    print(f"5a) Escaped alcove: (+{len(escaped[0]):3d}f, visit={len(pads)-145950:4d}f) pos={escaped[2]}", flush=True)

    # 5b) Direct air-drop GP onto BLUE SWITCH (-1203, -19, -170)
    beam = [(9999.0, sn, [], tuple(round(v, 1) for v in s.pos))]
    pressed = None
    for step in range(36):
        nxt = {}
        for _, sn_b, ps_b, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            ang_bs = math.atan2(-1203.0 - s.pos[0], -170.0 - s.pos[2])
            d_bs0 = math.hypot(s.pos[0] + 1203, s.pos[2] + 170)
            for rad in [ang_bs, ang_bs + 0.35, ang_bs - 0.35, ang_bs + 0.75, ang_bs - 0.75]:
                for btn0, mag in [(0, 127), (0, 55), (0x8000, 127), (0x2000, 0), (0x4000, 127)]:
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    if btn0 == 0x2000 and ((s.action & 0x800) == 0 or s.pos[1] > 900 or d_bs0 > 400): continue
                    chunk = []; ok = True
                    for j in range(5):
                        ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                        b = btn0 if j < 2 else 0
                        p = steer(s, ax, az, b, mag) if mag > 0 else GamePad(b, 0, 0)
                        g.step_game(p); chunk.append(p)
                        if s.pos[1] < -200 or s.level != 14: ok = False; break
                        if bs_oact(s) >= 1 and math.hypot(s.pos[0] + 1203.0, s.pos[2] + 170.0) < 85.0:
                            pressed = (s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                            break
                    if pressed: break
                    if not ok: continue
                    d_bs = math.hypot(s.pos[0] + 1203.0, s.pos[2] + 170.0)
                    sc = d_bs + max(0.0, s.pos[1] - 60.0) * 0.2
                    key = (int(s.pos[0] // 120), int(s.pos[1] // 160), int(s.pos[2] // 120), int(s.action == 0x8008A9))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, tuple(round(v, 1) for v in s.pos))
                if pressed: break
            if pressed: break
        if pressed: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:40]
    assert pressed is not None, "Blue switch miss!"
    pads += pressed[1]; sn = pressed[2]
    print(f"5b) POUNDED BLUE SWITCH: c={pressed[0]:2d} (+{len(pressed[1]):3d}f, visit={len(pads)-145950:4d}f) pos={pressed[3]}", flush=True)

    # 6) All 7 Blue Coins (+35c -> 74..75c!)
    goal_c = pressed[0] + 35
    beam = [(0.0, sn, [], pressed[0], pressed[3])]
    done_bs = None
    for step in range(36):
        nxt = {}
        for _, sn_b, ps_b, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            bcs = active_blue_coins(s)
            bcs.sort(key=lambda c: math.hypot(c[0] - s.pos[0], c[1] - s.pos[2]))
            angs = [math.atan2(bx - s.pos[0], bz - s.pos[2]) for bx, bz in bcs[:2]]
            if s.pos[2] > -1300:
                angs.append(math.atan2(0.0 - s.pos[0], -1400.0 - s.pos[2]))
                angs.append(math.atan2(-560.0 - s.pos[0], -890.0 - s.pos[2]))
            for deg in range(0, 360, 72): angs.append(math.radians(deg))
            for rad in angs:
                for btn0 in (0, 0x8000, 0xA000, 0x4000):
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    chunk = []; ok = True
                    for j in range(8):
                        ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        else: b = btn0 if j < 2 else 0
                        p = steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.pos[1] < -200 or s.level != 14: ok = False; break
                        if s.coins >= goal_c:
                            done_bs = (s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                            break
                    if done_bs: break
                    if not ok: continue
                    rem = active_blue_coins(s)
                    md = min((math.hypot(c[0] - s.pos[0], c[1] - s.pos[2]) for c in rem), default=0.0)
                    sc = -s.coins * 600.0 + md
                    key = (s.coins, int(s.pos[0] // 160), int(s.pos[2] // 160))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, tuple(round(v, 1) for v in s.pos))
                if done_bs: break
            if done_bs: break
        if done_bs: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:40]
    assert done_bs is not None, f"7 Blue Coins failed! best={beam[0][3] if beam else None}"
    pads += done_bs[1]; sn = done_bs[2]
    print(f"6) ALL 7 BLUE COINS: c={done_bs[0]:2d} (+{len(done_bs[1]):3d}f, visit={len(pads)-145950:4d}f!) pos={done_bs[3]}", flush=True)
    jc.save_m64(os.path.join(OUT_DIR, "_v101_tight_74c_post_bs.m64"), hdr_jp, pads)

    # 7) Direct air-drop straight onto RC#1 (1780, -3300, 1000) -> grab RC#1 immediately!
    r_rc1 = beam_point(jp_gen, g, s, sn, 1780.0, -3300.0, 1000.0, min_y=-3800.0, steps=28, clen=6, width=40, want_coin_gain=2)
    assert r_rc1 is not None, "RC#1 miss!"
    pads += r_rc1[1]; sn = r_rc1[2]
    print(f"7) RC#1 (1780,-3300,1000): c={r_rc1[0]:2d} (+{len(r_rc1[1]):3d}f, visit={len(pads)-145950:4d}f!) pos={r_rc1[3]}", flush=True)

    # 8) STRICT ORDERED RC#2..RC#7 -> BOX -4920 (+10c -> 98..99c with ONLY RC#8 (800,-4400,1900) left!)
    rc_targets = [
        ("RC#2 (1388,-3300,1428)", 1388.0, -3300.0, 1428.0, -3850.0),
        ("RC#3 (800,-3000,1900)",   800.0, -3000.0, 1900.0, -3850.0),
        ("RC#4 (800,-3700,1900)",   800.0, -3700.0, 1900.0, -4200.0),
        ("RC#5 (200,-3000,2000)",   200.0, -3000.0, 2000.0, -4200.0),
        ("RC#6 (200,-3700,2000)",   200.0, -3700.0, 2000.0, -4300.0),
        ("RC#7 (200,-4400,2000)",   200.0, -4400.0, 2000.0, -5250.0),
    ]
    for nm, rx, ry, rz, my in rc_targets:
        # Check if this red coin was already collected on the way!
        jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
        reds = active_reds(s)
        if not any(abs(r[0] - rx) < 60 and abs(r[1] - ry) < 60 and abs(r[2] - rz) < 60 for r in reds):
            print(f"   {nm}: already collected!", flush=True)
            continue
        rr = beam_point(jp_gen, g, s, sn, rx, ry, rz, min_y=my, steps=24, clen=6, width=38, want_coin_gain=2)
        if rr and rr[0] > s.coins:
            pads += rr[1]; sn = rr[2]
            print(f"   {nm}: c={rr[0]:2d} (+{len(rr[1]):3d}f, visit={len(pads)-145950:4d}f) pos={rr[3]}", flush=True)
        else:
            print(f"   {nm}: MISSED!", flush=True)

    # 9) Smash BOX -4920 (280, -4920, 1660) (+10c -> 98..99c!)
    rb = beam_box(jp_gen, g, s, sn, 280.0, -4920.0, 1660.0, 10, -5350.0, -4200.0, steps=26, clen=7, width=38)
    if rb:
        pads += rb[1]; sn = rb[2]
        jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
        print(f"9) BOX -4920: c={rb[0]:2d} rem_red={len(active_reds(s))} (+{len(rb[1]):3d}f, visit={len(pads)-145950:4d}f!!) pos={rb[3]}", flush=True)

    out = os.path.join(OUT_DIR, "_v101_tight_98c_pre_rc8.m64")
    jc.save_m64(out, hdr_jp, pads)
    print(f"\n>>> SAVED {out}: len={len(pads)} (visit={len(pads)-145950}f!!) (dt={time.time()-t0:.1f}s) <<<", flush=True)


if __name__ == "__main__":
    main()
