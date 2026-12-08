#!/usr/bin/env python3
"""#174 --guide-m64 Auto-Grafting 3F + Basement Victory Lap + Finale (108★ -> 120★ + Bowser 3 Ending!):
  - 3F TTC (ALL 6 STARS — deterministic SLOW=0 / STOPPED=3 donors from @coin100-runner!):
      100c+S2 (SLOW=0), S6 (STOPPED=3), S1 (STOPPED=3), S5 (SLOW=0), S4 (SLOW=0)
  - 3F RR (S4, S6, 100c):
      S4 guided by pass1_upstairs/05_rr_s4 or US 7310M V096
      S6 guided by US 7310M V097/V099 (RR:S6)
      100c guided by JP coin100_rr_jp_95star.m64
  - Basement Victory Lap (HMC:S2 + SSL:S6):
      HMC:S2 guided by JP runs/old_star_opt/scout-5/v041_hmc_100c_s2_opt2.m64 (#158!)
      SSL:S6 guided by JP runs/old_star_opt/tas120-explorer/v057_opt.m64 (#164!)
  - Finale (119 -> 120★ + Grand Star Ending):
      V107 BitS:S1 guided by pass1_upstairs/06_bits* or US 7310M V107 -> stars:120@34.1
      V108 Bowser 3 guided by US 7310M V108 -> OSS_TRIAL_GOAL=ending -> runs/jp120_pass1_full.m64!
"""
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator
import jp_core as C
from pass1_helpers import (
    OBRRT_ROOT, OUT_DIR, STAR120_JP,
    inspect_m64, run_atlas_guided, run_atlas_v2,
    build_visit_atlas, build_coin100_atlas,
    settle_state, enter_course_hub_bridge, replay_jp_course_segment,
)
from clear_upstairs_2f import ensure_upstairs_2f
from clear_upstairs_3f_finale import nav_rr, nav_ttc
from guided_2f_sweep import find_jp_course_window


def replay_exact_window(jp_gen, hdr, entry_pads, donor_m64, d_start, target_level, want_stars=1, out_path=None):
    """Replay verbatim JP pads from exact spawn-synced donor frame (dist<5, same action & timer) onto entry_pads."""
    _, dpads = C.load_m64(donor_m64)
    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in entry_pads: gj.step_game(p)
    st0 = sj.stars

    gd = jp_gen.create_game(); sd = C.FastState(gd, C.JP)
    for p in dpads[:d_start]: gd.step_game(p)
    out = list(entry_pads)
    # Advance donor up to 60f until exact same spawn action (e.g. 0x1924) and pos_dist < 10.0!
    for _ in range(60):
        if sd.level == target_level and sd.action == sj.action and sj.pos_dist(sd) < 10.0:
            break
        if d_start >= len(dpads):
            break
        gd.step_game(dpads[d_start]); d_start += 1
    # Also if our entry_pads was still in 0x1300 fade, advance entry_pads until 0x1924!
    for _ in range(40):
        if sj.action == sd.action and sj.pos_dist(sd) < 10.0:
            break
        gj.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
    while sj.action == sd.action and sj.action_timer < sd.action_timer:
        gj.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
    while sj.action == sd.action and sd.action_timer < sj.action_timer and d_start < len(dpads):
        gd.step_game(dpads[d_start]); d_start += 1
    print(f"  [EXACT SYNC] {os.path.basename(donor_m64)}@{d_start} act=0x{sj.action:x}(t={sj.action_timer})/0x{sd.action:x}(t={sd.action_timer}) spd={sj.ttc_speed}/{sd.ttc_speed} dist={sj.pos_dist(sd):.2f}", flush=True)

    best_gain = 0
    best_pads = None
    for p in dpads[d_start:]:
        gj.step_game(p); out.append(p)
        gain = sj.stars - st0
        if gain > best_gain:
            best_gain = gain; best_pads = list(out)
        if gain >= want_stars and sj.level == 6 and not sj.busy() and not sj.in_save_menu():
            best_pads = list(out); break
        if sj.level == 6 and gain == 0:
            break
    if best_pads and out_path:
        C.save_m64(out_path, hdr, best_pads)
    print(f"  [EXACT RESULT] +{best_gain}★ (want {want_stars}) end_lvl={sj.level}.{sj.area} f={len(best_pads or out)}", flush=True)
    return best_pads, best_gain


def bridge_lobby_to_basement(jp_gen, hdr, cur):
    _, pads, st, lvl, _, _, _, _, _ = inspect_m64(jp_gen, cur)
    if lvl == (6, 3):
        return cur
    w = os.path.join(OUT_DIR, f"p1_bridge_to_6_3_{st}star")
    d = json.load(open(STAR120_JP))
    d["atlas"]["children"] = [ch for ch in d["atlas"]["children"] if ch["name"] in {"Busy", "Dialog", "SaveMenu", "ActSelect", "Lobby_0to33", "Basement_33to74"}]
    d["config"]["directive_weights"]["KeyDoor::*"] = 95.0
    d["config"]["directive_weights"]["Door::Enter"] = 12.0
    for ch in d["atlas"]["children"]:
        if ch.get("kind") == "Stage":
            ch["params"]["min_stars"] = st; ch["params"]["max_stars"] = st
            if ch["name"] == "Basement_33to74": ch["params"]["stage_bonus"] = 400
    os.makedirs(w, exist_ok=True)
    a = os.path.join(w, "atlas.json"); json.dump(d, open(a, "w"))
    out = run_atlas_v2(cur, a, os.path.join(w, "solve"), f"stars:{st}@6.3", 1.0, use_gpu=False, use_geo=False)
    if out:
        fp, st_b, lvl_b = settle_state(jp_gen, hdr, out)
        if lvl_b == (6, 3):
            out_m64 = os.path.join(OUT_DIR, f"ckpt_{st_b}star_basement.m64")
            C.save_m64(out_m64, hdr, fp)
            return out_m64
    return cur


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, _ = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]

    cur = sys.argv[1]
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
    print(f"START GUIDED 3F+BASEMENT+FINALE: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. ALL 6 TTC STARS — Deterministic @coin100-runner JP donors (verbatim + --guide-m64!)
    # =========================================================================
    ttc_plan = [
        ("100c", 6, 0, "runs/coin100_ttc_jp_100star.m64", 142677, 150460, True),
        ("S6",   6, 3, "runs/pass1_upstairs/01_ttc_s6.m64", 150687, 152978, False),
        ("S1",   1, 3, "runs/pass1_upstairs/02_ttc_s1.m64", 153205, 154580, False),
        ("S5",   5, 0, "runs/pass1_upstairs/03_ttc_s5.m64", 154823, 159005, False),
        ("S4",   4, 0, "runs/pass1_upstairs/04_ttc_s4.m64", 159248, 167086, False),
    ]
    for tag, act_num, spd, donor_rel, g0, g1, is_100c in ttc_plan:
        if tag not in miss.get("TTC", []) or lvl != (6, 2):
            continue
        donor = os.path.join(OBRRT_ROOT, donor_rel)
        if not os.path.exists(donor):
            continue
        want = (1 + int("S2" in miss.get("TTC", []))) if is_100c else 1
        print(f"\n=== G3F-TTC:{tag} (spd={spd}, donor={os.path.basename(donor)}[{g0}:{g1}], want +{want}★) ===", flush=True)
        w = os.path.join(OUT_DIR, f"g3f_ttc_{tag.lower()}")
        epads, ep = nav_ttc(jp_gen, hdr, cur, act_num, desired_speed=spd, work_dir=w)
        if not epads:
            continue
        dp = os.path.join(w, "exact_replay.m64")
        rpads, gain = replay_exact_window(jp_gen, hdr, epads, donor, g0, 14, want_stars=want, out_path=dp)
        if gain >= 1:
            fp, st1, lvl1 = settle_state(jp_gen, hdr, dp, want_exit_course=False)
            if lvl1 != (6, 2):
                fp, st1, lvl1 = settle_state(jp_gen, hdr, dp, want_exit_course=True)
            if st1 >= st + 1:
                cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ttc{tag.lower()}.m64")
                C.save_m64(cur, hdr, fp)
                cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!! EXACT] TTC:{tag} -> {st}★ at {lvl}, TTC miss={miss.get('TTC',[])} -> {cur}", flush=True)
                continue
        # Fallback: #174 --guide-m64 auto-grafting from exact JP donor!
        if is_100c:
            a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_ttc_jp.json"), os.path.join(w, "atlas.json"), st, st + want, hub=(6, 2))
        else:
            a = build_visit_atlas({"Course_TTC"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2), star_collect=15.0, mission_star=10.0, keep_children={"Course_TTC": {"TTCStar"}})
        out = run_atlas_guided(ep, a, os.path.join(w, "solve"), f"stars:{st+want}", 2.0, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=max(0, g0 - 15), guide_to=g1)
        if not out and want > 1:
            out = run_atlas_guided(ep, a, os.path.join(w, "solve_1"), f"stars:{st+1}", 1.5, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=max(0, g0 - 15), guide_to=g1)
        if out:
            fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
            if lvl1 != (6, 2):
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
            if st1 >= st + 1:
                cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ttc{tag.lower()}.m64")
                C.save_m64(cur, hdr, fp)
                cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!! GUIDED] TTC:{tag} -> {st}★ at {lvl}, TTC miss={miss.get('TTC',[])} -> {cur}", flush=True)

    # =========================================================================
    # 2. RR: S4, S6, 100c — Guided by pass1_upstairs/05_rr_s4 (if ready), US 7310M, & coin100_rr_jp_95star!
    # =========================================================================
    if "S4" in miss.get("RR", []) and lvl == (6, 2):
        print("\n=== G3F-RR:S4 (Swingin' in the Breeze) ===", flush=True)
        w = os.path.join(OUT_DIR, "g3f_rr_s4")
        epads, ep = nav_rr(jp_gen, hdr, cur, 4, w)
        if epads:
            rr_donor = os.path.join(OBRRT_ROOT, "runs/pass1_upstairs/05_rr_s4.m64")
            if os.path.exists(rr_donor):
                g0, g1 = find_jp_course_window(jp_gen, rr_donor, 15)
                gm, gr = rr_donor, C.JP_ROM
            else:
                v96 = visits[96]
                gm, gr, g0, g1 = C.US_M64, C.US_ROM, v96["entry_frame"], v96["exit_frame"]
            a = build_visit_atlas(
                {"Course_RR"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=15.0, mission_star=0.0,
                dw_extra={"RrSwing::Cross": 70.0, "RrCarpet::Ride": 40.0, "RrTriangles::Climb": 40.0, "Object::Break": 35.0},
                keep_children={"Course_RR": {"RRCarpetStart", "RRCarpetHub", "RRSwingPendulum", "RRStar"}},
            )
            out = run_atlas_guided(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, guide_m64=gm, guide_rom=gr, guide_from=g0, guide_to=g1)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rrs4.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] RR:S4 -> {st}★ at {lvl} -> {cur}", flush=True)

    if "S6" in miss.get("RR", []) and lvl == (6, 2):
        print("\n=== G3F-RR:S6 (Somewhere Over the Rainbow — Guided by US 7310M V098/V099!) ===", flush=True)
        w = os.path.join(OUT_DIR, "g3f_rr_s6")
        epads, ep = nav_rr(jp_gen, hdr, cur, 6, w)
        if epads:
            # Find which US visit collects RR:S6 (V098 or V099)
            v_rr6 = visits[98]
            a = build_visit_atlas(
                {"Course_RR"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=15.0, mission_star=0.0,
                dw_extra={"Npc::Talk": 65.0, "Cannon::Enter": 65.0, "Cannon::Fire": 75.0, "RrCarpet::Ride": 45.0, "Object::Break": 35.0},
                keep_children={"Course_RR": {"RRCarpetStart", "RRCarpetHub", "RRCruiser", "RRCannonFire", "RRStar"}},
            )
            out = run_atlas_guided(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.5, guide_m64=C.US_M64, guide_rom=C.US_ROM, guide_from=v_rr6["entry_frame"], guide_to=visits[99]["exit_frame"])
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rrs6.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] RR:S6 -> {st}★ at {lvl} -> {cur}", flush=True)

    if "100c" in miss.get("RR", []) and lvl == (6, 2):
        print("\n=== G3F-RR:100c (Guided by JP runs/coin100_rr_jp_95star.m64!) ===", flush=True)
        w = os.path.join(OUT_DIR, "g3f_rr_100c")
        epads, ep = nav_rr(jp_gen, hdr, cur, 1, w)
        if epads:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_rr_jp_95star.m64")
            g0, g1 = find_jp_course_window(jp_gen, donor, 15)
            dp = os.path.join(w, "donor_replay.m64")
            _, gain, _, _, _ = replay_jp_course_segment(jp_gen, hdr, epads, donor, 15, want_stars=1, out_path=dp)
            if gain >= 1:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, dp, want_exit_course=True)
                if st1 >= st + 1:
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rr100c.m64")
                    C.save_m64(cur, hdr, fp)
                    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!! DONOR] RR:100c -> {st}★ at {lvl} -> {cur}", flush=True)
            if "100c" in miss.get("RR", []):
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_rr_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
                out = run_atlas_guided(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.5, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=g0, guide_to=g1)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                    if st1 >= st + 1:
                        cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rr100c.m64")
                        C.save_m64(cur, hdr, fp)
                        cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                        _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                        print(f"  [WIN!! GUIDED] RR:100c -> {st}★ at {lvl} -> {cur}", flush=True)

    # =========================================================================
    # 3. BASEMENT VICTORY LAP (HMC:S2 + SSL:S6) — Guided by #158 scout-5 & #164 tas120-explorer!
    # =========================================================================
    if ("S2" in miss.get("HMC", []) or "S6" in miss.get("SSL", [])) and lvl == (6, 2):
        print("\n=== G-BASEMENT: Quick Teleport 6.2 -> 6.1 -> 6.3 Basement ===", flush=True)
        w_tp = os.path.join(OUT_DIR, "g_tp_to_lobby")
        _, ep_tp = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_WDW", 11, 1, w_tp, goal_area=1, minutes=0.75)
        if ep_tp:
            lpads, st_l, lvl_l = settle_state(jp_gen, hdr, ep_tp, want_exit_course=True)
            if lvl_l == (6, 1):
                lpath = os.path.join(OUT_DIR, f"ckpt_{st_l}star_lobby_for_bsmt.m64")
                C.save_m64(lpath, hdr, lpads)
                cur = bridge_lobby_to_basement(jp_gen, hdr, lpath)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)

    if "S2" in miss.get("HMC", []) and lvl == (6, 3):
        print("\n=== G-BASEMENT-1: HMC:S2 (Guided by #158 scout-5 v041_hmc_100c_s2_opt2.m64!) ===", flush=True)
        w = os.path.join(OUT_DIR, "g_bsmt_hmc_s2")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Basement_33to74", "Course_HMC", 7, 2, w, goal_area=1, minutes=0.75)
        if ep:
            donor = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5/v041_hmc_100c_s2_opt2.m64")
            a = build_visit_atlas(
                {"Course_HMC"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 3),
                star_collect=15.0, mission_star=0.0,
                dw_extra={"Tech::FastExit": 0.0, "Cap::*": 0.0, "Hmc::MetalSwitch": 0.0, "Hmc::DriveCoin": 80.0, "RedCoin::Ride": 70.0, "RedCoin::Next": 75.0, "Mission::ReachRedCoinStar": 95.0},
                stage_patch={"Course_HMC": {"directive_weights": {"Tech::FastExit": 0.0, "Star::Collect": 15.0}, "key_red_coins": True, "key_red_coin_mask": True, "red_coin_star": 1}},
                keep_children={"Course_HMC": {"HMCStar"}},
            )
            out = run_atlas_guided(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=75500, guide_to=81780)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 3):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_hmcs2.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] HMC:S2 -> {st}★ at {lvl} (HMC 7/7 COMPLETE!) -> {cur}", flush=True)

    if "S6" in miss.get("SSL", []) and lvl == (6, 3):
        print("\n=== G-BASEMENT-2: SSL:S6 (Guided by #164 tas120-explorer v057_opt.m64!) ===", flush=True)
        w = os.path.join(OUT_DIR, "g_bsmt_ssl_s6")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Basement_33to74", "Course_SSL", 8, 6, w, goal_area=1, minutes=0.75)
        if ep:
            donor = os.path.join(OBRRT_ROOT, "runs/old_star_opt/tas120-explorer/v057_opt.m64")
            a = build_visit_atlas(
                {"Course_SSL", "Course_SSL_Pyramid"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 3),
                star_collect=60.0, mission_star=0.0,
                dw_extra={"Pyramid::TopHole": 95.0, "PyramidPillar::*": 85.0, "Secrets::Tour": 90.0, "SecretTrigger::Touch": 85.0, "Mission::ReachHiddenStar": 95.0, "Cannon::*": 0.0, "Npc::Talk": 0.0, "WarpFloor::Enter": 0.0, "WarpHole::Enter": 0.0},
                keep_children={"Course_SSL": {"SSLPillars", "SSLCap"}, "Course_SSL_Pyramid": {"SSLSecrets", "SSLPyramidSecrets", "SSLPyramidStar"}},
            )
            out = run_atlas_guided(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=104400, guide_to=112136)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 3):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ssls6.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] SSL:S6 -> {st}★ at {lvl} (SSL 7/7 COMPLETE!) -> {cur}", flush=True)

    # Return 6.3 -> 6.1 -> 6.2 Upstairs for Finale!
    if lvl == (6, 3) and st >= 119:
        w_tp2 = os.path.join(OUT_DIR, "g_tp_bsmt_to_lobby")
        _, ep_tp2 = enter_course_hub_bridge(jp_gen, hdr, cur, "Basement_33to74", "Course_SSL", 8, 1, w_tp2, goal_area=1, minutes=0.75)
        if ep_tp2:
            lpads, st_l, lvl_l = settle_state(jp_gen, hdr, ep_tp2, want_exit_course=True)
            if lvl_l == (6, 1):
                lpath = os.path.join(OUT_DIR, f"ckpt_{st_l}star_lobby_finale.m64")
                C.save_m64(lpath, hdr, lpads)
                cur = ensure_upstairs_2f(jp_gen, hdr, lpath)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)

    # =========================================================================
    # 4. FINALE: V107 BitS:S1 (119 -> 120★ @ 34.1) + V108 Bowser 3 Grand Star Ending!
    # =========================================================================
    if st == 119 and lvl == (6, 2):
        print("\n=== FINALE-1: V107 BitS:S1 (119 -> 120★ @ 34.1 — Guided by US 7310M V107!) ===", flush=True)
        w = os.path.join(OUT_DIR, "g_finale_bits")
        _, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_118to120", "Course_BitS", 21, 1, w, goal_area=1, minutes=1.0)
        if ep:
            d = json.load(open(STAR120_JP))
            d["atlas"]["children"] = [ch for ch in d["atlas"]["children"] if ch["name"] in {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_BitS", "Bowser3"}]
            for ch in d["atlas"]["children"]:
                if ch["name"] == "Course_BitS":
                    ch["params"]["min_stars"] = 119; ch["params"]["max_stars"] = 120
            a_bits = os.path.join(w, "atlas.json"); json.dump(d, open(a_bits, "w"))
            bits_donors = sorted(glob.glob(os.path.join(OBRRT_ROOT, "runs/pass1_upstairs/*bits*.m64")))
            if bits_donors:
                gm, gr = bits_donors[-1], C.JP_ROM
                g0, g1 = find_jp_course_window(jp_gen, gm, 21)
            else:
                v107 = visits[107]
                gm, gr, g0, g1 = C.US_M64, C.US_ROM, v107["entry_frame"], v107["exit_frame"]
            out = run_atlas_guided(ep, a_bits, os.path.join(w, "solve"), "stars:120@34.1", 3.0, guide_m64=gm, guide_rom=gr, guide_from=g0, guide_to=g1)
            if out:
                cur = os.path.join(OUT_DIR, "ckpt_120star_bowser3_arena.m64")
                _, bpads = C.load_m64(out); C.save_m64(cur, hdr, bpads)
                print(f"  [WIN!! 120★!!] BitS:S1 -> 34.1 Bowser 3 Arena ({len(bpads)}f) -> {cur}", flush=True)

                print("\n=== FINALE-2: V108 Bowser 3 -> Grand Star Ending! ===", flush=True)
                wb3 = os.path.join(OUT_DIR, "g_finale_bowser3")
                os.makedirs(wb3, exist_ok=True)
                d3 = json.load(open(STAR120_JP))
                d3["atlas"]["children"] = [ch for ch in d3["atlas"]["children"] if ch["name"] in {"Busy", "Dialog", "SaveMenu", "ActSelect", "Bowser3"}]
                a_b3 = os.path.join(wb3, "atlas.json"); json.dump(d3, open(a_b3, "w"))
                v108 = visits[108]
                out_end = run_atlas_guided(cur, a_b3, os.path.join(wb3, "solve"), "ending", 1.5, guide_m64=C.US_M64, guide_rom=C.US_ROM, guide_from=v108["entry_frame"], guide_to=v108["exit_frame"])
                if not out_end:
                    out_end = run_atlas_v2(cur, a_b3, os.path.join(wb3, "solve_exp"), "ending", 1.5, use_gpu=True, use_geo=False)
                if out_end:
                    _, epads_end = C.load_m64(out_end)
                    final_p1 = os.path.join(OBRRT_ROOT, "runs/jp120_pass1_full.m64")
                    final_cont = os.path.join(OBRRT_ROOT, "tools/jp_port/7310M-120star-jp-continuous.m64")
                    C.save_m64(final_p1, hdr, epads_end)
                    C.save_m64(final_cont, hdr, epads_end)
                    print(f"  [GRAND STAR ENDING!!] 120★ + Bowser 3 COMPLETE ({len(epads_end)}f) -> {final_p1}!", flush=True)

    print(f"\n=== 3F+BASEMENT+FINALE SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
