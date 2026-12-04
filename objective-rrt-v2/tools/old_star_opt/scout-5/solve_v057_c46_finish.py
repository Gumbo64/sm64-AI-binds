#!/usr/bin/env python3
"""SHIP-FIRST V057 SSL:100c+S6 Complete Finisher from seed_v057_c46.m64 (f=105,695, dur=1,490f, c=46, OPEN TOP!):
  Stage A (90s, 1T nice -n 10, OSS_TRIAL_FROM=105695): c=46 -> >=52c (or >=57c!) in L8A1
  Stage B (75s, 1T nice -n 10, OSS_TRIAL_GOAL=zone:8.2): cut_c -> ALREADY-OPEN Pyramid TopHole -> L8A2 [0, 5500, 256]
  Stage C:
    - If entry_c >= 57: direct verbatim 1,179f 7310M L8A2 Lockstep -> 100c+S6 -> L6A3!
    - If 52 <= entry_c < 57: verbatim 767f 7310M L8A2 Lockstep to u=73157 (all 5 secrets done, S6 spawned, c=95..99!)
      -> Stage D (120s, 1T nice -n 10, OSS_TRIAL_GOAL=stars:63@6.3): grab 5-coin line (-322..+318, 1774, 2794) -> 100c + S6 -> L6A3!
  Final: Strict Frame-0 continuous JP WASM verification -> runs/old_star_opt/scout-5/v057_opt_ship.m64!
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

sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
sys.path.insert(0, OUT_TOOLS)
import jp_core as C
import solve_v057_opt2 as S
import solve_v057_p0_57c as P0
import solve_v057_frontdoor_l8a2 as FD
from solve_v057_stage_b_c import extract_node_from_run
from sm64_binds import SM64GameGenerator


def make_stage_a_c46_atlas(path):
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
                        "Enemy::Defeat": 160.0,
                        "Coin::Collect": 160.0,
                        "CoinFormation::Sweep": 140.0,
                        "Coins::ClusterTour": 120.0,
                        "Coins::Reach100": 100.0,
                        "Coins::Milestone": 75.0,
                        "RedCoin::Next": 120.0,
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
    sr = json.load(open(os.path.join(OBRRT_ROOT, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v57 = sr[57]
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    hdr56, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))
    seed_a = os.path.join(OUT_RUNS, "seed_v057_c46.m64")
    _, s_pads = C.load_m64(seed_a)
    assert s_pads[:PRE_LEN] == pads56
    n_seed = len(s_pads)

    # STAGE A: 105s explore from f=105,695 (c=46) with OSS_TRIAL_FROM=105695!
    atlas_a = os.path.join(OUT_TOOLS, "atlas_v057_c46_a.json")
    make_stage_a_c46_atlas(atlas_a)
    wa = os.path.join(OUT_RUNS, "v057_c46_stage_a")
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
    env["OSS_TRIAL_FROM"] = str(n_seed)

    cmd_a = ["nice", "-n", "10", ATLAS_BIN, atlas_a, "1.75", "1", "--mode", "explore", "--seed", seed_a, "--out", wa, "--export-m64", ba]
    print(f"=== Stage A: f={n_seed} (c=46, OPEN TOP) -> >=52c/57c (105s, 1T nice -n 10, FROM={n_seed}) ===", flush=True)
    t0 = time.time()
    pa = subprocess.run(cmd_a, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=200)
    print(f"Stage A done rc={pa.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (pa.stdout or "").splitlines()[-10:]:
        print("  ", ln, flush=True)

    # Pick earliest >=57c cell, else earliest >=52c cell from cells.jsonl!
    c57 = []; c52 = []; c_all = []
    for ln in open(os.path.join(wa, "cells.jsonl")):
        r = json.loads(ln)
        if r["frames"] < n_seed: continue
        c = max((v for o, fi, v in r["key"] if o == 5 and fi == 5), default=0)
        c_all.append((c, -r["frames"], r["node"], r["id"]))
        if c >= 57: c57.append((r["frames"], c, r["node"], r["id"]))
        if c >= 52: c52.append((r["frames"], c, r["node"], r["id"]))
    c_all.sort(reverse=True)
    print(f"Stage A top cells: {c_all[:6]}", flush=True)
    if c57:
        c57.sort(); f_pick, c_pick, node_pick, cid_pick = c57[0]
    elif c52:
        c52.sort(); f_pick, c_pick, node_pick, cid_pick = c52[0]
    else:
        print("Stage A did not reach >=52c!", flush=True); return

    pads_a = extract_node_from_run(wa, node_pick)
    assert pads_a[:PRE_LEN] == pads56
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    for p in pads_a: g.step_game(p)
    print(f"EXTRACTED Stage A cell={cid_pick} node={node_pick} f={len(pads_a)} c={s.coins} pos={tuple(round(v) for v in s.pos)}", flush=True)

    # STAGE B: Enter ALREADY-OPEN TopHole -> L8A2 [0, 5500, 256] (75s, 1T nice -n 10)!
    seed_b = os.path.join(OUT_TOOLS, "v057_c46_b_seed.m64")
    C.save_m64(seed_b, hdr56, pads_a)
    atlas_b = os.path.join(OUT_TOOLS, "atlas_v057_c46_b.json")
    P0.make_stage_b_atlas(atlas_b)
    wb = os.path.join(OUT_RUNS, "v057_c46_stage_b")
    shutil.rmtree(wb, ignore_errors=True)
    os.makedirs(wb, exist_ok=True)
    bb = os.path.join(wb, "best.m64")

    env_b = dict(env)
    env_b["OSS_TRIAL_FROM"] = str(len(pads_a))
    env_b["OSS_TRIAL_GOAL"] = "zone:8.2"
    cmd_b = ["nice", "-n", "10", ATLAS_BIN, atlas_b, "1.25", "2", "--mode", "explore", "--seed", seed_b, "--out", wb, "--export-m64", bb]
    print(f"\n=== Stage B: f={len(pads_a)} (c={s.coins}, OPEN TOP) -> TopHole L8A2 (75s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    pb = subprocess.run(cmd_b, cwd=OBRRT_ROOT, env=env_b, capture_output=True, text=True, timeout=180)
    print(f"Stage B done rc={pb.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (pb.stdout or "").splitlines()[-10:]:
        print("  ", ln, flush=True)
    if not os.path.exists(bb):
        print("Stage B: no best.m64!", flush=True); return
    _, bpads = C.load_m64(bb)

    # Check exact L8A2 entry frame & coins!
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    f_a2 = None
    for f, p in enumerate(bpads):
        g.step_game(p)
        if f >= len(pads_a) and s.level == 8 and s.area == 2 and f_a2 is None:
            f_a2 = f + 1; c_a2 = s.coins; pos_a2 = tuple(round(v, 1) for v in s.pos)
            break
    print(f"Stage B L8A2 entry: f_a2={f_a2} c={c_a2} pos={pos_a2}", flush=True)
    if f_a2 is None: return

    out_path = os.path.join(OUT_RUNS, "v057_opt_ship.m64")
    if c_a2 >= 57:
        ok, info = S.splice_l8a2_and_verify(hdr56, bpads, us_gen, jp_gen, us_pads, pads56, v57, out_path)
        print(f"\n*** DIRECT VERBATIM L8A2 SPLICE + FRAME-0 VERIFY: ***\n{json.dumps(info, indent=2)}", flush=True)
        return

    # c_a2 in 52..56: Splice verbatim 7310M L8A2 Lockstep up to u=71022+2135 (all 5 secrets done, S6 spawned, c=95..99!)
    # First find exact US L8A2 entry frame matching JP L8A2 top-hole spawn!
    g_us = us_gen.create_game(); su = C.FastState(g_us, C.US)
    u_a2 = None
    for f in range(71022 + 1450):
        g_us.step_game(us_pads[f])
        if f >= 71022 + 1340 and su.level == 8 and su.area == 2 and u_a2 is None:
            u_a2 = f + 1
            break
    g_jp = jp_gen.create_game(); sj = C.FastState(g_jp, C.JP)
    for p in bpads[:f_a2]: g_jp.step_game(p)
    sess = C.LockstepSession(g_us, u_a2, g_jp, us_pads, jp_pads_out=list(bpads[:f_a2]), prev_jp_btn=0, jp_gen=jp_gen)
    while sess.u_idx < 71022 + 2135:
        sess.step_once()
    pads_c95 = list(sess.jp_pads)
    print(f"Verbatim L8A2 Lockstep to u_rel=2135: f={len(pads_c95)} L{sj.level}A{sj.area} c={sj.coins} st={sj.stars} pos={[round(v,1) for v in sj.pos]} act={hex(sj.action)}", flush=True)

    # STAGE D: 120s atlas_search from pads_c95 (c=95..99, S6 ALREADY SPAWNED at [803,1229,2337]!) -> 100c + S6 -> L6A3!
    seed_d = os.path.join(OUT_TOOLS, "v057_c95_l8a2_seed.m64")
    C.save_m64(seed_d, hdr56, pads_c95)
    atlas_d = os.path.join(OUT_TOOLS, "atlas_v057_c95_l8a2.json")
    FD.make_l8a2_atlas(atlas_d)
    wd = os.path.join(OUT_RUNS, "v057_c95_l8a2_exp")
    shutil.rmtree(wd, ignore_errors=True)
    os.makedirs(wd, exist_ok=True)
    bd = os.path.join(wd, "best.m64")

    env_d = dict(env)
    env_d["OSS_TRIAL_FROM"] = str(len(pads_c95))
    env_d["OSS_TRIAL_GOAL"] = "stars:63@6.3"
    cmd_d = ["nice", "-n", "10", ATLAS_BIN, atlas_d, "2.00", "3", "--mode", "explore", "--seed", seed_d, "--out", wd, "--export-m64", bd]
    print(f"\n=== Stage D: f={len(pads_c95)} (c={sj.coins}, S6 SPAWNED!) -> 100c + S6 -> L6A3 (120s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    pd = subprocess.run(cmd_d, cwd=OBRRT_ROOT, env=env_d, capture_output=True, text=True, timeout=220)
    print(f"Stage D done rc={pd.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (pd.stdout or "").splitlines()[-12:]:
        print("  ", ln, flush=True)
    if os.path.exists(bd):
        p_fin, info = FD.verify_and_trim(bd, pads56, hdr56, jp_gen)
        print(f"\n*** STAGE D FRAME-0 VERIFY: ***\n{json.dumps(info, indent=2)}", flush=True)
        if p_fin is not None:
            C.save_m64(out_path, hdr56, p_fin)
            print(f"*** V057 SHIP SAVED: {out_path} ({info['total_frames']}f, dur={info['visit_frames']}f, delta={info['visit_delta']:+d}f, saved={info['saved_vs_opt1']}f vs opt1!) ***", flush=True)


if __name__ == "__main__":
    main()
