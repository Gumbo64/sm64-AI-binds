#!/usr/bin/env python3
"""Extract node=47473 (81c @ 54,895f in Merry-Go-Round) from v027_finish_mgr/tree.bin, verify in JP WASM, and finish 81c -> 100c + S2!"""
import json
import os
import shutil
import struct
import subprocess
import sys
import time

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
TREE_BIN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_finish_mgr/tree.bin")
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_mgr_clean")
SEED_OUT = os.path.join(OUT_TOOL, "v027_mgr_81c_54895.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_mgr.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

# 1. Extract node 47473 from tree.bin
raw = open(TREE_BIN, "rb").read()
count = struct.unpack_from("<I", raw, 0)[0]
off = 4
parents = [0] * count
slices = [b""] * count
for i in range(count):
    par, n = struct.unpack_from("<iI", raw, off)
    off += 8
    parents[i] = par
    slices[i] = raw[off:off + 4 * n]
    off += 4 * n

node = 47473
chain = []
cur = node
while cur >= 0:
    chain.append(slices[cur])
    cur = parents[cur]
chain.reverse()
pad_bytes = b"".join(chain)
n_frames = len(pad_bytes) // 4
print(f"Extracted node {node}: {n_frames} frames!")

# Convert to GamePads (M64 format: button u16 LE? Wait: check tree.bin GamePad endianness vs M64!)
# Let's check against chain/v026.m64 first 50 frames!
hdr, v026_pads = C.load_m64("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/v026.m64")
# In oss2, GamePad is [u8; 4] = m64 format (big-endian u16 buttons, i8 sx, i8 sy)!
pads = []
for i in range(n_frames):
    b0, b1, sx, sy = struct.unpack_from("<BBbb", pad_bytes, i * 4)
    # Check endianness on frame 0..100
    btn = (b0 << 8) | b1
    pads.append(GamePad(btn, sx, sy))

# Verify prefix match vs v026_pads (50113 frames)
mism_be = sum(1 for i in range(len(v026_pads)) if pads[i] != v026_pads[i])
if mism_be > 10:
    # Try little-endian u16 button
    pads = []
    for i in range(n_frames):
        btn, sx, sy = struct.unpack_from("<Hbb", pad_bytes, i * 4)
        pads.append(GamePad(btn, sx, sy))
    mism_le = sum(1 for i in range(len(v026_pads)) if pads[i] != v026_pads[i])
    print(f"Endian check: BE mism={mism_be}, LE mism={mism_le} -> using LE")
else:
    print(f"Endian check: BE mism={mism_be} -> using BE")

# Replay extracted seed in live JP WASM to verify!
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
g = jp_gen.create_game()
sj = C.FastState(g, C.JP)
for p in pads:
    g.step_game(p)
print(f"VERIFIED EXTRACTED SEED: f={len(pads)} lvl={sj.level}.{sj.area} st={sj.stars} coins={sj.coins} rc={sj.red_coins} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) act=0x{sj.action:08x} bbh_mask=0x{sj.course_stars[4]:02x}")
C.save_m64(SEED_OUT, hdr, pads)

# 2. Run clean 2.0m 1T nice-10 explore directly from SEED_OUT (zero 30k-cell bloat!)
shutil.rmtree(OUT_RUN, ignore_errors=True)
os.makedirs(OUT_RUN, exist_ok=True)
best_m64 = os.path.join(OUT_RUN, "best.m64")

env = dict(os.environ)
env["RAYON_NUM_THREADS"] = "1"
env["OSS_SAVE_BUDGET_MB"] = "384"
env["OSS_MAX_SAVE_MB"] = "384"
env["OSS_ROM"] = JP_ROM
env["OSS_TRIAL_FROM"] = str(len(pads))
env["OSS_TRIAL_GOAL"] = "stars:32@26.1"
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "2.00", "1",
    "--mode", "explore",
    "--seed", SEED_OUT,
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print(f"Launching CLEAN 2.0m 1T explore from {len(pads)}f (81c in Merry-Go-Round -> 100c + S2)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=200)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
if os.path.exists(os.path.join(OUT_RUN, "stats.json")):
    st = json.load(open(os.path.join(OUT_RUN, "stats.json")))
    print("cells:", st.get("cells"), "frames:", st.get("frames"))
    print("groups:", [(g["name"], g["cells"], g["best_frames"]) for g in st.get("groups", [])])
    ga = st.get("ga", {})
    print("ga:", {k: ga.get(k) for k in ("expansions", "added", "improved", "succ", "met")})
    for k, v in sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))[:10]:
        print(f"  {k:26s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} add={v.get('added',0):4d} f={v.get('frames',0):8d}")
if os.path.exists(best_m64):
    n_out = (os.path.getsize(best_m64) - 1024) // 4
    saved = 57304 - n_out
    print(f"best.m64: {n_out}f (old=57304f, SAVED={saved:+d}f, new_delta={4317 - saved:+d}f)")
