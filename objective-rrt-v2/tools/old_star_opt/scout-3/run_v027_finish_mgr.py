#!/usr/bin/env python3
"""Finish V027 BBH:100c+S2 from v027_speedup_win's 76c @ 54,668f Merry-Go-Round cells (all 5 Boos alive -> 101c + S2)!"""
import json
import os
import shutil
import subprocess
import time

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
PREV_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_speedup_win")
PREV_ATLAS = os.path.join(OBRRT, "tools/old_star_opt/scout-3/atlas_v027_speedup_win.json")
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_finish_mgr")
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_mgr.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

d = json.load(open(PREV_ATLAS))
dw = d["config"]["directive_weights"]
dw["Door::Enter"] = 0.0
dw["MerryGoRound::Enter"] = 0.0
dw["Boo::*"] = 55.0
dw["Coins::Spawn100NearStar"] = 45.0
dw["Coins::ClusterTour"] = 35.0
dw["Coins::Reach100"] = 35.0
dw["TwoStar::CoinRun"] = 35.0
dw["Coins::Milestone"] = 25.0
dw["Coin::Collect"] = 12.0
dw["BigBoo::*"] = 0.0
dw["Star::Collect"] = 45.0

for ch in d["atlas"]["children"]:
    if ch.get("name") == "Course_BBH":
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
                    "Door::Enter": 0.0,
                    "MerryGoRound::Enter": 0.0,
                    "Boo::*": 55.0,
                    "Coins::Spawn100NearStar": 45.0,
                    "Coins::ClusterTour": 35.0,
                    "Coins::Reach100": 35.0,
                }
            },
            {
                "has_100c": False,
                "min_coins": 100,
                "weights": {
                    "Star::Collect": 60.0,
                    "Mission::ReachStar": 0.0,
                    "BigBoo::*": 0.0,
                    "Boo::*": 0.0,
                    "Door::Enter": 0.0,
                }
            },
            {
                "has_100c": True,
                "weights": {
                    "Star::Collect": 60.0,
                    "Mission::ReachStar": 30.0,
                    "BigBoo::*": 60.0,
                    "Boo::*": 0.0,
                    "Door::Enter": 0.0,
                    "MerryGoRound::Enter": 0.0,
                }
            },
        ]

with open(ATLAS, "w") as f:
    json.dump(d, f, indent=2)

shutil.rmtree(OUT_RUN, ignore_errors=True)
os.makedirs(OUT_RUN, exist_ok=True)
best_m64 = os.path.join(OUT_RUN, "best.m64")

env = dict(os.environ)
env["RAYON_NUM_THREADS"] = "1"
env["OSS_SAVE_BUDGET_MB"] = "384"
env["OSS_MAX_SAVE_MB"] = "384"
env["OSS_ROM"] = JP_ROM
env["OSS_TRIAL_FROM"] = "54650"
env["OSS_TRIAL_GOAL"] = "stars:32@26.1"
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "2.50", "1",
    "--mode", "explore",
    "--load-run", PREV_RUN,
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print("Launching v027_finish_mgr (1T nice-10, 2.5m from 76c @ 54,668f in Merry-Go-Round)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=240)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
if os.path.exists(os.path.join(OUT_RUN, "stats.json")):
    st = json.load(open(os.path.join(OUT_RUN, "stats.json")))
    print("cells:", st.get("cells"), "frames:", st.get("frames"))
    print("groups:", [(g["name"], g["cells"], g["best_frames"]) for g in st.get("groups", [])])
    ga = st.get("ga", {})
    print("ga:", {k: ga.get(k) for k in ("expansions", "added", "improved", "succ", "met")})
    for k, v in sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))[:12]:
        print(f"  {k:26s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} add={v.get('added',0):4d} f={v.get('frames',0):8d}")
if os.path.exists(best_m64):
    n_out = (os.path.getsize(best_m64) - 1024) // 4
    saved = 57304 - n_out
    print(f"best.m64: {n_out}f (old=57304f, SAVED={saved:+d}f, new_delta={4317 - saved:+d}f)")
else:
    print("No best.m64! stderr:", proc.stderr[-600:])
