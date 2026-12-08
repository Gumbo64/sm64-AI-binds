#!/usr/bin/env python3
"""Fast 30s 1T RNG basin + density scan for V027 BBH:100c+S2 (4,000 strided + [-250..+250] around 0xba8d & 0x5a47)."""
import ctypes
import json
import os
import sys
import time

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator
import jp_core as C

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_JSON = os.path.join(OBRRT, "tools/old_star_opt/scout-3/v027_passing_rngs.json")

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)
_, v026 = C.load_m64(os.path.join(OBRRT, "tools/jp_port/chain/v026.m64"))
_, us_all = C.load_m64(C.US_M64)

g_jp0 = jp_gen.create_game()
for p in v026:
    g_jp0.step_game(p)
g_us0 = us_gen.create_game()
for i in range(34685):
    g_us0.step_game(us_all[i])
sess0 = C.LockstepSession(g_us0, 34685, g_jp0, us_all, jp_pads_out=list(v026), prev_jp_btn=v026[-1].button, jp_gen=jp_gen)
while sess0.u_idx < 35167:
    sess0.step_once()

jp_c = C.dump_mutable(jp_gen, g_jp0)
us_spawn_rng = sess0.su.rng
jp_spawn_rng = sess0.sj.rng
pads_seg = us_all[35167:36572]

def sm64_rng_next(s):
    if s == 0x560A:
        s = 0
    s0 = (s << 8) & 0xFFFF
    s0 = s0 ^ s
    s = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ s
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0:
        s = 0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
    else:
        s = s1 ^ 0x8180
    return s & 0xFFFF

cycle = []
seen = set()
cur = us_spawn_rng
while cur not in seen:
    seen.add(cur)
    cycle.append(cur)
    cur = sm64_rng_next(cur)
idx_of = {r: i for i, r in enumerate(cycle)}
jp_idx = idx_of[jp_spawn_rng]
print(f"Cycle={len(cycle)} us=0x{us_spawn_rng:04x}(idx=0) jp=0x{jp_spawn_rng:04x}(idx={jp_idx})", flush=True)

# Build test set: [-250..+250] around US, [-250..+250] around JP, + 3,000 evenly strided across all 65,114!
test_indices = set()
for d in range(-250, 251):
    test_indices.add(d % len(cycle))
    test_indices.add((jp_idx + d) % len(cycle))
for i in range(0, len(cycle), 22):
    test_indices.add(i)
test_list = sorted(test_indices)
print(f"Testing {len(test_list)} RNG seeds (pruned at rel=382/745/1255)...", flush=True)

g_jp = jp_gen.create_game()
sj = C.FastState(g_jp, C.JP)
rng_ptr = ctypes.c_uint16.from_address(sj.base + C.JP["gRandomSeed16"])
p1, p2, p3, p4 = pads_seg[:382], pads_seg[382:745], pads_seg[745:1255], pads_seg[1255:]

pass_68, pass_63, pass_58 = [], [], []
t0 = time.time()
for k, idx in enumerate(test_list):
    r = cycle[idx]
    C.restore_mutable(jp_gen, g_jp, jp_c)
    rng_ptr.value = r
    for p in p1:
        g_jp.step_game(p)
    if sj.coins >= 12:
        for p in p2:
            g_jp.step_game(p)
        if sj.coins >= 26:
            for p in p3:
                g_jp.step_game(p)
            if sj.coins >= 51:
                for p in p4:
                    g_jp.step_game(p)
                c = sj.coins
                rec = {"rng": f"0x{r:04x}", "rng_int": r, "idx_from_us": idx, "coins": c}
                if c >= 68:
                    pass_68.append(rec)
                elif c >= 63:
                    pass_63.append(rec)
                elif c >= 58:
                    pass_58.append(rec)
    if (k + 1) % 1000 == 0:
        print(f"  {k+1}/{len(test_list)} ({time.time()-t0:.1f}s): 68c={len(pass_68)} 63c={len(pass_63)} 58c={len(pass_58)}", flush=True)

dt = time.time() - t0
print(f"\nDONE {len(test_list)} seeds in {dt:.1f}s:")
print(f"  68c: {len(pass_68)} -> {[x['rng'] for x in pass_68[:20]]}")
print(f"  63c: {len(pass_63)} -> {[x['rng'] for x in pass_63[:20]]}")
print(f"  58c: {len(pass_58)} -> {[x['rng'] for x in pass_58[:20]]}")

out = {
    "visit": "V027_BBH_100c_S2",
    "us_spawn_rng": f"0x{us_spawn_rng:04x}",
    "jp_chain_v026_rng": f"0x{jp_spawn_rng:04x}",
    "jp_idx_from_us": jp_idx,
    "tested": len(test_list),
    "elapsed_s": round(dt, 1),
    "count_68c": len(pass_68),
    "count_63c": len(pass_63),
    "count_58c": len(pass_58),
    "pass_68c": pass_68,
    "pass_63c": pass_63,
    "pass_58c": pass_58,
}
with open(OUT_JSON, "w") as f:
    json.dump(out, f, indent=2)
print(f"Saved {OUT_JSON}!")
