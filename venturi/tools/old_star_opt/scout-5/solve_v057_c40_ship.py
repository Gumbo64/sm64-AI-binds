#!/usr/bin/env python3
"""SHIP-FIRST V057 SSL:100c+S6 3-Stage Atlas + Verbatim 1,179f L8A2 Splice!
Starts from our 100% legal Frame-0 verified seed_v057_c40.m64 (f=105,467, dur=1,262f, c=40,
ALL 4 PILLARS DONE / Pyramid Top ALREADY OPEN, 700f Wing Cap left!):
  Stage A (150s, 1T nice -n 10): f=105,467 (c=40) -> c>=57 in L8A1
  Stage B (75s,  1T nice -n 10): cut_57 -> ALREADY-OPEN Pyramid TopHole -> L8A2 [0, 5500, 256]
  Stage C: Splice verbatim 1,179f 7310M L8A2 Lockstep -> 100c + S6 -> L6A3 + Frame-0 JP WASM verify!
"""
import copy, json, os, shutil, subprocess, sys, time

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
ATLAS_BIN = os.path.join(OBRRT_ROOT, "target/release/atlas_search")
STAR120_JP = os.path.join(OBRRT_ROOT, "oss2/atlases/star120_jp.json")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}
PRE_LEN = 104205

sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
sys.path.insert(0, OUT_TOOLS)
import jp_core as C
import solve_v057_opt2 as S
from solve_v057_p0_57c import make_stage_b_atlas
from sm64_binds import SM64GameGenerator


def make_stage_a_c40_atlas(path):
    """Stage A: c=40 -> >=57c in L8A1 (NW BC, SE BC, West2, PyrLedge, NRed, SWRed, FlyGuy). Pyramid Top ALREADY OPEN!"""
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
            p["y_grid_log2"] = 7
            p["key_coins"] = True
            p["coin_step"] = 2
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["stage_bonus"] = 120
            c["children"] = [
                {"kind": "ObjectCount", "name": "SSLFlyGuys", "params": {"bhv": ["bhvFlyGuy"], "max_count": 3}},
                {"kind": "CapState", "name": "SSLCap", "params": {"timer_step": 180}},
            ]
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
                        "PyramidPillar::Touch": 0.0,
                        "Enemy::Defeat": 150.0,
                        "Coin::Collect": 160.0,
                        "CoinFormation::Sweep": 130.0,
                        "Coins::ClusterTour": 120.0,
                        "Coins::Reach100": 100.0,
                        "Coins::Milestone": 75.0,
                        "RedCoin::Next": 110.0,
                        "Shell::Ride": 50.0,
                        "Shell::Drive": 60.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": 57,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0,
                        "Pyramid::TopHole": 90.0,
                    },
                },
            ]
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Npc::Talk"] = 0.0
    dw["Star::Collect"] = 0.0
    dw["Mission::ReachStar"] = 0.0
    dw["WarpHole::Enter"] = 0.0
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
    seed_a = os.path.join(OUT_RUNS, "seed_v057_c40.m64")
    _, s_pads = C.load_m64(seed_a)
    assert s_pads[:PRE_LEN] == pads56
    n_seed = len(s_pads)

    atlas_a = os.path.join(OUT_TOOLS, "atlas_v057_c40_a.json")
    make_stage_a_c40_atlas(atlas_a)
    wa = os.path.join(OUT_RUNS, "v057_c40_stage_a")
    shutil.rmtree(wa, ignore_errors=True)
    os.makedirs(wa, exist_ok=True)
    ba = os.path.join(wa, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_ROM"] = C.JP_ROM
    env["OBRRT_GROUNDS_FIX"] = "1"
    env["OBRRT_GEO"] = "1"

    cmd_a = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_a, "2.50", "1",
        "--mode", "explore",
        "--seed", seed_a,
        "--out", wa,
        "--export-m64", ba,
    ]
    print(f"=== Stage A: f={n_seed} (c=40, OPEN TOP) -> >=57c (150s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    pa = subprocess.run(cmd_a, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=240)
    print(f"Stage A done rc={pa.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (pa.stdout or "").splitlines()[-12:]:
        print("  ", ln, flush=True)

    if not os.path.exists(ba):
        print("Stage A: no best.m64!", flush=True)
        return
    _, apads = C.load_m64(ba)
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    cut_57 = None; max_c = 0; max_c_f = n_seed
    for f, p in enumerate(apads):
        g.step_game(p)
        if f >= n_seed and s.level == 8 and s.area == 1 and s.stars == 61:
            if s.coins > max_c:
                max_c = s.coins; max_c_f = f + 1
            if s.coins >= 57 and cut_57 is None:
                cut_57 = f + 1
                break
    print(f"Stage A check: len={len(apads)} max_c={max_c}@{max_c_f} cut_57={cut_57} pos={tuple(round(v) for v in s.pos)}", flush=True)
    if cut_57 is None:
        return

    # Stage B: Jump straight into ALREADY-OPEN TopHole from cut_57 (75s, 1T nice -n 10)!
    seed_b = os.path.join(OUT_TOOLS, "v057_c40_57c_seed.m64")
    C.save_m64(seed_b, hdr56, apads[:cut_57])
    atlas_b = os.path.join(OUT_TOOLS, "atlas_v057_c40_b.json")
    make_stage_b_atlas(atlas_b)
    wb = os.path.join(OUT_RUNS, "v057_c40_stage_b")
    shutil.rmtree(wb, ignore_errors=True)
    os.makedirs(wb, exist_ok=True)
    bb = os.path.join(wb, "best.m64")

    env_b = dict(env)
    env_b["OSS_TRIAL_FROM"] = str(cut_57)
    env_b["OSS_TRIAL_GOAL"] = "zone:8.2"

    cmd_b = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_b, "1.25", "2",
        "--mode", "explore",
        "--seed", seed_b,
        "--out", wb,
        "--export-m64", bb,
    ]
    print(f"\n=== Stage B: f={cut_57} (c>=57, OPEN TOP!) -> TopHole L8A2 (75s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    pb = subprocess.run(cmd_b, cwd=OBRRT_ROOT, env=env_b, capture_output=True, text=True, timeout=180)
    print(f"Stage B done rc={pb.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (pb.stdout or "").splitlines()[-12:]:
        print("  ", ln, flush=True)

    if not os.path.exists(bb):
        print("Stage B: no best.m64!", flush=True)
        return
    _, bpads = C.load_m64(bb)
    out_path = os.path.join(OUT_RUNS, "v057_opt_ship.m64")
    ok, info = S.splice_l8a2_and_verify(hdr56, bpads, us_gen, jp_gen, us_pads, pads56, v57, out_path)
    print(f"\n*** STAGE C SPLICE + FRAME-0 VERIFY: ***\n{json.dumps(info, indent=2)}", flush=True)


if __name__ == "__main__":
    main()
