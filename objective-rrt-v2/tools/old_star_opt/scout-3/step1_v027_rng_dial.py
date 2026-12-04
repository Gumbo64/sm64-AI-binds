#!/usr/bin/env python3
"""Step 1 for V027: Mine 0f Courtyard (26.1) RNG toggles from chain/v026.m64 and hit exact US entry RNG 0xba8d via MITM!"""
import json
import math
import os
import sys
import time

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

OUT_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3"
os.makedirs(OUT_DIR, exist_ok=True)

# Precompute 65,114 RNG cycle tables
def next_rng(inp):
    if inp == 0x560A:
        inp = 0
    s0 = ((inp & 0xFF) << 8) ^ inp
    inp = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ inp
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0:
        if s1 == 0xAA55:
            inp = 0
        else:
            inp = s1 ^ 0x1FF4
    else:
        inp = s1 ^ 0x8180
    return inp & 0xFFFF

def build_rng_tables():
    idx = {}
    seq = []
    s = 0
    while s not in idx:
        idx[s] = len(seq)
        seq.append(s)
        s = next_rng(s)
    return idx, seq

RNG_IDX, RNG_SEQ = build_rng_tables()
CYCLE = len(RNG_SEQ)

def rng_delta(a, b):
    if a not in RNG_IDX or b not in RNG_IDX:
        return None
    return (RNG_IDX[b] - RNG_IDX[a]) % CYCLE

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)

hdr, v026_pads = C.load_m64("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/v026.m64")
_, us_all = C.load_m64(C.US_M64)

# Get baseline Courtyard pads from v026.m64 (50113) to BBH entry (u=35167)
g_jp = jp_gen.create_game()
for p in v026_pads:
    g_jp.step_game(p)
snap_start = bytes(g_jp.memory.read(g_jp.store, 0, g_jp.memory.data_len(g_jp.store)))

g_us = us_gen.create_game()
for i in range(34685):
    g_us.step_game(us_all[i])

base_court = []
sess = C.LockstepSession(g_us, 34685, g_jp, us_all, jp_pads_out=base_court, prev_jp_btn=v026_pads[-1].button, jp_gen=jp_gen)
while sess.u_idx < 35167:
    sess.step_once()

base_rng = sess.sj.rng
target_rng = sess.su.rng
base_pos = sess.sj.pos
base_act = sess.sj.action
base_lvl = (sess.sj.level, sess.sj.area)
N = len(base_court)
print(f"Baseline Courtyard len={N}, lvl={base_lvl}, pos={base_pos}, base_rng=0x{base_rng:04x}, target_rng=0x{target_rng:04x}, need_delta={rng_delta(base_rng, target_rng)}")

# Fast evaluator from snap_start
g_eval = jp_gen.create_game()
s_eval = C.FastState(g_eval, C.JP)

def eval_pads(pads):
    g_eval.memory.write(g_eval.store, snap_start, 0)
    for p in pads:
        g_eval.step_game(p)
    d = math.dist(s_eval.pos, base_pos)
    ok = (s_eval.level, s_eval.area) == base_lvl and d < 0.01 and s_eval.action == base_act
    return ok, s_eval.rng, d

# Mine 0f toggle sites across base_court (every 4 frames: try cam_R, C-Left, C-Right, Z, B, stick wiggle +-8/+-16, 2f zero-net-drift +-20/-20)
CAM_R = 0x0010
C_LEFT = 0x0002
C_RIGHT = 0x0001
C_UP = 0x0008
C_DOWN = 0x0004
Z_BTN = 0x2000
L_BTN = 0x0020

candidates = [
    ("Z", lambda p: GamePad(p.button ^ Z_BTN, p.stick_x, p.stick_y)),
    ("L", lambda p: GamePad(p.button ^ L_BTN, p.stick_x, p.stick_y)),
    ("CL", lambda p: GamePad(p.button ^ C_LEFT, p.stick_x, p.stick_y)),
    ("CR", lambda p: GamePad(p.button ^ C_RIGHT, p.stick_x, p.stick_y)),
    ("R", lambda p: GamePad(p.button ^ CAM_R, p.stick_x, p.stick_y)),
    ("sx+8", lambda p: GamePad(p.button, max(-128, min(127, p.stick_x + 8)), p.stick_y)),
    ("sx-8", lambda p: GamePad(p.button, max(-128, min(127, p.stick_x - 8)), p.stick_y)),
    ("sy+8", lambda p: GamePad(p.button, p.stick_x, max(-128, min(127, p.stick_y + 8)))),
    ("sy-8", lambda p: GamePad(p.button, p.stick_x, max(-128, min(127, p.stick_y - 8)))),
    ("sx+18", lambda p: GamePad(p.button, max(-128, min(127, p.stick_x + 18)), p.stick_y)),
    ("sy+18", lambda p: GamePad(p.button, p.stick_x, max(-128, min(127, p.stick_y + 18)))),
]

sites = []  # list of (frame_idx, label, pad, delta)
seen_deltas = set()
t0 = time.time()
for f in range(5, N - 35, 3):
    orig = base_court[f]
    for lbl, fn in candidates:
        npad = fn(orig)
        if npad == orig:
            continue
        mod = list(base_court)
        mod[f] = npad
        ok, rng, d = eval_pads(mod)
        if ok and rng != base_rng:
            dr = rng_delta(base_rng, rng)
            if dr is not None and dr != 0:
                sites.append((f, lbl, npad, dr))
                seen_deltas.add(dr)
                break  # 1 clean toggle per frame site
    if len(sites) >= 28:
        break

print(f"Mined {len(sites)} exact 0f (0.00u) Courtyard sites ({len(seen_deltas)} distinct deltas) in {time.time()-t0:.2f}s!")
for s in sites[:15]:
    print(f"  f={s[0]:3d} {s[1]:6s} delta={s[3]:+d}")

# Test pairwise additivity on first 10 sites
add_ok = 0
add_tot = 0
pos_ok = 0
for i in range(min(8, len(sites))):
    for j in range(i + 1, min(8, len(sites))):
        mod = list(base_court)
        mod[sites[i][0]] = sites[i][2]
        mod[sites[j][0]] = sites[j][2]
        ok, rng, d = eval_pads(mod)
        add_tot += 1
        if ok:
            pos_ok += 1
            if rng_delta(base_rng, rng) == (sites[i][3] + sites[j][3]) % CYCLE:
                add_ok += 1
print(f"Pairwise check: pos_ok={pos_ok}/{add_tot}, exact_additive={add_ok}/{add_tot}")

# Keep up to 24 well-spaced sites and run exact MITM!
use_sites = sites[:22]
need = rng_delta(base_rng, target_rng)
mid = len(use_sites) // 2
left = use_sites[:mid]
right = use_sites[mid:]

# Build left table: sum_delta -> mask
left_map = {0: 0}
for i, (_, _, _, dr) in enumerate(left):
    bit = 1 << i
    new_items = []
    for s_val, m in left_map.items():
        ns = (s_val + dr) % CYCLE
        if ns not in left_map:
            new_items.append((ns, m | bit))
    for k, v in new_items:
        left_map[k] = v

# Build right table & find exact hits
hits = []
right_list = [(0, 0)]
for i, (_, _, _, dr) in enumerate(right):
    bit = 1 << i
    right_list.extend([((s_val + dr) % CYCLE, m | bit) for s_val, m in right_list])

for r_sum, r_mask in right_list:
    want_l = (need - r_sum) % CYCLE
    if want_l in left_map:
        l_mask = left_map[want_l]
        hits.append((l_mask, r_mask))
        if len(hits) >= 20:
            break

print(f"MITM found {len(hits)} exact additive candidates (left={len(left)}, right={len(right)})!")
solved_pads = None
for l_mask, r_mask in hits:
    mod = list(base_court)
    chosen = []
    for i in range(len(left)):
        if l_mask & (1 << i):
            mod[left[i][0]] = left[i][2]
            chosen.append(left[i][0])
    for i in range(len(right)):
        if r_mask & (1 << i):
            mod[right[i][0]] = right[i][2]
            chosen.append(right[i][0])
    ok, rng, d = eval_pads(mod)
    print(f"  Verify MITM ({len(chosen)} flips): ok={ok} rng=0x{rng:04x} (want 0x{target_rng:04x}) d={d:.4f}")
    if ok and rng == target_rng:
        solved_pads = mod
        break

if solved_pads is not None:
    out_m64 = os.path.join(OUT_DIR, "v027_entry_exact_rng.m64")
    C.save_m64(out_m64, hdr, v026_pads + solved_pads)
    print(f"SUCCESS!! Saved 0f-cost exact-RNG (0x{target_rng:04x}) continuous JP seed: {out_m64} ({len(v026_pads)+len(solved_pads)}f)")
else:
    print("MITM did not hit exact target on additive pass — will check nonlinear/1f wait fallback if needed.")
