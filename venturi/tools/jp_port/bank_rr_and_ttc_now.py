#!/usr/bin/env python3
"""Bank RR:S6 + RR:100c (via #236 v094_0x88bd_polished.m64 19.75% exact RR:S6!) + TTC:S2 (via 02_ttc_s1 STOPPED=3 climb splice!) + TTC:100c!"""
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
    settle_state, enter_course_hub_bridge,
)


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, _ = C.load_m64(C.US_M64)

    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(OUT_DIR, "ckpt_108star_3f_floor.m64")
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
    print(f"START RR+TTC NOW: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. RR:S6 (+ RR:100c!) via #236 v094_0x88bd_polished.m64 (19.75% exact RR:S6 + 201 c98..c100!)
    # =========================================================================
    if ("S6" in miss.get("RR", []) or "100c" in miss.get("RR", [])) and lvl == (6, 2):
        donor_v94 = os.path.join(OBRRT_ROOT, "runs/old_star_opt/coin100-runner/v094_0x88bd_polished.m64")
        _, dp94 = C.load_m64(donor_v94)
        d_sp, d_act, _, _ = find_last_course_spawn(jp_gen, donor_v94, 15)
        tail94 = dp94[d_sp:]
        want_rr = int("S6" in miss.get("RR", [])) + int("100c" in miss.get("RR", []))
        print(f"\n=== 1. RR:S6+100c (want +{want_rr}★; bridge to RR -> snapshot 30-RNG sweep on #236 v094_0x88bd_polished!) ===", flush=True)
        w = os.path.join(OUT_DIR, "now_01_rr_v094")
        os.makedirs(w, exist_ok=True)
        # Enter RR cleanly by disabling TTC/BitS/StarDoor distractions!
        epads, ep = enter_course_hub_bridge(
            jp_gen, hdr, cur, "Upstairs_74to118", "Course_RR", 15, d_act, w, goal_area=1, minutes=0.75,
            dw_extra={"Painting::Enter": 95.0, "TtcClock::EnterAt": 0.0, "BowserStage::*": 0.0, "StarDoor::*": 0.0, "Door::Enter": 0.0},
        )
        if epads:
            # Find frame standing on 3F RR ledge right before jumping into RR hole (for fast 0.15s snapshot RNG sweep!)
            _, base_pads, *_ = inspect_m64(jp_gen, cur)
            g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
            pre_rr = None
            for i, p in enumerate(epads):
                g.step_game(p)
                if i >= len(base_pads) and sj.level == 6 and sj.area == 2 and sj.pos[0] < -2600 and sj.pos[1] >= 2500:
                    pre_rr = i + 1
                if i >= len(base_pads) and (sj.level == 15 or sj.act_select):
                    break
            if pre_rr is None:
                pre_rr = max(len(base_pads), len(epads) - 200)
            ledge_pads = epads[:pre_rr]
            g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
            for p in ledge_pads: g.step_game(p)
            snap_rr = C.dump_mutable(jp_gen, g)
            print(f"  [RR LEDGE SNAP] f={len(ledge_pads)} pos={tuple(round(x,1) for x in sj.pos)} -> testing 30 RNGs on v094!", flush=True)

            best_win_pads = None; best_gain = 0; best_c_pads = None; best_c = 0
            seen_r = set()
            for idx in range(32):
                if idx == 0:
                    # First test the raw bridge entry directly!
                    g2 = jp_gen.create_game(); s2 = C.FastState(g2, C.JP)
                    for p in epads: g2.step_game(p)
                    tr = list(epads)
                    g_run, s_run = g2, s2
                else:
                    C.restore_mutable(jp_gen, g, snap_rr); sj.refresh_base()
                    tr = list(ledge_pads)
                    # Tiny 1..15f dust walk/jump on RR ledge before jumping into RR hole (-3513, 2816, 5784)
                    ang = idx * 0.71
                    sx = int(round(90 * math.cos(ang))); sy = int(round(90 * math.sin(ang)))
                    for _ in range(2 + (idx % 12)):
                        p = GamePad(0, sx, sy); g.step_game(p); tr.append(p)
                    if idx % 3 == 0:
                        for _ in range(2): p = GamePad(C.A_BTN, 0, 0); g.step_game(p); tr.append(p)
                        for _ in range(22):
                            if sj.action == C.ACT_IDLE: break
                            g.step_game(C.NEUTRAL_PAD); tr.append(C.NEUTRAL_PAD)
                    N.steer_to_point(g, sj, tr, -3431.0, 2816.0, 5834.0, tol=50.0, max_frames=180, jump_if_high=True, stop_level=15)
                    if sj.level != 15 and not sj.act_select:
                        N.steer_to_point(g, sj, tr, -3513.0, 2816.0, 5784.0, tol=50.0, max_frames=180, jump_if_high=True, stop_level=15)
                    if sj.level != 15 and not sj.act_select:
                        continue
                    ok = N.finish_act_select_in_place(g, sj, tr, 15, d_act, goal_area=1, jp_gen=jp_gen)
                    if not ok:
                        continue
                    g_run, s_run = g, sj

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
                print(f"  [RR v094 #{idx:02d}] rng=0x{rng:04x} gain=+{gain}★ max_c={mc}", flush=True)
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

            # If RR:100c still missing, run --mode explore from best_c_pads (or fresh RR Act 1) with coin100_rr_jp.json!
            if "100c" in miss.get("RR", []) and lvl == (6, 2):
                print("\n=== 1B. RR:100c (--mode explore coin100_rr_jp.json!) ===", flush=True)
                w1b = os.path.join(OUT_DIR, "now_01b_rr_100c")
                ep2, ep2_p = enter_course_hub_bridge(
                    jp_gen, hdr, cur, "Upstairs_74to118", "Course_RR", 15, 1, w1b, goal_area=1, minutes=0.75,
                    dw_extra={"Painting::Enter": 95.0, "TtcClock::EnterAt": 0.0, "BowserStage::*": 0.0, "StarDoor::*": 0.0, "Door::Enter": 0.0},
                )
                if ep2:
                    # Splice v094 up to c=80 (if it hits c>=70 on this entry!) else use ep2_p
                    g2 = jp_gen.create_game(); s2 = C.FastState(g2, C.JP)
                    for p in ep2: g2.step_game(p)
                    out_s = list(ep2); mc = 0; c_idx = len(out_s)
                    for p in tail94:
                        g2.step_game(p); out_s.append(p)
                        if s2.level == 15 and s2.coins > mc:
                            mc = s2.coins; c_idx = len(out_s)
                        if s2.level != 15: break
                    seed_rr = ep2_p
                    if mc >= 60:
                        seed_rr = os.path.join(w1b, f"rr_c{mc}_seed.m64")
                        C.save_m64(seed_rr, hdr, out_s[:max(len(ep2), c_idx - 60)])
                        print(f"  [RR100c SPLICE] spliced to c={mc} (f={max(len(ep2), c_idx - 60)})!", flush=True)
                    a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_rr_jp.json"), os.path.join(w1b, "atlas.json"), st, st + 1, hub=(6, 2))
                    out = run_atlas_v2(seed_rr, a, os.path.join(w1b, "solve"), f"stars:{st+1}", 3.0, use_gpu=True, use_geo=True)
                    if out:
                        fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                        if lvl1 != (6, 2): fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                        if st1 >= st + 1:
                            cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rr100c.m64")
                            C.save_m64(cur, hdr, fp)
                            cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                            _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                            print(f"  [WIN!!] RR:100c -> {st}★ at {lvl} (RR 7/7 COMPLETE!!) -> {cur}", flush=True)

    # =========================================================================
    # 2. TTC:S2 — Dial STOPPED(3) Act 2 -> splice 02_ttc_s1.m64 climb up to y=-100 (right beside S2!) -> 1.5m explore!
    # =========================================================================
    if "S2" in miss.get("TTC", []) and lvl == (6, 2):
        print("\n=== 2. TTC:S2 (STOPPED=3 -> splice 02_ttc_s1.m64 climb right next to S2 alcove -> 1.5m explore!) ===", flush=True)
        w = os.path.join(OUT_DIR, "now_02_ttc_s2")
        epads, ep = dial_ttc_from_cur(jp_gen, hdr, cur, 2, 3, w)
        if epads:
            donor_s1 = os.path.join(OBRRT_ROOT, "runs/pass1_upstairs/02_ttc_s1.m64")
            _, dps1 = C.load_m64(donor_s1)
            d_sp1, _, _, _ = find_last_course_spawn(jp_gen, donor_s1, 14)
            # Replay 02_ttc_s1.m64 on STOPPED=3 until Mario passes y >= -1200 (right below Pit & Pendulums S2!)
            g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
            for p in epads: g.step_game(p)
            out_s = list(epads); best_y = -9999; cut_i = len(out_s)
            for p in dps1[d_sp1:]:
                g.step_game(p); out_s.append(p)
                if sj.level != 14: break
                if sj.pos[1] > best_y:
                    best_y = sj.pos[1]; cut_i = len(out_s)
                if sj.pos[1] >= 100.0:
                    cut_i = len(out_s)
                    break
            sp = os.path.join(w, "ttc_s2_high_seed.m64")
            C.save_m64(sp, hdr, out_s[:cut_i])
            print(f"  [TTC:S2 CLIMB SPLICE] 02_ttc_s1@{d_sp1} -> best_y={best_y:.1f} f={cut_i} (+{cut_i - len(epads)}f)!", flush=True)
            a = build_visit_atlas(
                {"Course_TTC"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=35.0, mission_star=20.0,
                dw_extra={"Platform::Board": 35.0, "Platform::Ride": 35.0, "Pole::Climb": 35.0, "WallKick::Climb": 30.0},
            )
            out = run_atlas_v2(sp, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, use_gpu=True, use_geo=True)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ttcs2.m64")
                    C.save_m64(cur, hdr, fp)
                    _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] TTC:S2 -> {st}★ at {lvl} TTC_miss={miss.get('TTC',[])} -> {cur}", flush=True)

    print(f"\n=== RR+TTC NOW SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
