#!/usr/bin/env python3
"""Diagnose V027 BBH:100c+S2 continuously from chain/v026.m64 on live JP WASM."""
import json
import math
import os
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

# Load v026.m64 (continuous JP checkpoint before V027)
hdr, v026_pads = C.load_m64("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/v026.m64")
_, v027_cur_pads = C.load_m64("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/v027.m64")
print(f"chain/v026.m64 len={len(v026_pads)}, chain/v027.m64 len={len(v027_cur_pads)} (cur visit len={len(v027_cur_pads)-len(v026_pads)})")

# Inspect end of v026.m64 on JP
g = jp_gen.create_game()
sj = C.FastState(g, C.JP)
for p in v026_pads:
    g.step_game(p)
print(f"End of v026.m64 (JP): f={len(v026_pads)} lvl={sj.level}.{sj.area} act={sj.act} stars={sj.stars} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) action=0x{sj.action:08x} rng=0x{sj.rng:04x} gt={sj.gt}")

# Load V027 route info + rust_v027_entry.json
d = json.load(open("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/rust_v027_entry.json"))
print(f"rust_v027_entry: entry_f={d['entry_frame']} exit_f={d['exit_frame']} budget={d['frame_budget']} expected_next={d['expected_next_level']}.{d['expected_next_area']}")

# Also check US v026->v027 transition in 7310M!
_, us_all = C.load_m64(C.US_M64)
route = json.load(open(C.ROUTE_JSON))
v26 = route["visits"][26]
v27 = route["visits"][27]
print(f"US 7310M V026: {v26['entry_frame']}..{v26['exit_frame']} (dur={v26['duration']})")
print(f"US 7310M V027: {v27['entry_frame']}..{v27['exit_frame']} (dur={v27['duration']})")
print(f"Gap between V026 exit ({v26['exit_frame']}) and V027 entry ({v27['entry_frame']}): {v27['entry_frame'] - v26['exit_frame']} frames!")

# Replay US 7310M to V026 exit and V027 entry to see exact gap + entry RNG/GT
gu = us_gen.create_game()
su = C.FastState(gu, C.US)
for i in range(v26["exit_frame"]):
    gu.step_game(us_all[i])
print(f"US at V026 exit ({v26['exit_frame']}): lvl={su.level}.{su.area} pos=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f}) act=0x{su.action:08x} rng=0x{su.rng:04x} gt={su.gt}")
for i in range(v26["exit_frame"], v27["entry_frame"]):
    gu.step_game(us_all[i])
print(f"US at V027 entry ({v27['entry_frame']}): lvl={su.level}.{su.area} pos=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f}) act=0x{su.action:08x} rng=0x{su.rng:04x} gt={su.gt}")

# Now replay JP from v026.m64 through the gap + V027 using US inputs directly (Lockstep-style) and track EVERY divergence (pos, coins, action, rng, gt)!
gap_and_v27 = us_all[v26["exit_frame"]:v27["exit_frame"]]
g_jp = jp_gen.create_game()
s_jp = C.FastState(g_jp, C.JP)
for p in v026_pads:
    g_jp.step_game(p)

# Also run US in parallel from v26 exit
gu2 = us_gen.create_game()
su2 = C.FastState(gu2, C.US)
for i in range(v26["exit_frame"]):
    gu2.step_game(us_all[i])

first_coin_diff = None
first_pos_diff = None
prev_c_jp, prev_c_us = 0, 0
for rel, p in enumerate(gap_and_v27):
    g_jp.step_game(p)
    gu2.step_game(p)
    dpos = math.dist(s_jp.pos, su2.pos)
    if s_jp.coins != prev_c_jp or su2.coins != prev_c_us:
        if s_jp.coins != su2.coins and first_coin_diff is None:
            first_coin_diff = rel
            print(f"  [FIRST COIN DIFF] rel={rel} (us_f={v26['exit_frame']+rel}): JP c={s_jp.coins} US c={su2.coins} pos_jp=({s_jp.pos[0]:.1f},{s_jp.pos[1]:.1f},{s_jp.pos[2]:.1f}) d={dpos:.2f}")
        elif rel < 2000 and (s_jp.coins != prev_c_jp or su2.coins != prev_c_us):
            if abs(s_jp.coins - su2.coins) != abs(prev_c_jp - prev_c_us):
                print(f"  [COIN DELTA] rel={rel}: JP c={s_jp.coins} (d={s_jp.coins-prev_c_jp}) US c={su2.coins} (d={su2.coins-prev_c_us}) pos_jp=({s_jp.pos[0]:.1f},{s_jp.pos[1]:.1f},{s_jp.pos[2]:.1f}) d={dpos:.2f}")
        prev_c_jp, prev_c_us = s_jp.coins, su2.coins
    if dpos > 0.5 and first_pos_diff is None:
        first_pos_diff = rel
        print(f"  [FIRST POS DIFF] rel={rel} (from_v27={rel-(v27['entry_frame']-v26['exit_frame'])}): d={dpos:.2f} JP=({s_jp.pos[0]:.1f},{s_jp.pos[1]:.1f},{s_jp.pos[2]:.1f}) act=0x{s_jp.action:08x} US=({su2.pos[0]:.1f},{su2.pos[1]:.1f},{su2.pos[2]:.1f}) act=0x{su2.action:08x} c_jp={s_jp.coins} c_us={su2.coins}")
    if rel == (v27["entry_frame"] - v26["exit_frame"]):
        print(f"  [AT V027 ENTRY rel={rel}] JP lvl={s_jp.level}.{s_jp.area} pos=({s_jp.pos[0]:.1f},{s_jp.pos[1]:.1f},{s_jp.pos[2]:.1f}) rng=0x{s_jp.rng:04x} gt={s_jp.gt} | US rng=0x{su2.rng:04x} gt={su2.gt} d={dpos:.2f}")
    if first_pos_diff is not None and rel in range(first_pos_diff, first_pos_diff + 12):
        print(f"    rel={rel} (v27+{rel-(v27['entry_frame']-v26['exit_frame'])}) d={dpos:.2f} JP=({s_jp.pos[0]:.1f},{s_jp.pos[1]:.1f},{s_jp.pos[2]:.1f},0x{s_jp.action:08x}) US=({su2.pos[0]:.1f},{su2.pos[1]:.1f},{su2.pos[2]:.1f},0x{su2.action:08x})")
print(f"Final rel={len(gap_and_v27)}: JP lvl={s_jp.level}.{s_jp.area} st={s_jp.stars} c={s_jp.coins} rc={s_jp.red_coins} | US lvl={su2.level}.{su2.area} st={su2.stars} c={su2.coins} rc={su2.red_coins}")
