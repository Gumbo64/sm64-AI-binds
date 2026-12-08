#!/usr/bin/env python3
"""Run fast 40-45s 2-thread JP smoke probes for Slice 3 (RR:S4, RR:S6, WMotR)."""
import json
import math
import os
import shutil
import subprocess
import sys
import time

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
ATLAS_BIN = os.path.join(OBRRT, "target/release/atlas_search")
STAR120_JP = os.path.join(OBRRT, "oss2/atlases/star120_jp.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"
SCOUT_DIR = os.path.join(OBRRT, "tools/tas120_explore/scouts/scout-3")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}


def make_atlas(stage_names, out_path, patch_fn=None):
    d = json.load(open(STAR120_JP))
    keep = ALWAYS_KEEP | set(stage_names)
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c.get("name") in keep]
    if patch_fn:
        patch_fn(d)
    with open(out_path, "w") as f:
        json.dump(d, f, indent=2)
    return out_path


def analyze_cells(cells_path, target_pos=None, min_frame=0):
    if not os.path.exists(cells_path):
        return {}
    max_stars = -1
    max_reds = -1
    max_coins = -1
    best_dist = 1e9
    best_pos = None
    max_y = -1e9
    min_x = 1e9
    n_after = 0
    in_cannon = 0
    wing_cap = 0
    with open(cells_path) as f:
        for line in f:
            try:
                c = json.loads(line)
            except Exception:
                continue
            fr = c.get("frame", c.get("frames", 0))
            if fr < min_frame:
                continue
            n_after += 1
            st = c.get("stars", 0)
            if st > max_stars:
                max_stars = st
            rc = c.get("red_coins", c.get("reds", 0))
            if rc > max_reds:
                max_reds = rc
            co = c.get("coins", 0)
            if co > max_coins:
                max_coins = co
            pos = c.get("pos")
            if pos and len(pos) == 3:
                if pos[1] > max_y:
                    max_y = pos[1]
                if pos[0] < min_x:
                    min_x = pos[0]
                if target_pos:
                    d = math.dist(pos, target_pos)
                    if d < best_dist:
                        best_dist = d
                        best_pos = [round(x, 0) for x in pos]
            if c.get("action") == 0x00001371:
                in_cannon += 1
            if c.get("caps", 0) or (c.get("mario_flags", 0) & 0x08):
                wing_cap += 1
    return dict(
        n_after=n_after,
        max_stars=max_stars,
        max_reds=max_reds,
        max_coins=max_coins,
        best_dist=round(best_dist, 1) if best_dist < 1e8 else None,
        best_pos=best_pos,
        max_y=round(max_y, 0) if max_y > -1e8 else None,
        min_x=round(min_x, 0) if min_x < 1e8 else None,
        in_cannon=in_cannon,
        wing_cap=wing_cap,
    )


def run_probe(tag, seed_m64, atlas_json, goal, seconds=40, extra_env=None, target_pos=None):
    out_dir = os.path.join(OBRRT, "runs", f"scout_scout-3_{tag}")
    shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(out_dir, exist_ok=True)
    best_m64 = os.path.join(out_dir, "best.m64")
    n_seed = (os.path.getsize(seed_m64) - 1024) // 4
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "2"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OSS_TRIAL_GOAL"] = goal
    if extra_env:
        env.update(extra_env)
    mins = seconds / 60.0
    cmd = [
        ATLAS_BIN, atlas_json, f"{mins:.3f}", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", out_dir,
        "--export-m64", best_m64,
    ]
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=seconds + 45)
    dt = time.time() - t0
    stats_path = os.path.join(out_dir, "stats.json")
    print(f"\n================ PROBE {tag} ({dt:.1f}s, rc={proc.returncode}) ================")
    if os.path.exists(stats_path):
        st = json.load(open(stats_path))
        grps = [(g["name"], g["cells"], g["best_frames"], int(g.get("visits", 0))) for g in st.get("groups", [])]
        print(f"cells={st.get('cells')} frames={st.get('frames')} groups={grps}")
        ga = st.get("ga", {})
        print(f"ga: exp={ga.get('expansions')} added={ga.get('added')} imp={ga.get('improved')} succ={ga.get('succ')} met={ga.get('met')}")
        kinds = sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))
        for k, v in kinds[:18]:
            print(f"  {k:28s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} added={v.get('added',0):4d} frames={v.get('frames',0):8d}")
    else:
        print("NO stats.json! stderr:", proc.stderr[-800:])
    csum = analyze_cells(os.path.join(out_dir, "cells.jsonl"), target_pos=target_pos, min_frame=n_seed)
    print("cells_after_seed:", csum)
    if os.path.exists(best_m64):
        n_out = (os.path.getsize(best_m64) - 1024) // 4
        print(f"best.m64: {n_out}f (seed {n_seed}f, +{n_out - n_seed}f)")
    else:
        print("best.m64: NOT WRITTEN")
    return out_dir


def run_one(which):
    if which == "rr_s4_base":
        a = make_atlas(["Course_RR"], os.path.join(SCOUT_DIR, "atlas_rr_s4_base.json"))
        run_probe("rr_s4_base", os.path.join(SCOUT_DIR, "seed_rr_s4.m64"), a, "stars:92", seconds=40, target_pos=[-5850, -700, 4950])
    elif which == "rr_s4_tuned":
        def patch(d):
            dw = d["config"]["directive_weights"]
            dw["RrSwing::Cross"] = 55.0
            dw["Star::Collect"] = 45.0
            dw["Mission::ReachStar"] = 25.0
            dw["RrCarpet::Ride"] = 0.0
            dw["RrTriangles::Climb"] = 0.0
            dw["RedCoin::Next"] = 0.0
            dw["RedCoin::Chain2"] = 0.0
            dw["BlueCoinSwitch::Press"] = 0.0
            dw["BlueCoinSwitch::Run"] = 0.0
            dw["Coins::ClusterTour"] = 0.0
            dw["Coins::Milestone"] = 0.0
            dw["Coins::Reach100"] = 0.0
            dw["TwoStar::CoinRun"] = 0.0
            for ch in d["atlas"]["children"]:
                if ch.get("name") == "Course_RR":
                    ch["params"]["min_stars"] = 0
                    ch["params"]["max_stars"] = 120
                    ch["params"]["key_coins"] = False
                    ch["params"]["key_coin_pareto"] = False
                    ch["params"]["key_supply_sig"] = False
                    ch["params"]["key_red_coins"] = False
                    ch["params"]["key_red_coin_mask"] = False
                    ch["params"]["directive_rules"] = []
                    ch["children"].append({
                        "kind": "PhaseLens",
                        "name": "RRSwingPendulum",
                        "params": {"center": [-3557, -1116, 4900], "radius": 1400, "phase_step": 16, "phase_bins": 16}
                    })
        a = make_atlas(["Course_RR"], os.path.join(SCOUT_DIR, "atlas_rr_s4_tuned.json"), patch)
        run_probe("rr_s4_tuned", os.path.join(SCOUT_DIR, "seed_rr_s4.m64"), a, "stars:92", seconds=45, target_pos=[-5850, -700, 4950])
    elif which == "rr_s6_base":
        a = make_atlas(["Course_RR"], os.path.join(SCOUT_DIR, "atlas_rr_s6_base.json"))
        run_probe("rr_s6_base", os.path.join(SCOUT_DIR, "seed_rr_s6_entry.m64"), a, "stars:91", seconds=40, target_pos=[5000, 4100, 4440])
    elif which == "rr_s6_cruiser":
        def patch(d):
            dw = d["config"]["directive_weights"]
            dw["Cannon::Enter"] = 40.0
            dw["Cannon::Fire"] = 55.0
            dw["Object::Break"] = 45.0
            dw["Star::Collect"] = 55.0
            dw["Npc::Talk"] = 40.0
            dw["RrCarpet::Ride"] = 30.0
            for ch in d["atlas"]["children"]:
                if ch.get("name") == "Course_RR":
                    ch["params"]["min_stars"] = 0
                    ch["params"]["max_stars"] = 120
                    ch["params"]["directive_rules"] = []
        a = make_atlas(["Course_RR"], os.path.join(SCOUT_DIR, "atlas_rr_s6_cruiser.json"), patch)
        run_probe("rr_s6_cruiser", os.path.join(OBRRT, "runs/coin100_rr_jp_on_cruiser.m64"), a, "stars:94", seconds=40, target_pos=[5000, 4100, 4440])
    elif which == "wmotr_base":
        a = make_atlas(["Course_WMotR"], os.path.join(SCOUT_DIR, "atlas_wmotr_base.json"))
        run_probe("wmotr_base", os.path.join(SCOUT_DIR, "seed_wmotr.m64"), a, "stars:96", seconds=40, extra_env={"OBRRT_FLY": "1"}, target_pos=[-2700, 4800, -4400])
    elif which == "wmotr_tuned":
        def patch(d):
            dw = d["config"]["directive_weights"]
            dw["Object::Break"] = 24.0
            dw["Npc::Talk"] = 28.0
            dw["Cannon::Enter"] = 32.0
            dw["Cannon::Fire"] = 45.0
            dw["WingRed::Next"] = 32.0
            dw["RedCoin::Next"] = 20.0
            dw["Star::Collect"] = 45.0
            dw["Tech::HyperFly"] = 18.0
            for ch in d["atlas"]["children"]:
                if ch.get("name") == "Course_WMotR":
                    ch["params"]["min_stars"] = 0
                    ch["params"]["max_stars"] = 120
                    ch["params"]["directive_weights"] = {
                        "Object::Break": 24.0,
                        "Npc::Talk": 28.0,
                        "Cannon::Enter": 32.0,
                        "Cannon::Fire": 45.0,
                        "WingRed::Next": 32.0,
                        "RedCoin::Next": 20.0,
                        "Star::Collect": 45.0,
                    }
        a = make_atlas(["Course_WMotR"], os.path.join(SCOUT_DIR, "atlas_wmotr_tuned.json"), patch)
        run_probe("wmotr_tuned", os.path.join(SCOUT_DIR, "seed_wmotr.m64"), a, "stars:96", seconds=50, extra_env={"OBRRT_FLY": "1"}, target_pos=[-2700, 4800, -4400])


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        run_one(arg)
