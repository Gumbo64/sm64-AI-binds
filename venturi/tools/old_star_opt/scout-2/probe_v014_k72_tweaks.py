#!/usr/bin/env python3
"""1) Check how many L6A1 k=0..1200 (step 4) from snap_h182 pass slot 84 (rc==8 at rel=1140) & their best BCs!
2) On k=72 (304f hub, ALREADY past slot 84 at 0.00u!), test rel=795..826 1f/2f tweaks that keep rc==8 at rel=1140
   and find the BEST BC#1 + BC#2 placements (or c=95 / c=100 verbatim!!).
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
    jp_entry = len(v13) + 304
    base_hub = list(seed1075[len(v13):jp_entry])
    base_course = list(seed1075[jp_entry:]) + [us_pads[us_entry + r] for r in range(1075, 1150)]

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in v13:
        g.step_game(p)
    for i in range(182):
        g.step_game(base_hub[i])
    snap_h182 = jc.dump_mutable(jp_gen, g)

    # Run baseline to get path_pts & snap_795
    for i in range(182, 304):
        g.step_game(base_hub[i])
    path_pts = []
    snaps = {}
    for r in range(1140):
        if 795 <= r <= 826:
            snaps[r] = jc.dump_mutable(jp_gen, g)
        g.step_game(base_course[r])
        if 1075 <= r <= 1130:
            path_pts.append((s.pos[0], s.pos[2]))

    # 1) Check k=0..800 step 4 from snap_h182: how many pass slot 84 (at rel=200 still in L24A1 and y>1200)?
    rng_addr = jc.JP["gRandomSeed16"]
    pass84 = 0
    best_h = []
    for k in range(0, 804, 4):
        jc.restore_mutable(jp_gen, g, snap_h182)
        rng_h = rng_advance(0x3535, k)
        ctypes.c_uint16.from_address(s.base + rng_addr).value = rng_h
        for i in range(182, 304):
            g.step_game(base_hub[i])
        for r in range(160):
            g.step_game(base_course[r])
        if s.pos[0] < 3720 and s.pos[1] < 1200:
            continue  # quick reject slot 84 miss
        for r in range(160, 1140):
            g.step_game(base_course[r])
        if s.level == 24 and s.red_coins == 8:
            pass84 += 1
            bcs = [(o["slot"], round(o["pos"][0]), round(o["pos"][1]), round(o["pos"][2]))
                   for o in jc.scan_jp_objects(s) if o["bhv"] == 0x7f5380]
            if s.coins >= 95:
                print(f"  PRE-LOAD c>=95! k={k} rng_h=0x{rng_h:04x} c={s.coins} bcs={bcs}", flush=True)
            elif len(bcs) == 2 and all(b[2] > 2450 for b in bcs):
                d0 = min(math.hypot(bcs[0][1] - px, bcs[0][3] - pz) for px, pz in path_pts)
                d1 = min(math.hypot(bcs[1][1] - px, bcs[1][3] - pz) for px, pz in path_pts)
                best_h.append((d0 + d1, k, hex(rng_h), bcs, round(d0), round(d1)))
    best_h.sort()
    print(f"1) Pre-load k=0..800 (step 4): {pass84}/201 passed slot84 & rc=8 in {time.time()-t0:.1f}s! Top both_up:", flush=True)
    for row in best_h[:8]:
        print("  ", row, flush=True)

    # 2) On k=72 (snap_795..826): check ALL single-frame scale/btn tweaks & see what passes rc=8!
    print("\n2) On k=72, testing rel=795..826 tweaks (scales + C/L/R/B/Z)...", flush=True)
    seen = set()
    hits2 = []
    for r0 in range(795, 826):
        p0 = base_course[r0]
        cands = []
        for sc in (0.0, 0.25, 0.5, 0.75, 0.85, 0.92):
            cands.append((f"sc{sc}", GamePad(p0.button, int(p0.stick_x * sc), int(p0.stick_y * sc))))
        for bn, bval in [("CL", 0x0002), ("CR", 0x0001), ("CU", 0x0008), ("CD", 0x0004), ("R", 0x0010), ("Z", jc.Z_TRIG), ("B", jc.B_BTN)]:
            cands.append((bn, GamePad(p0.button ^ bval, p0.stick_x, p0.stick_y)))
        for name, pm in cands:
            jc.restore_mutable(jp_gen, g, snaps[r0])
            g.step_game(pm)
            for r in range(r0 + 1, 827):
                g.step_game(base_course[r])
            key = (s.rng, round(s.pos[0], 1), round(s.pos[2], 1))
            if s.rng in seen:
                continue
            for r in range(827, 1140):
                g.step_game(base_course[r])
            if s.level == 24 and s.red_coins == 8:
                seen.add(s.rng)
                bcs = [(o["slot"], round(o["pos"][0]), round(o["pos"][1]), round(o["pos"][2]))
                       for o in jc.scan_jp_objects(s) if o["bhv"] == 0x7f5380]
                if s.coins >= 95:
                    print(f"  K72 TWEAK c>=95!! r0={r0} {name} c={s.coins} bcs={bcs}", flush=True)
                elif len(bcs) == 2 and all(b[2] > 2450 for b in bcs):
                    d0 = min(math.hypot(bcs[0][1] - px, bcs[0][3] - pz) for px, pz in path_pts)
                    d1 = min(math.hypot(bcs[1][1] - px, bcs[1][3] - pz) for px, pz in path_pts)
                    hits2.append((d0 + d1, r0, name, s.coins, bcs, round(d0), round(d1)))
    hits2.sort()
    print(f"2) k=72 rel=795..826 done in {time.time()-t0:.1f}s: {len(seen)} unique rc=8 rngs, {len(hits2)} both_up!", flush=True)
    for row in hits2[:10]:
        print("  ", row, flush=True)


if __name__ == "__main__":
    main()
