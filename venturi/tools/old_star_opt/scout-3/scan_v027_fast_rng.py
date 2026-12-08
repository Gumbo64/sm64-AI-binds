#!/usr/bin/env python3
"""5s scan around court[240..252] (where Mario is ACT_IDLE / starting to walk) to generate 50+ distinct BBH entry RNGs and find a 63-68c prefix at rel=1445!"""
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

# Save state at court[238] so each trial only runs 200f of Courtyard!
gj.memory.write(gj.store, snap_26, 0)
for p in pre_base[:238]:
    gj.step_game(p)
snap_238 = bytes(gj.memory.read(gj.store, 0, gj.memory.data_len(gj.store)))

def test_from_238(tail_238):
    gj.memory.write(gj.store, snap_238, 0)
    used = []
    hit_42 = False
    for p in tail_238:
        gj.step_game(p)
        used.append(p)
        if sj.level == 4 and sj.area == 2:
            hit_42 = True
            break
    if not hit_42:
        for _ in range(12):
            gj.step_game(C.NEUTRAL_PAD)
            used.append(C.NEUTRAL_PAD)
            if sj.level == 4 and sj.area == 2:
                hit_42 = True
                break
    if not hit_42:
        return None
    for p in act_tail:
        gj.step_game(p)
        used.append(p)
    if sj.level != 4 or sj.area != 1:
        return None
    ent_rng = sj.rng
    return ent_rng, len(used) + 238 - n_court, pre_base[:238] + used

# Sweep small perturbations on court[239..265] (sx/sy +-1..+-20, plus 2-frame combos)
rng_map = {}  # ent_rng -> (df, court_pads, desc)
tail_base = pre_base[238:]
for f in range(0, 35):
    orig = tail_base[f]
    for dx in (-15, -8, -4, 4, 8, 15):
        for dy in (-15, -6, 0, 6, 15):
            if dx == 0 and dy == 0:
                continue
            mod = list(tail_base)
            mod[f] = GamePad(orig.button, max(-128, min(127, orig.stick_x + dx)), max(-128, min(127, orig.stick_y + dy)))
            r = test_from_238(mod)
            if r is not None:
                ent_rng, df, full_c = r
                if ent_rng not in rng_map or abs(df) < abs(rng_map[ent_rng][0]):
                    rng_map[ent_rng] = (df, full_c, f"f={238+f} ({dx},{dy})")
    if len(rng_map) >= 60:
        break

print(f"Collected {len(rng_map)} distinct BBH entry RNGs! Evaluating coins@1460 for each...")
results = []
for ent_rng, (df, full_c, desc) in rng_map.items():
    gj.memory.write(gj.store, snap_26, 0)
    for p in full_c:
        gj.step_game(p)
    for p in bbh_1460:
        gj.step_game(p)
    if sj.level == 4 and sj.area == 1:
        results.append((sj.coins, -abs(df), df, ent_rng, sj.red_coins, sj.pos, desc, full_c))

results.sort(key=lambda x: (x[0], -abs(x[2])), reverse=True)
for c, _, df, rng, rc, pos, desc, _ in results[:12]:
    print(f"  coins={c:2d} rc={rc} df={df:+2d} rng=0x{rng:04x} ({desc}) pos=({pos[0]:.0f},{pos[1]:.0f},{pos[2]:.0f})")

if results:
    c, _, df, rng, rc, pos, desc, full_c = results[0]
    p1445 = os.path.join(OUT_DIR, f"v027_rngbest_c{c}_df{df}_rel1445.m64")
    C.save_m64(p1445, hdr, v026_pads + full_c + bbh_1460[:-15])
    print(f"SAVED BEST: {p1445} ({len(v026_pads)+len(full_c)+len(bbh_1460)-15}f, c={c}, rc={rc}, df={df:+d})")
