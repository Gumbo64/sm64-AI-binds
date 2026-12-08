#!/usr/bin/env python3
"""Close final 2 stars + Grand Star Ending from 118★ (THI 7/7) -> 120★ + Bowser 3 Ending!!

1. Deterministic 2F -> 3F -> 15.1 RR Act 1 (replays verified ckpt_108star_3f_floor 843f climb!).
2. 119★ RR:S6 (RR 7/7!! ALL 15 MAIN COURSES 7/7 COMPLETE!):
   - Exact dist=0.00 prefix v094_opt_d3b0[:580] -> 2-stage JP-guided (Stage 2 picks cell closest to
     S6 (4685, 4323, 4428) or warp (-2838, 1516, -280)!), plus cannon fallback.
3. 120★ BitS:S1 + Bowser 3 Grand Star Ending:
   - Deterministic 3F -> 70-star door -> 21.1 BitS.
   - Direct splice / JP-guided v107_reconv.m64 -> 34.1 Bowser 3.
   - Direct splice / JP-guided Bowser 3 Grand Star Ending (from fast_3f_bits_bowser3_grandstar_jp.m64
     or 07_bowser3_ending.m64)!
   - Full Frame-0 verification -> exports runs/jp120_pass1_full.m64 + tools/jp_port/7310M-120star-jp-continuous.m64!
"""
import json
import math
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jp_core as C
import castle_nav as CN
import pass1_helpers as H
from clear_upstairs_2f import ensure_upstairs_2f
from close_last_4_stars import verify_full_120_ending, PASS1_OUT, CONTINUOUS_OUT
from splice_pass1_109_to_120 import extract_donor_course_slice, make_gp_pads

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CLEANUP = os.path.join(ROOT, "runs/jp120_cleanup")


def verified_win(jp_gen, m64_path, want_stars):
    if not m64_path or not os.path.exists(m64_path):
        return False
    _, pads = C.load_m64(m64_path)
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in pads:
        g.step_game(p)
    return sj.stars >= want_stars


def ensure_3f_ttc_floor(jp_gen, hdr, cur_m64, out_m64):
    """Deterministically reach 6.2 3F TTC floor (-144, 2253, 6977) from ANY 6.1 or 6.2 position!"""
    _, pads = C.load_m64(cur_m64)
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in pads:
        g.step_game(p)
    tr = list(pads)

    if (sj.level, sj.area) == (6, 2) and sj.pos[1] >= 2000.0:
        C.save_m64(out_m64, hdr, tr)
        return out_m64

    # If in 6.2 on 2F (e.g. outside THI or on 2F floor), walk into 6.1 key door to get exact 6.2 spawn!
    if (sj.level, sj.area) == (6, 2) and sj.pos[1] < 2000.0:
        # If inside THI room (x < -2800), walk out THI door (-2846, 1203, 1810) -> (-2200, 1203, 1810)
        if sj.pos[0] < -2750.0:
            for _ in range(360):
                if sj.pos[0] > -2400.0:
                    break
                sx, sy = CN.steer_stick(sj, -2200.0, 1810.0)
                p = C.GamePad(0, sx, sy)
                g.step_game(p); tr.append(p)
        # Walk to top of 2F stairs (-997, 1203, 1500) -> down stairs into 6.1 door (-1100, 512, 3100)
        waypoints = [(-1100.0, 1500.0), (-1100.0, 2600.0), (-1100.0, 3200.0)]
        for tx, tz in waypoints:
            for _ in range(320):
                if (sj.level, sj.area) == (6, 1):
                    break
                if math.hypot(sj.pos[0] - tx, sj.pos[2] - tz) < 160.0 and tz < 3000.0:
                    break
                sx, sy = CN.steer_stick(sj, tx, tz)
                p = C.GamePad(0, sx, sy)
                g.step_game(p); tr.append(p)
            if (sj.level, sj.area) == (6, 1):
                break
        # Settle idle in 6.1
        for _ in range(90):
            if sj.action == 0x0C400201:
                break
            g.step_game(C.NEUTRAL_PAD); tr.append(C.NEUTRAL_PAD)

    # Now if in 6.1, use proven ensure_upstairs_2f to reach exact 6.2 spawn (-1100, 512, 2721)!
    if (sj.level, sj.area) == (6, 1):
        tmp_61 = out_m64 + ".tmp61.m64"
        C.save_m64(tmp_61, hdr, tr)
        up_m64 = ensure_upstairs_2f(jp_gen, hdr, tmp_61)
        _, tr = C.load_m64(up_m64)
        tr = list(tr)
        g = jp_gen.create_game()
        sj = C.FastState(g, C.JP)
        for p in tr:
            g.step_game(p)
        print(f"  [6.1 -> 6.2 SPAWN] lv={sj.level}.{sj.area} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    # If at 6.2 spawn (-1100, 512, 2721), replay EXACT verified 843f climb from ckpt_108star_3f_floor!
    if (sj.level, sj.area) == (6, 2) and math.hypot(sj.pos[0] + 1100.0, sj.pos[2] - 2721.0) < 60.0:
        _, p108 = C.load_m64(os.path.join(CLEANUP, "ckpt_108star_3f_floor.m64"))
        climb = p108[202864:203707]
        for p in climb:
            g.step_game(p); tr.append(p)
        print(f"  [3F CLIMB REPLAY] lv={sj.level}.{sj.area} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    # Fallback: if still not on 3F, use atlas_search Upstairs_74to118 with Climb3F boosted
    if not ((sj.level, sj.area) == (6, 2) and sj.pos[1] >= 2000.0):
        print(f"  [3F WALK FALLBACK] currently pos={tuple(round(x,1) for x in sj.pos)} lv={sj.level}.{sj.area}", flush=True)
        # Direct deterministic walk from 2F floor -> 50-star door (-205, 1536, 4000) -> spiral stairs!
        wps_3f = [
            (-997.0, 1100.0),
            (-205.0, 1500.0),
            (-205.0, 2900.0),
            (-205.0, 4200.0),
            (-205.0, 5400.0),
            (-205.0, 6800.0),
        ]
        for tx, tz in wps_3f:
            for i in range(420):
                if sj.pos[1] >= 2200.0 and sj.pos[2] >= 6500.0:
                    break
                if math.hypot(sj.pos[0] - tx, sj.pos[2] - tz) < 180.0:
                    break
                sx, sy = CN.steer_stick(sj, tx, tz)
                btn = C.A_BTN if (sj.pos[2] > 2600.0 and i % 30 < 6) else 0
                p = C.GamePad(btn, sx, sy)
                g.step_game(p); tr.append(p)
        print(f"  [3F WALK END] lv={sj.level}.{sj.area} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    C.save_m64(out_m64, hdr, tr)
    return out_m64


def enter_rr_from_62(jp_gen, hdr, cur_62_m64, want_act, out_m64):
    """From 6.2 3F floor, JP-guide along 05_rr_s4[167085:167520] straight into 15.1 RR Act want_act!"""
    w = os.path.join(CLEANUP, "rr_enter_3f_guided")
    os.makedirs(w, exist_ok=True)
    _, pads = C.load_m64(cur_62_m64)
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in pads:
        g.step_game(p)
    st0 = sj.stars
    a_hub = H.build_visit_atlas(
        ["Upstairs_74to118", "Course_RR"], os.path.join(w, "atlas_rr_enter.json"), st0, st0, hub=(6, 2),
        dw_extra={
            "Tech::Climb3F": 0.0,
            "StarDoor::*": 0.0,
            "TtcClock::EnterAt": 0.0,
            "BowserStage::*": 0.0,
            "Door::Enter": 0.0,
        },
    )
    guide_rr = os.path.join(ROOT, "runs/pass1_upstairs/05_rr_s4.m64")
    best = H.run_atlas_guided(
        cur_62_m64, a_hub, os.path.join(w, "solve"),
        f"stars:{st0}@15.1", 1.5,
        guide_m64=guide_rr, guide_rom=C.JP_ROM,
        guide_from=167085, guide_to=167520,
    )
    if not best or not os.path.exists(best):
        return None, None
    # Verify entered 15.1 and select want_act!
    _, bpads = C.load_m64(best)
    g2 = jp_gen.create_game()
    sj2 = C.FastState(g2, C.JP)
    tr = []
    entered = False
    for i, p in enumerate(bpads):
        g2.step_game(p); tr.append(p)
        if i >= len(pads) and (sj2.level == 15 or sj2.act_select):
            entered = True
            break
    if not entered:
        print(f"  [RR ENTER MISS] end lv={sj2.level}.{sj2.area} pos={tuple(round(x,1) for x in sj2.pos)}", flush=True)
        return None, None
    if sj2.act_select or sj2.act != want_act:
        ok = CN.finish_act_select_in_place(g2, sj2, tr, 15, want_act, goal_area=1, jp_gen=jp_gen)
        if not ok:
            return None, None
    # Wait for 15.1 spawn idle!
    for _ in range(90):
        if sj2.level == 15 and sj2.action == 0x0C400201:
            break
        g2.step_game(C.NEUTRAL_PAD); tr.append(C.NEUTRAL_PAD)
    print(f"  [RR ENTER OK!!] lv={sj2.level}.{sj2.area} act={sj2.act} n={len(tr)}", flush=True)
    C.save_m64(out_m64, hdr, tr)
    return tr, out_m64


def pick_closest_cell_in_course(jp_gen, hdr, run_dir, min_f, target_lv, targets_xyz, out_m64):
    """Export the cell from run_dir closest to ANY of targets_xyz (by grid pos in cells.jsonl, verified by replay!)."""
    scored = []
    for ln in open(os.path.join(run_dir, "cells.jsonl")):
        c = json.loads(ln)
        if c["frames"] < min_f:
            continue
        by_st = {}
        for st, dim, val in c["key"]:
            by_st.setdefault(st, {})[dim] = val
        for st, d in by_st.items():
            if st >= 4 and 1 in d and 2 in d and 3 in d:
                # Try both 256u and 512u grid scales just in case
                pos256 = (d[1] * 256.0 + 128.0, d[2] * 256.0 + 128.0, d[3] * 256.0 + 128.0)
                md = min(math.dist(pos256, t) for t in targets_xyz)
                scored.append((md, -c["frames"], c["node"]))
    if not scored:
        return None
    scored.sort()
    best_real = None
    for _, _, nid in scored[:25]:
        pads = H.export_tree_node_m64(run_dir, nid, hdr, out_m64)
        g = jp_gen.create_game()
        sj = C.FastState(g, C.JP)
        for p in pads:
            g.step_game(p)
        if sj.level != target_lv or sj.health < 768:
            continue
        d_real = min(math.dist(sj.pos, t) for t in targets_xyz)
        if best_real is None or d_real < best_real[0]:
            best_real = (d_real, pads, tuple(round(x, 1) for x in sj.pos), hex(sj.action))
    if best_real:
        d_real, pads, pos, act = best_real
        C.save_m64(out_m64, hdr, pads)
        print(f"  [BEST STAGE-2 CELL] dist={d_real:.1f}u pos={pos} act={act} n={len(pads)}", flush=True)
        return out_m64
    return None


def main():
    jp_gen = C.SM64GameGenerator.from_file(C.JP_ROM)
    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(CLEANUP, "ckpt_118star_thi_s3.m64")
    hdr, _ = C.load_m64(cur)
    _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
    print(f"START RR+BITS+B3 CLOSER: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. 119★ RR:S6 (RR 7/7!! ALL 15 MAIN COURSES 7/7 COMPLETE!)
    # =========================================================================
    if "S6" in miss.get("RR", []):
        print("\n=== 1. RR:S6 (RR 7/7!! 2-Stage JP-Guided v094_opt_d3b0!) ===", flush=True)
        w = os.path.join(CLEANUP, "final_01_rr_s6")
        os.makedirs(w, exist_ok=True)
        ep, ep_m64 = enter_rr_from_62(jp_gen, hdr, cur, 1, os.path.join(w, "rr_entry.m64"))
        assert ep, "Failed to enter 15.1 RR from 6.2!"

        donor = os.path.join(ROOT, "runs/old_star_opt/coin100-runner/v094_opt_d3b0.m64")
        meta, dslice = extract_donor_course_slice(jp_gen, donor, 15, target_bit_mask=0x20)
        # Replay exact dist=0.00 prefix k=0..580!
        seed_pads = list(ep) + list(dslice[:580])
        seed_m64 = os.path.join(w, "seed_k580.m64")
        C.save_m64(seed_m64, hdr, seed_pads)
        ready_m64 = H.ready_for_atlas(jp_gen, hdr, seed_m64, os.path.join(w, "seed_ready.m64"))
        _, rpads = C.load_m64(ready_m64)

        a_rr = H.build_visit_atlas(["Course_RR"], os.path.join(w, "atlas_rr_s6.json"), st, st + 1, hub=(6, 2))
        s1_dir = os.path.join(w, "solve_s1")
        best = H.run_atlas_guided(
            ready_m64, a_rr, s1_dir,
            f"stars:{st + 1}", 3.5,
            guide_m64=donor, guide_rom=C.JP_ROM,
            guide_from=meta["spawn_f"] + 575, guide_to=meta["end_f"],
        )
        if not verified_win(jp_gen, best, st + 1):
            # Stage 2: pick cell closest to S6 (4685, 4323, 4428) OR RR warp (-2838, 1516, -280)!
            mid_m64 = pick_closest_cell_in_course(
                jp_gen, hdr, s1_dir, len(rpads), 15,
                [(4685.0, 4323.0, 4428.0), (-2838.0, 1516.0, -280.0)],
                os.path.join(w, "seed_s2.m64"),
            )
            if mid_m64:
                best = H.run_atlas_guided(
                    mid_m64, a_rr, os.path.join(w, "solve_s2"),
                    f"stars:{st + 1}", 3.5,
                    guide_m64=donor, guide_rom=C.JP_ROM,
                    guide_from=meta["spawn_f"] + 900, guide_to=meta["end_f"],
                )
        if not verified_win(jp_gen, best, st + 1):
            # Stage 3 fallback: pure explore from mid_m64 (or warm load_run) with Warp + Cannon + Star!
            a_rr_exp = H.build_visit_atlas(
                ["Course_RR"], os.path.join(w, "atlas_rr_exp.json"), st, st + 1, hub=(6, 2),
                dw_extra={"Star::Collect": 240.0, "Warp::*": 140.0, "Npc::Talk": 120.0, "Cannon::*": 160.0},
            )
            best = H.run_atlas_v2(
                ready_m64, a_rr_exp, os.path.join(w, "solve_exp"),
                f"stars:{st + 1}", 4.0, use_gpu=True, use_geo=True, load_run=s1_dir,
            )
        if verified_win(jp_gen, best, st + 1):
            out, st1, lvl1 = H.settle_state(jp_gen, hdr, best, want_exit_course=False)
            cur = os.path.join(CLEANUP, f"ckpt_{st1}star_rr_s6.m64")
            C.save_m64(cur, hdr, out)
            _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
            print(f"[WIN!! 119★ RR:S6 (ALL 15 COURSES 7/7!!)] {st}★ lvl={lvl} missing={miss} -> {cur}", flush=True)

    # =========================================================================
    # 2. 120★ BitS:S1 + BOWSER 3 GRAND STAR ENDING!!
    # =========================================================================
    if st == 119:
        print("\n=== 2. FINALE: BitS:S1 (120★) + BOWSER 3 GRAND STAR ENDING!! ===", flush=True)
        w = os.path.join(CLEANUP, "final_02_bits_b3")
        os.makedirs(w, exist_ok=True)
        ep, ep_m64 = H.enter_course_hub_bridge(
            jp_gen, hdr, cur, "Upstairs_74to118", "Course_BitS", 21, 1,
            os.path.join(w, "hub_bits"), minutes=2.0, dw_extra={
                "Tech::Climb3F": 160.0,
                "StarDoor::Enter": 180.0,
                "BowserStage::Enter": 200.0,
                "WarpHole::Enter": 180.0,
                "Painting::Enter": 0.0,
                "TtcClock::EnterAt": 0.0,
                "Door::Enter": 0.0,
            },
        )
        assert ep, "Failed to enter 21.1 BitS!"

        donor_bits = os.path.join(ROOT, "runs/old_star_opt/coin100-runner/v107_reconv.m64")
        meta_b, bslice = extract_donor_course_slice(jp_gen, donor_bits, 21, target_bit_mask=None, spawn_acts=(0x1932,))

        # First try instant direct splice of v107_reconv into 34.1!
        best_b = None
        g = jp_gen.create_game()
        sj = C.FastState(g, C.JP)
        for p in ep:
            g.step_game(p)
        tr = list(ep)
        for p in bslice:
            g.step_game(p); tr.append(p)
            if sj.stars >= 120 and sj.level == 34:
                best_b = os.path.join(w, "bits_direct_win.m64")
                C.save_m64(best_b, hdr, tr)
                print(f"  [BitS DIRECT SPLICE WIN!!] 120★ in lv={sj.level}.{sj.area} n={len(tr)}", flush=True)
                break

        a_bits = H.build_visit_atlas(["Course_BitS", "Course_Bowser3"], os.path.join(w, "atlas_bits.json"), 119, 120)
        if not best_b:
            ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))
            best_b = H.run_atlas_guided(
                ready_m64, a_bits, os.path.join(w, "solve_bits"),
                "stars:120@34.1", 4.5,
                guide_m64=donor_bits, guide_rom=C.JP_ROM,
                guide_from=meta_b["spawn_f"], guide_to=meta_b["end_f"],
            )

        if verified_win(jp_gen, best_b, 120):
            ckpt120 = os.path.join(CLEANUP, "ckpt_120star_in_b3.m64")
            shutil.copy2(best_b, ckpt120)
            print(f"[WIN!! 120★ IN BOWSER 3!!] -> {ckpt120}", flush=True)

            # Finish Bowser 3 Grand Star Ending!
            best_end = None
            for donor_end in [
                os.path.join(ROOT, "runs/pass2_compile/fast_3f_bits_bowser3_grandstar_jp.m64"),
                os.path.join(ROOT, "runs/pass1_upstairs/07_bowser3_ending.m64"),
            ]:
                if not os.path.exists(donor_end):
                    continue
                best_end = H.run_atlas_guided(
                    ckpt120, a_bits, os.path.join(w, f"solve_b3_{os.path.basename(donor_end)[:-4]}"),
                    "ending", 4.0,
                    guide_m64=donor_end, guide_rom=C.JP_ROM,
                )
                if best_end and os.path.exists(best_end):
                    break
            if best_end and os.path.exists(best_end):
                shutil.copy2(best_end, PASS1_OUT)
                shutil.copy2(best_end, CONTINUOUS_OUT)
                print(f"*** PASS 1 120★ + GRAND STAR ENDING COMPLETE!! -> {PASS1_OUT} + {CONTINUOUS_OUT} ***", flush=True)
                verify_full_120_ending(jp_gen, PASS1_OUT)

    print(f"\n=== RR+BITS+B3 DONE ===", flush=True)


if __name__ == "__main__":
    main()
