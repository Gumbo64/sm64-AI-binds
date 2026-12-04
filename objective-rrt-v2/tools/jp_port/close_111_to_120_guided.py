#!/usr/bin/env python3
"""Complete Pass-1 Closer (111★ -> 120★ + Bowser 3 Grand Star Ending) on 4T!

Starts from ckpt_111star_rr_100c.m64 -> ensure_upstairs_2f (2F!) and banks:
  1. WDW:S3  (112★) — Direct splice #243 v087_wdw_s3_opt.m64 (65% RNG-free, y=1203 low water!) + JP guided fallback
  2. WDW:100c + S5 (113★+114★, WDW 7/7!) — Direct splice coin100_wdw_jp_v8 (y=1203 low water!) + partial closer + JP guided
  3. THI:100c (115★) — Direct splice coin100_thi_jp_v2 + partial closer + JP guided
  4. THI:S3   (116★, THI 7/7!) — US 7310M V077 guided + full Course_THI_Huge explore
  5. SL:100c  (117★) — Direct splice coin100_sl_jp_v8 + 2-stage 10.2 Igloo guided/explore
  6. SL:S5    (118★, SL 7/7!) — US 7310M V081 guided + full Course_SL explore
  7. RR:S6    (119★, RR 7/7!) — 2-stage JP guided v094_opt_d3b0 (Stage 1 k=580 -> Stage 2 upper maze -> S6!)
  8. BitS:S1  (120★) + Bowser 3 Grand Star Ending -> runs/jp120_pass1_full.m64 + 7310M-120star-jp-continuous.m64!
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
    "Door::Enter": 45.0,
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


def get_wdw_staging_pads(jp_gen, hdr, cur_m64, work_dir):
    """Walk ONCE to (-550, 1203, 500) on 2F floor right in front of WDW painting, settled in ACT_IDLE!"""
    _, pads = C.load_m64(cur_m64)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)
    tr = list(pads)
    if sj.level == 6 and sj.area == 2 and sj.pos[1] < 1150:
        # Walk up 2F stairs using proven waypoints from clear_upstairs_2f!
        for tx, ty, tz in [(-1038, 531, 3145), (-932, 1060, 3354), (-758, 1203, 3763), (-550, 1203, 1800)]:
            CN.steer_to_point(g, sj, tr, tx, ty, tz, tol=160.0, max_frames=260, jump_if_high=True)
    # Now on 2F floor (y~1203) -> walk cleanly to (-550, 1203, 500) WITHOUT jumping!
    if sj.level == 6 and sj.area == 2 and 1150 <= sj.pos[1] <= 1700:
        for tx, ty, tz in [(-500.0, 1203.0, 1200.0), (-550.0, 1203.0, 500.0)]:
            CN.steer_to_point(g, sj, tr, tx, ty, tz, tol=100.0, max_frames=260, jump_if_high=False, stop_level=11)
        for _ in range(45):
            if sj.action == C.ACT_IDLE: break
            g.step_game(C.NEUTRAL_PAD); tr.append(C.NEUTRAL_PAD)
        if sj.level == 6 and sj.area == 2 and abs(sj.pos[0] + 550) < 350 and abs(sj.pos[2] - 500) < 350:
            print(f"  [WDW STAGING OK] pos={tuple(round(x,1) for x in sj.pos)} f={len(tr)}", flush=True)
            return tr
    return None


def enter_wdw_low_water(jp_gen, hdr, cur_m64, want_act, work_dir, pre_gp=0, staging_pads=None):
    """Enter WDW (11.1) at EXACT low water (`y=1203`, NO jump!) in 0.5s from staging_pads!"""
    if staging_pads is not None:
        tr = list(staging_pads) + (make_gp_pads(pre_gp) if pre_gp > 0 else [])
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in tr: g.step_game(p)
        for tx, ty, tz in [(-656.0, 1203.0, 150.0), (-656.0, 1203.0, -150.0)]:
            if sj.level == 11 or sj.act_select: break
            CN.steer_to_point(g, sj, tr, tx, ty, tz, tol=60.0, max_frames=200, jump_if_high=False, stop_level=11)
        if sj.level == 11 or sj.act_select:
            ok = CN.finish_act_select_in_place(g, sj, tr, 11, want_act, goal_area=1, jp_gen=jp_gen)
            if ok:
                out_m64 = os.path.join(work_dir, f"wdw_low_act{want_act}_gp{pre_gp}.m64")
                C.save_m64(out_m64, hdr, tr)
                print(f"  [WDW LOW-WATER OK gp={pre_gp}] act={sj.act} pos={tuple(round(x,1) for x in sj.pos)} f={len(tr)}", flush=True)
                return tr, out_m64
    if pre_gp > 0:
        return None, None
    ep, ep_m64 = H.enter_course_hub_bridge(
        jp_gen, hdr, cur_m64, "Upstairs_74to118", "Course_WDW", 11, want_act,
        os.path.join(work_dir, "hub_gp0"), minutes=1.0, dw_extra=DW_2F,
    )
    return ep, ep_m64


def try_100c_donor_then_close(jp_gen, hdr, cur, lv, course_stage, coin100_atlas_name, donor_rel, need_mask, tag, work_dir, max_gp=6, want_act_override=None, is_wdw=False):
    """Generic high-success 100c closer:
      1. Enter cleanly ONCE (for WDW: 0.5s low-water walk with gp=0..max_gp!).
      2. Test direct splice of verified JP donor (if partial >= 78c, finish with 2.5m atlas_search!).
      3. Else run Drop-1 JP-guided `--mode speedup` (4.0m) on unmodified coin100_*_jp.json!
    """
    os.makedirs(work_dir, exist_ok=True)
    donor = os.path.join(ROOT, donor_rel)
    meta, dslice = extract_donor_course_slice(jp_gen, donor, lv, target_bit_mask=need_mask)
    use_act = want_act_override if want_act_override is not None else meta["act"]
    print(f"  Donor {os.path.basename(donor)}: act={meta['act']} slice={meta['slice_len']}f max_c={meta['max_coins']} gained={hex(meta['gained_bits'])}", flush=True)

    staging = get_wdw_staging_pads(jp_gen, hdr, cur, work_dir) if is_wdw else None
    if is_wdw:
        ep0, ep0_m64 = enter_wdw_low_water(jp_gen, hdr, cur, use_act, work_dir, pre_gp=0, staging_pads=staging)
    else:
        ep0, ep0_m64 = H.enter_course_hub_bridge(
            jp_gen, hdr, cur, "Upstairs_74to118", course_stage, lv, use_act,
            os.path.join(work_dir, "hub_gp0"), minutes=1.0, dw_extra=DW_2F,
        )
    if not ep0:
        print(f"  [ENTER FAIL] lv={lv}", flush=True)
        return None

    won, sp_pads, info = try_splice_on_entry(
        jp_gen, ep0, lv, dslice, need_mask,
        try_waits=(0, 1, 2, 3, 4, 5, 6, 8, 10, 12), try_r_trig=(False, True),
    )
    if won:
        w_m64 = os.path.join(work_dir, "direct_win.m64")
        C.save_m64(w_m64, hdr, sp_pads)
        print(f"  [DIRECT SPLICE WIN {tag}!!] {info}", flush=True)
        return w_m64

    best_partial = (info.get("max_coins", 0), sp_pads, info)
    print(f"  [gp=0 splice] max_c={best_partial[0]} info={info}", flush=True)

    # Fast 0.5s GP sweep ONLY when staging_pads is available (WDW) — never repeat 60s hub bridge!
    if is_wdw and staging is not None:
        for gp in range(1, max_gp):
            ep, _ = enter_wdw_low_water(jp_gen, hdr, cur, use_act, work_dir, pre_gp=gp, staging_pads=staging)
            if not ep: continue
            won, sp_p, inf = try_splice_on_entry(
                jp_gen, ep, lv, dslice, need_mask,
                try_waits=(0, 1, 2, 4, 6, 8), try_r_trig=(False,),
            )
            if won:
                w_m64 = os.path.join(work_dir, f"direct_win_gp{gp}.m64")
                C.save_m64(w_m64, hdr, sp_p)
                print(f"  [DIRECT SPLICE WIN {tag} gp={gp}!!] {inf}", flush=True)
                return w_m64
            mc = inf.get("max_coins", 0)
            if mc > best_partial[0]:
                best_partial = (mc, sp_p, inf)
            print(f"  [gp={gp} splice] max_c={mc}", flush=True)

    _, _, st0, *_ = H.inspect_m64(jp_gen, cur)
    a_100 = H.build_coin100_atlas(
        os.path.join(ROOT, f"oss2/atlases/{coin100_atlas_name}"),
        os.path.join(work_dir, f"atlas_{tag}.json"),
        st0, st0 + 1, hub=(6, 2),
    )

    # If we got a high-coin partial (>= 78c!), finish the last coins with 2.0m explore right from the partial!
    if best_partial[0] >= 78 and best_partial[1] is not None:
        p_m64 = os.path.join(work_dir, f"partial_{best_partial[0]}c.m64")
        C.save_m64(p_m64, hdr, best_partial[1])
        print(f"  [CLOSING PARTIAL {best_partial[0]}c!!] {p_m64}", flush=True)
        best = H.run_atlas_v2(p_m64, a_100, os.path.join(work_dir, "solve_partial"), f"stars:{st0 + 1}", 2.5, use_gpu=True, use_geo=True)
        if best:
            return best

    # Otherwise: Drop-1 JP-guided `--mode speedup` on unmodified coin100 atlas!
    ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep0_m64, os.path.join(work_dir, "seed_ready.m64"))
    best = H.run_atlas_guided(
        ready_m64, a_100, os.path.join(work_dir, "solve_guided"),
        f"stars:{st0 + 1}", 4.0,
        guide_m64=donor, guide_rom=C.JP_ROM,
        guide_from=meta["spawn_f"], guide_to=meta["end_f"],
    )
    return best


def main():
    jp_gen = C.SM64GameGenerator.from_file(C.JP_ROM)
    start = sys.argv[1] if len(sys.argv) > 1 else os.path.join(CLEANUP, "ckpt_111star_rr_100c.m64")
    hdr, _ = C.load_m64(start)
    cur = ensure_upstairs_2f(jp_gen, hdr, start)
    _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
    print(f"START PASS-1 CLOSER: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. WDW:S3 (unlocks Act 5! Direct splice #243 v087_wdw_s3_opt.m64!)
    # =========================================================================
    if "S3" in miss.get("WDW", []):
        print("\n=== STEP 1: WDW:S3 (Direct #243 v087_wdw_s3_opt -> JP Guided!) ===", flush=True)
        w = os.path.join(CLEANUP, "c1_wdw_s3")
        os.makedirs(w, exist_ok=True)
        donor = os.path.join(ROOT, "runs/old_star_opt/scout-3/v087_wdw_s3_opt.m64")
        meta, dslice = extract_donor_course_slice(jp_gen, donor, 11, target_bit_mask=0x04)
        won_wdw3 = False
        ep0_m64 = None
        staging = get_wdw_staging_pads(jp_gen, hdr, cur, w)
        for gp in range(0, 6 if staging is not None else 1):
            ep, ep_m64 = enter_wdw_low_water(jp_gen, hdr, cur, 3, w, pre_gp=gp, staging_pads=staging)
            if not ep: continue
            if ep0_m64 is None: ep0_m64 = ep_m64
            won, sp_pads, info = try_splice_on_entry(jp_gen, ep, 11, dslice, 0x04, try_waits=(0, 1, 2, 3, 4, 6, 8, 12), try_r_trig=(False, True))
            if won:
                tmp_w = os.path.join(w, f"direct_win_gp{gp}.m64")
                C.save_m64(tmp_w, hdr, sp_pads)
                print(f"  [DIRECT SPLICE WIN WDW:S3 gp={gp}!!] {info}", flush=True)
                cur, st, lvl, miss = save_ckpt(jp_gen, hdr, tmp_w, "wdw_s3", want_exit_course=False)
                won_wdw3 = True
                break
        if not won_wdw3 and ep0_m64:
            ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep0_m64, os.path.join(w, "seed_ready.m64"))
            a_wdw = H.build_visit_atlas(["Course_WDW"], os.path.join(w, "atlas_wdw_s3.json"), st, st + 1, hub=(6, 2))
            best = H.run_atlas_guided(
                ready_m64, a_wdw, os.path.join(w, "solve_guided"),
                f"stars:{st + 1}", 3.0,
                guide_m64=donor, guide_rom=C.JP_ROM,
                guide_from=meta["spawn_f"], guide_to=meta["end_f"],
            )
            if best:
                cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best, "wdw_s3", want_exit_course=False)

    # =========================================================================
    # 2. WDW:100c + S5 (+2★, WDW 7/7!! coin100_wdw_jp_v8!)
    # =========================================================================
    if "100c" in miss.get("WDW", []) or "S5" in miss.get("WDW", []):
        print("\n=== STEP 2: WDW:100c + S5 (WDW 7/7!! Direct + Partial + JP Guided) ===", flush=True)
        w = os.path.join(CLEANUP, "c2_wdw_100c_s5")
        want_act = 5 if "S3" not in miss.get("WDW", []) else 1
        need_m = (0x40 if "100c" in miss.get("WDW", []) else 0) | (0x10 if "S5" in miss.get("WDW", []) else 0)
        best = try_100c_donor_then_close(
            jp_gen, hdr, cur, 11, "Course_WDW", "coin100_wdw_jp.json",
            "runs/coin100_wdw_jp_v8/best.m64", need_m, "wdw_100c_s5", w,
            max_gp=6, want_act_override=want_act, is_wdw=True,
        )
        if best:
            # Check if we got BOTH or just 100c (if just 100c, finish S5 right inside 11.2/11.1!)
            out_in, st_in, lvl_in = H.settle_state(jp_gen, hdr, best, want_exit_course=False)
            in_m64 = os.path.join(w, "after_best_incourse.m64")
            C.save_m64(in_m64, hdr, out_in)
            _, _, st_chk, lvl_chk, *_, miss_chk = H.inspect_m64(jp_gen, in_m64)
            if "S5" in miss_chk.get("WDW", []) and lvl_chk[0] == 11:
                a_ws5 = H.build_visit_atlas(["Course_WDW", "Course_WDW_Town"], os.path.join(w, "atlas_wdw_s5.json"), st_chk, st_chk + 1, hub=(6, 2))
                best2 = H.run_atlas_v2(in_m64, a_ws5, os.path.join(w, "solve_s5_incourse"), f"stars:{st_chk + 1}", 3.0, use_gpu=True, use_geo=True)
                if best2:
                    cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best2, "wdw_100c_s5", want_exit_course=False)
                else:
                    cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best, "wdw_100c", want_exit_course=True)
            else:
                cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best, "wdw_100c_s5", want_exit_course=(lvl_chk[0] != 6))

    # =========================================================================
    # 3. THI:100c (coin100_thi_jp_v2/best.m64!)
    # =========================================================================
    if "100c" in miss.get("THI", []):
        print("\n=== STEP 3: THI:100c (Direct + Partial + JP Guided) ===", flush=True)
        w = os.path.join(CLEANUP, "c3_thi_100c")
        best = try_100c_donor_then_close(
            jp_gen, hdr, cur, 13, "Course_THI_Huge", "coin100_thi_jp.json",
            "runs/coin100_thi_jp_v2/best.m64", 0x40, "thi_100c", w, max_gp=4,
        )
        if best:
            _, _, _, lvl_b, *_ = H.inspect_m64(jp_gen, best)
            cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best, "thi_100c", want_exit_course=(lvl_b[0] != 6))

    # =========================================================================
    # 4. THI:S3 (THI 7/7! Koopa the Quick Act 3 — US 7310M V077 guided + explore!)
    # =========================================================================
    if "S3" in miss.get("THI", []):
        print("\n=== STEP 4: THI:S3 (THI 7/7! Koopa Race Act 3) ===", flush=True)
        w = os.path.join(CLEANUP, "c4_thi_s3")
        os.makedirs(w, exist_ok=True)
        ep, ep_m64 = H.enter_course_hub_bridge(
            jp_gen, hdr, cur, "Upstairs_74to118", "Course_THI_Huge", 13, 3, w, minutes=1.0, dw_extra=DW_2F,
        )
        if ep:
            ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))
            a_thi = H.build_visit_atlas(["Course_THI_Huge"], os.path.join(w, "atlas_thi_s3.json"), st, st + 1, hub=(6, 2))
            rt = json.load(open(C.ROUTE_JSON))
            v77 = rt["visits"][77]
            best = H.run_atlas_guided(
                ready_m64, a_thi, os.path.join(w, "solve_guided"),
                f"stars:{st + 1}", 3.0,
                guide_m64=C.US_M64, guide_rom=C.US_ROM,
                guide_from=v77["entry_frame"], guide_to=v77["exit_frame"],
            )
            if not best:
                best = H.run_atlas_v2(ready_m64, a_thi, os.path.join(w, "solve_exp"), f"stars:{st + 1}", 3.5, use_gpu=True, use_geo=True)
            if best:
                cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best, "thi_s3", want_exit_course=False)

    # =========================================================================
    # 5. SL:100c (coin100_sl_jp_v8/best.m64 + 2-stage Igloo 10.2!)
    # =========================================================================
    if "100c" in miss.get("SL", []):
        print("\n=== STEP 5: SL:100c (Direct + Partial + 2-Stage Igloo 10.2!) ===", flush=True)
        w = os.path.join(CLEANUP, "c5_sl_100c")
        best = try_100c_donor_then_close(
            jp_gen, hdr, cur, 10, "Course_SL", "coin100_sl_jp.json",
            "runs/coin100_sl_jp_v8/best.m64", 0x40, "sl_100c", w, max_gp=4,
        )
        if best:
            _, _, _, lvl_b, *_ = H.inspect_m64(jp_gen, best)
            cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best, "sl_100c", want_exit_course=(lvl_b[0] != 6))

    # =========================================================================
    # 6. SL:S5 (SL 7/7! US 7310M V081 guided + explore!)
    # =========================================================================
    if "S5" in miss.get("SL", []):
        print("\n=== STEP 6: SL:S5 (SL 7/7! US 7310M Guided + explore) ===", flush=True)
        w = os.path.join(CLEANUP, "c6_sl_s5")
        os.makedirs(w, exist_ok=True)
        ep, ep_m64 = H.enter_course_hub_bridge(
            jp_gen, hdr, cur, "Upstairs_74to118", "Course_SL", 10, 5, w, minutes=1.0, dw_extra=DW_2F,
        )
        if ep:
            ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))
            a_sl = H.build_visit_atlas(["Course_SL"], os.path.join(w, "atlas_sl_s5.json"), st, st + 1, hub=(6, 2))
            rt = json.load(open(C.ROUTE_JSON))
            v81 = rt["visits"][81]
            best = H.run_atlas_guided(
                ready_m64, a_sl, os.path.join(w, "solve_guided"),
                f"stars:{st + 1}", 3.0,
                guide_m64=C.US_M64, guide_rom=C.US_ROM,
                guide_from=v81["entry_frame"], guide_to=v81["exit_frame"],
            )
            if not best:
                best = H.run_atlas_v2(ready_m64, a_sl, os.path.join(w, "solve_exp"), f"stars:{st + 1}", 3.5, use_gpu=True, use_geo=True)
            if best:
                cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best, "sl_s5", want_exit_course=False)

    # =========================================================================
    # 7. RR:S6 (RR 7/7! 2-stage JP guided v094_opt_d3b0 -> S6!)
    # =========================================================================
    if "S6" in miss.get("RR", []):
        print("\n=== STEP 7: RR:S6 (RR 7/7! JP Guided by v094_opt_d3b0.m64!) ===", flush=True)
        w = os.path.join(CLEANUP, "c7_rr_s6")
        os.makedirs(w, exist_ok=True)
        donor = os.path.join(ROOT, "runs/old_star_opt/coin100-runner/v094_opt_d3b0.m64")
        meta, dslice = extract_donor_course_slice(jp_gen, donor, 15, target_bit_mask=0x20)
        ep, ep_m64 = H.enter_course_hub_bridge(
            jp_gen, hdr, cur, "Upstairs_74to118", "Course_RR", 15, 1, w, minutes=1.5, dw_extra=DW_3F_RR,
        )
        if ep:
            seed_pads = list(ep) + list(dslice[:580])
            seed_m64 = os.path.join(w, "seed_k580.m64")
            C.save_m64(seed_m64, hdr, seed_pads)
            ready_m64 = H.ready_for_atlas(jp_gen, hdr, seed_m64, os.path.join(w, "seed_ready.m64"))
            a_rr = H.build_visit_atlas(["Course_RR"], os.path.join(w, "atlas_rr.json"), st, st + 1, hub=(6, 2))
            best = H.run_atlas_guided(
                ready_m64, a_rr, os.path.join(w, "solve_s1"),
                f"stars:{st + 1}", 4.5,
                guide_m64=donor, guide_rom=C.JP_ROM,
                guide_from=meta["spawn_f"] + 575, guide_to=meta["end_f"],
            )
            if best:
                cur, st, lvl, miss = save_ckpt(jp_gen, hdr, best, "rr_s6", want_exit_course=False)

    # =========================================================================
    # 8. FINALE: BitS:S1 (120★) + Bowser 3 Grand Star Ending!
    # =========================================================================
    if st == 119:
        print("\n=== STEP 8: BitS:S1 (120★) + BOWSER 3 GRAND STAR ENDING!! ===", flush=True)
        w = os.path.join(CLEANUP, "c8_bits_b3")
        os.makedirs(w, exist_ok=True)
        ep, ep_m64 = H.enter_course_hub_bridge(
            jp_gen, hdr, cur, "Upstairs_74to118", "Course_BitS", 21, 1, w, minutes=1.5, dw_extra=DW_BITS,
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
