#!/usr/bin/env python3
"""Fresh 2.5m 1T nice-10 Drop-2 explore from 52,015f (43c, 2F East Trapdoor!) -> earliest 80c with fresh MGR Boos!"""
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
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_43c_to_80c_fast")
SRC_M64 = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_bbh_100c_s2_opt1.m64")
SEED_43C = os.path.join(OUT_TOOL, "v027_43c_52015.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_43c_to_80c.json")
OUT_80C = os.path.join(OUT_TOOL, "v027_80c_fast_freshmgr.m64")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

# Slice exact 52,015f (43c, 2F East Trapdoor) from v027_bbh_100c_s2_opt1.m64
hdr, pads = C.load_m64(SRC_M64)
C.save_m64(SEED_43C, hdr, pads[:52015])
g0 = SM64GameGenerator.from_file(JP_ROM).create_game()
for p in pads[:52015]:
    g0.step_game(p)
sj0 = C.FastState(g0, C.JP)
print(f"Seed 52015f: pos={tuple(round(x,1) for x in sj0.pos)} c={sj0.coins} st={sj0.stars} act=0x{sj0.action:08x}")

atlas = {
    "name": "V027_43c_to_80c",
    "version": "jp",
    "config": {
        "tech": "all,-moatwarp",
        "tech_explore": "all,-movement,hyperwalk,blj,safeland,-moatwarp,-fastexit",
        "exclude_directives": [
            "Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait",
            "Star::Collect", "Mission::ReachStar", "Mission::ReachRedCoinStar",
            "BigBoo::Hit", "BlueCoinSwitch::Press", "BlueCoinSwitch::Run",
            "BlueCoinSwitch::Chain", "HiddenBlueCoin::Collect",
            "MerryGoRound::Enter", "Npc::Talk"
        ],
        "directive_weights": {
            "Boo::HitFromBehind": 95.0,
            "Boo::*": 85.0,
            "MrI::Circle": 80.0,
            "Coins::ClusterTour": 65.0,
            "Coin::Collect": 50.0,
            "Coins::Milestone": 45.0,
            "Coins::Reach100": 55.0,
            "TwoStar::CoinRun": 50.0,
            "RedCoin::Next": 40.0,
            "RedCoin::Chain2": 35.0,
            "Enemy::Defeat": 30.0,
            "Door::Enter": 1.5
        }
    },
    "atlas": {
        "kind": "Root",
        "name": "V027Fast80Root",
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
                    "coin_step": 5,
                    "key_coin_pareto": True,
                    "key_red_coins": True,
                    "stage_bonus": 80,
                    "directive_rules": [
                        {
                            "has_100c": False,
                            "min_coins": 40,
                            "max_coins": 84,
                            "weights": {
                                "Boo::HitFromBehind": 95.0,
                                "Boo::*": 85.0,
                                "MrI::Circle": 80.0,
                                "Coins::ClusterTour": 65.0,
                                "Coin::Collect": 50.0,
                                "Coins::Milestone": 45.0,
                                "Coins::Reach100": 55.0,
                                "TwoStar::CoinRun": 50.0,
                                "RedCoin::Next": 40.0,
                                "RedCoin::Chain2": 35.0,
                                "Enemy::Defeat": 30.0,
                                "Door::Enter": 1.5
                            }
                        }
                    ]
                },
                "children": [
                    {
                        "kind": "ObjectCount",
                        "name": "BBHBoos",
                        "params": {
                            "bhv": ["bhvBoo"],
                            "max_count": 10
                        }
                    },
                    {
                        "kind": "MrICircle",
                        "name": "BBHMrI",
                        "params": {}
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
env["OSS_SAVE_BUDGET_MB"] = "384"
env["OSS_MAX_SAVE_MB"] = "384"
env["OSS_ROM"] = JP_ROM
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "2.50", "1",
    "--seed", SEED_43C,
    "--out", OUT_RUN,
]
print("Launching v027_43c_to_80c_fast (2.5m 1T nice-10 Drop-2 from 52,015f 43c -> fastest 80c!)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=220)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
st = json.load(open(os.path.join(OUT_RUN, "stats.json")))
print("cells:", st.get("cells"), "frames:", st.get("frames"))
ga = st.get("ga", {})
print("ga:", {k: ga.get(k) for k in ("expansions", "added", "improved", "succ", "met")})
for k, v in sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))[:10]:
    print(f"  {k:26s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} add={v.get('added',0):4d} f={v.get('frames',0):8d}")

# Print earliest cell per coin bucket >= 45!
cells = [json.loads(l) for l in open(os.path.join(OUT_RUN, "cells.jsonl"))]
by_c = {}
for c in cells:
    k = {(g, d): v for g, d, v in c["key"]}
    if k.get((0, 0)) == 1025 and k.get((0, 2)) == 30:
        # find coin dim in group 5
        cb = k.get((5, 9), k.get((5, 10), 0))
        # Actually check all dims in group 5 for coin bucket
        for (gg, dd), vv in k.items():
            if gg == 5 and dd == 9:
                cb = vv
        if cb >= 45 and (cb not in by_c or c["frames"] < by_c[cb][0]):
            by_c[cb] = (c["frames"], c["node"])
for cb in sorted(by_c.keys()):
    print(f"  coins_b={cb:3d}: best_f={by_c[cb][0]} node={by_c[cb][1]}")

# Extract best >= 80c (or >= 75c) cell!
target_cb = max(by_c.keys()) if by_c else 0
for cand_cb in (80, 75, target_cb):
    if cand_cb in by_c:
        bf, bnd = by_c[cand_cb]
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
        cur = bnd
        while cur >= 0:
            seq.append(chunks[cur])
            cur = parents[cur]
        seq.reverse()
        blob = b"".join(seq)
        pads_out = [GamePad(*struct.unpack_from(">Hbb", blob, off)) for off in range(0, len(blob), 4)]
        g = SM64GameGenerator.from_file(JP_ROM).create_game()
        for p in pads_out:
            g.step_game(p)
        sj = C.FastState(g, C.JP)
        mgr = [o for o in C.scan_jp_objects(sj) if o["bhv"] == 8352416]
        m_act = mgr[0]["action"] if mgr else -1
        print(f"Cand cb={cand_cb}: f={len(pads_out)} pos={tuple(round(x,1) for x in sj.pos)} c={sj.coins} mgr_act={m_act}")
        if m_act == 0 and sj.coins >= 75:
            C.save_m64(OUT_80C, hdr, pads_out)
            print(f"SAVED {OUT_80C} ({len(pads_out)}f, c={sj.coins}, mgr_act=0)!")
            break
