#!/usr/bin/env python3
"""Bank ALL 7 2F Upstairs stars (108★ -> 115★) using --mode explore (OSS_FRONTIER=0.98) + tree ratcheting!
  1. SL:S5     (108->109★): Ratchet 7/8 red-coins node 13419 from v2_01_sl_s5 -> --mode explore (1.5m)!
  2. SL:100c   (109->110★): Enter SL Act 1 -> splice +1421f into 10.2 Igloo -> --mode explore coin100_sl_jp.json (3.5m)!
  3. WDW:S3    (110->111★): Enter WDW Act 3 (LOW WATER cut + Lockstep V087 1s!) -> fallback --mode explore (2.5m)!
  4. WDW:100c+S5 (111->113★): Enter WDW Act 5 (now unlocked!) -> --mode explore coin100_wdw_jp.json NO Teleporter (3.5m)!
  5. THI:100c  (113->114★): Enter THI_Tiny Act 2 -> --mode explore coin100_thi_jp.json (3.5m)!
  6. THI:S3    (114->115★): Enter THI_Huge Act 3 (Door::Enter=40!) -> --mode explore THIKoopaRace (2.5m)!
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator
import jp_core as C
import castle_nav as N
from bank_rr_all3 import splice_pre_divergence
from blitz_basement_lobby import apply_7310m_prefix
from clear_upstairs_2f import ensure_upstairs_2f
from pass1_helpers import (
    OBRRT_ROOT, OUT_DIR,
    inspect_m64, run_atlas_v2, build_visit_atlas, build_coin100_atlas,
    settle_state, export_tree_node_m64, enter_course_hub_bridge,
)


def enter_wdw_low_water(jp_gen, hdr, cur, target_act, work_dir):
    """Enter WDW via bridge, then back off 40f before painting and WALK LOW (no jump!) so wl=40!"""
    epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_WDW", 11, target_act, work_dir, goal_area=1, minutes=0.75)
    if not epads:
        return None, None
    # Check if water is already low or if we can walk in low from right in front of painting
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    _, base_pads, *_ = inspect_m64(jp_gen, cur)
    pre = None
    for i, p in enumerate(epads):
        g.step_game(p)
        if i >= len(base_pads) and sj.level == 6 and sj.area == 2 and sj.pos[1] >= 1190 and sj.pos[1] <= 1220 and -600 <= sj.pos[0] <= -200 and 100 <= sj.pos[2] <= 600:
            pre = i + 1
        if i >= len(base_pads) and (sj.level == 11 or sj.act_select):
            break
    if pre:
        g2 = jp_gen.create_game(); s2 = C.FastState(g2, C.JP)
        out = list(epads[:pre])
        for p in out: g2.step_game(p)
        # Walk straight into WDW painting with jump_if_high=False -> LOWEST possible water level!
        N.steer_to_point(g2, s2, out, -422.0, 1203.0, -92.0, tol=60.0, max_frames=200, jump_if_high=False, stop_level=11)
        if s2.level == 11 or s2.act_select:
            ok = N.finish_act_select_in_place(g2, s2, out, 11, target_act, goal_area=1, jp_gen=jp_gen)
            if ok:
                ep_low = os.path.join(work_dir, "wdw_low_entry.m64")
                C.save_m64(ep_low, hdr, out)
                print(f"  [WDW LOW-WATER OK] act={s2.act} (want {target_act}) f={len(out)}", flush=True)
                return out, ep_low
    return epads, ep


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, us_pads = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]

    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(OUT_DIR, "ckpt_108star_upstairs.m64")
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
    print(f"START 2F EXPLORE BLITZ: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. SL:S5 (108 -> 109★) — Ratchet 7/8 red-coins node 13419 -> --mode explore!
    # =========================================================================
    if "S5" in miss.get("SL", []) and lvl == (6, 2):
        print("\n=== 1. SL:S5 (Ratchet 7/8 reds node 13419 -> --mode explore 1.5m!) ===", flush=True)
        w = os.path.join(OUT_DIR, "e2f_01_sl_s5")
        os.makedirs(w, exist_ok=True)
        seed = None
        prev_run = os.path.join(OUT_DIR, "v2_01_sl_s5/solve")
        if st == 108 and os.path.exists(os.path.join(prev_run, "tree.bin")):
            seed = os.path.join(w, "sl_7of8_seed.m64")
            export_tree_node_m64(prev_run, 13419, hdr, seed)
            g = jp_gen.create_game(); s = C.FastState(g, C.JP)
            _, spads = C.load_m64(seed)
            for p in spads: g.step_game(p)
            print(f"  [RATCHET 7/8 RC] node=13419 f={len(spads)} lvl={s.level}.{s.area} rc={s.red_coins} pos=({s.pos[0]:.0f},{s.pos[1]:.0f},{s.pos[2]:.0f})", flush=True)
        if not seed:
            _, seed = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_SL", 10, 5, w, goal_area=1, minutes=0.75, dw_extra={"Door::Enter": 30.0})
        if seed:
            a = build_visit_atlas(
                {"Course_SL"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=65.0, mission_star=0.0,
                dw_extra={"RedCoin::Next": 95.0, "RedCoin::Chain2": 50.0, "Mission::ReachRedCoinStar": 98.0, "Shell::*": 65.0, "Shell::Drive": 75.0},
                stage_patch={"Course_SL": {"key_red_coins": True, "key_red_coin_mask": True, "red_coin_star": 4}},
                keep_children={"Course_SL": {"SLStar"}},
            )
            out = run_atlas_v2(seed, a, os.path.join(w, "solve"), f"stars:{st+1}", 1.5, use_gpu=True, use_geo=True)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_sls5.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] SL:S5 -> {st}★ at {lvl} SL_miss={miss.get('SL',[])} -> {cur}", flush=True)

    # =========================================================================
    # 2. SL:100c (109 -> 110★, SL 7/7!) — --mode explore on coin100_sl_jp.json!
    # =========================================================================
    if "100c" in miss.get("SL", []) and lvl == (6, 2):
        print("\n=== 2. SL:100c (Splice +1421f into Igloo -> --mode explore coin100_sl_jp.json 3.5m!) ===", flush=True)
        w = os.path.join(OUT_DIR, "e2f_02_sl_100c")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_SL", 10, 1, w, goal_area=1, minutes=0.75, dw_extra={"Door::Enter": 30.0})
        if epads:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_sl_jp_v8/best.m64")
            sp = os.path.join(w, "sl_splice.m64")
            _, _, k_keep, won = splice_pre_divergence(jp_gen, hdr, epads, donor, 10, sp, cushion=25)
            seed = sp if k_keep > 200 else ep
            if won:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, sp, want_exit_course=True)
            else:
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_sl_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
                out = run_atlas_v2(seed, a, os.path.join(w, "solve"), f"stars:{st+1}", 3.5, use_gpu=True, use_geo=True)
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
                print(f"  [WIN!!] SL:100c -> {st}★ at {lvl} (SL 7/7 COMPLETE!) -> {cur}", flush=True)

    # =========================================================================
    # 3. WDW:S3 (110 -> 111★) — LOW WATER + Lockstep V087 (1s!) + --mode explore (2.5m)!
    # =========================================================================
    if "S3" in miss.get("WDW", []) and lvl == (6, 2):
        print("\n=== 3. WDW:S3 (LOW WATER -> Lockstep V087 1s + --mode explore 2.5m!) ===", flush=True)
        w = os.path.join(OUT_DIR, "e2f_03_wdw_s3")
        epads, ep = enter_wdw_low_water(jp_gen, hdr, cur, 3, w)
        if epads:
            v87 = visits[87]
            ls_p = os.path.join(w, "v087_lockstep.m64")
            _, st_ls, _, _ = apply_7310m_prefix(jp_gen, hdr, epads, us_pads, v87, out_path=ls_p)
            out = ls_p if st_ls >= st + 1 else None
            if not out:
                a = build_visit_atlas(
                    {"Course_WDW"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                    star_collect=55.0, mission_star=0.0,
                    dw_extra={"Secrets::Tour": 90.0, "SecretTrigger::Touch": 90.0, "Block::Push": 45.0, "WdwWater::Lower": 65.0, "WdwWater::Raise": 60.0, "Mission::ReachHiddenStar": 95.0},
                    keep_children={"Course_WDW": {"WDWSecrets", "WDWSecretsTouch", "WDWStar"}},
                )
                out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.5, use_gpu=True, use_geo=True)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_wdws3.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] WDW:S3 -> {st}★ at {lvl} (Act 5 unlocked!) -> {cur}", flush=True)

    # =========================================================================
    # 4. WDW:100c + S5 (111 -> 113★, WDW 7/7!) — --mode explore coin100_wdw_jp.json (NO Teleporter)!
    # =========================================================================
    if ("100c" in miss.get("WDW", []) or "S5" in miss.get("WDW", [])) and "S3" not in miss.get("WDW", []) and lvl == (6, 2):
        need = int("100c" in miss.get("WDW", [])) + int("S5" in miss.get("WDW", []))
        print(f"\n=== 4. WDW:100c+S5 (+{need}★, Act 5 -> --mode explore coin100_wdw_jp.json NO Teleporter 3.5m!) ===", flush=True)
        w = os.path.join(OUT_DIR, "e2f_04_wdw_100c_s5")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_WDW", 11, 5, w, goal_area=1, minutes=0.75)
        if epads:
            a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_wdw_jp.json"), os.path.join(w, "atlas.json"), st, st + need, hub=(6, 2))
            ad = json.load(open(a))
            ad["config"].setdefault("exclude_directives", []).append("Teleporter::Enter")
            json.dump(ad, open(a, "w"))
            out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+need}", 3.5, use_gpu=True, use_geo=True)
            if not out and need > 1:
                out = run_atlas_v2(ep, a, os.path.join(w, "solve_1"), f"stars:{st+1}", 2.0, use_gpu=True, use_geo=True)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                if lvl1 != (6, 2):
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                if st1 >= st + 1:
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_wdw100cs5.m64")
                    C.save_m64(cur, hdr, fp)
                    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] WDW -> {st}★ at {lvl}, WDW_miss={miss.get('WDW',[])} -> {cur}", flush=True)

    # =========================================================================
    # 5. THI:100c (113 -> 114★) — --mode explore on coin100_thi_jp.json!
    # =========================================================================
    if "100c" in miss.get("THI", []) and lvl == (6, 2):
        print("\n=== 5. THI:100c (Enter THI_Tiny Act 2 -> --mode explore coin100_thi_jp.json 3.5m!) ===", flush=True)
        w = os.path.join(OUT_DIR, "e2f_05_thi_100c")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_THI_Tiny", 13, 2, w, goal_area=2, minutes=0.75, dw_extra={"Door::Enter": 35.0})
        if epads:
            a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_thi_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
            out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 3.5, use_gpu=True, use_geo=True)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                if lvl1 != (6, 2):
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                if st1 >= st + 1:
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_thi100c.m64")
                    C.save_m64(cur, hdr, fp)
                    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] THI:100c -> {st}★ at {lvl} THI_miss={miss.get('THI',[])} -> {cur}", flush=True)

    # =========================================================================
    # 6. THI:S3 (114 -> 115★, THI 7/7!) — Enter THI_Huge Act 3 (Door::Enter=40!) -> --mode explore!
    # =========================================================================
    if "S3" in miss.get("THI", []) and lvl == (6, 2):
        print("\n=== 6. THI:S3 (Enter THI_Huge Act 3 -> --mode explore THIKoopaRace 2.5m!) ===", flush=True)
        w = os.path.join(OUT_DIR, "e2f_06_thi_s3")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_THI_Huge", 13, 3, w, goal_area=1, minutes=1.0, dw_extra={"Door::Enter": 40.0, "Painting::Enter": 95.0, "StarDoor::*": 0.0, "Tech::Climb3F": 0.0})
        if epads:
            a = build_visit_atlas(
                {"Course_THI_Huge"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=40.0, mission_star=0.0,
                dw_extra={"Npc::Talk": 85.0, "KoopaRace::*": 95.0, "KoopaRace::Finish": 95.0},
                keep_children={"Course_THI_Huge": {"THIKoopaTalk", "THIKoopaRace", "THIKoopaClaim", "THIHugeStar"}},
            )
            out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.5, use_gpu=True, use_geo=True)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_this3.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] THI:S3 -> {st}★ at {lvl} (THI 7/7 COMPLETE!) -> {cur}", flush=True)

    print(f"\n=== 2F EXPLORE BLITZ SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
