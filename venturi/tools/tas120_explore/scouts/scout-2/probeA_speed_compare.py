#!/usr/bin/env python3
"""Probe A: Compare STOPPED(3) vs SLOW(0) vs RANDOM(2)+RngLens on JP ROM using exact star120_jp.json Course_TTC."""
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

def make_course_ttc_atlas(name, include_rng=True, single_star_mode=False, boost_climb=False):
    d = json.load(open(STAR120))
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Upstairs_74to118", "Course_TTC"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] == "Course_TTC":
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
            if not include_rng:
                c["children"] = [ch for ch in c["children"] if ch.get("kind") != "RngLens"]
                c["params"]["directive_rules"] = [
                    r for r in c["params"].get("directive_rules", [])
                    if "Rng::Toggle" not in r.get("weights", {})
                ]
            if single_star_mode:
                # Drop 100c coin-gating suppression so single stars S1/S2/S4/S5/S6 aren't suppressed >=20c
                c["params"]["directive_rules"] = [
                    r for r in c["params"].get("directive_rules", [])
                    if r.get("min_coins") != 20
                ]
            if boost_climb:
                dw = c["params"].setdefault("directive_weights", {})
                dw["Platform::Board"] = 18.0
                dw["Platform::Ride"] = 18.0
                dw["Pole::Climb"] = 18.0
                dw["WallKick::Climb"] = 12.0
                dw["TripleJumpWallKick::Climb"] = 12.0
                dw["Mission::ReachStar"] = 20.0
                dw["RedCoin::Next"] = 18.0
                dw["BlueCoinSwitch::Press"] = 18.0
                dw["BlueCoinSwitch::Pound"] = 18.0
                dw["BlueCoinSwitch::Run"] = 18.0
                dw["HiddenBlueCoin::Collect"] = 18.0
                dw["Tech::Blj"] = 14.0
                dw["Tech::BljAny"] = 14.0
        elif c["name"] == "Upstairs_74to118":
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
    out = os.path.join(SCOUT, f"atlas_{name}.json")
    json.dump(d, open(out, "w"), indent=2)
    return out

def decode_pos(packed_pos, grid_log2, y_grid_log2):
    # Just approximate from cells.jsonl by checking objective fields; exact y via replay or packed_pos
    return packed_pos

def run_probe(tag, seed_path, atlas_path, minutes=0.67, goal="stars:100@6.2"):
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
    print(f"\n=== [{tag}] seed={os.path.basename(seed_path)} ({n_seed}f) goal={goal} ({minutes*60:.0f}s, 2T) ===", flush=True)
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
    max_y_bin = -999999
    star_sets = set()
    bsw_states = Counter()
    rng_counts = {k: set() for k in rng_ids}
    ttc_cells = 0

    with open(os.path.join(out_dir, "cells.jsonl")) as f:
        for line in f:
            c = json.loads(line)
            if c.get("frames", 0) < n_seed:
                continue
            km = {}
            for oid, fid, val in c.get("key", []):
                km[(oid, fid)] = val
            st = km.get((0, 2), 0)
            if st > max_stars:
                max_stars = st
            if st > 98:
                star_sets.add((st, km.get((0, 8), 0)))
            if (ttc_id, 0) in km:
                ttc_cells += 1
                coins = km.get((ttc_id, 5), 0)
                rc = km.get((ttc_id, 4), 0)
                if coins > max_coins: max_coins = coins
                if rc > max_rc: max_rc = rc
                # pos is packed 3x21-bit signed (x,y,z) in key field 0
                p = km[(ttc_id, 0)]
                # unpack y (middle 21 bits) if standard pack_xyz
            if bsw_id is not None and (bsw_id, 0) in km:
                bsw_states[(km.get((bsw_id, 0)), km.get((bsw_id, 1)))] += 1
            for rname, rid in rng_ids.items():
                if (rid, 0) in km:
                    rng_counts[rname].add(km[(rid, 0)])

    # Check if best.m64 grabbed a star and inspect which star on JP ROM!
    best_info = None
    if os.path.exists(best_m64) and (os.path.getsize(best_m64) - 1024) // 4 > n_seed:
        _, pads = jc.load_m64(best_m64)
        gen = SM64GameGenerator.from_file(jc.JP_ROM)
        g = gen.create_game()
        sj = jc.FastState(g, jc.JP)
        # Read gSaveBuffer TTC star byte (course 14 -> index 13 in file 0 courseStars at +0x0C)
        # Wait: let's check both before & after
        max_y = -99999.0
        for idx, pad in enumerate(pads):
            g.step_game(pad)
            if idx >= n_seed and sj.level == 14:
                if sj.pos[1] > max_y: max_y = sj.pos[1]
        # Read JP save file 0 courseStars[13] (TTC = course 14, 0-based index 13)
        # gSaveBuffer.files[0][0] starts at gSaveBuffer, courseStars is at offset 0x0C
        base = sj.base
        ttc_mask = jc.read_u8(base, jc.JP["gSaveBuffer"] + 0x0C + 13) if hasattr(jc, "read_u8") else (jc.read_u16(base, jc.JP["gSaveBuffer"] + 0x0C + 13) & 0xFF)
        best_info = {
            "frames": len(pads),
            "delta_f": len(pads) - n_seed,
            "level": sj.level,
            "area": sj.area,
            "stars": sj.stars,
            "coins": sj.coins,
            "rc": sj.red_coins,
            "ttc_spd": sj.ttc_speed,
            "ttc_star_mask": bin(ttc_mask),
            "max_y_in_best": round(max_y, 1),
            "end_pos": [round(v, 1) for v in sj.pos],
        }

    ga = stats.get("ga", {}).get("kinds", {})
    print(f"  Done {dt:.1f}s | frames={stats.get('frames')} | cells={stats.get('cells')} (post-seed TTC={ttc_cells}) | max_stars={max_stars} max_coins_bin={max_coins} max_rc={max_rc}")
    print(f"  groups: {stats.get('groups')}")
    print(f"  distinct >98* star_sets: {len(star_sets)} | TTCBlueSwitch states: {dict(bsw_states)}")
    print(f"  RngLens buckets: { {k: len(v) for k, v in rng_counts.items()} }")
    if best_info:
        print(f"  BEST.M64: {best_info}")
    print("  GA kinds:")
    for k in sorted(ga.keys()):
        v = ga[k]
        print(f"    {k:28s}: tried={v['tried']:4d} met={v['met']:4d} succ={v['succ']:4d} add={v['added']:4d} imp={v['improved']:4d} rate={v['rate']:.3f}")

    summary = {
        "tag": tag,
        "dt": round(dt, 1),
        "frames": stats.get("frames"),
        "cells": stats.get("cells"),
        "ttc_cells": ttc_cells,
        "max_stars": max_stars,
        "max_coins_bin": max_coins,
        "max_rc": max_rc,
        "star_sets_gt98": len(star_sets),
        "bsw_states": {str(k): v for k, v in bsw_states.items()},
        "rng_buckets": {k: len(v) for k, v in rng_counts.items()},
        "best_m64": best_info,
        "ga": ga,
    }
    json.dump(summary, open(os.path.join(SCOUT, f"res_{tag}.json"), "w"), indent=2)
    return summary

if __name__ == "__main__":
    atlas_raw = make_course_ttc_atlas("raw_star120", include_rng=True, single_star_mode=False, boost_climb=False)
    # 1. Exact star120_jp.json Course_TTC on STOPPED(3) vs SLOW(0) vs RANDOM(2)+RngLens (40s each, 2T)
    results = []
    for spd_name, seed_fn in [
        ("stopped3", "seed_jp_ttc_stopped3.m64"),
        ("slow0", "seed_jp_ttc_slow0.m64"),
        ("random2", "seed_jp_ttc_random2.m64"),
    ]:
        r = run_probe(f"A_raw_{spd_name}", os.path.join(SCOUT, seed_fn), atlas_raw, minutes=0.67, goal="stars:99@6.2")
        results.append(r)
    json.dump(results, open(os.path.join(SCOUT, "summary_probeA.json"), "w"), indent=2)
