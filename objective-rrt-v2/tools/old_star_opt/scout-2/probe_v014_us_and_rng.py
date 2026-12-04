#!/usr/bin/env python3
"""1) Trace US 7310M rel=820..1260 to see exact blue coin collection & 100c star timing!
2) On JP snap_rel825, test 2000 RNG seeds (375f each = ~6s!) with verbatim US rel=825..1200 to find exact hit rate of c>=100 at rel=1170!
3) Check which k=72..1200 (step 4) L6A1 shifts hit c>=98 or c>=100 under verbatim US rel=0..1200!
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
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, seed1075 = jc.load_m64(os.path.join(WORK, "seed_v014_rel1075.m64"))

    us_v014_entry = 18160 + 296  # 18456
    jp_entry = len(v13) + 304    # 18800

    # 1) Trace US 7310M rel=800..1539
    print("=== 1) US 7310M V014 coin/star events ===", flush=True)
    ug = us_gen.create_game()
    us = jc.FastState(ug, jc.US)
    for i in range(us_v014_entry):
        ug.step_game(us_pads[i])
    prev_c, prev_rc, prev_st = us.coins, us.red_coins, us.stars
    for r in range(1545):
        ug.step_game(us_pads[us_v014_entry + r])
        if us.coins != prev_c or us.red_coins != prev_rc or us.stars != prev_st:
            if r >= 800:
                print(f"  US rel={r:4d}: c={prev_c}->{us.coins} rc={us.red_coins} st={us.stars} "
                      f"pos=({us.pos[0]:.1f},{us.pos[1]:.1f},{us.pos[2]:.1f}) act=0x{us.action:x} lvl={us.level}A{us.area}", flush=True)
            prev_c, prev_rc, prev_st = us.coins, us.red_coins, us.stars

    # 2) Run JP seed1075 to rel=0 and rel=825
    jg = jp_gen.create_game()
    js = jc.FastState(jg, jc.JP)
    for i in range(jp_entry):
        jg.step_game(seed1075[i])
    snap_rel0 = jc.dump_mutable(jp_gen, jg)
    rng_rel0 = js.rng

    # Run to rel=825 (just before P2 spawns blue coin at rel=830)
    for r in range(825):
        jg.step_game(seed1075[jp_entry + r])
    snap_825 = jc.dump_mutable(jp_gen, jg)
    rng_825 = js.rng
    print(f"\nJP rel=0 rng=0x{rng_rel0:04x}; rel=825 rng=0x{rng_825:04x} c={js.coins} pos={tuple(round(v,1) for v in js.pos)}", flush=True)

    # Check exact tail inputs US rel=825..1200
    tail_us = [us_pads[us_v014_entry + r] for r in range(825, 1250)]
    rng_addr = jc.JP["gRandomSeed16"]

    # 2A) Scan 400 RNGs at rel=825 (fast! only 355f per seed!) to see if verbatim US gets c=100 at rel=1160!
    print("\n=== 2A) Fast scan 600 RNG seeds at rel=825 (verbatim US rel=825..1200) ===", flush=True)
    c100_hits = []
    c95_hits = []
    cur_rng = rng_825
    for k in range(600):
        jc.restore_mutable(jp_gen, jg, snap_825)
        ctypes.c_uint16.from_address(js.base + rng_addr).value = cur_rng
        # Run 825..1075 using seed1075 (which is Lockstep 0.00u!), then 1075..1200 using US!
        for r in range(825, 1075):
            jg.step_game(seed1075[jp_entry + r])
        c1075 = js.coins
        for r in range(1075, 1200):
            jg.step_game(us_pads[us_v014_entry + r])
        c1200 = js.coins
        if c1200 >= 100:
            c100_hits.append((k, hex(cur_rng), c1075, c1200, js.stars, js.red_coins))
        elif c1200 >= 95:
            c95_hits.append((k, hex(cur_rng), c1075, c1200))
        cur_rng = rng_advance(cur_rng, 1)
    print(f"Scanned 600 RNGs at rel=825 in {time.time()-t0:.1f}s: c>=100: {len(c100_hits)}, c>=95: {len(c95_hits)}", flush=True)
    for h in c100_hits[:10]:
        print("  C100 HIT:", h, flush=True)

    # 2B) Check k=0..1000 (step 4) L6A1 shifts at rel=0 through rel=1200!
    print("\n=== 2B) Scan 250 L6A1 k-shifts (k=72..1068, step 4) through rel=1200 ===", flush=True)
    l6_c100 = []
    l6_c95 = []
    for idx in range(250):
        dk = idx * 4
        jc.restore_mutable(jp_gen, jg, snap_rel0)
        new_rng = rng_advance(rng_rel0, dk)
        ctypes.c_uint16.from_address(js.base + rng_addr).value = new_rng
        for r in range(1075):
            jg.step_game(seed1075[jp_entry + r])
        for r in range(1075, 1200):
            jg.step_game(us_pads[us_v014_entry + r])
        if js.coins >= 100:
            l6_c100.append((72 + dk, hex(new_rng), js.coins, js.stars, js.red_coins))
            print(f"  L6 C100 HIT! k={72+dk} rng0=0x{new_rng:04x} c={js.coins} st={js.stars} rc={js.red_coins}", flush=True)
        elif js.coins >= 95:
            # Find remaining blue coin pos!
            bcs = [(o["slot"], round(o["pos"][0]), round(o["pos"][1]), round(o["pos"][2]))
                   for o in jc.scan_jp_objects(js) if o["bhv"] == 0x7f5380]
            l6_c95.append((72 + dk, hex(new_rng), js.coins, bcs))
    print(f"Done in {time.time()-t0:.1f}s: L6 c>=100: {len(l6_c100)}, c>=95: {len(l6_c95)}", flush=True)
    for h in l6_c95[:10]:
        print("  L6 c>=95:", h, flush=True)


if __name__ == "__main__":
    main()
