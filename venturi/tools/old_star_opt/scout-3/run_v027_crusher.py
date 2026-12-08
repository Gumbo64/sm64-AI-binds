#!/usr/bin/env python3
"""Drop-2 --mode speedup crusher on V027 [52015..54900] (0 BigBoo/Star hijack!) with soft-stitch anchors at all 4 coin clusters!"""
import json
import os
import shutil
import subprocess
import time

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_crusher")
LOAD_M64 = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_bbh_100c_s2_opt2.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_crusher.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

d = json.load(open(os.path.join(OUT_TOOL, "atlas_v027_75c_to_32.json")))
d["config"]["exclude_directives"] = list(set(d["config"].get("exclude_directives", []) + [
    "BigBoo::Hit", "Star::Collect", "Mission::ReachStar", "Mission::ReachRedCoinStar",
    "BlueCoinSwitch::Press", "BlueCoinSwitch::Run", "BlueCoinSwitch::Chain",
    "HiddenBlueCoin::Collect", "MerryGoRound::Enter", "Npc::Talk"
]))
d["config"]["directive_weights"].update({
    "Door::Enter": 1.2,
    "Boo::*": 70.0,
    "Boo::HitFromBehind": 80.0,
    "MrI::Circle": 65.0,
    "Coin::Collect": 35.0,
    "Coins::ClusterTour": 45.0,
    "Coins::Milestone": 40.0,
    "TwoStar::CoinRun": 35.0,
    "Coins::Reach100": 45.0,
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
                    "Door::Enter": 1.2,
                    "Boo::*": 70.0,
                    "Boo::HitFromBehind": 80.0,
                    "MrI::Circle": 65.0,
                    "Coin::Collect": 35.0,
                    "Coins::ClusterTour": 45.0,
                    "Coins::Milestone": 40.0,
                    "TwoStar::CoinRun": 35.0,
                    "Coins::Reach100": 45.0,
                    "BigBoo::*": 0.0,
                    "Star::Collect": 0.0,
                    "MerryGoRound::Enter": 0.0
                }
            }
        ]
        # Add soft-stitch anchors across ALL 4 walking gaps in [52015..54900]!
        ch["children"].extend([
            {
                "kind": "RngLens",
                "name": "BBH_SECourtyard_43",
                "params": {
                    "level": 4, "area": 1,
                    "center": [2358.0, -204.0, 6708.0],
                    "radius": 1400.0,
                    "grid_log2": 0, "rng_buckets": 4, "gt_mod": 0,
                    "min_coins": 43, "max_coins": 65,
                    "stitch": {"bridge_frames": 35, "rng_match": "any"}
                }
            },
            {
                "kind": "RngLens",
                "name": "BBH_Backyard_50",
                "params": {
                    "level": 4, "area": 1,
                    "center": [644.0, -204.0, -2670.0],
                    "radius": 1400.0,
                    "grid_log2": 0, "rng_buckets": 4, "gt_mod": 0,
                    "min_coins": 50, "max_coins": 75,
                    "stitch": {"bridge_frames": 35, "rng_match": "any"}
                }
            },
            {
                "kind": "RngLens",
                "name": "BBH_NWRoom_65",
                "params": {
                    "level": 4, "area": 1,
                    "center": [-1666.0, 0.0, -446.0],
                    "radius": 1000.0,
                    "grid_log2": 0, "rng_buckets": 4, "gt_mod": 0,
                    "min_coins": 63, "max_coins": 80,
                    "stitch": {"bridge_frames": 35, "rng_match": "any"}
                }
            },
            {
                "kind": "RngLens",
                "name": "BBH_Shed_75",
                "params": {
                    "level": 4, "area": 1,
                    "center": [-2384.0, -204.0, 5013.0],
                    "radius": 1200.0,
                    "grid_log2": 0, "rng_buckets": 4, "gt_mod": 0,
                    "min_coins": 75, "max_coins": 90,
                    "stitch": {"bridge_frames": 35, "rng_match": "any"}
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
env["OSS_SPEED_TO"] = "54920"
env["OSS_CORRIDOR"] = "off"
env["OSS_SPEED_EXPLORE"] = "0.35"
env["OSS_PROP"] = "0.55"
env["OSS_GA_TARGET"] = "hybrid"
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "3.50", "5",
    "--mode", "speedup",
    "--load-m64", LOAD_M64,
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print("Launching v027_crusher (3.5m 1T nice-10 Drop-2 on [52015..54920], 4 soft-stitch anchors, CORRIDOR=off)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=280)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
if os.path.exists(os.path.join(OUT_RUN, "stats.json")):
    st = json.load(open(os.path.join(OUT_RUN, "stats.json")))
    print("cells:", st.get("cells"), "frames:", st.get("frames"))
    print("groups:", [(g["name"], g["cells"], g["best_frames"]) for g in st.get("groups", [])])
    print("speed:", json.dumps(st.get("speed", {}))[:900])
    ga = st.get("ga", {})
    print("ga:", {k: ga.get(k) for k in ("expansions", "added", "improved", "succ", "met")})
    for k, v in sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))[:10]:
        print(f"  {k:26s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} add={v.get('added',0):4d} f={v.get('frames',0):8d}")
if os.path.exists(best_m64):
    n_out = (os.path.getsize(best_m64) - 1024) // 4
    saved = 57304 - n_out
    print(f"best.m64: {n_out}f (vs chain/v027 57304f: SAVED={saved:+d}f, new_delta={4317 - saved:+d}f)")
