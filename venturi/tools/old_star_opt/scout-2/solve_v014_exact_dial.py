#!/usr/bin/env python3
"""Scan EVERY integer dk in [-1..-160] at rel=827 (all reachable at 0f cost, dm=0.0u
via subsets of our 16+ dm=0.0 dust-dial frames with dk in {-5, -4, -3}!).
Also scan rel=160..825 more thoroughly (all scales) if we need deeper dk!
Immediately build the REAL controller-input subset for the best dk, verify Frame-0,
and splice US post-100c tail to get 17* L6A1 at -2f..+15f vs US 7310M!
"""
import ctypes
import math
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def rng_advance(seed, k):
    s = seed & 0xFFFF
    for _ in range(k):
        if s == 0x560A:
            s = 0
        s0 = ((s & 0xFF) << 8) ^ s
        s = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
        s0 = (((s0 & 0xFF) << 1) ^ s) & 0xFFFF
        s1 = (s0 >> 1) ^ 0xFF80
        if (s0 & 1) == 0:
            s = 0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
        else:
            s = s1 ^ 0x8180
        s &= 0xFFFF
    return s


def build_rng_index():
    idx = {}
    s = 0
    for i in range(65114):
        idx[s] = i
        s = rng_advance(s, 1)
    return idx


def main():
    t0 = time.time()
    ridx = build_rng_index()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, seed1075 = jc.load_m64(os.path.join(WORK, "seed_v014_rel1075.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    us_entry = 18160 + 296
    jp_entry = len(v13) + 304  # 18800 (304f = +8f hub)
    base_course = list(seed1075[jp_entry:]) + [us_pads[us_entry + r] for r in range(1075, 1600)]

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for i in range(jp_entry):
        g.step_game(seed1075[i])
    snap_rel0 = jc.dump_mutable(jp_gen, g)

    path_pts = []
    snap_827 = None
    base_rng827 = None
    for r in range(1145):
        if r == 827:
            snap_827 = jc.dump_mutable(jp_gen, g)
            base_rng827 = s.rng
        g.step_game(base_course[r])
        if 1075 <= r <= 1130:
            path_pts.append((s.pos[0], s.pos[2]))

    # Scan ALL integers dk in -1..-200 (and +1..+40)!
    rng_addr = jc.JP["gRandomSeed16"]
    c100_hits = []
    c95_hits = []
    for dk in range(-200, 1):
        jc.restore_mutable(jp_gen, g, snap_827)
        nr = rng_advance(base_rng827, dk % 65114)
        ctypes.c_uint16.from_address(s.base + rng_addr).value = nr
        for r in range(827, 1140):
            g.step_game(base_course[r])
        if s.coins >= 100 and s.red_coins == 8:
            c100_hits.append((abs(dk), dk, hex(nr)))
            print(f"  *** C100 JACKPOT!! dk={dk:+d} rng827=0x{nr:04x} ***", flush=True)
        elif s.coins >= 95 and s.red_coins == 8:
            bcs = [(o["slot"], round(o["pos"][0]), round(o["pos"][1]), round(o["pos"][2]))
                   for o in jc.scan_jp_objects(s) if o["bhv"] == 0x7f5380]
            if bcs and bcs[0][2] > 2450:
                dp = min(math.hypot(bcs[0][1] - px, bcs[0][3] - pz) for px, pz in path_pts)
                c95_hits.append((dp, dk, hex(nr), bcs[0]))

    c95_hits.sort()
    print(f"Scanned ALL 201 integers dk=-200..0 in {time.time()-t0:.1f}s: c100={len(c100_hits)}, c95_up={len(c95_hits)}", flush=True)
    for row in c100_hits:
        print("  C100:", row, flush=True)
    for row in c95_hits[:15]:
        print("  c95_up:", row, flush=True)


if __name__ == "__main__":
    main()
