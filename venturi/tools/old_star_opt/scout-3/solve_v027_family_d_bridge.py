#!/usr/bin/env python3
"""Solve V027 BBH:100c+S2 exact rel=1400..1460 Family-D tilting-trapdoor bridge onto 7310M rel=1440..2435 (<= +30f)!"""
import ctypes
import math
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)
_, v026 = C.load_m64("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/v026.m64")
_, us_all = C.load_m64(C.US_M64)

# Step 1: Run lockstep from v026 (u=34685) to BBH spawn u=35167 (rel=0), match US rng (diagnostic to isolate Family-D bridge!), then advance to u=36567 (rel=1400)!
g_jp0 = jp_gen.create_game()
for p in v026:
    g_jp0.step_game(p)
g_us0 = us_gen.create_game()
for i in range(34685):
    g_us0.step_game(us_all[i])

sess0 = C.LockstepSession(g_us0, 34685, g_jp0, us_all, jp_pads_out=list(v026), prev_jp_btn=v026[-1].button, jp_gen=jp_gen)
while sess0.u_idx < 35167:
    sess0.step_once()
us_spawn_rng = sess0.su.rng
us_spawn_gt = sess0.su.gt
print(f"BBH spawn u=35167 j={len(sess0.jp_pads)}: JP_rng=0x{sess0.sj.rng:04x} US_rng=0x{us_spawn_rng:04x} JP_gt={sess0.sj.gt} US_gt={us_spawn_gt}")
# Diagnostic RNG match to isolate Family-D rel=1417 bridge
ctypes.c_uint16.from_address(sess0.sj.base + C.JP["gRandomSeed16"]).value = us_spawn_rng

while sess0.u_idx < 36567:  # rel=1400
    sess0.step_once()
print(f"At rel=1400 (u=36567, j={len(sess0.jp_pads)}): d={math.dist(sess0.sj.pos, sess0.su.pos):.2f} JP_c={sess0.sj.coins} US_c={sess0.su.coins} pos={tuple(round(x,1) for x in sess0.sj.pos)} act=0x{sess0.sj.action:08x}")

# Print US exact actions & inputs around rel=1400..1430 (u=36567..36597)
jp_c = C.dump_mutable(jp_gen, g_jp0)
us_c = C.dump_mutable(us_gen, g_us0)
base_jp = list(sess0.jp_pads)

g_jp = jp_gen.create_game()
g_us = us_gen.create_game()
C.restore_mutable(jp_gen, g_jp, jp_c)
C.restore_mutable(us_gen, g_us, us_c)
sj = C.FastState(g_jp, C.JP)
su = C.FastState(g_us, C.US)
for rel in range(1400, 1435):
    u = 35167 + rel
    p = us_all[u]
    g_us.step_game(p)
    g_jp.step_game(p)
    if rel in range(1404, 1425):
        print(f"  rel={rel} (u={u}): btn=0x{p.button:04x} st=({p.stick_x:3d},{p.stick_y:3d}) US=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f},0x{su.action:08x},c={su.coins}) JP=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f},0x{sj.action:08x},c={sj.coins})")

# Now search clean small perturbations on rel=1405..1417 (stick tweaks, 1f earlier jump/dive/kick, etc.) that clear the raised JP trapdoor lip and land back onto 7310M!
print("\n=== Searching Family-D bridge rel=1405..1422 -> full V027 PASS (32* @ 26.1)! ===")
best = []
# Candidate tweaks: at rel_t in [1406..1416], override 1..3 frames with higher forward stick / jump / kick / dive, then resume LockstepSession!
cands = []
for t in range(1406, 1417):
    for dur in (1, 2, 3, 4):
        for name, fn in [
            ("full_fwd", lambda p: GamePad(p.button, max(-80, min(80, p.stick_x + 25)), max(-80, min(80, p.stick_y - 25)))),
            ("right", lambda p: GamePad(p.button, 80, 0)),
            ("left", lambda p: GamePad(p.button, -80, 0)),
            ("up", lambda p: GamePad(p.button, 0, 80)),
            ("down", lambda p: GamePad(p.button, 0, -80)),
            ("kick_B", lambda p: GamePad(p.button | 0x4000, p.stick_x, p.stick_y)),
            ("jump_A", lambda p: GamePad(p.button | 0x8000, p.stick_x, p.stick_y)),
            ("neutral", lambda p: GamePad(0, 0, 0)),
            ("skip_us1", None),
        ]:
            cands.append((t, dur, name, fn))

for t, dur, name, fn in cands:
    C.restore_mutable(jp_gen, g_jp, jp_c)
    C.restore_mutable(us_gen, g_us, us_c)
    jp_out = list(base_jp)
    sess = C.LockstepSession(g_us, 36567, g_jp, us_all, jp_pads_out=jp_out, prev_jp_btn=jp_out[-1].button, jp_gen=jp_gen)
    # Run to rel=1460 (u=36627) first as fast filter!
    while sess.u_idx < 36627:
        rel = sess.u_idx - 35167
        if t <= rel < t + dur:
            if fn is None:
                if rel == t:
                    for _ in range(dur):
                        sess._step_jp(us_all[sess.u_idx])
                sess.step_once()
            else:
                p = fn(us_all[sess.u_idx])
                sess._step_us()
                sess._step_jp(p)
        else:
            sess.step_once()
    d60 = math.dist(sess.sj.pos, sess.su.pos)
    if d60 < 250.0 and sess.sj.pos[1] < 200.0:
        # Finish full visit to u=37559!
        while sess.u_idx < 37559 and len(sess.jp_pads) < len(v026) + 3100:
            sess.step_once()
        df = len(sess.jp_pads) - len(v026) - (37559 - 34685)
        best.append((sess.sj.stars, sess.sj.coins, d60, df, t, dur, name, sess.sj.level, sess.sj.course_stars[4]))
        if sess.sj.stars >= 32 and sess.sj.level == 26:
            print(f"  FULL PASS!! t={t} dur={dur} {name:10s}: d60={d60:5.1f} df={df:+4d} st={sess.sj.stars} c={sess.sj.coins} lvl={sess.sj.level}.{sess.sj.area} bbh=0x{sess.sj.course_stars[4]:02x}!!")
            break

best.sort(key=lambda x: (-x[0], -x[1], x[2]))
print(f"Top 10 candidates (of {len(best)} reaching shaft):")
for x in best[:10]:
    print(f"  st={x[0]} c={x[1]:3d} d60={x[2]:5.1f} df={x[3]:+4d} t={x[4]} dur={x[5]} {x[6]:10s} lvl={x[7]} bbh=0x{x[8]:02x}")
