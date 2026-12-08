#!/usr/bin/env python3
"""100x-faster snapshot-based RNG sweep (0.15s/trial!) for 100% VERBATIM TTC:100c + TTC:S2 (+2★ -> 110★, TTC 7/7!)
from coin100_ttc_jp_100star.m64 — ZERO Frame-0 replays inside the loop!
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C
import castle_nav as N
from blitz_115_to_120_ending import find_last_course_spawn, get_3f_ttc_floor
from clear_upstairs_2f import ensure_upstairs_2f
from pass1_helpers import OBRRT_ROOT, OUT_DIR, inspect_m64, settle_state


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, _ = C.load_m64(C.US_M64)
    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(OUT_DIR, "ckpt_108star_upstairs.m64")
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, _, st, lvl, *_, miss = inspect_m64(jp_gen, cur)
    print(f"START FAST TTC VERBATIM SWEEP: {cur} -> {st}★ at {lvl} TTC_miss={miss.get('TTC')}", flush=True)

    donor_ttc = os.path.join(OBRRT_ROOT, "runs/coin100_ttc_jp_100star.m64")
    _, dp = C.load_m64(donor_ttc)
    d_spawn, d_act, d_spd, _ = find_last_course_spawn(jp_gen, donor_ttc, 14)
    donor_tail = dp[d_spawn:]
    want = int("100c" in miss.get("TTC", [])) + int("S2" in miss.get("TTC", []))

    w = os.path.join(OUT_DIR, "ttc_verbatim_sweep")
    os.makedirs(w, exist_ok=True)
    # Reuse cached enter/best.m64 if already generated for this checkpoint!
    cached_best = os.path.join(w, "enter/best.m64")
    if os.path.exists(cached_best) and st == 108:
        _, epads = C.load_m64(cached_best)
        g2 = jp_gen.create_game(); s2 = C.FastState(g2, C.JP)
        cut = None
        for i, p in enumerate(epads):
            g2.step_game(p)
            if i >= 202864 and s2.level == 6 and s2.area == 2 and 2150 <= s2.pos[1] <= 2350 and 6200 <= s2.pos[2] <= 6950:
                cut = i + 1
            if i >= 202864 and (s2.level == 14 or s2.act_select):
                if cut is None: cut = max(202864, i - 140)
                break
        cached_3f = epads[:cut]
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in cached_3f: g.step_game(p)
        for _ in range(30):
            if sj.action == C.ACT_IDLE: break
            g.step_game(C.NEUTRAL_PAD); cached_3f.append(C.NEUTRAL_PAD)
        N.steer_to_point(g, sj, cached_3f, -430.0, 2253.0, 6900.0, tol=50.0, max_frames=220, stop_level=14)
    else:
        cached_3f = get_3f_ttc_floor(jp_gen, hdr, cur, w)
    assert cached_3f is not None

    # Sim ONCE to 3F floor and snapshot!
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in cached_3f: g.step_game(p)
    snap0 = C.dump_mutable(jp_gen, g)
    print(f"SNAP0 READY at f={len(cached_3f)} pos={tuple(round(x,1) for x in sj.pos)} — sweeping 120 RNGs at ~0.15s each!", flush=True)

    seen_rngs = set()
    best_pads = None; best_gain = 0; best_c = 0
    for trial_idx in range(120):
        C.restore_mutable(jp_gen, g, snap0); sj.refresh_base()
        bp = list(cached_3f)
        if trial_idx > 0:
            ang = trial_idx * 0.53
            n_walk = 2 + (trial_idx % 16)
            sx = int(round(100 * math.cos(ang)))
            sy = int(round(100 * math.sin(ang)))
            for _ in range(n_walk):
                p = GamePad(0, sx, sy); g.step_game(p); bp.append(p)
            n_jumps = 1 + ((trial_idx // 16) % 3)
            for _ in range(n_jumps):
                for _ in range(2):
                    p = GamePad(C.A_BTN, -sx // 2, -sy // 2); g.step_game(p); bp.append(p)
                for _ in range(24):
                    g.step_game(C.NEUTRAL_PAD); bp.append(C.NEUTRAL_PAD)
                    if sj.action == C.ACT_IDLE: break
            N.steer_to_point(g, sj, bp, -430.0, 2253.0, 6900.0, tol=50.0, max_frames=200, stop_level=14)
        for _ in range(8):
            sx2, sy2 = N.steer_stick(sj, -430.0, 6400.0)
            p = GamePad(0, sx2, sy2); g.step_game(p); bp.append(p)
        for _ in range(25):
            if sj.action == C.ACT_IDLE: break
            g.step_game(C.NEUTRAL_PAD); bp.append(C.NEUTRAL_PAD)
        if sj.level == 14:
            continue

        # Fast snapshot dial SLOW (0) on same g instance!
        snap_pre = C.dump_mutable(jp_gen, g)
        epads = None
        for ww in range(0, 200, 12):
            C.restore_mutable(jp_gen, g, snap_pre); sj.refresh_base()
            tr = list(bp)
            for _ in range(ww): g.step_game(C.NEUTRAL_PAD); tr.append(C.NEUTRAL_PAD)
            for _ in range(4): p = GamePad(0x2000, 0, 0); g.step_game(p); tr.append(p)
            for _ in range(2): p = GamePad(0x2000 | C.A_BTN, 0, 0); g.step_game(p); tr.append(p)
            entered = False
            for _ in range(160):
                sx3, sy3 = N.steer_stick(sj, -300.0, 7350.0)
                p = GamePad(0, sx3, sy3); g.step_game(p); tr.append(p)
                if sj.level == 14 or sj.act_select: entered = True; break
            if not entered: continue
            ok = N.finish_act_select_in_place(g, sj, tr, 14, d_act, goal_area=1, jp_gen=jp_gen)
            if ok and sj.ttc_speed == d_spd:
                epads = tr
                break
        if not epads:
            continue
        rng = sj.rng
        if rng in seen_rngs:
            continue
        seen_rngs.add(rng)

        # Replay donor_tail RIGHT IN PLACE on g (0.05s!!)!
        st0 = sj.stars; max_c = 0; won_at = None
        out = list(epads)
        for p in donor_tail:
            g.step_game(p); out.append(p)
            if sj.coins > max_c: max_c = sj.coins
            if sj.stars - st0 >= want:
                won_at = len(out)
                if sj.level == 6 and sj.action == C.ACT_IDLE: break
            if sj.stars > st0 and won_at is None:
                won_at = len(out)
            if sj.level == 6 and sj.stars == st0 and len(out) > len(epads) + 200:
                break
        gain = sj.stars - st0
        if max_c >= 94 or gain >= 1 or len(seen_rngs) % 10 == 0:
            print(f"  [TTC #{trial_idx:03d}] rng=0x{rng:04x} (uniq={len(seen_rngs)}) gain=+{gain}★ max_c={max_c}", flush=True)
        if max_c > best_c: best_c = max_c
        if gain > best_gain:
            best_gain = gain; best_pads = out[:won_at] if won_at else out
        if gain >= want:
            break

    if best_pads:
        cand = os.path.join(w, "ttc_verbatim_win.m64")
        C.save_m64(cand, hdr, best_pads)
        fp, st1, lvl1 = settle_state(jp_gen, hdr, cand, want_exit_course=False)
        if lvl1 != (6, 2):
            fp, st1, lvl1 = settle_state(jp_gen, hdr, cand, want_exit_course=True)
        dest = os.path.join(OUT_DIR, f"ckpt_{st1}star_ttc_all7.m64")
        C.save_m64(dest, hdr, fp)
        dest = ensure_upstairs_2f(jp_gen, hdr, dest)
        _, _, st2, lvl2, *_, miss2 = inspect_m64(jp_gen, dest)
        print(f"\n=== BANKED TTC (+{best_gain}★ VERBATIM!!) -> {st2}★ at {lvl2} TTC_miss={miss2.get('TTC',[])} -> {dest} ({len(fp)}f) ===", flush=True)
    else:
        print(f"\nNo verbatim 100c hit across {len(seen_rngs)} distinct RNGs (best_c={best_c}).", flush=True)


if __name__ == "__main__":
    main()
