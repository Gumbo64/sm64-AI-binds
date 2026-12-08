#!/usr/bin/env python3
"""Scan ALL L6A1 hub dust counts k=0..400 (step 4) from h[156] rng=0x3535!
Wait: we also check how many RNG calls happen during painting->L24A1 warp (0xa7e0 -> 0xd85a),
so we poke gRandomSeed16 at h[182] (act=0x1300, right when painting warp starts) = rng_advance(0x3535, k)!
For each k, score BOTH:
  - verbatim c1140 (c=100 is instant -2f..+10f win!)
  - if c=95 (1 BC auto-collected!), min distance of the remaining BC to Mario's rel=1075..1130 path!
  - if c=90 (both BCs uncollected), sum of min distances of both BCs (when both y>2450) to Mario's rel=1075..1130 path!
"""
import ctypes
import math
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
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


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, seed1075 = jc.load_m64(os.path.join(WORK, "seed_v014_rel1075.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    us_entry = 18160 + 296
    jp_entry = len(v13) + 304  # 18800
    base_hub = list(seed1075[len(v13):jp_entry])
    base_course = list(seed1075[jp_entry:]) + [us_pads[us_entry + r] for r in range(1075, 1150)]

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in v13:
        g.step_game(p)
    for i in range(182):
        g.step_game(base_hub[i])
    snap_h182 = jc.dump_mutable(jp_gen, g)
    print(f"At h[182]: act=0x{s.action:x} rng=0x{s.rng:04x} (k=72 from 0x3535 = 0x{rng_advance(0x3535, 72):04x})", flush=True)

    # First run baseline from h[182] -> rel=1140 to capture Mario's exact rel=1075..1130 path
    for i in range(182, 304):
        g.step_game(base_hub[i])
    path_pts = []
    for r in range(1140):
        g.step_game(base_course[r])
        if 1075 <= r <= 1130:
            path_pts.append((s.pos[0], s.pos[2]))

    rng_addr = jc.JP["gRandomSeed16"]
    c100_list = []
    c95_list = []
    c90_list = []

    # Note: scan k=0..400 step 4 (101 values!) — takes ~7s!
    # Also find exact warp RNG delta (h182 -> rel=0) so we can jump straight from snap_rel0!
    jc.restore_mutable(jp_gen, g, snap_h182)
    for i in range(182, 304):
        g.step_game(base_hub[i])
    snap_rel0 = jc.dump_mutable(jp_gen, g)
    # Find d_warp such that rng_advance(0xa7e0, d_warp) == s.rng (0xd85a)
    cur = 0xa7e0
    d_warp = None
    for step in range(1000):
        if cur == s.rng:
            d_warp = step
            break
        cur = rng_advance(cur, 1)
    print(f"Warp RNG calls (h182 -> L24A1 rel=0): d_warp={d_warp}", flush=True)

    for k in range(0, 404, 4):
        jc.restore_mutable(jp_gen, g, snap_h182)
        rng_h182 = rng_advance(0x3535, k)
        ctypes.c_uint16.from_address(s.base + rng_addr).value = rng_h182
        for i in range(182, 304):
            g.step_game(base_hub[i])
        for r in range(1140):
            g.step_game(base_course[r])
        if s.level != 24 or s.red_coins < 8:
            continue
        bcs = [(o["slot"], o["pos"][0], o["pos"][1], o["pos"][2])
               for o in jc.scan_jp_objects(s) if o["bhv"] == 0x7f5380]
        if s.coins >= 100:
            c100_list.append((k, hex(rng_h182), s.coins, s.red_coins))
            print(f"  *** C100 JACKPOT! k={k} rng_h182=0x{rng_h182:04x} c={s.coins} rc={s.red_coins} ***", flush=True)
        elif s.coins >= 95:
            # 1 BC collected verbatim! Check distance of remaining BC to path!
            if bcs:
                b = bcs[0]
                dp = min(math.hypot(b[1] - px, b[3] - pz) for px, pz in path_pts)
                c95_list.append((dp if b[2] > 2450 else 9999.0, k, hex(rng_h182), (round(b[1]), round(b[2]), round(b[3])), round(dp)))
        else:
            if len(bcs) == 2 and all(b[2] > 2450 for b in bcs):
                d0 = min(math.hypot(bcs[0][1] - px, bcs[0][3] - pz) for px, pz in path_pts)
                d1 = min(math.hypot(bcs[1][1] - px, bcs[1][3] - pz) for px, pz in path_pts)
                c90_list.append((d0 + d1, k, hex(rng_h182),
                                 [(round(b[1]), round(b[2]), round(b[3])) for b in bcs], round(d0), round(d1)))

    print(f"\nScanned k=0..400 (step 4) in {time.time()-t0:.1f}s: c100={len(c100_list)}, c95={len(c95_list)}, both_up={len(c90_list)}", flush=True)
    c95_list.sort()
    print("Top c=95 (1 BC auto-collected, other on y=2560 closest to path):", flush=True)
    for row in c95_list[:10]:
        print("  ", row, flush=True)
    c90_list.sort()
    print("Top both_up (both BCs on y=2560 closest to path):", flush=True)
    for row in c90_list[:10]:
        print("  ", row, flush=True)


if __name__ == "__main__":
    main()
