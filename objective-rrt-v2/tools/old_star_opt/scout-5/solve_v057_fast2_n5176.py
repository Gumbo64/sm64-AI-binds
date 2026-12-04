#!/usr/bin/env python3
"""Proven Stage-2A -> Stage-2B -> Verbatim L8A2 Splice from v057_2s_stage1 node=5176
(f=106,872, pt=4 ALL 4 PILLARS DONE — 730f earlier than node=6909, 2,061f earlier than v057_opt L8A2!):
  Stage 2A (120s, 1T nice -n 10): NO Course_SSL_Pyramid in atlas! Collect >=57c (or >=52c) fast!
  Stage 2B (60s,  1T nice -n 10): From earliest >=57c (else >=52c) cell -> OPEN TopHole L8A2 (y>=3500)!
  Stage 3: Direct verbatim 1,179f 7310M L8A2 splice (if >=57c) OR 735f L8A2 + 120s c96_finisher (if 52..56c)
    -> strict independent Frame-0 verify on baserom.jp.z64 + #211 20-trial probe
    -> runs/old_star_opt/scout-5/v057_fast2.m64 + v057_fast2_portfolio.json!
  (Leaves runs/old_star_opt/scout-5/v057_opt.m64 @ 110,111f completely intact!)
"""
import copy, json, math, os, shutil, subprocess, sys, time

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
from sm64_binds import SM64GameGenerator, GamePad


def base_env():
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_ROM"] = C.JP_ROM
    env["OBRRT_GROUNDS_FIX"] = "1"
    env["OBRRT_GEO"] = "1"
    return env


def make_2a_coins_only_atlas(path):
    """NO Course_SSL_Pyramid in atlas: pure fast coin collection to >=57c (while PyramidTop opens!)."""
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
            p["coin_step"] = 1
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["stage_bonus"] = 100
            c["children"] = [
                sub for sub in c.get("children", [])
                if sub["name"] in ("SSLCap", "SSLOasisEnemies", "SSLShellNear")
            ]
            p["directive_rules"] = [
                {
                    "has_100c": False, "max_coins": 56,
                    "weights": {
                        "Star::Collect": 0.0, "Mission::ReachStar": 0.0, "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0, "Pyramid::TopHole": 0.0, "PyramidPillar::Touch": 0.0,
                        "Coin::Collect": 130.0, "CoinFormation::Sweep": 110.0,
                        "Coins::ClusterTour": 100.0, "Coins::Reach100": 80.0,
                        "Enemy::Defeat": 110.0, "RedCoin::Next": 95.0,
                        "Shell::Drive": 65.0, "Shell::Ride": 45.0,
                    },
                },
                {
                    "has_100c": False, "min_coins": 57,
                    "weights": {
                        "Star::Collect": 0.0, "Mission::ReachStar": 0.0, "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0, "PyramidPillar::Touch": 0.0,
                        "Pyramid::TopHole": 200.0, "WallKick::Climb": 60.0,
                    },
                },
            ]
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Npc::Talk"] = 0.0; dw["Star::Collect"] = 0.0; dw["Mission::ReachStar"] = 0.0
    dw["WarpHole::Enter"] = 0.0; dw["PyramidPillar::Touch"] = 0.0
    json.dump(d, open(path, "w"), indent=2)


def make_2b_tophole_atlas(path):
    """Pure OPEN TopHole climb -> L8A2 (y>=3500)."""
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
            p["key_coins"] = False; p["key_supply_sig"] = False
            p["stage_bonus"] = 90
            c["children"] = []
            p["directive_rules"] = [
                {
                    "has_100c": False,
                    "weights": {
                        "Star::Collect": 0.0, "Mission::ReachStar": 0.0, "Npc::Talk": 0.0,
                        "WarpHole::Enter": 0.0, "PyramidPillar::Touch": 0.0,
                        "Pyramid::TopHole": 260.0, "WallKick::Climb": 80.0,
                        "TripleJumpWallKick::Climb": 80.0,
                    },
                }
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

    # Extract node=5176 from v057_2s_stage1 (f=106,872, pt=4, c=42!)
    pads_5176 = extract_node_from_run(os.path.join(OUT_RUNS, "v057_2s_stage1"), 5176)
    assert pads_5176[:PRE_LEN] == pads56
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads_5176: g.step_game(p)
    # Advance neutral frames until PyramidTop explosion cutscene finishes and has_top==False!
    cut_pads = []
    for _ in range(200):
        has_top = any(o["bhv"] == 0x7f8720 for o in C.scan_jp_objects(sj))
        if not has_top and not sj.busy():
            break
        p0 = GamePad(0, 0, 0); g.step_game(p0); cut_pads.append(p0)
    seed_2a_pads = pads_5176 + cut_pads
    snap_2a = C.dump_mutable(jp_gen, g)
    has_top_now = any(o["bhv"] == 0x7f8720 for o in C.scan_jp_objects(sj))
    print(f"OPEN-TOP SEED from node=5176: f={len(seed_2a_pads)} (dur={len(seed_2a_pads)-PRE_LEN}f) c={sj.coins} has_top={has_top_now} pos={[round(v,1) for v in sj.pos]}", flush=True)

    # ------------------------------------------------------------------
    # STAGE 2A: 120s Pure coin collection to >=57c (or >=52c) with OPEN TOP!
    # ------------------------------------------------------------------
    seed_2a_m64 = os.path.join(OUT_TOOLS, "v057_n5176_open_seed.m64")
    C.save_m64(seed_2a_m64, hdr56, seed_2a_pads)
    a2a = os.path.join(OUT_TOOLS, "atlas_v057_n5176_2a.json")
    make_2a_coins_only_atlas(a2a)
    w2a = os.path.join(OUT_RUNS, "v057_n5176_2a")
    shutil.rmtree(w2a, ignore_errors=True)
    os.makedirs(w2a, exist_ok=True)
    b2a = os.path.join(w2a, "best.m64")

    env = base_env()
    env["OSS_TRIAL_FROM"] = str(len(seed_2a_pads))
    cmd2a = ["nice", "-n", "10", ATLAS_BIN, a2a, "2.00", "1", "--mode", "explore", "--seed", seed_2a_m64, "--out", w2a, "--export-m64", b2a]
    print(f"\n=== STAGE 2A: f={len(seed_2a_pads)} (OPEN TOP, c={sj.coins}) -> >=57c (120s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    p2a = subprocess.run(cmd2a, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=240)
    print(f"Stage 2A rc={p2a.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (p2a.stdout or "").splitlines()[-10:]:
        print("  ", ln, flush=True)

    # Pick best high-coin cell (prefer >=57c earliest/closest to Pyramid, else >=54c, else >=52c closest to Pyramid!)
    c_cells = []
    max_c_k = 0
    with open(os.path.join(w2a, "cells.jsonl")) as f:
        for ln in f:
            d = json.loads(ln)
            if d["frames"] < len(seed_2a_pads): continue
            kv = {(a, b): v for a, b, v in d["key"]}
            ck = kv.get((5, 5), 0)
            if ck > max_c_k: max_c_k = ck
            if ck >= 52:
                c_cells.append((0 if ck >= 57 else 1, -ck, d["frames"], d["node"]))
    c_cells.sort()
    print(f"Stage 2A max_c_key={max_c_k}, c>=52 cells={len(c_cells)}", flush=True)
    if not c_cells:
        print("No c>=52 cells in Stage 2A!", flush=True)
        return

    # Evaluate top 40 candidates by (has_57, frame + dist_to_pyr/10)
    scored = []
    seen = set()
    for pr, nck, fr, nid in c_cells:
        if nid in seen: continue
        seen.add(nid)
        if len(seen) > 45: break
        pads_n = extract_node_from_run(w2a, nid)
        if pads_n[:len(seed_2a_pads)] != seed_2a_pads: continue
        C.restore_mutable(jp_gen, g, snap_2a); sj.refresh_base()
        for pad in pads_n[len(seed_2a_pads):]: g.step_game(pad)
        dist_p = math.hypot(sj.pos[0] + 2048.0, sj.pos[2] + 1024.0)
        scored.append((0 if sj.coins >= 57 else 1, len(pads_n) + int(dist_p / 12.0), -sj.coins, len(pads_n), nid, pads_n, [round(v, 0) for v in sj.pos]))
    scored.sort()
    print("Top 5 Stage 2A coin seeds:")
    for r in scored[:5]:
        print(f"  prio={r[0]} c={-r[2]} f={r[3]} (dur={r[3]-PRE_LEN}f) node={r[4]} pos={r[6]}", flush=True)

    best_s2a = scored[0]
    c_seed = -best_s2a[2]
    pads_2b_seed = best_s2a[5]

    # ------------------------------------------------------------------
    # STAGE 2B: 75s Climb into OPEN TopHole -> L8A2 [0, 5500, 256]!
    # ------------------------------------------------------------------
    seed_2b_m64 = os.path.join(OUT_TOOLS, "v057_n5176_2b_seed.m64")
    C.save_m64(seed_2b_m64, hdr56, pads_2b_seed)
    a2b = os.path.join(OUT_TOOLS, "atlas_v057_n5176_2b.json")
    make_2b_tophole_atlas(a2b)
    w2b = os.path.join(OUT_RUNS, "v057_n5176_2b")
    shutil.rmtree(w2b, ignore_errors=True)
    os.makedirs(w2b, exist_ok=True)
    b2b = os.path.join(w2b, "best.m64")

    env2 = base_env()
    env2["OSS_TRIAL_FROM"] = str(len(pads_2b_seed))
    env2["OSS_TRIAL_GOAL"] = "zone:8.2"
    cmd2b = ["nice", "-n", "10", ATLAS_BIN, a2b, "1.25", "1", "--mode", "explore", "--seed", seed_2b_m64, "--out", w2b, "--export-m64", b2b]
    print(f"\n=== STAGE 2B: f={len(pads_2b_seed)} (OPEN TOP, c={c_seed}) -> TopHole L8A2 (75s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    p2b = subprocess.run(cmd2b, cwd=OBRRT_ROOT, env=env2, capture_output=True, text=True, timeout=200)
    print(f"Stage 2B rc={p2b.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (p2b.stdout or "").splitlines()[-8:]:
        print("  ", ln, flush=True)

    # Scan Stage 2B L8A2 cells for TopHole (y >= 3500)!
    C.restore_mutable(jp_gen, g, snap_2a); sj.refresh_base()
    for pad in pads_2b_seed[len(seed_2a_pads):]: g.step_game(pad)
    snap_2b = C.dump_mutable(jp_gen, g)

    l8a2_2b = []
    with open(os.path.join(w2b, "cells.jsonl")) as f:
        for ln in f:
            d = json.loads(ln)
            if d["frames"] < len(pads_2b_seed): continue
            kv = {(a, b): v for a, b, v in d["key"]}
            if kv.get((0, 0)) == 2050:
                l8a2_2b.append((d["frames"], d["node"]))
    l8a2_2b.sort()
    print(f"Stage 2B L8A2 cells: {len(l8a2_2b)}", flush=True)

    top_hit = None
    for fr, nid in l8a2_2b[:50]:
        pads_n = extract_node_from_run(w2b, nid)
        if pads_n[:len(pads_2b_seed)] != pads_2b_seed: continue
        C.restore_mutable(jp_gen, g, snap_2b); sj.refresh_base()
        for idx, pad in enumerate(pads_n[len(pads_2b_seed):]):
            g.step_game(pad)
            if sj.level == 8 and sj.area == 2 and sj.pos[1] >= 3500.0:
                tf = len(pads_2b_seed) + idx + 1
                top_hit = (tf, sj.coins, nid, pads_n[:tf])
                break
        if top_hit is not None:
            break

    if top_hit is None:
        print("Stage 2B did not reach TopHole (y>=3500)!", flush=True)
        return

    tf, c_top, nid_top, top_pads = top_hit
    print(f"*** STAGE 2B TOP HOLE HIT!! f={tf} (dur={tf-PRE_LEN}f) c={c_top} node={nid_top} ***", flush=True)

    # ------------------------------------------------------------------
    # STAGE 3: Finish L8A2 verbatim (+1,179f if c>=57; else +735f + 120s c96_finisher)!
    # ------------------------------------------------------------------
    winner_path = None; winner_tag = None
    if c_top >= 57:
        cand = os.path.join(OUT_RUNS, "v057_n5176_spliced.m64")
        ok, info = S2.splice_l8a2_and_verify(hdr56, top_pads, us_gen, jp_gen, us_pads, pads56, v57, cand)
        print("Stage 3 Direct >=57c Splice:", ok, info, flush=True)
        if ok:
            winner_path = cand; winner_tag = f"n5176_open_57c_n{nid_top}"
    else:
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

        seed_d = os.path.join(OUT_TOOLS, "v057_n5176_c95_seed.m64")
        C.save_m64(seed_d, hdr56, pads_c95)
        atlas_d = os.path.join(OUT_TOOLS, "atlas_v057_c96_fin.json")
        TH.make_c96_finisher_atlas(atlas_d)
        wd = os.path.join(OUT_RUNS, "v057_n5176_fin")
        shutil.rmtree(wd, ignore_errors=True)
        os.makedirs(wd, exist_ok=True)
        bd = os.path.join(wd, "best.m64")

        env_d = base_env()
        env_d["OSS_TRIAL_FROM"] = str(len(pads_c95))
        env_d["OSS_TRIAL_GOAL"] = "stars:63@6.3"
        cmd_d = ["nice", "-n", "10", ATLAS_BIN, atlas_d, "2.00", "2", "--mode", "explore", "--seed", seed_d, "--out", wd, "--export-m64", bd]
        t1 = time.time()
        pd = subprocess.run(cmd_d, cwd=OBRRT_ROOT, env=env_d, capture_output=True, text=True, timeout=220)
        print(f"Stage 3 Finisher rc={pd.returncode} in {time.time()-t1:.1f}s", flush=True)
        for ln in (pd.stdout or "").splitlines()[-8:]:
            print("  ", ln, flush=True)
        if os.path.exists(bd):
            p_fin, info = FD.verify_and_trim(bd, pads56, hdr56, jp_gen)
            print("Stage 3 Finisher Verify:", info, flush=True)
            if p_fin is not None:
                cand = os.path.join(OUT_RUNS, "v057_n5176_spliced.m64")
                C.save_m64(cand, hdr56, p_fin)
                winner_path = cand; winner_tag = f"n5176_open_{c_top}c_n{nid_top}"

    if winner_path is None:
        print("Stage 3 failed to finish.", flush=True)
        return

    out_fast2 = os.path.join(OUT_RUNS, "v057_fast2.m64")
    shutil.copy2(winner_path, out_fast2)
    summary = standalone_verify_and_probe(out_fast2, pads56, jp_gen)
    summary["winner_tag"] = winner_tag
    summary["saved_vs_ship1_110111"] = 110111 - summary["total_frames"]
    port2 = os.path.join(OUT_RUNS, "v057_fast2_portfolio.json")
    json.dump(summary, open(port2, "w"), indent=2)
    print("\n================ FINAL VERIFIED V057 FAST2 ================", flush=True)
    print(json.dumps({k: v for k, v in summary.items() if k != "invariance_probe_211"}, indent=2), flush=True)
    print("INVARIANCE #211:", summary["invariance_probe_211"]["rng_only"], "RNG |", summary["invariance_probe_211"]["rng_plus_gt"], "RNG+GT", flush=True)


if __name__ == "__main__":
    main()
