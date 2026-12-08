#!/usr/bin/env python3
"""From _v101_fast73c_at_east_rc.m64 (len=148227, visit=2277f, 73c @ (1641.9, -3332.4, 1102.1)),
beam-sweep the 7 top-to-bottom Red Coins (73c -> 87c) + BOX -4920 (87c -> 97c),
leaving the 8th Red Coin + Bob-ombs/yellow -> 100c + S6 -> L6A2 for a super-fast finish!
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
SRC_M64 = os.path.join(OUT_DIR, "_v101_fast73c_at_east_rc.m64")


def steer(s, tx, tz, btn=0, mag=127):
    diff = math.atan2(tx - s.pos[0], tz - s.pos[2]) - s.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def active_reds(s):
    pool = jc.JP["gObjectPool"]
    out = []
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value:
            continue
        if ctypes.c_uint32.from_address(a + 0x20C).value == 0x007F8A90:
            out.append((
                ctypes.c_float.from_address(a + 0xA0).value,
                ctypes.c_float.from_address(a + 0xA4).value,
                ctypes.c_float.from_address(a + 0xA8).value,
            ))
    return out


def box4920_oact(s):
    pool = jc.JP["gObjectPool"]
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value:
            continue
        if ctypes.c_uint32.from_address(a + 0x20C).value == 0x007F6E20:
            if abs(ctypes.c_float.from_address(a + 0xA4).value + 4920.0) < 80:
                return ctypes.c_int32.from_address(a + 0x14C).value
    return 99


def nearby_coins(s):
    pool = jc.JP["gObjectPool"]
    mx, my, mz = s.pos
    out = []
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value:
            continue
        if (ctypes.c_uint32.from_address(a + 0x130).value & 0x0010) == 0:
            continue
        if ctypes.c_uint32.from_address(a + 0x20C).value == 0x007F8A90:
            continue
        x = ctypes.c_float.from_address(a + 0xA0).value
        y = ctypes.c_float.from_address(a + 0xA4).value
        z = ctypes.c_float.from_address(a + 0xA8).value
        if -5400 <= y <= -4500:
            d = math.hypot(x - mx, z - mz)
            if d <= 1200:
                out.append((d, x, y, z))
    out.sort()
    return out


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, p73 = jc.load_m64(SRC_M64)
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in p73:
        g.step_game(p)
    sn0 = jc.dump_mutable(jp_gen, g)
    print(f"Start: len={len(p73)} (visit={len(p73)-145950}f) c={s.coins} reds={len(active_reds(s))} pos={tuple(round(v,1) for v in s.pos)}", flush=True)

    # Order of 7 top-to-bottom red coins (exact 7310M order!), leaving (800,-4400,1900) as #8!
    rc_order = [
        (1780.0, -3300.0, 1000.0),
        (1388.0, -3300.0, 1428.0),
        ( 800.0, -3000.0, 1900.0),
        ( 800.0, -3700.0, 1900.0),
        ( 200.0, -3000.0, 2000.0),
        ( 200.0, -3700.0, 2000.0),
        ( 200.0, -4400.0, 2000.0),
    ]

    # Phase 1: Sweep 6-7 Red Coins in top-to-bottom beam (stay above -4750 while collecting upper RCs)
    beam = [(0.0, sn0, [], s.coins, 8, tuple(round(v, 1) for v in s.pos))]
    best_rc = None
    for step in range(42):
        nxt = {}
        for _, sn_b, ps_b, _, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            reds = active_reds(s)
            if not reds:
                continue
            # Aim at nearest remaining HIGH red coin (highest y first, then nearest!)
            reds.sort(key=lambda r: (-(r[1] // 400), math.hypot(r[0] - s.pos[0], r[2] - s.pos[2])))
            angs = [math.atan2(rx - s.pos[0], rz - s.pos[2]) for rx, ry, rz in reds[:2]]
            for deg in range(0, 360, 72):
                angs.append(math.radians(deg))
            for rad in angs:
                for btn0 in (0, 0x8000, 0xA000, 0x4000):
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    chunk = []; ok = True
                    for j in range(7):
                        ax = s.pos[0] + 1000 * math.sin(rad)
                        az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        else: b = btn0 if j < 3 else 0
                        p = steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.level != 14 or s.pos[1] < -5350 or s.action in (0x20338, 0x20339):
                            ok = False; break
                        nred = len(active_reds(s))
                        if nred <= 1:
                            cand = (nred, -s.coins, len(ps_b) + len(chunk), s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                            if best_rc is None or cand[:3] < best_rc[:3]:
                                best_rc = cand
                            break
                    if not ok: continue
                    reds2 = active_reds(s)
                    nred2 = len(reds2)
                    if nred2 <= 1:
                        continue
                    reds2.sort(key=lambda r: (-(r[1] // 400), math.hypot(r[0] - s.pos[0], r[2] - s.pos[2])))
                    tx, ty, tz = reds2[0]
                    d3 = math.sqrt((s.pos[0] - tx) ** 2 + ((s.pos[1] - ty) * 1.4) ** 2 + (s.pos[2] - tz) ** 2)
                    sc = -(8 - nred2) * 2000.0 + d3
                    key = (nred2, int(s.pos[0] // 200), int(s.pos[1] // 220), int(s.pos[2] // 200))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, nred2, tuple(round(v, 1) for v in s.pos))
        if best_rc is not None and best_rc[0] <= 1:
            break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:40]
        if step % 8 == 0 and beam:
            print(f"  rc step={step:2d} c={beam[0][3]} rem_red={beam[0][4]} pos={beam[0][5]}", flush=True)

    if best_rc is not None:
        pads = list(p73) + best_rc[4]
        sn = best_rc[5]
        c_now = best_rc[3]
        rem_now = best_rc[0]
        pos_now = best_rc[6]
    else:
        pads = list(p73) + beam[0][2]
        sn = beam[0][1]
        c_now = beam[0][3]
        rem_now = beam[0][4]
        pos_now = beam[0][5]
    print(f"Phase 1 RC sweep: len={len(pads)} (visit={len(pads)-145950}f) c={c_now} rem_red={rem_now} pos={pos_now}", flush=True)

    # Phase 2: Drop onto BOX -4920 (280, -4920, 1660), smash it & sweep all 10 coins (+10c -> 97c)!
    goal_box = c_now + 10
    beam = [(9999.0, sn, [], c_now, pos_now)]
    done_box = None
    best_box = None
    for step in range(30):
        nxt = {}
        for _, sn_b, ps_b, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            br = (box4920_oact(s) >= 3)
            angs = []
            if br:
                cs = nearby_coins(s)
                for _, cx, cy, cz in cs[:2]:
                    angs.append(math.atan2(cx - s.pos[0], cz - s.pos[2]))
            else:
                angs.append(math.atan2(280.0 - s.pos[0], 1660.0 - s.pos[2]))
            for deg in range(0, 360, 72): angs.append(math.radians(deg))
            for rad in angs:
                for btn0 in (0, 0x8000, 0xA000, 0x2000):
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    if btn0 == 0x2000 and (s.action & 0x800) == 0: continue
                    chunk = []; ok = True
                    for j in range(7):
                        ax = s.pos[0] + 1000 * math.sin(rad)
                        az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        else: b = btn0 if j < 3 else 0
                        p = steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.level != 14 or s.pos[1] < -5350 or s.action in (0x20338, 0x20339):
                            ok = False; break
                        if s.coins >= goal_box and box4920_oact(s) >= 3:
                            done_box = (s.coins, len(active_reds(s)), ps_b + chunk, tuple(round(v, 1) for v in s.pos))
                            break
                    if done_box: break
                    if not ok: continue
                    br2 = (box4920_oact(s) >= 3)
                    if br2:
                        cs2 = nearby_coins(s)
                        md = cs2[0][0] if cs2 else 0.0
                        sc = -(s.coins - c_now) * 1000.0 - 500.0 + md
                    else:
                        sc = -(s.coins - c_now) * 1000.0 + math.hypot(s.pos[0] - 280.0, s.pos[2] - 1660.0) + abs(s.pos[1] + 5050.0) * 0.4
                    if best_box is None or s.coins > best_box[0]:
                        best_box = (s.coins, len(active_reds(s)), ps_b + chunk, tuple(round(v, 1) for v in s.pos))
                    key = (s.coins, int(br2), int(s.pos[0] // 200), int(s.pos[1] // 200), int(s.pos[2] // 200))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, tuple(round(v, 1) for v in s.pos))
                if done_box: break
            if done_box: break
        if done_box: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:36]
    res2 = done_box if done_box else best_box
    if res2 and res2[0] > c_now:
        pads += res2[2]
        print(f"Phase 2 BOX -4920: len={len(pads)} (visit={len(pads)-145950}f!) c={res2[0]} rem_red={res2[1]} pos={res2[3]} (dt={time.time()-t0:.1f}s)", flush=True)
    out = os.path.join(OUT_DIR, "_v101_fast97c_bottom.m64")
    jc.save_m64(out, hdr_jp, pads)
    print(f">>> SAVED {out} (len={len(pads)}, visit={len(pads)-145950}f!!) <<<", flush=True)


if __name__ == "__main__":
    main()
