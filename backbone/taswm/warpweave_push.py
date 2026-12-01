"""WarpWeave Push (v3.2): Compound-Rebase & Multi-Stage BitS/Late-Game 120-Star Optimizer!

Builds directly on top of the current verified `runs/warpweave_120star.m64` (726,251f -> lower!),
using:
1. Exact live boundary detection (BitS -> B3Pipe lvl=34 -> Grand Star Ending lvl=16 act=0x1918 -> Credits 0x131a).
2. Compound multi-round rebasing: every verified improvement immediately becomes the new seed movie
   so speedups compound across multiple passes on long courses (BitS, DDD, JRB, WDW, Castle hubs!).
3. Wide parallel soft-funnel phase alignment (0..28 idle frames across 14 CPU threads) at Bowser 3 /
   moving-platform transitions when a big upstream speedup (>30f) shifts global_timer.
4. Full power-on verification (120 stars + 2 keys + Grand Star + Credits Cake 0x131a) logged to MLflow!
"""
import argparse
import json
import os
import time
import numpy as np

import env as E
import mlf
from warpweave_v3 import WarpWeaveV3, CI_LEVEL, CI_AREA, CI_ACTION, CI_STARS, CI_KEYS, CI_CTRL, CI_PMODE


def locate_late_segments(pool, pads: np.ndarray, approx_start: int = 640_000):
    """Find exact live segment boundaries near the end of ANY verified 120-star movie!"""
    h = pool.replay(0, pads[:approx_start])
    pool.load([0], [h])
    I, _, _ = pool.wm_rollout([0], pads[None, approx_start:].astype(np.uint32))
    pool.free([h])
    I = I[0]
    lvls = I[:, CI_LEVEL]
    stars = I[:, CI_STARS]
    acts = I[:, CI_ACTION]

    # Find BitS (lvl 21) start, B3 (lvl 34) start, and Ending (lvl 16, act 0x1918) start!
    bits_idx = np.nonzero((lvls == 21) & (stars == 120))[0]
    b3_idx = np.nonzero((lvls == 34) & (stars == 120))[0]
    end_idx = np.nonzero((lvls == 16) & (acts == 0x1918) & (stars == 120))[0]
    cake_idx = np.nonzero((acts == 0x131a) & (stars == 120))[0]

    # Also locate all level-transition segments from approx_start up to BitS!
    chg = np.nonzero(lvls[1:] != lvls[:-1])[0] + 1
    segs = []
    prev = 0
    for c in chg:
        f0 = approx_start + prev
        f1 = approx_start + int(c)
        if f1 - f0 >= 400 and f1 <= (approx_start + int(bits_idx[0])):
            l0 = int(lvls[prev])
            l1 = int(lvls[int(c)])
            st0 = int(stars[prev])
            st1 = int(stars[int(c)])
            # Only keep meaningful course/hub segments (skip 100f castle re-entry blips)
            if l0 != l1:
                segs.append(dict(
                    start=f0, end=f1, len=f1 - f0,
                    kind="hub" if (l0 in (6, 16, 26)) else "course",
                    lvl_start=l0, lvl_end=l1,
                    stars_start=st0, stars_end=st1,
                    keys_start=2, keys_end=2,
                ))
        prev = int(c)

    info = dict(
        bits_start=approx_start + int(bits_idx[0]),
        b3_start=approx_start + int(b3_idx[0]),
        ending_start=approx_start + int(end_idx[0]),
        cake_frame=approx_start + int(cake_idx[0]) if len(cake_idx) else -1,
        segs=segs,
    )
    return info


def verify_from_frame(pool, full_pads: np.ndarray, check_from: int) -> bool:
    """Verify from `check_from` all the way to 120 stars + Grand Star Ending + Credits Cake (0x131a)!"""
    h = pool.replay(0, full_pads[:check_from])
    pool.load([0], [h])
    Iv, _, _ = pool.wm_rollout([0], full_pads[None, check_from:].astype(np.uint32))
    pool.free([h])
    Iv = Iv[0]
    ok = (
        int(Iv[-1, CI_STARS]) >= 120
        and int(Iv[-1, CI_KEYS]) >= 2
        and bool((Iv[:, CI_ACTION] == 0x1918).any())
        and bool((Iv[:, CI_ACTION] == 0x131a).any())
    )
    return ok


def verify_with_phase_align(pool, prefix_new: np.ndarray, tail: np.ndarray, check_from: int, max_wf: int):
    """Verify prefix_new + wf*0 + tail in parallel across 14 threads (wf=0..max_wf) all the way to Credits!
    Returns (full_pads, wf_used) or (None, -1)."""
    # Fast check wf=0 first!
    cand0 = np.concatenate([prefix_new, tail])
    if verify_from_frame(pool, cand0, check_from):
        return cand0, 0
    if max_wf <= 0:
        return None, -1
    h_p = pool.replay(0, prefix_new)
    found_wf = -1
    for base_wf in range(1, max_wf + 1, 14):
        wfs = list(range(base_wf, min(max_wf + 1, base_wf + 14)))
        max_l = len(tail) + max(wfs)
        bt = np.zeros((len(wfs), max_l), dtype=np.uint32)
        for bi, wf in enumerate(wfs):
            bt[bi, wf:wf + len(tail)] = tail
        ids = list(range(len(wfs)))
        pool.load(ids, [h_p] * len(wfs))
        Iw, _, _ = pool.wm_rollout(ids, bt)
        for bi, wf in enumerate(wfs):
            if (
                int(Iw[bi, -1, CI_STARS]) >= 120
                and int(Iw[bi, -1, CI_KEYS]) >= 2
                and (Iw[bi, :, CI_ACTION] == 0x1918).any()
                and (Iw[bi, :, CI_ACTION] == 0x131a).any()
            ):
                found_wf = wf
                break
        if found_wf >= 0:
            break
    pool.free([h_p])
    if found_wf >= 0:
        cand = np.concatenate([prefix_new, np.zeros(found_wf, dtype=np.uint32), tail])
        return cand, found_wf
    return None, -1


def verify_with_bits_phase_align(pool, cand_no_wf: np.ndarray, s0: int, bits_start_new: int, max_wf: int):
    """If a speedup before BitS passed all intermediate levels and ONLY desynced BitS/B3,
    try wf=1..max_wf idle frames right at BitS entry (bits_start_new)!"""
    if max_wf <= 0 or bits_start_new <= s0 or bits_start_new >= len(cand_no_wf) - 100:
        return None, -1
    # Check if prefix up to bits_start_new reached lvl 21 with 120 stars cleanly!
    h_b = pool.replay(0, cand_no_wf[:bits_start_new + 1])
    pool.load([0], [h_b])
    Ichk, _, _ = pool.wm_rollout([0], cand_no_wf[None, bits_start_new + 1 : bits_start_new + 6].astype(np.uint32))
    if int(Ichk[0, -1, CI_STARS]) < 120 or int(Ichk[0, -1, CI_LEVEL]) != 21:
        pool.free([h_b])
        return None, -1
    tail = cand_no_wf[bits_start_new + 1:]
    found_wf = -1
    for base_wf in range(1, max_wf + 1, 14):
        wfs = list(range(base_wf, min(max_wf + 1, base_wf + 14)))
        max_l = len(tail) + max(wfs)
        bt = np.zeros((len(wfs), max_l), dtype=np.uint32)
        for bi, wf in enumerate(wfs):
            bt[bi, wf:wf + len(tail)] = tail
        ids = list(range(len(wfs)))
        pool.load(ids, [h_b] * len(wfs))
        Iw, _, _ = pool.wm_rollout(ids, bt)
        for bi, wf in enumerate(wfs):
            if (
                int(Iw[bi, -1, CI_STARS]) >= 120
                and int(Iw[bi, -1, CI_KEYS]) >= 2
                and (Iw[bi, :, CI_ACTION] == 0x1918).any()
                and (Iw[bi, :, CI_ACTION] == 0x131a).any()
            ):
                found_wf = wf
                break
        if found_wf >= 0:
            break
    pool.free([h_b])
    if found_wf >= 0:
        return np.concatenate([cand_no_wf[:bits_start_new + 1], np.zeros(found_wf, dtype=np.uint32), tail]), found_wf
    return None, -1


def verify_with_b3_phase_align(pool, cand_no_wf: np.ndarray, b3_start_new: int, max_wf: int = 28):
    """If an upstream speedup passed ALL levels including BitS and ONLY failed Bowser 3 RNG/phase,
    try wf=1..max_wf idle frames right at B3 entry (only ~10k frames left -> <0.3s across 14 threads!)"""
    if max_wf <= 0 or b3_start_new <= 100 or b3_start_new >= len(cand_no_wf) - 100:
        return None, -1
    h_b3 = pool.replay(0, cand_no_wf[:b3_start_new + 1])
    pool.load([0], [h_b3])
    Ichk, _, _ = pool.wm_rollout([0], cand_no_wf[None, b3_start_new + 1 : b3_start_new + 6].astype(np.uint32))
    if int(Ichk[0, -1, CI_STARS]) < 120 or int(Ichk[0, -1, CI_LEVEL]) != 34:
        pool.free([h_b3])
        return None, -1
    tail = cand_no_wf[b3_start_new + 1:]
    found_wf = -1
    for base_wf in range(1, max_wf + 1, 14):
        wfs = list(range(base_wf, min(max_wf + 1, base_wf + 14)))
        max_l = len(tail) + max(wfs)
        bt = np.zeros((len(wfs), max_l), dtype=np.uint32)
        for bi, wf in enumerate(wfs):
            bt[bi, wf:wf + len(tail)] = tail
        ids = list(range(len(wfs)))
        pool.load(ids, [h_b3] * len(wfs))
        Iw, _, _ = pool.wm_rollout(ids, bt)
        for bi, wf in enumerate(wfs):
            if (
                int(Iw[bi, -1, CI_STARS]) >= 120
                and int(Iw[bi, -1, CI_KEYS]) >= 2
                and (Iw[bi, :, CI_ACTION] == 0x1918).any()
                and (Iw[bi, :, CI_ACTION] == 0x131a).any()
            ):
                found_wf = wf
                break
        if found_wf >= 0:
            break
    pool.free([h_b3])
    if found_wf >= 0:
        return np.concatenate([cand_no_wf[:b3_start_new + 1], np.zeros(found_wf, dtype=np.uint32), tail]), found_wf
    return None, -1


def verify_portfolio_parallel(pool, prefix_before_s0: np.ndarray, cands: list, tail_after: np.ndarray):
    """Test up to 14 diverse faster segment solutions (with distinct boundary rng_seeds & global_timers!)
    in ONE parallel 14-thread rollout all the way to 120 stars + Grand Star + Credits Cake (0x131a)!
    Returns the SHORTEST passing full movie, or None."""
    if not cands:
        return None, -1
    batch = cands[:14]
    h_s0 = pool.replay(0, prefix_before_s0)
    seqs = [np.concatenate([c, tail_after]) for c in batch]
    max_l = max(len(s) for s in seqs)
    bt = np.zeros((len(seqs), max_l), dtype=np.uint32)
    for bi, s in enumerate(seqs):
        bt[bi, :len(s)] = s
    ids = list(range(len(seqs)))
    pool.load(ids, [h_s0] * len(seqs))
    Iv, _, _ = pool.wm_rollout(ids, bt)
    pool.free([h_s0])
    # batch is already sorted shortest -> longest, so first hit is the shortest verified movie!
    for bi, s in enumerate(seqs):
        el = len(s) - 1
        if (
            int(Iv[bi, el, CI_STARS]) >= 120
            and int(Iv[bi, el, CI_KEYS]) >= 2
            and (Iv[bi, :el + 1, CI_ACTION] == 0x1918).any()
            and (Iv[bi, :el + 1, CI_ACTION] == 0x131a).any()
        ):
            return np.concatenate([prefix_before_s0, s]), bi
    return None, -1


def main():
    ap = argparse.ArgumentParser(description="WarpWeave v3.3 Compound-Rebase 120-Star Push")
    ap.add_argument("--movie", default=os.path.join(E.RUNS_DIR, "warpweave_120star.m64"))
    ap.add_argument("--wm", default=os.path.join(E.CKPT_DIR, "hyper_wm_m_lh.pt"))
    ap.add_argument("--combo", default=os.path.join(E.CKPT_DIR, "combo_proposer_v2.pt"))
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--bits-secs", type=float, default=20.0)
    ap.add_argument("--seg-secs", type=float, default=16.0)
    ap.add_argument("--window-back", type=int, default=165_000, help="Search segments within last N frames of movie")
    ap.add_argument("--n-late", type=int, default=18, help="Number of pre-BitS segments to scan per round")
    ap.add_argument("--skip-bits", action="store_true", help="Focus compute on pre-BitS late-game segments")
    ap.add_argument("--threads", type=int, default=14)
    args = ap.parse_args()

    if not os.path.exists(args.wm):
        args.wm = os.path.join(E.CKPT_DIR, "hyper_wm_m.pt")
    if not os.path.exists(args.combo):
        args.combo = os.path.join(E.CKPT_DIR, "combo_proposer.pt")

    cur_pads = E.read_movie(args.movie)
    start_len = len(cur_pads)
    ww = WarpWeaveV3(args.wm, args.combo, threads=args.threads)
    total_round_saved = 0

    with mlf.start_run("taswm-warpweave", f"warpweave_push_v3_2_r{args.rounds}", vars(args)):
        for rd in range(1, args.rounds + 1):
            info = locate_late_segments(ww.pool, cur_pads, approx_start=max(0, len(cur_pads) - 90_000))
            print(
                f"\n=== WarpWeave Push Round {rd}/{args.rounds} | movie={len(cur_pads)}f "
                f"(vs 726580: -{726580 - len(cur_pads)}f) | BitS={info['bits_start']} B3={info['b3_start']} End={info['ending_start']} ===",
                flush=True,
            )

            # 1) Progressive Dense BitS Sub-Window Optimizer (1250f..8000f before B3 pipe!):
            #    Uses Top-14 Boundary-RNG Portfolio Commit + parallel B3 wf phase-align!
            if not args.skip_bits:
                for win_i, win_len in enumerate((1250, 2400, 3600, 5000, 6500, 8000)):
                    info = locate_late_segments(ww.pool, cur_pads, approx_start=max(0, len(cur_pads) - 30_000))
                    e_pipe = info["b3_start"]
                    s_climb = max(info["bits_start"], e_pipe - win_len)
                    seg_climb = dict(
                        id=2095 + win_i, kind="hub", name=f"BitS_{win_len}", end_name="B3Pipe",
                        start=s_climb, end=e_pipe, len=e_pipe - s_climb,
                        ctrl_frames=max(400, int((e_pipe - s_climb) * 0.85)),
                        stars_start=120, stars_end=120, keys_start=2, keys_end=2, slack_est=float(win_len * 0.45),
                    )
                    new_cl, orig_cl, saved_cl, rep_cl = ww.optimize_segment(cur_pads, seg_climb, max_iters=100, max_secs=args.bits_secs)
                    print(f"  [BitS sub-{win_len}f len={orig_cl}] saved={saved_cl}f ({rep_cl['secs']}s)", flush=True)
                    if saved_cl > 0:
                        prefix_s0 = cur_pads[:s_climb + 1]
                        b3_and_tail = cur_pads[e_pipe + 1:]
                        port_cands = getattr(ww, "last_cands", None) or [new_cl]
                        cand, p_idx = verify_portfolio_parallel(ww.pool, prefix_s0, port_cands, b3_and_tail)
                        how_cl = f"portfolio#{p_idx}/{len(port_cands)}"
                        if cand is None:
                            prefix_new = np.concatenate([prefix_s0, new_cl])
                            cand, found_wf = verify_with_phase_align(ww.pool, prefix_new, b3_and_tail, s_climb, min(28, saved_cl - 1))
                            how_cl = f"wf+{found_wf}f"
                        if cand is not None and len(cand) < len(cur_pads):
                            net_sv = len(cur_pads) - len(cand)
                            cur_pads = cand
                            total_round_saved += net_sv
                            E.write_movie(args.movie, cur_pads)
                            print(
                                f"  *** COMMITTED BitS sub-{win_len}f ({how_cl}): -{net_sv}f -> movie={len(cur_pads)}f "
                                f"(total vs 726580: -{726580 - len(cur_pads)}f = -{(726580 - len(cur_pads))/30.0:.2f}s!) ***",
                                flush=True,
                            )

            # 2) Reverse-order sweep across last `n_late` pre-BitS segments WITHOUT breaking!
            #    Because we go strictly late -> early, committing a later segment leaves ALL earlier
            #    segments' [s0, e1] indices 100% invariant (we only shift bits_start / b3_start by -shift_acc)!
            info_all = locate_late_segments(ww.pool, cur_pads, approx_start=max(0, len(cur_pads) - args.window_back))
            shift_acc = 0
            for idx_s, s_meta in enumerate(reversed(info_all["segs"][-args.n_late:])):
                s0, e1 = s_meta["start"], s_meta["end"]
                # For very long course segments (>4500f like DDD2=14023f, DDD1=11937f), ALSO try a dense
                # sub-window covering the final 2400f before star grab/exit so waypoints are ~55f apart!
                sub_trials = [(s0, e1, f"L{s_meta['lvl_start']}->L{s_meta['lvl_end']}")]
                if (e1 - s0) > 4500:
                    sub_trials.insert(0, (e1 - 2400, e1, f"L{s_meta['lvl_start']}_sub2400->L{s_meta['lvl_end']}"))
                    sub_trials.insert(1, (e1 - 4800, e1, f"L{s_meta['lvl_start']}_sub4800->L{s_meta['lvl_end']}"))
                for sub_i, (ts0, te1, tlabel) in enumerate(sub_trials):
                    seg_d = dict(
                        id=500 + rd * 50 + idx_s * 3 + sub_i, kind=s_meta["kind"],
                        name=tlabel.split("->")[0][:9], end_name=tlabel.split("->")[1][:9],
                        start=ts0, end=te1, len=te1 - ts0,
                        ctrl_frames=max(200, int((te1 - ts0) * 0.7)),
                        stars_start=s_meta["stars_start"], stars_end=s_meta["stars_end"],
                        keys_start=2, keys_end=2, slack_est=float((te1 - ts0) * 0.3),
                    )
                    new_s, orig_sl, sv_s, rep_s = ww.optimize_segment(cur_pads, seg_d, max_iters=70, max_secs=args.seg_secs)
                    print(f"  [Late #{idx_s:2d} {tlabel} len={orig_sl}] saved={sv_s}f ({rep_s['secs']}s)", flush=True)
                    if sv_s > 0:
                        prefix_s0 = cur_pads[:ts0 + 1]
                        tail_after = cur_pads[te1 + 1:]
                        port_cands = getattr(ww, "last_cands", None) or [new_s]
                        cand, port_idx = verify_portfolio_parallel(ww.pool, prefix_s0, port_cands, tail_after)
                        where_wf = f"portfolio#{port_idx}/{len(port_cands)}"
                        if cand is None and len(tail_after) <= 65_000:
                            prefix_new = np.concatenate([prefix_s0, new_s])
                            cand, wf_u = verify_with_phase_align(ww.pool, prefix_new, tail_after, ts0, min(14, sv_s - 2))
                            where_wf = f"next_wf+{wf_u}f"
                        if cand is None and sv_s >= 4:
                            cand0 = np.concatenate([prefix_s0, new_s, tail_after])
                            b3_new = info_all["b3_start"] - shift_acc - sv_s
                            cand, wf_u = verify_with_b3_phase_align(ww.pool, cand0, b3_new, min(28, sv_s - 2))
                            where_wf = f"b3_wf+{wf_u}f"
                        if cand is None and sv_s >= 8:
                            cand0 = np.concatenate([prefix_s0, new_s, tail_after])
                            bits_new = info_all["bits_start"] - shift_acc - sv_s
                            cand, wf_u = verify_with_bits_phase_align(ww.pool, cand0, ts0, bits_new, min(28, sv_s - 4))
                            where_wf = f"bits_wf+{wf_u}f"
                        if cand is not None and len(cand) < len(cur_pads) and verify_from_frame(ww.pool, cand, ts0):
                            net_sv = len(cur_pads) - len(cand)
                            cur_pads = cand
                            shift_acc += net_sv
                            total_round_saved += net_sv
                            E.write_movie(args.movie, cur_pads)
                            print(
                                f"  *** COMMITTED Late #{idx_s:2d} {tlabel} ({where_wf}): -{net_sv}f -> movie={len(cur_pads)}f "
                                f"(total vs 726580: -{726580 - len(cur_pads)}f = -{(726580 - len(cur_pads))/30.0:.2f}s!) ***",
                                flush=True,
                            )
                            break  # Committed a sub-window on this segment -> move cleanly to next earlier segment!

            mlf.log_metrics(dict(
                full_movie_orig_frames=726580,
                full_movie_new_frames=len(cur_pads),
                full_movie_saved_frames=726580 - len(cur_pads),
                full_movie_saved_secs=(726580 - len(cur_pads)) / 30.0,
                push_session_saved=total_round_saved,
                **ww.stats,
            ), step=rd)

    print(
        f"\n[WarpWeave Push DONE] {start_len} -> {len(cur_pads)} (session -{total_round_saved}f; "
        f"total vs t1/final.m64 726580: -{726580 - len(cur_pads)}f = -{(726580 - len(cur_pads))/30.0:.2f}s!)",
        flush=True,
    )


if __name__ == "__main__":
    main()
