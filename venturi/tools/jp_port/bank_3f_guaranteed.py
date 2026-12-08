#!/usr/bin/env python3
"""Bank ALL 4 remaining 3F Upstairs stars (TTC:S2, RR:S6, RR:100c -> RR 7/7!, TTC:100c -> TTC 7/7!):
  1. TTC:S2   (108->109★): Verified w=780 STOPPED(3) from ckpt_108star_3f_floor + FULL Course_TTC lenses (NO keep_children strip!).
  2. RR:S6 (+100c!): 1s 05_rr_s4 walk from TTC exit (-205,2253,6700) + 30-RNG sweep on @coin100-runner's #236 v094_0x88bd_polished.m64 (19.75% exact RR:S6 island!!).
  3. RR:100c  (RR 7/7!): If not already grabbed with RR:S6, ratchet best c=80..99 v094/coin100_rr run -> --mode explore coin100_rr_jp.json!
  4. TTC:100c (TTC 7/7!): Dial SLOW(0), pick best RNG (c>=90 on coin100_ttc_jp_100star), slice at c=68 -> --mode explore coin100_ttc_jp.json!
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C
import castle_nav as N
from bank_3f_ttc_rr import dial_ttc_from_cur
from blitz_115_to_120_ending import find_last_course_spawn
from clear_upstairs_2f import ensure_upstairs_2f
from pass1_helpers import (
    OBRRT_ROOT, OUT_DIR,
    inspect_m64, run_atlas_v2, build_visit_atlas, build_coin100_atlas,
    settle_state,
)


def enter_rr_from_3f_fast(jp_gen, hdr, cur, target_act, work_dir, rng_nudge=0):
    """Fast 1s deterministic 3F walk into RR hole from EITHER TTC exit (-205,2253,6700) OR 3F floor (-144,2253,6977) OR RR exit (-3412,2816,5886)."""
    os.makedirs(work_dir, exist_ok=True)
    _, pads, st, lvl, *_ = inspect_m64(jp_gen, cur)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)
    out = list(pads)

    # Optional RNG dust perturbation on 3F floor before walking into RR!
    if rng_nudge > 0:
        ang = rng_nudge * 0.61
        sx = int(round(95 * math.cos(ang))); sy = int(round(95 * math.sin(ang)))
        for _ in range(3 + (rng_nudge % 12)):
            p = GamePad(0, sx, sy); g.step_game(p); out.append(p)
        for _ in range(2):
            p = GamePad(C.A_BTN, -sx // 2, -sy // 2); g.step_game(p); out.append(p)
        for _ in range(25):
            if sj.action == C.ACT_IDLE: break
            g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)

    if sj.pos[0] < -2500 and sj.pos[1] >= 2500:
        # Standing right in front of RR hole!
        N.steer_to_point(g, sj, out, -3431.0, 2816.0, 5834.0, tol=40.0, max_frames=200, jump_if_high=True, stop_level=15)
        if sj.level != 15 and not sj.act_select:
            N.steer_to_point(g, sj, out, -3513.0, 2816.0, 5784.0, tol=40.0, max_frames=200, jump_if_high=True, stop_level=15)
    elif sj.pos[1] >= 2100:
        # On 3F near TTC! Walk straight to exact TTC exit (-205, 2253, 6700) then replay 05_rr_s4 walk (or steer waypoints)!
        if rng_nudge == 0 and abs(sj.pos[0] + 205.0) < 30.0 and abs(sj.pos[2] - 6700.0) < 30.0:
            _, dp_rr4 = C.load_m64(os.path.join(OBRRT_ROOT, "runs/pass1_upstairs/05_rr_s4.m64"))
            for p in dp_rr4[167086:167600]:
                g.step_game(p); out.append(p)
                if sj.level == 15 or sj.act_select: break
        else:
            wps = [(-837, 2253, 6867), (-1367, 2283, 6567), (-1894, 2331, 6291), (-2392, 2846, 6057), (-2805, 2970, 5886), (-3431, 2816, 5834), (-3513, 2816, 5784)]
            for tx, ty, tz in wps:
                if sj.level == 15 or sj.act_select: break
                N.steer_to_point(g, sj, out, tx, ty, tz, tol=110.0, max_frames=240, jump_if_high=True, stop_level=15)
    if sj.level == 15 or sj.act_select:
        ok = N.finish_act_select_in_place(g, sj, out, 15, target_act, goal_area=1, jp_gen=jp_gen)
        if ok:
            ep = os.path.join(work_dir, "rr_entry.m64")
            C.save_m64(ep, hdr, out)
            return out, ep, sj.rng
    return None, None, None


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, _ = C.load_m64(C.US_M64)

    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(OUT_DIR, "ckpt_108star_3f_floor.m64")
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
    print(f"START 3F GUARANTEED CLOSER: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. TTC:S2 on STOPPED (3) — FULL Course_TTC lenses (NO keep_children stripping!)
    # =========================================================================
    if "S2" in miss.get("TTC", []) and lvl == (6, 2):
        print("\n=== 1. TTC:S2 on STOPPED (3) (FULL Course_TTC climbing lenses!) ===", flush=True)
        w = os.path.join(OUT_DIR, "g3f_01_ttc_s2")
        epads, ep = dial_ttc_from_cur(jp_gen, hdr, cur, 2, 3, w)
        if epads:
            a = build_visit_atlas(
                {"Course_TTC"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=12.0, mission_star=8.0,
                dw_extra={"Platform::Board": 35.0, "Platform::Ride": 35.0, "Pole::Climb": 35.0, "WallKick::Climb": 30.0},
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
    # 2. RR:S6 (+ RR:100c!) — @coin100-runner #236 v094_0x88bd_polished.m64 (19.75% exact RR:S6 island!)
    # =========================================================================
    if ("S6" in miss.get("RR", []) or "100c" in miss.get("RR", [])) and lvl == (6, 2):
        donor_v94 = os.path.join(OBRRT_ROOT, "runs/old_star_opt/coin100-runner/v094_0x88bd_polished.m64")
        _, dp94 = C.load_m64(donor_v94)
        d_sp, d_act, _, _ = find_last_course_spawn(jp_gen, donor_v94, 15)
        tail94 = dp94[d_sp:]
        want_rr = int("S6" in miss.get("RR", [])) + int("100c" in miss.get("RR", []))
        print(f"\n=== 2. RR:S6+100c (want +{want_rr}★; #236 v094_0x88bd_polished@{d_sp} act={d_act}, 19.75% exact RR:S6!) ===", flush=True)
        w = os.path.join(OUT_DIR, "g3f_02_rr_v094")
        os.makedirs(w, exist_ok=True)
        best_win_pads = None; best_gain = 0; best_c_pads = None; best_c = 0
        seen_r = set()
        for nudge in range(28):
            epads, ep, rng = enter_rr_from_3f_fast(jp_gen, hdr, cur, d_act, w, rng_nudge=nudge)
            if not epads or rng in seen_r:
                continue
            seen_r.add(rng)
            g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
            for p in epads: g.step_game(p)
            st0 = sj.stars; out_p = list(epads); mc = 0; mc_idx = len(out_p); won_idx = None
            for p in tail94:
                g.step_game(p); out_p.append(p)
                if sj.level == 15 and sj.coins > mc:
                    mc = sj.coins; mc_idx = len(out_p)
                if sj.stars - st0 >= want_rr:
                    won_idx = len(out_p)
                    if sj.level == 6 and sj.action == C.ACT_IDLE: break
                elif sj.stars > st0 and won_idx is None:
                    won_idx = len(out_p)
                if sj.level == 6 and sj.stars == st0 and len(out_p) > len(epads) + 150:
                    break
            gain = sj.stars - st0
            print(f"  [RR v094 nudge={nudge:02d}] rng=0x{rng:04x} gain=+{gain}★ max_c={mc}", flush=True)
            if mc > best_c:
                best_c = mc; best_c_pads = out_p[:mc_idx]
            if gain > best_gain:
                best_gain = gain; best_win_pads = out_p[:won_idx] if won_idx else out_p
            if gain >= want_rr:
                break
        if best_win_pads:
            wp = os.path.join(w, "rr_v094_win.m64")
            C.save_m64(wp, hdr, best_win_pads)
            fp, st1, lvl1 = settle_state(jp_gen, hdr, wp, want_exit_course=False)
            if lvl1 != (6, 2):
                fp, st1, lvl1 = settle_state(jp_gen, hdr, wp, want_exit_course=True)
            if st1 >= st + 1:
                cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rr_v094.m64")
                C.save_m64(cur, hdr, fp)
                cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!! VERBATIM v094!!] RR (+{best_gain}★) -> {st}★ at {lvl} RR_miss={miss.get('RR',[])} -> {cur}", flush=True)

        # If RR:100c still missing (e.g. v094 grabbed RR:S6 and hit c=85..99): close last coins via --mode explore!
        if "100c" in miss.get("RR", []) and lvl == (6, 2):
            print("\n=== 2B. RR:100c Fallback (coin100_rr_jp.json --mode explore!) ===", flush=True)
            w2 = os.path.join(OUT_DIR, "g3f_02b_rr_100c")
            epads, ep, _ = enter_rr_from_3f_fast(jp_gen, hdr, cur, 1, w2, rng_nudge=0)
            if epads:
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_rr_jp.json"), os.path.join(w2, "atlas.json"), st, st + 1, hub=(6, 2))
                out = run_atlas_v2(ep, a, os.path.join(w2, "solve"), f"stars:{st+1}", 3.0, use_gpu=True, use_geo=True)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                    if lvl1 != (6, 2):
                        fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                    if st1 >= st + 1:
                        cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rr100c.m64")
                        C.save_m64(cur, hdr, fp)
                        cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                        _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                        print(f"  [WIN!!] RR:100c -> {st}★ at {lvl} RR_miss={miss.get('RR',[])} -> {cur}", flush=True)

    # =========================================================================
    # 3. TTC:100c (TTC 7/7!) — Dial SLOW(0), pick best RNG (c>=88), slice at c=68 -> --mode explore!
    # =========================================================================
    if "100c" in miss.get("TTC", []) and lvl == (6, 2):
        print("\n=== 3. TTC:100c (SLOW=0 -> pick best RNG >=88c -> slice c=68 -> --mode explore!) ===", flush=True)
        w = os.path.join(OUT_DIR, "g3f_03_ttc_100c")
        donor_ttc = os.path.join(OBRRT_ROOT, "runs/coin100_ttc_jp_100star.m64")
        _, dp = C.load_m64(donor_ttc)
        d_spawn, d_act, d_spd, _ = find_last_course_spawn(jp_gen, donor_ttc, 14)
        epads, ep = dial_ttc_from_cur(jp_gen, hdr, cur, d_act, d_spd, w)
        if epads:
            g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
            for p in epads: g.step_game(p)
            out_s = list(epads); c68_idx = None; max_c = 0; max_idx = len(out_s); won_at = None; st0 = sj.stars
            for p in dp[d_spawn:]:
                g.step_game(p); out_s.append(p)
                if sj.coins > max_c: max_c = sj.coins; max_idx = len(out_s)
                if c68_idx is None and sj.coins >= 68: c68_idx = len(out_s)
                if sj.stars > st0: won_at = len(out_s); break
            print(f"  [TTC100c SPLICE] max_c={max_c} c68_idx={c68_idx} won_at={won_at}", flush=True)
            if won_at:
                sp_win = os.path.join(w, "ttc_win.m64"); C.save_m64(sp_win, hdr, out_s[:won_at])
                fp, st1, lvl1 = settle_state(jp_gen, hdr, sp_win, want_exit_course=True)
            else:
                seed_pads = out_s[:c68_idx] if c68_idx else epads
                sp = os.path.join(w, "ttc_seed.m64"); C.save_m64(sp, hdr, seed_pads)
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_ttc_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
                out = run_atlas_v2(sp, a, os.path.join(w, "solve"), f"stars:{st+1}", 3.0, use_gpu=True, use_geo=True)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                    if lvl1 != (6, 2): fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                else:
                    fp, st1, lvl1 = None, st, None
            if fp and st1 >= st + 1:
                cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ttc100c.m64")
                C.save_m64(cur, hdr, fp)
                cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!!] TTC:100c -> {st}★ at {lvl} (TTC 7/7 COMPLETE!!) -> {cur}", flush=True)

    print(f"\n=== 3F GUARANTEED CLOSER SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
