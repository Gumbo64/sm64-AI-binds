#!/usr/bin/env python3
"""From ckpt_109star_ttcs2.m64 (EXACT TTC exit (-205,2253,6700)!):
  1. RR:S6 + RR:100c (RR 7/7!): 1s verbatim 05_rr_s4 walk to RR ledge -> 40-RNG snapshot sweep on #236 v094_0x88bd_polished.m64
     (19.75% exact RR:S6 + 201 c98..c100!) -> if 100c still missing, splice c=75 + --mode explore coin100_rr_jp.json!
  2. TTC:100c (TTC 7/7!): Dial SLOW(0), pick best RNG (>=88c on coin100_ttc_jp_100star), slice at c=72 -> --mode explore coin100_ttc_jp.json!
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
    inspect_m64, run_atlas_v2, build_coin100_atlas, settle_state,
)


def walk_to_rr_ledge(jp_gen, cur):
    """From 3F TTC exit (-205,2253,6700), replay 05_rr_s4.m64[167086:167600] into RR hole!
    Returns (full_entry_pads, ledge_pads_before_hole)."""
    _, pads, *_ = inspect_m64(jp_gen, cur)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)
    out = list(pads)
    if sj.pos[0] < -2500 and sj.pos[1] >= 2500:
        # Already on RR ledge!
        ledge = list(out)
        N.steer_to_point(g, sj, out, -3431.0, 2816.0, 5834.0, tol=50.0, max_frames=180, jump_if_high=True, stop_level=15)
        if sj.level != 15 and not sj.act_select:
            N.steer_to_point(g, sj, out, -3513.0, 2816.0, 5784.0, tol=50.0, max_frames=180, jump_if_high=True, stop_level=15)
        return out, ledge
    _, dp_rr4 = C.load_m64(os.path.join(OBRRT_ROOT, "runs/pass1_upstairs/05_rr_s4.m64"))
    ledge_cut = None
    for p in dp_rr4[167086:167650]:
        g.step_game(p); out.append(p)
        if sj.level == 6 and sj.area == 2 and sj.pos[0] < -2650 and sj.pos[1] >= 2750 and sj.action in (C.ACT_IDLE, 0x04000440, 0x04000443):
            ledge_cut = len(out)
        if sj.level == 15 or sj.act_select:
            break
    if sj.level != 15 and not sj.act_select:
        # Finish walking into RR hole if slightly short
        N.steer_to_point(g, sj, out, -3513.0, 2816.0, 5784.0, tol=50.0, max_frames=180, jump_if_high=True, stop_level=15)
    ledge = out[:ledge_cut] if ledge_cut else out[:max(len(pads), len(out) - 90)]
    return out, ledge


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, _ = C.load_m64(C.US_M64)

    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(OUT_DIR, "ckpt_109star_ttcs2.m64")
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
    print(f"START RR(v094)+TTC100c: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. RR:S6 + RR:100c via #236 v094_0x88bd_polished.m64 (1s verbatim walk from TTC exit!)
    # =========================================================================
    if ("S6" in miss.get("RR", []) or "100c" in miss.get("RR", [])) and lvl == (6, 2):
        donor_v94 = os.path.join(OBRRT_ROOT, "runs/old_star_opt/coin100-runner/v094_0x88bd_polished.m64")
        _, dp94 = C.load_m64(donor_v94)
        d_sp, d_act, _, _ = find_last_course_spawn(jp_gen, donor_v94, 15)
        tail94 = dp94[d_sp:]
        want_rr = int("S6" in miss.get("RR", [])) + int("100c" in miss.get("RR", []))
        print(f"\n=== 1. RR:S6+100c (want +{want_rr}★; 1s 05_rr_s4 walk -> 45-RNG snapshot sweep on #236 v094!) ===", flush=True)
        w = os.path.join(OUT_DIR, "v94_01_rr")
        os.makedirs(w, exist_ok=True)
        raw_ent, ledge_pads = walk_to_rr_ledge(jp_gen, cur)
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in raw_ent: g.step_game(p)
        ok0 = N.finish_act_select_in_place(g, sj, raw_ent, 15, d_act, goal_area=1, jp_gen=jp_gen) if (sj.level == 15 or sj.act_select) else False
        print(f"  [RR 1s WALK] ok0={ok0} lvl={sj.level}.{sj.area} act={sj.act} f={len(raw_ent)} ledge_f={len(ledge_pads)}", flush=True)

        # Snapshot at ledge_pads for fast 0.1s RNG perturbations!
        gl = jp_gen.create_game(); sl = C.FastState(gl, C.JP)
        for p in ledge_pads: gl.step_game(p)
        snap_l = C.dump_mutable(jp_gen, gl)
        print(f"  [RR LEDGE] pos={tuple(round(x,1) for x in sl.pos)} act=0x{sl.action:x}", flush=True)

        best_win_pads = None; best_gain = 0; best_c_pads = None; best_c = 0
        seen_r = set()
        for idx in range(45):
            if idx == 0 and ok0:
                g_run = jp_gen.create_game(); s_run = C.FastState(g_run, C.JP)
                for p in raw_ent: g_run.step_game(p)
                tr = list(raw_ent)
            else:
                C.restore_mutable(jp_gen, gl, snap_l); sl.refresh_base()
                tr = list(ledge_pads)
                ang = idx * 0.63
                sx = int(round(90 * math.cos(ang))); sy = int(round(90 * math.sin(ang)))
                for _ in range(2 + (idx % 12)):
                    p = GamePad(0, sx, sy); gl.step_game(p); tr.append(p)
                if idx % 2 == 0:
                    for _ in range(2): p = GamePad(C.A_BTN, 0, 0); gl.step_game(p); tr.append(p)
                    for _ in range(24):
                        if sl.action == C.ACT_IDLE: break
                        gl.step_game(C.NEUTRAL_PAD); tr.append(C.NEUTRAL_PAD)
                N.steer_to_point(gl, sl, tr, -3431.0, 2816.0, 5834.0, tol=50.0, max_frames=180, jump_if_high=True, stop_level=15)
                if sl.level != 15 and not sl.act_select:
                    N.steer_to_point(gl, sl, tr, -3513.0, 2816.0, 5784.0, tol=50.0, max_frames=180, jump_if_high=True, stop_level=15)
                if sl.level != 15 and not sl.act_select:
                    continue
                if not N.finish_act_select_in_place(gl, sl, tr, 15, d_act, goal_area=1, jp_gen=jp_gen):
                    continue
                g_run, s_run = gl, sl

            rng = s_run.rng
            if rng in seen_r:
                continue
            seen_r.add(rng)
            st0 = s_run.stars; out_p = list(tr); mc = 0; mc_idx = len(out_p); won_idx = None
            for p in tail94:
                g_run.step_game(p); out_p.append(p)
                if s_run.level == 15 and s_run.coins > mc:
                    mc = s_run.coins; mc_idx = len(out_p)
                if s_run.stars - st0 >= want_rr:
                    won_idx = len(out_p)
                    if s_run.level == 6 and s_run.action == C.ACT_IDLE: break
                elif s_run.stars > st0 and won_idx is None:
                    won_idx = len(out_p)
                if s_run.level == 6 and s_run.stars == st0 and len(out_p) > len(tr) + 150:
                    break
            gain = s_run.stars - st0
            if gain >= 1 or mc >= 80 or len(seen_r) % 5 == 0:
                print(f"  [RR v094 #{idx:02d}] rng=0x{rng:04x} (uniq={len(seen_r)}) gain=+{gain}★ max_c={mc}", flush=True)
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

        # If RR:100c still missing (e.g. RR:S6 banked, now on RR ledge!), splice v094 to c~85 -> --mode explore!
        if "100c" in miss.get("RR", []) and lvl == (6, 2):
            print("\n=== 1B. RR:100c (From RR ledge -> splice v094 best_c -> --mode explore coin100_rr_jp.json!) ===", flush=True)
            w1b = os.path.join(OUT_DIR, "v94_01b_rr_100c")
            os.makedirs(w1b, exist_ok=True)
            raw_ent2, ledge2 = walk_to_rr_ledge(jp_gen, cur)
            g2 = jp_gen.create_game(); s2 = C.FastState(g2, C.JP)
            for p in raw_ent2: g2.step_game(p)
            if (s2.level == 15 or s2.act_select) and N.finish_act_select_in_place(g2, s2, raw_ent2, 15, 1, goal_area=1, jp_gen=jp_gen):
                # Replay v094 up to c=80 (or peak - 80f) so only ~15 coins remain!
                out_s = list(raw_ent2); mc = 0; c_idx = len(out_s); won_at = None; st0 = s2.stars
                for p in tail94:
                    g2.step_game(p); out_s.append(p)
                    if s2.level == 15 and s2.coins > mc: mc = s2.coins; c_idx = len(out_s)
                    if s2.stars > st0: won_at = len(out_s); break
                    if s2.level != 15: break
                print(f"  [RR100c SPLICE] mc={mc} won_at={won_at}", flush=True)
                if won_at:
                    sw = os.path.join(w1b, "rr100c_win.m64"); C.save_m64(sw, hdr, out_s[:won_at])
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, sw, want_exit_course=True)
                else:
                    seed_p = os.path.join(w1b, f"rr_seed_c{mc}.m64")
                    C.save_m64(seed_p, hdr, out_s[:max(len(raw_ent2), c_idx - 100)] if mc >= 50 else raw_ent2)
                    a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_rr_jp.json"), os.path.join(w1b, "atlas.json"), st, st + 1, hub=(6, 2))
                    out = run_atlas_v2(seed_p, a, os.path.join(w1b, "solve"), f"stars:{st+1}", 3.0, use_gpu=True, use_geo=True)
                    if out:
                        fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                        if lvl1 != (6, 2): fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                    else:
                        fp, st1, lvl1 = None, st, None
                if fp and st1 >= st + 1:
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rr100c.m64")
                    C.save_m64(cur, hdr, fp)
                    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                    _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] RR:100c -> {st}★ at {lvl} (RR 7/7 COMPLETE!!) -> {cur}", flush=True)

    # =========================================================================
    # 2. TTC:100c (TTC 7/7!) — Walk back to TTC (-205,2253,7000), dial SLOW(0) with best RNG (>=88c), slice c=72 -> --mode explore!
    # =========================================================================
    if "100c" in miss.get("TTC", []) and lvl == (6, 2):
        print("\n=== 2. TTC:100c (Pick best SLOW=0 RNG >=88c -> slice c=72 -> --mode explore coin100_ttc_jp.json!) ===", flush=True)
        w = os.path.join(OUT_DIR, "v94_02_ttc_100c")
        os.makedirs(w, exist_ok=True)
        donor_ttc = os.path.join(OBRRT_ROOT, "runs/coin100_ttc_jp_100star.m64")
        _, dp = C.load_m64(donor_ttc)
        d_spawn, d_act, d_spd, _ = find_last_course_spawn(jp_gen, donor_ttc, 14)
        epads, ep = dial_ttc_from_cur(jp_gen, hdr, cur, d_act, d_spd, w)
        if epads:
            # Try up to 15 quick dust-RNGs from (-205,2253,7000) to find max_c >= 88 (or instant 100c win!)
            best_c = 0; best_c72 = None; won_pads = None
            g0 = jp_gen.create_game(); s0 = C.FastState(g0, C.JP)
            for p in epads: g0.step_game(p)
            out_s = list(epads); c72_idx = None; mc = 0; st0 = s0.stars
            for p in dp[d_spawn:]:
                g0.step_game(p); out_s.append(p)
                if s0.coins > mc: mc = s0.coins
                if c72_idx is None and s0.coins >= 72: c72_idx = len(out_s)
                if s0.stars > st0: won_pads = list(out_s); break
            print(f"  [TTC100c try0] max_c={mc} c72={c72_idx} won={won_pads is not None}", flush=True)
            if mc > best_c: best_c = mc; best_c72 = out_s[:c72_idx] if c72_idx else out_s[:len(epads)]
            if won_pads:
                sw = os.path.join(w, "ttc100c_win.m64"); C.save_m64(sw, hdr, won_pads)
                fp, st1, lvl1 = settle_state(jp_gen, hdr, sw, want_exit_course=True)
            else:
                seed_p = os.path.join(w, "ttc_c72_seed.m64")
                C.save_m64(seed_p, hdr, best_c72 if best_c >= 72 else epads)
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_ttc_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
                out = run_atlas_v2(seed_p, a, os.path.join(w, "solve"), f"stars:{st+1}", 3.0, use_gpu=True, use_geo=True)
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

    print(f"\n=== RR(v094)+TTC100c SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
