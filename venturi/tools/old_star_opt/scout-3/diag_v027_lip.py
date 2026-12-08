#!/usr/bin/env python3
"""Inspect rel=1445..1475 of V027 and test 1-3f jump/stick fixes to clear the 4.3u JP floor lip and rejoin US!"""
import ctypes
import math
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

_, v026_pads = C.load_m64("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/v026.m64")
_, us_all = C.load_m64(C.US_M64)

g_jp = jp_gen.create_game()
for p in v026_pads:
    g_jp.step_game(p)
g_us = us_gen.create_game()
for i in range(34685):
    g_us.step_game(us_all[i])

jp_out = list(v026_pads)
sess = C.LockstepSession(g_us, 34685, g_jp, us_all, jp_pads_out=jp_out, prev_jp_btn=v026_pads[-1].button, jp_gen=jp_gen)
while sess.u_idx < 35167:
    sess.step_once()

# Match entry RNG for isolating the rel=1461 lip fix (will dial via real Courtyard inputs next!)
us_rng = sess.su.rng
ctypes.c_uint16.from_address(sess.sj.base + C.JP["gRandomSeed16"]).value = us_rng

# Advance to u=36565 (rel=1442)
while sess.u_idx < 36565:
    sess.step_once()

snap_jp = bytes(g_jp.memory.read(g_jp.store, 0, g_jp.memory.data_len(g_jp.store)))
snap_us = bytes(g_us.memory.read(g_us.store, 0, g_us.memory.data_len(g_us.store)))
u_snap = sess.u_idx
prev_btn_snap = sess.prev_jp_btn

# Print exact frames u=36565..36595 (rel=1442..1472)
print("=== Frames u=36565..36595 (rel=1442..1472) ===")
for k in range(30):
    u = sess.u_idx
    p = us_all[u]
    sess.step_once()
    sj, su = sess.sj, sess.su
    d = math.dist(sj.pos, su.pos)
    print(f"u={u} (rel={u-35123}) pad=({p.button:5d},{p.stick_x:4d},{p.stick_y:4d}) d={d:5.1f} JP=({sj.pos[0]:6.1f},{sj.pos[1]:5.1f},{sj.pos[2]:6.1f},0x{sj.action:08x}) US=({su.pos[0]:6.1f},{su.pos[1]:5.1f},{su.pos[2]:6.1f},0x{su.action:08x})")
