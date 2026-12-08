#!/usr/bin/env python3
"""Run clean 3.0m 1T nice-10 explore from v027_75c_54276_freshmgr.m64 (75c, mgr_killed=0) -> Merry-Go-Round 100c + S2!"""
import json
import os
import shutil
import subprocess
import time

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_75c_to_32")
SEED = os.path.join(OUT_TOOL, "v027_75c_54276_freshmgr.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_75c_to_32.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

d = json.load(open(os.path.join(OBRRT, "oss2/atlases/coin100_bbh.json")))
d["version"] = "jp"
dw = d["config"]["directive_weights"]
dw["MerryGoRound::Enter"] = 55.0
dw["Boo::*"] = 50.0
dw["Coins::Reach100"] = 40.0
dw["Coins::Spawn100NearStar"] = 45.0
dw["Coins::ClusterTour"] = 32.0
dw["Coins::Milestone"] = 24.0
dw["TwoStar::CoinRun"] = 30.0
dw["Coin::Collect"] = 18.0
dw["Door::Enter"] = 1.5
dw["BigBoo::*"] = 0.0
dw["Star::Collect"] = 45.0

for ch in d["atlas"]["children"]:
    if ch.get("name") == "Course_BBH":
        ch["params"].pop("min_keys", None)
        ch["params"].pop("max_keys", None)
        ch["params"]["min_stars"] = 30
        ch["params"]["max_stars"] = 32
        ch["params"]["stage_bonus"] = 60
        ch["params"]["progress"] = {
            "kind": "thresholds",
            "steps": [
                {"max_y": -1800.0, "bonus": 40},
                {"max_y": -400.0, "bonus": 20},
            ]
        }
        ch["params"]["directive_rules"] = [
            {
                "has_100c": False,
                "max_coins": 99,
                "weights": {
                    "Star::Collect": 0.0,
                    "Mission::ReachStar": 0.0,
                    "Mission::ReachRedCoinStar": 0.0,
                    "Npc::Talk": 0.0,
                    "BigBoo::*": 0.0,
                    "Door::Enter": 1.5,
                    "MerryGoRound::Enter": 55.0,
                    "Boo::*": 50.0,
                    "Coin::Collect": 18.0,
                    "Coins::Reach100": 40.0,
                    "Coins::Spawn100NearStar": 45.0,
                    "Coins::ClusterTour": 32.0,
                }
            },
            {
                "has_100c": False,
                "min_coins": 100,
                "weights": {
                    "Star::Collect": 65.0,
                    "Mission::ReachStar": 0.0,
                    "BigBoo::*": 0.0,
                    "Boo::*": 0.0,
                    "Door::Enter": 0.0,
                    "MerryGoRound::Enter": 0.0,
                }
            },
            {
                "has_100c": True,
                "weights": {
                    "Star::Collect": 65.0,
                    "Mission::ReachStar": 35.0,
                    "BigBoo::*": 65.0,
                    "Boo::*": 20.0,
                    "Door::Enter": 0.5,
                    "MerryGoRound::Enter": 20.0,
                }
            },
        ]
        ch["children"] = [
            {"kind": "ObjectCount", "name": "MGRBoos", "params": {"bhv": ["bhvMerryGoRoundBoo"], "max_count": 6}},
            {"kind": "BigBooHit", "name": "BBHBigBoo", "params": {"max_dist": 2000}},
            {"kind": "StarCollect", "name": "BBHStar", "params": {"step": 400, "max_dist": 1600, "emit_pos": False}},
        ]

with open(ATLAS, "w") as f:
    json.dump(d, f, indent=2)

shutil.rmtree(OUT_RUN, ignore_errors=True)
os.makedirs(OUT_RUN, exist_ok=True)
best_m64 = os.path.join(OUT_RUN, "best.m64")
n_seed = (os.path.getsize(SEED) - 1024) // 4

env = dict(os.environ)
env["RAYON_NUM_THREADS"] = "1"
env["OSS_SAVE_BUDGET_MB"] = "384"
env["OSS_MAX_SAVE_MB"] = "384"
env["OSS_ROM"] = JP_ROM
env["OSS_TRIAL_FROM"] = str(n_seed)
env["OSS_TRIAL_GOAL"] = "stars:32@26.1"
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "3.00", "1",
    "--mode", "explore",
    "--seed", SEED,
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print(f"Launching v027_75c_to_32 (1T nice-10, 3.0m from {n_seed}f, 75c, mgr_killed=0 -> 100c + S2)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=260)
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
    cells = [json.loads(l) for l in open(os.path.join(OUT_RUN, "cells.jsonl"))]
    after = [c for c in cells if c["frames"] >= n_seed]
    cp = {}; st_h = {}; min_y = 9999
    for c in after:
        for oid, fid, val in c["key"]:
            if oid == 0 and fid == 2: st_h[val] = st_h.get(val, 0) + 1
            if oid == 5 and fid == 9: cp[val] = cp.get(val, 0) + 1
            if oid == 5 and fid == 0:
                y = (((val >> 10) & 0x3FF) - (1024 if ((val >> 10) & 0x3FF) >= 512 else 0)) * 256
                if y < min_y: min_y = y
    print(f"after={len(after)}, min_y={min_y}, stars={sorted(st_h.items())}, top_coins={sorted(cp.items())[-10:]}")
if os.path.exists(best_m64):
    n_out = (os.path.getsize(best_m64) - 1024) // 4
    saved = 57304 - n_out
    print(f"best.m64: {n_out}f (old=57304f, SAVED={saved:+d}f, new_delta={4317 - saved:+d}f)")
