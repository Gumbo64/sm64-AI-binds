#!/usr/bin/env python3
"""Climb from _v101_4box_96s_ready.m64 (len=148811, visit=2861f, st=96 @ (1634,-4822,1190))
up the moving Red Coin platforms to S6 (1815, -3200, 800) -> 97* -> Save & Continue -> L6A2!
Saves _v101_4box_tight_raw.m64 (~3,350f raw, already -2,775f vs #290 6,125f!), ready for 5m guided speedup!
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
SRC_96 = os.path.join(OUT_DIR, "_v101_4box_96s_ready.m64")

sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/tas120-explorer"))
from sweep_fast_bottom_97c import steer


def beam_wp(jp_gen, g, s, sn0, tx, ty, tz, tol_xy=220.0, tol_y=200.0, min_y=-5350.0, steps=35, clen=7, width=44, stop_on_star97=False):
    jc.restore_mutable(jp_gen, g, sn0); s.refresh_base()
    beam = [(9999.0, sn0, [], tuple(round(v, 1) for v in s.pos))]
    best = None
    for step in range(steps):
        nxt = {}
        for _, sn_b, ps_b, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            ang0 = math.atan2(tx - s.pos[0], tz - s.pos[2])
            for rad in (ang0, ang0 + 0.5, ang0 - 0.5, ang0 + 1.1, ang0 - 1.1, ang0 + math.pi):
                for btn0 in (0, 0x8000, 0xA000, 0x4000, 0x2000):
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    chunk = []; ok = True
                    for j in range(clen):
                        ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        elif btn0 == 0x2000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2, 3, 4) else 0)
                        elif btn0 == 0x8000: b = 0x8000 if j < 5 else 0
                        else: b = btn0 if j < 3 else 0
                        p = GamePad(b, 0, 0) if (btn0 == 0x2000 and j < 2) else steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.level != 14 or s.pos[1] < min_y or s.action in (0x20338, 0x20339):
                            ok = False; break
                        if s.stars >= 97:
                            return ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos), True
                        if not stop_on_star97 and math.hypot(s.pos[0] - tx, s.pos[2] - tz) < tol_xy and abs(s.pos[1] - ty) < tol_y and (s.action & 0x800) == 0:
                            return ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos), False
                    if not ok: continue
                    d3 = math.sqrt((s.pos[0] - tx) ** 2 + ((s.pos[1] - ty) * 1.5) ** 2 + (s.pos[2] - tz) ** 2)
                    if best is None or d3 < best[0]:
                        best = (d3, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                    key = (int(s.pos[0] // 180), int(s.pos[1] // 180), int(s.pos[2] // 180))
                    if key not in nxt or d3 < nxt[key][0]:
                        nxt[key] = (d3, jc.dump_mutable(jp_gen, g), ps_b + chunk, tuple(round(v, 1) for v in s.pos))
        beam = sorted(nxt.values(), key=lambda x: x[0])[:width]
        if not beam: break
    return best[1], best[2], best[3], False


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, pads = jc.load_m64(SRC_96)
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in pads: g.step_game(p)
    sn = jc.dump_mutable(jp_gen, g)
    print(f"Start 96* @ len={len(pads)} (visit={len(pads)-145950}f): st={s.stars} pos={tuple(round(v,1) for v in s.pos)}", flush=True)

    wps = [
        ("WP1 bottom-mid (750,-4400,1850)",   750.0, -4400.0, 1850.0, 260.0, 240.0, -5350.0, 32, False),
        ("WP2 west-mid   (450,-3750,1920)",   450.0, -3750.0, 1920.0, 280.0, 240.0, -4900.0, 32, False),
        ("WP3 upper-mid  (800,-3250,1850)",   800.0, -3250.0, 1850.0, 260.0, 260.0, -4600.0, 42, False),
        ("WP5 S6 STAR!   (1815,-3200,800)",  1815.0, -3200.0,  800.0, 120.0, 150.0, -4600.0, 60, True),
    ]
    got97 = False
    for nm, tx, ty, tz, txy, tyy, my, stp, stop97 in wps:
        ps, sn, pos, hit97 = beam_wp(jp_gen, g, s, sn, tx, ty, tz, tol_xy=txy, tol_y=tyy, min_y=my, steps=stp, clen=7, width=56, stop_on_star97=stop97)
        pads += ps
        print(f"  {nm}: (+{len(ps):3d}f, visit={len(pads)-145950:4d}f) pos={pos} hit97={hit97}", flush=True)
        if hit97:
            got97 = True; break
    assert got97, "Did not reach S6 (97*)!"

    # Save & Continue -> L6A2!
    jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
    ex = []
    for k in range(260):
        p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        g.step_game(p); ex.append(p)
        if s.level == 6 and s.area == 2 and not s.in_save_menu():
            break
    for _ in range(5):
        g.step_game(GamePad(0, 0, 0)); ex.append(GamePad(0, 0, 0))
    pads += ex
    cs_end = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 13).value
    out_raw = os.path.join(OUT_DIR, "_v101_4box_tight_raw.m64")
    jc.save_m64(out_raw, hdr_jp, pads)
    print(f"\n>>> BOOOOOOOOM!! COMPLETE FAST=1 4-BOX RAW: len={len(pads)} (visit={len(pads)-145950}f!!, SAVED {6125-(len(pads)-145950):+d}f!!) end=L{s.level}A{s.area} st={s.stars} cs=0x{cs_end:02x} (dt={time.time()-t0:.1f}s) <<<", flush=True)


if __name__ == "__main__":
    main()
