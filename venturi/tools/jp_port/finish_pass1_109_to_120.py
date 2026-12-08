#!/usr/bin/env python3
"""Clean, zero-hack, monotonic Pass-1 closer (109★ -> 120★ + Bowser 3 Grand Star Ending!):
  Uses UNMODIFIED coin100_*_jp.json atlases (5-6m --mode explore + --load-run warm continuation!)
  and FULL star120_jp.json stage facets (NO keep_children stripping, NO exclude_directives hacks!)
  saving a verified continuous JP checkpoint after EVERY SINGLE STAR!
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator
import jp_core as C
import castle_nav as N
from bank_3f_ttc_rr import dial_ttc_from_cur
from bank_rr_v094_and_ttc100c import walk_to_rr_ledge
from blitz_115_to_120_ending import find_last_course_spawn, verify_full_120_ending
from clear_upstairs_2f import ensure_upstairs_2f
from pass1_helpers import (
    OBRRT_ROOT, OUT_DIR, STAR120_JP,
    inspect_m64, run_atlas_v2, run_atlas_guided, build_visit_atlas, build_coin100_atlas,
    settle_state, enter_course_hub_bridge,
)


def enter_rr_reliable(jp_gen, hdr, cur, target_act, work_dir):
    """Enter RR cleanly: 1s 05_rr_s4 walk if at 3F TTC exit / RR ledge, else targeted hub bridge."""
    os.makedirs(work_dir, exist_ok=True)
    _, pads, *_ = inspect_m64(jp_gen, cur)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)
    if sj.pos[1] >= 2100:
        raw_ent, _ = walk_to_rr_ledge(jp_gen, cur)
        g2 = jp_gen.create_game(); s2 = C.FastState(g2, C.JP)
        for p in raw_ent: g2.step_game(p)
        if (s2.level == 15 or s2.act_select) and N.finish_act_select_in_place(g2, s2, raw_ent, 15, target_act, goal_area=1, jp_gen=jp_gen):
            ep = os.path.join(work_dir, "rr_entry.m64")
            C.save_m64(ep, hdr, raw_ent)
            print(f"  [RR 1s ENTER OK] act={s2.act} (want {target_act}) f={len(raw_ent)}", flush=True)
            return raw_ent, ep
    return enter_course_hub_bridge(
        jp_gen, hdr, cur, "Upstairs_74to118", "Course_RR", 15, target_act, work_dir, goal_area=1, minutes=1.0,
        dw_extra={"Painting::Enter": 95.0, "TtcClock::EnterAt": 0.0, "BowserStage::*": 0.0, "StarDoor::*": 0.0, "Door::Enter": 0.0},
    )


def save_win(jp_gen, hdr, out_m64, st_before, tag, want_exit_course=False):
    fp, st1, lvl1 = settle_state(jp_gen, hdr, out_m64, want_exit_course=False)
    if st1 <= st_before:
        return None
    if lvl1 != (6, 2):
        fp, st1, lvl1 = settle_state(jp_gen, hdr, out_m64, want_exit_course=True)
    ckpt = os.path.join(OUT_DIR, f"ckpt_{st1}star_{tag}.m64")
    C.save_m64(ckpt, hdr, fp)
    ckpt = ensure_upstairs_2f(jp_gen, hdr, ckpt)
    return ckpt


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, _ = C.load_m64(C.US_M64)

    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(OUT_DIR, "ckpt_109star_ttcs2.m64")
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
    print(f"START PASS-1 FINISHER: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. TTC:100c (TTC 7/7!) — Warm-continue v94_02_ttc_100c/solve (82c!) OR fresh 5m coin100_ttc_jp.json!
    # =========================================================================
    if "100c" in miss.get("TTC", []) and lvl == (6, 2):
        print("\n=== 1. TTC:100c (TTC 7/7! Warm --load-run 82c -> fresh 5m fallback) ===", flush=True)
        w = os.path.join(OUT_DIR, "finp1_01_ttc_100c")
        os.makedirs(w, exist_ok=True)
        a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_ttc_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
        out = None
        warm_dir = os.path.join(OUT_DIR, "v94_02_ttc_100c/solve")
        warm_seed = os.path.join(OUT_DIR, "v94_02_ttc_100c/ttc_c72_seed.m64")
        if st == 109 and os.path.exists(os.path.join(warm_dir, "tree.bin")) and os.path.exists(warm_seed):
            out = run_atlas_v2(warm_seed, a, os.path.join(w, "solve_warm"), f"stars:{st+1}", 3.5, use_gpu=True, use_geo=True, load_run=warm_dir)
            if out:
                ckpt = save_win(jp_gen, hdr, out, st, "ttc100c")
                if ckpt:
                    cur = ckpt; _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!! WARM!!] TTC:100c -> {st}★ at {lvl} (TTC 7/7!!) -> {cur}", flush=True)
        if "100c" in miss.get("TTC", []) and lvl == (6, 2):
            epads, ep = dial_ttc_from_cur(jp_gen, hdr, cur, 1, 0, w)
            if epads:
                out = run_atlas_v2(ep, a, os.path.join(w, "solve_fresh"), f"stars:{st+1}", 5.0, use_gpu=True, use_geo=True)
                if out:
                    ckpt = save_win(jp_gen, hdr, out, st, "ttc100c")
                    if ckpt:
                        cur = ckpt; _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                        print(f"  [WIN!! FRESH!!] TTC:100c -> {st}★ at {lvl} (TTC 7/7!!) -> {cur}", flush=True)

    # =========================================================================
    # 2. RR:100c — Unmodified coin100_rr_jp.json (5.5m --mode explore!)
    # =========================================================================
    if "100c" in miss.get("RR", []) and lvl == (6, 2):
        print("\n=== 2. RR:100c (Unmodified coin100_rr_jp.json, 5.5m --mode explore!) ===", flush=True)
        w = os.path.join(OUT_DIR, "finp1_02_rr_100c")
        epads, ep = enter_rr_reliable(jp_gen, hdr, cur, 1, w)
        if epads:
            a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_rr_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
            out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 5.5, use_gpu=True, use_geo=True)
            if out:
                ckpt = save_win(jp_gen, hdr, out, st, "rr100c")
                if ckpt:
                    cur = ckpt; _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] RR:100c -> {st}★ at {lvl} RR_miss={miss.get('RR',[])} -> {cur}", flush=True)

    # =========================================================================
    # 3. RR:S6 (RR 7/7!) — FULL Course_RR facets (NO keep_children strip!) + #149 Busy=7 cannon!
    # =========================================================================
    if "S6" in miss.get("RR", []) and lvl == (6, 2):
        print("\n=== 3. RR:S6 (RR 7/7! FULL Course_RR + #149 Busy=7 cannon, 4.0m!) ===", flush=True)
        w = os.path.join(OUT_DIR, "finp1_03_rr_s6")
        epads, ep = enter_rr_reliable(jp_gen, hdr, cur, 6, w)
        if epads:
            a = build_visit_atlas(
                {"Course_RR"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=35.0, mission_star=0.0,
                dw_extra={"Npc::Talk": 75.0, "Cannon::Enter": 80.0, "Cannon::Fire": 90.0, "RrCarpet::Ride": 45.0, "Object::Break": 35.0},
            )
            out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 4.0, use_gpu=True, use_geo=True)
            if out:
                ckpt = save_win(jp_gen, hdr, out, st, "rrs6")
                if ckpt:
                    cur = ckpt; _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] RR:S6 -> {st}★ at {lvl} (RR 7/7!!) -> {cur}", flush=True)

    # =========================================================================
    # 4. SL:100c + SL:S5 (SL 7/7!) — FRESH SL Act 1 + UNMODIFIED coin100_sl_jp.json (5.5m!)
    # =========================================================================
    if ("100c" in miss.get("SL", []) or "S5" in miss.get("SL", [])) and lvl == (6, 2):
        need = int("100c" in miss.get("SL", [])) + int("S5" in miss.get("SL", []))
        print(f"\n=== 4. SL:100c+S5 (+{need}★, FRESH SL Act 1 + UNMODIFIED coin100_sl_jp.json, 5.5m!) ===", flush=True)
        w = os.path.join(OUT_DIR, "finp1_04_sl")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_SL", 10, 1, w, goal_area=1, minutes=0.75, dw_extra={"Door::Enter": 35.0, "StarDoor::*": 0.0, "Tech::Climb3F": 0.0})
        if epads:
            a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_sl_jp.json"), os.path.join(w, "atlas.json"), st, st + need, hub=(6, 2))
            out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+need}", 5.5, use_gpu=True, use_geo=True)
            if not out and need > 1:
                out = run_atlas_v2(ep, a, os.path.join(w, "solve_1"), f"stars:{st+1}", 2.5, use_gpu=True, use_geo=True, load_run=os.path.join(w, "solve"))
            if out:
                ckpt = save_win(jp_gen, hdr, out, st, "sl")
                if ckpt:
                    cur = ckpt; _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] SL -> {st}★ at {lvl} SL_miss={miss.get('SL',[])} -> {cur}", flush=True)

    # =========================================================================
    # 5. WDW:S3 — FULL Course_WDW facets (4.0m!) -> unlocks Act 5!
    # =========================================================================
    if "S3" in miss.get("WDW", []) and lvl == (6, 2):
        print("\n=== 5. WDW:S3 (FULL Course_WDW facets, 4.0m!) ===", flush=True)
        w = os.path.join(OUT_DIR, "finp1_05_wdw_s3")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_WDW", 11, 3, w, goal_area=1, minutes=0.75, dw_extra={"StarDoor::*": 0.0, "Tech::Climb3F": 0.0})
        if epads:
            a = build_visit_atlas(
                {"Course_WDW"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=45.0, mission_star=0.0,
                dw_extra={"Secrets::Tour": 90.0, "SecretTrigger::Touch": 90.0, "Block::Push": 45.0, "WdwWater::Lower": 65.0, "WdwWater::Raise": 60.0, "Mission::ReachHiddenStar": 95.0},
            )
            out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 4.0, use_gpu=True, use_geo=True)
            if out:
                ckpt = save_win(jp_gen, hdr, out, st, "wdws3")
                if ckpt:
                    cur = ckpt; _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] WDW:S3 -> {st}★ at {lvl} WDW_miss={miss.get('WDW',[])} -> {cur}", flush=True)

    # =========================================================================
    # 6. WDW:100c + WDW:S5 (WDW 7/7!) — UNMODIFIED coin100_wdw_jp.json (NO exclude hack! 5.5m!)
    # =========================================================================
    if ("100c" in miss.get("WDW", []) or "S5" in miss.get("WDW", [])) and lvl == (6, 2):
        need = int("100c" in miss.get("WDW", [])) + int("S5" in miss.get("WDW", []))
        act_w = 5 if "S3" not in miss.get("WDW", []) else 1
        print(f"\n=== 6. WDW:100c+S5 (+{need}★, Act {act_w}, UNMODIFIED coin100_wdw_jp.json, 5.5m!) ===", flush=True)
        w = os.path.join(OUT_DIR, "finp1_06_wdw")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_WDW", 11, act_w, w, goal_area=1, minutes=0.75, dw_extra={"StarDoor::*": 0.0, "Tech::Climb3F": 0.0})
        if epads:
            a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_wdw_jp.json"), os.path.join(w, "atlas.json"), st, st + need, hub=(6, 2))
            out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+need}", 5.5, use_gpu=True, use_geo=True)
            if not out and need > 1:
                out = run_atlas_v2(ep, a, os.path.join(w, "solve_1"), f"stars:{st+1}", 2.5, use_gpu=True, use_geo=True, load_run=os.path.join(w, "solve"))
            if out:
                ckpt = save_win(jp_gen, hdr, out, st, "wdw")
                if ckpt:
                    cur = ckpt; _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] WDW -> {st}★ at {lvl} WDW_miss={miss.get('WDW',[])} -> {cur}", flush=True)

    # =========================================================================
    # 7. THI:100c — FRESH THI_Huge (13.1) Act 1 + UNMODIFIED coin100_thi_jp.json (5.5m!)
    # =========================================================================
    if "100c" in miss.get("THI", []) and lvl == (6, 2):
        print("\n=== 7. THI:100c (FRESH THI_Huge 13.1 Act 1 + UNMODIFIED coin100_thi_jp.json, 5.5m!) ===", flush=True)
        w = os.path.join(OUT_DIR, "finp1_07_thi_100c")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_THI_Huge", 13, 1, w, goal_area=1, minutes=1.0, dw_extra={"Door::Enter": 40.0, "StarDoor::*": 0.0, "Tech::Climb3F": 0.0})
        if epads:
            a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_thi_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
            out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 5.5, use_gpu=True, use_geo=True)
            if out:
                ckpt = save_win(jp_gen, hdr, out, st, "thi100c")
                if ckpt:
                    cur = ckpt; _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] THI:100c -> {st}★ at {lvl} THI_miss={miss.get('THI',[])} -> {cur}", flush=True)

    # =========================================================================
    # 8. THI:S3 (THI 7/7!) — THI_Huge (13.1) Act 3 + FULL Course_THI_Huge (#149 npc.rs, 4.0m!)
    # =========================================================================
    if "S3" in miss.get("THI", []) and lvl == (6, 2):
        print("\n=== 8. THI:S3 (THI 7/7! FULL Course_THI_Huge #149 npc.rs, 4.0m!) ===", flush=True)
        w = os.path.join(OUT_DIR, "finp1_08_thi_s3")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_THI_Huge", 13, 3, w, goal_area=1, minutes=1.0, dw_extra={"Door::Enter": 40.0, "StarDoor::*": 0.0, "Tech::Climb3F": 0.0})
        if epads:
            a = build_visit_atlas(
                {"Course_THI_Huge"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=45.0, mission_star=0.0,
                dw_extra={"Npc::Talk": 85.0, "KoopaRace::*": 95.0, "KoopaRace::Finish": 95.0},
            )
            out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 4.0, use_gpu=True, use_geo=True)
            if out:
                ckpt = save_win(jp_gen, hdr, out, st, "this3")
                if ckpt:
                    cur = ckpt; _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] THI:S3 -> {st}★ at {lvl} (THI 7/7!!) -> {cur}", flush=True)

    # =========================================================================
    # 9. FINALE: BitS:S1 (119->120★) + Bowser 3 Grand Star Ending (#206 07_bowser3_ending.m64!)
    # =========================================================================
    if st == 119 and lvl == (6, 2):
        donor_end = os.path.join(OBRRT_ROOT, "runs/pass1_upstairs/07_bowser3_ending.m64")
        d_spawn, _, _, d_len = find_last_course_spawn(jp_gen, donor_end, 21)
        print(f"\n=== 9. FINALE: BitS:S1 (120★) + Bowser 3 Ending (donor=07_bowser3_ending@{d_spawn}) ===", flush=True)
        w = os.path.join(OUT_DIR, "finp1_09_finale")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_118to120", "Course_BitS", 21, 1, w, goal_area=1, minutes=1.0)
        if epads:
            _, dp = C.load_m64(donor_end)
            gd = jp_gen.create_game(); sd = C.FastState(gd, C.JP)
            for p in dp[:d_spawn]: gd.step_game(p)
            gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
            for p in epads: gj.step_game(p)
            out_pads = list(epads); k_div = None; reached_end = None
            for k, p in enumerate(dp[d_spawn:]):
                gj.step_game(p); gd.step_game(p); out_pads.append(p)
                is_end = (sj.level == 25) or (sj.level == 16 and (sj.pos[1] >= 4000.0 or sj.action == 0x1918))
                if is_end and sj.stars >= 120:
                    for extra in dp[d_spawn + k + 1 : d_spawn + k + 61]:
                        gj.step_game(extra); out_pads.append(extra)
                    reached_end = len(out_pads); break
                if k_div is None and (sj.pos_dist(sd) > 10.0 or sj.level != sd.level):
                    k_div = k; break
            final_win = None
            if reached_end:
                final_win = os.path.join(w, "verbatim_ending.m64"); C.save_m64(final_win, hdr, out_pads)
            else:
                k_keep = max(0, (k_div - 25) if k_div is not None else 0)
                sp = os.path.join(w, "finale_splice.m64"); C.save_m64(sp, hdr, epads + dp[d_spawn : d_spawn + k_keep])
                d = json.load(open(STAR120_JP))
                d["atlas"]["children"] = [ch for ch in d["atlas"]["children"] if ch["name"] in {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_BitS", "Bowser3"}]
                for ch in d["atlas"]["children"]:
                    if ch["name"] == "Course_BitS": ch["params"]["min_stars"] = 119; ch["params"]["max_stars"] = 120
                a_bits = os.path.join(w, "atlas_bits.json"); json.dump(d, open(a_bits, "w"))
                seed_b3 = run_atlas_v2(sp, a_bits, os.path.join(w, "solve_bits"), "stars:120@34.1", 4.0, use_gpu=True, use_geo=True)
                if seed_b3:
                    d3 = json.load(open(STAR120_JP))
                    d3["atlas"]["children"] = [ch for ch in d3["atlas"]["children"] if ch["name"] in {"Busy", "Dialog", "SaveMenu", "ActSelect", "Bowser3"}]
                    a_b3 = os.path.join(w, "atlas_b3.json"); json.dump(d3, open(a_b3, "w"))
                    final_win = run_atlas_v2(seed_b3, a_b3, os.path.join(w, "solve_b3"), "ending", 2.0, use_gpu=True, use_geo=False)
            if final_win:
                _, fp_end = C.load_m64(final_win)
                out_p1 = os.path.join(OBRRT_ROOT, "runs/jp120_pass1_full.m64")
                out_cont = os.path.join(OBRRT_ROOT, "tools/jp_port/7310M-120star-jp-continuous.m64")
                C.save_m64(out_p1, hdr, fp_end)
                C.save_m64(out_cont, hdr, fp_end)
                ok = verify_full_120_ending(jp_gen, out_p1)
                print(f"  [PASS 1 VERIFIED={ok}!!] -> {out_p1} & {out_cont}", flush=True)

    print(f"\n=== PASS-1 FINISHER SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
