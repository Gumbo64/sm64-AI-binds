#!/usr/bin/env python3
"""Quick 10s scan: (1) Courtyard 0..40f wait/toggles before BBH entry -> coin count at rel=1460!
   (2) Trapdoor drop at rel=1445..1470 on JP to land in room underneath (y~30) -> Merry-Go-Round!"""
import math
import os
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

hdr, v026_pads = C.load_m64("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/v026.m64")
_, us_all = C.load_m64(C.US_M64)

# Get baseline Courtyard pads from v026.m64 (50113) to BBH entry (u=35167) and full V027 to u=36583 (rel=1460)
g_jp = jp_gen.create_game()
for p in v026_pads:
    g_jp.step_game(p)
snap_26 = bytes(g_jp.memory.read(g_jp.store, 0, g_jp.memory.data_len(g_jp.store)))

g_us = us_gen.create_game()
for i in range(34685):
    g_us.step_game(us_all[i])

base_court = []
sess = C.LockstepSession(g_us, 34685, g_jp, us_all, jp_pads_out=base_court, prev_jp_btn=v026_pads[-1].button, jp_gen=jp_gen)
while sess.u_idx < 35167:
    sess.step_once()
snap_bbh = bytes(g_jp.memory.read(g_jp.store, 0, g_jp.memory.data_len(g_jp.store)))
us_entry_rng = sess.su.rng

# Collect baseline BBH pads u=35167..36583 (rel=44..1460)
bbh_prefix = []
while sess.u_idx < 36583:
    sess.step_once()
    bbh_prefix.append(sess.jp_pads[-1])
# Wait: sess.jp_pads was base_court! Slice!
bbh_1460 = base_court[len(base_court) - (36583 - 35167):]
base_court = base_court[:len(base_court) - (36583 - 35167)]
print(f"base_court={len(base_court)}f, bbh_1460={len(bbh_1460)}f, us_entry_rng=0x{us_entry_rng:04x}")

# Check where in base_court Mario is idle/waiting or controllable before entering BBH!
gj = jp_gen.create_game()
sj = C.FastState(gj, C.JP)
gj.memory.write(gj.store, snap_26, 0)
for i, p in enumerate(base_court):
    gj.step_game(p)
    if i % 30 == 0 or (sj.level == 4 and i > 400):
        print(f"  court[{i:3d}] lvl={sj.level}.{sj.area} pos=({sj.pos[0]:6.0f},{sj.pos[1]:4.0f},{sj.pos[2]:6.0f}) act=0x{sj.action:08x} rng=0x{sj.rng:04x} pad=({p.button},{p.stick_x},{p.stick_y})")
        if sj.level == 4:
            break

# Test inserting w=0..35 neutral wait frames at the first ACT_IDLE (or ACT_WALKING) in Courtyard, OR waiting on act select screen!
# Wait: let's see what happens if we wait w frames on Act Select (100% 0.00u position preserving!)!
act_sel_idx = None
gj.memory.write(gj.store, snap_26, 0)
for i, p in enumerate(base_court):
    gj.step_game(p)
    if sj.act_select and act_sel_idx is None:
        act_sel_idx = i
print("act_select starts at base_court idx:", act_sel_idx)

if act_sel_idx is not None:
    best_c = (0, 0, 0)
    for w in range(0, 45):
        mod = base_court[:act_sel_idx + 10] + [C.NEUTRAL_PAD] * w + base_court[act_sel_idx + 10:]
        gj.memory.write(gj.store, snap_26, 0)
        for p in mod:
            gj.step_game(p)
        if sj.level != 4 or sj.area != 1:
            continue
        ent_rng = sj.rng
        for p in bbh_1460:
            gj.step_game(p)
        if sj.coins > best_c[0]:
            best_c = (sj.coins, w, ent_rng)
        if sj.coins >= 58 or ent_rng == us_entry_rng:
            print(f"  [ACT_SEL WAIT w={w:2d}] ent_rng=0x{ent_rng:04x} -> c@1460={sj.coins} rc={sj.red_coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
    print(f"Best act_select wait (0..44f): coins={best_c[0]} at w={best_c[1]}f (ent_rng=0x{best_c[2]:04x})")
