#!/usr/bin/env python3
"""Donor-assisted #149 Basement + Lobby sweep (99★ -> 103★):
  1. SSL:S6 (99 -> 100★): Replay coin100_ssl_jp_57c_in_tophole_seed.m64 (8.1 -> 8.2 Top Hole (0,5500,256) in 0.5s!)
                          -> #149 Course_SSL_Pyramid (SSLSecrets + SSLPyramidSecrets + OBRRT_GEO=1) -> 100★!
  2. HMC:S2 (100 -> 101★): Replay coin100_hmc_jp_v7/best.m64 up to 5/8 red coins in 0.5s!
                          -> #149 Course_HMC (stripped HMCCap) for final 3 red coins + S2 -> 101★!
  3. Teleport 6.3 -> 6.1: Step right back into HMC pool (or SSL wall) -> Pause -> Exit Course -> 6.1 Lobby (0.5s)!
  4. JRB:S2 (101 -> 102★): @scout-5 verified 45s Eel recipe!
  5. JRB:S4 (102 -> 103★): #149 JRB ship waypoints + jrb_ship cannon!
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator
import jp_core as C
import castle_nav as N
from blitz_basement_lobby import apply_7310m_prefix
from pass1_helpers import (
    OBRRT_ROOT, OUT_DIR, STAR120_JP,
    inspect_m64, run_atlas_v2, build_visit_atlas, settle_state, walk_and_enter,
)

WPS_TO_HMC_FROM_SSL_EXIT = [
    (-2905, -1177, -2323), (-2500, -1177, -2868), (-1500, -1279, -2800),
    (-600, -1279, -2800), (120, -1279, -2250), (800, -1074, -2661),
    (1400, -1074, -2661), (1400, -1074, -1900), (2300, -1170, -2300),
    (3200, -1279, -2662), (2671, -1689, -2662),
]
WPS_TO_HMC_FROM_DOOR62 = [
    (-1100, -1074, 2100), (-1355, -1279, 2253), (-2400, -1279, 2253),
    (-3097, -1279, 1750), (-3097, -1279, 1100), (-2911, -1279, 450),
    (-1840, -1177, 450), (-1800, -1177, -1700), (-1350, -1177, -1741), (-1450, -1271, -2800),
] + WPS_TO_HMC_FROM_SSL_EXIT[3:]
WPS_LOBBY_TO_JRB = [
    (-300, 0, 500), (25, 0, 440), (508, 102, 317),
    (1088, 307, -210), (1600, 307, -300), (2800, 307, -350),
    (4655, 307, -430),
]


def replay_donor_to_condition(jp_gen, hdr, entry_pads, donor_m64, src_level, src_area, stop_fn, out_path):
    """Sync entry_pads with donor_m64's last entry into (src_level, src_area) and replay until stop_fn(sj)
    returns highest score (or immediately when stop_fn returns ('DONE', score))."""
    _, dpads = C.load_m64(donor_m64)
    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in entry_pads: gj.step_game(p)

    gd = jp_gen.create_game(); sd = C.FastState(gd, C.JP)
    d_start = None; in_tgt = False
    for i, p in enumerate(dpads):
        gd.step_game(p)
        now = (sd.level == src_level and sd.area == src_area and not sd.act_select)
        if now and not in_tgt:
            d_start = i + 1
        in_tgt = now
    if d_start is None:
        print(f"  [DONOR MISS] {donor_m64} never entered {src_level}.{src_area}", flush=True)
        return None, 0

    gd = jp_gen.create_game(); sd = C.FastState(gd, C.JP)
    for p in dpads[:d_start]: gd.step_game(p)
    out = list(entry_pads)
    while sj.action == sd.action and sj.action_timer < sd.action_timer:
        gj.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
    while sj.action == sd.action and sd.action_timer < sj.action_timer and d_start < len(dpads):
        gd.step_game(dpads[d_start]); d_start += 1
    print(f"  [DONOR SYNC] {os.path.basename(donor_m64)} d_start={d_start} dist={sj.pos_dist(sd):.2f}", flush=True)

    best_score = -1
    best_pads = None
    for p in dpads[d_start:]:
        gj.step_game(p); out.append(p)
        res = stop_fn(sj)
        if isinstance(res, tuple) and res[0] == "DONE":
            best_score = res[1]; best_pads = list(out); break
        if isinstance(res, (int, float)) and res > best_score:
            best_score = res; best_pads = list(out)
        if sj.level == 6:
            break
    if best_pads:
        C.save_m64(out_path, hdr, best_pads)
        gj2 = jp_gen.create_game(); sj2 = C.FastState(gj2, C.JP)
        for p in best_pads: gj2.step_game(p)
        print(f"  [DONOR LANDED] score={best_score} lvl={sj2.level}.{sj2.area} rc={sj2.red_coins} c={sj2.coins} pos=({sj2.pos[0]:.0f},{sj2.pos[1]:.0f},{sj2.pos[2]:.0f}) f={len(best_pads)}", flush=True)
        return best_pads, best_score
    return None, 0


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, us_pads = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]

    cur = os.path.join(OUT_DIR, "b103_unlocked_basement_99star.m64")
    for cand in ["ckpt_100star_ssls6.m64", "ckpt_101star_hmcs2.m64", "ckpt_102star_jrbs2.m64", "ckpt_103star_jrbs4.m64"]:
        p = os.path.join(OUT_DIR, cand)
        if os.path.exists(p):
            cur = p

    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
    print(f"START: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. SSL:S6 (99 -> 100★) — Donor Top-Hole entry (8.1 -> 8.2 (0,5500,256)) + #149 Course_SSL_Pyramid!
    # =========================================================================
    if "S6" in miss.get("SSL", []):
        print("\n=== STEP 1: SSL:S6 (Donor Top-Hole -> 8.2 (0,5500,256) -> #149 5 Secrets!) ===", flush=True)
        w1 = os.path.join(OUT_DIR, "p1_01c_ssl_s6_tophole")
        os.makedirs(w1, exist_ok=True)
        _, ssl_epads = C.load_m64(os.path.join(OUT_DIR, "nav_01_ssl_s6/ssl_act6_99star.m64"))
        tophole_seed = os.path.join(w1, "ssl_tophole_8_2.m64")
        donor_ssl = os.path.join(OBRRT_ROOT, "runs/coin100_ssl_jp_57c_in_tophole_seed.m64")
        th_pads, sc = replay_donor_to_condition(
            jp_gen, hdr, ssl_epads, donor_ssl, 8, 1,
            lambda s: ("DONE", 100) if (s.level == 8 and s.area == 2 and s.pos[1] > 4000) else (10 if s.level == 8 and s.area == 2 else 0),
            tophole_seed,
        )
        if th_pads and sc >= 100:
            a1 = build_visit_atlas(
                {"Course_SSL_Pyramid"}, os.path.join(w1, "atlas.json"),
                st, st + 1, hub=(6, 3),
                star_collect=85.0, mission_star=0.0,
                dw_extra={
                    "Secrets::Tour": 85.0,
                    "SecretTrigger::Touch": 70.0,
                    "Mission::ReachHiddenStar": 90.0,
                    "WarpFloor::Enter": 0.0,
                    "WarpHole::Enter": 0.0,
                },
                keep_children={"Course_SSL_Pyramid": {"SSLSecrets", "SSLPyramidSecrets", "SSLPyramidStar"}},
            )
            out1 = run_atlas_v2(tophole_seed, a1, os.path.join(w1, "solve"), f"stars:{st+1}", 2.0, use_gpu=True, use_geo=True)
            if out1:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out1)
                if st1 >= st + 1 and lvl1 == (6, 3):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ssls6.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] SSL:S6 -> {st}★ at {lvl} ({len(fp)}f)! SSL 7/7 COMPLETE -> {cur}", flush=True)

    # =========================================================================
    # 2. HMC:S2 (100 -> 101★) — Donor 5/8 red coins + #149 Course_HMC (stripped HMCCap)!
    # =========================================================================
    if "S2" in miss.get("HMC", []) and lvl == (6, 3):
        print("\n=== STEP 2: HMC:S2 (Donor 5/8 reds -> #149 Course_HMC stripped HMCCap!) ===", flush=True)
        w2 = os.path.join(OUT_DIR, "p1_02c_hmc_s2_donor")
        os.makedirs(w2, exist_ok=True)
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in pads: g.step_game(p)
        wps_hmc = WPS_TO_HMC_FROM_DOOR62 if sj.pos[2] > 0 else WPS_TO_HMC_FROM_SSL_EXIT
        hmc_pads, _, _ = walk_and_enter(jp_gen, hdr, pads, wps_hmc, 7, 2, goal_area=1)
        if hmc_pads:
            hmc_in = os.path.join(w2, "hmc_act2.m64")
            C.save_m64(hmc_in, hdr, hmc_pads)
            donor_hmc = os.path.join(OBRRT_ROOT, "runs/coin100_hmc_jp_v7/best.m64")
            hmc_5rc = os.path.join(w2, "hmc_donor_rc.m64")
            _, rc_sc = replay_donor_to_condition(
                jp_gen, hdr, hmc_pads, donor_hmc, 7, 1,
                lambda s: s.red_coins if s.level == 7 else -1,
                hmc_5rc,
            )
            seed2 = hmc_5rc if rc_sc >= 3 else hmc_in
            a2 = build_visit_atlas(
                {"Course_HMC"}, os.path.join(w2, "atlas.json"),
                st, st + 1, hub=(6, 3),
                star_collect=4.0, mission_star=0.0,
                dw_extra={
                    "Tech::FastExit": 0.0,
                    "Cap::*": 0.0,
                    "Object::Break": 0.0,
                    "Hmc::MetalSwitch": 0.0,
                    "Hmc::DriveCoin": 80.0,
                    "RedCoin::Ride": 70.0,
                    "RedCoin::Next": 70.0,
                    "RedCoin::Chain2": 45.0,
                    "Mission::ReachRedCoinStar": 95.0,
                    "Pole::Climb": 20.0,
                },
                stage_patch={
                    "Course_HMC": {
                        "directive_weights": {"Tech::FastExit": 0.0, "Star::Collect": 4.0},
                        "key_red_coins": True, "key_red_coin_mask": True, "red_coin_star": 1,
                    },
                },
                keep_children={"Course_HMC": {"HMCStar"}},
            )
            out2 = run_atlas_v2(seed2, a2, os.path.join(w2, "solve"), f"stars:{st+1}", 2.5, use_gpu=True, use_geo=True)
            if out2:
                fp, st2, lvl2 = settle_state(jp_gen, hdr, out2)
                if st2 >= st + 1 and lvl2 == (6, 3):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st2}star_hmcs2.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] HMC:S2 -> {st}★ at {lvl} ({len(fp)}f)! HMC 7/7 COMPLETE -> {cur}", flush=True)

    # =========================================================================
    # 3. Teleport 6.3 -> 6.1 Lobby (step straight into nearest pool/painting -> Exit Course!)
    # =========================================================================
    if lvl == (6, 3) and ("S2" in miss.get("JRB", []) or "S4" in miss.get("JRB", [])):
        print("\n=== STEP 3: Instant Teleport 6.3 Basement -> 6.1 Lobby ===", flush=True)
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in pads: g.step_game(p)
        if sj.pos[0] > 1500:
            # Right in front of HMC black pool! Step right in!
            tmp_pads, _, _ = walk_and_enter(jp_gen, hdr, pads, [(2671, -1689, -2662)], 7, 1, goal_area=1)
        else:
            # Right in front of SSL wall (or Door 62 -> HMC)!
            wps = WPS_TO_HMC_FROM_DOOR62 if sj.pos[2] > 0 else [(-2905, -1177, -1550), (-2905, -1177, -950)]
            tgt_lv = 7 if sj.pos[2] > 0 else 8
            tmp_pads, _, _ = walk_and_enter(jp_gen, hdr, pads, wps, tgt_lv, 1, goal_area=1, tol=90.0)
        if tmp_pads:
            tmp_path = os.path.join(OUT_DIR, "tmp_exit_to_lobby.m64")
            C.save_m64(tmp_path, hdr, tmp_pads)
            lpads, st_l, lvl_l = settle_state(jp_gen, hdr, tmp_path, want_exit_course=True)
            if lvl_l == (6, 1):
                cur = os.path.join(OUT_DIR, f"ckpt_{st_l}star_lobby.m64")
                C.save_m64(cur, hdr, lpads)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [TELEPORT OK] {st}★ in 6.1 Lobby ({len(lpads)}f) -> {cur}", flush=True)

    # =========================================================================
    # 4. JRB:S2 (Eel — @scout-5 verified 45s PASS!) -> 102★
    # =========================================================================
    if lvl == (6, 1) and "S2" in miss.get("JRB", []):
        print("\n=== STEP 4: JRB:S2 (Eel — @scout-5 verified 45s PASS!) ===", flush=True)
        w4 = os.path.join(OUT_DIR, "p1_04_jrb_s2")
        os.makedirs(w4, exist_ok=True)
        jrb2_pads, _, _ = walk_and_enter(jp_gen, hdr, pads, WPS_LOBBY_TO_JRB, 12, 2, goal_area=1)
        if jrb2_pads:
            jrb2_in = os.path.join(w4, "jrb_act2.m64")
            C.save_m64(jrb2_in, hdr, jrb2_pads)
            a4 = build_visit_atlas(
                {"Course_JRB"}, os.path.join(w4, "atlas.json"),
                st, st + 1, hub=(6, 1),
                star_collect=70.0, mission_star=0.0,
                dw_extra={"Eel::TouchTail": 70.0, "RedCoin::Next": 0.0, "RedCoin::Chain2": 0.0, "Mission::ReachRedCoinStar": 0.0},
            )
            out4 = run_atlas_v2(jrb2_in, a4, os.path.join(w4, "solve"), f"stars:{st+1}", 1.5, use_gpu=False, use_geo=False)
            if out4:
                fp, st4, lvl4 = settle_state(jp_gen, hdr, out4)
                if st4 >= st + 1 and lvl4 == (6, 1):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st4}star_jrbs2.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] JRB:S2 -> {st}★ at {lvl} ({len(fp)}f)! -> {cur}", flush=True)

    # =========================================================================
    # 5. JRB:S4 (Ship Red Coins — #149 ship waypoints + jrb_ship cannon!) -> 103★
    # =========================================================================
    if lvl == (6, 1) and "S4" in miss.get("JRB", []):
        print("\n=== STEP 5: JRB:S4 (Ship Red Coins — #149 ship waypoints + jrb_ship cannon!) ===", flush=True)
        w5 = os.path.join(OUT_DIR, "p1_05_jrb_s4")
        os.makedirs(w5, exist_ok=True)
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in pads: g.step_game(p)
        wps_jrb = [(4655, 307, -430)] if sj.pos[0] > 1800 else WPS_LOBBY_TO_JRB
        jrb4_pads, _, _ = walk_and_enter(jp_gen, hdr, pads, wps_jrb, 12, 4, goal_area=1)
        if jrb4_pads:
            jrb4_in = os.path.join(w5, "jrb_act4.m64")
            C.save_m64(jrb4_in, hdr, jrb4_pads)
            p62_path = os.path.join(w5, "jrb_v062_prefix.m64")
            _, _, _, rc62 = apply_7310m_prefix(jp_gen, hdr, jrb4_pads, us_pads, visits[62], stop_on_max_rc=True, out_path=p62_path)
            seed5 = p62_path if rc62 >= 2 else jrb4_in
            a5 = build_visit_atlas(
                {"Course_JRB", "Course_JRB_Ship"}, os.path.join(w5, "atlas.json"),
                st, st + 1, hub=(6, 1),
                star_collect=4.0, mission_star=0.0,
                dw_extra={"RedCoin::Next": 70.0, "RedCoin::Chain2": 50.0, "Mission::ReachRedCoinStar": 90.0, "Eel::TouchTail": 0.0, "Cannon::Enter": 45.0, "Cannon::Fire": 60.0},
                stage_patch={"Course_JRB": {"key_red_coins": True, "key_red_coin_mask": True, "red_coin_star": 3}},
            )
            out5 = run_atlas_v2(seed5, a5, os.path.join(w5, "solve"), f"stars:{st+1}", 2.0, use_gpu=False, use_geo=True)
            if out5:
                fp, st5, lvl5 = settle_state(jp_gen, hdr, out5)
                if st5 >= st + 1 and lvl5 == (6, 1):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st5}star_jrbs4.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] JRB:S4 -> {st}★ at {lvl} ({len(fp)}f)! JRB 7/7 COMPLETE -> {cur}", flush=True)

    print(f"\n=== SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
