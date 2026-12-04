#!/usr/bin/env python3
"""2-Stage V041 HMC:100c+S2 solver (1T nice -n 10):
Stage 1: v041_93c_8rc_seed.m64 -> Thresholds into Toxic Maze (Snufits + 4 Swoops + 5-coin line) -> 100c (45*)!
Stage 2: 45* -> Thresholds back up shaft & through elevator door -> already-spawned HMC:S2 (46*) -> Basement 6.3!
"""
import json, os, shutil, subprocess, sys, time

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
ATLAS_BIN = os.path.join(OBRRT_ROOT, "target/release/atlas_search")
STAR120_JP = os.path.join(OBRRT_ROOT, "oss2/atlases/star120_jp.json")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}

sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator


def run_stage(seed_m64, atlas_dict, tag, goal, mins):
    atlas_json = os.path.join(OUT_TOOLS, f"atlas_{tag}.json")
    work_dir = os.path.join(OUT_RUNS, tag)
    shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    json.dump(atlas_dict, open(atlas_json, "w"), indent=2)

    best_m64 = os.path.join(work_dir, "best.m64")
    n_seed = (os.path.getsize(seed_m64) - 1024) // 4
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = C.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OSS_TRIAL_GOAL"] = goal
    env["OBRRT_GEO"] = "1"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_json, f"{mins:.2f}", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"\n=== {tag} (from={n_seed}f, goal={goal}, {mins*60:.0f}s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=int(mins * 60 + 120))
    dt = time.time() - t0
    print(f"Done in {dt:.1f}s rc={proc.returncode}", flush=True)
    for ln in (proc.stdout or "").splitlines()[-8:]:
        print("  ", ln, flush=True)
    stats = json.load(open(os.path.join(work_dir, "stats.json"))) if os.path.exists(os.path.join(work_dir, "stats.json")) else {}
    for k, v in sorted(stats.get("ga", {}).get("kinds", {}).items(), key=lambda kv: -kv[1]["tried"])[:8]:
        print(f"    {k:26s}: tried={v['tried']:4d} met={v['met']:4d} succ={v['succ']:4d} add={v['added']:4d} f={v['frames']//1000:5d}k", flush=True)
    # Check coin/star progress for f >= n_seed
    c_vals, st_vals = {}, {}
    for ln in open(os.path.join(work_dir, "cells.jsonl")):
        r = json.loads(ln)
        if r["frames"] < n_seed: continue
        st = 0; c = None
        for o, f, v in r["key"]:
            if o == 0 and f == 2: st = v
            if o == 5 and f in (5, 9): c = (f, v)
        st_vals[st] = st_vals.get(st, 0) + 1
        if c: c_vals[c] = c_vals.get(c, 0) + 1
    print(f"  f>={n_seed} st_vals={sorted(st_vals.items())} c_vals={sorted(c_vals.items())}", flush=True)
    return best_m64 if os.path.exists(best_m64) else None


def main():
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    seed_m64 = os.path.join(OUT_TOOLS, "v041_93c_8rc_seed.m64")

    # Stage 1: 93c -> 100c (45*, HMC:100c!) via Thresholds staircase into Toxic Maze!
    d1 = json.load(open(STAR120_JP))
    d1["atlas"]["children"] = [ch for ch in d1["atlas"]["children"] if ch["name"] in (ALWAYS_KEEP | {"Course_HMC"})]
    for ch in d1["atlas"]["children"]:
        if ch["name"] == "Course_HMC":
            p = ch["params"]
            p["min_stars"] = 44
            p["max_stars"] = 45
            p["coin_step"] = 1
            p["key_coins"] = True
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["require_100c_first"] = True
            p["stage_bonus"] = 90
            p["progress"] = {
                "kind": "thresholds",
                "lane_bin": True,
                "steps": [
                    {"max_z": 3000.0, "bonus": 10},
                    {"max_z": 750.0, "bonus": 25},
                    {"max_z": 100.0, "bonus": 40},
                    {"max_y": -150.0, "max_z": 0.0, "bonus": 60},
                    {"max_y": -400.0, "max_z": -1200.0, "bonus": 80},
                    {"max_y": -400.0, "max_z": -4000.0, "bonus": 100},
                    {"max_z": -6500.0, "bonus": 120},
                ],
            }
            ch["children"] = [c for c in ch.get("children", []) if c.get("kind") != "RngLens"]
            p["directive_rules"] = [
                {
                    "has_100c": False, "min_coins": 100,
                    "weights": {
                        "Star::Collect": 95.0, "Mission::ReachStar": 0.0, "Mission::ReachRedCoinStar": 0.0,
                        "Hmc::MetalSwitch": 0.0, "SecretEntrance::Enter": 0.0,
                    },
                },
                {
                    "has_100c": False, "min_coins": 80, "max_coins": 99,
                    "weights": {
                        "Star::Collect": 0.0, "Mission::ReachStar": 0.0, "Mission::ReachRedCoinStar": 0.0,
                        "Hmc::MetalSwitch": 0.0, "SecretEntrance::Enter": 0.0, "Coins::Spawn100NearStar": 0.0,
                        "Object::Break": 0.0, "Pole::Climb": 0.0, "MrI::Circle": 0.0,
                        "Coin::Collect": 450.0, "CoinFormation::Sweep": 90.0,
                        "Enemy::Defeat": 85.0, "Coins::Reach100": 70.0, "Coins::ClusterTour": 60.0,
                        "TwoStar::CoinRun": 30.0, "Door::Enter": 35.0,
                    },
                },
            ]

    b1 = run_stage(seed_m64, d1, "v041_s1_100c", "stars:45", 2.50)
    if not b1:
        print("Stage 1 did not export best.m64"); return
    _, p1 = C.load_m64(b1)
    g = gen.create_game(); s = C.FastState(g, C.JP)
    for p in p1: g.step_game(p)
    hb = s.course_stars[5]
    print(f"Stage 1 verify ({len(p1)}f): lvl={s.level}.{s.area} st={s.stars} c={s.coins} rc={s.red_coins} 100c={bool(hb&64)} S2={bool(hb&2)} pos={s.pos}", flush=True)
    if not (s.stars == 45 and (hb & 64) and s.level == 7):
        print("Stage 1 did not reach 45* (100c) inside HMC!"); return

    # Stage 2: 45* (100c done!) -> back up shaft & through elevator door -> HMC:S2 (46*) -> Basement 6.3!
    d2 = json.load(open(STAR120_JP))
    d2["atlas"]["children"] = [ch for ch in d2["atlas"]["children"] if ch["name"] in (ALWAYS_KEEP | {"Course_HMC"})]
    d2["atlas"]["children"].append({
        "kind": "Stage", "name": "Basement_Done",
        "params": {"level": 6, "area": 3, "min_stars": 46, "max_stars": 46, "grid_log2": 9, "stage_bonus": 250},
        "children": [],
    })
    for ch in d2["atlas"]["children"]:
        if ch["name"] == "Course_HMC":
            p = ch["params"]
            p["min_stars"] = 45
            p["max_stars"] = 46
            p["key_coins"] = False
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["stage_bonus"] = 90
            p["progress"] = {
                "kind": "thresholds",
                "lane_bin": True,
                "steps": [
                    {"min_z": -3500.0, "bonus": 15},
                    {"min_z": -1200.0, "bonus": 30},
                    {"min_y": -100.0, "min_z": -200.0, "bonus": 50},
                    {"min_y": 150.0, "min_z": 100.0, "bonus": 70},
                    {"min_z": 800.0, "bonus": 95},
                    {"min_z": 3500.0, "bonus": 115},
                ],
            }
            ch["children"] = [c for c in ch.get("children", []) if c.get("kind") != "RngLens"]
            p["directive_rules"] = []
            p["directive_weights"] = {
                "Star::Collect": 95.0, "Mission::ReachRedCoinStar": 90.0, "Door::Enter": 55.0,
                "WallKick::Climb": 45.0, "TripleJumpWallKick::Climb": 45.0,
                "Mission::ReachStar": 0.0, "Hmc::MetalSwitch": 0.0, "SecretEntrance::Enter": 0.0,
            }

    b2 = run_stage(b1, d2, "v041_s2_finish", "stars:46@6.3", 2.00)
    if b2:
        _, p2 = C.load_m64(b2)
        g = gen.create_game(); s = C.FastState(g, C.JP)
        for p in p2: g.step_game(p)
        hb = s.course_stars[5]
        s2, s100 = bool(hb & 2), bool(hb & 64)
        print(f"Stage 2 verify ({len(p2)}f): lvl={s.level}.{s.area} st={s.stars} 100c={s100} S2={s2} pos={s.pos} act=0x{s.action:x}", flush=True)
        if s.stars == 46 and s2 and s100 and (s.level, s.area) == (6, 3):
            out_final = os.path.join(OUT_RUNS, "v041_hmc_100c_s2_verified.m64")
            hdr_jp, _ = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v040.m64"))
            C.save_m64(out_final, hdr_jp, p2)
            v40_f, old_f, us_dur = 75203, 87168, 57708 - 54773
            new_dur = len(p2) - v40_f
            new_delta = new_dur - us_dur
            print(f"*** V041 VERIFIED WIN!! total={len(p2)}f (old={old_f}f) new_delta={new_delta:+d}f (old=+9030f, SAVED {9030 - new_delta}f!) -> {out_final}", flush=True)


if __name__ == "__main__":
    main()
