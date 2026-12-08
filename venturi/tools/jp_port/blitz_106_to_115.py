#!/usr/bin/env python3
"""Deterministic-nav Basement Victory Lap (HMC:S2 + SSL:S6 -> 108★, ALL Basement+Lobby 7/7!)
+ 2F Upstairs Blitz (SL:100c, SL:S5, THI:100c, THI:S3 -> 112★!)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator
import jp_core as C
from blitz_basement_lobby import apply_7310m_prefix
from bank_rr_all3 import splice_pre_divergence
from clear_basement_lobby import WPS_TO_HMC_FROM_DOOR62, WPS_TO_HMC_FROM_SSL_EXIT
from clear_upstairs_2f import ensure_upstairs_2f
from pass1_helpers import (
    OBRRT_ROOT, OUT_DIR,
    inspect_m64, run_atlas_guided, build_visit_atlas, build_coin100_atlas,
    settle_state, walk_and_enter, enter_course_hub_bridge,
)

WPS_DOOR62_TO_SSL = [
    (-1100, -1074, 2100), (-1355, -1279, 2253), (-2400, -1279, 2253),
    (-3097, -1279, 1750), (-3097, -1279, 1100), (-2911, -1279, 450),
    (-1840, -1177, 450), (-1800, -1177, -1700), (-1350, -1177, -1741), (-1450, -1271, -2800),
    (-2500, -1177, -2868), (-2905, -1177, -2323), (-2905, -1177, -1550), (-2905, -1177, -750),
]
WPS_HMC_EXIT_TO_SSL_DEEP = [
    (3385, -1279, -2662), (3385, -1150, -3200), (3385, -1074, -3650),
    (2400, -1074, -3650), (1400, -1074, -3500), (1400, -1074, -2661),
    (800, -1074, -2661), (120, -1279, -2250),
    (-600, -1279, -2800), (-1500, -1279, -2800), (-2500, -1177, -2868),
    (-2905, -1177, -2323), (-2905, -1177, -1550), (-2905, -1177, -750),
]


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, us_pads = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]

    cur = os.path.join(OUT_DIR, "ckpt_107star_hmcs2.m64")
    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
    print(f"START BASEMENT+2F BLITZ: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. HMC:S2 (106 -> 107★, HMC 7/7!) — Deterministic 1s walk -> #158 scout-5 splice + Drop-2 --guide-m64!
    # =========================================================================
    if "S2" in miss.get("HMC", []) and lvl == (6, 3):
        print("\n=== 1. HMC:S2 (1s walk -> #158 scout-5 v041_hmc_100c_s2_opt2.m64 splice + Drop-2 --guide-m64!) ===", flush=True)
        w = os.path.join(OUT_DIR, "blitz_03_hmc_s2")
        os.makedirs(w, exist_ok=True)
        epads, _, _ = walk_and_enter(jp_gen, hdr, pads, WPS_TO_HMC_FROM_DOOR62, 7, 2, goal_area=1)
        if epads:
            ep = os.path.join(w, "course_entry.m64"); C.save_m64(ep, hdr, epads)
            donor = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5/v041_hmc_100c_s2_opt2.m64")
            sp = os.path.join(w, "v041_jp_splice.m64")
            _, d_spawn, k_keep, won = splice_pre_divergence(jp_gen, hdr, epads, donor, 7, sp, cushion=25)
            if won:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, sp)
            else:
                a = build_visit_atlas(
                    {"Course_HMC"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 3),
                    star_collect=30.0, mission_star=0.0,
                    dw_extra={"Tech::FastExit": 0.0, "Cap::*": 0.0, "Hmc::MetalSwitch": 0.0, "Hmc::DriveCoin": 80.0, "RedCoin::Ride": 70.0, "RedCoin::Next": 75.0, "Mission::ReachRedCoinStar": 95.0},
                    stage_patch={"Course_HMC": {"directive_weights": {"Tech::FastExit": 0.0, "Star::Collect": 30.0}, "key_red_coins": True, "key_red_coin_mask": True, "red_coin_star": 1}},
                    keep_children={"Course_HMC": {"HMCStar"}},
                )
                out = run_atlas_guided(sp, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=d_spawn + max(0, k_keep - 30), guide_to=(os.path.getsize(donor) - 1024) // 4)
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out) if out else (None, st, None)
            if fp and st1 >= st + 1 and lvl1 == (6, 3):
                cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_hmcs2.m64")
                C.save_m64(cur, hdr, fp)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!!] HMC:S2 -> {st}★ at {lvl} ({len(fp)}f) HMC 7/7 COMPLETE -> {cur}!", flush=True)

    # =========================================================================
    # 2. SSL:S6 (107 -> 108★, SSL 7/7 — ALL BASEMENT & LOBBY 100% 7/7!)
    # =========================================================================
    if "S6" in miss.get("SSL", []) and lvl == (6, 3):
        print("\n=== 2. SSL:S6 (1s walk -> #179 Verbatim 7310M V057 Top-Clip + Pyramid!) ===", flush=True)
        w = os.path.join(OUT_DIR, "blitz_02_ssl_s6")
        os.makedirs(w, exist_ok=True)
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in pads: g.step_game(p)
        wps_ssl = WPS_HMC_EXIT_TO_SSL_DEEP if sj.pos[0] > 0 else WPS_DOOR62_TO_SSL
        epads, _, _ = walk_and_enter(jp_gen, hdr, pads, wps_ssl, 8, 6, goal_area=1)
        if epads:
            ep = os.path.join(w, "course_entry.m64"); C.save_m64(ep, hdr, epads)
            v57 = visits[57]
            ls_p = os.path.join(w, "v057_lockstep.m64")
            _, st_ls, _, _ = apply_7310m_prefix(jp_gen, hdr, epads, us_pads, v57, out_path=ls_p)
            fp, st1, lvl1 = settle_state(jp_gen, hdr, ls_p)
            if st1 >= st + 1 and lvl1 == (6, 3):
                cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ssls6.m64")
                C.save_m64(cur, hdr, fp)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!! 100% LOCKSTEP!!] SSL:S6 -> {st}★ at {lvl} ({len(fp)}f) SSL 7/7 COMPLETE -> {cur}!", flush=True)
            else:
                donor = os.path.join(OBRRT_ROOT, "runs/old_star_opt/tas120-explorer/v057_opt.m64")
                sp = os.path.join(w, "v057_jp_splice.m64")
                _, d_spawn, k_keep, won = splice_pre_divergence(jp_gen, hdr, epads, donor, 8, sp, cushion=25)
                if won:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, sp)
                else:
                    _, _, _, lvl_ls, _, _, _, _, _ = inspect_m64(jp_gen, ls_p)
                    seed_ssl = ls_p if lvl_ls == (8, 2) else (sp if k_keep > 200 else ep)
                    a = build_visit_atlas(
                        {"Course_SSL", "Course_SSL_Pyramid"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 3),
                        star_collect=75.0, mission_star=0.0,
                        dw_extra={"Pyramid::TopHole": 95.0, "PyramidPillar::*": 85.0, "Secrets::Tour": 90.0, "SecretTrigger::Touch": 85.0, "Mission::ReachHiddenStar": 95.0, "Cannon::*": 0.0, "Npc::Talk": 0.0, "WarpFloor::Enter": 0.0},
                        keep_children={"Course_SSL": {"SSLPillars", "SSLCap"}, "Course_SSL_Pyramid": {"SSLSecrets", "SSLPyramidSecrets", "SSLPyramidStar"}},
                    )
                    out = run_atlas_guided(seed_ssl, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=d_spawn, guide_to=(os.path.getsize(donor) - 1024) // 4)
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out) if out else (None, st, None)
                if fp and st1 >= st + 1 and lvl1 == (6, 3):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ssls6.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!! GUIDED!!] SSL:S6 -> {st}★ at {lvl} ({len(fp)}f) SSL 7/7 COMPLETE -> {cur}!", flush=True)

    # =========================================================================
    # 3. Deterministic 1s Return 6.3 Basement -> 6.1 Lobby -> 6.2 Upstairs!
    # =========================================================================
    if lvl == (6, 3):
        print("\n=== 3. Return 6.3 Basement -> 6.1 Lobby -> 6.2 Upstairs ===", flush=True)
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in pads: g.step_game(p)
        if sj.pos[0] > 1500:
            tmp_pads, _, _ = walk_and_enter(jp_gen, hdr, pads, [(2671, -1689, -2662)], 7, 1, goal_area=1)
        elif sj.pos[0] < -2000 and sj.pos[2] < 0:
            tmp_pads, _, _ = walk_and_enter(jp_gen, hdr, pads, [(-2905, -1177, -750)], 8, 1, goal_area=1)
        else:
            tmp_pads, _, _ = walk_and_enter(jp_gen, hdr, pads, WPS_TO_HMC_FROM_DOOR62, 7, 1, goal_area=1)
        if tmp_pads:
            tmp_p = os.path.join(OUT_DIR, "tmp_bsmt_exit.m64"); C.save_m64(tmp_p, hdr, tmp_pads)
            lpads, st_l, lvl_l = settle_state(jp_gen, hdr, tmp_p, want_exit_course=True)
            if lvl_l == (6, 1):
                lpath = os.path.join(OUT_DIR, f"ckpt_{st_l}star_lobby_ret.m64")
                C.save_m64(lpath, hdr, lpads)
                cur = ensure_upstairs_2f(jp_gen, hdr, lpath)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [BACK IN 6.2 UPSTAIRS!!] {st}★ at {lvl} -> {cur}", flush=True)

    # =========================================================================
    # 4. SL:100c & SL:S5 (SL 7/7!)
    # =========================================================================
    if "100c" in miss.get("SL", []) and lvl == (6, 2):
        print("\n=== 4A. SL:100c (Pre-div splice coin100_sl_jp_v8 + Drop-2 --guide-m64!) ===", flush=True)
        w = os.path.join(OUT_DIR, "blitz_05a_sl_100c")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_SL", 10, 1, w, goal_area=1, minutes=0.75)
        if epads:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_sl_jp_v8/best.m64")
            sp = os.path.join(w, "sl_splice.m64")
            _, d_spawn, k_keep, won = splice_pre_divergence(jp_gen, hdr, epads, donor, 10, sp, cushion=25)
            if won:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, sp, want_exit_course=True)
            else:
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_sl_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
                out = run_atlas_guided(sp, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=d_spawn + max(0, k_keep - 30), guide_to=(os.path.getsize(donor) - 1024) // 4)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                    if lvl1 != (6, 2):
                        fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                else:
                    fp, st1, lvl1 = None, st, None
            if fp and st1 >= st + 1:
                cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_sl100c.m64")
                C.save_m64(cur, hdr, fp)
                cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!!] SL:100c -> {st}★ at {lvl} SL_miss={miss.get('SL',[])} -> {cur}", flush=True)

    if "S5" in miss.get("SL", []) and lvl == (6, 2):
        print("\n=== 4B. SL:S5 (8 Red Coins — Drop-2 --guide-m64 US V081 + OSS_SELECT=route!) ===", flush=True)
        w = os.path.join(OUT_DIR, "blitz_05b_sl_s5")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_SL", 10, 5, w, goal_area=1, minutes=0.75)
        if epads:
            v81 = visits[81]
            a = build_visit_atlas(
                {"Course_SL"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=25.0, mission_star=0.0,
                dw_extra={"RedCoin::Next": 75.0, "RedCoin::Chain2": 45.0, "Mission::ReachRedCoinStar": 95.0, "Shell::*": 55.0},
                stage_patch={"Course_SL": {"key_red_coins": True, "key_red_coin_mask": True, "red_coin_star": 4}},
                keep_children={"Course_SL": {"SLStar"}},
            )
            out = run_atlas_guided(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, guide_m64=C.US_M64, guide_rom=C.US_ROM, guide_from=v81["entry_frame"], guide_to=v81["exit_frame"])
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_sls5.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] SL:S5 -> {st}★ at {lvl} (SL 7/7 COMPLETE!) -> {cur}", flush=True)

    # =========================================================================
    # 5. THI:100c & THI:S3 (THI 7/7!)
    # =========================================================================
    if "100c" in miss.get("THI", []) and lvl == (6, 2):
        print("\n=== 5A. THI:100c (Pre-div splice coin100_thi_jp_v2 + Drop-2 --guide-m64!) ===", flush=True)
        w = os.path.join(OUT_DIR, "blitz_06a_thi_100c")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_THI_Tiny", 13, 2, w, goal_area=2, minutes=0.75)
        if epads:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_thi_jp_v2/thi_82star.m64")
            sp = os.path.join(w, "thi_splice.m64")
            _, d_spawn, k_keep, won = splice_pre_divergence(jp_gen, hdr, epads, donor, 13, sp, cushion=25)
            if won:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, sp, want_exit_course=True)
            else:
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_thi_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
                out = run_atlas_guided(sp, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=d_spawn + max(0, k_keep - 30), guide_to=(os.path.getsize(donor) - 1024) // 4)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                    if lvl1 != (6, 2):
                        fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                else:
                    fp, st1, lvl1 = None, st, None
            if fp and st1 >= st + 1:
                cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_thi100c.m64")
                C.save_m64(cur, hdr, fp)
                cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!!] THI:100c -> {st}★ at {lvl} THI_miss={miss.get('THI',[])} -> {cur}", flush=True)

    if "S3" in miss.get("THI", []) and lvl == (6, 2):
        print("\n=== 5B. THI:S3 (Koopa Race — Drop-2 --guide-m64 US V077 + #149 npc.rs!) ===", flush=True)
        w = os.path.join(OUT_DIR, "blitz_06b_thi_s3")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_THI_Huge", 13, 3, w, goal_area=1, minutes=0.75)
        if epads:
            v77 = visits[77]
            a = build_visit_atlas(
                {"Course_THI_Huge"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=25.0, mission_star=0.0,
                dw_extra={"Npc::Talk": 85.0, "KoopaRace::*": 95.0, "KoopaRace::Finish": 95.0},
                keep_children={"Course_THI_Huge": {"THIKoopaTalk", "THIKoopaRace", "THIKoopaClaim", "THIHugeStar"}},
            )
            out = run_atlas_guided(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, guide_m64=C.US_M64, guide_rom=C.US_ROM, guide_from=v77["entry_frame"], guide_to=v77["exit_frame"])
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_this3.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] THI:S3 -> {st}★ at {lvl} (THI 7/7 COMPLETE!) -> {cur}", flush=True)

    print(f"\n=== BLITZ SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
