#!/usr/bin/env python3
"""Clear ALL 7 Upstairs 2F stars monotonically (SL:S5+100c, WDW:S3+S5+100c, THI:S3+100c)!
Takes any 6.1 Lobby OR 6.2 Upstairs checkpoint and sweeps cleanly using:
  - #149 rebuilt target/release/atlas_search + star120_jp.json
  - @coin100-runner's verified JP donor replays + dedicated coin100_*_jp.json atlases
  - @scout-4's WDW:S3 Lockstep (7310M V087 Almost Trivial) + SL:S5 + THI:S3 Koopa fixes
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

WPS_STAIRS_TO_2F_CENTER = [
    (-1038, 531, 3145), (-932, 1060, 3354), (-758, 1203, 3763), (-500, 1203, 1800),
]
WPS_2F_TO_WDW = [(-422, 1203, 900), (-422, 1203, 250), (-422, 1203, -92)]
WPS_2F_TO_SL = [
    (600, 1203, 1600), (1407, 1203, 1819), (1780, 1203, 1832),
    (2365, 1331, 1714), (2984, 1534, 946), (3320, 1408, -221),
]
WPS_SL_EXIT_TO_2F = [
    (3429, 1408, 162), (2984, 1534, 946), (2115, 1356, 1697),
    (1610, 1203, 1825), (908, 1203, 1334), (147, 1203, 472),
]
WPS_2F_TO_THI_TINY = [
    (-1829, 1203, 2250), (-3821, 1331, 1621), (-3878, 1487, 2084),
    (-4688, 1357, 1923), (-4688, 1555, 2725), (-4682, 1306, 3064),
]


def ensure_upstairs_2f(jp_gen, hdr, cur):
    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
    if lvl == (6, 1):
        up_pads, st_u = walk_lobby_to_upstairs(jp_gen, hdr, pads)
        if up_pads:
            cur = os.path.join(OUT_DIR, f"ckpt_{st_u}star_upstairs.m64")
            C.save_m64(cur, hdr, up_pads)
            return cur
        # 100%-reliable #149 atlas bridge 6.1 Lobby -> 6.2 Upstairs!
        w = os.path.join(OUT_DIR, f"p1_bridge_to_6_2_{st}star")
        d = json.load(open(STAR120_JP))
        d["atlas"]["children"] = [ch for ch in d["atlas"]["children"] if ch["name"] in {"Busy", "Dialog", "SaveMenu", "ActSelect", "Lobby_0to33", "Upstairs_74to118"}]
        d["config"]["directive_weights"]["KeyDoor::*"] = 95.0
        d["config"]["directive_weights"]["Door::Enter"] = 12.0
        for ch in d["atlas"]["children"]:
            if ch.get("kind") == "Stage":
                ch["params"]["min_stars"] = st; ch["params"]["max_stars"] = st
                if ch["name"] == "Upstairs_74to118": ch["params"]["stage_bonus"] = 400
        os.makedirs(w, exist_ok=True)
        a = os.path.join(w, "atlas.json"); json.dump(d, open(a, "w"))
        out = run_atlas_v2(cur, a, os.path.join(w, "solve"), f"stars:{st}@6.2", 0.75, use_gpu=False, use_geo=False)
        if out:
            fp, st_u, lvl_u = settle_state(jp_gen, hdr, out)
            if lvl_u == (6, 2):
                cur = os.path.join(OUT_DIR, f"ckpt_{st_u}star_upstairs.m64")
                C.save_m64(cur, hdr, fp)
                return cur
    return cur


def nav_2f_course(jp_gen, hdr, cur, wps_from_center, course_stage, target_level, target_act, work_dir, goal_area=1, jump_if_high=True):
    return enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", course_stage, target_level, target_act, work_dir, goal_area=goal_area, minutes=0.75)


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, us_pads = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]

    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(OUT_DIR, "ckpt_103star_jrbs4.m64")
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
    print(f"START 2F SWEEP: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. WDW:S3 (Secrets in Shallows & Sky) — Direct Lockstep 7310M V087 (~1s!)
    # =========================================================================
    if "S3" in miss.get("WDW", []) and lvl == (6, 2):
        print("\n=== 2F-1: WDW:S3 (Lockstep 7310M V087 + #149 atlas fallback) ===", flush=True)
        w = os.path.join(OUT_DIR, "p1_2f_01_wdw_s3")
        epads, ep = nav_2f_course(jp_gen, hdr, cur, WPS_2F_TO_WDW, "Course_WDW", 11, 3, w, jump_if_high=False)
        if epads:
            ls_path = os.path.join(w, "v087_lockstep.m64")
            lpads, st_ls, _, _ = apply_7310m_prefix(jp_gen, hdr, epads, us_pads, visits[87], out_path=ls_path)
            if st_ls >= st + 1:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, ls_path)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_wdws3.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!! LOCKSTEP] WDW:S3 -> {st}★ at {lvl} ({len(fp)}f) -> {cur}", flush=True)
            if "S3" in miss.get("WDW", []):
                a = build_visit_atlas(
                    {"Course_WDW"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                    star_collect=4.0, mission_star=0.0,
                    dw_extra={"Secrets::Tour": 65.0, "SecretTrigger::Touch": 55.0, "Block::Push": 35.0, "WdwWater::Lower": 50.0, "WdwWater::Raise": 45.0, "Mission::ReachHiddenStar": 80.0},
                    keep_children={"Course_WDW": {"WDWSecrets", "WDWSecretsTouch", "WDWStar"}},
                )
                out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, use_gpu=True, use_geo=True)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                    if st1 >= st + 1 and lvl1 == (6, 2):
                        cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_wdws3.m64")
                        C.save_m64(cur, hdr, fp)
                        _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                        print(f"  [WIN!! ATLAS] WDW:S3 -> {st}★ at {lvl} ({len(fp)}f) -> {cur}", flush=True)

    # =========================================================================
    # 2. WDW:100c + WDW:S5 (+2★!) — @coin100-runner donor replay + coin100_wdw_jp.json
    # =========================================================================
    if ("100c" in miss.get("WDW", []) or "S5" in miss.get("WDW", [])) and lvl == (6, 2):
        need = int("100c" in miss.get("WDW", [])) + int("S5" in miss.get("WDW", []))
        print(f"\n=== 2F-2: WDW:100c+S5 (+{need}★) ===", flush=True)
        w = os.path.join(OUT_DIR, "p1_2f_02_wdw_100c_s5")
        epads, ep = nav_2f_course(jp_gen, hdr, cur, WPS_2F_TO_WDW, "Course_WDW", 11, 5, w, jump_if_high=True)
        if epads:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_wdw_jp_v8/best.m64")
            dp_path = os.path.join(w, "donor_replay.m64")
            _, gain, max_c, _, _ = replay_jp_course_segment(jp_gen, hdr, epads, donor, 11, want_stars=need, out_path=dp_path)
            if gain >= need:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, dp_path, want_exit_course=(need == 1))
                if st1 >= st + need:
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_wdw100cs5.m64")
                    C.save_m64(cur, hdr, fp)
                    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!! DONOR] WDW:100c+S5 -> {st}★ at {lvl} -> {cur}", flush=True)
            if "100c" in miss.get("WDW", []) or "S5" in miss.get("WDW", []):
                seed = dp_path if (max_c >= 30 and gain < need) else ep
                tgt = st + (int("100c" in miss.get("WDW", [])) + int("S5" in miss.get("WDW", [])))
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_wdw_jp.json"), os.path.join(w, "atlas.json"), st, tgt, hub=(6, 2), dw_extra={"Teleporter::Enter": 0.0, "Teleporter::*": 0.0})
                out = run_atlas_v2(seed, a, os.path.join(w, "solve"), f"stars:{tgt}", 3.0, use_gpu=True, use_geo=True)
                if not out and tgt > st + 1:
                    out = run_atlas_v2(seed, a, os.path.join(w, "solve_1"), f"stars:{st+1}", 2.0, use_gpu=True, use_geo=True)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                    if st1 >= st + 1:
                        cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_wdw100cs5.m64")
                        C.save_m64(cur, hdr, fp)
                        cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                        _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                        print(f"  [WIN!! ATLAS] WDW -> {st}★ at {lvl}, WDW miss={miss.get('WDW',[])} -> {cur}", flush=True)

    # =========================================================================
    # 3. SL:100c + SL:S5 (+2★!) — coin100_sl_jp.json (Igloo 38c -> 100c + S5!)
    # =========================================================================
    if ("100c" in miss.get("SL", []) or "S5" in miss.get("SL", [])) and lvl == (6, 2):
        need = int("100c" in miss.get("SL", [])) + int("S5" in miss.get("SL", []))
        print(f"\n=== 2F-3: SL:100c+S5 (+{need}★) ===", flush=True)
        w = os.path.join(OUT_DIR, "p1_2f_03_sl_100c_s5")
        epads, ep = nav_2f_course(jp_gen, hdr, cur, WPS_2F_TO_SL, "Course_SL", 10, 5, w)
        if epads:
            # First test @coin100-runner's SL donor (100c + S1 -> gives us instant 100c or 84c+ seed!)
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_sl_jp_v8/best.m64")
            dp_path = os.path.join(w, "donor_replay.m64")
            _, gain, max_c, _, _ = replay_jp_course_segment(jp_gen, hdr, epads, donor, 10, want_stars=1, out_path=dp_path)
            if gain >= 1 and "100c" in miss.get("SL", []):
                # Grabbed 100c! Now finish S5 (8 red coins) from right there OR Exit Course & run SL:S5 cleanly!
                fp, st1, lvl1 = settle_state(jp_gen, hdr, dp_path, want_exit_course=True)
                if st1 >= st + 1:
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_sl100c.m64")
                    C.save_m64(cur, hdr, fp)
                    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!! DONOR] SL:100c -> {st}★ at {lvl} -> {cur}", flush=True)
            if "100c" in miss.get("SL", []):
                tgt = st + int("100c" in miss.get("SL", [])) + int("S5" in miss.get("SL", []))
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_sl_jp.json"), os.path.join(w, "atlas_100c.json"), st, tgt, hub=(6, 2))
                out = run_atlas_v2(ep, a, os.path.join(w, "solve_100c"), f"stars:{tgt}", 3.0, use_gpu=True, use_geo=True)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                    if st1 >= st + 1:
                        cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_sl100cs5.m64")
                        C.save_m64(cur, hdr, fp)
                        cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                        _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                        print(f"  [WIN!! ATLAS] SL -> {st}★ at {lvl}, SL miss={miss.get('SL',[])} -> {cur}", flush=True)
        # If SL:S5 still missing after 100c, run dedicated SL:S5 (<55s verified by @scout-4 + #149 walk.rs fix!)
        if "S5" in miss.get("SL", []) and lvl == (6, 2):
            print("\n=== 2F-3B: SL:S5 (8 Red Coins — #149 walk.rs + Course_SL fix!) ===", flush=True)
            w3b = os.path.join(OUT_DIR, "p1_2f_03b_sl_s5")
            epads, ep = nav_2f_course(jp_gen, hdr, cur, WPS_2F_TO_SL, "Course_SL", 10, 5, w3b)
            if epads:
                a = build_visit_atlas(
                    {"Course_SL"}, os.path.join(w3b, "atlas.json"), st, st + 1, hub=(6, 2),
                    star_collect=4.0, mission_star=0.0,
                    dw_extra={"RedCoin::Next": 65.0, "RedCoin::Chain2": 45.0, "Mission::ReachRedCoinStar": 85.0, "Shell::*": 45.0},
                    stage_patch={"Course_SL": {"key_red_coins": True, "key_red_coin_mask": True, "red_coin_star": 4}},
                    keep_children={"Course_SL": {"SLStar"}},
                )
                out = run_atlas_v2(ep, a, os.path.join(w3b, "solve"), f"stars:{st+1}", 2.0, use_gpu=True, use_geo=True)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                    if st1 >= st + 1 and lvl1 == (6, 2):
                        cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_sls5.m64")
                        C.save_m64(cur, hdr, fp)
                        _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                        print(f"  [WIN!!] SL:S5 -> {st}★ at {lvl} (SL 7/7 COMPLETE!) -> {cur}", flush=True)

    # =========================================================================
    # 4. THI:S3 (Koopa Race) — #149 fixed npc.rs + THIKoopaTalk + KoopaRace::*
    # =========================================================================
    if "S3" in miss.get("THI", []) and lvl == (6, 2):
        print("\n=== 2F-4: THI:S3 (Koopa Race — #149 fixed Npc::Talk + KoopaRace::*) ===", flush=True)
        w = os.path.join(OUT_DIR, "p1_2f_04_thi_s3")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_THI_Huge", 13, 3, w, goal_area=1, minutes=0.75)
        if epads:
            a = build_visit_atlas(
                {"Course_THI_Huge"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=4.0, mission_star=0.0,
                dw_extra={"Npc::Talk": 75.0, "KoopaRace::*": 85.0, "KoopaRace::Finish": 90.0},
                keep_children={"Course_THI_Huge": {"THIKoopaTalk", "THIKoopaRace", "THIKoopaClaim", "THIHugeStar"}},
            )
            out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.5, use_gpu=True, use_geo=True)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_this3.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] THI:S3 -> {st}★ at {lvl} -> {cur}", flush=True)

    # =========================================================================
    # 5. THI:100c — @coin100-runner donor replay (runs/coin100_thi_jp_v2/thi_82star.m64) + atlas fallback
    # =========================================================================
    if "100c" in miss.get("THI", []) and lvl == (6, 2):
        print("\n=== 2F-5: THI:100c (Donor replay + coin100_thi_jp.json) ===", flush=True)
        w = os.path.join(OUT_DIR, "p1_2f_05_thi_100c")
        epads, ep = nav_2f_course(jp_gen, hdr, cur, WPS_2F_TO_THI_TINY, "Course_THI_Tiny", 13, 2, w, goal_area=2)
        if epads:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_thi_jp_v2/thi_82star.m64")
            dp_path = os.path.join(w, "donor_replay.m64")
            _, gain, max_c, _, _ = replay_jp_course_segment(jp_gen, hdr, epads, donor, 13, want_stars=1, out_path=dp_path)
            if gain >= 1:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, dp_path, want_exit_course=True)
                if st1 >= st + 1:
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_thi100c.m64")
                    C.save_m64(cur, hdr, fp)
                    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!! DONOR] THI:100c -> {st}★ at {lvl} (THI 7/7 COMPLETE!) -> {cur}", flush=True)
            if "100c" in miss.get("THI", []):
                seed = dp_path if max_c >= 30 else ep
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_thi_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
                out = run_atlas_v2(seed, a, os.path.join(w, "solve"), f"stars:{st+1}", 3.0, use_gpu=True, use_geo=True)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                    if st1 >= st + 1:
                        cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_thi100c.m64")
                        C.save_m64(cur, hdr, fp)
                        cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                        _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                        print(f"  [WIN!! ATLAS] THI:100c -> {st}★ at {lvl} -> {cur}", flush=True)

    print(f"\n=== 2F SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
