#!/usr/bin/env python3
"""Measure:
1. Exact RNG tick distances from live 3F exits (fast_3f report & chain/v100) to V102 (0x953f) & V105 (0x5a07).
2. Exact 0..15f L6A2 micro-dial RNG tick reachability table into L14A2 (gTTCSpeedSetting=2, Act 1)
   by perturbing stick/buttons/waits/dive-slide/GP/skid during the 267f US L6A2->L14A2 walk!
3. Check whether V102 (0x953f) -> V103 (0xea26) -> V104 (0x9907) -> V105 (0x5a07) chains at +0f on JP!
"""
import sys, os, json, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
US_TAS = '/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64'
A_BTN, B_BTN, Z_BTN, S_BTN = 0x8000, 0x4000, 0x2000, 0x1000

def rng_step(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    x = (0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)
    return x & 0xFFFF

rng_idx = {}
cur = 0
for i in range(65114):
    rng_idx[cur] = i; cur = rng_step(cur)
def rdist(a, b): return (rng_idx[b] - rng_idx[a]) % 65114
def read_i16(g, addr): return struct.unpack('<h', g.read_memory(addr, 2))[0]

# 1. Print exact tick distances from fast_3f exits & chain/v100 to V102 (0x953f) and V105 (0x5a07)!
rep = json.load(open(f'{BASE}/runs/pass2_compile/fast_3f_bits_bowser3_grandstar_jp_report.json'))
print("=== Exact RNG forward ticks to V102 (0x953f) and V105 (0x5a07) ===")
for v in rep['visits']:
    if v['exit'] == 'L6A2':
        r = int(v['rng'], 16)
        print(f"  {v['visit']:16s} exit=0x{r:04x} -> V102(0x953f): {rdist(r, 0x953f):5d}t | -> V105(0x5a07): {rdist(r, 0x5a07):5d}t")
print(f"  {'chain/v100':16s} exit=0x6554 -> V102(0x953f): {rdist(0x6554, 0x953f):5d}t | -> V105(0x5a07): {rdist(0x6554, 0x5a07):5d}t")

# Also check V102 -> V103 -> V104 -> V105 hub tick distances!
print("\n=== Exact Inter-Visit Chain Ticks (JP = US bit-exact!) ===")
print(f"  V101_US(0x46fe) -> V102(0x953f): {rdist(0x46fe, 0x953f)}t")
print(f"  V102_JP(0xf8fb) -> V103(0xea26): {rdist(0xf8fb, 0xea26)}t")
print(f"  V103_JP(0x7702) -> V104(0x9907): {rdist(0x7702, 0x9907)}t")
print(f"  V104_JP(0x1f5a) -> V105(0x5a07): {rdist(0x1f5a, 0x5a07)}t")

# 2. Load JP chain/v100 end and inspect US V102 L6A2->L14A2 walk frame-by-frame to see WHERE RNG ticks occur!
_, us_pads = C.load_m64(US_TAS)
_, c100 = C.load_m64(f'{BASE}/tools/jp_port/chain/v100.m64')
gen_jp = SM64GameGenerator.from_file(C.JP_ROM)
gj = gen_jp.create_game(); sj = C.FastState(gj, C.JP)
for p in c100: gj.step_game(p)
snap_v100 = C.dump_mutable(gen_jp, gj)

us_hub = us_pads[121777:122044]  # 267f L6A2 -> L14A2
print("\n=== Where RNG ticks happen during the 267f US L6A2->L14A2 walk ===")
prev_r = sj.rng
for k, p in enumerate(us_hub):
    gj.step_game(p)
    dt = rdist(prev_r, sj.rng)
    if dt > 0:
        print(f"  k={k:3d}: +{dt:2d}t (tot={rdist(0x6554, sj.rng):3d}t) L{sj.level}A{sj.area} act={sj.action:08x} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) pad=({p.button:04x},{p.stick_x},{p.stick_y})")
    prev_r = sj.rng

# 3. Measure 0..15f L6A2 RNG Dial Reachability!
# Note: Once Mario lands on L6A2 around k=19 (pos=(-205, 2253, 6700), ACT_IDLE/WALKING),
# before jumping into the TTC clock (~k=210..267), we have ~150+ frames in L6A2 where Mario can
# do tiny 0..15f maneuvers (turn/skid/jump/dive/GP/extra-step/wall-dust) and still jump into TTC at spd==2!
print("\n=== Probing 0..15f L6A2 Micro-Dial Tick Reachability (from chain/v100) ===")
# First check what k Mario lands & enters TTC clock in us_hub!
C.restore_mutable(gen_jp, gj, snap_v100)
for k, p in enumerate(us_hub):
    gj.step_game(p)
    if k in (0, 1, 15, 20, 25, 30, 50, 80, 100, 150, 200, 220, 240, 260, 266) or sj.level == 14:
        print(f"  hub k={k:3d}: L{sj.level}A{sj.area} act={sj.action:08x} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) spd={read_i16(gj, C.JP['gTTCSpeedSetting'])} pad=({p.button:04x},{p.stick_x},{p.stick_y})")
        if sj.level == 14: break
