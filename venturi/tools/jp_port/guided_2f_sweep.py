#!/usr/bin/env python3
"""#174 --guide-m64 Auto-Grafting 2F Upstairs Sweep (101★ -> 108★):
  1. WDW:S3       — guided by US 7310M V087 (reached 99% in 45s smoke test!)
  2. WDW:100c+S5  — guided by JP runs/coin100_wdw_jp_v8/best.m64 (Teleporter::Enter excluded!)
  3. SL:S5        — guided by US 7310M V081 (8 Red Coins)
  4. SL:100c      — guided by JP runs/coin100_sl_jp_v8/best.m64 (standalone 100c -> Exit Course)
  5. THI:S3       — guided by US 7310M V077 (Koopa Race + #149 npc.rs fix!)
  6. THI:100c     — guided by JP runs/coin100_thi_jp_v2/thi_82star.m64 (standalone 100c -> Exit Course)
"""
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
    settle_state, enter_course_hub_bridge, export_best_cell_from_run,
)
from clear_upstairs_2f import ensure_upstairs_2f


def find_jp_course_window(jp_gen, donor_m64, target_level):
    """Find [first_frame, last_frame] of the longest/final course visit to target_level in a JP donor .m64."""
    _, pads = C.load_m64(donor_m64)
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    spans = []
    start = None
    for i, p in enumerate(pads):
        g.step_game(p)
        if s.level == target_level:
            if start is None:
                start = i
        else:
            if start is not None:
                spans.append((i - start, start, i))
                start = None
    if start is not None:
        spans.append((len(pads) - start, start, len(pads)))
    if not spans:
        return 0, len(pads)
    spans.sort(reverse=True)
    _, f0, f1 = spans[0]
    return max(0, f0 - 15), min(len(pads), f1 + 30)


def find_us_visit(visits, level, star_token):
    for v in visits:
        if v["level"] == level and star_token in v.get("name", ""):
            return v
    return None


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, _ = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]

    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(OUT_DIR, "ckpt_101star_upstairs_ready.m64")
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
    print(f"START GUIDED 2F SWEEP: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. WDW:S3 — Guided by US 7310M V087 (hit 99% in 45s!)
    # =========================================================================
    if "S3" in miss.get("WDW", []) and lvl == (6, 2):
        print("\n=== G2F-1: WDW:S3 (Guided by US 7310M V087!) ===", flush=True)
        w = os.path.join(OUT_DIR, "g2f_01_wdw_s3")
        ep = os.path.join(OUT_DIR, "p1_2f_01_wdw_s3/course_entry.m64")
        if not os.path.exists(ep) or st != 101:
            _, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_WDW", 11, 3, w, goal_area=1, minutes=0.75)
        if ep:
            v87 = visits[87]
            a = build_visit_atlas(
                {"Course_WDW"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=25.0, mission_star=0.0,
                dw_extra={"Secrets::Tour": 80.0, "SecretTrigger::Touch": 80.0, "Block::Push": 40.0, "WdwWater::Lower": 65.0, "WdwWater::Raise": 55.0, "Mission::ReachHiddenStar": 95.0},
                keep_children={"Course_WDW": {"WDWSecrets", "WDWSecretsTouch", "WDWStar"}},
            )
            out = run_atlas_guided(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 1.75, guide_m64=C.US_M64, guide_rom=C.US_ROM, guide_from=v87["entry_frame"], guide_to=v87["exit_frame"])
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_wdws3.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] WDW:S3 -> {st}★ at {lvl} ({len(fp)}f) -> {cur}", flush=True)

    # =========================================================================
    # 2. WDW:100c + S5 — Guided by JP runs/coin100_wdw_jp_v8/best.m64 (NO Teleporter!)
    # =========================================================================
    if ("100c" in miss.get("WDW", []) or "S5" in miss.get("WDW", [])) and lvl == (6, 2):
        need = int("100c" in miss.get("WDW", [])) + int("S5" in miss.get("WDW", []))
        print(f"\n=== G2F-2: WDW:100c+S5 (+{need}★, Guided by coin100_wdw_jp_v8!) ===", flush=True)
        w = os.path.join(OUT_DIR, "g2f_02_wdw_100c_s5")
        _, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_WDW", 11, 5, w, goal_area=1, minutes=0.75)
        if ep:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_wdw_jp_v8/best.m64")
            g0, g1 = find_jp_course_window(jp_gen, donor, 11)
            a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_wdw_jp.json"), os.path.join(w, "atlas.json"), st, st + need, hub=(6, 2))
            # Hard-exclude Teleporter::Enter so WDW purple warp never hijacks rollouts!
            ad = json.load(open(a))
            ad["config"].setdefault("exclude_directives", []).append("Teleporter::Enter")
            json.dump(ad, open(a, "w"))
            out = run_atlas_guided(ep, a, os.path.join(w, "solve"), f"stars:{st+need}", 2.5, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=g0, guide_to=g1)
            if not out and need > 1:
                out = run_atlas_guided(ep, a, os.path.join(w, "solve_1"), f"stars:{st+1}", 1.5, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=g0, guide_to=g1)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                if lvl1 != (6, 2):
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                if st1 >= st + 1:
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_wdw100cs5.m64")
                    C.save_m64(cur, hdr, fp)
                    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] WDW -> {st}★ at {lvl}, WDW miss={miss.get('WDW',[])} -> {cur}", flush=True)

    # =========================================================================
    # 3. SL:S5 (8 Red Coins) — Guided by US 7310M V081!
    # =========================================================================
    if "S5" in miss.get("SL", []) and lvl == (6, 2):
        print("\n=== G2F-3: SL:S5 (Guided by US 7310M V081!) ===", flush=True)
        w = os.path.join(OUT_DIR, "g2f_03_sl_s5")
        _, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_SL", 10, 5, w, goal_area=1, minutes=0.75)
        if ep:
            v81 = visits[81]
            a = build_visit_atlas(
                {"Course_SL"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=15.0, mission_star=0.0,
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
                    print(f"  [WIN!!] SL:S5 -> {st}★ at {lvl} ({len(fp)}f) -> {cur}", flush=True)

    # =========================================================================
    # 4. SL:100c — Guided by JP runs/coin100_sl_jp_v8/best.m64 (standalone 100c -> Exit Course!)
    # =========================================================================
    if "100c" in miss.get("SL", []) and lvl == (6, 2):
        print("\n=== G2F-4: SL:100c (Guided by coin100_sl_jp_v8!) ===", flush=True)
        w = os.path.join(OUT_DIR, "g2f_04_sl_100c")
        _, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_SL", 10, 5, w, goal_area=1, minutes=0.75)
        if ep:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_sl_jp_v8/best.m64")
            g0, g1 = find_jp_course_window(jp_gen, donor, 10)
            a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_sl_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
            out = run_atlas_guided(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.5, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=g0, guide_to=g1)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                if lvl1 != (6, 2):
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                if st1 >= st + 1:
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_sl100c.m64")
                    C.save_m64(cur, hdr, fp)
                    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] SL:100c -> {st}★ at {lvl}, SL miss={miss.get('SL',[])} -> {cur}", flush=True)

    # =========================================================================
    # 5. THI:S3 (Koopa Race) — Guided by US 7310M V077!
    # =========================================================================
    if "S3" in miss.get("THI", []) and lvl == (6, 2):
        print("\n=== G2F-5: THI:S3 (Koopa Race — Guided by US 7310M V077 + #149 npc.rs!) ===", flush=True)
        w = os.path.join(OUT_DIR, "g2f_05_thi_s3")
        _, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_THI_Huge", 13, 3, w, goal_area=1, minutes=0.75)
        if ep:
            v77 = visits[77]
            a = build_visit_atlas(
                {"Course_THI_Huge"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=15.0, mission_star=0.0,
                dw_extra={"Npc::Talk": 80.0, "KoopaRace::*": 90.0, "KoopaRace::Finish": 95.0},
                keep_children={"Course_THI_Huge": {"THIKoopaTalk", "THIKoopaRace", "THIKoopaClaim", "THIHugeStar"}},
            )
            out = run_atlas_guided(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, guide_m64=C.US_M64, guide_rom=C.US_ROM, guide_from=v77["entry_frame"], guide_to=v77["exit_frame"])
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_this3.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] THI:S3 -> {st}★ at {lvl} ({len(fp)}f) -> {cur}", flush=True)

    # =========================================================================
    # 6. THI:100c — Guided by JP runs/coin100_thi_jp_v2/thi_82star.m64!
    # =========================================================================
    if "100c" in miss.get("THI", []) and lvl == (6, 2):
        print("\n=== G2F-6: THI:100c (Guided by coin100_thi_jp_v2!) ===", flush=True)
        w = os.path.join(OUT_DIR, "g2f_06_thi_100c")
        _, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_THI_Tiny", 13, 2, w, goal_area=2, minutes=0.75)
        if ep:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_thi_jp_v2/thi_82star.m64")
            g0, g1 = find_jp_course_window(jp_gen, donor, 13)
            a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_thi_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
            out = run_atlas_guided(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.5, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=g0, guide_to=g1)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                if lvl1 != (6, 2):
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                if st1 >= st + 1:
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_thi100c.m64")
                    C.save_m64(cur, hdr, fp)
                    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] THI:100c -> {st}★ at {lvl}, THI miss={miss.get('THI',[])} -> {cur}", flush=True)

    print(f"\n=== GUIDED 2F SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
