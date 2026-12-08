#!/usr/bin/env python3
"""Laser-fast 2F Upstairs closer (108★ -> 115★, ALL OF 2F 7/7 COMPLETE!) with ALL 3 critical fixes:
  - 1-second deterministic nav_2f (catches level=16 painting fade + exact snapshot Act Select + 0x1924 spawn!)
  - ready_for_atlas() steps past 0x1924 busy spin so OSS_SPEED_FROM NEVER falls back to historical cells!
  - Optimal order: SL:S5 (7/8 reds ratchet!) -> SL:100c -> THI:100c -> THI:S3 -> WDW:S3 (low water!) -> WDW:100c+S5 (Act 5 unlocked!)
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator
import jp_core as C
from bank_rr_all3 import splice_pre_divergence
from blitz_basement_lobby import apply_7310m_prefix
from clear_upstairs_2f import ensure_upstairs_2f
from pass1_helpers import (
    OBRRT_ROOT, OUT_DIR,
    inspect_m64, run_atlas_guided, build_visit_atlas, build_coin100_atlas,
    settle_state, ready_for_atlas, walk_and_enter, export_tree_node_m64, enter_course_hub_bridge,
)

WPS_STAIRS = [(-1038, 531, 3145), (-932, 1060, 3354), (-758, 1203, 3763), (-500, 1203, 1800)]
WPS_SL_BACK = [(3429, 1408, 162), (2984, 1534, 946), (2115, 1356, 1697), (1610, 1203, 1825), (908, 1203, 1334), (-500, 1203, 1800)]
WPS_THI_BACK = [(-4688, 1357, 1923), (-3821, 1331, 1830), (-2600, 1203, 1830), (-1600, 1203, 1830), (-500, 1203, 1800)]

TARGET_WPS = {
    "WDW":      ([(-422, 1203, 900), (-422, 1203, 250), (-422, 1203, -92)], 11, 1, "Course_WDW", False),
    "SL":       ([(600, 1203, 1600), (1407, 1203, 1819), (1780, 1203, 1832), (2365, 1331, 1714), (2984, 1534, 946), (3320, 1408, -221)], 10, 1, "Course_SL", True),
    "THI_Tiny": ([(-1600, 1203, 1830), (-2600, 1203, 1830), (-3821, 1331, 1830), (-4688, 1357, 1923), (-4688, 1555, 2725), (-4682, 1306, 3064)], 13, 2, "Course_THI_Tiny", True),
    "THI_Huge": ([(-1600, 1203, 1830), (-2600, 1203, 1830), (-3821, 1331, 1830), (-4688, 1357, 1923), (-4688, 1555, 1100), (-4682, 1306, 560)], 13, 1, "Course_THI_Huge", True),
}


def nav_2f(jp_gen, hdr, cur, dest_name, target_act, work_dir):
    """1-second deterministic 2F navigation from ANY 6.2 position -> exact target_act & 0x1924 spawn."""
    _, pads, st, lvl, _, _, _, _, _ = inspect_m64(jp_gen, cur)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)
    dest_wps, t_lvl, g_area, stage_name, jh = TARGET_WPS[dest_name]
    prefix = []
    if sj.pos[1] < 1000:
        prefix = WPS_STAIRS
    elif sj.pos[0] > 1800:
        if dest_name == "SL":
            dest_wps = [(3320, 1408, -221)]
        else:
            prefix = WPS_SL_BACK
    elif sj.pos[0] < -2600:
        if dest_name == "THI_Tiny":
            dest_wps = [(-4688, 1357, 1923), (-4688, 1555, 2725), (-4682, 1306, 3064)]
        elif dest_name == "THI_Huge":
            dest_wps = [(-4688, 1357, 1923), (-4688, 1555, 1100), (-4682, 1306, 560)]
        else:
            prefix = WPS_THI_BACK
    else:
        if dest_name != "WDW":
            prefix = [(-500, 1203, 1800)]

    os.makedirs(work_dir, exist_ok=True)
    epads, _, _ = walk_and_enter(jp_gen, hdr, pads, prefix + dest_wps, t_lvl, target_act, goal_area=g_area, jump_if_high=jh)
    if epads:
        ep = os.path.join(work_dir, "course_entry.m64")
        C.save_m64(ep, hdr, epads)
        return epads, ep
    return enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", stage_name, t_lvl, target_act, work_dir, goal_area=g_area, minutes=0.75)


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, us_pads = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]

    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(OUT_DIR, "ckpt_108star_upstairs.m64")
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
    print(f"START CLOSE 2F v2: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. SL:S5 (108 -> 109★) — Ratchet 7/8 red-coins node 14875 from b2f_02_sl_s5!
    # =========================================================================
    if "S5" in miss.get("SL", []) and lvl == (6, 2):
        print("\n=== 1. SL:S5 (Ratchet 7/8 red coins node 14875 -> 1 red coin + S5!) ===", flush=True)
        w = os.path.join(OUT_DIR, "v2_01_sl_s5")
        os.makedirs(w, exist_ok=True)
        seed = None
        prev_run = os.path.join(OUT_DIR, "b2f_02_sl_s5/solve")
        if st == 108 and os.path.exists(os.path.join(prev_run, "tree.bin")):
            raw_s = os.path.join(w, "sl_7of8_raw.m64")
            export_tree_node_m64(prev_run, 14875, hdr, raw_s)
            seed = ready_for_atlas(jp_gen, hdr, raw_s, os.path.join(w, "sl_7of8_ready.m64"))
            g = jp_gen.create_game(); s = C.FastState(g, C.JP)
            _, spads = C.load_m64(seed)
            for p in spads: g.step_game(p)
            print(f"  [RATCHET 7/8 RC] node=14875 f={len(spads)} lvl={s.level}.{s.area} rc={s.red_coins} busy={s.busy()} pos=({s.pos[0]:.0f},{s.pos[1]:.0f},{s.pos[2]:.0f})", flush=True)
        if not seed:
            epads, ep = nav_2f(jp_gen, hdr, cur, "SL", 5, w)
            seed = ready_for_atlas(jp_gen, hdr, ep, os.path.join(w, "seed_ready.m64")) if ep else None
        if seed:
            v81 = visits[81]
            a = build_visit_atlas(
                {"Course_SL"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=55.0, mission_star=0.0,
                dw_extra={"RedCoin::Next": 95.0, "RedCoin::Chain2": 50.0, "Mission::ReachRedCoinStar": 98.0, "Shell::*": 65.0, "Shell::Drive": 75.0},
                stage_patch={"Course_SL": {"key_red_coins": True, "key_red_coin_mask": True, "red_coin_star": 4}},
                keep_children={"Course_SL": {"SLStar"}},
            )
            out = run_atlas_guided(seed, a, os.path.join(w, "solve"), f"stars:{st+1}", 1.5, guide_m64=C.US_M64, guide_rom=C.US_ROM, guide_from=v81["entry_frame"], guide_to=v81["exit_frame"])
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_sls5.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] SL:S5 -> {st}★ at {lvl} SL_miss={miss.get('SL',[])} -> {cur}", flush=True)

    # =========================================================================
    # 2. SL:100c (109 -> 110★, SL 7/7!) — 1s nav_2f -> pre-div splice coin100_sl_jp_v8 + Drop-2!
    # =========================================================================
    if "100c" in miss.get("SL", []) and lvl == (6, 2):
        print("\n=== 2. SL:100c (1s nav_2f -> pre-div splice coin100_sl_jp_v8 + Drop-2!) ===", flush=True)
        w = os.path.join(OUT_DIR, "v2_02_sl_100c")
        epads, ep = nav_2f(jp_gen, hdr, cur, "SL", 1, w)
        if epads:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_sl_jp_v8/best.m64")
            sp = os.path.join(w, "sl_splice.m64")
            _, d_spawn, k_keep, won = splice_pre_divergence(jp_gen, hdr, epads, donor, 10, sp, cushion=25)
            if won:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, sp, want_exit_course=True)
            else:
                sr = ready_for_atlas(jp_gen, hdr, sp, os.path.join(w, "sl_ready.m64"))
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_sl_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
                out = run_atlas_guided(sr, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.5, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=d_spawn + max(0, k_keep - 30), guide_to=(os.path.getsize(donor) - 1024) // 4)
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
    # 3. THI:100c (110 -> 111★) — 1s nav_2f -> THI_Tiny Act 2 -> pre-div splice + Drop-2!
    # =========================================================================
    if "100c" in miss.get("THI", []) and lvl == (6, 2):
        print("\n=== 3. THI:100c (1s nav_2f -> THI_Tiny Act 2 -> pre-div splice coin100_thi_jp_v2!) ===", flush=True)
        w = os.path.join(OUT_DIR, "v2_03_thi_100c")
        epads, ep = nav_2f(jp_gen, hdr, cur, "THI_Tiny", 2, w)
        if epads:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_thi_jp_v2/thi_82star.m64")
            sp = os.path.join(w, "thi_splice.m64")
            _, d_spawn, k_keep, won = splice_pre_divergence(jp_gen, hdr, epads, donor, 13, sp, cushion=25)
            if won:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, sp, want_exit_course=True)
            else:
                sr = ready_for_atlas(jp_gen, hdr, sp, os.path.join(w, "thi_ready.m64"))
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_thi_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
                out = run_atlas_guided(sr, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=d_spawn + max(0, k_keep - 30), guide_to=(os.path.getsize(donor) - 1024) // 4)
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
    # 4. THI:S3 (111 -> 112★, THI 7/7!) — 1s nav_2f -> THI_Huge Act 3 -> Drop-2 --guide-m64 US V077!
    # =========================================================================
    if "S3" in miss.get("THI", []) and lvl == (6, 2):
        print("\n=== 4. THI:S3 (1s nav_2f -> THI_Huge Act 3 -> Drop-2 --guide-m64 US V077!) ===", flush=True)
        w = os.path.join(OUT_DIR, "v2_04_thi_s3")
        epads, ep = nav_2f(jp_gen, hdr, cur, "THI_Huge", 3, w)
        if epads:
            v77 = visits[77]
            sr = ready_for_atlas(jp_gen, hdr, ep, os.path.join(w, "thi_s3_ready.m64"))
            a = build_visit_atlas(
                {"Course_THI_Huge"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=35.0, mission_star=0.0,
                dw_extra={"Npc::Talk": 85.0, "KoopaRace::*": 95.0, "KoopaRace::Finish": 95.0},
                keep_children={"Course_THI_Huge": {"THIKoopaTalk", "THIKoopaRace", "THIKoopaClaim", "THIHugeStar"}},
            )
            out = run_atlas_guided(sr, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, guide_m64=C.US_M64, guide_rom=C.US_ROM, guide_from=v77["entry_frame"], guide_to=v77["exit_frame"])
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_this3.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] THI:S3 -> {st}★ at {lvl} (THI 7/7 COMPLETE!) -> {cur}", flush=True)

    # =========================================================================
    # 5. WDW:S3 (112 -> 113★) — 1s nav_2f LOW WATER -> EXACT Act 3 -> Lockstep V087 + Drop-2!
    # =========================================================================
    if "S3" in miss.get("WDW", []) and lvl == (6, 2):
        print("\n=== 5. WDW:S3 (1s nav_2f LOW WATER -> EXACT Act 3 -> Lockstep V087 + Drop-2!) ===", flush=True)
        w = os.path.join(OUT_DIR, "v2_05_wdw_s3")
        epads, ep = nav_2f(jp_gen, hdr, cur, "WDW", 3, w)
        if epads:
            v87 = visits[87]
            ls_p = os.path.join(w, "v087_lockstep.m64")
            _, st_ls, _, _ = apply_7310m_prefix(jp_gen, hdr, epads, us_pads, v87, out_path=ls_p)
            out = ls_p if st_ls >= st + 1 else None
            if not out:
                sr = ready_for_atlas(jp_gen, hdr, ep, os.path.join(w, "wdw_s3_ready.m64"))
                a = build_visit_atlas(
                    {"Course_WDW"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                    star_collect=45.0, mission_star=0.0,
                    dw_extra={"Secrets::Tour": 90.0, "SecretTrigger::Touch": 90.0, "Block::Push": 45.0, "WdwWater::Lower": 65.0, "WdwWater::Raise": 60.0, "Mission::ReachHiddenStar": 95.0},
                    keep_children={"Course_WDW": {"WDWSecrets", "WDWSecretsTouch", "WDWStar"}},
                )
                out = run_atlas_guided(sr, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, guide_m64=C.US_M64, guide_rom=C.US_ROM, guide_from=v87["entry_frame"], guide_to=v87["exit_frame"])
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_wdws3.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] WDW:S3 -> {st}★ at {lvl} (Act 5 now unlocked!) -> {cur}", flush=True)

    # =========================================================================
    # 6. WDW:100c + S5 (113 -> 115★, WDW 7/7!) — 1s nav_2f -> EXACT Act 5 -> splice + Drop-2 (NO Teleporter)!
    # =========================================================================
    if ("100c" in miss.get("WDW", []) or "S5" in miss.get("WDW", [])) and lvl == (6, 2):
        need = int("100c" in miss.get("WDW", [])) + int("S5" in miss.get("WDW", []))
        print(f"\n=== 6. WDW:100c+S5 (+{need}★, 1s nav_2f -> EXACT Act 5 -> splice + Drop-2, NO Teleporter!) ===", flush=True)
        w = os.path.join(OUT_DIR, "v2_06_wdw_100c_s5")
        epads, ep = nav_2f(jp_gen, hdr, cur, "WDW", 5, w)
        if epads:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_wdw_jp_v8/best.m64")
            sp = os.path.join(w, "wdw_splice.m64")
            _, d_spawn, k_keep, won = splice_pre_divergence(jp_gen, hdr, epads, donor, 11, sp, cushion=25)
            sr = ready_for_atlas(jp_gen, hdr, sp, os.path.join(w, "wdw_ready.m64"))
            a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_wdw_jp.json"), os.path.join(w, "atlas.json"), st, st + need, hub=(6, 2))
            ad = json.load(open(a))
            ad["config"].setdefault("exclude_directives", []).append("Teleporter::Enter")
            json.dump(ad, open(a, "w"))
            out = run_atlas_guided(sr, a, os.path.join(w, "solve"), f"stars:{st+need}", 2.5, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=d_spawn + max(0, k_keep - 30), guide_to=(os.path.getsize(donor) - 1024) // 4)
            if not out and need > 1:
                out = run_atlas_guided(sr, a, os.path.join(w, "solve_1"), f"stars:{st+1}", 1.5, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=d_spawn + max(0, k_keep - 30), guide_to=(os.path.getsize(donor) - 1024) // 4)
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

    print(f"\n=== CLOSE 2F v2 SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
