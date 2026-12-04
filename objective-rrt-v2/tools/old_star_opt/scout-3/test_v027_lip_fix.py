#!/usr/bin/env python3
"""Test holding A 1-3 extra frames on u=36574..36576 (and tiny dive/landing timing tweaks) to clear V027's 4.3u JP lip!"""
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
us_rng = sess.su.rng
ctypes.c_uint16.from_address(sess.sj.base + C.JP["gRandomSeed16"]).value = us_rng
while sess.u_idx < 36572:
    sess.step_once()

snap_jp = bytes(g_jp.memory.read(g_jp.store, 0, g_jp.memory.data_len(g_jp.store)))
snap_us = bytes(g_us.memory.read(g_us.store, 0, g_us.memory.data_len(g_us.store)))
u0 = sess.u_idx

# Test holding A for k extra frames on u=36574..36574+k-1, and also testing +/-1f shift on dive u=36588
for extra_a in [0, 1, 2, 3, 4]:
    for dive_shift in [0, 1, 2, -1]:
        gj = jp_gen.create_game()
        gj.memory.write(gj.store, snap_jp, 0)
        gu = us_gen.create_game()
        gu.memory.write(gu.store, snap_us, 0)
        # Build modified us_pads copy just for JP from u0..37559
        sj = C.FastState(gj, C.JP)
        su = C.FastState(gu, C.US)
        # Step manually with LockstepSession by passing custom pads? Easier: step u0..36610 manually then LockstepSession!
        # Wait: let's test direct replay u0..37559 with patched pads for JP
        jp_seq = list(us_all[u0:37559])
        for k in range(extra_a):
            idx = (36574 - u0) + k
            p = jp_seq[idx]
            jp_seq[idx] = GamePad(p.button | C.A_BTN, p.stick_x, p.stick_y)
        if dive_shift > 0:
            # Delay B press by dive_shift frames (insert neutral or copy prev stick)
            b_idx = 36588 - u0
            for k in range(dive_shift):
                p = jp_seq[b_idx + k]
                jp_seq[b_idx + k] = GamePad(p.button & ~C.B_BTN, p.stick_x, p.stick_y)
        elif dive_shift < 0:
            b_idx = 36588 - u0 + dive_shift
            p = jp_seq[b_idx]
            jp_seq[b_idx] = GamePad(p.button | C.B_BTN, p.stick_x, p.stick_y)

        # Replay JP on jp_seq, US on us_all[u0:37559] up to 36620 first to see landing/dive alignment!
        d_600 = None
        for i in range(60):
            gj.step_game(jp_seq[i])
            gu.step_game(us_all[u0 + i])
            if i == 25: # u=36597
                d_600 = (math.dist(sj.pos, su.pos), sj.pos, su.pos, hex(sj.action), hex(su.action))
        if d_600[0] < 150.0:
            # Run full lockstep from u0+60! Wait: since 100c dialog 13 happens at u=37399, let's use LockstepSession from u0+60!
            s_tail = C.LockstepSession(gu, u0 + 60, gj, us_all, jp_pads_out=[], prev_jp_btn=jp_seq[59].button, jp_gen=jp_gen)
            while s_tail.u_idx < 37559:
                s_tail.step_once()
            print(f"extra_a={extra_a} dive_shift={dive_shift:+d}: d@25={d_600[0]:5.1f} act={d_600[3]} | END st={s_tail.sj.stars} c={s_tail.sj.coins} rc={s_tail.sj.red_coins} bbh=0x{s_tail.sj.course_stars[4]:02x} lvl={s_tail.sj.level}.{s_tail.sj.area} d_end={math.dist(s_tail.sj.pos, s_tail.su.pos):.1f}")
        else:
            print(f"extra_a={extra_a} dive_shift={dive_shift:+d}: d@25={d_600[0]:5.1f} act={d_600[3]} vs {d_600[4]}")
