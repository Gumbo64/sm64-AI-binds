#!/usr/bin/env python3
"""Decoupled 2-Step Zero-Cost Dust-Dial for V014 WF:100c+S4 (<= +30f exact reconvergence!):
  Step 1: Sweep r=351..820 dust-dial frames for BC#2 (spawns at r=827) landing within <250u of RC#8 (1277, 2600, 1350)
          so RC#8 -> +4f BC#2 triggers US's EXACT single-cutscene overlap (saving 115f!).
  Step 2: Fixing Step 1's BC#2 dial, sweep r=828..903 dust-dial frames (AFTER r=827, BEFORE BC#1 spawns at r=904!)
          so BC#1 lands right on Mario's US path from (2219,-1024) to (1277,1350)!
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
    jp_entry = len(v13) + 304  # 18800
    base_course = list(seed1075[jp_entry:]) + [us_pads[us_entry + r] for r in range(1075, 1150)]

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for i in range(jp_entry):
        g.step_game(seed1075[i])
    snap_350 = None
    for r in range(1135):
        if r == 350:
            snap_350 = jc.dump_mutable(jp_gen, g)
        g.step_game(base_course[r])

    dial_specs = [
        (351, 0.75), (352, 0.50), (353, 0.75), (356, 0.75), (357, 0.75),
        (359, 0.75), (361, 0.75), (364, 0.50), (367, 0.75), (370, 0.50),
        (499, 0.75), (597, 0.75), (743, 0.50),
        (814, 0.50), (815, 0.88), (817, 0.75), (819, 0.50), (820, 0.88),
    ]
    dial_pads = {r0: GamePad(base_course[r0].button, int(base_course[r0].stick_x * sc), int(base_course[r0].stick_y * sc))
                 for r0, sc in dial_specs}

    # Step 1: Collect ALL unique rng827 states and measure BC#2 distance to RC#8 (1277, 2600, 1350) at r=1126!
    rng = random.Random(1234)
    seen827 = {}
    bc2_hits = []
    # Also include empty set + all singletons + random subsets
    subsets = [[]] + [[x[0]] for x in dial_specs]
    for trial in range(420):
        k = (trial % 17) + 1
        subsets.append(sorted(rng.sample([x[0] for x in dial_specs], k)))

    for chosen in subsets:
        active = {r0: dial_pads[r0] for r0 in chosen}
        jc.restore_mutable(jp_gen, g, snap_350)
        for r in range(350, 827):
            g.step_game(active.get(r, base_course[r]))
        r827 = s.rng
        if r827 in seen827:
            continue
        seen827[r827] = chosen
        # Step to r=828 to identify BC#2 slot (the newly spawned 0x7f5380 near (689, 2610, 1845)!)
        g.step_game(base_course[827])
        bc2_sl = None
        for o in jc.scan_jp_objects(s):
            if o["bhv"] == 0x7f5380 and math.hypot(o["pos"][0] - 689, o["pos"][2] - 1845) < 120:
                bc2_sl = o["slot"]
                break
        if bc2_sl is None:
            continue
        # Step to r=1126 (RC#8 collection frame!)
        for r in range(828, 1127):
            g.step_game(base_course[r])
        if s.level != 24 or s.red_coins < 7:
            continue
        # Check if BC#2 is still active (or already collected -> c >= 93!)
        bcs = {o["slot"]: o["pos"] for o in jc.scan_jp_objects(s) if o["bhv"] == 0x7f5380}
        if bc2_sl in bcs:
            p2 = bcs[bc2_sl]
            d_rc8 = math.hypot(p2[0] - 1277.0, p2[2] - 1350.0)
            if p2[1] > 2350.0:
                bc2_hits.append((d_rc8, p2, chosen, r827, bc2_sl, s.coins, s.red_coins))
        else:
            # Check if Mario auto-collected BC#2 on US's path (c=95 or c=100 at r=1131)!
            for r in range(1127, 1133):
                g.step_game(base_course[r])
            if s.coins >= 98:
                bc2_hits.append((0.0, (1338.0, 2448.0, 1423.0), chosen, r827, bc2_sl, s.coins, s.red_coins))

    bc2_hits.sort(key=lambda x: x[0])
    print(f"Step 1 done in {time.time()-t0:.1f}s: {len(seen827)} unique rng827s, {len(bc2_hits)} on-deck BC#2 hits! Top 12:", flush=True)
    for d, p2, ch, r827, sl, c, rc in bc2_hits[:12]:
        print(f"  d_rc8={d:5.1f}u pos={tuple(round(v,1) for v in p2)} c={c} rc={rc} rng827=0x{r827:04x} chosen={ch}", flush=True)

    # Step 2: For the top 3 BC#2 winners (closest to RC#8!), scan r=828..903 single/pair tweaks to dial BC#1 onto US's path!
    print("\n=== Step 2: Decoupled BC#1 dial (r=828..903) for top 3 BC#2 winners ===", flush=True)
    for idx, (d_rc8, p2, ch, r827, sl2, _, _) in enumerate(bc2_hits[:3]):
        active1 = {r0: dial_pads[r0] for r0 in ch}
        jc.restore_mutable(jp_gen, g, snap_350)
        for r in range(350, 828):
            g.step_game(active1.get(r, base_course[r]))
        snap_828 = jc.dump_mutable(jp_gen, g)
        # First get baseline pos at r=1075..1126 with NO tweak in 828..903
        for r in range(828, 1075):
            g.step_game(base_course[r])
        pos1075_base = s.pos

        # Find all dm < 3.0u single-frame tweaks in r=828..903 that change rng904!
        jc.restore_mutable(jp_gen, g, snap_828)
        for r in range(828, 904): g.step_game(base_course[r])
        r904_base = s.rng

        tweaks = []
        for rt in range(828, 904):
            p0 = base_course[rt]
            for sc in (0.5, 0.75, 0.0):
                pt = GamePad(p0.button, int(p0.stick_x * sc), int(p0.stick_y * sc))
                if pt == p0: continue
                jc.restore_mutable(jp_gen, g, snap_828)
                for r in range(828, 904):
                    g.step_game(pt if r == rt else base_course[r])
                if s.rng == r904_base:
                    continue
                r904_t = s.rng
                for r in range(904, 1075):
                    g.step_game(base_course[r])
                dm = math.dist(s.pos, pos1075_base)
                if dm < 4.0 and s.coins == 88 and s.red_coins == 7:
                    # Check BC#1 pos at r=1075 (spawns near (1822, 2560, -101)!)
                    bcs = [o["pos"] for o in jc.scan_jp_objects(s) if o["bhv"] == 0x7f5380 and o["slot"] != sl2]
                    if bcs:
                        p1 = bcs[0]
                        if p1[1] > 2450.0:
                            # Distance to US path segment (2219,-1024) -> (1277,1350)
                            # Closer to (2188, -754) is even better!
                            d_path = min(math.hypot(p1[0] - (2219 + t*(1277-2219)), p1[2] - (-1024 + t*(1350+1024))) for t in [i/20.0 for i in range(21)])
                            tweaks.append((d_path, dm, rt, sc, p1, r904_t))
        tweaks.sort(key=lambda x: x[0])
        print(f"  Winner #{idx} (BC#2 d_rc8={d_rc8:.1f}u @ {tuple(round(v,1) for v in p2)}): {len(tweaks)} on-deck BC#1 dials!", flush=True)
        for dp, dm, rt, sc, p1, r904t in tweaks[:6]:
            print(f"    BC#1 d_path={dp:5.1f}u dm={dm:.2f}u rt={rt} sc={sc} p1={tuple(round(v,1) for v in p1)} rng904=0x{r904t:04x}", flush=True)


if __name__ == "__main__":
    main()
