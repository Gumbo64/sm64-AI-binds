#!/usr/bin/env python3
"""Step 1: Sprint straight from 54,276f (75c @ (-1666,0,-446)) into the Merry-Go-Round (y<=-2000) in ~300-500f!"""
import json
import os
import shutil
import subprocess
import time

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_fast_mgr_drop")
SEED = os.path.join(OUT_TOOL, "v027_75c_54276_freshmgr.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_fast_mgr_drop.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

d = json.load(open(os.path.join(OUT_TOOL, "atlas_v027_75c_to_32.json")))
dw = d["config"]["directive_weights"]
# Pure sprint into Merry-Go-Round: disable all coin/Boo/enemy distractions until y <= -2000!
for k in list(dw.keys()):
    dw[k] = 0.0
dw["MerryGoRound::Enter"] = 90.0
dw["Door::Enter"] = 18.0
dw["Mario::PosDist"] = 5.0

for ch in d["atlas"]["children"]:
    if ch.get("name") == "Course_BBH":
        ch["params"]["key_coins"] = True
        ch["params"]["key_coin_pareto"] = True
        ch["params"]["key_supply_sig"] = False
        ch["params"]["key_red_coins"] = False
        ch["params"]["key_red_coin_mask"] = False
        ch["params"]["directive_rules"] = []
        # Reward leaving West Room -> Foyer -> Shed OR 1F East Room -> dropping to y<=-2000!
        ch["params"]["progress"] = {
            "kind": "thresholds",
            "steps": [
                {"max_y": -2000.0, "bonus": 100},
                {"max_y": -500.0, "bonus": 60},
                {"min_z": 2200.0, "bonus": 30},
                {"min_x": -1000.0, "bonus": 15},
            ]
        }
        ch["children"] = []

with open(ATLAS, "w") as f:
    json.dump(d, f, indent=2)

shutil.rmtree(OUT_RUN, ignore_errors=True)
os.makedirs(OUT_RUN, exist_ok=True)
n_seed = (os.path.getsize(SEED) - 1024) // 4

env = dict(os.environ)
env["RAYON_NUM_THREADS"] = "1"
env["OSS_SAVE_BUDGET_MB"] = "256"
env["OSS_MAX_SAVE_MB"] = "256"
env["OSS_ROM"] = JP_ROM
env["OSS_TRIAL_FROM"] = str(n_seed)
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "1.00", "1",
    "--mode", "explore",
    "--seed", SEED,
    "--out", OUT_RUN,
]
print(f"Launching 60s 1T sprint from {n_seed}f (75c) straight into Merry-Go-Round...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=110)
print(f"Done in {time.time()-t0:.1f}s rc={proc.returncode}")
cells = [json.loads(l) for l in open(os.path.join(OUT_RUN, "cells.jsonl"))]
mgr = []
for c in cells:
    if c["frames"] < n_seed: continue
    for oid, fid, val in c["key"]:
        if oid == 5 and fid == 0:
            x = (((val >> 20) & 0x3FF) - (1024 if ((val >> 20) & 0x3FF) >= 512 else 0)) * 256
            y = (((val >> 10) & 0x3FF) - (1024 if ((val >> 10) & 0x3FF) >= 512 else 0)) * 256
            z = ((val & 0x3FF) - (1024 if (val & 0x3FF) >= 512 else 0)) * 256
            if y <= -2000:
                mgr.append((c["frames"], (x, y, z), c["id"], c["node"]))
mgr.sort()
print(f"Found {len(mgr)} MGR cells! Earliest 10 (vs 55,827f / 56,276f before!):")
for m in mgr[:10]:
    print(f"  f={m[0]:5d} (+{m[0]-n_seed:4d}f) pos={m[1]} cell={m[2]} node={m[3]}")
