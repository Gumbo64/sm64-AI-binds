#!/usr/bin/env python3
"""Round-2 Polish #310 Step 2: Build runs/old_star_opt/scout-5/v057_fast2.m64
directly on fixed tools/jp_port/chain/v056.m64 (0xcc37, ZERO Basement reorder!)
using our 2-frame ZERO-PILLAR standing Pyramid Top Clip (S2.try_pyramid_top_clip)
+ verbatim 7310M L8A2 Lockstep!

  Shot 1 (180s, 1T nice -n 10):
    From seed_v057_c40.m64 (105,467f, c=40, 700f Wing Cap, 2x 5c Pokey Blue Coins alive!)
    -> reach SSLPyramidTopPlateau (-1951, 1280, -902) with c>=52 (prefer c>=57!)
    -> S2.try_pyramid_top_clip -> L8A2 [0,5500,256]
    -> verbatim 1,179f L8A2 (if c>=57) OR 735f L8A2 + 120s c96_finisher (if c=52..56)!

  Shot 2 (if Shot 1 > 108,200f or misses; 90s, 1T nice -n 10):
    From node=7915 (f=107,212, c=53, pos=[-333,270,-2061], ALREADY AT PYRAMID!)
    -> climb onto SSLPyramidTopPlateau (-1951, 1280, -902) (NO coins needed, NO pillars needed!)
    -> S2.try_pyramid_top_clip -> L8A2 [0,5500,256]
    -> 735f verbatim L8A2 (c=96+, S6 SPAWNED!) -> 120s c96_finisher -> 63* L6A3!

  Final: Strict independent Frame-0 verification on baserom.jp.z64 + #211 20-trial probe
    -> runs/old_star_opt/scout-5/v057_fast2.m64 + v057_fast2_portfolio.json
    (keeps runs/old_star_opt/scout-5/v057_opt.m64 completely untouched!).
"""
import copy, ctypes, json, math, os, random, shutil, struct, subprocess, sys, time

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
CUR_SHIP_TOTAL = 110111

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


def make_plateau_clip_atlas(path, min_coins_climb=52, coin_step=1, need_coins=True):
    """Atlas guiding Mario onto Pyramid Top plateau (-1951, 1280, -902) WITHOUT Front Door!"""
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
            p["key_coins"] = need_coins
            p["coin_step"] = coin_step
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["stage_bonus"] = 90
            c["children"] = [
                sub for sub in c.get("children", [])
                if sub["name"] in ("SSLCap", "SSLOasisEnemies", "SSLShellNear")
            ]
            # High-bonus Lens right on Pyramid Top plateau (-1951, 1280, -902)
            lens_params = {
                "center": [-1951.0, 1280.0, -902.0],
                "radius": 380.0,
                "grid_log2": 6,
                "speed_step": 16,
                "yaw_bins": 8,
            }
            if need_coins:
                lens_params["min_coins"] = min_coins_climb
            c["children"].append({
                "kind": "Lens",
                "name": "SSLPyramidTopPlateau",
                "params": lens_params,
            })
            if need_coins:
                p["directive_rules"] = [
                    {
                        "has_100c": False,
                        "max_coins": min_coins_climb - 1,
                        "weights": {
                            "Star::Collect": 0.0,
                            "Mission::ReachStar": 0.0,
                            "Mission::ReachRedCoinStar": 0.0,
                            "Npc::Talk": 0.0,
                            "PyramidPillar::Touch": 0.0,
                            "Pyramid::TopHole": 0.0,
                            "WarpHole::Enter": 0.0,
                            "Tech::HyperFly": 95.0,
                            "Shell::Drive": 50.0,
                            "Coins::ClusterTour": 80.0,
                            "Coins::Reach100": 65.0,
                            "Coins::Milestone": 45.0,
                            "Coin::Collect": 100.0,
                            "CoinFormation::Sweep": 85.0,
                            "Enemy::Defeat": 80.0,
                            "RedCoin::Next": 60.0,
                        },
                    },
                    {
                        "has_100c": False,
                        "min_coins": min_coins_climb,
                        "weights": {
                            "Star::Collect": 0.0,
                            "Mission::ReachStar": 0.0,
                            "Mission::ReachRedCoinStar": 0.0,
                            "Npc::Talk": 0.0,
                            "PyramidPillar::Touch": 0.0,
                            "WarpHole::Enter": 0.0,
                            "Pyramid::TopHole": 200.0,
                            "Tech::HyperFly": 90.0,
                            "WallKick::Climb": 70.0,
                            "TripleJumpWallKick::Climb": 70.0,
                            "Coin::Collect": 30.0,
                        },
                    },
                ]
            else:
                p["directive_rules"] = [
                    {
                        "has_100c": False,
                        "weights": {
                            "Star::Collect": 0.0,
                            "Mission::ReachStar": 0.0,
                            "Mission::ReachRedCoinStar": 0.0,
                            "Npc::Talk": 0.0,
                            "PyramidPillar::Touch": 0.0,
                            "WarpHole::Enter": 0.0,
                            "Pyramid::TopHole": 220.0,
                            "WallKick::Climb": 90.0,
                            "TripleJumpWallKick::Climb": 90.0,
                            "Coin::Collect": 25.0,
                        },
                    }
                ]
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Npc::Talk"] = 0.0
    dw["Star::Collect"] = 0.0
    dw["Mission::ReachStar"] = 0.0
    dw["PyramidPillar::Touch"] = 0.0
    dw["WarpHole::Enter"] = 0.0
    json.dump(d, open(path, "w"), indent=2)


def finish_from_tophole_pads(tag, top_pads, c_a2, hdr56, pads56, us_gen, jp_gen, us_pads, v57):
    """Given pads entering L8A2 TopHole [0, 5500, 256] with c_a2 >= 52:
    - If c_a2 >= 57: direct verbatim 1,179f 7310M L8A2 splice!
    - If 52 <= c_a2 <= 56: verbatim 735f L8A2 lockstep (c=95..99, S6 spawned!) + 120s c96_finisher!
    """
    if c_a2 >= 57:
        out_p = os.path.join(OUT_RUNS, f"v057_fast2_{tag}.m64")
        ok, info = S2.splice_l8a2_and_verify(hdr56, top_pads, us_gen, jp_gen, us_pads, pads56, v57, out_p)
        print(f"  [{tag}] Direct >=57c L8A2 splice: ok={ok} info={info}", flush=True)
        return (out_p, info) if ok else (None, None)

    # 52..56c path: verbatim L8A2 lockstep to u_rel=2135 (all 5 secrets done, S6 SPAWNED at [803,1229,2337]!)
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
    print(f"  [{tag}] L8A2 Lockstep -> u_rel=2135: f={len(pads_c96)} L{sj.level}A{sj.area} c={sj.coins} st={sj.stars} pos={[round(v,1) for v in sj.pos]}", flush=True)

    seed_d = os.path.join(OUT_TOOLS, f"v057_fast2_{tag}_c96.m64")
    C.save_m64(seed_d, hdr56, pads_c96)
    atlas_d = os.path.join(OUT_TOOLS, "atlas_v057_c96_fin.json")
    TH.make_c96_finisher_atlas(atlas_d)
    wd = os.path.join(OUT_RUNS, f"v057_fast2_{tag}_fin")
    shutil.rmtree(wd, ignore_errors=True)
    os.makedirs(wd, exist_ok=True)
    bd = os.path.join(wd, "best.m64")

    env_d = base_env()
    env_d["OSS_TRIAL_FROM"] = str(len(pads_c96))
    env_d["OSS_TRIAL_GOAL"] = "stars:63@6.3"
    cmd_d = ["nice", "-n", "10", ATLAS_BIN, atlas_d, "2.00", "2", "--mode", "explore", "--seed", seed_d, "--out", wd, "--export-m64", bd]
    t0 = time.time()
    pd = subprocess.run(cmd_d, cwd=OBRRT_ROOT, env=env_d, capture_output=True, text=True, timeout=220)
    print(f"  [{tag}] c96_finisher rc={pd.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (pd.stdout or "").splitlines()[-8:]:
        print("    ", ln, flush=True)
    if os.path.exists(bd):
        p_fin, info = FD.verify_and_trim(bd, pads56, hdr56, jp_gen)
        print(f"  [{tag}] Frame-0 Verify:", info, flush=True)
        if p_fin is not None:
            out_p = os.path.join(OUT_RUNS, f"v057_fast2_{tag}.m64")
            C.save_m64(out_p, hdr56, p_fin)
            return out_p, info
    return None, None


def scan_and_clip_plateau(tag, run_dir, seed_pads, min_coins_ok, hdr56, pads56, us_gen, jp_gen, us_pads, v57):
    """Scan run_dir/cells.jsonl for cells on/near Pyramid Top plateau (-1951, 1280, -902)
    with c >= min_coins_ok, attempt 2-frame S2.try_pyramid_top_clip, and finish L8A2!"""
    cj = os.path.join(run_dir, "cells.jsonl")
    if not os.path.exists(cj):
        return None, None

    # First snapshot right at len(seed_pads) so replaying candidate nodes is 100x faster!
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in seed_pads: g.step_game(p)
    snap_seed = C.dump_mutable(jp_gen, g)

    # Collect candidate nodes: prefer SSLPyramidTopPlateau lens cells or high-coin cells!
    # Check key structure: Lens cells have an extra tuple beyond base Course_SSL
    cand_nodes = []
    with open(cj) as f:
        for ln in f:
            d = json.loads(ln)
            if d["frames"] < len(seed_pads):
                continue
            kv = {(a, b): v for a, b, v in d["key"]}
            c_k = kv.get((5, 5), 0)
            # Check if lens id present (first element >= 6 or > 7 tuples) or c_k >= min_coins_ok
            has_lens = any(a >= 6 for a, b, v in d["key"])
            if has_lens or c_k >= min_coins_ok or min_coins_ok == 0:
                cand_nodes.append((0 if has_lens else 1, -c_k, d["frames"], d["node"]))
    cand_nodes.sort()
    print(f"  [{tag}] Scanning {len(cand_nodes)} candidate cells for Pyramid Top plateau (-1951, 1280, -902)...", flush=True)

    plateau_hits = []
    seen_nodes = set()
    # Check up to 300 top-ranked nodes (deduplicated) for proximity to (-1951, 1280, -902)
    for prio, nck, fr, nid in cand_nodes:
        if nid in seen_nodes: continue
        seen_nodes.add(nid)
        if len(seen_nodes) > 350 and plateau_hits:
            break
        if len(seen_nodes) > 600:
            break
        pads_n = extract_node_from_run(run_dir, nid)
        if pads_n[:len(seed_pads)] != seed_pads:
            continue
        C.restore_mutable(jp_gen, g, snap_seed); sj.refresh_base()
        for p in pads_n[len(seed_pads):]:
            g.step_game(p)
        pos = sj.pos
        dist = math.hypot(pos[0] + 1951.1, pos[2] + 902.5)
        if sj.level == 8 and sj.area == 1 and sj.coins >= max(52, min_coins_ok) and pos[1] >= 1150.0 and dist < 550.0:
            plateau_hits.append((0 if sj.coins >= 57 else 1, len(pads_n), dist, -sj.coins, nid, pads_n, [round(x, 1) for x in pos]))
            if len(plateau_hits) <= 8:
                print(f"    PLATEAU HIT! node={nid} f={len(pads_n)} c={sj.coins} dist={dist:.0f} pos={[round(x,1) for x in pos]}", flush=True)

    if not plateau_hits:
        # Print closest high-y cell for diagnostics
        best_y = None
        for prio, nck, fr, nid in cand_nodes[:120]:
            pads_n = extract_node_from_run(run_dir, nid)
            if pads_n[:len(seed_pads)] != seed_pads: continue
            C.restore_mutable(jp_gen, g, snap_seed); sj.refresh_base()
            for p in pads_n[len(seed_pads):]: g.step_game(p)
            if sj.coins >= 52:
                d = ((sj.pos[0]+1951)**2 + (sj.pos[1]-1280)**2 + (sj.pos[2]+902)**2)**0.5
                if best_y is None or d < best_y[0]:
                    best_y = (d, len(pads_n), sj.coins, nid, [round(x,1) for x in sj.pos])
        print(f"  [{tag}] No plateau hit; closest c>=52 node: {best_y}", flush=True)
        return None, None

    plateau_hits.sort()
    print(f"  [{tag}] Trying 2-frame S2.try_pyramid_top_clip on top {min(12, len(plateau_hits))} plateau hits...", flush=True)
    for _, fr, dist, nc, nid, pads_n, pos in plateau_hits[:12]:
        C.restore_mutable(jp_gen, g, snap_seed); sj.refresh_base()
        for p in pads_n[len(seed_pads):]: g.step_game(p)
        clip_pads = S2.try_pyramid_top_clip(jp_gen, g, sj)
        if clip_pads is not None:
            full_top = pads_n + clip_pads
            print(f"  *** [{tag}] TOP CLIP SUCCEEDED! node={nid} top_f={len(full_top)} (dur={len(full_top)-PRE_LEN}f) c={sj.coins} L{sj.level}A{sj.area} pos={[round(x,1) for x in sj.pos]} ***", flush=True)
            out_p, info = finish_from_tophole_pads(f"{tag}_n{nid}", full_top, sj.coins, hdr56, pads56, us_gen, jp_gen, us_pads, v57)
            if out_p is not None:
                return out_p, info
    return None, None


def main():
    sr = json.load(open(os.path.join(OBRRT_ROOT, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v57 = sr[57]
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    hdr56, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))

    winners = []

    # ------------------------------------------------------------------
    # SHOT 1: 180s from seed_v057_c40.m64 (105,467f, c=40, 700f Wing Cap!)
    # ------------------------------------------------------------------
    print("\n================ SHOT 1: seed_v057_c40.m64 (105,467f, c=40, Wing Cap) -> Plateau Clip ================", flush=True)
    seed_c40_path = os.path.join(OUT_RUNS, "seed_v057_c40.m64")
    _, pads_c40 = C.load_m64(seed_c40_path)
    atlas1 = os.path.join(OUT_TOOLS, "atlas_v057_c40_clip.json")
    make_plateau_clip_atlas(atlas1, min_coins_climb=52, coin_step=1, need_coins=True)
    w1 = os.path.join(OUT_RUNS, "v057_c40_clip_exp")
    shutil.rmtree(w1, ignore_errors=True)
    os.makedirs(w1, exist_ok=True)
    b1 = os.path.join(w1, "best.m64")

    env1 = base_env()
    env1["OSS_TRIAL_FROM"] = str(len(pads_c40))
    cmd1 = ["nice", "-n", "10", ATLAS_BIN, atlas1, "3.00", "1", "--mode", "explore", "--seed", seed_c40_path, "--out", w1, "--export-m64", b1]
    t0 = time.time()
    p1 = subprocess.run(cmd1, cwd=OBRRT_ROOT, env=env1, capture_output=True, text=True, timeout=300)
    print(f"[Shot 1 Explore] rc={p1.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (p1.stdout or "").splitlines()[-10:]:
        print("  ", ln, flush=True)

    p_w1, i_w1 = scan_and_clip_plateau("c40", w1, pads_c40, 52, hdr56, pads56, us_gen, jp_gen, us_pads, v57)
    if p_w1 and i_w1:
        winners.append((i_w1["total_frames"], "shot1_c40_clip", p_w1, i_w1))

    # ------------------------------------------------------------------
    # SHOT 2 (if no winner <= 108,000f): 90s from node=7915 (f=107,212, c=53, at Pyramid!)
    # ------------------------------------------------------------------
    if not winners or min(w[0] for w in winners) > 108000:
        print("\n================ SHOT 2: node=7915 (107,212f, c=53 @ Pyramid) -> Plateau Clip ================", flush=True)
        pads_7915 = extract_node_from_run(os.path.join(OUT_RUNS, "v057_c46_stage_a"), 7915)
        seed_7915 = os.path.join(OUT_TOOLS, "v057_n7915_clip_seed.m64")
        C.save_m64(seed_7915, hdr56, pads_7915)
        atlas2 = os.path.join(OUT_TOOLS, "atlas_v057_n7915_clip.json")
        make_plateau_clip_atlas(atlas2, min_coins_climb=52, coin_step=1, need_coins=False)
        w2 = os.path.join(OUT_RUNS, "v057_n7915_clip_exp")
        shutil.rmtree(w2, ignore_errors=True)
        os.makedirs(w2, exist_ok=True)
        b2 = os.path.join(w2, "best.m64")

        env2 = base_env()
        env2["OSS_TRIAL_FROM"] = str(len(pads_7915))
        cmd2 = ["nice", "-n", "10", ATLAS_BIN, atlas2, "1.50", "1", "--mode", "explore", "--seed", seed_7915, "--out", w2, "--export-m64", b2]
        t0 = time.time()
        p2 = subprocess.run(cmd2, cwd=OBRRT_ROOT, env=env2, capture_output=True, text=True, timeout=220)
        print(f"[Shot 2 Explore] rc={p2.returncode} in {time.time()-t0:.1f}s", flush=True)
        for ln in (p2.stdout or "").splitlines()[-10:]:
            print("  ", ln, flush=True)

        p_w2, i_w2 = scan_and_clip_plateau("n7915", w2, pads_7915, 0, hdr56, pads56, us_gen, jp_gen, us_pads, v57)
        if p_w2 and i_w2:
            winners.append((i_w2["total_frames"], "shot2_n7915_clip", p_w2, i_w2))

    if not winners:
        print("\nNO FAST2 WINNER FOUND YET (v057_opt.m64 @ 110,111f remains intact!).", flush=True)
        return

    winners.sort()
    best_tot, best_tag, best_path, _ = winners[0]
    out_fast2 = os.path.join(OUT_RUNS, "v057_fast2.m64")
    shutil.copy2(best_path, out_fast2)

    summary = standalone_verify_and_probe(out_fast2, pads56, jp_gen)
    summary["winner_tag"] = best_tag
    summary["saved_vs_ship1_110111"] = CUR_SHIP_TOTAL - summary["total_frames"]
    port2 = os.path.join(OUT_RUNS, "v057_fast2_portfolio.json")
    json.dump(summary, open(port2, "w"), indent=2)
    print("\n================ FINAL VERIFIED V057 FAST2 SUMMARY ================", flush=True)
    print(json.dumps({k: v for k, v in summary.items() if k != "invariance_probe_211"}, indent=2), flush=True)
    print("INVARIANCE #211:", summary["invariance_probe_211"]["rng_only"], "RNG |", summary["invariance_probe_211"]["rng_plus_gt"], "RNG+GT", flush=True)
    print("SAVED:", out_fast2, "and", port2, flush=True)


if __name__ == "__main__":
    main()
