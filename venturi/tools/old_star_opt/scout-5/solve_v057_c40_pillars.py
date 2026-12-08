#!/usr/bin/env python3
"""From seed_v057_c40.m64 (f=105,467, dur=1,262f, c=40, 700f Wing Cap STILL ACTIVE!):
  Touch all 4 Pillars (PyramidPillar::Touch + SSLPillars) + grab 12..17c -> OPEN Top Hole -> L8A2 [0,5500,256]
  -> verbatim 7310M L8A2 lockstep (direct 1,179f if c>=57; else 735f + 150s c96_finisher if c=52..56)
  -> Frame-0 verified runs/old_star_opt/scout-5/v057_fast2.m64 + v057_fast2_portfolio.json!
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


def make_c40_pillars_atlas(path):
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
            p["coin_step"] = 3
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["stage_bonus"] = 90
            c["children"] = [
                sub for sub in c.get("children", [])
                if sub["name"] in ("SSLCap", "SSLPillars", "SSLPillarNear", "SSLOasisEnemies")
            ]
            p["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_coins": 51,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0,
                        "Pyramid::TopHole": 0.0,
                        "PyramidPillar::Touch": 170.0,
                        "Tech::HyperFly": 85.0,
                        "Coin::Collect": 95.0,
                        "CoinFormation::Sweep": 80.0,
                        "Coins::ClusterTour": 75.0,
                        "Enemy::Defeat": 80.0,
                        "RedCoin::Next": 60.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": 52,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0,
                        "PyramidPillar::Touch": 190.0,
                        "Pyramid::TopHole": 220.0,
                        "Tech::HyperFly": 80.0,
                        "WallKick::Climb": 50.0,
                        "Coin::Collect": 45.0,
                    },
                },
            ]
            kept.append(c)
        elif nm == "Course_SSL_Pyramid":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 61
            c["params"]["max_stars"] = 61
            c["params"]["min_y"] = 3500.0
            c["params"]["stage_bonus"] = 280
            c["children"] = []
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

    seed_c40 = os.path.join(OUT_RUNS, "seed_v057_c40.m64")
    _, pads_c40 = C.load_m64(seed_c40)
    atlas_p = os.path.join(OUT_TOOLS, "atlas_v057_c40_pillars.json")
    make_c40_pillars_atlas(atlas_p)
    w = os.path.join(OUT_RUNS, "v057_c40_pillars_exp")
    shutil.rmtree(w, ignore_errors=True)
    os.makedirs(w, exist_ok=True)
    b = os.path.join(w, "best.m64")

    env = base_env()
    env["OSS_TRIAL_FROM"] = str(len(pads_c40))
    cmd = ["nice", "-n", "10", ATLAS_BIN, atlas_p, "3.00", "1", "--mode", "explore", "--seed", seed_c40, "--out", w, "--export-m64", b]
    print(f"=== Stage A: seed_v057_c40 (105,467f, c=40, 700f Wing Cap) -> 4 Pillars + >=52c -> TopHole (180s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    p = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=300)
    print(f"Stage A rc={p.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (p.stdout or "").splitlines()[-12:]:
        print("  ", ln, flush=True)

    # Scan cells.jsonl for: (1) L8A2 TopHole cells (key[0] == [0,0,2050]), (2) p_left==0 open-top cells!
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for pad in pads_c40: g.step_game(pad)
    snap40 = C.dump_mutable(jp_gen, g)

    l8a2_nodes = []
    open_top_nodes = []
    with open(os.path.join(w, "cells.jsonl")) as f:
        for ln in f:
            d = json.loads(ln)
            if d["frames"] < len(pads_c40): continue
            kv = {(a, b): v for a, b, v in d["key"]}
            if kv.get((0, 0)) == 2050:
                l8a2_nodes.append((d["frames"], d["node"]))
            # Check SSLPillars key (usually (7,0) or similar, or high coin key)
            c_k = kv.get((5, 5), 0)
            if c_k >= 52:
                open_top_nodes.append((d["frames"], -c_k, d["node"]))
    l8a2_nodes.sort()
    print(f"\nFound {len(l8a2_nodes)} L8A2 cells and {len(open_top_nodes)} c>=52 cells!", flush=True)

    top_hits = []
    for fr, nid in l8a2_nodes[:80]:
        pads_n = extract_node_from_run(w, nid)
        if pads_n[:len(pads_c40)] != pads_c40: continue
        C.restore_mutable(jp_gen, g, snap40); sj.refresh_base()
        for idx, pad in enumerate(pads_n[len(pads_c40):]):
            g.step_game(pad)
            if sj.level == 8 and sj.area == 2 and sj.pos[1] >= 3500.0:
                top_f = len(pads_c40) + idx + 1
                top_hits.append((0 if sj.coins >= 57 else (1 if sj.coins >= 52 else 2), top_f, -sj.coins, nid, pads_n[:top_f]))
                break
    top_hits.sort()
    print(f"TopHole (y>=3500) hits: {len(top_hits)}", flush=True)
    for prio, tf, nc, nid, _ in top_hits[:10]:
        print(f"  prio={prio} top_f={tf} (dur={tf-PRE_LEN}f) c={-nc} node={nid}", flush=True)

    # Check if we got a c>=52 TopHole hit!
    winner = None
    for prio, tf, nc, nid, top_pads in top_hits[:5]:
        c_a2 = -nc
        if c_a2 < 52:
            continue
        if c_a2 >= 57:
            out_cand = os.path.join(OUT_RUNS, f"v057_c40_p_n{nid}.m64")
            ok, info = S2.splice_l8a2_and_verify(hdr56, top_pads, us_gen, jp_gen, us_pads, pads56, v57, out_cand)
            print(f"Direct >=57c splice node={nid}: ok={ok} info={info}", flush=True)
            if ok:
                winner = (info["total_frames"], f"c40_pillars_57c_n{nid}", out_cand)
                break
        else:
            # 52..56c: verbatim 735f L8A2 lockstep -> 150s c96_finisher!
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
            print(f"L8A2 Lockstep -> u_rel=2135: f={len(pads_c95)} c={sj2.coins} st={sj2.stars} pos={[round(v,1) for v in sj2.pos]}", flush=True)

            seed_d = os.path.join(OUT_TOOLS, "v057_c40_p_c95_seed.m64")
            C.save_m64(seed_d, hdr56, pads_c95)
            atlas_d = os.path.join(OUT_TOOLS, "atlas_v057_c96_fin.json")
            TH.make_c96_finisher_atlas(atlas_d)
            wd = os.path.join(OUT_RUNS, "v057_c40_p_fin")
            shutil.rmtree(wd, ignore_errors=True)
            os.makedirs(wd, exist_ok=True)
            bd = os.path.join(wd, "best.m64")

            env_d = base_env()
            env_d["OSS_TRIAL_FROM"] = str(len(pads_c95))
            env_d["OSS_TRIAL_GOAL"] = "stars:63@6.3"
            cmd_d = ["nice", "-n", "10", ATLAS_BIN, atlas_d, "2.50", "2", "--mode", "explore", "--seed", seed_d, "--out", wd, "--export-m64", bd]
            t1 = time.time()
            pd = subprocess.run(cmd_d, cwd=OBRRT_ROOT, env=env_d, capture_output=True, text=True, timeout=260)
            print(f"Finisher rc={pd.returncode} in {time.time()-t1:.1f}s", flush=True)
            for ln in (pd.stdout or "").splitlines()[-8:]:
                print("  ", ln, flush=True)
            if os.path.exists(bd):
                p_fin, info = FD.verify_and_trim(bd, pads56, hdr56, jp_gen)
                print("Finisher Verify:", info, flush=True)
                if p_fin is not None:
                    out_cand = os.path.join(OUT_RUNS, f"v057_c40_p_n{nid}.m64")
                    C.save_m64(out_cand, hdr56, p_fin)
                    winner = (info["total_frames"], f"c40_pillars_{c_a2}c_n{nid}", out_cand)
                    break

    if winner is None:
        # Print pillar progress diagnostics across open_top_nodes
        max_p = 0; best_pt = None
        for fr, nc, nid in sorted(open_top_nodes)[:80]:
            pads_n = extract_node_from_run(w, nid)
            if pads_n[:len(pads_c40)] != pads_c40: continue
            C.restore_mutable(jp_gen, g, snap40); sj.refresh_base()
            for pad in pads_n[len(pads_c40):]: g.step_game(pad)
            has_top = any(o["bhv"] == 0x7f8720 for o in C.scan_jp_objects(sj))
            pt = 4 if not has_top else C.read_u32(sj.base, C.JP["gObjectPool"] + 59 * 0x260 + 0xF4)
            if pt > max_p or (pt == max_p and best_pt is None):
                max_p = pt; best_pt = (pt, not has_top, len(pads_n), sj.coins, nid, [round(v,1) for v in sj.pos])
        print(f"No TopHole c>=52 winner yet. Best pillar progress among c>=52: {best_pt}", flush=True)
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
