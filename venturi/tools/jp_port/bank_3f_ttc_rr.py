#!/usr/bin/env python3
"""Bank ALL 4 remaining 3F Upstairs stars (108★ -> 112★: TTC:S2, TTC:100c -> TTC 7/7!, RR:100c, RR:S6 -> RR 7/7!):
  1. TTC:S2   (108->109★): Instant cached 3F floor -> dial STOPPED(3) (step 6!) -> --mode explore (~20s on 6T!).
  2. TTC:100c (109->110★): From 3F TTC exit -> dial SLOW(0) -> splice coin100_ttc_jp_100star to c=75 (or peak) -> --mode explore coin100_ttc_jp.json!
  3. RR:100c  (110->111★): 1s enter_rr_from_3f Act 1 -> pre-div splice coin100_rr_jp_95star -> --mode explore coin100_rr_jp.json!
  4. RR:S6    (111->112★): 1s enter_rr_from_3f Act 6 -> --mode explore #149 Busy=7 cannon + RRCannonFire!
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C
import castle_nav as N
from bank_rr_all3 import splice_pre_divergence, enter_rr_from_3f
from blitz_115_to_120_ending import find_last_course_spawn, get_3f_ttc_floor
from clear_upstairs_2f import ensure_upstairs_2f
from pass1_helpers import (
    OBRRT_ROOT, OUT_DIR,
    inspect_m64, run_atlas_v2, build_visit_atlas, build_coin100_atlas,
    settle_state,
)


def dial_ttc_from_cur(jp_gen, hdr, cur, target_act, desired_speed, work_dir, cached_enter_best=None):
    """Reach 3F TTC floor (reusing cached_enter_best if given, or walking directly if already on 3F!),
    face -Z cleanly, and sweep w in 0..200 step 6 to dial exact desired_speed (0=SLOW, 3=STOPPED)."""
    os.makedirs(work_dir, exist_ok=True)
    _, pads, st, lvl, *_ = inspect_m64(jp_gen, cur)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)

    if sj.pos[1] >= 2100 and sj.pos[2] >= 5000:
        base_pads = list(pads)
        if abs(sj.pos[0] + 180.0) > 80.0 or abs(sj.pos[2] - 7000.0) > 80.0:
            N.steer_to_point(g, sj, base_pads, -205.0, 2253.0, 7000.0, tol=40.0, max_frames=220, stop_level=14)
            for _ in range(15):
                if sj.action == C.ACT_IDLE: break
                g.step_game(C.NEUTRAL_PAD); base_pads.append(C.NEUTRAL_PAD)
            for _ in range(2):
                sx, sy = N.steer_stick(sj, -205.0, 6400.0)
                p = GamePad(0, sx, sy); g.step_game(p); base_pads.append(p)
            for _ in range(15):
                if sj.action == C.ACT_IDLE: break
                g.step_game(C.NEUTRAL_PAD); base_pads.append(C.NEUTRAL_PAD)
    else:
        base_pads = get_3f_ttc_floor(jp_gen, hdr, cur, work_dir)
        if not base_pads:
            return None, None
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in base_pads: g.step_game(p)
        N.steer_to_point(g, sj, base_pads, -205.0, 2253.0, 7000.0, tol=40.0, max_frames=220, stop_level=14)
        for _ in range(15):
            if sj.action == C.ACT_IDLE: break
            g.step_game(C.NEUTRAL_PAD); base_pads.append(C.NEUTRAL_PAD)
        for _ in range(2):
            sx, sy = N.steer_stick(sj, -205.0, 6400.0)
            p = GamePad(0, sx, sy); g.step_game(p); base_pads.append(p)
        for _ in range(15):
            if sj.action == C.ACT_IDLE: break
            g.step_game(C.NEUTRAL_PAD); base_pads.append(C.NEUTRAL_PAD)

    snap = C.dump_mutable(jp_gen, g)
    for ww in range(0, 2000, 60):
        C.restore_mutable(jp_gen, g, snap); sj.refresh_base()
        tr = list(base_pads)
        for _ in range(ww): g.step_game(C.NEUTRAL_PAD); tr.append(C.NEUTRAL_PAD)
        for _ in range(4): p = GamePad(0x2000, 0, 0); g.step_game(p); tr.append(p)
        for _ in range(2): p = GamePad(0x2000 | C.A_BTN, 0, 0); g.step_game(p); tr.append(p)
        entered = False
        for _ in range(160):
            sx2, sy2 = N.steer_stick(sj, -205.0, 7350.0)
            p = GamePad(0, sx2, sy2); g.step_game(p); tr.append(p)
            if sj.level == 14 or sj.act_select: entered = True; break
        if not entered:
            continue
        ok = N.finish_act_select_in_place(g, sj, tr, 14, target_act, goal_area=1, jp_gen=jp_gen)
        if ok and sj.ttc_speed == desired_speed:
            ep = os.path.join(work_dir, "course_entry.m64")
            C.save_m64(ep, hdr, tr)
            print(f"  [TTC DIAL OK] w={ww} act={sj.act} (want {target_act}) spd={sj.ttc_speed} (want {desired_speed}) f={len(tr)}", flush=True)
            return tr, ep
    print(f"  [TTC DIAL MISS] could not dial speed={desired_speed}", flush=True)
    return None, None


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, _ = C.load_m64(C.US_M64)

    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(OUT_DIR, "ckpt_108star_upstairs.m64")
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
    print(f"START 3F TTC+RR CLOSER: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. TTC:S2 on STOPPED (3) (~15-30s on 6T! Lands at 3F TTC exit (-205,2253,6700)!)
    # =========================================================================
    if "S2" in miss.get("TTC", []) and lvl == (6, 2):
        print("\n=== 1. TTC:S2 on STOPPED (3) (--mode explore!) ===", flush=True)
        w = os.path.join(OUT_DIR, "b3f_01_ttc_s2")
        cached = os.path.join(OUT_DIR, "ttc_verbatim_sweep/enter/best.m64") if st == 108 else None
        epads, ep = dial_ttc_from_cur(jp_gen, hdr, cur, 2, 3, w, cached_enter_best=cached)
        if epads:
            a = build_visit_atlas(
                {"Course_TTC"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=25.0, mission_star=15.0,
                dw_extra={"Platform::Board": 35.0, "Platform::Ride": 35.0, "Pole::Climb": 35.0, "WallKick::Climb": 30.0},
                keep_children={"Course_TTC": {"TTCStar"}},
            )
            out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, use_gpu=True, use_geo=True)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ttcs2.m64")
                    C.save_m64(cur, hdr, fp)
                    _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] TTC:S2 -> {st}★ at {lvl} TTC_miss={miss.get('TTC',[])} -> {cur}", flush=True)

    # =========================================================================
    # 2. TTC:100c (TTC 7/7!) — Dial SLOW(0), splice coin100_ttc_jp_100star to c=68 (rich coin/box area!) -> --mode explore!
    # =========================================================================
    if "100c" in miss.get("TTC", []) and lvl == (6, 2):
        print("\n=== 2. TTC:100c (SLOW=0 -> splice coin100_ttc_jp_100star to c=68 -> --mode explore!) ===", flush=True)
        w = os.path.join(OUT_DIR, "b3f_02_ttc_100c")
        donor_ttc = os.path.join(OBRRT_ROOT, "runs/coin100_ttc_jp_100star.m64")
        _, dp = C.load_m64(donor_ttc)
        d_spawn, d_act, d_spd, _ = find_last_course_spawn(jp_gen, donor_ttc, 14)
        cached = os.path.join(OUT_DIR, "b3f_02_ttc_100c/enter/best.m64") if st == 108 else None
        epads, ep = dial_ttc_from_cur(jp_gen, hdr, cur, d_act, d_spd, w, cached_enter_best=cached)
        if epads:
            # Replay donor_ttc until peak or c=70 (around mid-high climb where ! boxes & blue coin switch give 40+ coins!)
            g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
            for p in epads: g.step_game(p)
            out_s = list(epads)
            c70_idx = None; max_c = 0; max_idx = len(out_s); won_at = None
            st0 = sj.stars
            for p in dp[d_spawn:]:
                g.step_game(p); out_s.append(p)
                if sj.coins > max_c:
                    max_c = sj.coins; max_idx = len(out_s)
                if c70_idx is None and sj.coins >= 70:
                    c70_idx = len(out_s)
                if sj.stars > st0:
                    won_at = len(out_s)
                    break
            print(f"  [TTC SPLICE] max_c={max_c} c70_idx={c70_idx} won_at={won_at}", flush=True)
            if won_at:
                sp_win = os.path.join(w, "ttc_verbatim_win.m64")
                C.save_m64(sp_win, hdr, out_s[:won_at])
                fp, st1, lvl1 = settle_state(jp_gen, hdr, sp_win, want_exit_course=True)
            else:
                seed_pads = out_s[:c70_idx] if c70_idx else out_s[:max_idx]
                sp = os.path.join(w, "ttc_c70_seed.m64")
                C.save_m64(sp, hdr, seed_pads)
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_ttc_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
                out = run_atlas_v2(sp, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.5, use_gpu=True, use_geo=True)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                    if lvl1 != (6, 2):
                        fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                else:
                    fp, st1, lvl1 = None, st, None
            if fp and st1 >= st + 1:
                cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ttc100c.m64")
                C.save_m64(cur, hdr, fp)
                cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!!] TTC:100c -> {st}★ at {lvl} (TTC 7/7 COMPLETE!!) -> {cur}", flush=True)

    # =========================================================================
    # 3. RR:100c — 1s enter_rr_from_3f Act 1 -> splice coin100_rr_jp_95star -> --mode explore!
    # =========================================================================
    if "100c" in miss.get("RR", []) and lvl == (6, 2):
        print("\n=== 3. RR:100c (1s enter_rr_from_3f Act 1 -> splice coin100_rr_jp_95star -> --mode explore!) ===", flush=True)
        w = os.path.join(OUT_DIR, "b3f_03_rr_100c")
        epads, ep = enter_rr_from_3f(jp_gen, hdr, cur, 1, w)
        if epads:
            donor_rr = os.path.join(OBRRT_ROOT, "runs/coin100_rr_jp_95star.m64")
            sp = os.path.join(w, "rr100c_splice.m64")
            _, d_sp, k_keep, won = splice_pre_divergence(jp_gen, hdr, epads, donor_rr, 15, sp, cushion=25)
            if won:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, sp, want_exit_course=True)
            else:
                seed = sp if k_keep > 200 else ep
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_rr_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
                out = run_atlas_v2(seed, a, os.path.join(w, "solve"), f"stars:{st+1}", 3.0, use_gpu=True, use_geo=True)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                    if lvl1 != (6, 2):
                        fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                else:
                    fp, st1, lvl1 = None, st, None
            if fp and st1 >= st + 1:
                cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rr100c.m64")
                C.save_m64(cur, hdr, fp)
                cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!!] RR:100c -> {st}★ at {lvl} RR_miss={miss.get('RR',[])} -> {cur}", flush=True)

    # =========================================================================
    # 4. RR:S6 (RR 7/7!) — enter_rr_from_3f Act 6 -> --mode explore #149 Busy=7 cannon!
    # =========================================================================
    if "S6" in miss.get("RR", []) and lvl == (6, 2):
        print("\n=== 4. RR:S6 (enter_rr_from_3f Act 6 -> --mode explore #149 Busy=7 cannon!) ===", flush=True)
        w = os.path.join(OUT_DIR, "b3f_04_rr_s6")
        epads, ep = enter_rr_from_3f(jp_gen, hdr, cur, 6, w)
        if epads:
            a = build_visit_atlas(
                {"Course_RR"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=35.0, mission_star=0.0,
                dw_extra={"Npc::Talk": 75.0, "Cannon::Enter": 80.0, "Cannon::Fire": 90.0, "RrCarpet::Ride": 45.0, "Object::Break": 35.0},
                keep_children={"Course_RR": {"RRCarpetStart", "RRCarpetHub", "RRCruiser", "RRCannonFire", "RRCannonFlight", "RRCannonBuddy", "RRStar"}},
            )
            out = run_atlas_v2(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.5, use_gpu=True, use_geo=True)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rrs6.m64")
                    C.save_m64(cur, hdr, fp)
                    _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] RR:S6 -> {st}★ at {lvl} (RR 7/7 COMPLETE!!) -> {cur}", flush=True)

    print(f"\n=== 3F TTC+RR CLOSER SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
