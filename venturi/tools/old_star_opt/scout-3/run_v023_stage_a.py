#!/usr/bin/env python3
"""Stage A for V023 BBH:S1: kill all 5 Ghost Hunt Boos (0 frames wasted on dormant BigBoo/Star!) from 43,415f."""
import json
import os
import shutil
import struct
import subprocess
import sys
import time

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import GamePad
import jp_core as C

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v023_stage_a")
SEED = os.path.join(OUT_TOOL, "v023_prefix_boo1.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v023_stage_a.json")
OUT_SEED_B = os.path.join(OUT_TOOL, "v023_boos0.m64")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

atlas = {
    "name": "V023_StageA_Boos",
    "version": "jp",
    "config": {
        "tech": "all,-moatwarp",
        "tech_explore": "all,-movement,hyperwalk,blj,safeland,-moatwarp,-fastexit",
        "exclude_directives": [
            "Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait",
            "BigBoo::Hit", "Star::Collect", "Mission::ReachStar", "Mission::ReachRedCoinStar",
            "MrI::Circle", "MrI::Climb", "Coin::Collect", "Coins::ClusterTour",
            "Coins::Reach100", "Coins::Milestone", "TwoStar::CoinRun",
            "RedCoin::Next", "RedCoin::Chain2", "MerryGoRound::Enter", "Npc::Talk"
        ],
        "directive_weights": {
            "Boo::GhostHunt": 95.0,
            "Boo::HitFromBehind": 75.0,
            "Boo::*": 65.0,
            "Door::Enter": 10.0,
            "BigBoo::*": 0.0,
            "Star::Collect": 0.0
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
                    "stage_bonus": 80,
                    "directive_rules": [
                        {
                            "weights": {
                                "Boo::GhostHunt": 95.0,
                                "Boo::HitFromBehind": 75.0,
                                "Boo::*": 65.0,
                                "Door::Enter": 10.0,
                                "BigBoo::*": 0.0,
                                "Star::Collect": 0.0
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
print("Launching v023_stage_a (1.5m 1T nice-10, Boo::GhostHunt=95, BigBoo/Star excluded)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=140)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
if proc.returncode != 0:
    print("STDERR:", proc.stderr[-1000:])
st = json.load(open(os.path.join(OUT_RUN, "stats.json")))
print("cells:", st.get("cells"), "frames:", st.get("frames"))
ga = st.get("ga", {})
print("ga:", {k: ga.get(k) for k in ("expansions", "added", "improved", "succ", "met")})
for k, v in sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))[:10]:
    print(f"  {k:26s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} add={v.get('added',0):4d} f={v.get('frames',0):8d}")

# Inspect remaining Ghost Hunt Boos in cells.jsonl!
cells = [json.loads(l) for l in open(os.path.join(OUT_RUN, "cells.jsonl"))]
by_b = {}
for c in cells:
    k = {(g, d): v for g, d, v in c["key"]}
    if k.get((0, 0)) == 1025 and (6, 0) in k:
        b = k[(6, 0)]
        by_b.setdefault(b, []).append((c["frames"], c["node"]))
for b in sorted(by_b.keys()):
    by_b[b].sort()
    print(f"  boos_rem={b}: n={len(by_b[b])} best_f={by_b[b][0][0]} node={by_b[b][0][1]}")

min_b = min(by_b.keys())
best_f, best_node = by_b[min_b][0]
print(f"Extracting best min boos_rem={min_b} at frame={best_f} node={best_node}...")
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
C.save_m64(OUT_SEED_B, hdr, pads)
print(f"Saved {OUT_SEED_B}: {len(pads)}f (boos_rem={min_b}, visit_so_far={len(pads)-42375}f)")
