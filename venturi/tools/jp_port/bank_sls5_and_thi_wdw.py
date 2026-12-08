#!/usr/bin/env python3
"""Bank ALL 7 2F Upstairs stars (108★ -> 115★) using exact discoveries:
  1. SL:S5     (108->109★): Heal sl_7of8_seed to hp=1408 at (1631,1024,-4957) -> 1m --mode explore -> lands in 2F SL Room (no spiral stairs!!).
  2. WDW:S3    (109->110★): Walk out SL door onto flat 2F floor -> walk LOW (wl=40!) into WDW Act 3 -> Lockstep V087 (1s!) + explore fallback.
  3. WDW:100c  (110->111★): WDW Act 1 -> splice coin100_wdw_jp_v8/best.m64 (EXACT Act 1!) + explore fallback (no Teleporter).
  4. WDW:S5    (111->112★): WDW Act 5 (unlocked!) -> Downtown 8 Red Coins (--mode explore).
  5. THI:100c  (112->113★): Walk straight to THI room -> THI_Huge (13.1!) Act 1 -> splice coin100_thi_jp_v2/thi_82star.m64 (EXACT 13.1 Act 1!) + explore fallback.
  6. THI:S3    (113->114★): THI_Huge (13.1) Act 3 -> THIKoopaRace (--mode explore).
  7. SL:100c   (114->115★): SL Act 1 -> RNG-nudge splice coin100_sl_jp_v8/best.m64 + explore fallback.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C
import castle_nav as N
from bank_rr_all3 import splice_pre_divergence
from blitz_basement_lobby import apply_7310m_prefix
from clear_upstairs_2f import ensure_upstairs_2f
from pass1_helpers import (
    OBRRT_ROOT, OUT_DIR,
    inspect_m64, run_atlas_v2, build_visit_atlas, build_coin100_atlas,
    settle_state, walk_and_enter, enter_course_hub_bridge,
)

# Exact flat 2F waypoints (NO spiral stairs — assumes y >= 1150, e.g. from SL exit, WDW exit, or THI exit!)
WPS_SL_OUT = [(3429, 1408, 162), (2984, 1534, 946), (2115, 1356, 1697), (1610, 1203, 1825), (908, 1203, 1334), (147, 1203, 472)]
WPS_THI_OUT = [(-4688, 1357, 1923), (-3821, 1331, 1830), (-2600, 1203, 1830), (-1600, 1203, 1830), (-500, 1203, 1800)]
WPS_CENTER_TO_WDW = [(-422, 1203, 900), (-422, 1203, 250), (-422, 1203, -92)]
WPS_CENTER_TO_SL = [(600, 1203, 1600), (1407, 1203, 1819), (1780, 1203, 1832), (2365, 1331, 1714), (2984, 1534, 946), (3320, 1408, -221)]
WPS_CENTER_TO_THI_HUGE = [(-1600, 1203, 1830), (-2600, 1203, 1830), (-3821, 1331, 1830), (-4688, 1357, 1923), (-4688, 1555, 1100), (-4682, 1306, 560)]


def nav_flat_2f(jp_gen, hdr, cur, dest, target_act, work_dir, jump_if_high=True):
    """Deterministic 1-second 2F walk when already on flat 2F (SL room, WDW hall, THI room),
    with automatic fallback to enter_course_hub_bridge."""
    _, pads, st, lvl, *_ = inspect_m64(jp_gen, cur)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)
    meta = {
        "WDW":      (WPS_CENTER_TO_WDW, 11, 1, "Course_WDW"),
        "SL":       (WPS_CENTER_TO_SL, 10, 1, "Course_SL"),
        "THI_Huge": (WPS_CENTER_TO_THI_HUGE, 13, 1, "Course_THI_Huge"),
    }
    dest_wps, t_lvl, g_area, stage_name = meta[dest]
    os.makedirs(work_dir, exist_ok=True)
    if sj.pos[1] >= 1150:
        prefix = []
        if sj.pos[0] > 1800:
            if dest == "SL":
                dest_wps = [(3320, 1408, -221)]
            else:
                prefix = WPS_SL_OUT + ([] if dest == "WDW" else [(-500, 1203, 1800)])
        elif sj.pos[0] < -2600:
            if dest == "THI_Huge":
                dest_wps = [(-4688, 1357, 1923), (-4688, 1555, 1100), (-4682, 1306, 560)]
            else:
                prefix = WPS_THI_OUT
        elif dest != "WDW":
            prefix = [(-500, 1203, 1800)]
        epads, _, _ = walk_and_enter(jp_gen, hdr, pads, prefix + dest_wps, t_lvl, target_act, goal_area=g_area, jump_if_high=jump_if_high)
        if epads:
            ep = os.path.join(work_dir, "course_entry.m64")
            C.save_m64(ep, hdr, epads)
            return epads, ep
    # Fallback: hub bridge (with high Door::Enter if entering side rooms!)
    dw = {"Door::Enter": 35.0, "StarDoor::*": 0.0, "Tech::Climb3F": 0.0} if dest != "WDW" else None
    return enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", stage_name, t_lvl, target_act, work_dir, goal_area=g_area, minutes=0.75, dw_extra=dw)


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, us_pads = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]

    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(OUT_DIR, "ckpt_108star_upstairs.m64")
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
    print(f"START FLAT-2F CLOSER: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. SL:S5 (108 -> 109★) — Heal sl_7of8_seed to hp=1408 at (1631,1024,-4957) -> 1.5m explore!
    # =========================================================================
    if "S5" in miss.get("SL", []) and st == 108 and lvl == (6, 2):
        print("\n=== 1. SL:S5 (Heal 7/8 reds to hp=1408 -> 1.5m --mode explore!) ===", flush=True)
        w = os.path.join(OUT_DIR, "f2_01_sl_s5")
        os.makedirs(w, exist_ok=True)
        p7 = os.path.join(OUT_DIR, "e2f_01_sl_s5/sl_7of8_seed.m64")
        _, spads = C.load_m64(p7)
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in spads: g.step_game(p)
        out_p = list(spads)
        for tx, ty, tz in [(3000, 1024, -5100), (1600, 1024, -4950)]:
            N.steer_to_point(g, sj, out_p, tx, ty, tz, tol=150.0, max_frames=360, jump_if_high=False)
        healed = os.path.join(w, "sl_7of8_hp1408.m64")
        C.save_m64(healed, hdr, out_p)
        print(f"  [HEALED 7/8 SEED] f={len(out_p)} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) hp={sj.health} rc={sj.red_coins}", flush=True)
        a = build_visit_atlas(
            {"Course_SL"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
            star_collect=85.0, mission_star=0.0,
            dw_extra={"RedCoin::Next": 95.0, "Mission::ReachRedCoinStar": 98.0, "Shell::*": 55.0},
            stage_patch={"Course_SL": {"key_red_coins": True, "key_red_coin_mask": True, "red_coin_star": 4}},
            keep_children={"Course_SL": {"SLStar"}},
        )
        out = run_atlas_v2(healed, a, os.path.join(w, "solve"), f"stars:{st+1}", 1.5, use_gpu=True, use_geo=True)
        if out:
            fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
            if st1 >= st + 1 and lvl1 == (6, 2):
                cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_sls5.m64")
                C.save_m64(cur, hdr, fp)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!! 109★!!] SL:S5 -> {st}★ at {lvl} SL_miss={miss.get('SL',[])} -> {cur}", flush=True)

    # =========================================================================
    # 2. WDW:S3 (109 -> 110★) — Flat 2F LOW WATER walk -> Lockstep V087 (1s!) + explore fallback!
    # =========================================================================
    if "S3" in miss.get("WDW", []) and lvl == (6, 2):
        print("\n=== 2. WDW:S3 (Flat 2F LOW WATER -> Lockstep V087 + explore fallback!) ===", flush=True)
        w = os.path.join(OUT_DIR, "f2_02_wdw_s3")
        epads, ep = nav_flat_2f(jp_gen, hdr, cur, "WDW", 3, w, jump_if_high=False)
        if epads:
            v87 = visits[87]
            ls_p = os.path.join(w, "v087_lockstep.m64")
            _, st_ls, _, _ = apply_7310m_prefix(jp_gen, hdr, epads, us_pads, v87, out_path=ls_p)
            out = ls_p if st_ls >= st + 1 else None
            if not out:
                a = build_visit_atlas(
                    {"Course_WDW"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                    star_collect=65.0, mission_star=0.0,
                    dw_extra={"Secrets::Tour": 90.0, "SecretTrigger::Touch": 90.0, "Block::Push": 45.0, "WdwWater::Lower": 65.0, "WdwWater::Raise": 60.0, "Mission::ReachHiddenStar": 95.0},
                    keep_children={"Course_WDW": {"WDWSecrets", "WDWSecretsTouch", "WDWStar"}},
                )
                out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, use_gpu=True, use_geo=True)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_wdws3.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] WDW:S3 -> {st}★ at {lvl} -> {cur}", flush=True)

    # =========================================================================
    # 3. WDW:100c (110 -> 111★) — EXACT Act 1 splice coin100_wdw_jp_v8 + explore fallback!
    # =========================================================================
    if "100c" in miss.get("WDW", []) and lvl == (6, 2):
        print("\n=== 3. WDW:100c (EXACT Act 1 -> splice coin100_wdw_jp_v8 + explore!) ===", flush=True)
        w = os.path.join(OUT_DIR, "f2_03_wdw_100c")
        epads, ep = nav_flat_2f(jp_gen, hdr, cur, "WDW", 1, w, jump_if_high=True)
        if epads:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_wdw_jp_v8/best.m64")
            sp = os.path.join(w, "wdw_splice.m64")
            _, d_sp, k_keep, won = splice_pre_divergence(jp_gen, hdr, epads, donor, 11, sp, cushion=25)
            if won:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, sp, want_exit_course=True)
            else:
                seed = sp if k_keep > 200 else ep
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_wdw_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
                ad = json.load(open(a))
                ad["config"].setdefault("exclude_directives", []).append("Teleporter::Enter")
                json.dump(ad, open(a, "w"))
                out = run_atlas_v2(seed, a, os.path.join(w, "solve"), f"stars:{st+1}", 3.0, use_gpu=True, use_geo=True)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                    if lvl1 != (6, 2):
                        fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                else:
                    fp, st1, lvl1 = None, st, None
            if fp and st1 >= st + 1:
                cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_wdw100c.m64")
                C.save_m64(cur, hdr, fp)
                cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!!] WDW:100c -> {st}★ at {lvl} WDW_miss={miss.get('WDW',[])} -> {cur}", flush=True)

    # =========================================================================
    # 4. WDW:S5 (Downtown Red Coins, WDW 7/7!) — Act 5 (unlocked once S3 owned!) -> --mode explore!
    # =========================================================================
    if "S5" in miss.get("WDW", []) and "S3" not in miss.get("WDW", []) and lvl == (6, 2):
        print("\n=== 4. WDW:S5 (Downtown 8 Red Coins — Act 5 -> --mode explore!) ===", flush=True)
        w = os.path.join(OUT_DIR, "f2_04_wdw_s5")
        epads, ep = nav_flat_2f(jp_gen, hdr, cur, "WDW", 5, w, jump_if_high=True)
        if epads:
            a = build_visit_atlas(
                {"Course_WDW", "Course_WDW_Downtown"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=65.0, mission_star=0.0,
                dw_extra={"RedCoin::Next": 95.0, "RedCoin::Chain2": 60.0, "Mission::ReachRedCoinStar": 98.0, "Cannon::Enter": 75.0, "Cannon::Fire": 85.0, "Npc::Talk": 55.0},
                stage_patch={"Course_WDW_Downtown": {"key_red_coins": True, "key_red_coin_mask": True, "red_coin_star": 4}},
            )
            ad = json.load(open(a))
            ad["config"].setdefault("exclude_directives", []).append("Teleporter::Enter")
            json.dump(ad, open(a, "w"))
            out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.5, use_gpu=True, use_geo=True)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_wdws5.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] WDW:S5 -> {st}★ at {lvl} (WDW 7/7 COMPLETE!) -> {cur}", flush=True)

    # =========================================================================
    # 5. THI:100c — EXACT THI_Huge (13.1!) Act 1 -> splice coin100_thi_jp_v2/thi_82star.m64!
    # =========================================================================
    if "100c" in miss.get("THI", []) and lvl == (6, 2):
        print("\n=== 5. THI:100c (EXACT THI_Huge 13.1 Act 1 -> splice coin100_thi_jp_v2!) ===", flush=True)
        w = os.path.join(OUT_DIR, "f2_05_thi_100c")
        epads, ep = nav_flat_2f(jp_gen, hdr, cur, "THI_Huge", 1, w, jump_if_high=True)
        if epads:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_thi_jp_v2/thi_82star.m64")
            sp = os.path.join(w, "thi_splice.m64")
            _, d_sp, k_keep, won = splice_pre_divergence(jp_gen, hdr, epads, donor, 13, sp, cushion=25)
            if won:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, sp, want_exit_course=True)
            else:
                seed = sp if k_keep > 200 else ep
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_thi_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
                out = run_atlas_v2(seed, a, os.path.join(w, "solve"), f"stars:{st+1}", 3.0, use_gpu=True, use_geo=True)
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

    # =========================================================================
    # 6. THI:S3 (Koopa Race, THI 7/7!) — THI_Huge (13.1) Act 3 -> --mode explore!
    # =========================================================================
    if "S3" in miss.get("THI", []) and lvl == (6, 2):
        print("\n=== 6. THI:S3 (THI_Huge 13.1 Act 3 -> --mode explore THIKoopaRace!) ===", flush=True)
        w = os.path.join(OUT_DIR, "f2_06_thi_s3")
        epads, ep = nav_flat_2f(jp_gen, hdr, cur, "THI_Huge", 3, w, jump_if_high=True)
        if epads:
            a = build_visit_atlas(
                {"Course_THI_Huge"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=50.0, mission_star=0.0,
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

    print(f"\n=== FLAT-2F CLOSER SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
