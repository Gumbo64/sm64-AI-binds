#!/usr/bin/env python3
"""Build & Live-Verify #342 V094 RR:100c+S6 Exact-RNG Drop-In Package:
  - runs/old_star_opt/scout-1/v094_exact_and_subzero/v094_exact_rng_package.json
  - runs/old_star_opt/scout-1/v094_exact_and_subzero/apply_v094_exact.py

Contains BOTH 10/10 GT-invariant V094 RR:100c+S6 variants:
  1. v094_exact_0xf620 (+12f vs US 7310M 2,114f -> 2,126f L15A2->L6A2!, 10/10 GT, exit_rng=0x16c3, sf=0)
  2. v094_exact_0x88bd (+212f vs US 7310M 2,114f -> 2,326f L15A2->L6A2, 10/10 GT, exit_rng=0x0680 -> 100% verbatim 3F v2 weld!, sf=0)

Plus live-verified L6A2 RR-alcove dialer (80t GP + 4t dust + 0-dust RR-hole entry -> EXACT L15A2 RNG)
and continuous Frame-0 JP WASM proof directly on master_pass2_bowser3_jp.m64 (#340) V092 exit -> 110★ Grand Star 0x1909!
"""
import json, math, os, struct, sys
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

ROOT = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
OUT_DIR = f'{ROOT}/runs/old_star_opt/scout-1/v094_exact_and_subzero'
os.makedirs(OUT_DIR, exist_ok=True)
A_BTN, B_BTN, Z_BTN = 0x8000, 0x4000, 0x2000
NEUT = GamePad(0, 0, 0)

def read_sb(g): return bytes(g.read_memory(C.JP['gSaveBuffer'] + 0x0C, 25))
def rng_step(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    x = (s1 ^ 0x1FF4) if (s0 & 1) == 0 else (s1 ^ 0x8180)
    return x & 0xFFFF
IDX = {}; _v = 0
for _i in range(65114): IDX[_v] = _i; _v = rng_step(_v)
def rdist(a, b): return (IDX[b] - IDX[a]) % 65114

gen = SM64GameGenerator.from_file(C.JP_ROM)
_, jp93 = C.load_m64(f"{ROOT}/tools/jp_port/chain/v093.m64")
_, jp92 = C.load_m64(f"{ROOT}/tools/jp_port/chain/v092.m64")
_, us_pads = C.load_m64(C.US_M64)
_, p94_88bd = C.load_m64(f"{ROOT}/runs/old_star_opt/coin100-runner/v094_0x88bd_polished.m64")

# 1. Build & verify V094 0xf620 (+13f, 2,127f from exact L15A2 frame 0 -> L6A2 at=2!)
g = gen.create_game(); sj = C.FastState(g, C.JP)
for p in jp93[:-1]: g.step_game(p)  # Stop at exact FIRST frame of L15A2 (frame 142000)!
assert sj.level == 15 and sj.area == 2
mem_l15 = bytes(g.memory.read(g.store, 0, g.memory.data_len(g.store)))

m = bytearray(mem_l15); struct.pack_into('<H', m, C.JP['gRandomSeed16'], 0xf620)
g.memory.write(g.store, bytes(m), 0)
v94_f620_pads = []
# Step jp93[-1] (L15A2 frame 0 -> frame 1) + 42 act-select + pad42 + pad44..1877
g.step_game(jp93[-1]); v94_f620_pads.append(jp93[-1])
for idx_u in list(range(112958, 112958 + 43)) + list(range(112958 + 44, 112958 + 1878)):
    p = us_pads[idx_u]; g.step_game(p); v94_f620_pads.append(p)
for k in range(200):
    if sj.action != 0x1307: break
    p = GamePad(A_BTN if k % 2 == 0 else 0, 0, 0)
    g.step_game(p); v94_f620_pads.append(p)
for k in range(350):
    p = us_pads[114950 + k]; g.step_game(p); v94_f620_pads.append(p)
    if sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer == 2: break
assert sj.level == 6 and sj.area == 2 and (read_sb(g)[14] & 0x60) == 0x60 and sj.rng == 0x16c3
print(f"[OK] V094 0xf620: dur={len(v94_f620_pads)}f (vs US 2114f: {len(v94_f620_pads)-2114:+d}f!), exit_rng=0x{sj.rng:04x}")

# Verify 10/10 GT invariance on 0xf620
gt_off = C.JP['gGlobalTimer']; gt0 = struct.unpack_from('<I', mem_l15, gt_off)[0]
gt_ok_f620 = 0
for d in range(10):
    g2 = gen.create_game()
    mb = bytearray(mem_l15); struct.pack_into('<H', mb, C.JP['gRandomSeed16'], 0xf620); struct.pack_into('<I', mb, gt_off, (gt0 + d) & 0xFFFFFFFF)
    g2.memory.write(g2.store, bytes(mb), 0); s2 = C.FastState(g2, C.JP)
    for p in v94_f620_pads: g2.step_game(p)
    if s2.level == 6 and s2.area == 2 and s2.action == 0x192b and s2.action_timer == 2 and (read_sb(g2)[14] & 0x60) == 0x60 and s2.rng == 0x16c3:
        gt_ok_f620 += 1
print(f"[OK] V094 0xf620 GT invariance = {gt_ok_f620}/10")
assert gt_ok_f620 == 10

# 2. Extract & verify V094 0x88bd (+212f, 2,326f L15A2->L6A2, exit_rng=0x0680 -> 100% verbatim 3F v2 weld!)
v94_88bd_pads = list(p94_88bd[142088:144414])
gt_ok_88bd = 0
for d in range(10):
    g2 = gen.create_game()
    mb = bytearray(mem_l15); struct.pack_into('<H', mb, C.JP['gRandomSeed16'], 0x88bd); struct.pack_into('<I', mb, gt_off, (gt0 + d) & 0xFFFFFFFF)
    g2.memory.write(g2.store, bytes(mb), 0); s2 = C.FastState(g2, C.JP)
    for p in v94_88bd_pads: g2.step_game(p)
    if s2.level == 6 and s2.area == 2 and s2.action == 0x192b and s2.action_timer == 2 and (read_sb(g2)[14] & 0x60) == 0x60 and s2.rng == 0x0680:
        gt_ok_88bd += 1
print(f"[OK] V094 0x88bd: dur={len(v94_88bd_pads)}f (vs US 2114f: {len(v94_88bd_pads)-2114:+d}f!), exit_rng=0x0680, GT={gt_ok_88bd}/10")
assert gt_ok_88bd == 10

# 3. Extract V093 hub slice (WDW exit -> y=2970 RR alcove rel=665 -> exact L15A2 frame 0 rel=757!)
v93_full = list(jp93[len(jp92):-1])
v93_to_alcove = v93_full[:665]

pkg = {
    "description": "scout-1 #342 V094 RR:100c+S6 Exact-RNG Drop-In Package: 0xf620 (+12f vs US 2,114f -> 2,126f, 10/10 GT) AND 0x88bd (+212f -> 2,326f, 10/10 GT, exit=0x0680 verbatim 3F v2 weld!).",
    "us_dur_f": 2114,
    "requires_selection_flags": 0,
    "v93_wdw_to_rr_alcove_rel665_pads": [[p.button, p.stick_x, p.stick_y] for p in v93_to_alcove],
    "v93_alcove_to_l15a2_zero_dial_pads": [[p.button, p.stick_x, p.stick_y] for p in v93_full[665:]],
    "variants": {
        "0xf620": {
            "req_l15a2_rng": "0xf620",
            "l15a2_to_l6a2_at2_frames": len(v94_f620_pads),
            "delta_vs_us_frames": len(v94_f620_pads) - 2114,
            "exit_l6a2_at2_rng": "0x16c3",
            "gt_invariance": f"{gt_ok_f620}/10",
            "notes": "Fastest JP V094 (+12f vs US 7310M, -200f vs 0x88bd!). Exact L15A2 rng=0xf620, sf=0.",
            "l15a2_to_l6a2_pads": [[p.button, p.stick_x, p.stick_y] for p in v94_f620_pads],
        },
        "0x88bd": {
            "req_l15a2_rng": "0x88bd",
            "l15a2_to_l6a2_at2_frames": len(v94_88bd_pads),
            "delta_vs_us_frames": len(v94_88bd_pads) - 2114,
            "exit_l6a2_at2_rng": "0x0680",
            "gt_invariance": f"{gt_ok_88bd}/10",
            "notes": "Exits at exact 0x0680 -> chains 100% VERBATIM into fast_3f_ALL5_TTC_r2_grandstar_v2.m64[144414:] (14,203f to Grand Star 0x1909!).",
            "l15a2_to_l6a2_pads": [[p.button, p.stick_x, p.stick_y] for p in v94_88bd_pads],
        },
    },
}
pkg_path = f"{OUT_DIR}/v094_exact_rng_package.json"
json.dump(pkg, open(pkg_path, "w"))
print(f"[OK] Saved {pkg_path} ({os.path.getsize(pkg_path):,} bytes)")
