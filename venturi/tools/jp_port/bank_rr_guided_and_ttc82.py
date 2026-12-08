#!/usr/bin/env python3
"""Bank TTC:100c (ratchet 82c node=13474 -> TTC 7/7!) + RR:S6 + RR:100c (splice #236 v094 +590f -> Drop-2 --guide-m64 turned(pad, cam_diff) -> RR 7/7!)!"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C
import castle_nav as N
from blitz_115_to_120_ending import find_last_course_spawn
from clear_upstairs_2f import ensure_upstairs_2f
from pass1_helpers import (
    OBRRT_ROOT, OUT_DIR,
    inspect_m64, run_atlas_v2, run_atlas_guided, build_visit_atlas, build_coin100_atlas,
    settle_state, ready_for_atlas, export_tree_node_m64,
)


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, _ = C.load_m64(C.US_M64)

    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(OUT_DIR, "ckpt_109star_ttcs2.m64")
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
    print(f"START TTC82+RR-GUIDED: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. TTC:100c (109 -> 110★, TTC 7/7!) — Ratchet 82c node=13474 from v94_02_ttc_100c/solve/tree.bin!
    # =========================================================================
    if "100c" in miss.get("TTC", []) and st == 109 and lvl == (6, 2):
        prev_run = os.path.join(OUT_DIR, "v94_02_ttc_100c/solve")
        if os.path.exists(os.path.join(prev_run, "tree.bin")):
            print("\n=== 1. TTC:100c (Ratchet 82c node=13474 -> final 18 coins -> TTC 7/7!!) ===", flush=True)
            w = os.path.join(OUT_DIR, "r3f_01_ttc_100c")
            os.makedirs(w, exist_ok=True)
            seed = os.path.join(w, "ttc_82c_seed.m64")
            export_tree_node_m64(prev_run, 13474, hdr, seed)
            g = jp_gen.create_game(); s = C.FastState(g, C.JP)
            _, spads = C.load_m64(seed)
            for p in spads: g.step_game(p)
            print(f"  [RATCHET 82c] node=13474 f={len(spads)} lvl={s.level}.{s.area} c={s.coins} pos=({s.pos[0]:.0f},{s.pos[1]:.0f},{s.pos[2]:.0f})", flush=True)
            a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_ttc_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
            out = run_atlas_v2(seed, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.0, use_gpu=True, use_geo=True)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                if lvl1 != (6, 2):
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                if st1 >= st + 1:
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ttc100c.m64")
                    C.save_m64(cur, hdr, fp)
                    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                    _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!! 110★!!] TTC:100c -> {st}★ at {lvl} (TTC 7/7 COMPLETE!!) -> {cur}", flush=True)

    # =========================================================================
    # 2. RR:S6 + RR:100c via splice #236 v094_0x88bd_polished +590f -> Drop-2 --guide-m64 (auto cam_diff!)
    # =========================================================================
    if ("S6" in miss.get("RR", []) or "100c" in miss.get("RR", [])) and lvl == (6, 2):
        donor_v94 = os.path.join(OBRRT_ROOT, "runs/old_star_opt/coin100-runner/v094_0x88bd_polished.m64")
        _, dp94 = C.load_m64(donor_v94)
        d_sp, d_act, _, d_len = find_last_course_spawn(jp_gen, donor_v94, 15)
        want_rr = int("S6" in miss.get("RR", [])) + int("100c" in miss.get("RR", []))
        print(f"\n=== 2. RR:S6+100c (want +{want_rr}★; splice v094 +590f -> Drop-2 --guide-m64 auto cam_diff!) ===", flush=True)
        w = os.path.join(OUT_DIR, "r3f_02_rr_v094_guided")
        os.makedirs(w, exist_ok=True)
        _, pads, *_ = inspect_m64(jp_gen, cur)
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in pads: g.step_game(p)
        # Ensure we are at 3F TTC exit (-205,2253,6700) — if we just Exit-Coursed from TTC:100c, cur is at 6.2 stairs!
        if sj.pos[1] < 2100:
            # Enter RR directly via 109★ or bridge; wait if st==110 (at 6.2 stairs), use bridge to RR!
            from pass1_helpers import enter_course_hub_bridge
            tr, _ = enter_course_hub_bridge(
                jp_gen, hdr, cur, "Upstairs_74to118", "Course_RR", 15, d_act, w, goal_area=1, minutes=0.75,
                dw_extra={"Painting::Enter": 95.0, "TtcClock::EnterAt": 0.0, "BowserStage::*": 0.0, "StarDoor::*": 0.0, "Door::Enter": 0.0},
            )
            if tr:
                g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
                for p in tr: g.step_game(p)
        else:
            tr = list(pads)
            # 1 GP so Goomba passes 0.00u exact!
            for _ in range(2): p = GamePad(C.A_BTN, 0, 0); g.step_game(p); tr.append(p)
            for _ in range(6): g.step_game(C.NEUTRAL_PAD); tr.append(C.NEUTRAL_PAD)
            for _ in range(2): p = GamePad(0x2000, 0, 0); g.step_game(p); tr.append(p)
            for _ in range(50): g.step_game(C.NEUTRAL_PAD); tr.append(C.NEUTRAL_PAD)
            _, dp_rr4 = C.load_m64(os.path.join(OBRRT_ROOT, "runs/pass1_upstairs/05_rr_s4.m64"))
            for p in dp_rr4[167086:167650]:
                g.step_game(p); tr.append(p)
                if sj.level == 15 or sj.act_select: break
            if not ((sj.level == 15 or sj.act_select) and N.finish_act_select_in_place(g, sj, tr, 15, d_act, goal_area=1, jp_gen=jp_gen)):
                tr = None

        if tr:
            # Splice v094 up to k=590 (0.00u exact before k=607 cam yaw diff!)
            gd = jp_gen.create_game(); sd = C.FastState(gd, C.JP)
            for p in dp94[:d_sp]: gd.step_game(p)
            out_s = list(tr)
            k_keep = 0
            for k, p in enumerate(dp94[d_sp : d_sp + 600]):
                g.step_game(p); gd.step_game(p); out_s.append(p)
                if sj.pos_dist(sd) > 8.0 or sj.level != 15:
                    break
                k_keep = k + 1
            k_cut = max(0, k_keep - 15)
            sp = os.path.join(w, "rr_v094_splice.m64")
            C.save_m64(sp, hdr, tr + dp94[d_sp : d_sp + k_cut])
            sr = ready_for_atlas(jp_gen, hdr, sp, os.path.join(w, "rr_v094_ready.m64"))
            g2 = jp_gen.create_game(); s2 = C.FastState(g2, C.JP)
            _, rp = C.load_m64(sr)
            for p in rp: g2.step_game(p)
            print(f"  [RR v094 SPLICE] kept +{k_cut}f -> f={len(rp)} c={s2.coins} busy={s2.busy()} pos=({s2.pos[0]:.0f},{s2.pos[1]:.0f},{s2.pos[2]:.0f})", flush=True)

            # 1) Try RR:S6 (or RR:100c+S6!) with Drop-2 --guide-m64 v094_0x88bd_polished (auto cam_diff!)
            a_s6 = build_visit_atlas(
                {"Course_RR"}, os.path.join(w, "atlas_s6.json"), st, st + want_rr, hub=(6, 2),
                star_collect=50.0, mission_star=0.0,
                dw_extra={"Npc::Talk": 80.0, "Cannon::Enter": 85.0, "Cannon::Fire": 95.0, "RrCarpet::Ride": 45.0, "Object::Break": 45.0, "Coin::Collect": 45.0, "Coins::ClusterTour": 40.0},
            )
            out = run_atlas_guided(sr, a_s6, os.path.join(w, "solve_2"), f"stars:{st+want_rr}", 2.0, guide_m64=donor_v94, guide_rom=C.JP_ROM, guide_from=d_sp + max(0, k_cut - 20), guide_to=d_len)
            if not out and want_rr > 1:
                out = run_atlas_guided(sr, a_s6, os.path.join(w, "solve_1"), f"stars:{st+1}", 1.5, guide_m64=donor_v94, guide_rom=C.JP_ROM, guide_from=d_sp + max(0, k_cut - 20), guide_to=d_len)
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                if lvl1 != (6, 2): fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                if st1 >= st + 1:
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rr_v094.m64")
                    C.save_m64(cur, hdr, fp)
                    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                    _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] RR -> {st}★ at {lvl} RR_miss={miss.get('RR',[])} -> {cur}", flush=True)

    print(f"\n=== TTC82+RR-GUIDED SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
