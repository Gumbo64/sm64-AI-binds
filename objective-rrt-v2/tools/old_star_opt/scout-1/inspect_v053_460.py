#!/usr/bin/env python3
"""Inspect what happens at rel=452..470 in V053 + upgrade rolling-horizon beam to handle wider steers, A-button shifts, and track all the way to Volcano!"""
import sys, math, time
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

hdr_j, pads_j = C.load_m64(f'{BASE}/tools/jp_port/chain/v052.m64')
hdr_u, pads_u = C.load_m64(C.US_M64)

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pads_j: gj.step_game(p)
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(65947): gu.step_game(pads_u[i])

spawn_u = 66234
# Print US trajectory rel=450..480 so we see what trick/platform is there!
for i in range(65947, spawn_u + 485):
    gu.step_game(pads_u[i])
    rel = i - spawn_u
    if 448 <= rel <= 480:
        up = pads_u[i]
        print(f'  US rel={rel:3d} pad=({up.button:04x},{up.stick_x:4d},{up.stick_y:4d}) pos=({su.pos[0]:7.1f},{su.pos[1]:5.1f},{su.pos[2]:6.1f}) fv={su.fvel:5.1f} yaw={su.yaw:6d} c={su.coins:2d} act=0x{su.action:08x}')
