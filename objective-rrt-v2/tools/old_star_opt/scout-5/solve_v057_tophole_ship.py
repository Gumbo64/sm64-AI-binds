#!/usr/bin/env python3
"""SHIP-FIRST V057 SSL:100c+S6 Top-Hole Finish from c=53 (node=7590, f=107,007, OPEN TOP!):
  Stage B (90s, 1T nice -n 10): f=107,007 (c=53, OPEN TOP) -> TOP HOLE ONLY (y>=3500 -> L8A2 [0,5500,256])!
  Stage C (5s): Verbatim 7310M L8A2 Lockstep (767f) -> u_rel=2135 (c=96, all 5 secrets done, S6 SPAWNED at [803,1229,2337]!)
  Stage D (120s, 1T nice -n 10): c=96 -> grab 4 of 5 coins at (-322..+318,1774,2794) -> 100c Star -> S6 Star -> L6A3!
  Final: Strict continuous Frame-0 JP WASM verify -> runs/old_star_opt/scout-5/v057_opt_ship.m64!
"""
import copy, json, os, shutil, subprocess, sys, time

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
ATLAS_BIN = os.path.join(OBRRT_ROOT, "target/release/atlas_search")
STAR120_JP = os.path.join(OBRRT_ROOT, "oss2/atlases/star120_jp.json")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}
PRE_LEN = 104205
US_VISIT_LEN = 2536

sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
sys.path.insert(0, OUT_TOOLS)
import jp_core as C
import solve_v057_frontdoor_l8a2 as FD
from solve_v057_stage_b_c import extract_node_from_run
from sm64_binds import SM64GameGenerator


def make_tophole_only_atlas(path):
    """Force TopHole ONLY (y >= 3500 in L8A2)! Front door (y=300) is completely excluded."""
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
            c["children"] = [{"kind": "CapState", "name": "SSLCap", "params": {"timer_step": 180}}]
            p["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_y": 1100.0,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0,
                        "Pyramid::TopHole": 180.0,
                        "WallKick::Climb": 60.0,
                        "TripleJumpWallKick::Climb": 60.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_y": 1100.0,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Npc::Talk": 0.0,
                        "WarpHole::Enter": 140.0,
                        "Pyramid::TopHole": 200.0,
                        "WallKick::Climb": 50.0,
                    },
                },
            ]
            kept.append(c)
        elif nm == "Course_SSL_Pyramid":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 61
            c["params"]["max_stars"] = 61
            c["params"]["min_y"] = 3500.0
            c["params"]["stage_bonus"] = 260
            c["children"] = []
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Npc::Talk"] = 0.0
    dw["Star::Collect"] = 0.0
    dw["Mission::ReachStar"] = 0.0
    json.dump(d, open(path, "w"), indent=2)


def make_c96_finisher_atlas(path):
    """L8A2 finisher from c=96 (S6 ALREADY SPAWNED at [803, 1229, 2337]!):
    Grab 4 of 5 coins at (-322..+318, 1774, 2794) -> 100c Star -> S6 Star -> L6A3!"""
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == "Course_SSL_Pyramid":
            c = copy.deepcopy(ch)
            p = c["params"]
            p["min_stars"] = 61
            p["max_stars"] = 63
            p["grid_log2"] = 7
            p["y_grid_log2"] = 7
            p["key_coins"] = True
            p["coin_step"] = 1
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["require_100c_first"] = True
            p["stage_bonus"] = 120
            c["children"] = [sub for sub in c.get("children", []) if sub.get("kind") != "RngLens"]
            p["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_coins": 99,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "Coin::Collect": 200.0,
                        "CoinFormation::Sweep": 200.0,
                        "Coins::ClusterTour": 140.0,
                        "Coins::Reach100": 150.0,
                        "Coins::Milestone": 90.0,
                        "Pole::Climb": 60.0,
                        "WallKick::Climb": 60.0,
                        "Platform::Ride": 40.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": 100,
                    "weights": {
                        "Star::Collect": 220.0,
                        "Mission::ReachStar": 0.0,
                    },
                },
                {
                    "has_100c": True,
                    "weights": {
                        "Star::Collect": 240.0,
                        "Mission::ReachStar": 0.0,
                        "Pole::Climb": 40.0,
                    },
                },
            ]
            kept.append(c)
    kept.append({
        "kind": "Stage",
        "name": "Basement_SSL_Done",
        "params": {
            "level": 6,
            "area": 3,
            "min_stars": 63,
            "max_stars": 63,
            "grid_log2": 9,
            "stage_bonus": 280,
        },
        "children": [],
    })
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Npc::Talk"] = 0.0
    json.dump(d, open(path, "w"), indent=2)


def main():
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    hdr56, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))

    # Extract c=53 node=7590 (f=107,007) from v057_c46_stage_a!
    pads_53 = extract_node_from_run(os.path.join(OUT_RUNS, "v057_c46_stage_a"), 7590)
    assert pads_53[:PRE_LEN] == pads56
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    for p in pads_53: g.step_game(p)
    print(f"Extracted node=7590: f={len(pads_53)} (dur={len(pads_53)-PRE_LEN}f) c={s.coins} pos={[round(v,1) for v in s.pos]}", flush=True)

    # STAGE B: Enter TOP HOLE ONLY (y>=3500 -> L8A2 [0, 5500, 256], 90s, 1T nice -n 10)!
    seed_b = os.path.join(OUT_TOOLS, "v057_c53_top_seed.m64")
    C.save_m64(seed_b, hdr56, pads_53)
    atlas_b = os.path.join(OUT_TOOLS, "atlas_v057_tophole_only.json")
    make_tophole_only_atlas(atlas_b)
    wb = os.path.join(OUT_RUNS, "v057_c53_top_b")
    shutil.rmtree(wb, ignore_errors=True)
    os.makedirs(wb, exist_ok=True)
    bb = os.path.join(wb, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_ROM"] = C.JP_ROM
    env["OBRRT_GROUNDS_FIX"] = "1"
    env["OBRRT_GEO"] = "1"
    env["OSS_TRIAL_FROM"] = str(len(pads_53))
    env["OSS_TRIAL_GOAL"] = "zone:8.2"

    cmd_b = ["nice", "-n", "10", ATLAS_BIN, atlas_b, "1.50", "1", "--mode", "explore", "--seed", seed_b, "--out", wb, "--export-m64", bb]
    print(f"\n=== Stage B: f={len(pads_53)} (c={s.coins}, OPEN TOP) -> TOP HOLE ONLY L8A2 (90s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    pb = subprocess.run(cmd_b, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=200)
    print(f"Stage B done rc={pb.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (pb.stdout or "").splitlines()[-12:]:
        print("  ", ln, flush=True)

    # Check if Stage B reached L8A2 with y>=3500!
    top_pads = None; f_a2 = None; c_a2 = 0
    if os.path.exists(bb):
        _, bpads = C.load_m64(bb)
        g = jp_gen.create_game(); s = C.FastState(g, C.JP)
        for f, p in enumerate(bpads):
            g.step_game(p)
            if f >= len(pads_53) and s.level == 8 and s.area == 2 and s.pos[1] >= 3500.0:
                f_a2 = f + 1; c_a2 = s.coins; pos_a2 = tuple(round(v, 1) for v in s.pos)
                top_pads = bpads[:f_a2]
                break
    print(f"Stage B TOP HOLE check: f_a2={f_a2} c={c_a2} pos={pos_a2 if f_a2 else None}", flush=True)
    if top_pads is None:
        return

    # STAGE C: Verbatim 7310M L8A2 Lockstep from Top Hole spawn to u_rel=2135 (all 5 secrets done, S6 spawned, c=96+!)
    g_us = us_gen.create_game(); su = C.FastState(g_us, C.US)
    u_a2 = None
    for f in range(71022 + 1450):
        g_us.step_game(us_pads[f])
        if f >= 71022 + 1340 and su.level == 8 and su.area == 2 and su.pos[1] >= 3500.0:
            u_a2 = f + 1; break
    g_jp = jp_gen.create_game(); sj = C.FastState(g_jp, C.JP)
    for p in top_pads: g_jp.step_game(p)
    sess = C.LockstepSession(g_us, u_a2, g_jp, us_pads, jp_pads_out=list(top_pads), prev_jp_btn=0, jp_gen=jp_gen)
    while sess.u_idx < 71022 + 2135:
        sess.step_once()
    pads_c96 = list(sess.jp_pads)
    print(f"Stage C Verbatim L8A2 Lockstep -> u_rel=2135: f={len(pads_c96)} L{sj.level}A{sj.area} c={sj.coins} st={sj.stars} pos={[round(v,1) for v in sj.pos]} act={hex(sj.action)}", flush=True)

    # STAGE D: 120s atlas_search from pads_c96 (c=96+, S6 SPAWNED!) -> 100c + S6 -> L6A3!
    seed_d = os.path.join(OUT_TOOLS, "v057_c96_top_seed.m64")
    C.save_m64(seed_d, hdr56, pads_c96)
    atlas_d = os.path.join(OUT_TOOLS, "atlas_v057_c96_fin.json")
    make_c96_finisher_atlas(atlas_d)
    wd = os.path.join(OUT_RUNS, "v057_c96_top_exp")
    shutil.rmtree(wd, ignore_errors=True)
    os.makedirs(wd, exist_ok=True)
    bd = os.path.join(wd, "best.m64")

    env_d = dict(env)
    env_d["OSS_TRIAL_FROM"] = str(len(pads_c96))
    env_d["OSS_TRIAL_GOAL"] = "stars:63@6.3"
    cmd_d = ["nice", "-n", "10", ATLAS_BIN, atlas_d, "2.00", "2", "--mode", "explore", "--seed", seed_d, "--out", wd, "--export-m64", bd]
    print(f"\n=== Stage D: f={len(pads_c96)} (c={sj.coins}, S6 SPAWNED!) -> 100c + S6 -> L6A3 (120s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    pd = subprocess.run(cmd_d, cwd=OBRRT_ROOT, env=env_d, capture_output=True, text=True, timeout=220)
    print(f"Stage D done rc={pd.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (pd.stdout or "").splitlines()[-12:]:
        print("  ", ln, flush=True)

    if os.path.exists(bd):
        p_fin, info = FD.verify_and_trim(bd, pads56, hdr56, jp_gen)
        print(f"\n*** STAGE D FRAME-0 VERIFY: ***\n{json.dumps(info, indent=2)}", flush=True)
        if p_fin is not None:
            out_path = os.path.join(OUT_RUNS, "v057_opt_ship.m64")
            C.save_m64(out_path, hdr56, p_fin)
            print(f"*** V057 SHIP SAVED: {out_path} ({info['total_frames']}f, dur={info['visit_frames']}f, delta={info['visit_delta']:+d}f, saved={info['saved_vs_opt1']}f vs opt1 / {info['saved_vs_chain']}f vs chain!) ***", flush=True)


if __name__ == "__main__":
    main()
