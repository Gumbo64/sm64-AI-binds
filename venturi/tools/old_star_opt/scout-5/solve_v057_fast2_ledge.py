#!/usr/bin/env python3
"""Climb from our already-on-Pyramid c=52 seeds (node=7718 @ f=106,254 y=1291 AND node=9473 @ f=106,466 y=768!)
straight onto Pyramid Top Plateau (-1951, 1280, -902) using Mission::ReachStar (pointing straight to S2
at [-2050, 1200, -580] with max_stars=61 so Mario reaches the plateau without ending on S2!)
-> 2-frame zero-pillar S2.try_pyramid_top_clip -> L8A2 [0,5500,256]
-> 735f verbatim 7310M L8A2 lockstep (c=95..99, S6 SPAWNED at [803,1229,2337]!)
-> 150s c96_finisher -> 63* cs_ssl=0x75 L6A3 -> runs/old_star_opt/scout-5/v057_fast2.m64!
"""
import copy, json, math, os, shutil, subprocess, sys, time

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
ATLAS_BIN = os.path.join(OBRRT_ROOT, "target/release/atlas_search")
STAR120_JP = os.path.join(OBRRT_ROOT, "oss2/atlases/star120_jp.json")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}
PRE_LEN = 104205
US_VISIT_LEN = 2536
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


def make_s2_climb_atlas(path):
    """Use Mission::ReachStar (which targets S2 at [-2050, 1200, -580] right on the Pyramid Top plateau!)
    with max_stars=61 so Mario climbs straight up to y=1200..1280 without finishing on S2!"""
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
            p["grid_log2"] = 7
            p["y_grid_log2"] = 6
            p["key_coins"] = False
            p["key_supply_sig"] = False
            p["stage_bonus"] = 90
            c["children"] = [
                {
                    "kind": "Lens",
                    "name": "SSLPyramidTopPlateau",
                    "params": {
                        "center": [-1951.0, 1280.0, -902.0],
                        "radius": 520.0,
                        "grid_log2": 6,
                        "speed_step": 16,
                        "yaw_bins": 8,
                    },
                }
            ]
            p["directive_rules"] = [
                {
                    "has_100c": False,
                    "weights": {
                        "Mission::ReachStar": 240.0,
                        "Star::Collect": 120.0,
                        "WallKick::Climb": 90.0,
                        "TripleJumpWallKick::Climb": 90.0,
                        "Tech::HyperFly": 90.0,
                        "Coin::Collect": 30.0,
                        "Npc::Talk": 0.0,
                        "PyramidPillar::Touch": 0.0,
                        "WarpHole::Enter": 0.0,
                        "Pyramid::TopHole": 0.0,
                    },
                }
            ]
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Npc::Talk"] = 0.0
    dw["PyramidPillar::Touch"] = 0.0
    dw["WarpHole::Enter"] = 0.0
    json.dump(d, open(path, "w"), indent=2)


def climb_and_clip(tag, seed_pads, minutes, hdr56, pads56, us_gen, jp_gen, us_pads, v57):
    seed_m64 = os.path.join(OUT_TOOLS, f"v057_ledge_{tag}_seed.m64")
    C.save_m64(seed_m64, hdr56, seed_pads)
    atlas_p = os.path.join(OUT_TOOLS, f"atlas_v057_ledge_{tag}.json")
    make_s2_climb_atlas(atlas_p)
    w = os.path.join(OUT_RUNS, f"v057_ledge_{tag}")
    shutil.rmtree(w, ignore_errors=True)
    os.makedirs(w, exist_ok=True)
    b = os.path.join(w, "best.m64")

    env = base_env()
    env["OSS_TRIAL_FROM"] = str(len(seed_pads))
    cmd = ["nice", "-n", "10", ATLAS_BIN, atlas_p, f"{minutes:.2f}", "1", "--mode", "explore", "--seed", seed_m64, "--out", w, "--export-m64", b]
    print(f"\n=== [{tag}] Climb from f={len(seed_pads)} to Pyramid Top Plateau ({minutes*60:.0f}s, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    pr = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=220)
    print(f"  [{tag}] rc={pr.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (pr.stdout or "").splitlines()[-8:]:
        print("   ", ln, flush=True)

    # Scan cells.jsonl for SSLPyramidTopPlateau lens cells (or any cell near [-1951, 1280, -902] with y>=1180)!
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in seed_pads: g.step_game(p)
    snap_seed = C.dump_mutable(jp_gen, g)

    cands = []
    with open(os.path.join(w, "cells.jsonl")) as f:
        for ln in f:
            d = json.loads(ln)
            if d["frames"] < len(seed_pads): continue
            has_lens = any(a >= 6 for a, b, v in d["key"])
            cands.append((0 if has_lens else 1, d["frames"], d["node"]))
    cands.sort()
    n_lens = sum(1 for c in cands if c[0] == 0)
    print(f"  [{tag}] cells={len(cands)}, SSLPyramidTopPlateau lens cells={n_lens}", flush=True)

    hits = []
    for prio, fr, nid in cands[:450]:
        if prio == 1 and hits:
            break
        pads_n = extract_node_from_run(w, nid)
        if pads_n[:len(seed_pads)] != seed_pads: continue
        C.restore_mutable(jp_gen, g, snap_seed); sj.refresh_base()
        for p in pads_n[len(seed_pads):]: g.step_game(p)
        pos = sj.pos
        dist = math.hypot(pos[0] + 1951.1, pos[2] + 902.5)
        if sj.stars == 61 and sj.level == 8 and sj.area == 1 and sj.coins >= 52 and pos[1] >= 1180.0 and dist < 500.0:
            hits.append((0 if sj.coins >= 57 else 1, len(pads_n), dist, -sj.coins, nid, pads_n, [round(x, 1) for x in pos]))
            if len(hits) <= 8:
                print(f"    PLATEAU HIT! node={nid} f={len(pads_n)} c={sj.coins} dist={dist:.0f} pos={[round(x,1) for x in pos]}", flush=True)

    if not hits:
        return None, None

    hits.sort()
    for _, fr, dist, nc, nid, pads_n, pos in hits[:15]:
        C.restore_mutable(jp_gen, g, snap_seed); sj.refresh_base()
        for p in pads_n[len(seed_pads):]: g.step_game(p)
        clip_pads = S2.try_pyramid_top_clip(jp_gen, g, sj)
        if clip_pads is not None:
            full_top = pads_n + clip_pads
            c_top = sj.coins
            print(f"  *** [{tag}] TOP CLIP HIT! node={nid} top_f={len(full_top)} (dur={len(full_top)-PRE_LEN}f) c={c_top} L{sj.level}A{sj.area} pos={[round(x,1) for x in sj.pos]} ***", flush=True)
            if c_top >= 57:
                out_p = os.path.join(OUT_RUNS, f"v057_fast2_{tag}.m64")
                ok, info = S2.splice_l8a2_and_verify(hdr56, full_top, us_gen, jp_gen, us_pads, pads56, v57, out_p)
                if ok:
                    return out_p, info
            else:
                # Verbatim 735f L8A2 lockstep -> u_rel=2135 (c=95..99, S6 SPAWNED!) -> 150s c96_finisher!
                g_us = us_gen.create_game(); su = C.FastState(g_us, C.US)
                u_a2 = None
                for f_u in range(71022 + 1450):
                    g_us.step_game(us_pads[f_u])
                    if f_u >= 71022 + 1340 and su.level == 8 and su.area == 2 and su.pos[1] >= 3500.0:
                        u_a2 = f_u + 1; break
                g_jp = jp_gen.create_game(); sj2 = C.FastState(g_jp, C.JP)
                for p in full_top: g_jp.step_game(p)
                sess = C.LockstepSession(g_us, u_a2, g_jp, us_pads, jp_pads_out=list(full_top), prev_jp_btn=0, jp_gen=jp_gen)
                while sess.u_idx < 71022 + 2135:
                    sess.step_once()
                pads_c95 = list(sess.jp_pads)
                print(f"  [{tag}] L8A2 Lockstep -> u_rel=2135: f={len(pads_c95)} c={sj2.coins} st={sj2.stars} pos={[round(v,1) for v in sj2.pos]}", flush=True)

                seed_d = os.path.join(OUT_TOOLS, f"v057_ledge_{tag}_c95.m64")
                C.save_m64(seed_d, hdr56, pads_c95)
                atlas_d = os.path.join(OUT_TOOLS, "atlas_v057_c96_fin.json")
                TH.make_c96_finisher_atlas(atlas_d)
                wd = os.path.join(OUT_RUNS, f"v057_ledge_{tag}_fin")
                shutil.rmtree(wd, ignore_errors=True)
                os.makedirs(wd, exist_ok=True)
                bd = os.path.join(wd, "best.m64")

                env_d = base_env()
                env_d["OSS_TRIAL_FROM"] = str(len(pads_c95))
                env_d["OSS_TRIAL_GOAL"] = "stars:63@6.3"
                cmd_d = ["nice", "-n", "10", ATLAS_BIN, atlas_d, "2.50", "2", "--mode", "explore", "--seed", seed_d, "--out", wd, "--export-m64", bd]
                t1 = time.time()
                pd = subprocess.run(cmd_d, cwd=OBRRT_ROOT, env=env_d, capture_output=True, text=True, timeout=260)
                print(f"  [{tag}] c96_finisher rc={pd.returncode} in {time.time()-t1:.1f}s", flush=True)
                for ln in (pd.stdout or "").splitlines()[-8:]:
                    print("   ", ln, flush=True)
                if os.path.exists(bd):
                    p_fin, info = FD.verify_and_trim(bd, pads56, hdr56, jp_gen)
                    print(f"  [{tag}] Frame-0 Verify:", info, flush=True)
                    if p_fin is not None:
                        out_p = os.path.join(OUT_RUNS, f"v057_fast2_{tag}.m64")
                        C.save_m64(out_p, hdr56, p_fin)
                        return out_p, info
    return None, None


def main():
    sr = json.load(open(os.path.join(OBRRT_ROOT, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v57 = sr[57]
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    hdr56, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))

    run_dir = os.path.join(OUT_RUNS, "v057_c40_clip_exp")
    winners = []

    # Try node=9473 first (standing flat on Pyramid North Ledge y=768 @ f=106,466, c=52 — guaranteed climb!)
    pads_9473 = extract_node_from_run(run_dir, 9473)
    p1, i1 = climb_and_clip("n9473", pads_9473, 1.00, hdr56, pads56, us_gen, jp_gen, us_pads, v57)
    if p1 and i1:
        winners.append((i1["total_frames"], "ledge_n9473", p1, i1))

    # Also try node=7718 (y=1291 @ f=106,254, c=52 — 212f even earlier!)
    if not winners or winners[0][0] > 107800:
        pads_7718 = extract_node_from_run(run_dir, 7718)
        p2, i2 = climb_and_clip("n7718", pads_7718, 1.00, hdr56, pads56, us_gen, jp_gen, us_pads, v57)
        if p2 and i2:
            winners.append((i2["total_frames"], "ledge_n7718", p2, i2))

    if not winners:
        print("\nNO FAST2 WINNER YET.", flush=True)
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
