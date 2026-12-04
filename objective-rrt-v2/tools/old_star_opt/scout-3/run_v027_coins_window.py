#!/usr/bin/env python3
"""Windowed Drop-2 --guide-m64 speedup on V027 0c->75c ONLY ([50598..54400], US 7310M [35167..36660]) — ZERO BigBoo/Star hijack!"""
import json
import os
import shutil
import subprocess
import time

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_coins_window")
LOAD_M64 = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_bbh_100c_s2_opt2.m64")
GUIDE_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"
US_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64"
if not os.path.exists(US_ROM):
    US_ROM = "/workspaces/sm64-combined/baserom.us.z64"
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_coins_window.json")

d = json.load(open(os.path.join(OUT_TOOL, "atlas_v027_opt2_speedup.json")))
d["config"]["exclude_directives"] = list(set(d["config"].get("exclude_directives", []) + [
    "BigBoo::Hit", "Star::Collect", "Mission::ReachStar", "Mission::ReachRedCoinStar",
    "MerryGoRound::Enter", "Npc::Talk"
]))
# Re-enable BlueCoinSwitch::Chain for early 0c->43c improvements if needed!
d["config"]["exclude_directives"] = [
    x for x in d["config"]["exclude_directives"]
    if x not in ("BlueCoinSwitch::Press", "BlueCoinSwitch::Run", "BlueCoinSwitch::Chain", "HiddenBlueCoin::Collect")
]
d["config"]["directive_weights"].update({
    "Boo::HitFromBehind": 95.0,
    "Boo::*": 85.0,
    "MrI::Circle": 75.0,
    "BlueCoinSwitch::Chain": 65.0,
    "Coins::ClusterTour": 60.0,
    "Coin::Collect": 45.0,
    "Coins::Milestone": 40.0,
    "TwoStar::CoinRun": 45.0,
    "RedCoin::Next": 35.0,
    "Door::Enter": 1.5,
    "BigBoo::*": 0.0,
    "Star::Collect": 0.0,
})
for ch in d["atlas"]["children"]:
    if ch.get("name") == "Course_BBH":
        ch["params"]["coin_step"] = 5
        ch["params"]["directive_rules"] = [
            {
                "has_100c": False,
                "max_coins": 84,
                "weights": {
                    "Boo::HitFromBehind": 95.0,
                    "Boo::*": 85.0,
                    "MrI::Circle": 75.0,
                    "BlueCoinSwitch::Chain": 65.0,
                    "Coins::ClusterTour": 60.0,
                    "Coin::Collect": 45.0,
                    "Coins::Milestone": 40.0,
                    "TwoStar::CoinRun": 45.0,
                    "RedCoin::Next": 35.0,
                    "Door::Enter": 1.5,
                    "BigBoo::*": 0.0,
                    "Star::Collect": 0.0,
                    "MerryGoRound::Enter": 0.0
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
env["OSS_SAVE_BUDGET_MB"] = "384"
env["OSS_MAX_SAVE_MB"] = "384"
env["OSS_SPEED_FROM"] = "50598"
env["OSS_SPEED_TO"] = "54400"
env["OSS_SELECT"] = "route"
env["OSS_SPEED_EXPLORE"] = "0.25"
env["OSS_PROP"] = "0.50"
env["OSS_GA_TARGET"] = "hybrid"
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "3.00", "4",
    "--mode", "speedup",
    "--rom", JP_ROM,
    "--load-m64", LOAD_M64,
    "--guide-m64", GUIDE_M64,
    "--guide-rom", US_ROM,
    "--guide-from", "35167",
    "--guide-to", "36660",
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print("Launching v027_coins_window (3.0m 1T nice-10 Drop-2, 0c->75c [50598..54400] guided by US [35167..36660])...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=260)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
if os.path.exists(os.path.join(OUT_RUN, "stats.json")):
    st = json.load(open(os.path.join(OUT_RUN, "stats.json")))
    print("cells:", st.get("cells"), "frames:", st.get("frames"))
    print("groups:", [(g["name"], g["cells"], g["best_frames"]) for g in st.get("groups", [])])
    print("human_path_adherence:", st.get("speed", {}).get("human_path_adherence"))
    ga = st.get("ga", {})
    for k, v in sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))[:10]:
        print(f"  {k:26s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} add={v.get('added',0):4d} f={v.get('frames',0):8d}")

# Print earliest cell per coin bucket >= 40!
cells = [json.loads(l) for l in open(os.path.join(OUT_RUN, "cells.jsonl"))]
by_c = {}
for c in cells:
    k = {(g, d): v for g, d, v in c["key"]}
    if k.get((0, 0)) == 1025 and k.get((0, 2)) == 30:
        cb = k.get((5, 9), 0)
        if cb >= 40 and (cb not in by_c or c["frames"] < by_c[cb][0]):
            by_c[cb] = (c["frames"], c["node"])
print("=== Earliest coin buckets (30* BBH) ===")
for cb in sorted(by_c.keys()):
    print(f"  coins_b={cb:3d}: best_f={by_c[cb][0]} node={by_c[cb][1]}")
