#!/usr/bin/env python3
"""Extract node=3074 (90c @ 56,140f, INSIDE MGR, only 2 Boos left!) from v027_in_mgr_to_32 and finish 32* @ 26.1!"""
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
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
PREV_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_in_mgr_to_32")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_90c_to_32")
SEED_90C = os.path.join(OUT_TOOL, "v027_90c_56140_mgr.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_90c_to_32.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

# Extract node=3074 from v027_in_mgr_to_32/tree.bin
raw = open(os.path.join(PREV_RUN, "tree.bin"), "rb").read()
count = struct.unpack_from("<I", raw, 0)[0]
pos = 4
parents, chunks = [], []
for _ in range(count):
    par, n = struct.unpack_from("<iI", raw, pos)
    pos += 8
    chunks.append(raw[pos:pos + 4 * n])
    pos += 4 * n
    parents.append(par)

seq = []
cur = 3074
while cur >= 0:
    seq.append(chunks[cur])
    cur = parents[cur]
seq.reverse()
blob = b"".join(seq)
pads = [GamePad(*struct.unpack_from(">Hbb", blob, off)) for off in range(0, len(blob), 4)]
hdr, _ = C.load_m64(os.path.join(OBRRT, "tools/jp_port/chain/v026.m64"))
C.save_m64(SEED_90C, hdr, pads)

# Quick inspect state at 56,140f
g = SM64GameGenerator.from_file(JP_ROM).create_game()
for p in pads:
    g.step_game(p)
sj = C.FastState(g, C.JP)
print(f"Extracted {SEED_90C}: {len(pads)}f pos={tuple(round(x,1) for x in sj.pos)} c={sj.coins} st={sj.stars} act=0x{sj.action:08x}")

# Build laser-focused atlas: Boo::HitFromBehind=98, Coin::Collect=25 (for dropped blue coins!), NO Reach100/Spawn100NearStar!
d = json.load(open(os.path.join(OUT_TOOL, "atlas_v027_in_mgr_to_32.json")))
d["config"]["exclude_directives"] = list(set(d["config"]["exclude_directives"] + [
    "Coins::Reach100", "Coins::Spawn100NearStar", "Object::Break"
]))
d["config"]["directive_weights"].update({
    "Boo::*": 95.0,
    "Boo::HitFromBehind": 98.0,
    "Coin::Collect": 25.0,
    "BigBoo::*": 0.0,
    "Star::Collect": 98.0,
    "Mission::ReachStar": 45.0,
})
for ch in d["atlas"]["children"]:
    if ch.get("name") == "Course_BBH":
        ch["params"]["directive_rules"] = [
            {
                "has_100c": False,
                "min_coins": 90,
                "max_coins": 99,
                "weights": {
                    "Boo::*": 95.0,
                    "Boo::HitFromBehind": 98.0,
                    "Coin::Collect": 25.0,
                    "BigBoo::*": 0.0,
                    "Star::Collect": 0.0,
                    "Mission::ReachStar": 0.0
                }
            },
            {
                "has_100c": False,
                "min_coins": 100,
                "weights": {
                    "Star::Collect": 98.0,
                    "Mission::ReachStar": 0.0,
                    "BigBoo::*": 0.0,
                    "Boo::*": 0.0,
                    "Coin::Collect": 0.0
                }
            },
            {
                "has_100c": True,
                "weights": {
                    "BigBoo::*": 98.0,
                    "BigBoo::Hit": 98.0,
                    "Star::Collect": 98.0,
                    "Mission::ReachStar": 45.0,
                    "Boo::*": 30.0
                }
            }
        ]
with open(ATLAS, "w") as f:
    json.dump(d, f, indent=2)

shutil.rmtree(OUT_RUN, ignore_errors=True)
os.makedirs(OUT_RUN, exist_ok=True)
best_m64 = os.path.join(OUT_RUN, "best.m64")

env = dict(os.environ)
env["RAYON_NUM_THREADS"] = "1"
env["OSS_SAVE_BUDGET_MB"] = "256"
env["OSS_MAX_SAVE_MB"] = "256"
env["OSS_ROM"] = JP_ROM
env["OSS_TRIAL_GOAL"] = "stars:32@26.1"
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "2.50", "1",
    "--seed", SEED_90C,
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print("Launching v027_90c_to_32 (2.5m 1T nice-10 Drop-2 from 56,140f 90c -> stars:32@26.1)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=220)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
st = json.load(open(os.path.join(OUT_RUN, "stats.json")))
print("cells:", st.get("cells"), "frames:", st.get("frames"))
print("groups:", [(g["name"], g["cells"], g["best_frames"]) for g in st.get("groups", [])])
ga = st.get("ga", {})
print("ga:", {k: ga.get(k) for k in ("expansions", "added", "improved", "succ", "met")})
for k, v in sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))[:8]:
    print(f"  {k:26s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} add={v.get('added',0):4d} f={v.get('frames',0):8d}")
if os.path.exists(best_m64):
    n_out = (os.path.getsize(best_m64) - 1024) // 4
    saved = 57304 - n_out
    print(f"best.m64: {n_out}f (vs chain/v027 57304f: SAVED={saved:+d}f, new_delta={4317 - saved:+d}f)")
