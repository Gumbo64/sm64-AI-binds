#!/usr/bin/env python3
"""Run 2.5m 1T nice-10 Drop-2 atlas_search from v027_75c_mgr_active.m64 (55,586f, 75c, MGR Boo #1 ACTIVE!) -> 32* @ 26.1!"""
import json
import os
import shutil
import subprocess
import time

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_mgr_active_to_32")
SEED = os.path.join(OUT_TOOL, "v027_75c_mgr_active.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_mgr_active_to_32.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

atlas = {
    "name": "V027_MGR_Active_To_32",
    "version": "jp",
    "config": {
        "tech": "all,-moatwarp",
        "tech_explore": "all,-movement,hyperwalk,blj,safeland,-moatwarp,-fastexit",
        "exclude_directives": [
            "Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait",
            "Door::Enter", "MerryGoRound::Enter", "BlueCoinSwitch::Press", "BlueCoinSwitch::Run",
            "BlueCoinSwitch::Chain", "HiddenBlueCoin::Collect", "RedCoin::Next", "RedCoin::Chain2",
            "Mission::ReachRedCoinStar", "Coins::ClusterTour", "TwoStar::CoinRun",
            "Coins::Milestone", "MrI::Circle", "MrI::Climb", "Npc::Talk",
            "Platform::ApexJump", "Platform::Board", "Platform::Ride"
        ],
        "near_star_boost": [24.0, 28.0],
        "directive_weights": {
            "Boo::*": 95.0,
            "Boo::HitFromBehind": 98.0,
            "Coin::Collect": 40.0,
            "Coins::Reach100": 55.0,
            "Coins::Spawn100NearStar": 65.0,
            "BigBoo::*": 0.0,
            "Star::Collect": 98.0,
            "Mission::ReachStar": 45.0
        }
    },
    "atlas": {
        "kind": "Root",
        "name": "V027MgrActiveRoot",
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
                    "min_stars": 30,
                    "max_stars": 32,
                    "grid_log2": 8,
                    "y_grid_log2": 8,
                    "key_coins": True,
                    "coin_step": 5,
                    "key_coin_pareto": True,
                    "require_100c_first": True,
                    "stage_bonus": 40,
                    "progress": {
                        "kind": "thresholds",
                        "steps": [
                            {"max_y": -1800.0, "bonus": 95}
                        ]
                    },
                    "directive_rules": [
                        {
                            "has_100c": False,
                            "min_coins": 75,
                            "max_coins": 99,
                            "weights": {
                                "Boo::*": 95.0,
                                "Boo::HitFromBehind": 98.0,
                                "Coin::Collect": 40.0,
                                "Coins::Reach100": 55.0,
                                "Coins::Spawn100NearStar": 65.0,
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
                },
                "children": [
                    {
                        "kind": "ObjectCount",
                        "name": "MGRBoos",
                        "params": {
                            "bhv": ["bhvMerryGoRoundBoo"],
                            "max_count": 6
                        }
                    },
                    {
                        "kind": "BigBooHit",
                        "name": "BBHBigBoo",
                        "params": {
                            "max_dist": 2500
                        }
                    },
                    {
                        "kind": "StarCollect",
                        "name": "BBHStar",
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
                    "min_stars": 32,
                    "grid_log2": 9,
                    "stage_bonus": 150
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
env["OSS_TRIAL_GOAL"] = "stars:32@26.1"
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "2.50", "1",
    "--seed", SEED,
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print("Launching v027_mgr_active_to_32 (2.5m 1T nice-10 Drop-2 from 55,586f -> stars:32@26.1)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=220)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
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
    print(f"best.m64: {n_out}f (vs chain/v027 57304f: SAVED={saved:+d}f, new_delta={4317 - saved:+d}f)")
