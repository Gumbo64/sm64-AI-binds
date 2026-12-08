#!/usr/bin/env python3
"""Extract node=2093 (BigBoo hp=0 @ 44,160f!) from v023_stage_b and grab spawned BBH:S1 star -> 27* @ 26.1!"""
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
PREV_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v023_stage_b")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v023_grab_star")
SEED_HP0 = os.path.join(OUT_TOOL, "v023_bigboo_dead.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v023_grab_star.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

hdr, pads = C.load_m64(SEED_HP0)
g = SM64GameGenerator.from_file(JP_ROM).create_game()
for p in pads:
    g.step_game(p)
sj = C.FastState(g, C.JP)
print(f"Using {SEED_HP0}: {len(pads)}f pos={tuple(round(x,1) for x in sj.pos)} st={sj.stars} act=0x{sj.action:08x}")

# Laser-focused Star::Collect atlas (NO Boo/BigBoo/Door hijack, progress for climbing up stairs y > 300, y > 650!)
atlas = {
    "name": "V023_Grab_S1",
    "version": "jp",
    "config": {
        "tech": "all,-moatwarp",
        "tech_explore": "all,-movement,hyperwalk,blj,safeland,-moatwarp,-fastexit",
        "exclude_directives": [
            "Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait",
            "Boo::GhostHunt", "Boo::HitFromBehind", "Door::Enter",
            "MrI::Circle", "MrI::Climb", "MrI::Gate", "MrI::Box",
            "Coin::Collect", "Coins::ClusterTour", "Coins::Reach100", "Coins::Milestone",
            "TwoStar::CoinRun", "RedCoin::Next", "RedCoin::Chain2", "MerryGoRound::Enter", "Npc::Talk"
        ],
        "near_star_boost": [24.0, 32.0],
        "directive_weights": {
            "BigBoo::Hit": 98.0,
            "BigBoo::*": 95.0,
            "Star::Collect": 98.0,
            "Mission::ReachStar": 85.0
        }
    },
    "atlas": {
        "kind": "Root",
        "name": "V023GrabRoot",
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
                    "grid_log2": 7,
                    "y_grid_log2": 7,
                    "key_coins": False,
                    "key_red_coins": False,
                    "stage_bonus": 60,
                    "progress": {
                        "kind": "thresholds",
                        "steps": [
                            {"min_y": 750.0, "bonus": 60},
                            {"min_y": 400.0, "bonus": 30}
                        ]
                    },
                    "directive_rules": [
                        {
                            "weights": {
                                "BigBoo::Hit": 98.0,
                                "BigBoo::*": 95.0,
                                "Star::Collect": 98.0,
                                "Mission::ReachStar": 85.0
                            }
                        }
                    ]
                },
                "children": [
                    {
                        "kind": "BigBooHit",
                        "name": "BBHGhostHuntBigBoo",
                        "params": {"max_dist": 2500}
                    },
                    {
                        "kind": "StarCollect",
                        "name": "BBHStarS1",
                        "params": {"step": 250, "max_dist": 2500, "emit_pos": False}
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
env["OSS_TRIAL_GOAL"] = "stars:27@26.1"
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "1.50", "1",
    "--seed", SEED_HP0,
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print("Launching v023_grab_star (1.5m 1T nice-10 Drop-2 from 44,160f BigBoo hp=0 -> stars:27@26.1)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=140)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
st = json.load(open(os.path.join(OUT_RUN, "stats.json")))
print("cells:", st.get("cells"), "frames:", st.get("frames"))
print("groups:", [(g["name"], g["cells"], g["best_frames"]) for g in st.get("groups", [])])
ga = st.get("ga", {})
print("ga:", {k: ga.get(k) for k in ("expansions", "added", "improved", "succ", "met")})
for k, v in sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))[:6]:
    print(f"  {k:26s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} add={v.get('added',0):4d} f={v.get('frames',0):8d}")
if os.path.exists(best_m64):
    n_out = (os.path.getsize(best_m64) - 1024) // 4
    saved = 46562 - n_out
    print(f"best.m64: {n_out}f (vs chain/v023 46562f: SAVED={saved:+d}f, new_delta={2345 - saved:+d}f)")
