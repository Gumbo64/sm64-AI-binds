#!/usr/bin/env python3
"""Speedup pass on V041 HMC:100c+S2 tail (77860..82313) using 1T nice -n 10 --mode speedup!"""
import json, os, shutil, struct, subprocess, sys, time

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
    seed_m64 = os.path.join(OUT_RUNS, "v041_hmc_100c_s2_verified.m64")
    atlas_json = os.path.join(OUT_TOOLS, "atlas_v041_speedup.json")
    work_dir = os.path.join(OUT_RUNS, "v041_speedup")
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
            p["key_coins"] = True
            p["coin_step"] = 1
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["require_100c_first"] = True
            p["stage_bonus"] = 90
            ch["children"] = [c for c in ch.get("children", []) if c.get("kind") != "RngLens"]
            p["directive_rules"] = [
                {
                    "has_100c": False, "min_coins": 100,
                    "weights": {"Star::Collect": 95.0, "Mission::ReachStar": 0.0, "Mission::ReachRedCoinStar": 0.0},
                },
                {
                    "has_100c": False, "min_coins": 80, "max_coins": 99,
                    "weights": {
                        "Star::Collect": 0.0, "Mission::ReachStar": 0.0, "Mission::ReachRedCoinStar": 0.0,
                        "Hmc::MetalSwitch": 0.0, "SecretEntrance::Enter": 0.0,
                        "Coin::Collect": 400.0, "CoinFormation::Sweep": 80.0,
                        "Enemy::Defeat": 80.0, "Coins::Reach100": 65.0, "Coins::ClusterTour": 55.0,
                        "Door::Enter": 35.0,
                    },
                },
                {
                    "has_100c": True,
                    "weights": {
                        "Star::Collect": 95.0, "Mission::ReachRedCoinStar": 85.0, "Door::Enter": 55.0,
                        "WallKick::Climb": 40.0, "TripleJumpWallKick::Climb": 40.0,
                        "Mission::ReachStar": 0.0, "Hmc::MetalSwitch": 0.0, "SecretEntrance::Enter": 0.0,
                    },
                },
            ]
    json.dump(d, open(atlas_json, "w"), indent=2)

    best_m64 = os.path.join(work_dir, "best.m64")
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = C.JP_ROM
    env["OSS_SPEED_FROM"] = "77860"
    env["OSS_SPEED_EXPLORE"] = "0.35"
    env["OSS_TRIAL_FROM"] = "77860"
    env["OSS_TRIAL_GOAL"] = "stars:46@6.3"
    env["OBRRT_GEO"] = "1"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_json, "3.00", "1",
        "--mode", "speedup",
        "--load-m64", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print("Running 1T nice -n 10 --mode speedup on V041 tail (77860..82313, 180s)...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=280)
    dt = time.time() - t0
    print(f"Done in {dt:.1f}s rc={proc.returncode}", flush=True)
    if proc.returncode != 0:
        print("STDERR:", proc.stderr[-800:], flush=True)
    for ln in (proc.stdout or "").splitlines()[-12:]:
        print("  ", ln, flush=True)

    if os.path.exists(best_m64):
        _, bpads = C.load_m64(best_m64)
        hdr40, pads40 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v040.m64"))
        gen = SM64GameGenerator.from_file(C.JP_ROM)
        g = gen.create_game(); s = C.FastState(g, C.JP)
        for p in bpads: g.step_game(p)
        hb = s.course_stars[5]
        s2, s100 = bool(hb & 2), bool(hb & 64)
        pref_ok = (pads40 == bpads[:len(pads40)])
        print(f"VERIFY ({len(bpads)}f, pref_ok={pref_ok}): lvl={s.level}.{s.area} st={s.stars} HMC=0x{hb:02x} (100c={s100},S2={s2}) act=0x{s.action:x} pos={s.pos} rng=0x{s.rng:04x}", flush=True)
        if pref_ok and s.stars == 46 and s2 and s100 and (s.level, s.area) == (6, 3) and len(bpads) < 82313:
            out_opt = os.path.join(OUT_RUNS, "v041_hmc_100c_s2_opt2.m64")
            C.save_m64(out_opt, hdr40, bpads)
            v40_f, old_f, us_dur = 75203, 87168, 57708 - 54773
            new_dur = len(bpads) - v40_f
            new_delta = new_dur - us_dur
            print(f"*** V041 OPT #2 VERIFIED WIN!! {len(bpads)}f (saved {82313 - len(bpads)}f more! Total saved={old_f - len(bpads)}f, delta={new_delta:+d}f) -> {out_opt}", flush=True)


if __name__ == "__main__":
    main()
