#!/usr/bin/env python3
"""Prove end-to-end V027 Family-D bridge (rel=1405 walk_south -> 1F East Boo -> East MGR Door -> verbatim 7310M MGR) on rng=0xba8d!"""
import ctypes
import math
import os
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3")
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C
from build_v027_in_mgr import steer_pad

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)
_, v026 = C.load_m64("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/v026.m64")
_, us_all = C.load_m64(C.US_M64)

# First: check if US 7310M MGR [u=36739..37559] (post East MGR Door!) replays 0.00u exact on JP!
# Advance JP to u=36572 (rel=1405) with US rng=0xba8d
gj = jp_gen.create_game()
for p in v026:
    gj.step_game(p)
gu = us_gen.create_game()
for i in range(34685):
    gu.step_game(us_all[i])
sess = C.LockstepSession(gu, 34685, gj, us_all, jp_pads_out=list(v026), prev_jp_btn=v026[-1].button, jp_gen=jp_gen)
while sess.u_idx < 35167:
    sess.step_once()
us_spawn_rng = sess.su.rng
ctypes.c_uint16.from_address(sess.sj.base + C.JP["gRandomSeed16"]).value = us_spawn_rng
while sess.u_idx < 36572:
    sess.step_once()  # rel=1405

sj = sess.sj
out = list(sess.jp_pads)
# 30f walk_south -> lands on 1F East Room floor at (2743, 0, 2169) with c=70!
for _ in range(30):
    p = GamePad(0, 0, 80)
    gj.step_game(p)
    out.append(p)
print(f"Landed 1F East Room rel={len(out)-50599}: pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) c={sj.coins} act=0x{sj.action:08x}")

# Stay on the SOUTH ledge (z >= 2150!) while approaching 1F East Boo (3275, 78, 2377) so Mario NEVER falls into the z < 2000 pit early!
for k in range(130):
    if sj.coins >= 75:
        break
    boo = [o for o in C.scan_jp_objects(sj) if o["bhv"] == 8352768 and abs(o["pos"][0] - 3200) < 550 and abs(o["pos"][1]) < 300]
    bcoin = [o for o in C.scan_jp_objects(sj) if o["bhv"] == 8344288 and abs(o["pos"][0] - 3200) < 650 and abs(o["pos"][1]) < 300]
    if bcoin:
        tx, tz, btn = bcoin[0]["pos"][0], max(2100.0, bcoin[0]["pos"][2]), 0
    elif boo and boo[0]["action"] in (0, 1):
        bx, by, bz = boo[0]["pos"]
        d = math.hypot(bx - sj.pos[0], bz - sj.pos[2])
        # Stay on z >= 2150 ledge, jump-kick Boo!
        if d < 170 and sj.pos[1] < 40 and sj.action == 0x04000440:
            btn = 0x8000
        elif d < 150 and sj.pos[1] > 40:
            btn = 0x4000
        else:
            btn = 0
        tx, tz = bx, max(2150.0, bz)
    else:
        tx, tz, btn = 3275.0, 2370.0, 0
    p = steer_pad(sj, tx, tz, btn)
    gj.step_game(p)
    out.append(p)
print(f"After 1F East Boo rel={len(out)-50599}: pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) c={sj.coins} act=0x{sj.action:08x}")

# Now jump/drop into the 1F East Room Shaft at (2800, 1823) -> glide down to (1800, 414) -> East MGR Door (1587, -2457, 205)!
for k in range(220):
    if sj.pos[1] > -100:
        # Jump toward (2800, 1823)
        btn = 0x8000 if (sj.action == 0x04000440 and sj.pos[2] < 2100) else 0
        p = steer_pad(sj, 2750.0, 1800.0, btn)
    elif sj.pos[1] > -2200:
        p = steer_pad(sj, 1750.0, 350.0, 0)
    else:
        p = steer_pad(sj, 1587.0, 205.0, 0)
    gj.step_game(p)
    out.append(p)
    if sj.action in (0x00001320, 0x00001321) and sj.pos[1] < -2000:
        print(f"HIT EAST MGR DOOR rel={len(out)-50599} (US @ 1525): pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) c={sj.coins}")
        break
while sj.action in (0x00001320, 0x00001321):
    gj.step_game(GamePad())
    out.append(GamePad())
print(f"POST EAST MGR DOOR rel={len(out)-50599} (US @ 1572): pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) c={sj.coins} cam={sj.lakitu_yaw} act=0x{sj.action:08x}")

# Now test verbatim LockstepSession from US u=36739 -> 37559 across w=0..25f waits!
gu3 = us_gen.create_game()
for i in range(36739):
    gu3.step_game(us_all[i])
us_c3 = C.dump_mutable(us_gen, gu3)
jp_c3 = C.dump_mutable(jp_gen, gj)
base_post = list(out)
g_t_jp = jp_gen.create_game()
g_t_us = us_gen.create_game()
for w in range(25):
    C.restore_mutable(jp_gen, g_t_jp, jp_c3)
    C.restore_mutable(us_gen, g_t_us, us_c3)
    out_w = list(base_post)
    for _ in range(w):
        g_t_jp.step_game(GamePad())
        out_w.append(GamePad())
    s2 = C.LockstepSession(g_t_us, 36739, g_t_jp, us_all, jp_pads_out=out_w, prev_jp_btn=out_w[-1].button, jp_gen=jp_gen)
    while s2.u_idx < 37559 and len(s2.jp_pads) < len(v026) + 3300:
        s2.step_once()
    df = len(s2.jp_pads) - len(v026) - (37559 - 34685)
    if s2.sj.stars >= 31 or w < 3:
        print(f"  w={w:2d}f: df={df:+4d} st={s2.sj.stars} c={s2.sj.coins} lvl={s2.sj.level}.{s2.sj.area} bbh=0x{s2.sj.course_stars[4]:02x} d={math.dist(s2.sj.pos, s2.su.pos):.1f}")
    if s2.sj.stars >= 32 and s2.sj.level == 26:
        print(f"  >>> END-TO-END V027 FAMILY-D BRIDGE PASS AT df={df:+d}f!! <<<")
        break
