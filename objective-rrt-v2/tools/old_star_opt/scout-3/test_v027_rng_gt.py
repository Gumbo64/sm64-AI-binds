#!/usr/bin/env python3
"""Test V027 hypothesis: (1) does matching entry RNG give 68/68 coins? (2) why does rel=1461 land at y=787.2? (3) can a tiny tweak at rel=1455..1460 clear rel=1461 and finish 100c+S2?"""
import math
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

_, v026_pads = C.load_m64("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/v026.m64")
_, us_all = C.load_m64(C.US_M64)

# Step JP to V027 BBH entry (u=35167) using LockstepSession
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

print(f"At u={sess.u_idx} j={len(sess.jp_pads)}: JP rng=0x{sess.sj.rng:04x} gt={sess.sj.gt} | US rng=0x{sess.su.rng:04x} gt={sess.su.gt}")
us_entry_rng = sess.su.rng
us_entry_gt = sess.su.gt
snap_jp = g_jp.save_savestate() if hasattr(g_jp, "save_savestate") else bytes(g_jp.memory.read(g_jp.store, 0, g_jp.memory.data_len(g_jp.store)))
snap_us = g_us.save_savestate() if hasattr(g_us, "save_savestate") else bytes(g_us.memory.read(g_us.store, 0, g_us.memory.data_len(g_us.store)))

for match_rng, match_gt in [(True, False), (False, True), (True, True)]:
    gj = jp_gen.create_game()
    if hasattr(gj, "load_savestate"):
        gj.load_savestate(snap_jp)
    else:
        gj.memory.write(gj.store, snap_jp, 0)
    gu = us_gen.create_game()
    if hasattr(gu, "load_savestate"):
        gu.load_savestate(snap_us)
    else:
        gu.memory.write(gu.store, snap_us, 0)
    sj = C.FastState(gj, C.JP)
    su = C.FastState(gu, C.US)
    import ctypes
    if match_rng:
        ctypes.c_uint16.from_address(sj.base + C.JP["gRandomSeed16"]).value = us_entry_rng
    if match_gt:
        ctypes.c_uint32.from_address(sj.base + C.JP["gGlobalTimer"]).value = us_entry_gt
    s2 = C.LockstepSession(gu, 35167, gj, us_all, jp_pads_out=[], prev_jp_btn=jp_out[-1].button, jp_gen=jp_gen)
    first_diff = None
    while s2.u_idx < 37559:
        s2.step_once()
        d = math.dist(s2.sj.pos, s2.su.pos)
        if d > 0.5 and first_diff is None:
            first_diff = (s2.u_idx - 35123, d, s2.sj.pos, s2.su.pos, hex(s2.sj.action), hex(s2.su.action), s2.sj.coins, s2.su.coins)
    print(f"match_rng={str(match_rng):5s} match_gt={str(match_gt):5s}: end st={s2.sj.stars} c={s2.sj.coins} rc={s2.sj.red_coins} bbh=0x{s2.sj.course_stars[4]:02x} lvl={s2.sj.level}.{s2.sj.area} first_diff={first_diff}")
