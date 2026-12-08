#!/usr/bin/env python3
"""Check which 1-frame tweaks in rel=0..826 (and rel=828..903) keep Mario's trajectory INTACT
(rc==8 at rel=1140!) while changing rng827 / rng904 -> then immediately solve Stage 1 + Stage 2 + Stage 3!
"""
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


def get_p2_bcs(s):
    return [(o["slot"], o["pos"][0], o["pos"][1], o["pos"][2])
            for o in jc.scan_jp_objects(s)
            if o["bhv"] == 0x7f5380 and o["pos"][0] < 2400 and o["pos"][2] > 600]


def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, seed1075 = jc.load_m64(os.path.join(WORK, "seed_v014_rel1075.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    us_entry = 18160 + 296
    jp_entry = len(v13) + 304  # 18800 (304f = +8f hub)
    u_post16_rel = 1347

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for i in range(jp_entry):
        g.step_game(seed1075[i])
    base_pads = list(seed1075[jp_entry:]) + [us_pads[us_entry + r] for r in range(1075, 1600)]

    # Build snapshot grid every 20f from rel=0..820
    s_grid = {}
    base_pos = {}
    for r in range(1145):
        if r <= 820 and r % 20 == 0:
            s_grid[r] = jc.dump_mutable(jp_gen, g)
        if r in (827, 904, 1140):
            base_pos[r] = s.pos
        g.step_game(base_pads[r])
    print(f"Baseline rel=1140: c={s.coins} rc={s.red_coins} pos={tuple(round(v,1) for v in s.pos)}", flush=True)

    # First: check which frames in rel=0..826 accept small perturbations (stick or C/L/R/B/Z) WITHOUT losing rc==8!
    # Wait: test C-buttons (C_UP, C_DOWN, C_LEFT, C_RIGHT), L_TRIG, R_TRIG, tiny stick +/-1..+/-8, half, zero!
    # Wait: C_LEFT/C_RIGHT rotates camera, which might change Mario's steering; stick +/-1..+/-4 on ground frames changes dust RNG with tiny pos delta!
    # Even better: check frames in rel=0..826 where changing stick by (+/-1,+/-2,+/-4,+/-8,half) changes rng827 AND keeps |pos(827)-base(827)| < 8u!
    perts = [
        ("dx+1", 1, 0), ("dx-1", -1, 0), ("dy+1", 0, 1), ("dy-1", 0, -1),
        ("dx+3", 3, 0), ("dx-3", -3, 0), ("dy+3", 0, 3), ("dy-3", 0, -3),
        ("dx+8", 8, 0), ("dx-8", -8, 0), ("dy+8", 0, 8), ("dy-8", 0, -8),
        ("half", 999, 0),
    ]

    # Wait: we can ALSO check 0-displacement tweaks in rel=0..826 by testing at rel=827: d_m827 < 12u!
    # Check rel=500..825 first (fast!), then rel=100..500 if needed!
    seen_rng827 = set()
    safe_s1 = []
    stage1_hits = []
    for r0 in range(500, 826, 2):
        g0 = (r0 // 20) * 20
        jc.restore_mutable(jp_gen, g, s_grid[g0])
        for r in range(g0, r0):
            g.step_game(base_pads[r])
        sn_r0 = jc.dump_mutable(jp_gen, g)
        p_orig = base_pads[r0]
        for pname, ddx, ddy in perts:
            if ddx == 999:
                p_mod = GamePad(p_orig.button, p_orig.stick_x // 2, p_orig.stick_y // 2)
            else:
                sx = max(-128, min(127, p_orig.stick_x + ddx))
                sy = max(-128, min(127, p_orig.stick_y + ddy))
                p_mod = GamePad(p_orig.button, sx, sy)
            if p_mod.stick_x == p_orig.stick_x and p_mod.stick_y == p_orig.stick_y:
                continue
            jc.restore_mutable(jp_gen, g, sn_r0)
            g.step_game(p_mod)
            for r in range(r0 + 1, 827):
                g.step_game(base_pads[r])
            dm = math.dist(s.pos, base_pos[827])
            if dm > 25.0:
                continue
            rng827 = s.rng
            if rng827 in seen_rng827:
                continue
            seen_rng827.add(rng827)
            safe_s1.append((r0, pname, dm))
            # Check P2 at rel=980!
            for r in range(827, 980):
                g.step_game(base_pads[r])
            bcs = get_p2_bcs(s)
            if not bcs:
                continue
            bc = min(bcs, key=lambda b: math.hypot(b[1] - 1338.0, b[3] - 1423.0))
            d_t = math.hypot(bc[1] - 1338.0, bc[3] - 1423.0)
            if bc[2] > 2450 and d_t < 320:
                for r in range(980, 1140):
                    g.step_game(base_pads[r])
                print(f"  NEAR P2! r0={r0} {pname} dm827={dm:.1f} d_p2={d_t:.1f} -> rel1140 c={s.coins} rc={s.red_coins} pos={tuple(round(v,1) for v in s.pos)}", flush=True)
                if s.coins >= 95 and s.red_coins == 8:
                    stage1_hits.append((r0, pname, p_mod, hex(rng827), s.coins, round(dm, 2), round(d_t, 1)))
    print(f"Stage 1 (rel=500..825) in {time.time()-t0:.1f}s: {len(safe_s1)} safe unique rng827, {len(stage1_hits)} P2+RC8 hits!", flush=True)
    if not stage1_hits:
        # Also scan rel=100..500!
        for r0 in range(100, 500, 3):
            g0 = (r0 // 20) * 20
            jc.restore_mutable(jp_gen, g, s_grid[g0])
            for r in range(g0, r0):
                g.step_game(base_pads[r])
            sn_r0 = jc.dump_mutable(jp_gen, g)
            p_orig = base_pads[r0]
            for pname, ddx, ddy in perts[:8]:
                sx = max(-128, min(127, p_orig.stick_x + ddx))
                sy = max(-128, min(127, p_orig.stick_y + ddy))
                p_mod = GamePad(p_orig.button, sx, sy)
                if p_mod.stick_x == p_orig.stick_x and p_mod.stick_y == p_orig.stick_y:
                    continue
                jc.restore_mutable(jp_gen, g, sn_r0)
                g.step_game(p_mod)
                for r in range(r0 + 1, 827):
                    g.step_game(base_pads[r])
                dm = math.dist(s.pos, base_pos[827])
                if dm > 25.0:
                    continue
                rng827 = s.rng
                if rng827 in seen_rng827:
                    continue
                seen_rng827.add(rng827)
                safe_s1.append((r0, pname, dm))
                for r in range(827, 980):
                    g.step_game(base_pads[r])
                bcs = get_p2_bcs(s)
                if not bcs:
                    continue
                bc = min(bcs, key=lambda b: math.hypot(b[1] - 1338.0, b[3] - 1423.0))
                d_t = math.hypot(bc[1] - 1338.0, bc[3] - 1423.0)
                if bc[2] > 2450 and d_t < 320:
                    for r in range(980, 1140):
                        g.step_game(base_pads[r])
                    print(f"  NEAR P2 (early)! r0={r0} {pname} dm827={dm:.1f} d_p2={d_t:.1f} -> rel1140 c={s.coins} rc={s.red_coins}", flush=True)
                    if s.coins >= 95 and s.red_coins == 8:
                        stage1_hits.append((r0, pname, p_mod, hex(rng827), s.coins, round(dm, 2), round(d_t, 1)))
        print(f"Stage 1 (+early) in {time.time()-t0:.1f}s: {len(safe_s1)} safe unique rng827, {len(stage1_hits)} P2+RC8 hits!", flush=True)


if __name__ == "__main__":
    main()
