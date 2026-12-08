#!/usr/bin/env python3
"""Stage 2 for V027 BBH:100c+S2: pick earliest MGR corridor cell from v027_fast_to_mgr (dist<1200 to BooManager) -> 32* @ 26.1!"""
import json
import math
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
PREV_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_fast_to_mgr")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_mgr_to_32_v2")
SEED_IN = os.path.join(OUT_TOOL, "v027_75c_54276_freshmgr.m64")
SEED_MGR = os.path.join(OUT_TOOL, "v027_75c_inside_mgr.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_mgr_to_32_v2.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

# Step 1: Find the earliest cell in v027_fast_to_mgr where Mario is INSIDE the MGR BooManager trigger (y<-2000, z<2200)!
cells = [json.loads(l) for l in open(os.path.join(PREV_RUN, "cells.jsonl"))]
cands = []
for c in cells:
    k = {(g, d): v for g, d, v in c["key"]}
    if (6, 0) in k and c["frames"] >= 54276:
        cands.append((c["frames"], c["node"]))
cands.sort()

raw = open(os.path.join(PREV_RUN, "tree.bin"), "rb").read()
count = struct.unpack_from("<I", raw, 0)[0]
pos = 4
parents, chunks = [], []
for _ in range(count):
    par, n = struct.unpack_from("<iI", raw, pos)
    pos += 8
    chunks.append(raw[pos:pos + 4 * n])
    pos += 4 * n
    parents.append(par)

def get_pads(node):
    seq = []
    cur = node
    while cur >= 0:
        seq.append(chunks[cur])
        cur = parents[cur]
    seq.reverse()
    blob = b"".join(seq)
    return [GamePad(*struct.unpack_from(">Hbb", blob, off)) for off in range(0, len(blob), 4)]

# Replay earliest 40 MGRDeep candidates quickly (sharing prefix via dump_mutable at 54276!) to find earliest inside MGR (dist to (-1100,-2372,1100) < 1100 or z < 2000)!
jp_gen = SM64GameGenerator.from_file(JP_ROM)
hdr, base_pads = C.load_m64(SEED_IN)
g0 = jp_gen.create_game()
for p in base_pads:
    g0.step_game(p)
snap_54276 = C.dump_mutable(jp_gen, g0)
g = jp_gen.create_game()

best_mgr = None
for fr, nd in cands[:60]:
    pads = get_pads(nd)
    if len(pads) <= len(base_pads):
        continue
    C.restore_mutable(jp_gen, g, snap_54276)
    sj = C.FastState(g, C.JP)
    for p in pads[len(base_pads):]:
        g.step_game(p)
    d_mgr = math.dist(sj.pos, (-1100.0, -2372.0, 1100.0))
    if d_mgr < 1150.0 or sj.pos[2] < 1900.0:
        best_mgr = (len(pads), nd, sj.pos, sj.coins, d_mgr, pads)
        print(f"Found inside-MGR cell: f={len(pads)} node={nd} pos={tuple(round(x,1) for x in sj.pos)} coins={sj.coins} d_mgr={d_mgr:.0f}")
        break

if best_mgr is None:
    # Fallback: take earliest MGRDeep cell (55462f) and keep MerryGoRound::Enter enabled!
    fr, nd = cands[0]
    pads = get_pads(nd)
    best_mgr = (len(pads), nd, (0, 0, 0), 75, 2300.0, pads)
    print(f"Using earliest MGRDeep cell: f={len(pads)} node={nd}")

C.save_m64(SEED_MGR, hdr, best_mgr[5])

atlas = {
    "name": "V027_MGR_to_32_v2",
    "version": "jp",
    "config": {
        "tech": "all,-moatwarp",
        "tech_explore": "all,-movement,hyperwalk,blj,safeland,-moatwarp,-fastexit",
        "exclude_directives": [
            "Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait",
            "Door::Enter", "BlueCoinSwitch::Press", "BlueCoinSwitch::Run",
            "HiddenBlueCoin::Collect", "RedCoin::Next", "RedCoin::Chain2", "Mission::ReachRedCoinStar",
            "Coins::ClusterTour", "TwoStar::CoinRun", "Coins::Milestone",
            "MrI::Circle", "MrI::Climb", "Npc::Talk"
        ],
        "near_star_boost": [24.0, 28.0],
        "directive_weights": {
            "Boo::*": 95.0,
            "Boo::HitFromBehind": 98.0,
            "MerryGoRound::Enter": 35.0,
            "Coin::Collect": 25.0,
            "Coins::Reach100": 45.0,
            "Coins::Spawn100NearStar": 55.0,
            "BigBoo::*": 0.0,
            "Star::Collect": 95.0,
            "Mission::ReachStar": 40.0
        }
    },
    "atlas": {
        "kind": "Root",
        "name": "V027MgrTo32Root",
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
                    "stage_bonus": 60,
                    "progress": {
                        "kind": "thresholds",
                        "steps": [
                            {"max_y": -1800.0, "bonus": 55}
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
                                "MerryGoRound::Enter": 35.0,
                                "Coin::Collect": 25.0,
                                "Coins::Reach100": 45.0,
                                "Coins::Spawn100NearStar": 55.0,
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
                                "MerryGoRound::Enter": 0.0,
                                "Coin::Collect": 0.0
                            }
                        },
                        {
                            "has_100c": True,
                            "weights": {
                                "BigBoo::*": 95.0,
                                "BigBoo::Hit": 98.0,
                                "Star::Collect": 98.0,
                                "Mission::ReachStar": 45.0,
                                "Boo::*": 25.0,
                                "MerryGoRound::Enter": 10.0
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
env["OSS_TRIAL_GOAL"] = "stars:32@26.1"
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "2.50", "1",
    "--seed", SEED_MGR,
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print(f"Launching v027_mgr_to_32_v2 (2.5m 1T nice-10 from {best_mgr[0]}f -> stars:32@26.1)...", flush=True)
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
