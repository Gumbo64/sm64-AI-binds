#!/usr/bin/env python3
"""From _v101_60c_post_bluesw.m64 (len=147915, 60c @ (-439.1, -19.0, -1989.9)),
deterministically beam-sweep the West/NW column of static coin formations & boxes down to the bottom:
  1) COIN_300_WEST (-1850, 300, -950)  (+5c -> 65c) [if reachable at y >= -100]
  2) COIN_-1130    (-1450, -1130, -1050) (+5c -> 70c)
  3) COIN_-2250    (-1300, -2250, -1300) (+5c -> 75c)
  4) BOX_-3720     (-1140, -3720, -1620) (+3c -> 78c)
  5) Drop onto bottom Red Coin / Box_-4920 deck (280, -4920, 1660) with >=75..78c!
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


def beam_to_cluster(jp_gen, g, s, sn_start, tx, ty, tz, target_gain, min_y_floor, steps=30, chunk_len=8, width=36, is_box=False):
    jc.restore_mutable(jp_gen, g, sn_start)
    s.refresh_base()
    c0 = s.coins
    goal_c = c0 + target_gain
    beam = [(9999.0, sn_start, [], c0, tuple(round(v, 1) for v in s.pos))]
    best_hit = None
    best_partial = None

    for step in range(steps):
        nxt = {}
        for _, sn, ps, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn)
            s.refresh_base()
            ang_t = math.atan2(tx - s.pos[0], tz - s.pos[2])
            angs = [ang_t, ang_t + 0.55, ang_t - 0.55, ang_t + 1.2, ang_t - 1.2, ang_t + math.pi]
            btns = [(0, 127), (0x8000, 127), (0xA000, 127), (0x4000, 127), (0x2000, 0)]
            for rad in angs:
                for btn0, mag in btns:
                    jc.restore_mutable(jp_gen, g, sn)
                    s.refresh_base()
                    if btn0 == 0x2000 and (s.action & 0x800) == 0:
                        continue
                    chunk = []
                    ok = True
                    for j in range(chunk_len):
                        ax = s.pos[0] + 1000 * math.sin(rad)
                        az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000:
                            b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        else:
                            b = btn0 if j < 2 else 0
                        p = steer(s, ax, az, b, mag) if mag > 0 else GamePad(b, 0, 0)
                        g.step_game(p)
                        chunk.append(p)
                        if s.pos[1] < min_y_floor or s.level != 14:
                            ok = False
                            break
                        if s.coins >= goal_c:
                            best_hit = (s.coins, ps + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                            break
                    if best_hit is not None:
                        break
                    if not ok:
                        continue
                    d3 = math.sqrt((s.pos[0] - tx) ** 2 + ((s.pos[1] - ty) * 0.5) ** 2 + (s.pos[2] - tz) ** 2)
                    sc = -(s.coins - c0) * 900.0 + d3
                    if best_partial is None or (s.coins > best_partial[0]) or (s.coins == best_partial[0] and d3 < best_partial[4]):
                        best_partial = (s.coins, ps + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos), d3)
                    key = (s.coins, int(s.pos[0] // 220), int(s.pos[1] // 220), int(s.pos[2] // 220))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps + chunk, s.coins, tuple(round(v, 1) for v in s.pos))
                if best_hit is not None:
                    break
            if best_hit is not None:
                break
        if best_hit is not None:
            break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:width]
        if not beam:
            break
    if best_hit is not None:
        return best_hit
    if best_partial is not None and best_partial[0] > c0:
        return best_partial[:4]
    return None


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    snap = pickle.load(open(os.path.join(OUT_DIR, "_snap_fast1.pkl"), "rb"))
    hdr_jp, pads = jc.load_m64(os.path.join(OUT_DIR, "_v101_60c_post_bluesw.m64"))
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    jc.restore_mutable(jp_gen, g, snap)
    s.refresh_base()
    for p in pads[146284:]:
        g.step_game(p)
    sn = jc.dump_mutable(jp_gen, g)
    print(f"Start: len={len(pads)} coins={s.coins} pos={tuple(round(v,1) for v in s.pos)}", flush=True)

    # Chain each static NW cluster!
    hops = [
        ("COIN_300_WEST",  -1850.0,   300.0,  -950.0, 5,  -400.0, 28),
        ("COIN_-1130",     -1450.0, -1130.0, -1050.0, 5, -1600.0, 28),
        ("COIN_-2250",     -1300.0, -2250.0, -1300.0, 5, -2800.0, 28),
        ("BOX_-3720",      -1140.0, -3720.0, -1620.0, 3, -4300.0, 28),
    ]
    for name, tx, ty, tz, gain, miny, stp in hops:
        res = beam_to_cluster(jp_gen, g, s, sn, tx, ty, tz, gain, miny, steps=stp)
        if res is not None:
            nc, dp, sn, npos = res
            pads = list(pads) + dp
            print(f"  >>> {name:14s}: coins={nc} (+{len(dp)}f, len={len(pads)}) pos={npos} (t={time.time()-t0:.1f}s)", flush=True)
        else:
            print(f"  --- {name:14s}: skipped/miss (t={time.time()-t0:.1f}s)", flush=True)

    # Save pre-bottom seed!
    out = os.path.join(OUT_DIR, "_v101_high75c_pre_bottom.m64")
    jc.save_m64(out, hdr_jp, pads)
    jc.restore_mutable(jp_gen, g, snap)
    s.refresh_base()
    for p in pads[146284:]:
        g.step_game(p)
    print(f"\nSAVED {out}: len={len(pads)} coins={s.coins} pos={tuple(round(v,1) for v in s.pos)}", flush=True)


if __name__ == "__main__":
    main()
