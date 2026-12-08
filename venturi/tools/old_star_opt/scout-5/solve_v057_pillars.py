#!/usr/bin/env python3
"""Solve #2 V057 SSL:100c+S6 via fast Drop-2 4-Pillars + >=57c -> TopHole [0,5500,256]
+ verbatim 1,179f 7310M L8A2 splice!
Stage 1 (150s, 1T nice -n 10 explore): From chain/v057.m64[:106981] (+2,776f, 52c, ALREADY 3 pillars left!),
  grab +5c + touch remaining 3 pillars (SSLPillars + SSLPillarNear/Touch + PyramidPillar::Touch=95)
  -> open TopHole (min_y=500 WarpHole::Enter=120, front-door blocked at y<=500!) -> splice verbatim 1,179f L8A2!
Stage 2 (150s, 1T nice -n 10 speedup): From OSS_SPEED_FROM=105450 (30c Wing Cap!) -> TopHole entry
  (OSS_CORRIDOR=0, OSS_SPEED_EXPLORE=0.45) -> re-splice verbatim 1,179f L8A2 -> Frame-0 verify!
"""
import copy, json, os, shutil, struct, subprocess, sys, time

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
ATLAS_BIN = os.path.join(OBRRT_ROOT, "target/release/atlas_search")
STAR120_JP = os.path.join(OBRRT_ROOT, "oss2/atlases/star120_jp.json")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}
PRE_LEN = 104205
US_VISIT_LEN = 2536
OLD_V057_DELTA = 9980
CUR_OPT1_TOTAL = 112135

sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
sys.path.insert(0, OUT_TOOLS)
import jp_core as C
import solve_v057_opt2 as S
from sm64_binds import SM64GameGenerator


def make_pillars_atlas(path, coin_step=2):
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == "Course_SSL":
            c = copy.deepcopy(ch)
            p = c["params"]
            p["min_stars"] = 61
            p["max_stars"] = 61
            p["grid_log2"] = 8
            p["y_grid_log2"] = 8
            p["key_coins"] = True
            p["coin_step"] = coin_step
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["stage_bonus"] = 90
            c["children"] = [
                sub for sub in c.get("children", [])
                if sub["name"] in ("SSLCap", "SSLPillars", "SSLPillarNear", "SSLOasisEnemies", "SSLShellNear")
            ]
            # Order matters: block Front Door WarpHole::Enter at y <= 500!
            p["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_coins": 56,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0,
                        "Pyramid::TopHole": 0.0,
                        "PyramidPillar::Touch": 95.0,
                        "Tech::HyperFly": 85.0,
                        "Shell::Drive": 55.0,
                        "Shell::Ride": 35.0,
                        "Coins::ClusterTour": 75.0,
                        "Coins::Reach100": 65.0,
                        "Coins::Milestone": 45.0,
                        "Coin::Collect": 85.0,
                        "CoinFormation::Sweep": 70.0,
                        "Enemy::Defeat": 60.0,
                        "RedCoin::Next": 55.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": 57,
                    "max_y": 500.0,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0,
                        "PyramidPillar::Touch": 120.0,
                        "Pyramid::TopHole": 95.0,
                        "Tech::HyperFly": 85.0,
                        "Shell::Drive": 55.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": 57,
                    "min_y": 500.0,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "Npc::Talk": 0.0,
                        "PyramidPillar::Touch": 120.0,
                        "Pyramid::TopHole": 120.0,
                        "WarpHole::Enter": 120.0,
                        "Tech::HyperFly": 85.0,
                    },
                },
            ]
            kept.append(c)
        elif nm == "Course_SSL_Pyramid":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 61
            c["params"]["max_stars"] = 61
            c["params"]["stage_bonus"] = 250
            c["children"] = []
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Npc::Talk"] = 0.0
    dw["Star::Collect"] = 0.0
    dw["Mission::ReachStar"] = 0.0
    json.dump(d, open(path, "w"), indent=2)


def main():
    os.makedirs(OUT_TOOLS, exist_ok=True)
    os.makedirs(OUT_RUNS, exist_ok=True)
    sr = json.load(open(os.path.join(OBRRT_ROOT, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v57 = sr[57]
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    hdr56, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))
    _, pads57 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v057.m64"))

    out_path = os.path.join(OUT_RUNS, "v057_opt2.m64")
    best_total = CUR_OPT1_TOTAL
    best_l8a1_m64 = None

    # Stage 1: Explore from f=106,981 (+2,776f, 52c, ALREADY 3 pillars left!)
    seed1 = os.path.join(OUT_TOOLS, "v057_p3_52c_seed.m64")
    C.save_m64(seed1, hdr56, pads57[:106981])
    atlas1 = os.path.join(OUT_TOOLS, "atlas_v057_pillars.json")
    make_pillars_atlas(atlas1, coin_step=2)

    w1 = os.path.join(OUT_RUNS, "v057_pillars_exp")
    shutil.rmtree(w1, ignore_errors=True)
    os.makedirs(w1, exist_ok=True)
    b1 = os.path.join(w1, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_ROM"] = C.JP_ROM
    env["OBRRT_GROUNDS_FIX"] = "1"
    env["OBRRT_GEO"] = "1"
    env["OSS_TRIAL_FROM"] = "106981"
    env["OSS_TRIAL_GOAL"] = "zone:8.2"

    cmd1 = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas1, "2.50", "1",
        "--mode", "explore",
        "--seed", seed1,
        "--out", w1,
        "--export-m64", b1,
    ]
    print("=== Stage 1: Drop-2 Pillars Explore from f=106,981 (3 pillars left, 52c, 150s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    p1 = subprocess.run(cmd1, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=270)
    print(f"Done rc={p1.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (p1.stdout or "").splitlines()[-12:]:
        print("  ", ln, flush=True)

    if os.path.exists(b1):
        _, bp1 = C.load_m64(b1)
        cand1 = os.path.join(w1, "spliced_verified.m64")
        ok1, info1 = S.splice_l8a2_and_verify(hdr56, bp1, us_gen, jp_gen, us_pads, pads56, v57, cand1)
        print(f"STAGE 1 SPLICE+VERIFY: {json.dumps(info1)}", flush=True)
        if ok1 and info1["total_frames"] < best_total:
            best_total = info1["total_frames"]
            shutil.copyfile(cand1, out_path)
            best_l8a1_m64 = os.path.join(OUT_TOOLS, "v057_stage1_l8a1.m64")
            C.save_m64(best_l8a1_m64, hdr56, bp1[:info1["l8a2_entry_frame"] + 5])
            print(f"*** NEW BEST V057 OPT2 (Stage 1): {best_total}f (delta={info1['visit_delta']:+d}f, saved {info1['saved_vs_opt1']}f vs opt1 / {info1['saved_vs_chain']}f vs chain!) -> {out_path} ***", flush=True)

    # Stage 2: Speedup L8A1 from f=105,450 (30c Wing Cap!) -> TopHole entry (150s, 1T nice -n 10)!
    # Load either Stage 1's winning L8A1 or v057_opt.m64[:110965] (which already opens all 4 pillars -> TopHole!)
    if best_l8a1_m64 is None:
        _, opt1_pads = C.load_m64(os.path.join(OBRRT_ROOT, "runs/old_star_opt/tas120-explorer/v057_opt.m64"))
        best_l8a1_m64 = os.path.join(OUT_TOOLS, "v057_opt1_l8a1.m64")
        C.save_m64(best_l8a1_m64, hdr56, opt1_pads[:110965])

    w2 = os.path.join(OUT_RUNS, "v057_pillars_sp")
    shutil.rmtree(w2, ignore_errors=True)
    os.makedirs(w2, exist_ok=True)
    b2 = os.path.join(w2, "best.m64")
    env2 = dict(env)
    env2["OSS_SPEED_FROM"] = "105450"
    env2["OSS_SPEED_EXPLORE"] = "0.45"
    env2["OSS_CORRIDOR"] = "0"
    env2["OSS_TRIAL_FROM"] = "105450"
    env2["OSS_TRIAL_GOAL"] = "zone:8.2"

    cmd2 = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas1, "2.50", "2",
        "--mode", "speedup",
        "--rom", C.JP_ROM,
        "--load-m64", best_l8a1_m64,
        "--out", w2,
        "--export-m64", b2,
    ]
    print(f"\n=== Stage 2: Drop-2 Pillars Speedup from f=105,450 (loading {os.path.basename(best_l8a1_m64)}, 150s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    p2 = subprocess.run(cmd2, cwd=OBRRT_ROOT, env=env2, capture_output=True, text=True, timeout=270)
    print(f"Done rc={p2.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (p2.stdout or "").splitlines()[-12:]:
        print("  ", ln, flush=True)

    if os.path.exists(b2):
        _, bp2 = C.load_m64(b2)
        cand2 = os.path.join(w2, "spliced_verified.m64")
        ok2, info2 = S.splice_l8a2_and_verify(hdr56, bp2, us_gen, jp_gen, us_pads, pads56, v57, cand2)
        print(f"STAGE 2 SPLICE+VERIFY: {json.dumps(info2)}", flush=True)
        if ok2 and info2["total_frames"] < best_total:
            best_total = info2["total_frames"]
            shutil.copyfile(cand2, out_path)
            print(f"*** NEW BEST V057 OPT2 (Stage 2): {best_total}f (delta={info2['visit_delta']:+d}f, saved {info2['saved_vs_opt1']}f vs opt1 / {info2['saved_vs_chain']}f vs chain!) -> {out_path} ***", flush=True)


if __name__ == "__main__":
    main()
