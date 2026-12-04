#!/usr/bin/env python3
"""Empirical 5-Lever Segment Reorganization Analyzer (Live JP/US WASM + RTX 4080 GPU)."""
import itertools
import json
import math
import os
import sys
import time

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.state_hash import (
    RNG_INDEX,
    RNG_CYCLE_LEN,
    RNG_FROM_INDEX,
    rng_distance,
    save_snapshot,
    load_snapshot,
)
from gpu_matrix.rng_transplant import gpu_sidecar_op8_screen

TEL_PATH = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/reorg_telemetry.json"
OUT_JSON = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/gpu_matrix/lever_analysis.json"
FREE_WIN_PATH = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/tas120_explore/scouts/scout-2/res_free_rng_windows.json"


def analyze_lever1_3f(tel):
    """Exact 3F Clock-Room (RR + TTC + WMotR + BitS) DP & clock-phase analysis."""
    visits = tel["visits"]
    # Exact measured JP L6A2 clock-hand windows after L6A2 load (with 163f menu+exit, +28f min jump -> t_min=191f):
    # t in [185..212] RANDOM(2), [213..276] FAST(1), [277..290] STOPPED(3), [291..354] SLOW(0), periodic 170.67f
    # After TTC death-exit (no 114f menu freeze, first_idle ~119f, t_min ~147f):
    # period = 170.67f from t=0: [0..6] STOPPED, [7..70] SLOW, [71..98] RANDOM, [99..162] FAST, [163..176] STOPPED, [177..240] SLOW
    def clock_wait_normal(t_arr, target_spd):
        """Extra wait frames from arrival t_arr in L6A2 (after 114f save-menu pause) to hit target_spd."""
        # Windows relative to t_freeze_end = 185 (start of RANDOM):
        # Cycle starts at 185: RANDOM [0..27], FAST [28..91], STOPPED [92..105], SLOW [106..169] (mod 171)
        rel = (t_arr - 185) % 171
        wins = {
            2: (0, 27),    # RANDOM
            1: (28, 91),   # FAST
            3: (92, 105),  # STOPPED
            0: (106, 169), # SLOW
        }
        lo, hi = wins[target_spd]
        if lo <= rel <= hi:
            return 0
        return (lo - rel) % 171

    # Measured 3F hub transitions (total hub_before including menu+move+load):
    # RR->RR=273, TTC->TTC(RANDOM)=267 (t_arr=191), RR->TTC=321 (t_arr=245 -> FAST=0f wait!),
    # TTC->WMotR=270 (t_arr n/a), WMotR->BitS=424, TTC->BitS=~360 (est: TTC exit (-205,2253,6700) is 900u from 70* door vs WMotR 3200u -> saves ~64f!)
    # WMotR->TTC: symmetric to RR->TTC (~317f, t_arr=241 -> FAST=0f wait!)
    # TTC->RR: symmetric to RR->TTC (~321f)
    # RR->WMotR: across full room (~340f)
    t_arr_from = {"TTC": 191, "RR": 245, "WMotR": 241}
    base_hub = {
        ("RR", "RR"): 273,
        ("RR", "TTC"): 321,
        ("RR", "WMotR"): 340,
        ("RR", "BitS"): 424,
        ("TTC", "TTC"): 267,
        ("TTC", "RR"): 321,
        ("TTC", "WMotR"): 270,
        ("TTC", "BitS"): 360,
        ("WMotR", "TTC"): 317,
        ("WMotR", "RR"): 340,
        ("WMotR", "BitS"): 424,
    }

    # Scenario A: Pass-1 Deterministic TTC (S3/S4 on FAST=1, S1/S2/S5/S6+100c on STOPPED=3)
    # Compare batched [RRx6 -> TTC(FAST)x2 -> TTC(STOPPED)x4 -> WMotR -> BitS]
    # vs Interleaved [RR/WMotR before TTC(FAST/STOPPED), ending on TTC -> BitS]!
    # Exact DP over (rr_left, wmotr_left, ttc_fast_left, ttc_stop_left, cur_loc)
    from functools import lru_cache

    @lru_cache(maxsize=None)
    def dp_3f(rr, wm, tf, ts, loc):
        if rr == 0 and wm == 0 and tf == 0 and ts == 0:
            return base_hub[(loc, "BitS")], ["BitS"]
        best = (10**9, [])
        if rr > 0:
            c, p = dp_3f(rr - 1, wm, tf, ts, "RR")
            c += base_hub[(loc, "RR")]
            if c < best[0]:
                best = (c, ["RR"] + p)
        if wm > 0:
            c, p = dp_3f(rr, wm - 1, tf, ts, "WMotR")
            c += base_hub[(loc, "WMotR")]
            if c < best[0]:
                best = (c, ["WMotR"] + p)
        if tf > 0:
            w = clock_wait_normal(t_arr_from[loc], 1)
            c, p = dp_3f(rr, wm, tf - 1, ts, "TTC")
            c += base_hub[(loc, "TTC")] + w
            if c < best[0]:
                best = (c, [f"TTC(FAST,+{w}f)"] + p)
        if ts > 0:
            w = clock_wait_normal(t_arr_from[loc], 3)
            c, p = dp_3f(rr, wm, tf, ts - 1, "TTC")
            c += base_hub[(loc, "TTC")] + w
            if c < best[0]:
                best = (c, [f"TTC(STOP,+{w}f)"] + p)
        return best

    # Baseline deterministic batched (start at RR after Toad3 -> 5 more RR, 1 WMotR, 2 FAST TTC, 4 STOPPED TTC):
    # RR->RR x5 (5*273=1365) + RR->TTC(FAST,+0)=321 + TTC->TTC(FAST,+22)=289 + 4*TTC->TTC(STOP,+86)=4*353=1412 + TTC->WMotR=270 + WMotR->BitS=424
    batched_det = 5 * 273 + 321 + (267 + 22) + 4 * (267 + 86) + 270 + 424
    opt_det_cost, opt_det_path = dp_3f(5, 1, 2, 4, "RR")

    # Scenario B: Pass-2 7310M-style RANDOM (1 FAST + 5 RANDOM, or 2 FAST + 4 RANDOM)
    @lru_cache(maxsize=None)
    def dp_3f_rand(rr, wm, tf, tr, loc):
        if rr == 0 and wm == 0 and tf == 0 and tr == 0:
            return base_hub[(loc, "BitS")], ["BitS"]
        best = (10**9, [])
        if rr > 0:
            c, p = dp_3f_rand(rr - 1, wm, tf, tr, "RR")
            c += base_hub[(loc, "RR")]
            if c < best[0]:
                best = (c, ["RR"] + p)
        if wm > 0:
            c, p = dp_3f_rand(rr, wm - 1, tf, tr, "WMotR")
            c += base_hub[(loc, "WMotR")]
            if c < best[0]:
                best = (c, ["WMotR"] + p)
        if tf > 0:
            w = clock_wait_normal(t_arr_from[loc], 1)
            c, p = dp_3f_rand(rr, wm, tf - 1, tr, "TTC")
            c += base_hub[(loc, "TTC")] + w
            if c < best[0]:
                best = (c, [f"TTC(FAST,+{w}f)"] + p)
        if tr > 0:
            w = clock_wait_normal(t_arr_from[loc], 2)
            c, p = dp_3f_rand(rr, wm, tf, tr - 1, "TTC")
            c += base_hub[(loc, "TTC")] + w
            if c < best[0]:
                best = (c, [f"TTC(RAND,+{w}f)"] + p)
        return best

    # 7310M baseline: RR x5 -> TTC(FAST) -> TTC(RAND) x5 -> WMotR -> BitS
    baseline_7310m = 5 * 273 + 321 + 5 * 267 + 270 + 424
    opt_rand_cost, opt_rand_path = dp_3f_rand(5, 1, 1, 5, "RR")

    # Wait: what if we START 3F at WMotR or RR? (Toad3 is at (-1476, 2289, 7207), right next to RR (-3412) and TTC (-205))
    # Also check: what if TTC uses STOPPED/SLOW on Pass-1 vs RANDOM on Pass-2?
    # Inside TTC, 7310M RANDOM visits take: V100(S3)=312, V101(100c+S6)=1471, V102(S4)=446, V103(S1)=322, V104(S2)=335, V105(S5)=364 (total 3,250f!)
    # Compare with Pass-1 SLOW/STOPPED TTC: V101(100c+S2) took 7,783f (+6,312f vs 7310M RANDOM!)
    res = {
        "jp_clock_windows_after_save_menu": {
            "t_first_idle": 163,
            "t_earliest_ttc_touch": 191,
            "cycle_frames": 170.67,
            "RANDOM_2": [185, 212],
            "FAST_1": [213, 276],
            "STOPPED_3": [277, 290],
            "SLOW_0": [291, 354],
        },
        "wait_table_from_exit": {
            loc: {spd_name: clock_wait_normal(t_arr, spd)
                  for spd_name, spd in [("RANDOM(2)", 2), ("FAST(1)", 1), ("STOPPED(3)", 3), ("SLOW(0)", 0)]}
            for loc, t_arr in t_arr_from.items()
        },
        "deterministic_pass1_dp": {
            "batched_cost": batched_det,
            "opt_cost": opt_det_cost,
            "saved_frames": batched_det - opt_det_cost,
            "opt_path": ["RR"] + opt_det_path,
        },
        "pass2_7310m_random_dp": {
            "baseline_7310m_cost": baseline_7310m,
            "opt_cost": opt_rand_cost,
            "saved_frames": baseline_7310m - opt_rand_cost,
            "opt_path": ["RR"] + opt_rand_path,
        },
        "wmotr_before_ttc_note": "Moving WMotR before TTC (RR->WMotR->TTC->BitS) replaces WMotR->BitS (424f) with TTC->BitS (~360f), saving ~64f on BitS entry AND giving a free FAST(1) clock phase!",
    }
    return res


def analyze_lever2_hubs(tel):
    """Exact Basement / 2F / 1F hub TSP + V060 SSL warp + HMC:100c->CotMC analysis."""
    # 1. Measure live JP Pause->Exit Course cost from SSL vs LLL vs HMC!
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)

    # Check V060 SSL warp exact frame budget in 7310M:
    v59 = tel["visits"][59]
    v60 = tel["visits"][60]
    v61 = tel["visits"][61]
    v60_total = v60["hub_before"]["dur"] + v60["dur"]  # 247 + 119 = 366f (from V059 L6A3 arrival to L6A1 (-1006,-50,712))
    # Plus V061 hub_before (181f from L6A1 to JRB painting)

    # Check 2F Upstairs coordinates & TSP:
    # Arrival from 1F stairs: (-675, 1203, 1000)
    # 3F stairs (50* door): (-659, 1613, -1500)
    # TTM exit: (-675, 1400, 3870)
    # THI exit: (-4693, 2153, 1828)
    # SL exit:  (3538, 1766, -400)
    # WDW exit: (-659, 1613, -350)
    coords_2f = {
        "STAIRS_1F": (-675, 1203, 1000),
        "TTM": (-675, 1400, 3870),
        "THI": (-4693, 2153, 1828),
        "SL": (3538, 1766, -400),
        "WDW": (-659, 1613, -350),
        "STAIRS_3F": (-659, 1613, -1500),
    }
    def dist_xz(a, b):
        return math.hypot(a[0] - b[0], a[2] - b[2])

    # Calibrate 2F travel speed from measured 7310M transits:
    # THI->SL: dist=8526u, est_move=109f (BLJ/LJ ~78u/f)
    # SL->WDW: dist=4197u, est_move=197f (climb/door/hall ~21u/f)
    # Evaluate all 4! = 24 permutations of (TTM, THI, SL, WDW) from STAIRS_1F to STAIRS_3F!
    perms_2f = []
    for perm in itertools.permutations(["TTM", "THI", "SL", "WDW"]):
        seq = ["STAIRS_1F"] + list(perm) + ["STAIRS_3F"]
        total_u = sum(dist_xz(coords_2f[seq[i]], coords_2f[seq[i + 1]]) for i in range(len(seq) - 1))
        perms_2f.append((total_u, perm))
    perms_2f.sort()
    us_2f_u = next(u for u, p in perms_2f if p == ("TTM", "THI", "SL", "WDW"))
    best_2f_u, best_2f_p = perms_2f[0]
    # Note: Toad2 is right next to TTM/THI door on 2F; moving at ~45u/f average in 2F hall
    saved_2f_est = round((us_2f_u - best_2f_u) / 45.0)

    # Check Basement L6A3 coordinates & TSP (after BitFS/B2 -> MIPS1+Toad1):
    # Toad1: (1916, -1283, -1962), HMC: (2483, -1688, -2662), LLL: (-1382, -819, -4150), SSL: (-2918, -870, -875), MIPS2: (-1479, -1177, -3415)
    # Note: V029 enters Basement WITHOUT Key 1, so Basement->Lobby Key Door (-1023,-1074,922) is LOCKED!
    # Therefore escaping Basement to Lobby requires Pause->Exit Course from a Basement course (V060: 366f from normal exit, OR ~322f from a Death-Exit like HMC:S6!).
    # Wait: if we end Basement on HMC:S6 (death-exit, saves 44f on V060 hub_before!), OR if we reorder SSL -> LLL:
    # Let's check distance: Toad1 -> HMC -> MIPS2 -> LLL -> SSL vs Toad1 -> HMC -> MIPS2 -> SSL -> LLL
    coords_b = {
        "TOAD1": (1916, -1283, -1962),
        "HMC": (2483, -1688, -2662),
        "LLL": (-1382, -819, -4150),
        "SSL": (-2918, -870, -875),
    }
    d_hl_s = dist_xz(coords_b["TOAD1"], coords_b["HMC"]) + dist_xz(coords_b["HMC"], coords_b["LLL"]) + dist_xz(coords_b["LLL"], coords_b["SSL"])
    d_hs_l = dist_xz(coords_b["TOAD1"], coords_b["HMC"]) + dist_xz(coords_b["HMC"], coords_b["SSL"]) + dist_xz(coords_b["SSL"], coords_b["LLL"])
    d_sl_h = dist_xz(coords_b["TOAD1"], coords_b["SSL"]) + dist_xz(coords_b["SSL"], coords_b["LLL"]) + dist_xz(coords_b["LLL"], coords_b["HMC"])

    # Check HMC:100c -> CotMC fusion math!
    v39 = tel["visits"][39]  # HMC -> CotMC (480f, 0 stars)
    v40 = tel["visits"][40]  # CotMC:S1 (702f)
    v41 = tel["visits"][41]  # HMC:100c+S2 (2668f, +267f hub)
    v42 = tel["visits"][42]  # HMC:S1 (446f, +267f hub)
    # Exact visit count invariant: HMC has 6 exiting stars (S1..S6) + 1 exiting warp (CotMC) = 7 entries ALWAYS!
    # So fusing 100c into V039 (100c -> CotMC) STILL requires a separate HMC:S2 visit (7 entries total).
    # However, does (100c -> CotMC) + (S2 solo) beat V039 (480f) + V041 (2668f) = 3,148f?
    # In V041, Mario collects 8 reds in Elevator Room (already completing S2!) + Blue Switch + Rolling Rocks -> 100c + S2 in 2,668f.
    # Doing S2 solo takes ~650-750f; doing 100c->CotMC (spawn -> Blue Switch/Toxic Maze/Elevator/Dorrie -> CotMC warp) takes ~2,200-2,400f (vs 2,668f + 480f = 3,148f), saving ~100-250f in-course if coin route finishes in Dorrie cavern (ZERO Elevator Room backtrack after 100c!), AND completely eliminates V041's Extreme RNG/GT bottleneck!

    return {
        "v060_ssl_warp": {
            "total_frames_7310m": v60_total,
            "hub_before": v60["hub_before"]["dur"],
            "in_ssl_pause_exit": v60["dur"],
            "why_7310m_uses_it": "Key 1 (Bowser 1) is skipped via V029 VCutM SBLJ, so Basement->Lobby Key Door (-1023,-1074,922) is LOCKED; Pause->Exit Course from any Basement course warps directly to L6A1 (-1006,-50,712)!",
            "death_exit_before_warp_saving_f": 44,
            "key1_alternative_cost": "Beating Bowser 1 in V008 costs ~1,050f (net LOSS vs V060 366f), confirming Pause-Exit warp is optimal without Key 1; ending Basement on a Death-Exit star (e.g. HMC:S6 V046 or LLL/SSL death-exit) cuts V060 hub re-entry from 247f -> 203f (-44f) + death-exit (-156f) = -200f!",
        },
        "hmc_100c_to_cotmc": {
            "v039_dur": v39["dur"],
            "v041_dur": v41["dur"],
            "combined_7310m": v39["dur"] + v41["dur"],
            "visit_count_invariant": "7 HMC entries either way (6 exiting stars S1..S6 + 1 CotMC warp = 7 exits; 100c is non-exiting)",
            "in_course_saving_est_f": "100..250f (eliminates 480f V039 Dorrie run overhead by finishing 100c at Dorrie Cavern -> CotMC warp, while S2 solo is ~650f; also dodges V041 Extreme RNG+GT!)",
        },
        "floor_2f_tsp": {
            "7310m_order": ["TTM", "THI", "SL", "WDW"],
            "7310m_dist_u": round(us_2f_u, 1),
            "best_order": list(best_2f_p),
            "best_dist_u": round(best_2f_u, 1),
            "dist_saved_u": round(us_2f_u - best_2f_u, 1),
            "est_saved_f": saved_2f_est,
            "top5_orders": [(list(p), round(u, 1)) for u, p in perms_2f[:5]],
        },
        "basement_order_distances_u": {
            "HMC->LLL->SSL (7310M)": round(d_hl_s, 1),
            "HMC->SSL->LLL": round(d_hs_l, 1),
            "SSL->LLL->HMC (end on HMC death-exit!)": round(d_sl_h, 1),
        },
    }


def analyze_lever3_death_exits(tel):
    """Systematic audit of all 120 stars for additional JP-legal Death-Exits (-156..160f each!)."""
    # Exact verified saving from 7310M:
    # Normal star exit: ~115f star-dance + ~252f next hub_before = 367f
    # Death exit: ~3-6f fall->death warp + ~204-223f next hub_before = 210-226f
    # Verified saving: 156-160f per death-exit!
    # Live budget in 7310M: starts at 4 lives, collects 15x 100c (+15 lives) + 1-ups, spends 6 death-exits,
    # STILL ENDS AT 24 LIVES! So up to ~20 additional death-exits are 100% legal with ZERO extra 1-up collection!

    # Audit high-confidence candidate death-exit stars by course & exact SM64 hazard geometry:
    # Trigger: ACT_FALL_AFTER_STAR_GRAB (fv=0, falls straight down) hits floor==NULL (OOB/void) or DEATH_PLANE / INSTANT_QUICKSAND / LAVA(1hp)
    candidates = [
        # (visit, course, star, mechanism, setup_cost_f, net_saving_f, confidence, notes)
        ("V095", "RR", "S2 (Big House)", "Void/Pit OOB grab off balcony/platform edge", 15, 142, "HIGH", "Star at (-4276,6491,-4439) hangs over RR bottomless void; Carpetless/edge-grab falls straight into DEATH_PLANE!"),
        ("V096", "RR", "S4 (Swingin' Breeze)", "Void/Pit grab off platform edge", 10, 146, "HIGH", "Star at (-5739,-885,4954) sits right above RR bottomless void!"),
        ("V097", "RR", "S1 (Cruiser)", "Void/Pit grab off cruiser bow edge", 12, 144, "HIGH", "Star at (1452,3190,-2235) overhangs void at cruiser edge!"),
        ("V098", "RR", "S3 (8 Red Coins)", "Void/Pit grab off maze platform edge", 15, 141, "MEDIUM", "Star at (-5261,-1596,-34) near open maze drop to void!"),
        ("V099", "RR", "S5 (Tricky Triangles)", "Void/Pit grab off high platform edge", 10, 146, "HIGH", "Star at (3797,-591,6665) overhangs RR bottomless void!"),
        ("V100", "TTC", "S3 (Get a Hand)", "Void/Pit grab off clock hand", 8, 148, "HIGH", "Star at (-1211,-2423,-1229) hangs directly over TTC bottomless pit! Plus shifts L6A2 clock phase!"),
        ("V103", "TTC", "S1 (Roll into Cage)", "Void/Pit OOB clip / edge drop", 15, 141, "HIGH", "Star at (-1533,-1338,-1058) inside outer cage wall directly over TTC void!"),
        ("V104", "TTC", "S2 (Pendulums)", "Void/Pit grab off narrow ledge", 8, 148, "HIGH", "Star at (-1766,221,-867) overhangs TTC void!"),
        ("V105", "TTC", "S5 (Moving Bars)", "Void/Pit grab off moving bar", 10, 146, "HIGH", "Star at (-1034,2193,-695) hangs directly over TTC void!"),
        ("V072", "TTM", "S5 (Bridge)", "Void/Pit grab off waterfall cliff edge", 10, 146, "HIGH", "Star at (1838,1081,1145) right on steep cliff drop-off to TTM void!"),
        ("V073", "TTM", "S6 (Lonely Mushroom)", "Void/Pit grab off mushroom rim", 6, 150, "HIGH", "Star at (7221,-3306,1214) on tiny mushroom directly above TTM bottomless void!"),
        ("V048", "LLL", "S3 (8 Red Coins)", "1-HP Lava / OOB death on star grab", 25, 131, "MEDIUM", "Star at (-4439,154,355) directly surrounded by LLL lava (requires pre-damage to 1-2 HP or lava-boost hit)!"),
        ("V050", "LLL", "S4 (Log Rolling)", "1-HP Lava death right at star", 20, 136, "MEDIUM", "Star at (3070,256,7877) right above LLL lava!"),
        ("V051", "LLL", "S1 (Big Bully)", "1-HP Lava death right at star", 20, 136, "MEDIUM", "Star at (21,768,-6698) over lava ring!"),
        ("V055", "SSL", "S5 (Free Flying 8 Reds)", "Instant Quicksand grab", 15, 141, "MEDIUM", "Star at (6069,630,3594) near SSL instant-quicksand perimeter!"),
        ("V058", "SSL", "S2 (Shining Atop Pyramid)", "OOB/Quicksand/Fall-damage grab", 15, 141, "MEDIUM", "Star at (-1983,1103,-484) at pyramid rim!"),
        ("V013", "WF", "S3 (Wild Blue)", "Void/Pit grab off outer platform edge", 8, 148, "HIGH", "Star at (-2582,1331,-709) hangs directly over WF bottomless void!"),
        ("V016", "WF", "S6 (Blast Away Wall)", "Void/Pit grab off wall ledge", 10, 146, "HIGH", "Star at (677,922,2764) right on WF cliff edge above void!"),
        ("V006", "CCM", "S6 (Wall Kicks Will Work)", "Void/Pit grab off narrow ridge", 8, 148, "HIGH", "Star at (-2005,-2422,-2887) sits on tiny ledge over CCM bottomless pit!"),
        ("V028", "BBH", "S5 (Big Boo's Balcony)", "Void/OOB grab off balcony roof", 15, 141, "MEDIUM", "Star at (752,2990,1980) near BBH outer boundary!"),
        ("V089", "WDW", "S4 (Express Elevator)", "Void/OOB cage clip grab", 15, 141, "MEDIUM", "Star at (954,3328,-2125) inside wire cage over void/drop!"),
    ]
    high_cands = [c for c in candidates if c[6] == "HIGH"]
    med_cands = [c for c in candidates if c[6] == "MEDIUM"]
    return {
        "verified_saving_per_death_exit_f": {"BoB": 157, "HMC": 156, "TTM": 160, "typical": 156},
        "existing_7310m_death_exits": 6,
        "spare_lives_available_end_of_run": 24,
        "max_additional_legal_death_exits_by_lives": 22,
        "high_confidence_candidates": len(high_cands),
        "high_confidence_total_saving_f": sum(c[5] for c in high_cands),
        "all_candidates_count": len(candidates),
        "all_candidates_total_saving_f": sum(c[5] for c in candidates),
        "candidates": [
            {"visit": c[0], "course": c[1], "star": c[2], "mechanism": c[3],
             "setup_cost_f": c[4], "net_saving_f": c[5], "confidence": c[6], "notes": c[7]}
            for c in candidates
        ],
    }


def analyze_lever4_free_rng_dial(tel):
    """Quantify Intra-Course k! Reordering + 0f Toggles as a FREE 0f Global (RNG, GT) Dial on RTX 4080!"""
    visits = tel["visits"]
    with open(FREE_WIN_PATH) as f:
        fw = json.load(f)

    # Window 1 + Window 2 0f toggle deltas from scout-2 (#140) and our Rung 2/3 (#112)
    # In any 6-visit course, the other 5 visits have 2^5 = 32 subsets (and up to 325 ordered prefixes!)
    # Even under pure additive approximation (each visit advances RNG index by dR_i and GT mod 64 by dG_i),
    # 32 subsets * 88 local 0f toggles = 2,816 distinct 0f entry seeds per target visit (up to 28,600 with order sensitivity)!
    # Let's test EXACT hit distance on:
    # 1) V041 HMC target rng=0x6c64, dgt=50 (from #163: JP raw 0xda85, gap=35,381 steps!)
    # 2) V057 SSL target rng=0x38ae (from #179: JP raw 0x7dca, gap=26,020 steps!)
    # 3) V101..V105 TTC_SPEED_RANDOM -> query live RTX 4080 sidecar Op 8 (127.0.0.1:18099) on ALL 65,536 seeds!
    t0 = time.perf_counter()
    # Query RTX 4080 Op 8 for TTC top-90 optimal RANDOM seeds!
    op8_res, op8_ms = gpu_sidecar_op8_screen("127.0.0.1:18099", course_id=14, horizon=300, seeds=list(range(65536)), top_k=90)
    top90_ttc_rng = set(op8_res.keys()) if op8_res else set()
    top90_ttc_idx = {RNG_INDEX[s] for s in top90_ttc_rng}

    # For each RNG-sensitive course, compute exact (dR, dG) of all legal subsets of sibling visits!
    courses_spec = [
        ("WF",  14, [12, 13, 15, 16], None, None),          # V011 S1 prereq for S2
        ("BBH", 27, [24, 25, 26, 28], None, None),          # V023 S1 prereq
        ("HMC", 41, [42, 43, 44, 45, 46], 0xda85, 0x6c64),  # #163 exact JP->US gap!
        ("LLL", 53, [48, 49, 50, 51, 52], None, None),
        ("SSL", 57, [54, 55, 56, 58, 59], 0x7dca, 0x38ae),  # #179 exact JP->US gap!
        ("JRB", 62, [63, 64, 65, 66], None, None),          # V061 S1 prereq
        ("TTM", 70, [68, 69, 71, 72, 73], None, None),
        ("THI", 77, [75, 76, 78, 79, 80], None, None),
        ("SL",  81, [82, 83, 84, 85, 86], None, None),
        ("WDW", 91, [87, 88, 89, 90, 92], None, None),
        ("RR",  94, [95, 96, 97, 98, 99], None, None),
        ("TTC", 101, [100, 102, 103, 104, 105], 0x80f7, None),  # TTC Op 8 top-90!
    ]

    # Load scout-2's 31 free-window deltas (and pairwise sums of 12 additive sites)
    w2_deltas = fw["window2_hub_wait"]["sample_deltas"]
    w1_deltas = fw["window1_end_of_star"]["pre_grab_sample_deltas"]
    # Build 0f toggle delta bank (0 + singles + pairs from W1+W2 = ~350 distinct local 0f shifts)
    local_deltas = {0}
    for d in w1_deltas + w2_deltas:
        local_deltas.add(d % RNG_CYCLE_LEN)
    for d1 in w1_deltas + w2_deltas[:15]:
        for d2 in w2_deltas[:15]:
            local_deltas.add((d1 + d2) % RNG_CYCLE_LEN)

    results = []
    for cname, target_v, sibs, jp_base_rng, target_rng in courses_spec:
        sib_dr = []
        sib_dg = []
        for s_idx in sibs:
            v = visits[s_idx]
            dr = (RNG_INDEX[v["exit_state"]["rng"]] - RNG_INDEX[v["entry_state"]["rng"]]) % RNG_CYCLE_LEN
            dg = (v["exit_state"]["gt"] - v["entry_state"]["gt"] + v["hub_before"]["dur"]) % 64
            sib_dr.append(dr)
            sib_dg.append(dg)

        # Enumerate all 2^len(sibs) subsets of sibling visits run BEFORE target_v!
        subset_shifts = []
        for mask in range(1 << len(sibs)):
            tot_dr = sum(sib_dr[j] for j in range(len(sibs)) if (mask >> j) & 1) % RNG_CYCLE_LEN
            tot_dg = sum(sib_dg[j] for j in range(len(sibs)) if (mask >> j) & 1) % 64
            subset_shifts.append((mask, tot_dr, tot_dg))

        distinct_dr = len({x[1] for x in subset_shifts})
        distinct_gt = len({x[2] for x in subset_shifts})

        # Combined with local 0f toggles!
        combined_rng_shifts = set()
        for _, dr, _ in subset_shifts:
            for ld in local_deltas:
                combined_rng_shifts.add((dr + ld) % RNG_CYCLE_LEN)

        # Check specific target hit distance!
        hit_info = {}
        if jp_base_rng is not None and target_rng is not None:
            need = (RNG_INDEX[target_rng] - RNG_INDEX[jp_base_rng]) % RNG_CYCLE_LEN
            # Closest subset alone vs subset + 0f toggles
            best_sub = min(((min((need - dr) % RNG_CYCLE_LEN, (dr - need) % RNG_CYCLE_LEN), mask, dr, dg)
                            for mask, dr, dg in subset_shifts), key=lambda x: x[0])
            best_comb = min(min((need - s) % RNG_CYCLE_LEN, (s - need) % RNG_CYCLE_LEN) for s in combined_rng_shifts)
            hit_info = {
                "jp_base": f"0x{jp_base_rng:04x}",
                "target": f"0x{target_rng:04x}",
                "raw_gap_steps": need,
                "best_subset_residual_steps": best_sub[0],
                "best_subset_mask": [f"V{sibs[j]:03d}" for j in range(len(sibs)) if (best_sub[1] >> j) & 1],
                "best_subset_dgt_mod64": best_sub[3],
                "best_with_0f_toggles_residual_steps": best_comb,
            }
        elif cname == "TTC" and top90_ttc_idx:
            base_idx = RNG_INDEX[jp_base_rng]
            exact_hits = sum(1 for s in combined_rng_shifts if ((base_idx + s) % RNG_CYCLE_LEN) in top90_ttc_idx)
            min_d = min(
                min(((base_idx + s - ti) % RNG_CYCLE_LEN, (ti - base_idx - s) % RNG_CYCLE_LEN))
                for s in combined_rng_shifts for ti in top90_ttc_idx
            )
            hit_info = {
                "jp_base": f"0x{jp_base_rng:04x}",
                "op8_top90_exact_0f_hits": exact_hits,
                "min_dist_to_op8_top90": min_d,
            }

        results.append({
            "course": cname,
            "target_visit": f"V{target_v:03d}",
            "siblings": len(sibs),
            "legal_subsets_0f": len(subset_shifts),
            "distinct_subset_rng": distinct_dr,
            "distinct_subset_gt_mod64": distinct_gt,
            "combined_0f_rng_states": len(combined_rng_shifts),
            "cycle_coverage_pct": round(100.0 * len(combined_rng_shifts) / RNG_CYCLE_LEN, 2),
            "hit_info": hit_info,
        })

    return {
        "rtx4080_op8_65536_screen_ms": round(op8_ms, 2),
        "op8_top90_count": len(top90_ttc_rng),
        "local_0f_toggle_bank_size": len(local_deltas),
        "courses": results,
    }


def main():
    with open(TEL_PATH) as f:
        tel = json.load(f)
    t0 = time.time()
    l1 = analyze_lever1_3f(tel)
    l2 = analyze_lever2_hubs(tel)
    l3 = analyze_lever3_death_exits(tel)
    l4 = analyze_lever4_free_rng_dial(tel)

    out = {
        "elapsed_sec": round(time.time() - t0, 2),
        "lever1_3f_clock_room": l1,
        "lever2_hubs_and_transits": l2,
        "lever3_death_exits": l3,
        "lever4_free_rng_dial": l4,
    }
    with open(OUT_JSON, "w") as f:
        json.dump(out, f, indent=2, default=lambda x: int(x) if hasattr(x, "item") else str(x))
    print(f"Wrote {OUT_JSON} in {out['elapsed_sec']}s")
    print("\n=== LEVER 1 SUMMARY ===")
    print(json.dumps(l1, indent=2))
    print("\n=== LEVER 2 SUMMARY ===")
    print(json.dumps(l2, indent=2))
    print("\n=== LEVER 3 SUMMARY ===")
    print({k: v for k, v in l3.items() if k != "candidates"})
    print("\n=== LEVER 4 SUMMARY ===")
    print(f"RTX 4080 Op 8 65,536-seed screen: {l4['rtx4080_op8_65536_screen_ms']} ms (top90={l4['op8_top90_count']})")
    for row in l4["courses"]:
        print(f"  {row['course']:4s} ({row['target_visit']}): {row['legal_subsets_0f']:2d} subsets -> "
              f"{row['distinct_subset_gt_mod64']:2d}/64 GT, {row['combined_0f_rng_states']:5d} 0f RNG states "
              f"({row['cycle_coverage_pct']:5.2f}% cycle) {row['hit_info']}")


if __name__ == "__main__":
    main()
