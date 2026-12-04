#!/usr/bin/env python3
"""2-Stage V057 OPT #2 finisher from v057_pillars_exp/best.m64[:108188] (p_left=0 ALL 4 PILLARS DONE, c=55!):
Stage A (75s, 1T nice -n 10): Starting at f=108,340 (Pyramid Top ALREADY OPEN, c=55, pos=(-2245,18,-3059),
  FlyGuy (-3063, 889, -1526) +2c right next to Pyramid!), kill FlyGuy / collect +2c -> >=57c!
  (No Course_SSL_Pyramid in Stage A -> best.m64 exports highest coin/sub_prog cell >=57c!)
Stage B (60s, 1T nice -n 10): Starting from exact first >=57c frame of Stage A, jump straight into
  the ALREADY-OPEN Pyramid TopHole (-2048, 1280, -1024) -> L8A2 [0, 5500, 256] (front-door blocked at y<=500)!
Stage C: Splice verbatim 1,179f 7310M L8A2 (u=72390..73558) + full Frame-0 JP WASM verification
  -> runs/old_star_opt/scout-5/v057_opt2.m64!
"""
import copy, json, math, os, shutil, struct, subprocess, sys, time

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


def make_stage_a_atlas(path):
    """Stage A: 55c -> >=57c (kill FlyGuy (-3063, 889, -1526) or grab 2 coins). No L8A2 stage so best.m64 exports >=57c!"""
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
            p["coin_step"] = 1
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["stage_bonus"] = 120
            c["children"] = [
                {
                    "kind": "ObjectCount",
                    "name": "SSLFlyGuys",
                    "params": {"bhv": ["bhvFlyGuy"], "max_count": 3},
                },
                {
                    "kind": "CapState",
                    "name": "SSLCap",
                    "params": {"timer_step": 150},
                },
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
                        "Coin::Collect": 150.0,
                        "CoinFormation::Sweep": 120.0,
                        "Coins::ClusterTour": 110.0,
                        "Coins::Reach100": 95.0,
                        "Coins::Milestone": 70.0,
                        "RedCoin::Next": 80.0,
                        "Shell::Ride": 40.0,
                        "Shell::Drive": 50.0,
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
                        "Pyramid::TopHole": 80.0,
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


def make_stage_b_atlas(path):
    """Stage B: Already >=57c & Pyramid Top ALREADY OPEN! Jump straight into TopHole (front-door blocked y<=500)!"""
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
            p["key_coins"] = False
            p["key_supply_sig"] = False
            p["stage_bonus"] = 90
            c["children"] = [{"kind": "CapState", "name": "SSLCap", "params": {"timer_step": 150}}]
            p["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_y": 500.0,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0,
                        "Pyramid::TopHole": 120.0,
                        "WallKick::Climb": 55.0,
                        "TripleJumpWallKick::Climb": 55.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_y": 500.0,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Npc::Talk": 0.0,
                        "WarpHole::Enter": 160.0,
                        "Pyramid::TopHole": 160.0,
                        "WallKick::Climb": 50.0,
                    },
                },
            ]
            kept.append(c)
        elif nm == "Course_SSL_Pyramid":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 61
            c["params"]["max_stars"] = 61
            c["params"]["stage_bonus"] = 260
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
    _, p_pads = C.load_m64(os.path.join(OUT_RUNS, "v057_pillars_exp/best.m64"))
    assert p_pads[:PRE_LEN] == pads56

    # Start Stage A at f=108,340 (Pyramid Top ALREADY OPEN, c=55, pos=(-2245, 18, -3059), FlyGuy (-3063, 889, -1526)!)
    seed_a = os.path.join(OUT_TOOLS, "v057_p0_55c_seed.m64")
    C.save_m64(seed_a, hdr56, p_pads[:108340])
    atlas_a = os.path.join(OUT_TOOLS, "atlas_v057_stage_a.json")
    make_stage_a_atlas(atlas_a)

    wa = os.path.join(OUT_RUNS, "v057_p0_stage_a")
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
        ATLAS_BIN, atlas_a, "1.25", "1",
        "--mode", "explore",
        "--seed", seed_a,
        "--out", wa,
        "--export-m64", ba,
    ]
    print("=== Stage A: f=108,340 (p_left=0 OPEN TOP, c=55) -> >=57c (75s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    pa = subprocess.run(cmd_a, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=180)
    print(f"Stage A done rc={pa.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (pa.stdout or "").splitlines()[-10:]:
        print("  ", ln, flush=True)

    if not os.path.exists(ba):
        print("Stage A: no best.m64!", flush=True)
        return
    _, apads = C.load_m64(ba)
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    cut_57 = None
    for f, p in enumerate(apads):
        g.step_game(p)
        if f >= 108340 and s.level == 8 and s.area == 1 and s.coins >= 57 and s.stars == 61:
            cut_57 = f + 1
            break
    print(f"Stage A check: len={len(apads)} end_c={s.coins} end_la={s.level}.{s.area} cut_57={cut_57} pos={tuple(round(v) for v in s.pos)}", flush=True)
    if cut_57 is None:
        return

    # Stage B: Jump straight into ALREADY-OPEN TopHole from cut_57 (60s, 1T nice -n 10)!
    seed_b = os.path.join(OUT_TOOLS, "v057_p0_57c_seed.m64")
    C.save_m64(seed_b, hdr56, apads[:cut_57])
    atlas_b = os.path.join(OUT_TOOLS, "atlas_v057_stage_b.json")
    make_stage_b_atlas(atlas_b)

    wb = os.path.join(OUT_RUNS, "v057_p0_stage_b")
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
    print(f"\n=== Stage B: f={cut_57} (p_left=0 OPEN TOP, c>=57!) -> TopHole L8A2 (75s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    pb = subprocess.run(cmd_b, cwd=OBRRT_ROOT, env=env_b, capture_output=True, text=True, timeout=180)
    print(f"Stage B done rc={pb.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (pb.stdout or "").splitlines()[-10:]:
        print("  ", ln, flush=True)

    if not os.path.exists(bb):
        print("Stage B: no best.m64!", flush=True)
        return
    _, bpads = C.load_m64(bb)
    out_path = os.path.join(OUT_RUNS, "v057_opt2.m64")
    ok, info = S.splice_l8a2_and_verify(hdr56, bpads, us_gen, jp_gen, us_pads, pads56, v57, out_path)
    print(f"\n*** STAGE B SPLICE + FRAME-0 VERIFY: ***\n{json.dumps(info, indent=2)}", flush=True)


if __name__ == "__main__":
    main()
