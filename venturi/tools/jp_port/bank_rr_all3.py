#!/usr/bin/env python3
"""Bank ALL 3 remaining RR stars (RR:S4, RR:100c, RR:S6 -> RR 7/7!) using pre-divergence donor splicing + Drop-2 --guide-m64!"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator
import jp_core as C
import castle_nav as N
from pass1_helpers import (
    OBRRT_ROOT, OUT_DIR,
    inspect_m64, run_atlas_guided, build_visit_atlas, build_coin100_atlas,
    settle_state, enter_course_hub_bridge,
)
from clear_upstairs_2f import ensure_upstairs_2f


def splice_pre_divergence(jp_gen, hdr, entry_pads, donor_m64, target_level, out_path, cushion=25):
    """Sync at exact 0x1924 spawn (dist<5), replay donor until first pos_dist > 8.0 or action mismatch (or star win!),
    and return (pads_out, d_spawn, k_stop, won_star)."""
    _, dp = C.load_m64(donor_m64)
    gd = jp_gen.create_game(); sd = C.FastState(gd, C.JP)
    d_spawn = None; prev_ok = False
    for i, p in enumerate(dp):
        gd.step_game(p)
        ok = (sd.level == target_level and sd.action == 0x1924)
        if ok and not prev_ok: d_spawn = i + 1
        prev_ok = ok
    gd = jp_gen.create_game(); sd = C.FastState(gd, C.JP)
    for p in dp[:d_spawn]: gd.step_game(p)

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in entry_pads: gj.step_game(p)
    st0 = sj.stars
    out = list(entry_pads)
    k_div = None; won_i = None
    for k, p in enumerate(dp[d_spawn:]):
        gj.step_game(p); gd.step_game(p); out.append(p)
        if sj.stars > st0:
            won_i = len(out)
            if sj.level == 6 and sj.action == C.ACT_IDLE: break
        if k_div is None and (sj.pos_dist(sd) > 8.0 or sj.level != sd.level):
            k_div = k
            break
    if won_i:
        C.save_m64(out_path, hdr, out[:won_i])
        print(f"  [SPLICE WIN!!] {os.path.basename(donor_m64)}@{d_spawn} won verbatim at f={won_i}!", flush=True)
        return out[:won_i], d_spawn, len(out) - len(entry_pads), True
    k_keep = max(0, (k_div - cushion) if k_div is not None else 0)
    final_pads = list(entry_pads) + dp[d_spawn : d_spawn + k_keep]
    C.save_m64(out_path, hdr, final_pads)
    g2 = jp_gen.create_game(); s2 = C.FastState(g2, C.JP)
    for p in final_pads: g2.step_game(p)
    print(f"  [PRE-DIV SPLICE] {os.path.basename(donor_m64)}@{d_spawn}: kept +{k_keep}f (div@{k_div}) -> lvl={s2.level}.{s2.area} c={s2.coins} rc={s2.red_coins} pos=({s2.pos[0]:.0f},{s2.pos[1]:.0f},{s2.pos[2]:.0f})", flush=True)
    return final_pads, d_spawn, k_keep, False


def enter_rr_from_3f(jp_gen, hdr, cur, target_act, work_dir):
    """Enter RR cleanly from either TTC exit (-205,2253,6700 via 05_rr_s4 walk!) or RR exit (-3412,2816,5886)."""
    _, pads, st, lvl, _, _, _, _, _ = inspect_m64(jp_gen, cur)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)
    out = list(pads)
    if abs(sj.pos[0] + 205.0) < 30.0 and abs(sj.pos[2] - 6700.0) < 30.0:
        # Exact 05_rr_s4 walk from TTC exit (-205,2253,6700) into RR hole!
        _, dp_rr4 = C.load_m64(os.path.join(OBRRT_ROOT, "runs/pass1_upstairs/05_rr_s4.m64"))
        for p in dp_rr4[167086:167600]:
            g.step_game(p); out.append(p)
            if sj.level == 15 or sj.act_select: break
    elif sj.pos[0] < -2500 and sj.pos[1] >= 2500:
        # Already standing right in front of RR hole!
        N.steer_to_point(g, sj, out, -3431.0, 2816.0, 5834.0, tol=40.0, max_frames=180, jump_if_high=True, stop_level=15)
        if sj.level != 15:
            N.steer_to_point(g, sj, out, -3513.0, 2816.0, 5784.0, tol=40.0, max_frames=180, jump_if_high=True, stop_level=15)
    if sj.level == 15 or sj.act_select:
        ok = N.finish_act_select_in_place(g, sj, out, 15, target_act, goal_area=1, jp_gen=jp_gen)
        if ok:
            os.makedirs(work_dir, exist_ok=True)
            ep = os.path.join(work_dir, "course_entry.m64")
            C.save_m64(ep, hdr, out)
            print(f"  [RR ENTER OK] act={sj.act} (want {target_act}) st={sj.stars} f={len(out)}", flush=True)
            return out, ep
    # Fallback: #149 atlas bridge
    return enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_RR", 15, target_act, work_dir, goal_area=1, minutes=0.75)


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, _ = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]

    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(OUT_DIR, "ckpt_105star_ttcs4.m64")
    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
    print(f"START BANK RR ALL 3: {cur} -> {st}★ at {lvl}, RR_miss={miss.get('RR')}", flush=True)

    # 1. RR:S4 — Pre-divergence splice (+1,124f straight onto swing deck!) + Drop-2 --guide-m64 05_rr_s4.m64!
    if "S4" in miss.get("RR", []) and lvl == (6, 2):
        print("\n=== RR-1: RR:S4 (Splice +1124f onto swing deck -> Drop-2 --guide-m64!) ===", flush=True)
        w = os.path.join(OUT_DIR, "bank_rr_s4_guided")
        epads, ep = enter_rr_from_3f(jp_gen, hdr, cur, 4, w)
        if epads:
            donor = os.path.join(OBRRT_ROOT, "runs/pass1_upstairs/05_rr_s4.m64")
            sp = os.path.join(w, "pre_div_seed.m64")
            _, d_spawn, k_keep, won = splice_pre_divergence(jp_gen, hdr, epads, donor, 15, sp, cushion=25)
            if won:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, sp)
            else:
                a = build_visit_atlas(
                    {"Course_RR"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                    star_collect=35.0, mission_star=0.0,
                    dw_extra={"RrSwing::Cross": 75.0, "RrCarpet::Ride": 40.0, "RrTriangles::Climb": 40.0, "Object::Break": 35.0},
                    keep_children={"Course_RR": {"RRCarpetStart", "RRCarpetHub", "RRSwingPendulum", "RRStar"}},
                )
                out = run_atlas_guided(sp, a, os.path.join(w, "solve"), f"stars:{st+1}", 1.5, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=d_spawn + max(0, k_keep - 30), guide_to=(os.path.getsize(donor) - 1024) // 4)
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out) if out else (None, st, None)
            if fp and st1 >= st + 1 and lvl1 == (6, 2):
                cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rrs4.m64")
                C.save_m64(cur, hdr, fp)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!!] RR:S4 -> {st}★ at {lvl} ({len(fp)}f) RR_miss={miss.get('RR',[])} -> {cur}", flush=True)

    # 2. RR:100c — Pre-divergence splice from coin100_rr_jp_95star.m64 + Drop-2 --guide-m64!
    if "100c" in miss.get("RR", []) and lvl == (6, 2):
        print("\n=== RR-2: RR:100c (Pre-div splice + Drop-2 --guide-m64 coin100_rr_jp_95star.m64!) ===", flush=True)
        w = os.path.join(OUT_DIR, "bank_rr_100c_guided")
        epads, ep = enter_rr_from_3f(jp_gen, hdr, cur, 1, w)
        if epads:
            donor = os.path.join(OBRRT_ROOT, "runs/coin100_rr_jp_95star.m64")
            sp = os.path.join(w, "pre_div_seed.m64")
            _, d_spawn, k_keep, won = splice_pre_divergence(jp_gen, hdr, epads, donor, 15, sp, cushion=25)
            if won:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, sp, want_exit_course=True)
            else:
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_rr_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
                out = run_atlas_guided(sp, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.5, guide_m64=donor, guide_rom=C.JP_ROM, guide_from=d_spawn + max(0, k_keep - 30), guide_to=(os.path.getsize(donor) - 1024) // 4)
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
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!!] RR:100c -> {st}★ at {lvl} ({len(fp)}f) RR_miss={miss.get('RR',[])} -> {cur}", flush=True)

    # 3. RR:S6 — Rainbow Cannon (Drop-2 --guide-m64 US 7310M V098..V099 + #149 Busy=7 cannon lane!)
    if "S6" in miss.get("RR", []) and lvl == (6, 2):
        print("\n=== RR-3: RR:S6 (Somewhere Over the Rainbow — Drop-2 --guide-m64 US V098..V099!) ===", flush=True)
        w = os.path.join(OUT_DIR, "bank_rr_s6_guided")
        epads, ep = enter_rr_from_3f(jp_gen, hdr, cur, 6, w)
        if epads:
            a = build_visit_atlas(
                {"Course_RR"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=25.0, mission_star=0.0,
                dw_extra={"Npc::Talk": 65.0, "Cannon::Enter": 70.0, "Cannon::Fire": 85.0, "RrCarpet::Ride": 45.0, "Object::Break": 35.0},
                keep_children={"Course_RR": {"RRCarpetStart", "RRCarpetHub", "RRCruiser", "RRCannonFire", "RRCannonFlight", "RRCannonBuddy", "RRStar"}},
            )
            out = run_atlas_guided(ep, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.5, guide_m64=C.US_M64, guide_rom=C.US_ROM, guide_from=visits[98]["entry_frame"], guide_to=visits[99]["exit_frame"])
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rrs6.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] RR:S6 -> {st}★ at {lvl} (RR 7/7 COMPLETE!) -> {cur}", flush=True)

    print(f"\n=== BANK RR SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
