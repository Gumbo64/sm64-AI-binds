#!/usr/bin/env python3
"""Clear ALL 3F Upstairs + Finale stars monotonically -> 120★ + Bowser 3 Grand Star Ending!
  - RR:  S4 (Swing), S6 (Rainbow Cannon), 100c (@coin100-runner donor + coin100_rr_jp.json)
  - TTC: 100c+companion + S1, S2, S5, S6 on STOPPED (3), S4 (Thwomp) on FAST (1)
  - Finale: V107 BitS:S1 (7310M rel=525 3/8 reds prefix + #149 Course_BitS -> 120★ @ 34.1)
          + V108 Bowser 3 (#149 OSS_TRIAL_GOAL=ending -> Peach Ending / Credits!)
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
    inspect_m64, run_atlas_v2, build_visit_atlas, build_coin100_atlas,
    settle_state, walk_and_enter, walk_lobby_to_upstairs,
    replay_jp_course_segment, enter_course_hub_bridge,
)

# 3F waypoints from castle_waypoints.json
WPS_3F_RR_TO_TTC_FRONT = [
    (-2805, 2970, 5886), (-2392, 2846, 6057), (-1894, 2331, 6291),
    (-1367, 2283, 6567), (-837, 2253, 6867), (-332, 2766, 7147),
]
WPS_3F_TTC_TO_RR = [
    (-837, 2253, 6867), (-1367, 2283, 6567), (-1894, 2331, 6291),
    (-2392, 2846, 6057), (-2805, 2970, 5886), (-3431, 2816, 5834),
]
WPS_3F_TTC_TO_BITS = [
    (-205, 2253, 6500), (-205, 2970, 5500), (-205, 3174, 4200),
    (-205, 3174, 3642), (-205, 3174, 2812), (-261, 3226, 2456),
    (-339, 3507, 1886), (-480, 5018, -1826), (-267, 4813, -3402),
]


def ensure_upstairs(jp_gen, hdr, cur):
    _, pads, st, lvl, _, _, _, _, _ = inspect_m64(jp_gen, cur)
    if lvl == (6, 1):
        up_pads, st_u = walk_lobby_to_upstairs(jp_gen, hdr, pads)
        if up_pads:
            cur = os.path.join(OUT_DIR, f"ckpt_{st_u}star_upstairs.m64")
            C.save_m64(cur, hdr, up_pads)
            return cur
    return cur


def nav_rr(jp_gen, hdr, cur, target_act, work_dir):
    _, pads, st, lvl, _, _, _, _, _ = inspect_m64(jp_gen, cur)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)
    if sj.pos[1] >= 2100:
        wps = [(-3431, 2816, 5834)] if sj.pos[0] < -2500 else WPS_3F_TTC_TO_RR
        epads, _, _ = walk_and_enter(jp_gen, hdr, pads, wps, 15, target_act, goal_area=1)
        if epads:
            os.makedirs(work_dir, exist_ok=True)
            ep = os.path.join(work_dir, "course_entry.m64")
            C.save_m64(ep, hdr, epads)
            return epads, ep
    # #149 added Painting::Enter("rr") at [-3513,2816,5784] + Tech::Climb3F!
    return enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_RR", 15, target_act, work_dir, goal_area=1, minutes=1.0)


def nav_ttc(jp_gen, hdr, cur, target_act, desired_speed, work_dir):
    """Walk to front of TTC clock in 6.2 3F, then sweep neutral wait frames until exact gTTCSpeedSetting!
    (0=SLOW, 1=FAST, 2=RANDOM, 3=STOPPED)."""
    _, pads, st, lvl, _, _, _, _, _ = inspect_m64(jp_gen, cur)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)
    pre_pads = list(pads)
    if sj.pos[1] >= 2100:
        # Walk to (-332, 2766, 7147) right in front of TTC clock
        if sj.pos[0] < -1800:
            for tx, ty, tz in WPS_3F_RR_TO_TTC_FRONT:
                N.steer_to_point(g, sj, pre_pads, tx, ty, tz, tol=160.0, max_frames=260, stop_level=14)
        else:
            N.steer_to_point(g, sj, pre_pads, -332.0, 2766.0, 7147.0, tol=180.0, max_frames=260, stop_level=14)
        if sj.level == 14:
            # Already walked in — check if we happened to get desired_speed, else retry from earlier
            ok = N.finish_act_select_in_place(g, sj, pre_pads, 14, target_act, goal_area=1)
            if ok and sj.ttc_speed == desired_speed:
                os.makedirs(work_dir, exist_ok=True)
                ep = os.path.join(work_dir, "course_entry.m64")
                C.save_m64(ep, hdr, pre_pads)
                return pre_pads, ep
        else:
            out, act, spd = N.enter_ttc_at_speed(jp_gen, hdr, pre_pads, target_act, desired_speed=desired_speed, max_wait=720)
            if out:
                os.makedirs(work_dir, exist_ok=True)
                ep = os.path.join(work_dir, "course_entry.m64")
                C.save_m64(ep, hdr, out)
                print(f"  [TTC ENTER] act={act} ttc_speed={spd} (want {desired_speed}) f={len(out)}", flush=True)
                return out, ep
    # Fallback: hub bridge to TTC, then trim 20f before clock & dial speed!
    epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_TTC", 14, target_act, work_dir, goal_area=1, minutes=1.0)
    if epads:
        # Find frame just before entering level 14 and dial desired_speed
        g2 = jp_gen.create_game(); sj2 = C.FastState(g2, C.JP)
        pre_cut = None
        for i, p in enumerate(epads):
            g2.step_game(p)
            if sj2.level == 14:
                pre_cut = max(len(pads), i - 45)
                break
        if pre_cut:
            out, act, spd = N.enter_ttc_at_speed(jp_gen, hdr, epads[:pre_cut], target_act, desired_speed=desired_speed, max_wait=720)
            if out:
                C.save_m64(ep, hdr, out)
                print(f"  [TTC BRIDGE+DIAL] act={act} ttc_speed={spd} (want {desired_speed}) f={len(out)}", flush=True)
                return out, ep
    return epads, ep


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, us_pads = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]

    cur = sys.argv[1]
    cur = ensure_upstairs(jp_gen, hdr, cur)
    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
    print(f"START 3F+FINALE: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. RR: S4 (Swing), S6 (Rainbow Cannon), 100c
    # =========================================================================
    if "S4" in miss.get("RR", []) and lvl == (6, 2):
        print("\n=== 3F-1: RR:S4 (Swingin' in the Breeze — #149 Route::Swing + V096 prefix) ===", flush=True)
        w = os.path.join(OUT_DIR, "p1_3f_01_rr_s4")
        epads, ep = nav_rr(jp_gen, hdr, cur, 4, w)
        if epads:
            # Try V096 prefix (rel=195) if clean
            p96 = os.path.join(w, "v096_prefix.m64")
            apply_7310m_prefix(jp_gen, hdr, epads, us_pads, visits[96], max_rel=195, out_path=p96)
            seed = p96 if os.path.exists(p96) else ep
            a = build_visit_atlas(
                {"Course_RR"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=4.0, mission_star=0.0,
                dw_extra={"RrSwing::Cross": 65.0, "RrCarpet::Ride": 35.0, "RrTriangles::Climb": 35.0, "Object::Break": 35.0},
                keep_children={"Course_RR": {"RRCarpetStart", "RRCarpetHub", "RRSwingPendulum", "RRStar"}},
            )
            out = run_atlas_v2(seed, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.5, use_gpu=True, use_geo=True)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rrs4.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] RR:S4 -> {st}★ at {lvl} -> {cur}", flush=True)

    if "S6" in miss.get("RR", []) and lvl == (6, 2):
        print("\n=== 3F-2: RR:S6 (Somewhere Over the Rainbow — #149 Busy=7 cannon + Buddy 30.0!) ===", flush=True)
        w = os.path.join(OUT_DIR, "p1_3f_02_rr_s6")
        epads, ep = nav_rr(jp_gen, hdr, cur, 6, w)
        if epads:
            a = build_visit_atlas(
                {"Course_RR"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=4.0, mission_star=0.0,
                dw_extra={"Npc::Talk": 60.0, "Cannon::Enter": 60.0, "Cannon::Fire": 70.0, "RrCarpet::Ride": 45.0, "Object::Break": 35.0},
                keep_children={"Course_RR": {"RRCarpetStart", "RRCarpetHub", "RRCruiser", "RRCannonFire", "RRStar"}},
            )
            out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 3.0, use_gpu=True, use_geo=True)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rrs6.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] RR:S6 -> {st}★ at {lvl} -> {cur}", flush=True)

    if "100c" in miss.get("RR", []) and lvl == (6, 2):
        print("\n=== 3F-3: RR:100c (@coin100-runner donor + coin100_rr_jp.json) ===", flush=True)
        w = os.path.join(OUT_DIR, "p1_3f_03_rr_100c")
        epads, ep = nav_rr(jp_gen, hdr, cur, 1, w)
        if epads:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_rr_jp_95star.m64")
            dp_path = os.path.join(w, "donor_replay.m64")
            _, gain, max_c, _, _ = replay_jp_course_segment(jp_gen, hdr, epads, donor, 15, want_stars=1, out_path=dp_path)
            if gain >= 1:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, dp_path, want_exit_course=True)
                if st1 >= st + 1:
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rr100c.m64")
                    C.save_m64(cur, hdr, fp)
                    cur = ensure_upstairs(jp_gen, hdr, cur)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!! DONOR] RR:100c -> {st}★ at {lvl} (RR 7/7 COMPLETE!) -> {cur}", flush=True)
            if "100c" in miss.get("RR", []):
                seed = dp_path if max_c >= 30 else ep
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_rr_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
                out = run_atlas_v2(seed, a, os.path.join(w, "solve"), f"stars:{st+1}", 3.0, use_gpu=True, use_geo=True)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                    if st1 >= st + 1:
                        cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rr100c.m64")
                        C.save_m64(cur, hdr, fp)
                        cur = ensure_upstairs(jp_gen, hdr, cur)
                        _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                        print(f"  [WIN!! ATLAS] RR:100c -> {st}★ at {lvl} -> {cur}", flush=True)

    # =========================================================================
    # 2. TTC: 100c+S2 verbatim donor (@coin100-runner SLOW=0!), S1/S5/S6 STOPPED (3), S4 FAST (1)!
    # =========================================================================
    if "100c" in miss.get("TTC", []) and lvl == (6, 2):
        print("\n=== 3F-4: TTC:100c + S2 (@coin100-runner verified SLOW=0 donor + STOPPED=3 fallback!) ===", flush=True)
        w = os.path.join(OUT_DIR, "p1_3f_04_ttc_100c")
        epads, ep = nav_ttc(jp_gen, hdr, cur, 6, desired_speed=0, work_dir=w)
        if epads:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_ttc_jp_100star.m64")
            dp_path = os.path.join(w, "donor_replay.m64")
            want = 1 + int("S2" in miss.get("TTC", []))
            _, gain, max_c, _, _ = replay_jp_course_segment(jp_gen, hdr, epads, donor, 14, want_stars=want, out_path=dp_path)
            if gain >= 1:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, dp_path, want_exit_course=False)
                if lvl1 != (6, 2):
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, dp_path, want_exit_course=True)
                if st1 >= st + 1:
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ttc100c.m64")
                    C.save_m64(cur, hdr, fp)
                    cur = ensure_upstairs(jp_gen, hdr, cur)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!! DONOR] TTC:100c (+S2!) -> {st}★ at {lvl}, TTC miss={miss.get('TTC',[])} -> {cur}", flush=True)
        if "100c" in miss.get("TTC", []) and lvl == (6, 2):
            w_fb = os.path.join(OUT_DIR, "p1_3f_04b_ttc_100c_stopped")
            epads, ep = nav_ttc(jp_gen, hdr, cur, 6, desired_speed=3, work_dir=w_fb)
            if epads:
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_ttc_jp.json"), os.path.join(w_fb, "atlas.json"), st, st + 2, hub=(6, 2))
                out = run_atlas_v2(ep, a, os.path.join(w_fb, "solve"), f"stars:{st+2}", 3.5, use_gpu=True, use_geo=True)
                if not out:
                    out = run_atlas_v2(ep, a, os.path.join(w_fb, "solve_1"), f"stars:{st+1}", 2.5, use_gpu=True, use_geo=True)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                    if lvl1 != (6, 2):
                        fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                    if st1 >= st + 1:
                        cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ttc100c.m64")
                        C.save_m64(cur, hdr, fp)
                        cur = ensure_upstairs(jp_gen, hdr, cur)
                        _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                        print(f"  [WIN!! ATLAS] TTC:100c -> {st}★ at {lvl}, TTC miss={miss.get('TTC',[])} -> {cur}", flush=True)

    # Sweep remaining STOPPED (3) stars: S6, S2, S1, S5 (in order of fastest verified!)
    for s_tag, act_num, extra_dw in [
        ("S6", 6, {"RedCoin::Next": 55.0, "RedCoin::Chain2": 40.0, "Mission::ReachRedCoinStar": 80.0, "Platform::Board": 28.0, "Platform::Ride": 28.0, "Pole::Climb": 28.0}),
        ("S2", 2, {"Platform::Board": 35.0, "Platform::Ride": 35.0, "Pole::Climb": 35.0, "WallKick::Climb": 30.0}),
        ("S1", 1, {"Platform::Board": 35.0, "Platform::Ride": 35.0, "Pole::Climb": 35.0, "WallKick::Climb": 30.0}),
        ("S5", 5, {"Platform::Board": 40.0, "Platform::Ride": 40.0, "Pole::Climb": 40.0, "WallKick::Climb": 35.0}),
    ]:
        if s_tag in miss.get("TTC", []) and lvl == (6, 2):
            print(f"\n=== 3F-TTC: {s_tag} on STOPPED (3) ===", flush=True)
            w = os.path.join(OUT_DIR, f"p1_3f_ttc_{s_tag.lower()}")
            epads, ep = nav_ttc(jp_gen, hdr, cur, act_num, desired_speed=3, work_dir=w)
            if epads:
                a = build_visit_atlas(
                    {"Course_TTC"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                    star_collect=4.0, mission_star=4.0, dw_extra=extra_dw,
                    keep_children={"Course_TTC": {"TTCStar"}},
                )
                out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, use_gpu=True, use_geo=True)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                    if st1 >= st + 1 and lvl1 == (6, 2):
                        cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ttc{s_tag.lower()}.m64")
                        C.save_m64(cur, hdr, fp)
                        _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                        print(f"  [WIN!!] TTC:{s_tag} -> {st}★ at {lvl}, TTC miss={miss.get('TTC',[])} -> {cur}", flush=True)

    # TTC:S4 (Stomp on the Thwomp) MUST be on FAST (1)! (#149 fixed bhvThwomp2 + bhvTTC2DRotator!)
    if "S4" in miss.get("TTC", []) and lvl == (6, 2):
        print("\n=== 3F-TTC: S4 (Stomp on the Thwomp) on FAST (1) — #149 bhvThwomp2 fix! ===", flush=True)
        w = os.path.join(OUT_DIR, "p1_3f_ttc_s4")
        epads, ep = nav_ttc(jp_gen, hdr, cur, 4, desired_speed=1, work_dir=w)
        if epads:
            a = build_visit_atlas(
                {"Course_TTC"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=4.0, mission_star=4.0,
                dw_extra={"Platform::Board": 50.0, "Platform::Ride": 55.0, "Pole::Climb": 35.0, "WallKick::Climb": 35.0},
                keep_children={"Course_TTC": {"TTCStar"}},
            )
            out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.5, use_gpu=True, use_geo=True)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ttcs4.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] TTC:S4 -> {st}★ at {lvl} (TTC 7/7 COMPLETE!) -> {cur}", flush=True)

    # =========================================================================
    # 3. FINALE: V107 BitS:S1 (119 -> 120★ @ 34.1) + V108 Bowser 3 Ending!
    # =========================================================================
    if st == 119 and lvl == (6, 2):
        print("\n=== FINALE-1: V107 BitS:S1 (119 -> 120★ -> 34.1 Bowser 3 Arena!) ===", flush=True)
        w = os.path.join(OUT_DIR, "p1_finale_bits")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_118to120", "Course_BitS", 21, 1, w, goal_area=1, minutes=1.0)
        if epads:
            p107 = os.path.join(w, "v107_rel525_prefix.m64")
            _, _, _, rc107 = apply_7310m_prefix(jp_gen, hdr, epads, us_pads, visits[107], max_rel=525, stop_on_max_rc=True, out_path=p107)
            seed = p107 if rc107 >= 2 else ep
            # Use full #149 Course_BitS + Bowser3 stages directly from star120_jp.json!
            d = json.load(open(STAR120_JP))
            d["atlas"]["children"] = [ch for ch in d["atlas"]["children"] if ch["name"] in {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_BitS", "Bowser3"}]
            for ch in d["atlas"]["children"]:
                if ch["name"] == "Course_BitS":
                    ch["params"]["min_stars"] = 119
                    ch["params"]["max_stars"] = 120
            a_bits = os.path.join(w, "atlas.json")
            json.dump(d, open(a_bits, "w"))
            out = run_atlas_v2(seed, a_bits, os.path.join(w, "solve"), "stars:120@34.1", 3.5, use_gpu=True, use_geo=True)
            if out:
                cur = os.path.join(OUT_DIR, "ckpt_120star_bowser3_arena.m64")
                _, bpads = C.load_m64(out)
                C.save_m64(cur, hdr, bpads)
                print(f"  [WIN!! 120★!!] BitS:S1 + Bowser 3 Arena (34.1) -> {cur} ({len(bpads)}f)!", flush=True)

                # FINALE-2: Bowser 3 Grand Star Ending (#149 OSS_TRIAL_GOAL=ending!)
                print("\n=== FINALE-2: V108 Bowser 3 -> Grand Star Ending! ===", flush=True)
                wb3 = os.path.join(OUT_DIR, "p1_finale_bowser3")
                os.makedirs(wb3, exist_ok=True)
                d3 = json.load(open(STAR120_JP))
                d3["atlas"]["children"] = [ch for ch in d3["atlas"]["children"] if ch["name"] in {"Busy", "Dialog", "SaveMenu", "ActSelect", "Bowser3"}]
                a_b3 = os.path.join(wb3, "atlas.json")
                json.dump(d3, open(a_b3, "w"))
                out_end = run_atlas_v2(cur, a_b3, os.path.join(wb3, "solve"), "ending", 1.5, use_gpu=True, use_geo=False)
                if out_end:
                    _, epads_end = C.load_m64(out_end)
                    final_p1 = os.path.join(OBRRT_ROOT, "runs/jp120_pass1_full.m64")
                    final_cont = os.path.join(OBRRT_ROOT, "tools/jp_port/7310M-120star-jp-continuous.m64")
                    C.save_m64(final_p1, hdr, epads_end)
                    C.save_m64(final_cont, hdr, epads_end)
                    print(f"  [GRAND STAR ENDING!!] 120★ + Bowser 3 COMPLETE ({len(epads_end)}f) -> {final_p1}!", flush=True)

    print(f"\n=== 3F+FINALE SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
