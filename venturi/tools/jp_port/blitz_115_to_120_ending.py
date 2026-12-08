#!/usr/bin/env python3
"""Close final 3F Upstairs stars (TTC:100c, TTC:S2, RR:100c, RR:S6 -> 119★) +
Finale (BitS:S1 -> 120★ + Bowser 3 Grand Star Ending!) + Frame-0 JP WASM verification!
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C
import castle_nav as N
from bank_rr_all3 import splice_pre_divergence, enter_rr_from_3f
from clear_upstairs_2f import ensure_upstairs_2f
from pass1_helpers import (
    OBRRT_ROOT, OUT_DIR, STAR120_JP,
    inspect_m64, run_atlas_v2, run_atlas_guided, build_visit_atlas, build_coin100_atlas,
    settle_state, ready_for_atlas, enter_course_hub_bridge,
)


def find_last_course_spawn(jp_gen, m64_path, target_level):
    """Return (spawn_frame, act, ttc_speed, total_frames) for last 0x1924 spawn into target_level."""
    _, dp = C.load_m64(m64_path)
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    last = None; prev_ok = False
    for i, p in enumerate(dp):
        g.step_game(p)
        ok = (s.level == target_level and s.action == 0x1924)
        if ok and not prev_ok:
            last = (i + 1, s.act, s.ttc_speed, len(dp))
        prev_ok = ok
    return last


def get_3f_ttc_floor(jp_gen, hdr, cur, work_dir):
    """Reach 3F TTC floor (6.2, y~2253, z~6700, safely before clock) ONCE and return base_pads."""
    _, pads, st, lvl, *_ = inspect_m64(jp_gen, cur)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)
    base_pads = list(pads)
    if sj.pos[1] < 2100 or sj.pos[2] < 5000:
        epads, _ = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_74to118", "Course_TTC", 14, 1, work_dir, goal_area=1, minutes=0.75)
        if not epads:
            return None
        g2 = jp_gen.create_game(); s2 = C.FastState(g2, C.JP)
        cut = None
        for i, p in enumerate(epads):
            g2.step_game(p)
            if i >= len(pads) and s2.level == 6 and s2.area == 2 and 2150 <= s2.pos[1] <= 2350 and 6200 <= s2.pos[2] <= 6950:
                cut = i + 1
            if i >= len(pads) and (s2.level == 14 or s2.act_select):
                if cut is None:
                    cut = max(len(pads), i - 140)
                break
        base_pads = epads[:cut]
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in base_pads: g.step_game(p)
    for _ in range(30):
        if sj.action == C.ACT_IDLE: break
        g.step_game(C.NEUTRAL_PAD); base_pads.append(C.NEUTRAL_PAD)
    # Walk to clean launch point (-430, 2253, 6900)
    N.steer_to_point(g, sj, base_pads, -430.0, 2253.0, 6900.0, tol=50.0, max_frames=220, stop_level=14)
    if sj.level == 14:
        return None
    return base_pads


def nav_ttc_exact(jp_gen, hdr, cur, target_act, desired_speed, work_dir, rng_nudge_frames=0, cached_base=None):
    """From 3F TTC floor, optionally apply a tiny RNG-perturbing tap/jump, face -Z, then Z+A backflip into clock."""
    os.makedirs(work_dir, exist_ok=True)
    base_pads = list(cached_base) if cached_base is not None else get_3f_ttc_floor(jp_gen, hdr, cur, work_dir)
    if not base_pads:
        return None, None
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in base_pads: g.step_game(p)

    # Apply optional RNG perturbation (walk+jump spawns dust -> advances gRandomSeed16!)
    if rng_nudge_frames > 0:
        for _ in range(rng_nudge_frames):
            p = GamePad(0, 80, 0)
            g.step_game(p); base_pads.append(p)
        for _ in range(3):
            p = GamePad(C.A_BTN, 0, 0)
            g.step_game(p); base_pads.append(p)
        for _ in range(45):
            g.step_game(C.NEUTRAL_PAD); base_pads.append(C.NEUTRAL_PAD)
            if sj.action == C.ACT_IDLE:
                break
        N.steer_to_point(g, sj, base_pads, -430.0, 2253.0, 6900.0, tol=50.0, max_frames=200, stop_level=14)

    # Face -Z (away from +Z clock!) so Z+A backflip launches UP AND BACKWARD straight into the TTC clock face!
    for _ in range(8):
        sx, sy = N.steer_stick(sj, -430.0, 6400.0)
        p = GamePad(0, sx, sy); g.step_game(p); base_pads.append(p)
    for _ in range(25):
        if sj.action == C.ACT_IDLE: break
        g.step_game(C.NEUTRAL_PAD); base_pads.append(C.NEUTRAL_PAD)

    if sj.level == 14:
        ok = N.finish_act_select_in_place(g, sj, base_pads, 14, target_act, goal_area=1, jp_gen=jp_gen)
        if ok and sj.ttc_speed == desired_speed:
            ep = os.path.join(work_dir, "course_entry.m64")
            C.save_m64(ep, hdr, base_pads)
            return base_pads, ep
        return None, None

    # Sweep wait frames w in [0..240] step 12 (covers full 170.67f JP minute-hand revolution!)
    snap = C.dump_mutable(jp_gen, g)
    for w in range(0, 240, 12):
        C.restore_mutable(jp_gen, g, snap)
        sj.refresh_base()
        trial = list(base_pads)
        for _ in range(w):
            g.step_game(C.NEUTRAL_PAD); trial.append(C.NEUTRAL_PAD)
        for _ in range(4):
            p = GamePad(0x2000, 0, 0); g.step_game(p); trial.append(p)
        for _ in range(2):
            p = GamePad(0x2000 | C.A_BTN, 0, 0); g.step_game(p); trial.append(p)
        entered = False
        for _ in range(160):
            sx, sy = N.steer_stick(sj, -300.0, 7350.0)
            p = GamePad(0, sx, sy)
            g.step_game(p); trial.append(p)
            if sj.level == 14 or sj.act_select:
                entered = True
                break
        if not entered:
            continue
        ok = N.finish_act_select_in_place(g, sj, trial, 14, target_act, goal_area=1, jp_gen=jp_gen)
        if ok and sj.ttc_speed == desired_speed:
            ep = os.path.join(work_dir, "course_entry.m64")
            C.save_m64(ep, hdr, trial)
            print(f"  [TTC DIAL OK] nudge={rng_nudge_frames} w={w} act={sj.act} spd={sj.ttc_speed} (want {desired_speed}) rng=0x{sj.rng:04x} f={len(trial)}", flush=True)
            return trial, ep
    return None, None


def test_ttc100c_verbatim(jp_gen, hdr, entry_pads, donor_m64, d_spawn, want_stars, out_path):
    """Replay donor TTC:100c+S2 verbatim; return (gain, max_c, won_pads_or_None)."""
    _, dp = C.load_m64(donor_m64)
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    for p in entry_pads: g.step_game(p)
    st0 = s.stars; max_c = s.coins
    out = list(entry_pads)
    won_at = None
    for p in dp[d_spawn:]:
        g.step_game(p); out.append(p)
        if s.coins > max_c: max_c = s.coins
        if s.stars - st0 >= want_stars:
            won_at = len(out)
            if s.level == 6 and s.action == C.ACT_IDLE:
                break
        if s.stars > st0 and won_at is None:
            won_at = len(out)
        if s.level == 6 and s.stars == st0 and len(out) > len(entry_pads) + 200:
            break
    gain = s.stars - st0
    if gain >= 1:
        C.save_m64(out_path, hdr, out[:won_at] if won_at else out)
        return gain, max_c, out[:won_at] if won_at else out
    return 0, max_c, None


def verify_full_120_ending(jp_gen, m64_path):
    """Independent Frame-0 power-on JP WASM verification of 120★ + Bowser 3 Grand Star Ending + JP header!"""
    raw = open(m64_path, "rb").read()
    assert len(raw) > 0x400, f"File too small: {len(raw)}"
    crc1 = struct.unpack_from("<I", raw, 0xE4)[0]
    country = raw[0xE8]
    assert crc1 == 0x4EAA3D0E, f"Bad JP CRC1: 0x{crc1:08X} (want 0x4EAA3D0E)"
    assert country == 0x4A, f"Bad JP country: 0x{country:02X} (want 0x4A 'J')"

    _, pads = C.load_m64(m64_path)
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    reached_120 = None
    reached_ending = None
    for i, p in enumerate(pads):
        g.step_game(p)
        if reached_120 is None and s.stars >= 120:
            reached_120 = i + 1
        is_end = (s.level == 25) or (s.level == 16 and s.pos[1] >= 4000.0) or (s.level == 16 and s.action == 0x1918)
        if reached_ending is None and is_end and s.stars >= 120:
            reached_ending = (i + 1, s.level, s.area, hex(s.action), tuple(round(x, 1) for x in s.pos))
    cstars = list(s.course_stars)
    all_15_main_7of7 = all((cstars[i] & 0x7F) == 0x7F for i in range(15))
    print(
        f"\n================ INDEPENDENT FRAME-0 JP WASM VERIFICATION ================\n"
        f"  File:        {m64_path}\n"
        f"  Frames:      {len(pads)}f\n"
        f"  JP Header:   CRC1=0x{crc1:08X} country=0x{country:02X} ('J') [OK]\n"
        f"  Final Stars: {s.stars}/120 (reached 120★ at f={reached_120})\n"
        f"  15 Courses:  all 7/7 = {all_15_main_7of7} ({[hex(c & 0x7F) for c in cstars[:15]]})\n"
        f"  Secret Mask: {[hex(c) for c in cstars[15:]]} save_flags=0x{s.save_flags:08X}\n"
        f"  Ending:      {reached_ending}\n"
        f"  Final State: lvl={s.level}.{s.area} act=0x{s.action:x} pos={tuple(round(x,1) for x in s.pos)}\n"
        f"==========================================================================",
        flush=True,
    )
    return (s.stars == 120 and all_15_main_7of7 and reached_ending is not None)


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, _ = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]

    cur = sys.argv[1]
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
    print(f"START 3F+FINALE BLITZ: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. TTC:100c + TTC:S2 (RNG-nudge verbatim coin100_ttc_jp_100star.m64 -> fallback split!)
    # =========================================================================
    if ("100c" in miss.get("TTC", []) or "S2" in miss.get("TTC", [])) and lvl == (6, 2):
        donor_ttc = os.path.join(OBRRT_ROOT, "runs/coin100_ttc_jp_100star.m64")
        d_spawn, d_act, d_spd, d_len = find_last_course_spawn(jp_gen, donor_ttc, 14)
        want = int("100c" in miss.get("TTC", [])) + int("S2" in miss.get("TTC", []))
        print(f"\n=== 1. TTC:100c+S2 (want +{want}★; RNG-nudge sweep on coin100_ttc_jp_100star@{d_spawn} act={d_act} spd={d_spd}!) ===", flush=True)
        w = os.path.join(OUT_DIR, "fin_01_ttc_100c_s2")
        cached_3f = get_3f_ttc_floor(jp_gen, hdr, cur, w)
        best_entry = None; best_c = -1
        won_path = None
        for nudge in [0, 2, 4, 6, 8, 10, 13, 16, 20, 24, 28, 32, 36, 40]:
            epads, ep = nav_ttc_exact(jp_gen, hdr, cur, d_act, d_spd, w, rng_nudge_frames=nudge, cached_base=cached_3f)
            if not epads:
                continue
            cand = os.path.join(w, f"try_n{nudge}.m64")
            gain, max_c, _ = test_ttc100c_verbatim(jp_gen, hdr, epads, donor_ttc, d_spawn, want, cand)
            print(f"  [TTC NUDGE {nudge}] gain=+{gain}★ max_c={max_c}", flush=True)
            if max_c > best_c:
                best_c = max_c; best_entry = (epads, ep)
            if gain >= want:
                won_path = cand
                break
            elif gain >= 1 and won_path is None:
                won_path = cand
        if won_path:
            fp, st1, lvl1 = settle_state(jp_gen, hdr, won_path, want_exit_course=False)
            if lvl1 != (6, 2):
                fp, st1, lvl1 = settle_state(jp_gen, hdr, won_path, want_exit_course=True)
            if st1 >= st + 1:
                cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ttc100c.m64")
                C.save_m64(cur, hdr, fp)
                cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!! VERBATIM!!] TTC -> {st}★ at {lvl}, TTC_miss={miss.get('TTC',[])} -> {cur}", flush=True)

        # If 100c still missing: splice donor at rel=2200 (mid-climb, BEFORE ! boxes are gone!) + Drop-2 --guide-m64!
        if "100c" in miss.get("TTC", []) and lvl == (6, 2):
            print("\n=== 1B. TTC:100c Fallback (Splice mid-climb + Drop-2 --guide-m64!) ===", flush=True)
            w1b = os.path.join(OUT_DIR, "fin_01b_ttc_100c_guided")
            epads, ep = best_entry if best_entry else nav_ttc_exact(jp_gen, hdr, cur, d_act, d_spd, w1b, rng_nudge_frames=0)
            if epads:
                _, dp = C.load_m64(donor_ttc)
                # Keep first 1800f (before high-altitude ! boxes) so Drop-2 can grab 8 extra low/mid coins!
                sp = os.path.join(w1b, "ttc_mid_seed.m64")
                os.makedirs(w1b, exist_ok=True)
                C.save_m64(sp, hdr, epads + dp[d_spawn : d_spawn + 1800])
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_ttc_jp.json"), os.path.join(w1b, "atlas.json"), st, st + 1, hub=(6, 2))
                out = run_atlas_guided(sp, a, os.path.join(w1b, "solve"), f"stars:{st+1}", 2.5, guide_m64=donor_ttc, guide_rom=C.JP_ROM, guide_from=d_spawn + 1770, guide_to=d_len)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=False)
                    if lvl1 != (6, 2):
                        fp, st1, lvl1 = settle_state(jp_gen, hdr, out, want_exit_course=True)
                    if st1 >= st + 1:
                        cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ttc100c.m64")
                        C.save_m64(cur, hdr, fp)
                        cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                        _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                        print(f"  [WIN!! GUIDED!!] TTC:100c -> {st}★ at {lvl}, TTC_miss={miss.get('TTC',[])} -> {cur}", flush=True)

        # If S2 still missing: STOPPED (3) standalone (verified 39s on 2T -> ~15s on 6T!)
        if "S2" in miss.get("TTC", []) and lvl == (6, 2):
            print("\n=== 1C. TTC:S2 Standalone on STOPPED (3) ===", flush=True)
            w1c = os.path.join(OUT_DIR, "fin_01c_ttc_s2")
            epads, ep = nav_ttc_exact(jp_gen, hdr, cur, 2, 3, w1c, rng_nudge_frames=0)
            if epads:
                a = build_visit_atlas(
                    {"Course_TTC"}, os.path.join(w1c, "atlas.json"), st, st + 1, hub=(6, 2),
                    star_collect=15.0, mission_star=10.0,
                    dw_extra={"Platform::Board": 35.0, "Platform::Ride": 35.0, "Pole::Climb": 35.0, "WallKick::Climb": 30.0},
                    keep_children={"Course_TTC": {"TTCStar"}},
                )
                out = run_atlas_v2(ep, a, os.path.join(w1c, "solve"), f"stars:{st+1}", 1.5, use_gpu=True, use_geo=True)
                if out:
                    fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                    if st1 >= st + 1 and lvl1 == (6, 2):
                        cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ttcs2.m64")
                        C.save_m64(cur, hdr, fp)
                        _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                        print(f"  [WIN!!] TTC:S2 -> {st}★ at {lvl} (TTC 7/7 COMPLETE!) -> {cur}", flush=True)

    # =========================================================================
    # 2. RR:100c (Match EXACT act of coin100_rr_jp_95star.m64 -> pre-div splice + Drop-2!)
    # =========================================================================
    if "100c" in miss.get("RR", []) and lvl == (6, 2):
        donor_rr = os.path.join(OBRRT_ROOT, "runs/coin100_rr_jp_95star.m64")
        d_spawn, d_act, _, d_len = find_last_course_spawn(jp_gen, donor_rr, 15)
        print(f"\n=== 2. RR:100c (donor={os.path.basename(donor_rr)}@{d_spawn} act={d_act}) ===", flush=True)
        w = os.path.join(OUT_DIR, "fin_02_rr_100c")
        epads, ep = enter_rr_from_3f(jp_gen, hdr, cur, d_act, w)
        if epads:
            sp = os.path.join(w, "rr100c_splice.m64")
            _, d_sp, k_keep, won = splice_pre_divergence(jp_gen, hdr, epads, donor_rr, 15, sp, cushion=25)
            if won:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, sp, want_exit_course=True)
            else:
                sr = ready_for_atlas(jp_gen, hdr, sp, os.path.join(w, "rr100c_ready.m64"))
                a = build_coin100_atlas(os.path.join(OBRRT_ROOT, "engine/atlases/coin100_rr_jp.json"), os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2))
                out = run_atlas_guided(sr, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.5, guide_m64=donor_rr, guide_rom=C.JP_ROM, guide_from=d_sp + max(0, k_keep - 30), guide_to=d_len)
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
                print(f"  [WIN!!] RR:100c -> {st}★ at {lvl} RR_miss={miss.get('RR',[])} -> {cur}", flush=True)

    # =========================================================================
    # 3. RR:S6 (Somewhere Over the Rainbow — US 7310M V094 [112958:115071] + #149 Busy=7 cannon!)
    # =========================================================================
    if "S6" in miss.get("RR", []) and lvl == (6, 2):
        v94 = visits[94]
        print(f"\n=== 3. RR:S6 (Drop-2 --guide-m64 US V094 [{v94['entry_frame']}:{v94['exit_frame']}] + #149 Busy=7 cannon!) ===", flush=True)
        w = os.path.join(OUT_DIR, "fin_03_rr_s6")
        epads, ep = enter_rr_from_3f(jp_gen, hdr, cur, 6, w)
        if epads:
            sr = ready_for_atlas(jp_gen, hdr, ep, os.path.join(w, "rrs6_ready.m64"))
            a = build_visit_atlas(
                {"Course_RR"}, os.path.join(w, "atlas.json"), st, st + 1, hub=(6, 2),
                star_collect=35.0, mission_star=0.0,
                dw_extra={"Npc::Talk": 75.0, "Cannon::Enter": 80.0, "Cannon::Fire": 90.0, "RrCarpet::Ride": 45.0, "Object::Break": 35.0},
                keep_children={"Course_RR": {"RRCarpetStart", "RRCarpetHub", "RRCruiser", "RRCannonFire", "RRCannonFlight", "RRCannonBuddy", "RRStar"}},
            )
            out = run_atlas_guided(sr, a, os.path.join(w, "solve"), f"stars:{st+1}", 2.5, guide_m64=C.US_M64, guide_rom=C.US_ROM, guide_from=v94["entry_frame"], guide_to=v94["exit_frame"])
            if out:
                fp, st1, lvl1 = settle_state(jp_gen, hdr, out)
                if st1 >= st + 1 and lvl1 == (6, 2):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_rrs6.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] RR:S6 -> {st}★ at {lvl} (ALL 15 MAIN COURSES 7/7 COMPLETE!!) -> {cur}", flush=True)

    # =========================================================================
    # 4. FINALE: V107 BitS:S1 (119->120★) + V108 Bowser 3 Grand Star Ending!
    #    Using @coin100-runner's verified #206 runs/pass1_upstairs/07_bowser3_ending.m64!
    # =========================================================================
    if st == 119 and lvl == (6, 2):
        donor_end = os.path.join(OBRRT_ROOT, "runs/pass1_upstairs/07_bowser3_ending.m64")
        d_spawn, _, _, d_len = find_last_course_spawn(jp_gen, donor_end, 21)
        print(f"\n=== 4. FINALE: BitS:S1 (120★) + Bowser 3 Ending (donor=07_bowser3_ending@{d_spawn}..{d_len}) ===", flush=True)
        w = os.path.join(OUT_DIR, "fin_04_bits_bowser3")
        epads, ep = enter_course_hub_bridge(jp_gen, hdr, cur, "Upstairs_118to120", "Course_BitS", 21, 1, w, goal_area=1, minutes=1.0)
        if epads:
            # Try FULL verbatim splice from 21.1 0x1924 spawn straight through 120★ + 34.1 + Peach Ending!
            _, dp = C.load_m64(donor_end)
            gd = jp_gen.create_game(); sd = C.FastState(gd, C.JP)
            for p in dp[:d_spawn]: gd.step_game(p)
            gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
            for p in epads: gj.step_game(p)
            out_pads = list(epads)
            k_div = None; reached_end = None
            for k, p in enumerate(dp[d_spawn:]):
                gj.step_game(p); gd.step_game(p); out_pads.append(p)
                is_end = (sj.level == 25) or (sj.level == 16 and (sj.pos[1] >= 4000.0 or sj.action == 0x1918))
                if is_end and sj.stars >= 120:
                    # Run 60 extra frames into Peach cutscene for clean confirmation
                    for extra in dp[d_spawn + k + 1 : d_spawn + k + 61]:
                        gj.step_game(extra); out_pads.append(extra)
                    reached_end = len(out_pads)
                    break
                if k_div is None and (sj.pos_dist(sd) > 10.0 or sj.level != sd.level):
                    k_div = k
                    break

            final_win = None
            if reached_end:
                final_win = os.path.join(w, "verbatim_ending.m64")
                C.save_m64(final_win, hdr, out_pads)
                print(f"  [100% VERBATIM GRAND STAR ENDING!!] {len(out_pads)}f st={sj.stars} lvl={sj.level}.{sj.area} act=0x{sj.action:x}!", flush=True)
            else:
                k_keep = max(0, (k_div - 25) if k_div is not None else 0)
                sp = os.path.join(w, "finale_splice.m64")
                C.save_m64(sp, hdr, epads + dp[d_spawn : d_spawn + k_keep])
                g2 = jp_gen.create_game(); s2 = C.FastState(g2, C.JP)
                for p in (epads + dp[d_spawn : d_spawn + k_keep]): g2.step_game(p)
                print(f"  [FINALE PRE-DIV] kept +{k_keep}f (div@{k_div}) -> st={s2.stars} lvl={s2.level}.{s2.area} rc={s2.red_coins} pos=({s2.pos[0]:.0f},{s2.pos[1]:.0f},{s2.pos[2]:.0f})", flush=True)
                seed_b3 = sp
                if s2.level == 21:
                    d = json.load(open(STAR120_JP))
                    d["atlas"]["children"] = [ch for ch in d["atlas"]["children"] if ch["name"] in {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_BitS", "Bowser3"}]
                    for ch in d["atlas"]["children"]:
                        if ch["name"] == "Course_BitS":
                            ch["params"]["min_stars"] = 119; ch["params"]["max_stars"] = 120
                    a_bits = os.path.join(w, "atlas_bits.json"); json.dump(d, open(a_bits, "w"))
                    seed_b3 = run_atlas_guided(sp, a_bits, os.path.join(w, "solve_bits"), "stars:120@34.1", 2.5, guide_m64=donor_end, guide_rom=C.JP_ROM, guide_from=d_spawn + max(0, k_keep - 30), guide_to=d_len)
                if seed_b3:
                    d3 = json.load(open(STAR120_JP))
                    d3["atlas"]["children"] = [ch for ch in d3["atlas"]["children"] if ch["name"] in {"Busy", "Dialog", "SaveMenu", "ActSelect", "Bowser3"}]
                    a_b3 = os.path.join(w, "atlas_b3.json"); json.dump(d3, open(a_b3, "w"))
                    # Find Bowser 3 entry frame in donor_end
                    b3_spawn, _, _, _ = find_last_course_spawn(jp_gen, donor_end, 34)
                    final_win = run_atlas_guided(seed_b3, a_b3, os.path.join(w, "solve_b3"), "ending", 1.5, guide_m64=donor_end, guide_rom=C.JP_ROM, guide_from=b3_spawn or (d_spawn + k_keep), guide_to=d_len)

            if final_win:
                _, fp_end = C.load_m64(final_win)
                out_p1 = os.path.join(OBRRT_ROOT, "runs/jp120_pass1_full.m64")
                out_cont = os.path.join(OBRRT_ROOT, "tools/jp_port/7310M-120star-jp-continuous.m64")
                C.save_m64(out_p1, hdr, fp_end)
                C.save_m64(out_cont, hdr, fp_end)
                ok = verify_full_120_ending(jp_gen, out_p1)
                print(f"  [PASS 1 VERIFIED={ok}!!] -> {out_p1} & {out_cont}", flush=True)

    print(f"\n=== 3F+FINALE BLITZ SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
