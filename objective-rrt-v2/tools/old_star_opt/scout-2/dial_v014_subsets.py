#!/usr/bin/env python3
"""Fast real-sim subset sweep of our 18 dm=0.0 dust-dial frames (from snap_350 -> rel=1140!)
to get EVERY real reachable rng827 in [-81..0] and pick the BEST V014 seed (c=100, c=95 near path, or both_up near path)!
"""
import math
import os
import random
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def main():
    t0 = time.time()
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
    snap_350 = None
    path_pts = []
    for r in range(1140):
        if r == 350:
            snap_350 = jc.dump_mutable(jp_gen, g)
        g.step_game(base_course[r])
        if 1075 <= r <= 1130:
            path_pts.append((s.pos[0], s.pos[2]))

    # Our 18 verified dm<1.5u dust-dial frames!
    dial_specs = [
        (351, 0.75), (352, 0.50), (353, 0.75), (356, 0.75), (357, 0.75),
        (359, 0.75), (361, 0.75), (364, 0.50), (367, 0.75), (370, 0.50),
        (499, 0.75), (597, 0.75), (743, 0.50),
        (814, 0.50), (815, 0.88), (817, 0.75), (819, 0.50), (820, 0.88),
    ]
    dial_pads = {}
    for r0, sc in dial_specs:
        p0 = base_course[r0]
        dial_pads[r0] = GamePad(p0.button, int(p0.stick_x * sc), int(p0.stick_y * sc))

    rng = random.Random(42)
    seen = {}
    best = []
    # Test 250 diverse subsets (varying count k=1..18)
    for trial in range(260):
        k = (trial % 16) + 1
        chosen = sorted(rng.sample([x[0] for x in dial_specs], k))
        active = {r0: dial_pads[r0] for r0 in chosen}
        jc.restore_mutable(jp_gen, g, snap_350)
        for r in range(350, 827):
            g.step_game(active.get(r, base_course[r]))
        r827 = s.rng
        if r827 in seen:
            continue
        for r in range(827, 1140):
            g.step_game(base_course[r])
        if s.level != 24 or s.red_coins != 8:
            continue
        seen[r827] = chosen
        bcs = [(o["slot"], round(o["pos"][0]), round(o["pos"][1]), round(o["pos"][2]))
               for o in jc.scan_jp_objects(s) if o["bhv"] == 0x7f5380]
        if s.coins >= 100:
            score = 0.0
            print(f"  *** JACKPOT c=100!! chosen={chosen} rng827=0x{r827:04x} ***", flush=True)
            best.append((score, s.coins, chosen, hex(r827), bcs))
        elif s.coins >= 95:
            if bcs and bcs[0][2] > 2450:
                dp = min(math.hypot(bcs[0][1] - px, bcs[0][3] - pz) for px, pz in path_pts)
                best.append((dp, s.coins, chosen, hex(r827), bcs))
                if dp < 900:
                    print(f"  GREAT c=95! dp={dp:.0f}u chosen={chosen} rng827=0x{r827:04x} bc={bcs[0]}", flush=True)
        else:
            if len(bcs) == 2 and all(b[2] > 2450 for b in bcs):
                d0 = min(math.hypot(bcs[0][1] - px, bcs[0][3] - pz) for px, pz in path_pts)
                d1 = min(math.hypot(bcs[1][1] - px, bcs[1][3] - pz) for px, pz in path_pts)
                best.append((d0 + d1 + 100.0, s.coins, chosen, hex(r827), bcs))
                if d0 + d1 < 750:
                    print(f"  NICE both_up! d={d0:.0f}+{d1:.0f}u chosen={chosen} rng827=0x{r827:04x} bcs={bcs}", flush=True)

    best.sort()
    print(f"\nDone in {time.time()-t0:.1f}s: {len(seen)} unique real rc=8 rng827s! Top 10:", flush=True)
    for row in best[:10]:
        print("  ", row, flush=True)

    if best:
        score, c, chosen, r827_h, bcs = best[0]
        active = {r0: dial_pads[r0] for r0 in chosen}
        mod_course = [active.get(r, base_course[r]) for r in range(1075)]
        out_seed = os.path.join(WORK, "seed_v014_best_rel1075.m64")
        jc.save_m64(out_seed, hdr, list(seed1075[:jp_entry]) + mod_course)
        print(f"Saved BEST real seed: {out_seed} ({jp_entry+1075}f, score={score:.1f}, c1140={c}, bcs={bcs})", flush=True)


if __name__ == "__main__":
    main()
