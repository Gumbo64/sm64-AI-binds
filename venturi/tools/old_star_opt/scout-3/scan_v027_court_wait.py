#!/usr/bin/env python3
"""Scan Courtyard idle waits w=0..50 at court[240] (ACT_IDLE) to get high-coin (63-68c) V027 prefix at rel=1460!"""
import os
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

OUT_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3"
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

hdr, v026_pads = C.load_m64("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/v026.m64")
_, us_all = C.load_m64(C.US_M64)

g_jp = jp_gen.create_game()
for p in v026_pads:
    g_jp.step_game(p)
snap_26 = bytes(g_jp.memory.read(g_jp.store, 0, g_jp.memory.data_len(g_jp.store)))

g_us = us_gen.create_game()
for i in range(34685):
    g_us.step_game(us_all[i])

all_court_bbh = []
sess = C.LockstepSession(g_us, 34685, g_jp, us_all, jp_pads_out=all_court_bbh, prev_jp_btn=v026_pads[-1].button, jp_gen=jp_gen)
while sess.u_idx < 35167:
    sess.step_once()
n_court = len(all_court_bbh)
while sess.u_idx < 36583:
    sess.step_once()

base_court = all_court_bbh[:n_court]
bbh_1460 = all_court_bbh[n_court:]

# Find exact first ACT_IDLE in base_court
gj = jp_gen.create_game()
sj = C.FastState(gj, C.JP)
gj.memory.write(gj.store, snap_26, 0)
idle_idx = None
for i, p in enumerate(base_court):
    gj.step_game(p)
    if sj.action == C.ACT_IDLE and idle_idx is None:
        idle_idx = i
print(f"First ACT_IDLE in Courtyard: idx={idle_idx}, n_court={n_court}, bbh_1460={len(bbh_1460)}")

# Scan w = 0..60 neutral frames at idle_idx AND check coins @ rel=1460!
best = []
for w in range(0, 61):
    mod_court = base_court[:idle_idx] + [C.NEUTRAL_PAD] * w + base_court[idle_idx:]
    gj.memory.write(gj.store, snap_26, 0)
    for p in mod_court:
        gj.step_game(p)
    if sj.level != 4 or sj.area != 1:
        continue
    ent_rng = sj.rng
    for p in bbh_1460:
        gj.step_game(p)
    if sj.level == 4 and sj.area == 1:
        best.append((sj.coins, -w, w, ent_rng, sj.red_coins, sj.pos))
        if sj.coins >= 58:
            print(f"  HIT w={w:2d}f: ent_rng=0x{ent_rng:04x} -> coins@1460={sj.coins:2d} rc={sj.red_coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})")

best.sort(reverse=True)
print("\nTop 10 Courtyard waits (by coins@1460, then smallest w):")
for c, _, w, r, rc, pos in best[:10]:
    print(f"  w={w:2d}f: coins={c:2d} rc={rc} ent_rng=0x{r:04x} pos=({pos[0]:.0f},{pos[1]:.0f},{pos[2]:.0f})")

# Save the best prefix seed (stopping right at rel=1445 on top of tilting platform, OR rel=1460)
if best:
    top_c, _, top_w, top_r, top_rc, _ = best[0]
    mod_court = base_court[:idle_idx] + [C.NEUTRAL_PAD] * top_w + base_court[idle_idx:]
    # Save both rel=1445 (15f before jump on tilting trap) and rel=1460!
    seed_1445 = v026_pads + mod_court + bbh_1460[:-15]
    seed_1460 = v026_pads + mod_court + bbh_1460
    p1445 = os.path.join(OUT_DIR, f"v027_prefix_w{top_w}_c{top_c}_rel1445.m64")
    p1460 = os.path.join(OUT_DIR, f"v027_prefix_w{top_w}_c{top_c}_rel1460.m64")
    C.save_m64(p1445, hdr, seed_1445)
    C.save_m64(p1460, hdr, seed_1460)
    print(f"Saved best prefix seeds: {p1445} ({len(seed_1445)}f) and {p1460} ({len(seed_1460)}f)")
