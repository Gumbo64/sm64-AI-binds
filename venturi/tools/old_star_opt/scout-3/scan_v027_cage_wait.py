#!/usr/bin/env python3
"""Scan waiting/dusting w=0..120f at c[360] (right next to the STATIONARY fallen Boo Cage in Courtyard 26.1!)
   then diving into the cage -> find a 63-68c BBH entry RNG for V027!"""
import math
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

all_pads = []
sess = C.LockstepSession(g_us, 34685, g_jp, us_all, jp_pads_out=all_pads, prev_jp_btn=v026_pads[-1].button, jp_gen=jp_gen)
while sess.u_idx < 35167:
    sess.step_once()
n_court = len(all_pads)
while sess.u_idx < 36583:
    sess.step_once()

base_court = all_pads[:n_court]
bbh_1460 = all_pads[n_court:]

gj = jp_gen.create_game()
sj = C.FastState(gj, C.JP)
gj.memory.write(gj.store, snap_26, 0)
enter_42 = None
for i, p in enumerate(base_court):
    gj.step_game(p)
    if sj.level == 4 and sj.area == 2 and enter_42 is None:
        enter_42 = i
    if 350 <= i <= 390:
        if i % 3 == 0:
            print(f"  c[{i:3d}] pos=({sj.pos[0]:6.0f},{sj.pos[1]:4.0f},{sj.pos[2]:6.0f}) act=0x{sj.action:08x} rng=0x{sj.rng:04x} pad=({p.button},{p.stick_x},{p.stick_y})")

act_tail = base_court[enter_42:]
pre_360 = base_court[:360]
post_360 = base_court[360:enter_42 + 5]

# Save snap at c[360]
gj.memory.write(gj.store, snap_26, 0)
for p in pre_360:
    gj.step_game(p)
snap_360 = bytes(gj.memory.read(gj.store, 0, gj.memory.data_len(gj.store)))

# Test waiting w=0..150 neutral frames at c[360], THEN playing post_360 (which walks right into the stationary Boo Cage!)
rngs = {}
for w in range(0, 150):
    gj.memory.write(gj.store, snap_360, 0)
    used = []
    for _ in range(w):
        gj.step_game(C.NEUTRAL_PAD)
        used.append(C.NEUTRAL_PAD)
    hit = False
    for p in post_360:
        gj.step_game(p)
        used.append(p)
        if sj.level == 4 and sj.area == 2:
            hit = True
            break
    if not hit:
        continue
    for p in act_tail:
        gj.step_game(p)
        used.append(p)
    if sj.level == 4 and sj.area == 1:
        r = sj.rng
        if r not in rngs:
            rngs[r] = (w, pre_360 + used)

print(f"\nFound {len(rngs)} distinct BBH entry RNGs from waiting w=0..149 at c[360]!")
results = []
for r, (w, full_c) in rngs.items():
    gj.memory.write(gj.store, snap_26, 0)
    for p in full_c:
        gj.step_game(p)
    for p in bbh_1460:
        gj.step_game(p)
    if sj.level == 4 and sj.area == 1:
        results.append((sj.coins, -w, w, r, sj.red_coins, sj.pos, full_c))
        if sj.coins >= 58:
            print(f"  HOT HIT w={w:3d}f: ent_rng=0x{r:04x} -> coins@1460={sj.coins:2d} rc={sj.red_coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})")

results.sort(reverse=True)
print("\nTop 10 by coins@1460:")
for c, _, w, r, rc, pos, _ in results[:10]:
    print(f"  w={w:3d}f: coins={c:2d} rc={rc} ent_rng=0x{r:04x} pos=({pos[0]:.0f},{pos[1]:.0f},{pos[2]:.0f})")

if results and results[0][0] >= 53:
    c, _, w, r, rc, pos, full_c = results[0]
    p1445 = os.path.join(OUT_DIR, f"v027_cagewait_w{w}_c{c}_rel1445.m64")
    C.save_m64(p1445, hdr, v026_pads + full_c + bbh_1460[:-15])
    print(f"SAVED {p1445} ({len(v026_pads)+len(full_c)+len(bbh_1460)-15}f, c={c}, rc={rc}, w={w}f)!")
