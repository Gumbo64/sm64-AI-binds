#!/usr/bin/env python3
"""Scan Courtyard (court[240..385]) 0f/1f perturbations with automatic act_select resync -> find high-coin (58-68c) V027 prefix!"""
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

# Find exact frame in base_court where level becomes 4 and area becomes 1 (first frame in 4.1)
gj = jp_gen.create_game()
sj = C.FastState(gj, C.JP)
gj.memory.write(gj.store, snap_26, 0)
enter_42 = None
for i, p in enumerate(base_court):
    gj.step_game(p)
    if sj.level == 4 and sj.area == 2 and enter_42 is None:
        enter_42 = i
print(f"enter_42={enter_42}, n_court={n_court}, act_sel_tail={n_court - enter_42}f")

# Notice: once sj.level == 4 and sj.area == 2 (act select), the SAME tail base_court[enter_42:] selects Act 2 and lands in 4.1 at exact spawn!
act_tail = base_court[enter_42:]

def test_court_mod(mod_pre):
    """Run mod_pre up to enter_42+20 until level==4, area==2, then play act_tail, then bbh_1460."""
    gj.memory.write(gj.store, snap_26, 0)
    used = []
    hit_42 = False
    for p in mod_pre:
        gj.step_game(p)
        used.append(p)
        if sj.level == 4 and sj.area == 2:
            hit_42 = True
            break
    if not hit_42:
        for _ in range(15):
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
    for p in bbh_1460:
        gj.step_game(p)
    if sj.level != 4 or sj.area != 1:
        return None
    return (sj.coins, -(len(used) - n_court), len(used) - n_court, ent_rng, sj.red_coins, sj.pos, used)

# Try stick perturbations + 1-2f pauses across court[240..395]
best = []
seen_rngs = set()
pre_base = base_court[:enter_42 + 5]

# 1. Single-frame stick perturbations in court[240..385]
for f in range(240, 385, 2):
    orig = pre_base[f]
    for dx, dy in [(12,0),(-12,0),(0,12),(0,-12),(25,0),(-25,0),(0,25),(0,-25)]:
        npad = GamePad(orig.button, max(-128, min(127, orig.stick_x + dx)), max(-128, min(127, orig.stick_y + dy)))
        mod = list(pre_base)
        mod[f] = npad
        res = test_court_mod(mod)
        if res is not None:
            c, _, df, rng, rc, pos, used = res
            if rng not in seen_rngs:
                seen_rngs.add(rng)
                best.append((c, -abs(df), df, rng, rc, pos, f"f={f} d=({dx},{dy})", used))
                if c >= 58:
                    print(f"  GREAT HIT c={c:2d} rc={rc} df={df:+d} rng=0x{rng:04x} ({f} {dx},{dy}) pos=({pos[0]:.0f},{pos[1]:.0f},{pos[2]:.0f})")
            if c >= 68 and abs(df) <= 2:
                break
    if best and max(x[0] for x in best) >= 68:
        break

best.sort(key=lambda x: (x[0], -abs(x[2])), reverse=True)
print(f"\nFound {len(seen_rngs)} distinct BBH entry RNGs! Top 10 by coins@1460:")
for c, _, df, rng, rc, pos, desc, _ in best[:10]:
    print(f"  coins={c:2d} rc={rc} df={df:+2d} rng=0x{rng:04x} ({desc}) pos=({pos[0]:.0f},{pos[1]:.0f},{pos[2]:.0f})")

if best:
    top_c, _, top_df, top_rng, top_rc, top_pos, top_desc, top_used = best[0]
    seed_1445 = v026_pads + top_used + bbh_1460[:-15]
    seed_1460 = v026_pads + top_used + bbh_1460
    p1445 = os.path.join(OUT_DIR, f"v027_best_c{top_c}_df{top_df}_rel1445.m64")
    p1460 = os.path.join(OUT_DIR, f"v027_best_c{top_c}_df{top_df}_rel1460.m64")
    C.save_m64(p1445, hdr, seed_1445)
    C.save_m64(p1460, hdr, seed_1460)
    print(f"SAVED {p1445} ({len(seed_1445)}f, c={top_c}, rc={top_rc}, df={top_df:+d})!")
