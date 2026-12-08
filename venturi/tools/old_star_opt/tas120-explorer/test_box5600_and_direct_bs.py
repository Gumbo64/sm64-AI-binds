#!/usr/bin/env python3
"""Test 7310M's ultra-fast top-down tricks on our 100% legit FAST=1 rocket:
  Start: v101_100c_s6_fast1_rocket_opt.m64[:147205] (19c @ (462.5, 4475.0, -119.5), Box6316+Box4783 done!)
  1) Jump/dive via (1162, 5539, 1049) -> BOX_5600 (2350, 5600, 2350) (+10c -> 29c!)
  2) Drop straight to BOX_3600 (-400, 3600, 1880) (+10c -> 39c!)
  3) Wallkick out of Box 3600 alcove (y >= 3800) -> 60f direct air-drop & GP onto BLUE_SWITCH (-1203, -19, -170)!
  4) Sweep all 7 Blue Coins (+35c -> 74c!)
  5) Direct 80f air-drop across open tower onto East Red Coin platform (1675, -3533, 1106) with 74c!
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
SRC_M64 = os.path.join(OUT_DIR, "v101_100c_s6_fast1_rocket_opt.m64")


def steer(s, tx, tz, btn=0, mag=127):
    diff = math.atan2(tx - s.pos[0], tz - s.pos[2]) - s.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def box_oact(s, bx, by, bz):
    pool = jc.JP["gObjectPool"]
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value:
            continue
        if ctypes.c_uint32.from_address(a + 0x20C).value == 0x007F6E20:
            if abs(ctypes.c_float.from_address(a + 0xA0).value - bx) < 80 and abs(ctypes.c_float.from_address(a + 0xA4).value - by) < 80 and abs(ctypes.c_float.from_address(a + 0xA8).value - bz) < 80:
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


def beam_box(jp_gen, g, s, sn0, bx, by, bz, want_gain, min_y, max_y, steps=35, clen=8, width=36, wp=None):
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
            for deg in range(0, 360, 60):
                angs.append(math.radians(deg))
            for rad in angs:
                for btn0 in (0, 0x8000, 0xA000, 0x4000):
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    chunk = []
                    ok = True
                    for j in range(clen):
                        ax = s.pos[0] + 1000 * math.sin(rad)
                        az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        else: b = btn0 if j < 3 else 0
                        p = steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.pos[1] < min_y or s.level != 14:
                            ok = False; break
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
                        sc = -(s.coins - c0) * 1000.0 + math.hypot(s.pos[0] - bx, s.pos[2] - bz) + max(0.0, (by - 400.0) - s.pos[1]) * 1.5
                    if best_any is None or s.coins > best_any[0]:
                        best_any = (s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                    key = (s.coins, int(br2), int(s.pos[0] // 220), int(s.pos[1] // 220), int(s.pos[2] // 220))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, tuple(round(v, 1) for v in s.pos))
                if done: break
            if done: break
        if done: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:width]
        if step % 8 == 0 and beam:
            print(f"    step={step:2d} best_c={beam[0][3]} pos={beam[0][4]}", flush=True)
    return done if done else best_any


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, full_pads = jc.load_m64(SRC_M64)
    pads = list(full_pads[:147205])
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in pads:
        g.step_game(p)
    sn = jc.dump_mutable(jp_gen, g)
    print(f"Start @ f={len(pads)} (visit={len(pads)-145950}f): c={s.coins} pos={tuple(round(v,1) for v in s.pos)}", flush=True)

    # 1) Climb/jump from (462, 4475, -119) -> BOX_5600 (2350, 5600, 2350) (+10c -> 29c!)
    print("=== 1) BOX_5600 (2350, 5600, 2350) ===", flush=True)
    r1 = beam_box(jp_gen, g, s, sn, 2350.0, 5600.0, 2350.0, 10, 4300.0, 6200.0, steps=36, clen=8, width=40, wp=(1160.0, 1050.0))
    if r1 and r1[0] >= 26:
        pads += r1[1]; sn = r1[2]
        print(f"  >>> BOX_5600 DONE: c={r1[0]} (+{len(r1[1])}f, len={len(pads)}, visit={len(pads)-145950}f) pos={r1[3]}", flush=True)
    else:
        print("  BOX_5600 failed:", r1[:1] if r1 else None)
        return

    # 2) Drop straight from (2350, 5600, 2350) -> BOX_3600 (-400, 3600, 1880) (+9..10c -> 38..39c!)
    print("=== 2) BOX_3600 (-400, 3600, 1880) ===", flush=True)
    r2 = beam_box(jp_gen, g, s, sn, -400.0, 3600.0, 1880.0, 9, 3200.0, 6000.0, steps=34, clen=8, width=40)
    assert r2 and r2[0] >= r1[0] + 7, f"BOX_3600 failed: {r2[:1] if r2 else None}"
    pads += r2[1]; sn = r2[2]
    print(f"  >>> BOX_3600 DONE: c={r2[0]} (+{len(r2[1])}f, len={len(pads)}, visit={len(pads)-145950}f) pos={r2[3]}", flush=True)
    jc.save_m64(os.path.join(OUT_DIR, "_v101_38c_box3600.m64"), hdr_jp, pads)

    # 3) Wallkick off south wall (z~1958) -> fly OVER z=1763 north lip (y>=3820, z<1700) -> 60f DIRECT DROP & POUND BLUE_SWITCH (-1203, -19, -170)!
    print("=== 3) WALLKICK OVER z=1763 LIP -> DIRECT DROP ONTO BLUE SWITCH (-1203,-19,-170) ===", flush=True)
    jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
    beam = [(9999.0, sn, [], s.coins, tuple(round(v, 1) for v in s.pos))]
    pressed = None
    for step in range(42):
        nxt = {}
        for _, sn_b, ps_b, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            d_bs0 = math.hypot(s.pos[0] + 1203.0, s.pos[2] + 170.0)
            ang_bs = math.atan2(-1203.0 - s.pos[0], -170.0 - s.pos[2])
            if s.pos[2] >= 1700:
                # Inside alcove: allow wallkick off south wall (z~1960) OR triple/sideflip -> over z=1763 at y>=3820!
                angs = [math.radians(a) for a in range(0, 360, 45)]
                btns = [(0, 127), (0x8000, 127), (0xA000, 127)]
                clen = 5
            else:
                angs = [ang_bs, ang_bs + 0.35, ang_bs - 0.35, ang_bs + 0.8, ang_bs - 0.8]
                btns = [(0, 127), (0x8000, 127), (0x2000, 0), (0x4000, 127)]
                clen = 6
            for rad in angs:
                for btn0, mag in btns:
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    if btn0 == 0x2000 and ((s.action & 0x800) == 0 or s.pos[1] > 600 or d_bs0 > 380):
                        continue
                    chunk = []
                    ok = True
                    for j in range(clen):
                        ax = s.pos[0] + 1000 * math.sin(rad)
                        az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        else: b = btn0 if j < 2 else 0
                        p = steer(s, ax, az, b, mag) if mag > 0 else GamePad(b, 0, 0)
                        g.step_game(p); chunk.append(p)
                        if s.pos[1] < -200 or s.level != 14:
                            ok = False; break
                        if bs_oact(s) >= 1 and math.hypot(s.pos[0] + 1203.0, s.pos[2] + 170.0) < 85.0:
                            pressed = (len(ps_b) + len(chunk), s.coins, tuple(round(v, 1) for v in s.pos), ps_b + chunk, jc.dump_mutable(jp_gen, g))
                            break
                    if pressed: break
                    if not ok: continue
                    d_bs = math.hypot(s.pos[0] + 1203.0, s.pos[2] + 170.0)
                    # Only clear alcove penalty once Mario actually crosses z < 1700! While z >= 1700, reward high y + wallkick (0x3000886)!
                    if s.pos[2] < 1700:
                        sc = d_bs + max(0.0, s.pos[1] - 60.0) * 0.25
                    else:
                        sc = 5000.0 - (s.pos[1] - 3318.0) * 6.0 - (600.0 if s.action == 0x3000886 else 0.0) + max(0.0, s.pos[2] - 1700.0) * 0.3
                    key = (int(s.pos[0] // 140), int(s.pos[1] // 140), int(s.pos[2] // 120), int(s.action == 0x8008A9 or s.action == 0x3000886))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, tuple(round(v, 1) for v in s.pos))
                if pressed: break
            if pressed: break
        if pressed: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:48]
        if step % 6 == 0 and beam:
            print(f"    step={step:2d} best={beam[0][0]:.0f} pos={beam[0][4]}", flush=True)
    assert pressed is not None, f"Direct drop to Blue Switch failed! best={beam[0][4] if beam else None}"
    pads += pressed[3]; sn = pressed[4]
    print(f"  >>> DIRECT DROP POUNDED BLUE SWITCH!! c={pressed[1]} (+{pressed[0]}f, len={len(pads)}, visit={len(pads)-145950}f) pos={pressed[2]}", flush=True)

    # 4) Sweep all 7 Blue Coins (+35c -> ~73..74c!)
    c_pre = pressed[1]
    goal_bs = c_pre + 35
    beam = [(0.0, sn, [], c_pre, pressed[2])]
    done_bs = None
    for step in range(32):
        nxt = {}
        for _, sn_b, ps_b, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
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
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    chunk = []
                    ok = True
                    for j in range(8):
                        ax = s.pos[0] + 1000 * math.sin(rad)
                        az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        else: b = btn0 if j < 2 else 0
                        p = steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.pos[1] < -200 or s.level != 14:
                            ok = False; break
                        if s.coins >= goal_bs:
                            done_bs = (s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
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
    assert done_bs is not None, f"7 Blue Coins failed! best={beam[0][3] if beam else None}"
    pads += done_bs[1]
    out = os.path.join(OUT_DIR, "_v101_fast74c_post_bs.m64")
    jc.save_m64(out, hdr_jp, pads)
    print(f"\n>>> BOOOOOOOM!! SAVED {out}: len={len(pads)} (visit={len(pads)-145950}f!!) coins={done_bs[0]} pos={done_bs[3]} (dt={time.time()-t0:.1f}s) <<<", flush=True)


if __name__ == "__main__":
    main()
