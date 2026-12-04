#!/usr/bin/env python3
"""Finish V096 RR:S4 from v096_on_top_seed.m64 (r=343, (-1594,-1119,5237)) -> Star 4 (-5850,-700,4950) -> L6A2 via 45s 1T atlas_search, then polish ALL of r=124..end via speedup!"""
import json, os, subprocess, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

WORK = f"{BASE}/runs/old_star_opt/scout-2/jp_exclusive_saves/v096_ramp_work"

def main():
    seed_path = f"{WORK}/v096_on_top_seed.m64"
    hdr, pads = C.load_m64(seed_path)
    n_seed = len(pads)
    print(f"Loaded on-top seed: len={n_seed} (r={n_seed-143102})", flush=True)

    # Build razor-sharp Course_RR atlas restricted strictly to stars 91..92!
    d = json.load(open(f"{BASE}/oss2/atlases/star120_jp.json"))
    d["config"]["tech"] = "all"
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_RR", "Upstairs_74to118"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] == "Course_RR":
            c["params"]["min_stars"] = 91
            c["params"]["max_stars"] = 92
            c["params"]["grid_log2"] = 7
            c["params"]["y_grid_log2"] = 7
            c["params"]["key_coins"] = False
            c["params"]["key_red_coins"] = False
            c["params"]["key_red_coin_mask"] = False
            c["params"]["key_coin_pareto"] = False
            c["params"]["key_supply_sig"] = False
            c["params"]["directive_rules"] = []
            c["params"]["directive_weights"] = {
                "Star::Collect": 45.0,
                "Mission::ReachStar": 40.0,
                "RrSwing::Cross": 40.0,
                "Platform::Ride": 18.0,
                "Platform::ApexJump": 18.0,
                "Coins::ClusterTour": 0.0,
                "Coins::Milestone": 0.0,
                "Coins::Reach100": 0.0,
                "Coins::Spawn100NearStar": 0.0,
                "TwoStar::CoinRun": 0.0,
                "TwoStar::WingRing": 0.0,
                "BlueCoinSwitch::Press": 0.0,
                "BlueCoinSwitch::Run": 0.0,
                "HiddenBlueCoin::Collect": 0.0,
                "RedCoin::Next": 0.0,
                "RedCoin::Chain2": 0.0,
                "Mission::ReachRedCoinStar": 0.0,
                "Coin::Collect": 0.0,
                "Pole::Climb": 0.0,
                "Npc::Talk": 0.0,
                "BlueCoinSwitch::Pound": 0.0,
                "RrCarpet::Ride": 0.0,
            }
            c["params"]["progress"] = {
                "kind": "thresholds",
                "steps": [
                    {"max_x": -5500.0, "min_y": -1200.0, "bonus": 95},
                    {"max_x": -4600.0, "min_y": -1200.0, "bonus": 80},
                    {"max_x": -3400.0, "min_y": -1200.0, "bonus": 65},
                    {"max_x": -2400.0, "min_y": -1200.0, "bonus": 50},
                    {"max_x": -1800.0, "min_y": -1160.0, "bonus": 35},
                ]
            }
            c["children"] = [
                {
                    "kind": "StarCollect",
                    "name": "RRStar4Collect",
                    "params": {"step": 250, "max_dist": 6000, "emit_pos": True}
                },
                {
                    "kind": "Lens",
                    "name": "SwingCrossLens",
                    "params": {
                        "center": [-3600, -900, 4750],
                        "radius": 2400,
                        "grid_log2": 7,
                        "speed_step": 15,
                        "vspeed_step": 15,
                        "yaw_sectors": 8,
                        "actions": []
                    }
                }
            ]
        elif c["name"] == "Upstairs_74to118":
            c["params"]["min_stars"] = 91
            c["params"]["max_stars"] = 92

    atlas_path = f"{WORK}/v096_from_top_atlas.json"
    json.dump(d, open(atlas_path, "w"), indent=2)

    out_dir = f"{WORK}/from_top_run"
    os.makedirs(out_dir, exist_ok=True)
    best_m64 = f"{WORK}/v096_from_top_best.m64"
    if os.path.exists(best_m64): os.remove(best_m64)

    env = os.environ.copy()
    env.update({
        "RAYON_NUM_THREADS": "1",
        "OSS_SAVE_BUDGET_MB": "256",
        "OSS_MAX_SAVE_MB": "256",
        "OSS_ROM": C.JP_ROM,
        "OSS_TRIAL_FROM": str(n_seed - 2),
        "OSS_TRIAL_GOAL": "stars:92@6.2",
        "OSS_AUTO_SPEED": "1",
    })
    cmd = [
        "nice", "-n", "10",
        f"{BASE}/target/release/atlas_search",
        atlas_path, "0.75", "1",
        "--load-m64", seed_path,
        "--out", out_dir,
        "--export-m64", best_m64,
    ]
    print("Running 45s 1T atlas_search from r=343 -> stars:92@6.2...", flush=True)
    t0 = time.time()
    p = subprocess.run(cmd, cwd=BASE, env=env, capture_output=True, text=True)
    print(f"rc={p.returncode} in {time.time()-t0:.1f}s")
    print(p.stdout[-2200:])
    if os.path.exists(best_m64):
        _, bp = C.load_m64(best_m64)
        print(f"EXPORTED {best_m64}: len={len(bp)}f (visit={len(bp)-142786}f, L15A1={len(bp)-143102}f vs scout-4 688f!!)")

if __name__ == "__main__":
    main()
