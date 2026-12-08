#!/usr/bin/env python3
"""Bank 108★ SSL:S6 (Lobby+Basement 100% 7/7!) -> return to 6.2 Upstairs -> sweep ALL 7 2F Upstairs stars (108★ -> 115★):
  - SL:100c, SL:S5 (SL 7/7!)
  - THI:100c, THI:S3 (THI 7/7!)
  - WDW:S3, WDW:100c+S5 (WDW 7/7!)
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator
import jp_core as C
from bank_rr_all3 import splice_pre_divergence
from clear_upstairs_2f import ensure_upstairs_2f
from pass1_helpers import (
    OBRRT_ROOT, OUT_DIR,
    inspect_m64, run_atlas_guided, build_visit_atlas, build_coin100_atlas,
    settle_state, walk_and_enter, enter_course_hub_bridge,
)


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, _ = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]

    # 0. Bank 108★ SSL:S6 from blitz_02_ssl_s6/solve/best.m64!
    cur = os.path.join(OUT_DIR, "ckpt_108star_ssls6.m64")
    if not os.path.exists(cur):
        ssl_win = os.path.join(OUT_DIR, "blitz_02_ssl_s6/solve/best.m64")
        fp, st1, lvl1 = settle_state(jp_gen, hdr, ssl_win)
        assert st1 == 108 and lvl1 == (6, 3), f"Expected 108★ at 6.3, got {st1}★ at {lvl1}"
        C.save_m64(cur, hdr, fp)
        print(f"=== BANKED 108★ SSL:S6 (ALL LOBBY & BASEMENT 100% 7/7 COMPLETE!!) -> {cur} ({len(fp)}f) ===", flush=True)

    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
    print(f"START 2F SWEEP: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # 1. Return 6.3 Basement (SSL exit at (-2918,-870,-875)) -> step right back into SSL -> Exit Course -> 6.1 -> 6.2!
    if lvl == (6, 3):
        print("\n=== 1. Instant 6.3 (SSL exit) -> SSL -> Exit Course -> 6.1 -> 6.2 Upstairs ===", flush=True)
        tmp_pads, _, _ = walk_and_enter(jp_gen, hdr, pads, [(-2905, -1177, -1100), (-2905, -1177, -750)], 8, 1, goal_area=1)
        assert tmp_pads is not None, "Failed stepping back into SSL wall!"
        tmp_p = os.path.join(OUT_DIR, "tmp_ssl_exit_108.m64"); C.save_m64(tmp_p, hdr, tmp_pads)
        lpads, st_l, lvl_l = settle_state(jp_gen, hdr, tmp_p, want_exit_course=True)
        assert lvl_l == (6, 1) and st_l == 108
        lpath = os.path.join(OUT_DIR, "ckpt_108star_lobby.m64"); C.save_m64(lpath, hdr, lpads)
        cur = ensure_upstairs_2f(jp_gen, hdr, lpath)
        _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
        print(f"  [IN 6.2 UPSTAIRS!!] {st}★ at {lvl} -> {cur}", flush=True)

    # 2. SL:100c (108 -> 109★)
    if "100c" in miss.get("SL", []) and lvl == (6, 2):
        print("\n=== 2A. SL:100c (Pre-div splice coin100_sl_jp_v8 + Drop-2 --guide-m64!) ===", flush=True)
        w = os.path.join(OUT_DIR, "b2f_01_sl_100c")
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

    # 3. SL:S5 (109 -> 110★, SL 7/7!)
    if "S5" in miss.get("SL", []) and lvl == (6, 2):
        print("\n=== 2B. SL:S5 (8 Red Coins — Drop-2 --guide-m64 US V081 + OSS_SELECT=route!) ===", flush=True)
        w = os.path.join(OUT_DIR, "b2f_02_sl_s5")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_SL", 10, 5, w, goal_area=1, minutes=0.75)
        if epads:
            v81 = visits[81]
            a = build_visit_atlas(
                {"Course_SL"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=25.0, mission_star=0.0,
                dw_extra={"RedCoin::Next": 75.0, "RedCoin::Chain2": 45.0, "Mission::ReachRedCoinStar": 95.0, "Shell::*": 55.0, "Shell::Drive": 70.0},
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

    # 4. THI:100c (110 -> 111★)
    if "100c" in miss.get("THI", []) and lvl == (6, 2):
        print("\n=== 3A. THI:100c (Pre-div splice coin100_thi_jp_v2 + Drop-2 --guide-m64!) ===", flush=True)
        w = os.path.join(OUT_DIR, "b2f_03_thi_100c")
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

    # 5. THI:S3 (111 -> 112★, THI 7/7!)
    if "S3" in miss.get("THI", []) and lvl == (6, 2):
        print("\n=== 3B. THI:S3 (Koopa Race — Drop-2 --guide-m64 US V077 + #149 npc.rs!) ===", flush=True)
        w = os.path.join(OUT_DIR, "b2f_04_thi_s3")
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

    # 6. WDW:S3 (112 -> 113★)
    if "S3" in miss.get("WDW", []) and lvl == (6, 2):
        print("\n=== 4A. WDW:S3 (Secrets — Drop-2 --guide-m64 US V087 + OSS_SELECT=route!) ===", flush=True)
        w = os.path.join(OUT_DIR, "b2f_05_wdw_s3")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_WDW", 11, 3, w, goal_area=1, minutes=0.75)
        if epads:
            v87 = visits[87]
            a = build_visit_atlas(
                {"Course_WDW"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=35.0, mission_star=0.0,
                dw_extra={"Secrets::Tour": 85.0, "SecretTrigger::Touch": 85.0, "Block::Push": 45.0, "WdwWater::Lower": 65.0, "WdwWater::Raise": 55.0, "Mission::ReachHiddenStar": 95.0},
                keep_children={"Course_WDW": {"WDWSecrets", "WDWSecretsTouch", "WDWStar"}},
            )
            out = run_atlas_guided(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, guide_m64=C.US_M64, guide_rom=C.US_ROM, guide_from=v87["entry_frame"], guide_to=v87["exit_frame"])
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_wdws3.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] WDW:S3 -> {st}★ at {lvl} -> {cur}", flush=True)

    # 7. WDW:100c + S5 (113 -> 115★, WDW 7/7!)
    if ("100c" in miss.get("WDW", []) or "S5" in miss.get("WDW", [])) and lvl == (6, 2):
        need = int("100c" in miss.get("WDW", [])) + int("S5" in miss.get("WDW", []))
        print(f"\n=== 4B. WDW:100c+S5 (+{need}★, Drop-2 --guide-m64 coin100_wdw_jp_v8, NO Teleporter!) ===", flush=True)
        w = os.path.join(OUT_DIR, "b2f_06_wdw_100c_s5")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_WDW", 11, 5, w, goal_area=1, minutes=0.75)
        if epads:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_wdw_jp_v8/best.m64")
            a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_wdw_jp.json"), os.path.join(w, "atlas.json"), st, st + need, hub=(6, 2))
            ad = json.load(open(a))
            ad["config"].setdefault("exclude_directives", []).append("Teleporter::Enter")
            json.dump(ad, open(a, "w"))
            out = run_atlas_guided(ep, a, os.path.join(w, "solve"), f"stars:{st+need}", 2.5, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=137000, guide_to=150360)
            if not out and need > 1:
                out = run_atlas_guided(ep, a, os.path.join(w, "solve_1"), f"stars:{st+1}", 1.5, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=137000, guide_to=150360)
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

    print(f"\n=== 2F BLITZ SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
