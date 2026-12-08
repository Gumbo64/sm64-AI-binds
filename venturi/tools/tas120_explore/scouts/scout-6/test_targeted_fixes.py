#!/usr/bin/env python3
"""Focused fast (~25s) targeted fix verifier for Slice 6 visits:
  - V023 BBH:S1 (unpaired dialog 107 at rel=431!)
  - V018 BoB:S1 & V019 BoB:100c+S2 (distance-matched pre-dialog brake + Family-A 1f-earlier stop)
  - V027 BBH:100c+S2 (rel=1417 floor/object forensic + micro-nudge)
  - V053 LLL:100c+S5 (rel=281 shell wall-bonk avoidance steer)
  - V041 HMC:100c+S2 (exact coin-diff frame forensic)
"""
import json
import math
import struct
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{ROOT}/tools/jp_port")
sys.path.insert(0, f"{ROOT}/tools/tas120_explore")
sys.path.insert(0, f"{ROOT}/tools/tas120_explore/scouts/scout-6")

import jp_core as jc
import audit_jp_divergence as ajd
import test_family_a_b_d as base
from sm64_binds import GamePad


def run_custom(us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, sp,
               match_rng=True, match_gt=True, overrides=None, pd_gain=None,
               flush_unpaired_course_dlg=False, stop_at_rel=None):
    v = sp["visit"]
    snap = sp["snap"]
    rng_val = snap["rng_pre_spawn"] if match_rng else (snap["rng_pre_spawn"] ^ 0x5A3C)
    gt_val = snap["gt_pre_spawn"] if match_gt else (snap["gt_pre_spawn"] - 67)
    ajd.warp_jp_to_spawn(
        jp_gen, g_jp, sj, jp_base, snap,
        rng_val, gt_val, snap["spawn_rng"], snap["spawn_gt"], match_rng, match_gt
    )
    jc.restore_mutable(us_gen, g_us, sp["us_spawn_chunks"])
    su.refresh_base()

    u_start = snap["spawn_frame"]
    u_exit = v["exit_frame"]
    if stop_at_rel is not None:
        u_exit = min(u_exit, u_start + stop_at_rel)
    jp_start_cs = sj.course_stars
    jp_start_sf = sj.save_flags

    sess = jc.LockstepSession(g_us, u_start, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen, pd_gain=pd_gain)
    max_steps = (u_exit - u_start) + 400
    steps = 0
    unpaired_flushes = 0
    first_coin_diff = None

    while sess.u_idx < u_exit and steps < max_steps:
        rel = sess.u_idx - u_start
        # Optional: flush unpaired JP dialog inside course (for V023!)
        if flush_unpaired_course_dlg and (sj.action in jc.DIALOG_ACTS) and (su.action not in jc.DIALOG_ACTS) and not su.in_blocking_dialog() and not sess.in_paired_npc_dlg and su.level == sj.level:
            guard = 0
            while guard < 180 and ((sj.action in jc.DIALOG_ACTS) or sj.in_blocking_dialog() or (sj.time_stop & 0x48)):
                sess._step_jp(jc.dialog_mash_pad(sj, sess.prev_jp_btn))
                guard += 1
            unpaired_flushes += 1
            steps += 1
            continue

        if overrides and rel in overrides:
            ov = overrides[rel]
            if ov == "SKIP_US":
                sess._step_jp(jc.NEUTRAL_PAD)
            elif ov == "SKIP_JP":
                sess._step_us()
            else:
                sess._step_us()
                sess._step_jp(ov)
        else:
            sess.step_once()
        steps += 1

        if first_coin_diff is None and su.coins != sj.coins:
            first_coin_diff = (sess.u_idx - u_start, su.coins, sj.coins, round(su.pos_dist(sj), 2), su.gt, sj.gt, hex(su.rng), hex(sj.rng))

    req_stars = jc.target_star_bits(sp["us_start_cs"], sp["us_end_cs"])
    req_sf = jc.target_sf_bits(sp["us_start_sf"], sp["us_end_sf"])
    passed = jc.check_jp_only_passed(v, sj, req_stars, req_sf, jp_start_cs, jp_start_sf, su.level)
    end_cs = sj.course_stars
    stars_gained = sum(bin(end_cs[c] & ~jp_start_cs[c]).count("1") for c in range(len(end_cs)))
    exp_stars = sum(bin(b).count("1") for b in req_stars)
    return {
        "passed": passed,
        "stars": f"{stars_gained}/{exp_stars}",
        "jp_coins": sj.coins,
        "us_coins": su.coins,
        "df": len(sess.jp_pads) - (u_exit - u_start),
        "end_d": round(su.pos_dist(sj), 2),
        "j_fv": round(sj.fvel, 2),
        "u_fv": round(su.fvel, 2),
        "j_act": hex(sj.action),
        "u_act": hex(su.action),
        "dialogs": sess.dialogs_synced,
        "unpaired_flushes": unpaired_flushes,
        "first_coin_diff": first_coin_diff,
    }


def main():
    t0 = time.time()
    us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, snaps = base.capture_us_snapshots()
    print(f"Booted in {time.time()-t0:.1f}s\n")

    # =========================================================================
    # TEST 1: V023 BBH:S1 — Unpaired dialog 107 flush + 1f pre-walk tweak
    # =========================================================================
    print("=" * 78)
    print("TEST 1: V023 BBH:S1 (unpaired JP dialog 107 at rel=431)")
    print("=" * 78)
    sp23 = snaps[23]
    for flush in [False, True]:
        for pd in [None, (0.6, 0.3, 40)]:
            r = run_custom(us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, sp23,
                           flush_unpaired_course_dlg=flush, pd_gain=pd)
            print(f"  V023 flush={str(flush):5s} pd={str(pd):15s} -> PASS={r['passed']} stars={r['stars']} coins={r['jp_coins']}/{r['us_coins']} df={r['df']:+d} end_d={r['end_d']} flushes={r['unpaired_flushes']} dlgs={len(r['dialogs'])}")
    # Also test what happens with shifted RNG/GT + flush!
    for mr, mg in [(True, False), (False, True), (False, False)]:
        r = run_custom(us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, sp23,
                       match_rng=mr, match_gt=mg, flush_unpaired_course_dlg=True, pd_gain=None)
        print(f"  V023 flush=True rng={mr} gt={mg} -> PASS={r['passed']} stars={r['stars']} coins={r['jp_coins']}/{r['us_coins']} df={r['df']:+d} end_d={r['end_d']} flushes={r['unpaired_flushes']}")

    # =========================================================================
    # TEST 2: V041 HMC:100c+S2 — Where did 1 single coin diverge?
    # =========================================================================
    print("\n" + "=" * 78)
    print("TEST 2: V041 HMC:100c+S2 (exact first coin diff + gt/rng check)")
    print("=" * 78)
    sp41 = snaps[41]
    r41 = run_custom(us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, sp41, match_rng=True, match_gt=True)
    print(f"  V041 MATCH_ALL: PASS={r41['passed']} stars={r41['stars']} coins={r41['jp_coins']}/{r41['us_coins']} first_coin_diff={r41['first_coin_diff']} end_d={r41['end_d']}")
    # Try +/- 1..3f gt offset at spawn_pre (warp_jp_to_spawn might be off by 1-2 gt ticks!)
    for dgt in [-3, -2, -1, 1, 2, 3]:
        sp_mod = dict(sp41)
        sp_mod["snap"] = dict(sp41["snap"])
        sp_mod["snap"]["gt_pre_spawn"] = sp41["snap"]["gt_pre_spawn"] + dgt
        r = run_custom(us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, sp_mod, match_rng=True, match_gt=True)
        print(f"  V041 gt_pre+{dgt:+d}: PASS={r['passed']} stars={r['stars']} coins={r['jp_coins']}/{r['us_coins']} df={r['df']:+d} end_d={r['end_d']} fcd={r['first_coin_diff']}")

    # =========================================================================
    # TEST 3: V027 BBH:100c+S2 (rel=1417 Family D collision!)
    # =========================================================================
    print("\n" + "=" * 78)
    print("TEST 3: V027 BBH:100c+S2 (rel=1417 JP lands 0x4000470 vs US air 0x3000880)")
    print("=" * 78)
    sp27 = snaps[27]
    # First inspect nearby objects at rel=1416
    r27_pre = run_custom(us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, sp27, stop_at_rel=1416)
    u_pos = su.pos
    j_pos = sj.pos
    print(f"  At rel=1416: US pos={tuple(round(x,2) for x in u_pos)} vel={tuple(round(x,2) for x in su.vel)} gt={su.gt} | JP pos={tuple(round(x,2) for x in j_pos)} vel={tuple(round(x,2) for x in sj.vel)} gt={sj.gt}")
    # Scan nearby JP objects within 500u
    objs = jc.scan_jp_objects(sj)
    near = [o for o in objs if math.dist(o["pos"], j_pos) < 600.0]
    for o in near[:8]:
        print(f"    near obj: {o['bhv']} pos={tuple(round(x,1) for x in o['pos'])} act={o['action']} dist={math.dist(o['pos'], j_pos):.1f}")
    # Sweep micro-nudges on rel=1400..1416 (only takes ~1.5s total!)
    hits27 = []
    for k in range(1, 16):
        r_f = 1417 - k
        orig = us_pads[sp27["snap"]["spawn_frame"] + r_f]
        cands = [
            ("neutral", GamePad(0, 0, 0)),
            ("a_btn", GamePad(orig.button | jc.A_BTN, orig.stick_x, orig.stick_y)),
            ("yaw+2048", jc.turned_pad(orig, 2048)),
            ("yaw-2048", jc.turned_pad(orig, -2048)),
            ("yaw+4096", jc.turned_pad(orig, 4096)),
            ("yaw-4096", jc.turned_pad(orig, -4096)),
            ("half", GamePad(orig.button, orig.stick_x // 2, orig.stick_y // 2)),
            ("opp", GamePad(orig.button, -orig.stick_x, -orig.stick_y)),
        ]
        for name, pad in cands:
            r = run_custom(us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, sp27,
                           overrides={r_f: pad}, pd_gain=(0.8, 0.3, 45))
            if r["passed"] or r["jp_coins"] >= 90 or r["end_d"] < 300:
                hits27.append((r["passed"], r["stars"], r["jp_coins"], r["end_d"], r["df"], k, name))
                print(f"  HIT V027 rel={r_f} (-{k:2d}) {name:9s}: PASS={r['passed']} stars={r['stars']} coins={r['jp_coins']}/100 end_d={r['end_d']} df={r['df']:+d}")
    if not hits27:
        # Check if avoiding landing at rel=1417 even happened!
        print("  No full pass from single-frame nudge; checking which single-frame nudge kept JP airborne at rel=1417:")
        for k in range(1, 16):
            r_f = 1417 - k
            orig = us_pads[sp27["snap"]["spawn_frame"] + r_f]
            for name, pad in [("yaw+4096", jc.turned_pad(orig, 4096)), ("yaw-4096", jc.turned_pad(orig, -4096)), ("a_btn", GamePad(orig.button | jc.A_BTN, orig.stick_x, orig.stick_y)), ("opp", GamePad(orig.button, -orig.stick_x, -orig.stick_y))]:
                r = run_custom(us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, sp27,
                               overrides={r_f: pad}, stop_at_rel=1421)
                if r["j_act"] == r["u_act"]:
                    print(f"    AIRBORNE MATCH at rel=1421: rel={r_f} {name} d={r['end_d']} act={r['j_act']}")

    # =========================================================================
    # TEST 4: V053 LLL:100c+S5 (rel=281 shell wall-bonk avoidance!)
    # =========================================================================
    print("\n" + "=" * 78)
    print("TEST 4: V053 LLL:100c+S5 (rel=281 ACT_RIDING_SHELL_JUMP wall-bonk avoidance)")
    print("=" * 78)
    sp53 = snaps[53]
    # Fast 1st pass: stop at rel=285 to find which steer keeps j_fv >= 55.0!
    good_steers = []
    for k in [3, 5, 8, 12, 16]:
        for w in [2, 4, 6]:
            for da in [-6144, -4096, -2048, 2048, 4096, 6144]:
                ov = {}
                for i in range(w):
                    r_f = 281 - k + i
                    if r_f >= 0:
                        orig = us_pads[sp53["snap"]["spawn_frame"] + r_f]
                        ov[r_f] = jc.turned_pad(orig, da)
                r = run_custom(us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, sp53,
                               overrides=ov, stop_at_rel=284)
                if r["j_fv"] >= 50.0:
                    good_steers.append((r["end_d"], r["j_fv"], k, w, da, ov))
    good_steers.sort()
    print(f"  Found {len(good_steers)} steers that AVOID wall-bonk (j_fv >= 50 at rel=284)!")
    for end_d, jfv, k, w, da, ov in good_steers[:8]:
        r_full = run_custom(us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, sp53,
                            overrides=ov, pd_gain=(0.8, 0.3, 55))
        print(f"    k=-{k:2d} w={w} da={da:+5d} (d@284={end_d:5.1f} fv={jfv:4.1f}) -> FULL: PASS={r_full['passed']} stars={r_full['stars']} coins={r_full['jp_coins']}/100 end_d={r_full['end_d']} df={r_full['df']:+d}")

    # =========================================================================
    # TEST 5: V018 & V019 (BoB Family A: distance-matched earlier brake k=4..18)
    # =========================================================================
    print("\n" + "=" * 78)
    print("TEST 5: V018 BoB:S1 & V019 BoB:100c+S2 (pre-dialog distance-matched brake)")
    print("=" * 78)
    for t, dlg_rel, check_rel in [(18, 318, 390), (19, 101, 195)]:
        sp = snaps[t]
        best_post = []
        # Try braking/turning/reversing over 2..6 frames starting k=4..16 frames before dlg_rel
        for k in [3, 5, 7, 9, 12, 15]:
            for w in [1, 2, 3, 5]:
                for mode in ["opp", "neutral", "z_crouch", "turn90", "turn_90"]:
                    ov = {}
                    for i in range(w):
                        r_f = dlg_rel - k + i
                        if r_f < 0:
                            continue
                        orig = us_pads[sp["snap"]["spawn_frame"] + r_f]
                        if mode == "opp":
                            ov[r_f] = GamePad(0, max(-127, min(127, -orig.stick_x)), max(-127, min(127, -orig.stick_y)))
                        elif mode == "neutral":
                            ov[r_f] = GamePad(0, 0, 0)
                        elif mode == "z_crouch":
                            ov[r_f] = GamePad(jc.Z_TRIG, 0, 0)
                        elif mode == "turn90":
                            ov[r_f] = jc.turned_pad(orig, 16384)
                        elif mode == "turn_90":
                            ov[r_f] = jc.turned_pad(orig, -16384)
                    r = run_custom(us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, sp,
                                   overrides=ov, stop_at_rel=check_rel)
                    post_d = r["dialogs"][0]["post_dist"] if r["dialogs"] else 9999.0
                    if post_d < 20.0:
                        best_post.append((post_d, k, w, mode, ov))
        best_post.sort(key=lambda x: x[0])
        print(f"  V{t:03d}: {len(best_post)} pre-brakes achieved post_dlg_dist < 20u!")
        for post_d, k, w, mode, ov in best_post[:6]:
            for pd in [None, (0.8, 0.3, 45)]:
                rf = run_custom(us_gen, jp_gen, g_us, g_jp, su, sj, us_pads, jp_base, sp,
                                overrides=ov, pd_gain=pd)
                print(f"    k=-{k:2d} w={w} {mode:8s} post_d={post_d:5.2f} pd={str(pd):14s} -> PASS={rf['passed']} stars={rf['stars']} coins={rf['jp_coins']}/{rf['us_coins']} end_d={rf['end_d']} df={rf['df']:+d}")

    print(f"\nDone in {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
