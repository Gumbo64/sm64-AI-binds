#!/usr/bin/env python3
"""Final Unstoppable Pass-1 Closer (113★ -> 120★ + Bowser 3 Grand Star Ending, 4T)!

Starts from ckpt_113star_wdw_s5.m64 (113★, on 2F floor!) and banks all 7 remaining stars + Ending:
  1. WDW:S3   (114★, WDW 7/7!) — --load-run wdw_114_s3_full/solve (already 4/5 secrets!) + partial export closer
  2. THI:100c (115★) — 2F floor -> Course_THI_Huge Act 1 -> direct splice coin100_thi_jp_v2 + partial closer + explore
  3. THI:S3   (116★, THI 7/7!) — Koopa the Quick Act 3 (boosted with #257 Tech::ThiBlj + bhvKoopaFlag!)
  4. SL:100c  (117★) — direct splice coin100_sl_jp_v8 + 2-stage 10.2 Igloo -> 10.1 100c!
  5. SL:S5    (118★, SL 7/7!) — 8 Red Coins (KoopaShell + RedCoin::Next boosted + --load-run!)
  6. RR:S6    (119★, RR 7/7!) — 2-stage JP-guided v094_opt_d3b0 (--load-run Stage 2 closes last 800f!)
  7. BitS:S1  (120★) + Bowser 3 Grand Star Ending -> runs/jp120_pass1_full.m64 + 7310M-120star-jp-continuous.m64!
"""
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jp_core as C
import castle_nav as CN
import pass1_helpers as H
from clear_upstairs_2f import ensure_upstairs_2f
from splice_pass1_109_to_120 import extract_donor_course_slice, try_splice_on_entry, make_gp_pads, read_cs_byte
from blitz_115_to_120_ending import verify_full_120_ending

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CLEANUP = os.path.join(ROOT, "runs/jp120_cleanup")
PASS1_OUT = os.path.join(ROOT, "runs/jp120_pass1_full.m64")
CONTINUOUS_OUT = os.path.join(ROOT, "tools/jp_port/7310M-120star-jp-continuous.m64")

DW_2F = {
    "Door::Enter": 55.0,
    "Painting::Enter": 95.0,
    "StarDoor::*": 0.0,
    "Tech::Climb3F": 0.0,
    "TtcClock::EnterAt": 0.0,
    "BowserStage::*": 0.0,
}
DW_3F_RR = {
    "Painting::Enter": 95.0,
    "StarDoor::*": 80.0,
    "Tech::Climb3F": 90.0,
    "TtcClock::EnterAt": 0.0,
    "BowserStage::*": 0.0,
    "Door::Enter": 0.0,
}
DW_BITS = {
    "BowserStage::*": 95.0,
    "StarDoor::*": 90.0,
    "Tech::Climb3F": 90.0,
    "TtcClock::EnterAt": 0.0,
    "Painting::Enter": 0.0,
    "Door::Enter": 0.0,
}


def save_ckpt(jp_gen, hdr, best_m64, tag, want_exit_course=False):
    out, st, lvl = H.settle_state(jp_gen, hdr, best_m64, want_exit_course=want_exit_course)
    path = os.path.join(CLEANUP, f"ckpt_{st}star_{tag}.m64")
    C.save_m64(path, hdr, out)
    if lvl == (6, 1):
        path = ensure_upstairs_2f(jp_gen, hdr, path)
    _, _, st_v, lvl_v, *_, miss_v = H.inspect_m64(jp_gen, path)
    print(f"  [SAVED CKPT] {path} -> {st_v}★ at {lvl_v}, missing={miss_v}", flush=True)
    return path, st_v, lvl_v, miss_v


def reenter_local_2f_room(jp_gen, hdr, cur_m64, lv, course_stage, want_act, work_dir):
    """Fast 2F course entry from current 6.2 position using Upstairs_74to118 bridge (1.2m max)."""
    ep, ep_m64 = H.enter_course_hub_bridge(
        jp_gen, hdr, cur_m64, "Upstairs_74to118", course_stage, lv, want_act,
        work_dir, minutes=1.5, dw_extra=DW_2F,
    )
    return ep, ep_m64


def main():
    jp_gen = C.SM64GameGenerator.from_file(C.JP_ROM)
    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(CLEANUP, "ckpt_113star_wdw_s5.m64")
    hdr, _ = C.load_m64(cur)
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
    print(f"START FINAL CLOSER: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. WDW:S3 (114★, WDW 7/7!! Continue wdw_114_s3_full/solve via --load-run!)
    # =========================================================================
    if "S3" in miss.get("WDW", []):
        print("\n=== 1. WDW:S3 (WDW 7/7! Warm --load-run continuation from 4/5 secrets!) ===", flush=True)
        w = os.path.join(CLEANUP, "f1_wdw_s3")
        os.makedirs(w, exist_ok=True)
        prev_solve = os.path.join(CLEANUP, "wdw_114_s3_full/solve")
        prev_atlas = os.path.join(CLEANUP, "wdw_114_s3_full/atlas.json")
        prev_ready = os.path.join(CLEANUP, "wdw_114_s3_full/ready.m64")
        if st == 113 and os.path.exists(prev_solve) and os.path.exists(prev_ready):
            best = H.run_atlas_v2(
                prev_ready, prev_atlas, os.path.join(w, "solve_warm"),
                f"stars:{st + 1}", 3.5, use_gpu=True, use_geo=True, load_run=prev_solve,
            )
            if not best:
                # Try one more warm round with ALL Course_WDW facets (not stripped!)
                a_full = H.build_visit_atlas(
                    ["Course_WDW"], os.path.join(w, "atlas_full.json"), st, st + 1, hub=(6, 2),
                    dw_extra={"Secrets::Tour": 90.0, "SecretTrigger::Touch": 80.0, "Block::Push": 60.0, "WdwWater::Lower": 60.0, "WdwWater::Raise": 55.0, "Mission::ReachHiddenStar": 120.0},
                )
                best = H.run_atlas_v2(prev_ready, a_full, os.path.join(w, "solve_full"), f"stars:{st + 1}", 3.5, use_gpu=True, use_geo=True)
            if best:
                cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best, "wdw_s3", want_exit_course=False)

    # =========================================================================
    # 2. THI:100c (Direct splice coin100_thi_jp_v2 + partial closer + guided!)
    # =========================================================================
    if "100c" in miss.get("THI", []):
        print("\n=== 2. THI:100c (Direct splice coin100_thi_jp_v2 + partial closer!) ===", flush=True)
        w = os.path.join(CLEANUP, "f2_thi_100c")
        os.makedirs(w, exist_ok=True)
        donor = os.path.join(ROOT, "runs/coin100_thi_jp_v2/best.m64")
        meta, dslice = extract_donor_course_slice(jp_gen, donor, 13, target_bit_mask=0x40)
        ep, ep_m64 = reenter_local_2f_room(jp_gen, hdr, cur, 13, "Course_THI_Huge", meta["act"], os.path.join(w, "hub"))
        if ep:
            won, sp_pads, info = try_splice_on_entry(
                jp_gen, ep, 13, dslice, 0x40,
                try_waits=(0, 1, 2, 3, 4, 5, 6, 8, 10, 12, 16), try_r_trig=(False, True),
            )
            print(f"  THI:100c splice: won={won} info={info}", flush=True)
            if won:
                tmp_w = os.path.join(w, "direct_win.m64")
                C.save_m64(tmp_w, hdr, sp_pads)
                _, _, _, lvl_w, *_ = H.inspect_m64(jp_gen, tmp_w)
                cur, st, lvl, miss = save_ckpt(jp_gen, hdr, tmp_w, "thi_100c", want_exit_course=(lvl_w[0] != 6))
            else:
                a_thi100 = H.build_coin100_atlas(
                    os.path.join(ROOT, "oss2/atlases/coin100_thi_jp.json"),
                    os.path.join(w, "atlas_thi_100c.json"), st, st + 1, hub=(6, 2),
                )
                best = None
                mc = info.get("max_coins", 0)
                if mc >= 75 and sp_pads is not None:
                    p_m64 = os.path.join(w, f"partial_thi_{mc}c.m64")
                    C.save_m64(p_m64, hdr, sp_pads)
                    print(f"  [CLOSING THI PARTIAL {mc}c!!]", flush=True)
                    best = H.run_atlas_v2(p_m64, a_thi100, os.path.join(w, "solve_partial"), f"stars:{st + 1}", 2.5, use_gpu=True, use_geo=True)
                if not best:
                    ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))
                    best = H.run_atlas_v2(ready_m64, a_thi100, os.path.join(w, "solve_exp1"), f"stars:{st + 1}", 4.5, use_gpu=True, use_geo=True)
                    if not best:
                        best = H.run_atlas_v2(ready_m64, a_thi100, os.path.join(w, "solve_exp2"), f"stars:{st + 1}", 4.0, use_gpu=True, use_geo=True, load_run=os.path.join(w, "solve_exp1"))
                if best:
                    _, _, _, lvl_b, *_ = H.inspect_m64(jp_gen, best)
                    cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best, "thi_100c", want_exit_course=(lvl_b[0] != 6))

    # =========================================================================
    # 3. THI:S3 (THI 7/7! Koopa the Quick Act 3 — boosted with #257 Tech::ThiBlj!)
    # =========================================================================
    if "S3" in miss.get("THI", []):
        print("\n=== 3. THI:S3 (THI 7/7! Koopa the Quick Act 3) ===", flush=True)
        w = os.path.join(CLEANUP, "f3_thi_s3")
        os.makedirs(w, exist_ok=True)
        ep, ep_m64 = reenter_local_2f_room(jp_gen, hdr, cur, 13, "Course_THI_Huge", 3, os.path.join(w, "hub"))
        if ep:
            ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))
            a_thi3 = H.build_visit_atlas(
                ["Course_THI_Huge"], os.path.join(w, "atlas_thi_s3.json"), st, st + 1, hub=(6, 2),
                dw_extra={"Npc::Talk": 110.0, "KoopaRace::*": 140.0, "Mission::ReachFlag": 140.0, "Star::Collect": 200.0},
            )
            best = H.run_atlas_v2(ready_m64, a_thi3, os.path.join(w, "solve_exp1"), f"stars:{st + 1}", 3.5, use_gpu=True, use_geo=True)
            if not best:
                best = H.run_atlas_v2(ready_m64, a_thi3, os.path.join(w, "solve_exp2"), f"stars:{st + 1}", 3.0, use_gpu=True, use_geo=True, load_run=os.path.join(w, "solve_exp1"))
            if best:
                cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best, "thi_s3", want_exit_course=False)

    # =========================================================================
    # 4. SL:100c (Direct splice + 2-stage 10.2 Igloo -> 100c!)
    # =========================================================================
    if "100c" in miss.get("SL", []):
        print("\n=== 4. SL:100c (Direct splice + 2-Stage 10.2 Igloo -> 100c!) ===", flush=True)
        w = os.path.join(CLEANUP, "f4_sl_100c")
        os.makedirs(w, exist_ok=True)
        donor = os.path.join(ROOT, "runs/coin100_sl_jp_v8/best.m64")
        meta, dslice = extract_donor_course_slice(jp_gen, donor, 10, target_bit_mask=0x40)
        ep, ep_m64 = reenter_local_2f_room(jp_gen, hdr, cur, 10, "Course_SL", meta["act"], os.path.join(w, "hub"))
        if ep:
            won, sp_pads, info = try_splice_on_entry(
                jp_gen, ep, 10, dslice, 0x40,
                try_waits=(0, 1, 2, 3, 4, 6, 8, 12), try_r_trig=(False, True),
            )
            print(f"  SL:100c splice: won={won} info={info}", flush=True)
            if won:
                tmp_w = os.path.join(w, "direct_win.m64")
                C.save_m64(tmp_w, hdr, sp_pads)
                _, _, _, lvl_w, *_ = H.inspect_m64(jp_gen, tmp_w)
                cur, st, lvl, miss = save_ckpt(jp_gen, hdr, tmp_w, "sl_100c", want_exit_course=(lvl_w[0] != 6))
            else:
                a_sl100 = H.build_coin100_atlas(
                    os.path.join(ROOT, "oss2/atlases/coin100_sl_jp.json"),
                    os.path.join(w, "atlas_sl_100c.json"), st, st + 1, hub=(6, 2),
                )
                ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))
                best = None
                mc = info.get("max_coins", 0)
                if mc >= 75 and sp_pads is not None:
                    p_m64 = os.path.join(w, f"partial_sl_{mc}c.m64")
                    C.save_m64(p_m64, hdr, sp_pads)
                    best = H.run_atlas_v2(p_m64, a_sl100, os.path.join(w, "solve_partial"), f"stars:{st + 1}", 2.5, use_gpu=True, use_geo=True)
                if not best:
                    best = H.run_atlas_v2(ready_m64, a_sl100, os.path.join(w, "solve_exp1"), f"stars:{st + 1}", 4.5, use_gpu=True, use_geo=True)
                    if not best:
                        best = H.run_atlas_v2(ready_m64, a_sl100, os.path.join(w, "solve_exp2"), f"stars:{st + 1}", 4.0, use_gpu=True, use_geo=True, load_run=os.path.join(w, "solve_exp1"))
                if best:
                    _, _, _, lvl_b, *_ = H.inspect_m64(jp_gen, best)
                    cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best, "sl_100c", want_exit_course=(lvl_b[0] != 6))

    # =========================================================================
    # 5. SL:S5 (SL 7/7! 8 Red Coins with KoopaShell + RedCoin::Next boosted!)
    # =========================================================================
    if "S5" in miss.get("SL", []):
        print("\n=== 5. SL:S5 (SL 7/7! Shell Shreddin' 8 Red Coins) ===", flush=True)
        w = os.path.join(CLEANUP, "f5_sl_s5")
        os.makedirs(w, exist_ok=True)
        ep, ep_m64 = reenter_local_2f_room(jp_gen, hdr, cur, 10, "Course_SL", 5, os.path.join(w, "hub"))
        if ep:
            ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))
            a_sl5 = H.build_visit_atlas(
                ["Course_SL"], os.path.join(w, "atlas_sl_s5.json"), st, st + 1, hub=(6, 2),
                dw_extra={"RedCoin::Next": 160.0, "RedCoin::Chain2": 140.0, "KoopaShell::Ride": 110.0, "Object::Break": 90.0, "Star::Collect": 200.0},
            )
            best = H.run_atlas_v2(ready_m64, a_sl5, os.path.join(w, "solve_exp1"), f"stars:{st + 1}", 3.5, use_gpu=True, use_geo=True)
            if not best:
                best = H.run_atlas_v2(ready_m64, a_sl5, os.path.join(w, "solve_exp2"), f"stars:{st + 1}", 3.0, use_gpu=True, use_geo=True, load_run=os.path.join(w, "solve_exp1"))
            if best:
                cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best, "sl_s5", want_exit_course=False)

    # =========================================================================
    # 6. RR:S6 (RR 7/7! 2-Stage JP-Guided v094_opt_d3b0 from k=580 dist=0.00!)
    # =========================================================================
    if "S6" in miss.get("RR", []):
        print("\n=== 6. RR:S6 (RR 7/7! 2-Stage JP-Guided v094_opt_d3b0!) ===", flush=True)
        w = os.path.join(CLEANUP, "f6_rr_s6")
        os.makedirs(w, exist_ok=True)
        donor = os.path.join(ROOT, "runs/old_star_opt/coin100-runner/v094_opt_d3b0.m64")
        meta, dslice = extract_donor_course_slice(jp_gen, donor, 15, target_bit_mask=0x20)
        ep, ep_m64 = H.enter_course_hub_bridge(
            jp_gen, hdr, cur, "Upstairs_74to118", "Course_RR", 15, 1,
            os.path.join(w, "hub"), minutes=1.8, dw_extra=DW_3F_RR,
        )
        if ep:
            seed_pads = list(ep) + list(dslice[:580])
            seed_m64 = os.path.join(w, "seed_k580.m64")
            C.save_m64(seed_m64, hdr, seed_pads)
            ready_m64 = H.ready_for_atlas(jp_gen, hdr, seed_m64, os.path.join(w, "seed_ready.m64"))
            a_rr = H.build_visit_atlas(["Course_RR"], os.path.join(w, "atlas_rr_s6.json"), st, st + 1, hub=(6, 2))
            best = H.run_atlas_guided(
                ready_m64, a_rr, os.path.join(w, "solve_s1"),
                f"stars:{st + 1}", 4.0,
                guide_m64=donor, guide_rom=C.JP_ROM,
                guide_from=meta["spawn_f"] + 575, guide_to=meta["end_f"],
            )
            if not best:
                # Stage 2: export furthest node from solve_s1 tree.bin and finish last 800f!
                best_n = (0, None)
                s1_cells = os.path.join(w, "solve_s1/cells.jsonl")
                if os.path.exists(s1_cells):
                    for ln in open(s1_cells):
                        c = json.loads(ln)
                        if c["frames"] > best_n[0]:
                            best_n = (c["frames"], c["node"])
                if best_n[1] is not None:
                    mid_m64 = os.path.join(w, "seed_s2.m64")
                    H.export_tree_node_m64(os.path.join(w, "solve_s1"), best_n[1], hdr, mid_m64)
                    best = H.run_atlas_guided(
                        mid_m64, a_rr, os.path.join(w, "solve_s2"),
                        f"stars:{st + 1}", 4.0,
                        guide_m64=donor, guide_rom=C.JP_ROM,
                        guide_from=meta["spawn_f"] + 900, guide_to=meta["end_f"],
                    )
            if best:
                cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best, "rr_s6", want_exit_course=False)

    # =========================================================================
    # 7. FINALE: BitS:S1 (120★) + Bowser 3 Grand Star Ending!!
    # =========================================================================
    if st == 119:
        print("\n=== 7. FINALE: BitS:S1 (120★) + BOWSER 3 GRAND STAR ENDING!! ===", flush=True)
        w = os.path.join(CLEANUP, "f7_bits_b3")
        os.makedirs(w, exist_ok=True)
        ep, ep_m64 = H.enter_course_hub_bridge(
            jp_gen, hdr, cur, "Upstairs_74to118", "Course_BitS", 21, 1,
            os.path.join(w, "hub"), minutes=1.8, dw_extra=DW_BITS,
        )
        if ep:
            donor_bits = os.path.join(ROOT, "runs/old_star_opt/coin100-runner/v107_opt.m64")
            meta_b, _ = extract_donor_course_slice(jp_gen, donor_bits, 21, target_bit_mask=None, spawn_acts=(0x1932,))
            ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))
            a_bits = H.build_visit_atlas(["Course_BitS", "Course_Bowser3"], os.path.join(w, "atlas_bits.json"), 119, 120)
            best_b = H.run_atlas_guided(
                ready_m64, a_bits, os.path.join(w, "solve_bits"),
                "stars:120@34.1", 4.5,
                guide_m64=donor_bits, guide_rom=C.JP_ROM,
                guide_from=meta_b["spawn_f"], guide_to=meta_b["end_f"],
            )
            if best_b:
                donor_end = os.path.join(ROOT, "runs/pass1_upstairs/07_bowser3_ending.m64")
                best_end = H.run_atlas_guided(
                    best_b, a_bits, os.path.join(w, "solve_b3_end"),
                    "ending", 3.5,
                    guide_m64=donor_end, guide_rom=C.JP_ROM,
                )
                if best_end:
                    shutil.copy2(best_end, PASS1_OUT)
                    shutil.copy2(best_end, CONTINUOUS_OUT)
                    print(f"*** PASS 1 COMPLETE!! Exported {PASS1_OUT} + {CONTINUOUS_OUT} ***", flush=True)
                    verify_full_120_ending(jp_gen, PASS1_OUT)

    print(f"\n=== FINAL STATUS: {cur} -> {st}★ at {lvl}, missing={miss} ===", flush=True)


if __name__ == "__main__":
    main()
