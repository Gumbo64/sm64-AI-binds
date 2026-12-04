#!/usr/bin/env python3
"""Scan ALL dust-dial frames across r=150..825 on V014 seed_v014_rel1075.m64
to find a ZERO-COST real controller sequence where:
  1. BC#2 (spawns at r=827) lands within <220u of RC#8 (1277, 2600, 1350) -> enables EXACT US 4-frame
     RC#8 -> BC#2 single-cutscene overlap (-115f cutscene cancelled!!), AND
  2. BC#1 (spawns at r=904) stays on y=2560 deck near Mario's path!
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
    snaps = {}
    pos_at = {}
    rng_at = {}
    for r in range(1135):
        if r in (150, 250, 350, 450, 550, 650, 750, 827, 828):
            snaps[r] = jc.dump_mutable(jp_gen, g)
        pos_at[r] = s.pos
        rng_at[r] = s.rng
        g.step_game(base_course[r])
    base_pos827 = pos_at[827]
    base_rng827 = rng_at[827]
    base_pos1075 = pos_at[1075]
    print(f"Baseline r=827: pos={tuple(round(x,1) for x in base_pos827)} rng=0x{base_rng827:04x}", flush=True)

    # Phase 1: Scan r=150..825 for ALL single-frame tweaks that change rng827 with dm(r=827) < 3.0u and intact coins!
    # Use block snapshots every 100f so scanning 675 frames takes only ~8s!
    dial_list = []
    for blk in (150, 250, 350, 450, 550, 650, 750):
        hi = min(826, blk + 100)
        jc.restore_mutable(jp_gen, g, snaps[blk])
        blk_snaps = {}
        for r in range(blk, hi):
            blk_snaps[r] = jc.dump_mutable(jp_gen, g)
            g.step_game(base_course[r])
        for rt in range(blk, hi):
            p0 = base_course[rt]
            for tag, pt in [
                ("sc05", GamePad(p0.button, int(p0.stick_x * 0.5), int(p0.stick_y * 0.5))),
                ("sc075", GamePad(p0.button, int(p0.stick_x * 0.75), int(p0.stick_y * 0.75))),
                ("zero", GamePad(p0.button, 0, 0)),
                ("Z", GamePad(p0.button ^ jc.Z_TRIG, p0.stick_x, p0.stick_y)),
            ]:
                if pt == p0: continue
                jc.restore_mutable(jp_gen, g, blk_snaps[rt])
                jg_ok = True
                # Check immediate 5-frame rng/pos shift first (fast reject!)
                g.step_game(pt)
                for r in range(rt + 1, min(rt + 6, 827)):
                    g.step_game(base_course[r])
                if s.rng == rng_at[min(rt + 6, 827)]:
                    continue
                if math.dist(s.pos, pos_at[min(rt + 6, 827)]) > 8.0:
                    continue
                # Continue to r=827
                for r in range(min(rt + 6, 827), 827):
                    g.step_game(base_course[r])
                if s.rng != base_rng827 and s.coins == 64 and s.red_coins == 3 and math.dist(s.pos, base_pos827) < 3.5:
                    dial_list.append((rt, tag, pt, s.rng, math.dist(s.pos, base_pos827)))
                    break  # 1 clean tweak per frame rt is plenty!
    print(f"Phase 1 ({time.time()-t0:.1f}s): found {len(dial_list)} clean dust-dial frames across r=150..825!", flush=True)
    for row in dial_list[:15]:
        print(f"  r={row[0]} {row[1]} dm={row[4]:.2f}u rng827=0x{row[3]:04x}", flush=True)

    # Phase 2: Sample 600 subsets from dial_list -> find BC#2 within <250u of RC#8 (1277, 2600, 1350) (or c=100 verbatim!)
    rng = random.Random(2026)
    seen = set()
    winners = []
    # Always test all singletons + random subsets of size 2..min(14, len)
    trials = [[i] for i in range(len(dial_list))]
    for t in range(550):
        k = rng.randint(2, min(14, max(2, len(dial_list))))
        trials.append(sorted(rng.sample(range(len(dial_list)), k)))

    for idxs in trials:
        active = {dial_list[i][0]: dial_list[i][2] for i in idxs}
        first_r = min(active.keys())
        start_blk = max(b for b in (150, 250, 350, 450, 550, 650, 750) if b <= first_r)
        jc.restore_mutable(jp_gen, g, snaps[start_blk])
        for r in range(start_blk, 827):
            g.step_game(active.get(r, base_course[r]))
        r827 = s.rng
        if r827 in seen or s.coins != 64 or s.red_coins != 3 or math.dist(s.pos, base_pos827) > 8.0:
            continue
        seen.add(r827)
        # Step to r=828 to grab BC#2 slot
        g.step_game(base_course[827])
        bc2_sl = None
        for o in jc.scan_jp_objects(s):
            if o["bhv"] == 0x7f5380 and math.hypot(o["pos"][0] - 689, o["pos"][2] - 1845) < 120:
                bc2_sl = o["slot"]
                break
        if bc2_sl is None:
            continue
        # Step to r=1132 (past US RC#8 1126 + BC#2 1130!)
        for r in range(828, 1133):
            g.step_game(base_course[r])
        if s.level != 24 or s.red_coins < 7:
            continue
        bcs = {o["slot"]: o["pos"] for o in jc.scan_jp_objects(s) if o["bhv"] == 0x7f5380}
        if s.coins >= 100 and s.red_coins == 8:
            print(f"  *** JACKPOT VERBATIM c=100 rc=8!! rng827=0x{r827:04x} chosen={[dial_list[i][0] for i in idxs]} ***", flush=True)
            winners.append((0.0, s.coins, None, r827, [dial_list[i][0] for i in idxs], bcs))
            break
        if bc2_sl in bcs:
            p2 = bcs[bc2_sl]
            d_rc8 = math.hypot(p2[0] - 1277.0, p2[2] - 1350.0)
            if p2[1] > 2350.0:
                # Also check BC#1 if present!
                other = [pos for sl, pos in bcs.items() if sl != bc2_sl and pos[1] > 2350.0]
                bc1_ok = (s.coins >= 93) or bool(other)
                winners.append((d_rc8 + (0.0 if bc1_ok else 1000.0), s.coins, p2, r827, [dial_list[i][0] for i in idxs], other))
                if d_rc8 < 450.0:
                    print(f"  GREAT BC#2!! d_rc8={d_rc8:5.1f}u p2={tuple(round(x,1) for x in p2)} c={s.coins} bc1_ok={bc1_ok} other={other} rng827=0x{r827:04x} ch={[dial_list[i][0] for i in idxs]}", flush=True)
        elif s.coins >= 95:
            # BC#2 was auto-collected on US path!!
            other = [pos for sl, pos in bcs.items() if pos[1] > 2350.0]
            winners.append((50.0 + (0.0 if other else 1000.0), s.coins, (1338, 2448, 1423), r827, [dial_list[i][0] for i in idxs], other))
            print(f"  AUTO-COLLECTED BC#2 (c={s.coins})!! other={other} rng827=0x{r827:04x} ch={[dial_list[i][0] for i in idxs]}", flush=True)

    winners.sort(key=lambda x: x[0])
    print(f"\nPhase 2 done in {time.time()-t0:.1f}s: {len(seen)} unique rng827s, {len(winners)} on-deck BC#2 hits! Top 10:", flush=True)
    for row in winners[:10]:
        print("  ", row[0], "c=", row[1], "p2=", row[2], "rng=", hex(row[3]), "ch=", row[4], "other=", row[5], flush=True)


if __name__ == "__main__":
    main()
