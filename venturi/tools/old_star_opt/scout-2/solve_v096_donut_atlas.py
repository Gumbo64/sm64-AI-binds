#!/usr/bin/env python3
"""Solve V096 RR:S4 via Lower Donut-Ramp route using 1T atlas_search from r=239 (-1083.7, -1935.0, 6282.0) -> stars:92@6.2!"""
import json, os, subprocess, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

WORK = f"{BASE}/runs/old_star_opt/scout-2/jp_exclusive_saves/v096_ramp_work"
os.makedirs(WORK, exist_ok=True)

def main():
    hdr, p96 = C.load_m64(f"{BASE}/runs/old_star_opt/scout-4/v096_rr_s4_onpace.m64")
    _, pus = C.load_m64(C.US_M64)
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    g = gen.create_game(); s = C.FastState(g, C.JP)

    # Exact chain/v095 prefix + v096 hub/act select up to L15A1 entry (143,102)
    pads = list(p96[:143102])
    for p in pads: g.step_game(p)
    # r=1..124 US pads (100% JP identical)
    for r in range(1, 125):
        p = pus[116446 + r]; g.step_game(p); pads.append(p)
    # Leg 1: run 11f (-44,-128), LJ -> ledge grab Donut Block (-13.1, -1935.0, 6268.0) at r=186
    for _ in range(11):
        p = GamePad(0, -44, -128); g.step_game(p); pads.append(p)
    for btn in (0x2000, 0xA000):
        p = GamePad(btn, -44, -128); g.step_game(p); pads.append(p)
    for k in range(2, 52):
        p = GamePad(0x8000, -44, -128); g.step_game(p); pads.append(p)
        if k > 25 and (s.action & 0x800) == 0: break
    # Fast ledge climb to r=205
    for j in range(1, 25):
        btn = 0x8000 if (j % 2 == 1 and s.action == 0x0800034b) else 0
        p = GamePad(btn, -128, -32); g.step_game(p); pads.append(p)
        if s.action in (0x04000440, 0x0c400201): break
    # Leg 2: run 3f (-128, 0), LJ -> land at (-1083.7, -1935.0, 6282.0) at r=239!
    for _ in range(3):
        p = GamePad(0, -128, 0); g.step_game(p); pads.append(p)
    for btn in (0x2000, 0xA000):
        p = GamePad(btn, -128, 0); g.step_game(p); pads.append(p)
    for k in range(2, 45):
        p = GamePad(0x8000, -128, 0); g.step_game(p); pads.append(p)
        if k > 8 and (s.action & 0x800) == 0: break

    seed_path = f"{WORK}/v096_ramp_seed.m64"
    C.save_m64(seed_path, hdr, pads)
    n_seed = len(pads)
    r_seed = n_seed - 143102
    print(f"Saved seed {seed_path}: len={n_seed} (r={r_seed}) pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:08x} st={s.stars}", flush=True)

    # Build laser-focused Course_RR atlas for Star 4 (-5850, -700, 4950) via steps (-1400,-1750,6100)->(-1610,-1494,5800)->(-1400,-1238,5500)->(-1800,-1116,4900)->(-3557,-809,4619)->Star4!
    d = json.load(open(f"{BASE}/oss2/atlases/star120_jp.json"))
    d["config"]["tech"] = "all"
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_RR", "Upstairs_74to118"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] == "Course_RR":
            c["params"]["grid_log2"] = 7
            c["params"]["y_grid_log2"] = 7
            c["params"]["key_coins"] = False
            c["params"]["key_red_coins"] = False
            c["params"]["key_red_coin_mask"] = False
            c["params"]["key_coin_pareto"] = False
            c["params"]["key_supply_sig"] = False
            c["params"]["directive_rules"] = []
            c["params"]["directive_weights"] = {
                "Star::Collect": 40.0,
                "Mission::ReachStar": 36.0,
                "RrSwing::Cross": 30.0,
                "Platform::Ride": 16.0,
                "Platform::ApexJump": 16.0,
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
            }
            c["params"]["progress"] = {
                "kind": "thresholds",
                "steps": [
                    {"max_x": -5200.0, "min_y": -1200.0, "bonus": 90},
                    {"max_x": -4400.0, "min_y": -1200.0, "bonus": 78},
                    {"max_x": -3200.0, "min_y": -1200.0, "bonus": 68},
                    {"max_x": -2200.0, "min_y": -1150.0, "bonus": 58},
                    {"max_x": -1200.0, "min_y": -1150.0, "max_z": 5260.0, "bonus": 48},
                    {"max_x": -1200.0, "min_y": -1300.0, "max_z": 5650.0, "bonus": 38},
                    {"max_x": -1200.0, "min_y": -1550.0, "max_z": 5950.0, "bonus": 28},
                    {"max_x": -1200.0, "min_y": -1780.0, "max_z": 6250.0, "bonus": 18},
                ]
            }
            c["children"] = [
                {
                    "kind": "StarCollect",
                    "name": "RRStar4Collect",
                    "params": {"step": 250, "max_dist": 9000, "emit_pos": True}
                },
                {
                    "kind": "Lens",
                    "name": "RampStepsLens",
                    "params": {
                        "center": [-1450, -1500, 5750],
                        "radius": 900,
                        "grid_log2": 6,
                        "speed_step": 12,
                        "vspeed_step": 12,
                        "yaw_sectors": 8,
                        "actions": []
                    }
                },
                {
                    "kind": "Lens",
                    "name": "TopPlatSwingLens",
                    "params": {
                        "center": [-3500, -1000, 4800],
                        "radius": 2600,
                        "grid_log2": 7,
                        "speed_step": 15,
                        "vspeed_step": 15,
                        "yaw_sectors": 8,
                        "actions": []
                    }
                }
            ]
    atlas_path = f"{WORK}/v096_ramp_atlas.json"
    json.dump(d, open(atlas_path, "w"), indent=2)

    out_dir = f"{WORK}/explore_run"
    os.makedirs(out_dir, exist_ok=True)
    best_m64 = f"{WORK}/v096_ramp_best.m64"
    env = os.environ.copy()
    env.update({
        "RAYON_NUM_THREADS": "1",
        "OSS_SAVE_BUDGET_MB": "256",
        "OSS_MAX_SAVE_MB": "256",
        "OSS_ROM": C.JP_ROM,
        "OSS_TRIAL_FROM": str(n_seed - 4),
        "OSS_TRIAL_GOAL": "stars:92@6.2",
        "OSS_AUTO_SPEED": "1",
    })
    cmd = [
        "nice", "-n", "10",
        f"{BASE}/target/release/atlas_search",
        atlas_path, "0.90", "1",
        "--load-m64", seed_path,
        "--out", out_dir,
        "--export-m64", best_m64,
    ]
    print("Running 54s 1T atlas_search for V096 lower Donut-Ramp route...", flush=True)
    t0 = time.time()
    p = subprocess.run(cmd, cwd=BASE, env=env, capture_output=True, text=True)
    print(f"rc={p.returncode} in {time.time()-t0:.1f}s")
    print(p.stdout[-2500:])
    if p.stderr:
        print("STDERR:", p.stderr[-800:])
    if os.path.exists(best_m64):
        _, bp = C.load_m64(best_m64)
        print(f"EXPORTED {best_m64}: len={len(bp)}f (visit={len(bp)-142786}f, L15A1={len(bp)-143102}f vs scout-4 688f!!)")

if __name__ == "__main__":
    main()
