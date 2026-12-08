#!/usr/bin/env python3
"""Probe B: Fast targeted JP ROM smoke probes (35-40s, 2T) across TTC S1, S2, S5, S6, BlueCoinSwitch, Pole::Climb, Platform::Ride, RngLens."""
import json
import os
import shutil
import subprocess
import sys
import time
from collections import Counter

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
SCOUT = os.path.join(ROOT, "tools/tas120_explore/scouts/scout-2")
ATLAS_BIN = os.path.join(ROOT, "target/release/atlas_search")
STAR120 = os.path.join(ROOT, "oss2/atlases/star120_jp.json")

sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator

def make_probe_atlas(name, dw_stage, extra_tech=None, include_rng=True, y_offset=5000.0):
    d = json.load(open(STAR120))
    if extra_tech:
        d["config"]["tech_explore"] = d["config"]["tech_explore"] + "," + extra_tech
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Upstairs_74to118", "Course_TTC"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] == "Course_TTC":
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
            # Replace directive_weights & drop 20c Star::Collect suppression rule for clean star probing
            c["params"]["directive_weights"] = dict(dw_stage)
            if include_rng:
                c["params"]["directive_rules"] = [{"weights": {"Rng::Toggle": 8.0}}]
            else:
                c["params"]["directive_rules"] = []
                c["children"] = [ch for ch in c["children"] if ch.get("kind") != "RngLens"]
            c["params"]["progress"] = {
                "kind": "axis", "axis": "y", "offset": y_offset, "step": 400.0, "weight": 4
            }
            # Ensure PoleClimb / PlatformRide / BlueCoinSwitchPress facets? Let's test WITH current facets first!
        elif c["name"] == "Upstairs_74to118":
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
    out = os.path.join(SCOUT, f"atlas_{name}.json")
    json.dump(d, open(out, "w"), indent=2)
    return out

def run_probe(tag, seed_path, atlas_path, minutes=0.58, goal="stars:99@6.2"):
    out_dir = os.path.join(ROOT, f"runs/scout_scout-2_{tag}")
    shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(out_dir, exist_ok=True)
    n_seed = (os.path.getsize(seed_path) - 1024) // 4
    best_m64 = os.path.join(out_dir, "best.m64")
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "2"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OSS_TRIAL_GOAL"] = goal
    cmd = [
        ATLAS_BIN, atlas_path, f"{minutes:.2f}", "1",
        "--mode", "explore",
        "--seed", seed_path,
        "--out", out_dir,
        "--export-m64", best_m64,
    ]
    print(f"\n=== [{tag}] seed={os.path.basename(seed_path)} ({n_seed}f) ({minutes*60:.0f}s, 2T) ===", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=150)
    dt = time.time() - t0
    open(os.path.join(out_dir, "stdout.log"), "w").write(proc.stdout + "\n---STDERR---\n" + proc.stderr)

    stats = json.load(open(os.path.join(out_dir, "stats.json")))
    objs = json.load(open(os.path.join(out_dir, "objectives.json")))
    id_by_name = {o["name"]: o["id"] for o in objs}
    ttc_id = id_by_name.get("Course_TTC")
    bsw_id = id_by_name.get("TTCBlueSwitch")
    rng_ids = {o["name"]: o["id"] for o in objs if o.get("kind") == "RngLens"}

    max_stars = 0
    max_coins = 0
    max_rc = 0
    star_sets = set()
    bsw_states = Counter()
    rng_counts = {k: set() for k in rng_ids}
    ttc_cells = 0

    with open(os.path.join(out_dir, "cells.jsonl")) as f:
        for line in f:
            c = json.loads(line)
            if c.get("frames", 0) < n_seed:
                continue
            km = {(oid, fid): val for oid, fid, val in c.get("key", [])}
            st = km.get((0, 2), 0)
            if st > max_stars: max_stars = st
            if st > 98:
                star_sets.add((st, km.get((0, 8), 0)))
            if (ttc_id, 0) in km:
                ttc_cells += 1
                coins = km.get((ttc_id, 5), 0)
                rc = km.get((ttc_id, 4), 0)
                if coins > max_coins: max_coins = coins
                if rc > max_rc: max_rc = rc
            if bsw_id is not None and (bsw_id, 0) in km:
                bsw_states[(km.get((bsw_id, 0)), km.get((bsw_id, 1)))] += 1
            for rname, rid in rng_ids.items():
                if (rid, 0) in km:
                    rng_counts[rname].add(km[(rid, 0)])

    best_info = None
    if os.path.exists(best_m64) and (os.path.getsize(best_m64) - 1024) // 4 > n_seed:
        _, pads = jc.load_m64(best_m64)
        gen = SM64GameGenerator.from_file(jc.JP_ROM)
        g = gen.create_game()
        sj = jc.FastState(g, jc.JP)
        max_y = -99999.0
        for idx, pad in enumerate(pads):
            g.step_game(pad)
            if idx >= n_seed and sj.level == 14:
                if sj.pos[1] > max_y: max_y = sj.pos[1]
        base = sj.base
        ttc_mask = jc.read_u16(base, jc.JP["gSaveBuffer"] + 0x0C + 13) & 0xFF
        stars_names = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (ttc_mask >> i) & 1]
        best_info = {
            "delta_f": len(pads) - n_seed,
            "level": sj.level, "area": sj.area,
            "stars": sj.stars, "coins": sj.coins, "rc": sj.red_coins,
            "ttc_spd": sj.ttc_speed, "ttc_stars": stars_names,
            "max_y": round(max_y, 1),
            "end_pos": [round(v, 1) for v in sj.pos],
        }

    ga = stats.get("ga", {}).get("kinds", {})
    print(f"  Done {dt:.1f}s | frames={stats.get('frames')} | post_TTC_cells={ttc_cells} | max_stars={max_stars} max_coins_bin={max_coins} max_rc={max_rc} star_sets>98={len(star_sets)}")
    print(f"  TTCBlueSwitch: {dict(bsw_states)} | RngLens: { {k: len(v) for k, v in rng_counts.items()} }")
    if best_info:
        print(f"  BEST.M64: {best_info}")
    for k in sorted(ga.keys()):
        v = ga[k]
        print(f"    {k:28s}: tried={v['tried']:4d} met={v['met']:4d} succ={v['succ']:4d} add={v['added']:4d} imp={v['improved']:4d} rate={v['rate']:.3f}")

    res = {
        "tag": tag, "dt": round(dt, 1), "frames": stats.get("frames"),
        "ttc_cells": ttc_cells, "max_stars": max_stars, "max_coins_bin": max_coins,
        "max_rc": max_rc, "star_sets_gt98": len(star_sets),
        "bsw_states": {str(k): v for k, v in bsw_states.items()},
        "rng_buckets": {k: len(v) for k, v in rng_counts.items()},
        "best_m64": best_info, "ga": ga,
    }
    json.dump(res, open(os.path.join(SCOUT, f"res_{tag}.json"), "w"), indent=2)
    return res

if __name__ == "__main__":
    # 1. S6 (Stop Time for Red Coins) across STOPPED(3) vs SLOW(0) vs RANDOM(2)+RngLens
    dw_s6 = {
        "RedCoin::Next": 28.0,
        "RedCoin::Chain2": 18.0,
        "Mission::ReachRedCoinStar": 24.0,
        "Star::Collect": 4.0,  # near_star_boost triggers when close to spawned S6; prevents S1..S5 hijack!
        "Mission::ReachStar": 0.0,
        "Coins::ClusterTour": 0.0,
        "Coins::Reach100": 0.0,
        "Coins::Milestone": 0.0,
        "TwoStar::CoinRun": 0.0,
    }
    a_s6_norng = make_probe_atlas("B1_s6_norng", dw_s6, include_rng=False)
    a_s6_rng = make_probe_atlas("B1_s6_rng", dw_s6, include_rng=True)

    # 2. Climb + S1/S2/S5 + Platform::Ride + Pole::Climb + BlueCoinSwitch::Press + Tech::BljAny
    dw_climb = {
        "Mission::ReachStar": 22.0,
        "Star::Collect": 4.0,  # relies on near_star_boost when within 28f of any star!
        "Platform::Board": 22.0,
        "Platform::Ride": 22.0,
        "Pole::Climb": 22.0,
        "BlueCoinSwitch::Press": 22.0,
        "BlueCoinSwitch::Pound": 22.0,
        "BlueCoinSwitch::Run": 22.0,
        "HiddenBlueCoin::Collect": 22.0,
        "WallKick::Climb": 14.0,
        "TripleJumpWallKick::Climb": 14.0,
        "Tech::BljAny": 14.0,
        "RedCoin::Next": 0.0,
        "RedCoin::Chain2": 0.0,
        "Coins::ClusterTour": 0.0,
        "Coins::Reach100": 0.0,
    }
    a_climb = make_probe_atlas("B2_climb", dw_climb, extra_tech="bljany", include_rng=False)

    results = []
    # Run S6 comparison (35s each)
    results.append(run_probe("B1_s6_stopped3", os.path.join(SCOUT, "seed_jp_ttc_stopped3.m64"), a_s6_norng, minutes=0.58))
    results.append(run_probe("B1_s6_slow0", os.path.join(SCOUT, "seed_jp_ttc_slow0.m64"), a_s6_norng, minutes=0.58))
    results.append(run_probe("B1_s6_random2", os.path.join(SCOUT, "seed_jp_ttc_random2.m64"), a_s6_rng, minutes=0.58))
    # Run Climb comparison (40s each)
    results.append(run_probe("B2_climb_stopped3", os.path.join(SCOUT, "seed_jp_ttc_stopped3.m64"), a_climb, minutes=0.67))
    results.append(run_probe("B2_climb_slow0", os.path.join(SCOUT, "seed_jp_ttc_slow0.m64"), a_climb, minutes=0.67))
    # Run Mid-TTC (y=-19) BlueCoinSwitch + S2 + S5 + Platform::Ride probe (35s)
    mid_seed = os.path.join(ROOT, "runs/coin100_ttc_jp_30c_y0.m64")
    if os.path.exists(mid_seed):
        results.append(run_probe("B3_mid_y0_slow0", mid_seed, a_climb, minutes=0.58))

    json.dump(results, open(os.path.join(SCOUT, "summary_probeB.json"), "w"), indent=2)
