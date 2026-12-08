#!/usr/bin/env python3
"""OPT #2 Drop-2 --mode speedup on v027_bbh_100c_s2_opt1.m64 [52015..56725] (OSS_CORRIDOR=off + soft-stitch anchors at Shed/BaseDoor2/MGR)!"""
import json
import os
import shutil
import subprocess
import time

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_opt2_speedup")
LOAD_M64 = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_bbh_100c_s2_opt1.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_opt2_speedup.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

d = json.load(open(os.path.join(OUT_TOOL, "atlas_v027_75c_to_32.json")))
d["config"]["exclude_directives"] = list(set(d["config"].get("exclude_directives", []) + [
    "BlueCoinSwitch::Press", "BlueCoinSwitch::Run", "BlueCoinSwitch::Chain",
    "HiddenBlueCoin::Collect", "Npc::Talk"
]))
d["config"]["directive_weights"].update({
    "Door::Enter": 1.0,
    "MerryGoRound::Enter": 45.0,
    "Boo::*": 65.0,
    "Boo::HitFromBehind": 75.0,
    "MrI::Circle": 45.0,
    "Coin::Collect": 20.0,
    "Coins::ClusterTour": 25.0,
    "TwoStar::CoinRun": 25.0,
    "Coins::Reach100": 45.0,
    "Coins::Spawn100NearStar": 50.0,
    "BigBoo::*": 0.0,
    "Star::Collect": 70.0,
})
for ch in d["atlas"]["children"]:
    if ch.get("name") == "Course_BBH":
        ch["params"]["directive_rules"] = [
            {
                "has_100c": False,
                "max_coins": 79,
                "weights": {
                    "Star::Collect": 0.0,
                    "Mission::ReachStar": 0.0,
                    "BigBoo::*": 0.0,
                    "Door::Enter": 1.0,
                    "MerryGoRound::Enter": 35.0,
                    "Boo::*": 65.0,
                    "Boo::HitFromBehind": 75.0,
                    "MrI::Circle": 45.0,
                    "Coin::Collect": 22.0,
                    "Coins::ClusterTour": 30.0,
                    "TwoStar::CoinRun": 25.0,
                    "Coins::Reach100": 45.0,
                    "Coins::Spawn100NearStar": 45.0
                }
            },
            {
                "has_100c": False,
                "min_coins": 80,
                "max_coins": 99,
                "weights": {
                    "Star::Collect": 0.0,
                    "Mission::ReachStar": 0.0,
                    "BigBoo::*": 0.0,
                    "Door::Enter": 1.0,
                    "MerryGoRound::Enter": 70.0,
                    "Boo::*": 85.0,
                    "Boo::HitFromBehind": 90.0,
                    "Coin::Collect": 25.0,
                    "Coins::Reach100": 50.0,
                    "Coins::Spawn100NearStar": 55.0
                }
            },
            {
                "has_100c": False,
                "min_coins": 100,
                "weights": {
                    "Star::Collect": 95.0,
                    "Mission::ReachStar": 0.0,
                    "BigBoo::*": 0.0,
                    "Boo::*": 0.0,
                    "Door::Enter": 0.5,
                    "MerryGoRound::Enter": 0.0
                }
            },
            {
                "has_100c": True,
                "weights": {
                    "Star::Collect": 95.0,
                    "Mission::ReachStar": 45.0,
                    "BigBoo::*": 90.0,
                    "BigBoo::Hit": 95.0,
                    "Boo::*": 20.0,
                    "Door::Enter": 0.5
                }
            }
        ]
        # Add soft-stitch RngLens anchors at Shed MrI (75c), Base_Door2 (80c), and MGR Room (80c)!
        ch["children"].extend([
            {
                "kind": "RngLens",
                "name": "BBHShed80Stitch",
                "params": {
                    "level": 4, "area": 1,
                    "center": [-2400.0, -204.0, 5050.0],
                    "radius": 1000.0,
                    "grid_log2": 0, "rng_buckets": 4, "gt_mod": 0,
                    "min_coins": 75, "max_coins": 100,
                    "stitch": {"bridge_frames": 30, "rng_match": "any"}
                }
            },
            {
                "kind": "RngLens",
                "name": "BBHBaseDoor2Stitch",
                "params": {
                    "level": 4, "area": 1,
                    "center": [0.0, -2457.0, 1800.0],
                    "radius": 800.0,
                    "grid_log2": 0, "rng_buckets": 4, "gt_mod": 0,
                    "min_coins": 80, "max_coins": 100,
                    "stitch": {"bridge_frames": 30, "rng_match": "any"}
                }
            },
            {
                "kind": "RngLens",
                "name": "BBHMgrRoomStitch",
                "params": {
                    "level": 4, "area": 1,
                    "center": [-1000.0, -2500.0, 400.0],
                    "radius": 1200.0,
                    "grid_log2": 0, "rng_buckets": 4, "gt_mod": 0,
                    "min_coins": 80, "max_coins": 100,
                    "stitch": {"bridge_frames": 30, "rng_match": "any"}
                }
            },
        ])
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
env["OSS_SPEED_FROM"] = "52015"
env["OSS_SPEED_TO"] = "56725"
env["OSS_CORRIDOR"] = "off"
env["OSS_SPEED_EXPLORE"] = "0.30"
env["OSS_PROP"] = "0.45"
env["OSS_GA_TARGET"] = "hybrid"
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "3.50", "2",
    "--mode", "speedup",
    "--load-m64", LOAD_M64,
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print("Launching v027_opt2_speedup (3.5m 1T nice-10 Drop-2 on [52015..56725], CORRIDOR=off + soft-stitch anchors)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=280)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
if os.path.exists(os.path.join(OUT_RUN, "stats.json")):
    st = json.load(open(os.path.join(OUT_RUN, "stats.json")))
    print("cells:", st.get("cells"), "frames:", st.get("frames"))
    print("groups:", [(g["name"], g["cells"], g["best_frames"]) for g in st.get("groups", [])])
    print("speed:", json.dumps(st.get("speed", {}))[:700])
    ga = st.get("ga", {})
    print("ga:", {k: ga.get(k) for k in ("expansions", "added", "improved", "succ", "met")})
    for k, v in sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))[:10]:
        print(f"  {k:26s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} add={v.get('added',0):4d} f={v.get('frames',0):8d}")
if os.path.exists(best_m64):
    n_out = (os.path.getsize(best_m64) - 1024) // 4
    saved = 57304 - n_out
    print(f"best.m64: {n_out}f (vs chain/v027 57304f: SAVED={saved:+d}f, new_delta={4317 - saved:+d}f)")
