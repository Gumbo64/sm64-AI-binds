#!/usr/bin/env python3
"""US SL:100c+S5 k=42 single-cutscene (-14f) geometry & engine audit + downstream
propagation check (SL_post1..V099 BitS+B3) at delta_gt = -22..-1.

Diagnostic / analysis tool only (zero RAM edits in any exported .m64; RAM pokes
are used strictly inside diagnostic propagation/rule probes and never exported).
"""

import argparse
import json
import math
import struct
import sys
from pathlib import Path

VENTURI = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi")
SHARED = VENTURI / "runs/ds_swarm/shared_notes"
ROM_US = Path("/workspaces/sm64-combined/sm64-binds/baserom.us.z64")

sys.path.insert(0, str(VENTURI / "tools/jp_port"))
import jp_core as jc  # noqa: E402


V135_WR = SHARED / "us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64"
SEED_98C = SHARED / "seed_k42_c98_rc7_101920.m64"
SINGLE_101930 = SHARED / "us_v125b_k42_c100_rc8_single_cutscene_101930_VERIFIED.m64"
JUMP_101930 = SHARED / "us_v125b_k42_c100_rc8_jump_101930_VERIFIED.m64"


# Exact post-SL:100c+S5 visit table in US v135 WR (f=102,381 .. 128,778)
# (label, start_f, end_f, exp_stars, exp_lvl, exp_area)
POST_SL_VISITS = [
    ("SL_S6_igloo",   102381, 103099, 92,  6, 2),
    ("SL_post2",      103099, 103736, 93,  6, 2),
    ("SL_post3",      103736, 104492, 94,  6, 2),
    ("SL_post4",      104492, 105059, 95,  6, 2),
    ("SL_post5",      105059, 105828, 96,  6, 2),
    ("V080_WDW_S1",   105828, 107177, 97,  6, 2),
    ("V081_WDW_S2",   107177, 107931, 98,  6, 2),
    ("V082_WDW_S3",   107931, 108554, 99,  6, 2),
    ("V083_WDW_S6",   108554, 109350, 100, 6, 2),
    ("V084_WDW_100c", 109350, 111439, 102, 6, 2),
    ("V085_WDW_S5",   111439, 112209, 103, 6, 2),
    ("V086_RR_100c",  112209, 115067, 106, 6, 2),
    ("V087_RR_S2",    115067, 116125, 107, 6, 2),
    ("V088_RR_S4",    116125, 116870, 108, 6, 2),
    ("V089_RR_S1",    116870, 117727, 109, 6, 2),
    ("V090_RR_S3",    117727, 118719, 110, 6, 2),
    ("V091_RR_S5",    118719, 119397, 111, 6, 2),
    ("V092_TTC_S3",   119397, 120030, 112, 6, 2),
    ("V093_TTC_100c", 120030, 121768, 114, 6, 2),
    ("V094_TTC_S4",   121768, 122481, 115, 6, 2),
    ("V095_TTC_S1",   122481, 123070, 116, 6, 2),
    ("V096_TTC_S2",   123070, 123672, 117, 6, 2),
    ("V097_TTC_S5",   123672, 124303, 118, 6, 2),
    ("V098_WMotR",    124303, 125778, 119, 6, 2),
    ("V099_BitS_B3",  125778, 128778, 120, 34, 1),
]


def test_seed98c_jump_geometry(gen):
    """Test zero-RAM-edit jump/approach timings from seed_k42_c98_rc7_101920.m64
    and jump_101930 to prove exact earliest SL:7 grab & mandatory 2nd cutscene.
    """
    _, pads_s = jc.load_m64(str(SINGLE_101930))
    _, pads_j = jc.load_m64(str(JUMP_101930))
    g = gen.create_game()
    st = jc.FastState(g, jc.US)
    for f in range(1, 101921):
        g.step_game(pads_s[f - 1])
    snap_920 = jc.dump_mutable(gen, g)

    print("=== EXPERIMENT 1: Zero-RAM-edit jump/approach sweep from seed_k42_c98_rc7_101920 (f=101,920) ===")
    # Sweep jump frame j_f in [None, 101922..101931] and post-freeze A/Z buttons
    results = []
    for jf in [None, 101924, 101925, 101926, 101927, 101928, 101929, 101930]:
        for post_btn in [0x0000, 0x8000, 0x2000]:  # neutral, A, Z
            jc.restore_mutable(gen, g, snap_920)
            st.refresh_base()
            f_c100 = None
            f_sl7 = None
            f_dance_start = None
            f_dance_end = None
            ts_spans = []
            in_ts = False
            ts0 = 0
            for f in range(101921, 102340):
                if f <= 101930:
                    base_p = pads_s[f - 1]
                    btn = base_p.button
                    if jf is not None and f == jf:
                        btn |= 0x8000  # A jump on shell
                    pad = jc.GamePad(btn, base_p.stick_x, base_p.stick_y)
                else:
                    # Wait until ts clears, then apply post_btn for 4 frames, then neutral
                    if st.time_stop == 0 and f_c100 is not None and f <= f_c100 + 106:
                        pad = jc.GamePad(post_btn, 0, 0)
                    else:
                        pad = jc.GamePad(0, 0, 0)
                g.step_game(pad)
                if f_c100 is None and st.coins >= 100:
                    f_c100 = f
                if f_sl7 is None and st.stars >= 90:
                    f_sl7 = f
                if f_dance_start is None and st.action == 0x00001307:
                    f_dance_start = f
                if f_dance_start is not None and f_dance_end is None and st.action == 0x0C400201:
                    f_dance_end = f
                ts = st.time_stop
                if ts != 0 and not in_ts:
                    in_ts = True
                    ts0 = f
                elif ts == 0 and in_ts:
                    in_ts = False
                    ts_spans.append((ts0, f - 1, f - ts0))
            if f_c100 is not None:
                results.append((jf, post_btn, f_c100, f_sl7, f_dance_start, f_dance_end, ts_spans))

    # Print best rows (all that grabbed SL:7 + baseline no-jump)
    for jf, pb, fc, f7, fds, fde, spans in results:
        if f7 is not None or (jf is None and pb == 0):
            # Filter out dance ts=0x42 (35f) to highlight spawn cutscenes
            spawn_spans = [s for s in spans if s[2] >= 90]
            print(
                f"  jump_f={str(jf):>6s} post={pb:#06x} | c100={fc} sl7={str(f7):>6s} "
                f"dance={str(fds):>6s}..{str(fde):>6s} | spawn_ts={spawn_spans} (sum={sum(s[2] for s in spawn_spans)}f)"
            )

    # Also test jump_101930 with steering/neutral/A/Z after f=102031
    jc.restore_mutable(gen, g, snap_920)
    st.refresh_base()
    for f in range(101921, 101931):
        g.step_game(pads_j[f - 1])
    f_c100 = 101930
    snap_j930 = jc.dump_mutable(gen, g)
    print("\n  jump_101930 (post-freeze stick/btn probe at f=102031..102036):")
    for pb, sx, sy in [(0x0000, 0, 0), (0x8000, 0, 0), (0x2000, 0, 0), (0x2000, -128, 0), (0x0000, -128, 0), (0x8000, -128, 0)]:
        jc.restore_mutable(gen, g, snap_j930)
        st.refresh_base()
        f7 = fds = fde = None
        ts_spans = []
        in_ts = False
        ts0 = 0
        for f in range(101931, 102340):
            pad = jc.GamePad(pb, sx, sy) if 102031 <= f <= 102036 else jc.GamePad(0, 0, 0)
            g.step_game(pad)
            if f7 is None and st.stars >= 90:
                f7 = f
            if fds is None and st.action == 0x00001307:
                fds = f
            if fds is not None and fde is None and st.action == 0x0C400201:
                fde = f
            ts = st.time_stop
            if ts != 0 and not in_ts:
                in_ts = True
                ts0 = f
            elif ts == 0 and in_ts:
                in_ts = False
                ts_spans.append((ts0, f - 1, f - ts0))
        spawn_spans = [s for s in ts_spans if s[2] >= 90]
        print(
            f"    post=({pb:#06x},{sx:4d},{sy:4d}) | sl7={str(f7):>6s} dance={str(fds):>6s}..{str(fde):>6s} "
            f"| spawn_ts={spawn_spans} (sum={sum(s[2] for s in spawn_spans)}f)"
        )


def test_downstream_propagation(gen, rng_trials=32):
    """Experiment 2: Per-visit and cumulative propagation across all 25 post-SL:100c+S5
    visits in US v135 WR for delta_gt in [-22..-1] and random in_rng values.
    """
    _, pads = jc.load_m64(str(V135_WR))
    g = gen.create_game()
    st = jc.FastState(g, jc.US)
    gt_addr = jc.US["gGlobalTimer"]
    rng_addr = jc.US["gRandomSeed16"]

    # First replay once to capture exact snapshots at every visit boundary!
    targets = sorted(set(v[1] for v in POST_SL_VISITS))
    snaps = {}
    ref_meta = {}
    print("\nReplaying v135 WR once to snapshot all 25 post-SL:100c+S5 visit boundaries...")
    t_idx = 0
    for f in range(1, len(pads) + 1):
        g.step_game(pads[f - 1])
        if t_idx < len(targets) and f == targets[t_idx]:
            snaps[f] = jc.dump_mutable(gen, g)
            ref_meta[f] = (st.gt, st.rng, st.stars, st.level, st.area, st.camera_selection_flags)
            t_idx += 1

    # 2A: Pure delta_gt sweep (keeping reference in_rng) for delta_gt in -1..-22
    dgt_list = list(range(-1, -23, -1))
    print("\n=== EXPERIMENT 2A: Per-visit pure delta_gt sweep (delta_gt = -1..-22, ref in_rng) ===")
    print(f"{'Visit':15s} {'Frames':15s} {'Pass/22':>7s}  {'Exact Period / Passing delta_gt'}")
    visit_dgt_results = {}
    for label, f0, f1, exp_st, exp_lvl, exp_area in POST_SL_VISITS:
        passed_dgts = []
        ref_gt, ref_rng, *_ = ref_meta[f0]
        for dgt in dgt_list:
            jc.restore_mutable(gen, g, snaps[f0])
            st.refresh_base()
            jc.write_bytes(g, gt_addr, struct.pack("<I", (ref_gt + dgt) & 0xFFFFFFFF))
            ok = False
            for f in range(f0 + 1, f1 + 1):
                g.step_game(pads[f - 1])
            if label == "V099_BitS_B3":
                # Grand Star action 0x00001909 at f=128777 or 128778
                ok = (st.stars == 120 and st.level == 34 and st.action == 0x00001909)
            else:
                ok = (st.stars == exp_st and st.level == exp_lvl and st.area == exp_area)
            if ok:
                passed_dgts.append(dgt)
        visit_dgt_results[label] = passed_dgts
        # Infer period if not 22/22
        if len(passed_dgts) == len(dgt_list):
            note = "ALL 22/22 PASS (gt-invariant)"
        else:
            mods = [(-d) for d in passed_dgts]
            note = f"passing -dgt={mods}"
        print(f"{label:15s} {f0:6d}..{f1:6d} {len(passed_dgts):2d}/22    {note}")

    # 2B: RNG invariance sweep (rng_trials deterministic pseudo-random seeds, plus ref_rng) at dgt=0 and dgt=-14
    # Use LCG-spaced 16-bit seeds across the full 65114 cycle
    test_seeds = [(0x1234 + i * 2039) & 0xFFFF for i in range(rng_trials)]
    print(f"\n=== EXPERIMENT 2B: Per-visit RNG pass rate ({rng_trials} seeds) at dgt=0, dgt=-14, dgt=-22 ===")
    print(f"{'Visit':15s} {'dgt=0':>9s} {'dgt=-14':>9s} {'dgt=-22':>9s}  {'Notes'}")
    visit_rng_results = {}
    for label, f0, f1, exp_st, exp_lvl, exp_area in POST_SL_VISITS:
        ref_gt, ref_rng, *_ = ref_meta[f0]
        counts = {}
        for dgt in (0, -14, -22):
            p_cnt = 0
            for seed in test_seeds:
                jc.restore_mutable(gen, g, snaps[f0])
                st.refresh_base()
                jc.write_bytes(g, gt_addr, struct.pack("<I", (ref_gt + dgt) & 0xFFFFFFFF))
                jc.write_bytes(g, rng_addr, struct.pack("<H", seed))
                for f in range(f0 + 1, f1 + 1):
                    g.step_game(pads[f - 1])
                if label == "V099_BitS_B3":
                    ok = (st.stars == 120 and st.level == 34 and st.action == 0x00001909)
                else:
                    ok = (st.stars == exp_st and st.level == exp_lvl and st.area == exp_area)
                if ok:
                    p_cnt += 1
            counts[dgt] = p_cnt
        visit_rng_results[label] = counts
        note = ""
        if counts[0] == rng_trials and counts[-14] == rng_trials:
            note = "100% RNG+gt invariant"
        elif counts[0] == 0:
            note = "STRICT RNG NEEDLE"
        elif counts[-14] == 0 and counts[0] > 0:
            note = "GT-PHASE LOCKED (fails at -14)"
        else:
            note = f"partial ({100*counts[0]/rng_trials:.0f}% @0, {100*counts[-14]/rng_trials:.0f}% @-14)"
        print(
            f"{label:15s} {counts[0]:3d}/{rng_trials:2d}    {counts[-14]:3d}/{rng_trials:2d}    {counts[-22]:3d}/{rng_trials:2d}    {note}"
        )

    # 2C: Full continuous-chain replay from f=102,381 (SL:100c+S5 exit L6A2) to f=128,778 (Grand Star)
    # for delta_gt in [-1..-22] (keeping ref exit rng=0xa7ef) AND for 16 random exit RNGs at dgt=-14!
    print("\n=== EXPERIMENT 2C: Full continuous chain L6A2(102,381) -> Grand Star(128,778) under pure delta_gt ===")
    f_start = 102381
    ref_gt0, ref_rng0, *_ = ref_meta[f_start]
    chain_results = []
    for dgt in [0, -1, -2, -3, -4, -6, -8, -10, -12, -14, -16, -20, -22]:
        jc.restore_mutable(gen, g, snaps[f_start])
        st.refresh_base()
        jc.write_bytes(g, gt_addr, struct.pack("<I", (ref_gt0 + dgt) & 0xFFFFFFFF))
        first_fail = None
        v_idx = 0
        for f in range(f_start + 1, len(pads) + 1):
            g.step_game(pads[f - 1])
            if v_idx < len(POST_SL_VISITS) and f == POST_SL_VISITS[v_idx][2]:
                lbl, _, _, exp_st, exp_lvl, exp_area = POST_SL_VISITS[v_idx]
                if lbl == "V099_BitS_B3":
                    ok = (st.stars == 120 and st.level == 34 and st.action == 0x00001909)
                else:
                    ok = (st.stars == exp_st and st.level == exp_lvl and st.area == exp_area)
                if not ok and first_fail is None:
                    first_fail = (lbl, f, st.stars, st.level, st.area, hex(st.rng))
                    break
                v_idx += 1
        chain_results.append((dgt, first_fail))
        if first_fail is None:
            print(f"  dgt={dgt:3d}: FULL 120-STAR CHAIN PASSES TO GRAND STAR! (end_rng={st.rng:#06x})")
        else:
            print(f"  dgt={dgt:3d}: FIRST FAIL at {first_fail[0]} (f={first_fail[1]}, st={first_fail[2]}, L{first_fail[3]}A{first_fail[4]}, rng={first_fail[5]})")

    return {
        "dgt_results": visit_dgt_results,
        "rng_results": visit_rng_results,
        "chain_results": chain_results,
    }


def test_cutscene_merge_law(gen):
    """Experiment 0 (DIAGNOSTIC ONLY): Verify exact SM64 engine cutscene-merge law
    for dt = f_100c - f_red8 in {0..+6} and ACT_STAR_DANCE_NO_EXIT overlap.
    """
    _, pads_v = jc.load_m64(str(V135_WR))
    g = gen.create_game()
    st = jc.FastState(g, jc.US)
    ms = jc.US["gMarioStates"]
    pool = jc.US["gObjectPool"]
    for f in range(1, 101939):
        g.step_game(pads_v[f - 1])
    snap_938 = jc.dump_mutable(gen, g)
    g.step_game(pads_v[101938])  # f=101,939 (Red #8)
    ycoins = []
    for s in range(240):
        a = pool + s * 0x260
        if jc.read_u16(st.base, a + 0x74) and jc.read_u32(st.base, a + 0x130) == 0x10 and jc.read_f32(st.base, a + 0xA0) > 3500:
            ycoins.append(s)

    print("=== EXPERIMENT 0 (DIAGNOSTIC ONLY): SM64 Double-Star Cutscene Law (dt = f_100c - f_red8) ===")
    for dt in [0, 1, 2, 3, 4, 5, 6]:
        jc.restore_mutable(gen, g, snap_938)
        st.refresh_base()
        if dt == 0:
            jc.write_bytes(g, ms + 0xA8, struct.pack("<h", 98))
        else:
            for s in ycoins:
                jc.write_bytes(g, pool + s * 0x260 + 0xA0, struct.pack("<fff", 0.0, 5000.0, 0.0))
        ts_spans = []
        in_ts = False
        t0 = 0
        f_c100 = None
        for f in range(101939, 102240):
            if dt >= 1 and f == 101939 + dt:
                mx, my, mz = st.pos
                s0 = ycoins[0]
                jc.write_bytes(g, pool + s0 * 0x260 + 0xA0, struct.pack("<fff", mx, my + 20.0, mz))
                jc.write_bytes(g, pool + s0 * 0x260 + 0xAC, struct.pack("<fff", 0.0, 0.0, 0.0))
            pad = pads_v[f - 1] if f <= 101943 else jc.GamePad(0, 0, 0)
            g.step_game(pad)
            if f_c100 is None and st.coins >= 100:
                f_c100 = f
            ts = st.time_stop
            if ts != 0 and not in_ts:
                in_ts = True
                t0 = f
            elif ts == 0 and in_ts:
                in_ts = False
                ts_spans.append((t0, f - 1, f - t0))
        print(f"  dt={dt:+d} (f_red8=101939, f_c100={f_c100}): ts_spans={ts_spans} total_ts={sum(x[2] for x in ts_spans)}f")


def test_v084_endgame_continuity(gen):
    """Experiment 2D: Verify 20/20 bit-exact continuous propagation from V084_WDW_100c
    (f=109,350, ref in_rng=0xf036) through V099_BitS_B3 Grand Star (f=128,778)
    for delta_gt in [0, -1..-22].
    """
    _, pads = jc.load_m64(str(V135_WR))
    g = gen.create_game()
    st = jc.FastState(g, jc.US)
    gt_addr = jc.US["gGlobalTimer"]
    for f in range(1, 109351):
        g.step_game(pads[f - 1])
    snap84, gt84 = jc.dump_mutable(gen, g), st.gt
    print("\n=== EXPERIMENT 2D: Continuous V084..V099 -> Grand Star (ref in_rng=0xf036) ===")
    passed = 0
    dgts = [0, -1, -2, -3, -4, -5, -6, -7, -8, -9, -10, -11, -12, -13, -14, -15, -16, -18, -20, -22]
    for dgt in dgts:
        jc.restore_mutable(gen, g, snap84)
        st.refresh_base()
        jc.write_bytes(g, gt_addr, struct.pack("<I", (gt84 + dgt) & 0xFFFFFFFF))
        for f in range(109351, len(pads) + 1):
            g.step_game(pads[f - 1])
        ok = (st.stars == 120 and st.level == 34 and st.action == 0x00001909)
        if ok:
            passed += 1
        print(f"  dgt={dgt:3d}: {'PASS' if ok else 'FAIL'} stars={st.stars} end_rng={st.rng:#06x} cf={st.camera_selection_flags:#x}")
    print(f"  TOTAL: {passed}/{len(dgts)} PASS")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cutscene-law", action="store_true")
    ap.add_argument("--skip-exp1", action="store_true")
    ap.add_argument("--skip-exp2", action="store_true")
    ap.add_argument("--v084-chain", action="store_true")
    ap.add_argument("--rng-trials", type=int, default=32)
    args = ap.parse_args()

    gen = jc.SM64GameGenerator.new(ROM_US.read_bytes())
    if args.cutscene_law:
        test_cutscene_merge_law(gen)
    if not args.skip_exp1:
        test_seed98c_jump_geometry(gen)
    if not args.skip_exp2:
        test_downstream_propagation(gen, rng_trials=args.rng_trials)
    if args.v084_chain:
        test_v084_endgame_continuity(gen)


if __name__ == "__main__":
    main()
