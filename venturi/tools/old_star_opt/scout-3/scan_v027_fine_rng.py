#!/usr/bin/env python3
"""Check how easily Courtyard +-1..+-3 stick wiggles OR early-BBH (rel=44..200) dust/wiggles recover the 5 missed Boos (+25c -> 68c) in V027!"""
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
act_tail = base_court[enter_42:]
pre_base = base_court[:enter_42 + 5]

# Save state at court[240]
gj.memory.write(gj.store, snap_26, 0)
for p in pre_base[:240]:
    gj.step_game(p)
snap_240 = bytes(gj.memory.read(gj.store, 0, gj.memory.data_len(gj.store)))

# First check WHY court[240..390] missed Boo Cage: print mario action/pos/button from 240..395 every 10f
gj.memory.write(gj.store, snap_240, 0)
for i in range(len(pre_base) - 240):
    p = pre_base[240 + i]
    gj.step_game(p)
    if i % 15 == 0 or (sj.level == 4):
        print(f"  c[{240+i:3d}] lvl={sj.level}.{sj.area} pos=({sj.pos[0]:6.0f},{sj.pos[1]:4.0f},{sj.pos[2]:6.0f}) act=0x{sj.action:08x} rng=0x{sj.rng:04x} pad=({p.button},{p.stick_x},{p.stick_y})")
        if sj.level == 4:
            break

# Test +-1, +-2, +-3 on court[240..395] (focus on airborne/cutscene/jump frames 280..395 where small stick doesn't miss Boo Cage!)
rngs = {}
tail_base = pre_base[240:]
for f in range(0, min(155, len(tail_base)), 2):
    orig = tail_base[f]
    for dx, dy in [(1,0),(-1,0),(0,1),(0,-1),(2,0),(-2,0),(0,2),(0,-2),(5,0),(-5,0),(0,5),(0,-5),(15,0),(0,15)]:
        mod = list(tail_base)
        mod[f] = GamePad(orig.button, max(-128, min(127, orig.stick_x + dx)), max(-128, min(127, orig.stick_y + dy)))
        gj.memory.write(gj.store, snap_240, 0)
        used = []
        hit = False
        for p in mod:
            gj.step_game(p); used.append(p)
            if sj.level == 4 and sj.area == 2:
                hit = True; break
        if not hit:
            continue
        for p in act_tail:
            gj.step_game(p); used.append(p)
        if sj.level == 4 and sj.area == 1:
            r = sj.rng
            if r not in rngs:
                rngs[r] = (len(used) + 240 - n_court, pre_base[:240] + used, f"f={240+f} ({dx},{dy})")
print(f"Found {len(rngs)} distinct BBH entry RNGs from court[240..395]!")
best = []
for r, (df, full_c, desc) in rngs.items():
    gj.memory.write(gj.store, snap_26, 0)
    for p in full_c: gj.step_game(p)
    for p in bbh_1460: gj.step_game(p)
    if sj.level == 4 and sj.area == 1:
        best.append((sj.coins, -abs(df), df, r, sj.red_coins, desc, full_c))
best.sort(reverse=True)
for x in best[:10]:
    print(f"  coins={x[0]:2d} rc={x[4]} df={x[2]:+d} rng=0x{x[3]:04x} ({x[5]})")
if best and best[0][0] > 43:
    c, _, df, r, rc, desc, full_c = best[0]
    p1445 = os.path.join(OUT_DIR, f"v027_highc_{c}_df{df}_rel1445.m64")
    C.save_m64(p1445, hdr, v026_pads + full_c + bbh_1460[:-15])
    print(f"SAVED HIGHER-COIN PREFIX: {p1445} (c={c}, rc={rc}, df={df:+d})!")
