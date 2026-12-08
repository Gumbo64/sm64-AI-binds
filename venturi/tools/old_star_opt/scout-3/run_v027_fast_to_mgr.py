#!/usr/bin/env python3
"""Stage 1 for V027 BBH:100c+S2: rush from v027_75c_54276_freshmgr.m64 (54,276f, 75c, 1F West Room) -> MGR (y < -2000, mgr_killed=0) as fast as possible!"""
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
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_fast_to_mgr")
SEED = os.path.join(OUT_TOOL, "v027_75c_54276_freshmgr.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_fast_to_mgr.json")
OUT_MGR = os.path.join(OUT_TOOL, "v027_75c_fastmgr.m64")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

atlas = {
    "name": "V027_FastToMGR",
    "version": "jp",
    "config": {
        "tech": "all,-moatwarp",
        "tech_explore": "all,-movement,hyperwalk,blj,safeland,-moatwarp,-fastexit",
        "exclude_directives": [
            "Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait",
            "Star::Collect", "Mission::ReachStar", "Mission::ReachRedCoinStar",
            "BigBoo::Hit", "Boo::HitFromBehind", "Boo::GhostHunt",
            "Coin::Collect", "CoinFormation::Sweep", "Coins::ClusterTour",
            "Coins::Reach100", "Coins::Milestone", "Coins::Spawn100NearStar",
            "TwoStar::CoinRun", "BlueCoinSwitch::Press", "BlueCoinSwitch::Run",
            "HiddenBlueCoin::Collect", "RedCoin::Next", "RedCoin::Chain2",
            "Enemy::Defeat", "Object::Break", "MrI::Circle", "MrI::Climb", "Npc::Talk"
        ],
        "directive_weights": {
            "MerryGoRound::Enter": 95.0,
            "Door::Enter": 4.0
        }
    },
    "atlas": {
        "kind": "Root",
        "name": "V027MgrRoot",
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
                    "max_stars": 30,
                    "grid_log2": 8,
                    "y_grid_log2": 8,
                    "key_coins": True,
                    "coin_step": 25,
                    "key_coin_pareto": True,
                    "stage_bonus": 60,
                    "progress": {
                        "kind": "thresholds",
                        "steps": [
                            {"max_y": -1800.0, "bonus": 90},
                            {"max_y": -400.0, "bonus": 45}
                        ]
                    },
                    "directive_rules": [
                        {
                            "min_coins": 75,
                            "weights": {
                                "MerryGoRound::Enter": 95.0,
                                "Door::Enter": 4.0
                            }
                        }
                    ]
                },
                "children": [
                    {
                        "kind": "RngLens",
                        "name": "MGRDeep",
                        "params": {
                            "level": 4, "area": 1,
                            "center": [-1100.0, -2372.0, 1100.0],
                            "radius": 2400.0,
                            "grid_log2": 0, "rng_buckets": 1, "gt_mod": 0,
                            "min_coins": 75, "max_coins": 100
                        }
                    }
                ]
            }
        ]
    }
}

with open(ATLAS, "w") as f:
    json.dump(atlas, f, indent=2)

shutil.rmtree(OUT_RUN, ignore_errors=True)
os.makedirs(OUT_RUN, exist_ok=True)

env = dict(os.environ)
env["RAYON_NUM_THREADS"] = "1"
env["OSS_SAVE_BUDGET_MB"] = "256"
env["OSS_MAX_SAVE_MB"] = "256"
env["OSS_ROM"] = JP_ROM
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "1.50", "1",
    "--seed", SEED,
    "--out", OUT_RUN,
]
print("Launching v027_fast_to_mgr (1.5m 1T nice-10 from 54,276f -> MGR y<-1800)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=140)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
st = json.load(open(os.path.join(OUT_RUN, "stats.json")))
print("cells:", st.get("cells"), "frames:", st.get("frames"))
ga = st.get("ga", {})
print("ga:", {k: ga.get(k) for k in ("expansions", "added", "improved", "succ", "met")})
for k, v in sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))[:8]:
    print(f"  {k:26s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} add={v.get('added',0):4d} f={v.get('frames',0):8d}")

# Scan cells.jsonl for MGRDeep (group 6) or lowest frames in MGR with coins >= 75!
cells = [json.loads(l) for l in open(os.path.join(OUT_RUN, "cells.jsonl"))]
mgr = []
for c in cells:
    k = {(g, d): v for g, d, v in c["key"]}
    if (6, 0) in k and c["frames"] >= 54276:
        mgr.append((c["frames"], c["node"], c["key"]))
mgr.sort()
print(f"Found {len(mgr)} MGRDeep (>=75c) cells! Earliest 5:")
for x in mgr[:5]:
    print(" ", x)

if mgr:
    best_f, best_node, _ = mgr[0]
    raw = open(os.path.join(OUT_RUN, "tree.bin"), "rb").read()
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
    cur = best_node
    while cur >= 0:
        seq.append(chunks[cur])
        cur = parents[cur]
    seq.reverse()
    blob = b"".join(seq)
    pads = [GamePad(*struct.unpack_from(">Hbb", blob, off)) for off in range(0, len(blob), 4)]
    hdr, _ = C.load_m64(SEED)
    C.save_m64(OUT_MGR, hdr, pads)
    # Verify MGR state!
    g = SM64GameGenerator.from_file(JP_ROM).create_game()
    for p in pads:
        g.step_game(p)
    sj = C.FastState(g, C.JP)
    print(f"Saved {OUT_MGR}: {len(pads)}f (delta vs 54276 = +{len(pads)-54276}f!) pos={tuple(round(x,1) for x in sj.pos)} coins={sj.coins} st={sj.stars}")
