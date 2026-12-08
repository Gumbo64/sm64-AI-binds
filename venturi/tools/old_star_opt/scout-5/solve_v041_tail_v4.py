#!/usr/bin/env python3
"""Solve V041 HMC:100c+S2 tail (v4): Side milestone lanes out of elevator door into Snufit/Swoop/CoinFormation wing (1T nice -n 10)."""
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


def main():
    seed_m64 = os.path.join(OUT_TOOLS, "v041_93c_8rc_seed.m64")
    atlas_json = os.path.join(OUT_TOOLS, "atlas_v041_tail_v4.json")
    work_dir = os.path.join(OUT_RUNS, "v041_tail_v4")
    shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)

    d = json.load(open(STAR120_JP))
    d["atlas"]["children"] = [ch for ch in d["atlas"]["children"] if ch["name"] in (ALWAYS_KEEP | {"Course_HMC"})]
    d["atlas"]["children"].append({
        "kind": "Stage", "name": "Basement_Done",
        "params": {"level": 6, "area": 3, "min_stars": 46, "max_stars": 46, "grid_log2": 9, "stage_bonus": 250},
        "children": [],
    })
    for ch in d["atlas"]["children"]:
        if ch["name"] == "Course_HMC":
            p = ch["params"]
            p["min_stars"] = 44
            p["max_stars"] = 46
            p["coin_step"] = 1
            p["key_coins"] = True
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["require_100c_first"] = True
            p["stage_bonus"] = 90
            ch["children"] = [c for c in ch.get("children", []) if c.get("kind") != "RngLens"]
            # Side milestone lanes for exiting elevator door -> Snufit hall -> Swoop/CoinFormation wing!
            ch["children"].extend([
                {"kind": "Side", "name": "HMCDoorOut", "params": {"point": [3818, 205, 760], "normal": [0, 0, -1], "radius": 14000}},
                {"kind": "Side", "name": "HMCSnufitHall", "params": {"point": [4500, -500, -1200], "normal": [0, 0, -1], "radius": 14000}},
                {"kind": "Side", "name": "HMCSwoopWing", "params": {"point": [4500, -600, -4000], "normal": [0, 0, -1], "radius": 14000}},
                {"kind": "MrICircle", "name": "HMCMrI", "params": {"max_dist": 2500}},
            ])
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
                        "Object::Break": 0.0, "Pole::Climb": 0.0,
                        "Coin::Collect": 450.0, "CoinFormation::Sweep": 85.0,
                        "Enemy::Defeat": 80.0, "MrI::Circle": 45.0,
                        "Coins::Reach100": 65.0, "Coins::ClusterTour": 55.0, "TwoStar::CoinRun": 30.0,
                        "Door::Enter": 30.0,
                    },
                },
                {
                    "has_100c": True,
                    "weights": {
                        "Star::Collect": 95.0, "Mission::ReachRedCoinStar": 85.0, "Door::Enter": 60.0,
                        "Mission::ReachStar": 0.0, "Hmc::MetalSwitch": 0.0, "SecretEntrance::Enter": 0.0,
                    },
                },
            ]
    json.dump(d, open(atlas_json, "w"), indent=2)

    best_m64 = os.path.join(work_dir, "best.m64")
    n_seed = (os.path.getsize(seed_m64) - 1024) // 4
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = C.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OSS_TRIAL_GOAL"] = "stars:46@6.3"
    env["OBRRT_GEO"] = "1"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_json, "3.00", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"Launching 1T nice -n 10 atlas_search v4 from {n_seed}f (goal=stars:46@6.3, 180s)...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=280)
    dt = time.time() - t0
    print(f"Done in {dt:.1f}s rc={proc.returncode}", flush=True)
    for ln in (proc.stdout or "").splitlines()[-12:]:
        print("  ", ln, flush=True)

    stats = json.load(open(os.path.join(work_dir, "stats.json")))
    for k, v in sorted(stats["ga"]["kinds"].items(), key=lambda kv: -kv[1]["tried"])[:12]:
        print(f"    {k:28s}: tried={v['tried']:4d} met={v['met']:4d} succ={v['succ']:4d} add={v['added']:4d} f={v['frames']//1000:5d}k", flush=True)

    c_vals, st_vals = {}, {}
    for ln in open(os.path.join(work_dir, "cells.jsonl")):
        r = json.loads(ln)
        if r["frames"] < 77867: continue
        st = 0; c = None
        for o, f, v in r["key"]:
            if o == 0 and f == 2: st = v
            if o == 5 and f in (5, 9): c = (f, v)
        st_vals[st] = st_vals.get(st, 0) + 1
        if c: c_vals[c] = c_vals.get(c, 0) + 1
    print(f"  f>=77867 st_vals={sorted(st_vals.items())} c_vals={sorted(c_vals.items())}", flush=True)

    if os.path.exists(best_m64):
        _, bpads = C.load_m64(best_m64)
        gen = SM64GameGenerator.from_file(C.JP_ROM)
        g = gen.create_game(); s = C.FastState(g, C.JP)
        for p in bpads: g.step_game(p)
        hb = s.course_stars[5]
        s2, s100 = bool(hb & 2), bool(hb & 64)
        print(f"VERIFY best.m64 ({len(bpads)}f): lvl={s.level}.{s.area} stars={s.stars} HMC_100c={s100} HMC_S2={s2} HMC_bits=0x{hb:02x} pos={s.pos} act=0x{s.action:x}", flush=True)
        if s.stars == 46 and s2 and s100 and (s.level, s.area) == (6, 3):
            out_final = os.path.join(OUT_RUNS, "v041_hmc_100c_s2_verified.m64")
            hdr_jp, _ = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v040.m64"))
            C.save_m64(out_final, hdr_jp, bpads)
            old_f = 87168
            v40_f = 75203
            us_dur = 57708 - 54773
            new_dur = len(bpads) - v40_f
            new_delta = new_dur - us_dur
            print(f"*** V041 VERIFIED WIN!! ***", flush=True)
            print(f"  total_f={len(bpads)} (old={old_f}, saved={old_f - len(bpads)}f!)", flush=True)
            print(f"  visit_dur={new_dur}f vs US {us_dur}f -> new_delta={new_delta:+d}f (old=+9030f, saved={9030 - new_delta}f!)", flush=True)
            print(f"  saved -> {out_final}", flush=True)


if __name__ == "__main__":
    main()
