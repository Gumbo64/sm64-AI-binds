#!/usr/bin/env python3
"""Bank 7 guaranteed stars right now (101★ -> 108★):
  1. WDW:S3 (101 -> 102★): Tree-export 4/5-secrets cell 13111 from g2f_01_wdw_s3 -> 15s final secret + S3!
  2. ALL 6 TTC STARS (102 -> 108★, TTC 7/7 COMPLETE!) via exact deterministic @coin100-runner JP donors:
     - TTC:100c+S2 (SLOW=0, runs/coin100_ttc_jp_100star.m64) -> +2★
     - TTC:S6      (STOPPED=3, runs/pass1_upstairs/01_ttc_s6.m64) -> +1★
     - TTC:S1      (STOPPED=3, runs/pass1_upstairs/02_ttc_s1.m64) -> +1★
     - TTC:S5      (SLOW=0, runs/pass1_upstairs/03_ttc_s5.m64) -> +1★
     - TTC:S4      (SLOW=0, runs/pass1_upstairs/04_ttc_s4.m64) -> +1★
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator
import jp_core as C
from pass1_helpers import (
    OBRRT_ROOT, OUT_DIR,
    inspect_m64, run_atlas_guided, build_visit_atlas, build_coin100_atlas,
    settle_state, export_best_cell_from_run,
)
from clear_upstairs_2f import ensure_upstairs_2f
from clear_upstairs_3f_finale import nav_ttc
from guided_3f_basement_finale import replay_exact_window


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, _ = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]

    cur = os.path.join(OUT_DIR, "ckpt_101star_upstairs_ready.m64")
    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
    print(f"START BANKING: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # 1. WDW:S3 from 4/5-secrets cell 13111 (g2f_01_wdw_s3/solve/tree.bin) with Drop-2 + OSS_SELECT=route!
    if "S3" in miss.get("WDW", []) and st == 101:
        print("\n=== 1. WDW:S3 (Tree-export 4/5 secrets -> final 1 secret + S3!) ===", flush=True)
        w1 = os.path.join(OUT_DIR, "bank_01_wdw_s3")
        os.makedirs(w1, exist_ok=True)
        seed_4of5 = os.path.join(w1, "wdw_4of5.m64")
        def wdw_sec_score(c, objs):
            left = None
            for o, fi, v in c.get("key", []):
                if objs.get(o) == "WDWSecretsTouch" and fi == 2:
                    left = v
            return (5 - left) if left is not None else -1
        export_best_cell_from_run(os.path.join(OUT_DIR, "g2f_01_wdw_s3/solve"), hdr, seed_4of5, wdw_sec_score, min_frames=170984)
        v87 = visits[87]
        a1 = build_visit_atlas(
            {"Course_WDW"}, os.path.join(w1, "atlas.json"), st, st + 1, hub=(6, 2),
            star_collect=65.0, mission_star=0.0,
            dw_extra={"Secrets::Tour": 90.0, "SecretTrigger::Touch": 90.0, "Block::Push": 40.0, "WdwWater::Lower": 55.0, "WdwWater::Raise": 65.0, "Mission::ReachHiddenStar": 95.0},
            keep_children={"Course_WDW": {"WDWSecrets", "WDWSecretsTouch", "WDWStar"}},
        )
        out1 = run_atlas_guided(seed_4of5, a1, os.path.join(w1, "solve"), f"stars:{st+1}", 1.5, guide_m64=C.US_M64, guide_rom=C.US_ROM, guide_from=v87["entry_frame"], guide_to=v87["exit_frame"])
        if out1:
            fp, st1, lvl1 = settle_state(jp_gen, hdr, out1)
            if st1 >= st + 1 and lvl1 == (6, 2):
                cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_wdws3.m64")
                C.save_m64(cur, hdr, fp)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!!] WDW:S3 -> {st}★ at {lvl} ({len(fp)}f) -> {cur}", flush=True)

    # 2. ALL 6 TTC STARS via exact deterministic @coin100-runner JP donors (exact + --guide-m64)!
    # Inspect exact act/speed/entry frame of each donor dynamically so we match 100%!
    ttc_donors = [
        ("100c", "runs/coin100_ttc_jp_100star.m64", True),
        ("S6",   "runs/pass1_upstairs/01_ttc_s6.m64", False),
        ("S1",   "runs/pass1_upstairs/02_ttc_s1.m64", False),
        ("S5",   "runs/pass1_upstairs/03_ttc_s5.m64", False),
        ("S4",   "runs/pass1_upstairs/04_ttc_s4.m64", False),
    ]
    for tag, donor_rel, is_100c in ttc_donors:
        if tag not in miss.get("TTC", []) or lvl != (6, 2):
            continue
        donor = os.path.join(OBRRT_ROOT, donor_rel)
        if not os.path.exists(donor):
            continue
        # Find exact LAST entry into level 14 in donor
        _, dpads = C.load_m64(donor)
        gd = jp_gen.create_game(); sd = C.FastState(gd, C.JP)
        last = None; in14 = False
        for i, pad in enumerate(dpads):
            gd.step_game(pad)
            now = (sd.level == 14 and not sd.act_select)
            if now and not in14:
                last = (i + 1, sd.act, sd.ttc_speed)
            in14 = now
        g0, act_num, spd = last
        g1 = len(dpads)
        want = (1 + int("S2" in miss.get("TTC", []))) if is_100c else 1
        print(f"\n=== BANK TTC:{tag} (donor={os.path.basename(donor)}@{g0} act={act_num} spd={spd} want +{want}★) ===", flush=True)
        w = os.path.join(OUT_DIR, f"bank_ttc_{tag.lower()}")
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
                print(f"  [WIN!! EXACT!!] TTC:{tag} -> {st}★ at {lvl}, TTC miss={miss.get('TTC',[])} -> {cur}", flush=True)
                continue
        # Fallback: Drop-2 --guide-m64 with OSS_SELECT=route + OSS_SPEED_EXPLORE=0.65!
        if is_100c:
            a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_ttc_jp.json"), os.path.join(w, "atlas.json"), st, st + want, hub=(6, 2))
        else:
            a = build_visit_atlas({"Course_TTC"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2), star_collect=20.0, mission_star=10.0, keep_children={"Course_TTC": {"TTCStar"}})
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
                print(f"  [WIN!! GUIDED!!] TTC:{tag} -> {st}★ at {lvl}, TTC miss={miss.get('TTC',[])} -> {cur}", flush=True)

    print(f"\n=== BANK SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
