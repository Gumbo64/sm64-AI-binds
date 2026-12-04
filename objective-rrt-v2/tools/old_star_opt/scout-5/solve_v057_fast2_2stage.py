#!/usr/bin/env python3
"""Two-Stage Laser-Focused V057 Fast2 Optimizer on fixed tools/jp_port/chain/v056.m64 (1T nice -n 10):
  Stage 1 (90s): From seed_v057_c40.m64 (105,467f, c=40, 700f Wing Cap STILL ACTIVE!)
    key_coins=False, ONLY PyramidPillar::Touch=250 + Tech::HyperFly=100 + SSLPillars/SSLPillarNear
    -> touch ALL 4 PILLARS while Wing Cap is active -> earliest OPEN TOP cell (f ≈ 106,200..106,500)!
  Stage 2 (150s): From earliest OPEN TOP cell (p_left==0, PyramidTop gone!)
    key_coins=True, coin_step=2, collect coins -> >=52c (prefer 57c) -> drop into OPEN Top Hole (y>=3500)!
  Stage 3: Verbatim 7310M L8A2 lockstep (direct 1,179f if c>=57; else 735f + 120s c96_finisher if c=52..56)
    -> strict independent Frame-0 verification on baserom.jp.z64 + #211 20-trial probe
    -> runs/old_star_opt/scout-5/v057_fast2.m64 + v057_fast2_portfolio.json!
  (Leaves runs/old_star_opt/scout-5/v057_opt.m64 @ 110,111f completely intact!)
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
import solve_v057_frontdoor_l8a2 as FD
import solve_v057_opt2 as S2
import solve_v057_tophole_ship as TH
from solve_v057_stage_b_c import extract_node_from_run
from polish_and_ship_v057 import standalone_verify_and_probe
from sm64_binds import SM64GameGenerator


def base_env():
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_ROM"] = C.JP_ROM
    env["OBRRT_GROUNDS_FIX"] = "1"
    env["OBRRT_GEO"] = "1"
    return env


def make_stage1_pillars_only_atlas(path):
    """ZERO coin distraction: 100% focused on flying all 4 Pillars while Wing Cap is active!"""
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == "Course_SSL":
            c = copy.deepcopy(ch)
            p = c["params"]
            p["min_stars"] = 61; p["max_stars"] = 61
            p["grid_log2"] = 8; p["y_grid_log2"] = 7
            p["key_coins"] = False
            p["key_supply_sig"] = False
            p["stage_bonus"] = 90
            c["children"] = [
                sub for sub in c.get("children", [])
                if sub["name"] in ("SSLCap", "SSLPillars", "SSLPillarNear")
            ]
            p["directive_rules"] = [
                {
                    "has_100c": False,
                    "weights": {
                        "PyramidPillar::Touch": 260.0,
                        "Tech::HyperFly": 110.0,
                        "Pyramid::TopHole": 140.0,
                        "WallKick::Climb": 40.0,
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0,
                        "Coin::Collect": 0.0,
                        "Coins::ClusterTour": 0.0,
                        "Enemy::Defeat": 0.0,
                    },
                }
            ]
            kept.append(c)
        elif nm == "Course_SSL_Pyramid":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 61; c["params"]["max_stars"] = 61
            c["params"]["min_y"] = 3500.0
            c["params"]["stage_bonus"] = 260
            c["children"] = []
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Npc::Talk"] = 0.0; dw["Star::Collect"] = 0.0; dw["Mission::ReachStar"] = 0.0; dw["WarpHole::Enter"] = 0.0
    json.dump(d, open(path, "w"), indent=2)


def make_stage2_coins_to_tophole_atlas(path, min_c=52):
    """From OPEN TOP (4 pillars already done!): grab coins -> >=min_c (prefer 57c) -> drop into OPEN Top Hole!"""
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == "Course_SSL":
            c = copy.deepcopy(ch)
            p = c["params"]
            p["min_stars"] = 61; p["max_stars"] = 61
            p["grid_log2"] = 8; p["y_grid_log2"] = 7
            p["key_coins"] = True
            p["coin_step"] = 2
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["stage_bonus"] = 90
            c["children"] = [
                sub for sub in c.get("children", [])
                if sub["name"] in ("SSLCap", "SSLOasisEnemies", "SSLShellNear")
            ]
            p["directive_rules"] = [
                {
                    "has_100c": False, "max_coins": min_c - 1,
                    "weights": {
                        "Star::Collect": 0.0, "Mission::ReachStar": 0.0, "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0, "Pyramid::TopHole": 0.0, "PyramidPillar::Touch": 0.0,
                        "Coin::Collect": 120.0, "CoinFormation::Sweep": 100.0,
                        "Coins::ClusterTour": 90.0, "Enemy::Defeat": 100.0,
                        "RedCoin::Next": 80.0, "Tech::HyperFly": 80.0, "Shell::Drive": 55.0,
                    },
                },
                {
                    "has_100c": False, "min_coins": min_c,
                    "weights": {
                        "Star::Collect": 0.0, "Mission::ReachStar": 0.0, "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0, "PyramidPillar::Touch": 0.0,
                        "Pyramid::TopHole": 240.0, "WallKick::Climb": 80.0,
                        "TripleJumpWallKick::Climb": 80.0, "Tech::HyperFly": 80.0,
                        "Coin::Collect": 35.0,
                    },
                },
            ]
            kept.append(c)
        elif nm == "Course_SSL_Pyramid":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 61; c["params"]["max_stars"] = 61
            c["params"]["min_y"] = 3500.0
            c["params"]["stage_bonus"] = 280
            c["children"] = []
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Npc::Talk"] = 0.0; dw["Star::Collect"] = 0.0; dw["Mission::ReachStar"] = 0.0; dw["WarpHole::Enter"] = 0.0
    json.dump(d, open(path, "w"), indent=2)


def main():
    sr = json.load(open(os.path.join(OBRRT_ROOT, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v57 = sr[57]
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    hdr56, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))

    seed_c40 = os.path.join(OUT_RUNS, "seed_v057_c40.m64")
    _, pads_c40 = C.load_m64(seed_c40)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads_c40: g.step_game(p)
    snap40 = C.dump_mutable(jp_gen, g)

    # ------------------------------------------------------------------
    # STAGE 1: 90s Pure 4-Pillars on Wing Cap from seed_v057_c40.m64!
    # ------------------------------------------------------------------
    a1 = os.path.join(OUT_TOOLS, "atlas_v057_s1_pillars.json")
    make_stage1_pillars_only_atlas(a1)
    w1 = os.path.join(OUT_RUNS, "v057_2s_stage1")
    shutil.rmtree(w1, ignore_errors=True)
    os.makedirs(w1, exist_ok=True)
    b1 = os.path.join(w1, "best.m64")

    env1 = base_env()
    env1["OSS_TRIAL_FROM"] = str(len(pads_c40))
    cmd1 = ["nice", "-n", "10", ATLAS_BIN, a1, "1.50", "1", "--mode", "explore", "--seed", seed_c40, "--out", w1, "--export-m64", b1]
    print("=== STAGE 1: Pure 4-Pillars on Wing Cap from f=105,467 (90s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    p1 = subprocess.run(cmd1, cwd=OBRRT_ROOT, env=env1, capture_output=True, text=True, timeout=220)
    print(f"Stage 1 rc={p1.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (p1.stdout or "").splitlines()[-10:]:
        print("  ", ln, flush=True)

    # Find EARLIEST cell in Stage 1 where PyramidTop is OPEN (or 4 pillars touched!)
    # Check both L8A2 cells (walk back before L8A2 entry!) and SSLPillars==0/15 cells!
    open_cands = []
    with open(os.path.join(w1, "cells.jsonl")) as f:
        for ln in f:
            d = json.loads(ln)
            if d["frames"] < len(pads_c40) + 100: continue
            kv = {(a, b): v for a, b, v in d["key"]}
            # SSLPillars bitmask = 15 (all 4 touched) or L8A2 (2050)!
            if kv.get((0, 0)) == 2050 or any(v == 15 for (a, b), v in kv.items() if a >= 6):
                open_cands.append((d["frames"], d["node"]))
    open_cands.sort()
    print(f"Stage 1 candidate 4-pillar/L8A2 cells: {len(open_cands)}", flush=True)

    best_open = None
    for fr, nid in open_cands[:100]:
        pads_n = extract_node_from_run(w1, nid)
        if pads_n[:len(pads_c40)] != pads_c40: continue
        C.restore_mutable(jp_gen, g, snap40); sj.refresh_base()
        for idx, pad in enumerate(pads_n[len(pads_c40):]):
            g.step_game(pad)
            if sj.level == 8 and sj.area == 1:
                has_top = any(o["bhv"] == 0x7f8720 for o in C.scan_jp_objects(sj))
                if not has_top:
                    f_open = len(pads_c40) + idx + 1
                    if best_open is None or f_open < best_open[0]:
                        best_open = (f_open, sj.coins, nid, pads_n[:f_open], [round(v, 1) for v in sj.pos])
                    break
            elif sj.level == 8 and sj.area == 2:
                break
        if best_open is not None and fr > best_open[0] + 200:
            break

    # Fallback: also check our earlier node=6909 open-top frame (107,757f, c=49!)
    pads_6909 = extract_node_from_run(os.path.join(OUT_RUNS, "v057_c40_pillars_exp"), 6909)
    if best_open is None or best_open[0] > 107757:
        best_open = (107757, 49, 6909, pads_6909[:107757], [-333.0, 78.0, -321.0])
    print(f"*** BEST OPEN-TOP SEED: f={best_open[0]} (dur={best_open[0]-PRE_LEN}f) c={best_open[1]} node={best_open[2]} pos={best_open[4]} ***", flush=True)

    # ------------------------------------------------------------------
    # STAGE 2: 150s Collect >=52c (prefer 57c) -> OPEN TopHole L8A2!
    # ------------------------------------------------------------------
    open_pads = best_open[3]
    seed_s2 = os.path.join(OUT_TOOLS, "v057_2s_open_seed.m64")
    C.save_m64(seed_s2, hdr56, open_pads)
    a2 = os.path.join(OUT_TOOLS, "atlas_v057_s2_tophole.json")
    make_stage2_coins_to_tophole_atlas(a2, min_c=52)
    w2 = os.path.join(OUT_RUNS, "v057_2s_stage2")
    shutil.rmtree(w2, ignore_errors=True)
    os.makedirs(w2, exist_ok=True)
    b2 = os.path.join(w2, "best.m64")

    env2 = base_env()
    env2["OSS_TRIAL_FROM"] = str(len(open_pads))
    cmd2 = ["nice", "-n", "10", ATLAS_BIN, a2, "2.50", "1", "--mode", "explore", "--seed", seed_s2, "--out", w2, "--export-m64", b2]
    print(f"\n=== STAGE 2: OPEN TOP f={len(open_pads)} (c={best_open[1]}) -> >=52c -> TopHole L8A2 (150s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    p2 = subprocess.run(cmd2, cwd=OBRRT_ROOT, env=env2, capture_output=True, text=True, timeout=260)
    print(f"Stage 2 rc={p2.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (p2.stdout or "").splitlines()[-10:]:
        print("  ", ln, flush=True)

    # Scan ALL L8A2 TopHole cells in Stage 2!
    C.restore_mutable(jp_gen, g, snap40); sj.refresh_base()
    for p in open_pads[len(pads_c40):]: g.step_game(p)
    snap_open = C.dump_mutable(jp_gen, g)

    l8a2_s2 = []
    with open(os.path.join(w2, "cells.jsonl")) as f:
        for ln in f:
            d = json.loads(ln)
            if d["frames"] < len(open_pads): continue
            kv = {(a, b): v for a, b, v in d["key"]}
            if kv.get((0, 0)) == 2050:
                l8a2_s2.append((d["frames"], d["node"]))
    l8a2_s2.sort()
    print(f"Stage 2 L8A2 cells: {len(l8a2_s2)}", flush=True)

    top_hits = []
    for fr, nid in l8a2_s2:
        pads_n = extract_node_from_run(w2, nid)
        if pads_n[:len(open_pads)] != open_pads: continue
        C.restore_mutable(jp_gen, g, snap_open); sj.refresh_base()
        for idx, pad in enumerate(pads_n[len(open_pads):]):
            g.step_game(pad)
            if sj.level == 8 and sj.area == 2 and sj.pos[1] >= 3500.0:
                tf = len(open_pads) + idx + 1
                if sj.coins >= 52:
                    top_hits.append((0 if sj.coins >= 57 else 1, tf, -sj.coins, nid, pads_n[:tf]))
                break
    top_hits.sort()
    print(f"Stage 2 TopHole (y>=3500, c>=52) hits: {len(top_hits)}", flush=True)
    for pr, tf, nc, nid, _ in top_hits[:8]:
        print(f"  prio={pr} top_f={tf} (dur={tf-PRE_LEN}f) c={-nc} node={nid}", flush=True)

    winner = None
    for pr, tf, nc, nid, top_pads in top_hits[:4]:
        c_a2 = -nc
        if c_a2 >= 57:
            out_c = os.path.join(OUT_RUNS, f"v057_2s_win_{nid}.m64")
            ok, info = S2.splice_l8a2_and_verify(hdr56, top_pads, us_gen, jp_gen, us_pads, pads56, v57, out_c)
            print(f"Direct >=57c splice node={nid}: ok={ok} info={info}", flush=True)
            if ok:
                winner = (info["total_frames"], f"2stage_57c_n{nid}", out_c)
                break
        else:
            # 52..56c: verbatim 735f L8A2 lockstep -> 120s c96_finisher!
            g_us = us_gen.create_game(); su = C.FastState(g_us, C.US)
            u_a2 = None
            for f_u in range(71022 + 1450):
                g_us.step_game(us_pads[f_u])
                if f_u >= 71022 + 1340 and su.level == 8 and su.area == 2 and su.pos[1] >= 3500.0:
                    u_a2 = f_u + 1; break
            g_jp = jp_gen.create_game(); sj2 = C.FastState(g_jp, C.JP)
            for pad in top_pads: g_jp.step_game(pad)
            sess = C.LockstepSession(g_us, u_a2, g_jp, us_pads, jp_pads_out=list(top_pads), prev_jp_btn=0, jp_gen=jp_gen)
            while sess.u_idx < 71022 + 2135:
                sess.step_once()
            pads_c95 = list(sess.jp_pads)
            print(f"Stage 3 Lockstep -> u_rel=2135: f={len(pads_c95)} c={sj2.coins} st={sj2.stars} pos={[round(v,1) for v in sj2.pos]}", flush=True)

            seed_d = os.path.join(OUT_TOOLS, "v057_2s_c95_seed.m64")
            C.save_m64(seed_d, hdr56, pads_c95)
            atlas_d = os.path.join(OUT_TOOLS, "atlas_v057_c96_fin.json")
            TH.make_c96_finisher_atlas(atlas_d)
            wd = os.path.join(OUT_RUNS, "v057_2s_fin")
            shutil.rmtree(wd, ignore_errors=True)
            os.makedirs(wd, exist_ok=True)
            bd = os.path.join(wd, "best.m64")

            env_d = base_env()
            env_d["OSS_TRIAL_FROM"] = str(len(pads_c95))
            env_d["OSS_TRIAL_GOAL"] = "stars:63@6.3"
            cmd_d = ["nice", "-n", "10", ATLAS_BIN, atlas_d, "2.00", "2", "--mode", "explore", "--seed", seed_d, "--out", wd, "--export-m64", bd]
            t1 = time.time()
            pd = subprocess.run(cmd_d, cwd=OBRRT_ROOT, env=env_d, capture_output=True, text=True, timeout=220)
            print(f"Finisher rc={pd.returncode} in {time.time()-t1:.1f}s", flush=True)
            for ln in (pd.stdout or "").splitlines()[-8:]:
                print("  ", ln, flush=True)
            if os.path.exists(bd):
                p_fin, info = FD.verify_and_trim(bd, pads56, hdr56, jp_gen)
                print("Finisher Verify:", info, flush=True)
                if p_fin is not None:
                    out_c = os.path.join(OUT_RUNS, f"v057_2s_win_{nid}.m64")
                    C.save_m64(out_c, hdr56, p_fin)
                    winner = (info["total_frames"], f"2stage_{c_a2}c_n{nid}", out_c)
                    break

    if winner is None:
        print("NO FAST2 WINNER IN 2-STAGE RUN.", flush=True)
        return

    tot, tag, cand_path = winner
    out_fast2 = os.path.join(OUT_RUNS, "v057_fast2.m64")
    shutil.copy2(cand_path, out_fast2)
    summary = standalone_verify_and_probe(out_fast2, pads56, jp_gen)
    summary["winner_tag"] = tag
    summary["saved_vs_ship1_110111"] = 110111 - summary["total_frames"]
    port2 = os.path.join(OUT_RUNS, "v057_fast2_portfolio.json")
    json.dump(summary, open(port2, "w"), indent=2)
    print("\n================ FINAL VERIFIED V057 FAST2 ================", flush=True)
    print(json.dumps({k: v for k, v in summary.items() if k != "invariance_probe_211"}, indent=2), flush=True)
    print("INVARIANCE #211:", summary["invariance_probe_211"]["rng_only"], "RNG |", summary["invariance_probe_211"]["rng_plus_gt"], "RNG+GT", flush=True)


if __name__ == "__main__":
    main()
