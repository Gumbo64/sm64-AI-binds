#!/usr/bin/env python3
"""Stage B for V023 BBH:S1: from v023_boos0.m64 (all 5 Ghost Hunt Boos dead -> Big Boo active!) -> 27* @ 26.1."""
import json
import os
import shutil
import subprocess
import sys
import time

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v023_stage_b")
SEED = os.path.join(OUT_TOOL, "v023_boos0.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v023_stage_b.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

atlas = {
    "name": "V023_StageB_BigBoo",
    "version": "jp",
    "config": {
        "tech": "all,-moatwarp",
        "tech_explore": "all,-movement,hyperwalk,blj,safeland,-moatwarp,-fastexit",
        "exclude_directives": [
            "Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait",
            "MrI::Circle", "MrI::Climb", "Coin::Collect", "Coins::ClusterTour",
            "Coins::Reach100", "Coins::Milestone", "TwoStar::CoinRun",
            "RedCoin::Next", "RedCoin::Chain2", "MerryGoRound::Enter", "Npc::Talk"
        ],
        "near_star_boost": [24.0, 28.0],
        "directive_weights": {
            "BigBoo::Hit": 95.0,
            "BigBoo::*": 90.0,
            "Star::Collect": 98.0,
            "Mission::ReachStar": 45.0,
            "Boo::GhostHunt": 35.0,
            "Boo::HitFromBehind": 35.0,
            "Door::Enter": 3.0
        }
    },
    "atlas": {
        "kind": "Root",
        "name": "V023Root",
        "params": {
            "grid_log2": 10,
            "key_red_coins": False,
            "key_holding": False,
            "key_ddd_sub": True,
            "key_save_mask": 520094478,
            "key_course_stars": True
        },
        "children": [
            {"kind": "Busy", "name": "Busy", "params": {}},
            {"kind": "DialogOption", "name": "Dialog", "params": {}},
            {"kind": "SaveMenuOption", "name": "SaveMenu", "params": {}},
            {"kind": "ActSelectOption", "name": "ActSelect", "params": {}},
            {
                "kind": "Stage",
                "name": "Course_BBH",
                "params": {
                    "level": 4,
                    "min_stars": 26,
                    "max_stars": 27,
                    "grid_log2": 8,
                    "y_grid_log2": 8,
                    "key_coins": False,
                    "key_red_coins": False,
                    "stage_bonus": 60,
                    "directive_rules": [
                        {
                            "weights": {
                                "BigBoo::Hit": 95.0,
                                "BigBoo::*": 90.0,
                                "Star::Collect": 98.0,
                                "Mission::ReachStar": 45.0,
                                "Boo::GhostHunt": 35.0,
                                "Boo::HitFromBehind": 35.0,
                                "Door::Enter": 3.0
                            }
                        }
                    ]
                },
                "children": [
                    {
                        "kind": "ObjectCount",
                        "name": "BBHGhostHuntBoos",
                        "params": {
                            "bhv": ["bhvGhostHuntBoo"],
                            "max_count": 5
                        }
                    },
                    {
                        "kind": "BigBooHit",
                        "name": "BBHGhostHuntBigBoo",
                        "params": {
                            "max_dist": 2500
                        }
                    },
                    {
                        "kind": "StarCollect",
                        "name": "BBHStarS1",
                        "params": {
                            "step": 400,
                            "max_dist": 2000,
                            "emit_pos": False
                        }
                    }
                ]
            },
            {
                "kind": "Stage",
                "name": "Hub_Exit_BBH",
                "params": {
                    "level": 26,
                    "area": 1,
                    "min_stars": 27,
                    "grid_log2": 9,
                    "stage_bonus": 100
                },
                "children": []
            }
        ]
    }
}

with open(ATLAS, "w") as f:
    json.dump(atlas, f, indent=2)

shutil.rmtree(OUT_RUN, ignore_errors=True)
os.makedirs(OUT_RUN, exist_ok=True)
best_m64 = os.path.join(OUT_RUN, "best.m64")

env = dict(os.environ)
env["RAYON_NUM_THREADS"] = "1"
env["OSS_SAVE_BUDGET_MB"] = "256"
env["OSS_MAX_SAVE_MB"] = "256"
env["OSS_ROM"] = JP_ROM
env["OSS_TRIAL_GOAL"] = "stars:27@26.1"
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "2.00", "1",
    "--seed", SEED,
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print("Launching v023_stage_b (2.0m 1T nice-10 from v023_boos0.m64 -> stars:27@26.1)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=180)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
if proc.returncode != 0:
    print("STDERR:", proc.stderr[-1000:])
st = json.load(open(os.path.join(OUT_RUN, "stats.json")))
print("cells:", st.get("cells"), "frames:", st.get("frames"))
print("groups:", [(g["name"], g["cells"], g["best_frames"]) for g in st.get("groups", [])])
ga = st.get("ga", {})
print("ga:", {k: ga.get(k) for k in ("expansions", "added", "improved", "succ", "met")})
for k, v in sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))[:10]:
    print(f"  {k:26s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} add={v.get('added',0):4d} f={v.get('frames',0):8d}")
if os.path.exists(best_m64):
    n_out = (os.path.getsize(best_m64) - 1024) // 4
    saved = 46562 - n_out
    print(f"best.m64: {n_out}f (vs chain/v023 46562f: SAVED={saved:+d}f, new_delta={2345 - saved:+d}f)")
