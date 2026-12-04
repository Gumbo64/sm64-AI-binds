#!/usr/bin/env python3
"""Close the FINAL 4 STARS (116★ -> 120★ + Bowser 3 Grand Star Ending, 4T)!

Starts from ckpt_116star_2f_floor.m64 (116★, on 2F floor! Only THI:S3, THI:100c, RR:S6, BitS:S1 + Bowser 3 left!):
  1. THI:S3   (117★) — US 7310M V077 Guided on Course_THI_Huge Act 3 (+ KoopaRace::ReachFlag/Claim!)
  2. THI:100c (118★, THI 7/7!! ALL 2F COMPLETE!) — UNMODIFIED coin100_thi_jp.json (4.5m explore + 4.0m --load-run + coin_step=1 closer!)
  3. RR:S6    (119★, RR 7/7!! ALL 15 COURSES 7/7 COMPLETE!) — 3F -> 2-Stage JP-Guided v094_opt_d3b0!
  4. BitS:S1  (120★) + Bowser 3 Grand Star Ending — #268 v107_reconv.m64 (+7f) + 07_bowser3_ending / V108!
  5. Independent Frame-0 JP WASM verification -> runs/jp120_pass1_full.m64 + tools/jp_port/7310M-120star-jp-continuous.m64!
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
from bank_thi_117_118 import enter_thi_huge_2f, build_thi_ratchet_atlas, export_safe_highest_coin
from splice_pass1_109_to_120 import extract_donor_course_slice
from blitz_115_to_120_ending import verify_full_120_ending

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CLEANUP = os.path.join(ROOT, "runs/jp120_cleanup")
PASS1_OUT = os.path.join(ROOT, "runs/jp120_pass1_full.m64")
CONTINUOUS_OUT = os.path.join(ROOT, "tools/jp_port/7310M-120star-jp-continuous.m64")

DW_3F_RR = {
    "Painting::Enter": 95.0,
    "StarDoor::*": 85.0,
    "Tech::Climb3F": 95.0,
    "TtcClock::EnterAt": 0.0,
    "BowserStage::*": 0.0,
    "Door::Enter": 0.0,
}
DW_BITS = {
    "BowserStage::*": 95.0,
    "StarDoor::*": 95.0,
    "Tech::Climb3F": 95.0,
    "TtcClock::EnterAt": 0.0,
    "Painting::Enter": 0.0,
    "Door::Enter": 0.0,
}


def verified_win(jp_gen, m64_path, want_stars):
    """Return True ONLY if m64_path exists and ACTUALLY reaches >= want_stars on JP WASM!"""
    if not m64_path or not os.path.exists(m64_path):
        return False
    _, _, st_v, *_ = H.inspect_m64(jp_gen, m64_path)
    return st_v >= want_stars


def save_ckpt(jp_gen, hdr, best_m64, tag, want_exit_course=False):
    out, st, lvl = H.settle_state(jp_gen, hdr, best_m64, want_exit_course=want_exit_course)
    path = os.path.join(CLEANUP, f"ckpt_{st}star_{tag}.m64")
    C.save_m64(path, hdr, out)
    if lvl == (6, 1):
        path = ensure_upstairs_2f(jp_gen, hdr, path)
    _, _, st_v, lvl_v, *_, miss_v = H.inspect_m64(jp_gen, path)
    print(f"  [SAVED CKPT] {path} -> {st_v}★ at {lvl_v}, missing={miss_v}", flush=True)
    return path, st_v, lvl_v, miss_v


def main():
    jp_gen = C.SM64GameGenerator.from_file(C.JP_ROM)
    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(CLEANUP, "ckpt_116star_2f_floor.m64")
    hdr, _ = C.load_m64(cur)
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
    print(f"START LAST-4 CLOSER: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. THI:S3 (117★ — Koopa the Quick Act 3 via US 7310M V077 Guided!)
    # =========================================================================
    if "S3" in miss.get("THI", []):
        print("\n=== STEP 1: THI:S3 (US 7310M V077 Koopa Race Guided!) ===", flush=True)
        w = os.path.join(CLEANUP, "last4_01_thi_s3")
        os.makedirs(w, exist_ok=True)
        ep, ep_m64 = enter_thi_huge_2f(jp_gen, hdr, cur, 3, os.path.join(w, "thi_entry_act3.m64"))
        if ep:
            ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))
            a_s3 = H.build_visit_atlas(
                ["Course_THI_Huge"], os.path.join(w, "atlas_thi_s3.json"), st, st + 1, hub=(6, 2),
                dw_extra={
                    "Npc::Talk": 28.0,
                    "KoopaRace::ReachFlag": 180.0,
                    "KoopaRace::Claim": 220.0,
                    "Tech::ThiBlj": 45.0,
                    "Tech::HyperWalk": 45.0,
                    "Star::Collect": 220.0,
                },
            )
            rt = json.load(open(C.ROUTE_JSON))
            v77 = rt["visits"][77]
            best = H.run_atlas_guided(
                ready_m64, a_s3, os.path.join(w, "solve_guided"),
                f"stars:{st + 1}", 3.5,
                guide_m64=C.US_M64, guide_rom=C.US_ROM,
                guide_from=v77["entry_frame"], guide_to=v77["exit_frame"],
            )
            if not verified_win(jp_gen, best, st + 1):
                best = H.run_atlas_v2(
                    ready_m64, a_s3, os.path.join(w, "solve_warm"),
                    f"stars:{st + 1}", 3.0, use_gpu=True, use_geo=True,
                    load_run=os.path.join(w, "solve_guided"),
                )
            if verified_win(jp_gen, best, st + 1):
                cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best, "thi_s3", want_exit_course=False)

    # =========================================================================
    # 2. THI:100c (118★, THI 7/7!! UNMODIFIED coin100_thi_jp.json + --load-run + coin_step=1!)
    # =========================================================================
    if "100c" in miss.get("THI", []):
        print("\n=== STEP 2: THI:100c (THI 7/7!! Unmodified coin100_thi_jp.json + --load-run!) ===", flush=True)
        w = os.path.join(CLEANUP, "last4_02_thi_100c")
        os.makedirs(w, exist_ok=True)
        ep, ep_m64 = enter_thi_huge_2f(jp_gen, hdr, cur, 1, os.path.join(w, "thi_entry_act1.m64"))
        if ep:
            ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))
            # UNMODIFIED coin100_thi_jp.json (exact atlas that won coin100_thi_jp_v2 in 185s!)
            a_unmod = H.build_coin100_atlas(
                os.path.join(ROOT, "oss2/atlases/coin100_thi_jp.json"),
                os.path.join(w, "atlas_thi100_unmod.json"), st, st + 1, hub=(6, 2),
            )
            best = H.run_atlas_v2(ready_m64, a_unmod, os.path.join(w, "solve_r1"), f"stars:{st + 1}", 4.5, use_gpu=True, use_geo=True)
            if not verified_win(jp_gen, best, st + 1):
                best = H.run_atlas_v2(
                    ready_m64, a_unmod, os.path.join(w, "solve_r2"),
                    f"stars:{st + 1}", 4.0, use_gpu=True, use_geo=True,
                    load_run=os.path.join(w, "solve_r1"),
                )
            if not verified_win(jp_gen, best, st + 1):
                # Ratchet from highest-coin safe node in solve_r2 with coin_step=1!
                n_seed = (os.path.getsize(ready_m64) - 1024) // 4
                hi_p, mc = export_safe_highest_coin(jp_gen, hdr, os.path.join(w, "solve_r2"), n_seed, os.path.join(w, "seed_hi.m64"))
                print(f"  [THI R2 HIGH -> {mc}c] {hi_p}", flush=True)
                if hi_p and mc >= 50:
                    a_s1 = build_thi_ratchet_atlas(os.path.join(w, "atlas_s1.json"), st, st + 1, coin_step=1)
                    best = H.run_atlas_v2(hi_p, a_s1, os.path.join(w, "solve_r3"), f"stars:{st + 1}", 3.5, use_gpu=True, use_geo=True)
            if verified_win(jp_gen, best, st + 1):
                cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best, "thi_100c", want_exit_course=True)

    # =========================================================================
    # 3. RR:S6 (119★, RR 7/7!! ALL 15 MAIN COURSES 7/7 COMPLETE!)
    # =========================================================================
    if "S6" in miss.get("RR", []):
        print("\n=== STEP 3: RR:S6 (RR 7/7!! 2-Stage JP-Guided v094_opt_d3b0!) ===", flush=True)
        w = os.path.join(CLEANUP, "last4_03_rr_s6")
        os.makedirs(w, exist_ok=True)
        donor = os.path.join(ROOT, "runs/old_star_opt/coin100-runner/v094_opt_d3b0.m64")
        meta, dslice = extract_donor_course_slice(jp_gen, donor, 15, target_bit_mask=0x20)
        ep, ep_m64 = H.enter_course_hub_bridge(
            jp_gen, hdr, cur, "Upstairs_74to118", "Course_RR", 15, 1,
            os.path.join(w, "hub"), minutes=2.0, dw_extra=DW_3F_RR,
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
            if not verified_win(jp_gen, best, st + 1):
                # Stage 2: export furthest-progress cell from solve_s1 and finish last ~800f!
                best_n = (0, None)
                s1_cells = os.path.join(w, "solve_s1/cells.jsonl")
                if os.path.exists(s1_cells):
                    n_s = (os.path.getsize(ready_m64) - 1024) // 4
                    for ln in open(s1_cells):
                        c = json.loads(ln)
                        if c["frames"] > best_n[0] and c["frames"] > n_s:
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
            if verified_win(jp_gen, best, st + 1):
                cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best, "rr_s6", want_exit_course=False)

    # =========================================================================
    # 4. FINALE: BitS:S1 (120★) + BOWSER 3 GRAND STAR ENDING!!
    # =========================================================================
    if st == 119:
        print("\n=== STEP 4: BitS:S1 (120★) + BOWSER 3 GRAND STAR ENDING!! ===", flush=True)
        w = os.path.join(CLEANUP, "last4_04_bits_b3")
        os.makedirs(w, exist_ok=True)
        ep, ep_m64 = H.enter_course_hub_bridge(
            jp_gen, hdr, cur, "Upstairs_74to118", "Course_BitS", 21, 1,
            os.path.join(w, "hub"), minutes=2.0, dw_extra=DW_BITS,
        )
        if ep:
            donor_bits = os.path.join(ROOT, "runs/old_star_opt/coin100-runner/v107_reconv.m64")
            meta_b, _ = extract_donor_course_slice(jp_gen, donor_bits, 21, target_bit_mask=None, spawn_acts=(0x1932,))
            ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))
            a_bits = H.build_visit_atlas(["Course_BitS", "Course_Bowser3"], os.path.join(w, "atlas_bits.json"), 119, 120)
            best_b = H.run_atlas_guided(
                ready_m64, a_bits, os.path.join(w, "solve_bits"),
                "stars:120@34.1", 4.5,
                guide_m64=donor_bits, guide_rom=C.JP_ROM,
                guide_from=meta_b["spawn_f"], guide_to=meta_b["end_f"],
            )
            if verified_win(jp_gen, best_b, 120):
                donor_end = os.path.join(ROOT, "runs/pass1_upstairs/07_bowser3_ending.m64")
                best_end = H.run_atlas_guided(
                    best_b, a_bits, os.path.join(w, "solve_b3_end"),
                    "ending", 3.5,
                    guide_m64=donor_end, guide_rom=C.JP_ROM,
                )
                if best_end:
                    shutil.copy2(best_end, PASS1_OUT)
                    shutil.copy2(best_end, CONTINUOUS_OUT)
                    print(f"*** PASS 1 120★ + GRAND STAR ENDING COMPLETE!! Exported {PASS1_OUT} + {CONTINUOUS_OUT} ***", flush=True)
                    verify_full_120_ending(jp_gen, PASS1_OUT)

    print(f"\n=== FINAL STATUS: {cur} -> {st}★ at {lvl}, missing={miss} ===", flush=True)


if __name__ == "__main__":
    main()
