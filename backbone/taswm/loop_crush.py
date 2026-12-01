"""LoopCrush: Phase-Safe Wandering-Loop Excision + Closed-Loop PD/WM Re-Bridging!

Deletes multi-minute wandering loops (up to 25,000+ frames per star!) in seconds by finding
pairs (t1, t2) with t2 >> t1 where Mario returns to the same (x,y,z) with identical dynamic
progress phase (level, area, stars, red_coins, holding, keys, save_flags, and >= coins for
100-coin stars), then excising [t1..t2] via raw cut OR 14-arm Closed-Loop Pure-Pursuit PD
bridging across [t1 .. t2 + br_len]!
"""
import argparse
import json
import os
import time
import numpy as np

import env as E
import mlf
from warpweave import (
    CI_ACTION, CI_AREA, CI_CAM, CI_CTRL, CI_KEYS, CI_LEVEL, CI_PMODE, CI_SAVE, CI_STARS, CI_YAW,
    CF_PX, CF_PY, CF_PZ, CF_VX, CF_VY, CF_VZ,
    a_mash_cushion, closed_loop_pursuit_bridges, find_goal_frame, make_goal_spec,
)
from warpweave_push import locate_late_segments, verify_from_frame, verify_with_phase_align

CI_COINS = E.ci("coins")
CI_RED_COINS = E.ci("red_coins")
CI_HOLDING = E.ci("holding")


def find_phase_safe_loops(I_ref: np.ndarray, F_ref: np.ndarray, require_coins: bool = False, min_skip: int = 90, max_dist: float = 180.0, stride: int = 4):
    """Find candidate wandering loops (t1, t2, dist) where Mario revisits the same spot in the same phase."""
    T = len(I_ref)
    pos = np.stack([F_ref[:, CF_PX], F_ref[:, CF_PY], F_ref[:, CF_PZ]], -1)
    ctrl = (I_ref[:, CI_CTRL] == 1) & (I_ref[:, CI_PMODE] == 0)
    idx = np.nonzero(ctrl)[0][::stride]
    if len(idx) < 30:
        return []

    p = pos[idx]
    lvl = I_ref[idx, CI_LEVEL]
    area = I_ref[idx, CI_AREA]
    stars = I_ref[idx, CI_STARS]
    rcoins = I_ref[idx, CI_RED_COINS]
    coins = I_ref[idx, CI_COINS]
    hold = (I_ref[idx, CI_HOLDING] > 0)
    keys = I_ref[idx, CI_KEYS]
    save = I_ref[idx, CI_SAVE]

    # Sample up to 600 anchor points across the segment so distance matrix is tiny (<0.05s)
    if len(idx) > 650:
        step = max(1, len(idx) // 650)
        idx = idx[::step]
        p, lvl, area, stars, rcoins, coins, hold, keys, save = [
            x[::step] for x in (p, lvl, area, stars, rcoins, coins, hold, keys, save)
        ]

    # Pairwise distances [M, M]
    d2 = ((p[:, None, :] - p[None, :, :]) ** 2).sum(-1)
    dt = idx[None, :] - idx[:, None]
    same = (
        (dt >= min_skip)
        & (d2 <= max_dist * max_dist)
        & (lvl[:, None] == lvl[None, :])
        & (area[:, None] == area[None, :])
        & (stars[:, None] == stars[None, :])
        & (rcoins[:, None] == rcoins[None, :])
        & (hold[:, None] == hold[None, :])
        & (keys[:, None] == keys[None, :])
        & (save[:, None] == save[None, :])
    )
    if require_coins:
        same = same & (coins[:, None] >= coins[None, :])

    ii, jj = np.nonzero(same)
    if len(ii) == 0:
        return []

    # Score by biggest skip first, keeping diverse non-overlapping anchors
    skips = idx[jj] - idx[ii]
    dists = np.sqrt(d2[ii, jj])
    order = np.lexsort((dists, -skips))
    out = []
    used_bins = set()
    for o in order:
        t1, t2, d = int(idx[ii[o]]), int(idx[jj[o]]), float(dists[o])
        b = (t1 // 120, t2 // 120)
        if b in used_bins:
            continue
        used_bins.add(b)
        out.append((t2 - t1, d, t1, t2))
        if len(out) >= 60:
            break
    return out


def loop_crush_segment(pool, prefix_pads: np.ndarray, orig_seg: np.ndarray, is_hub: bool = False, require_coins: bool = False, max_rounds: int = 12):
    """Iteratively excise huge phase-safe wandering loops from `orig_seg` using raw cuts + 14-arm PD bridges!"""
    cur = orig_seg.copy()
    h_start = pool.replay(0, prefix_pads)
    pool.load([0], [h_start])
    I_ref, F_ref, _ = pool.wm_rollout([0], cur[None].astype(np.uint32))
    I_ref, F_ref = I_ref[0], F_ref[0]
    gspec = make_goal_spec(I_ref[-1], is_hub=is_hub)
    cush = a_mash_cushion(60)
    total_cut = 0

    for rd in range(max_rounds):
        cands = find_phase_safe_loops(I_ref, F_ref, require_coins=require_coins, min_skip=90, max_dist=200.0)
        if not cands:
            break
        won = False

        # 1) Fast batch test of TOP 28 raw loop excisions (14 threads x 2 batches -> <0.4s!)
        for base in range(0, min(28, len(cands)), 14):
            batch = cands[base:base + 14]
            seqs = [np.concatenate([cur[:t1], cur[t2:], cush]) for _, _, t1, t2 in batch]
            max_l = max(len(s) for s in seqs)
            bt = np.zeros((len(seqs), max_l), dtype=np.uint32)
            for bi, s in enumerate(seqs):
                bt[bi, :len(s)] = s
            ids = list(range(len(seqs)))
            pool.load(ids, [h_start] * len(seqs))
            Ir, _, _ = pool.wm_rollout(ids, bt)
            for bi, (sk, d, t1, t2) in enumerate(batch):
                td = find_goal_frame(Ir[bi], gspec)
                if 0 < td < len(cur):
                    new_cur = bt[bi, :td].copy()
                    sv = len(cur) - len(new_cur)
                    total_cut += sv
                    print(f"    [LoopCrush rd {rd}] RAW EXCISION [{t1}..{t2}] d={d:.0f}u -> -{sv}f ({len(cur)}->{len(new_cur)})!", flush=True)
                    cur = new_cur
                    won = True
                    break
            if won:
                break

        # 2) If raw cut missed, try 14-arm Closed-Loop Pure-Pursuit PD bridging on the TOP 8 biggest loops!
        if not won:
            for sk, d, t1, t2 in cands[:8]:
                br_len = min(32, len(cur) - t2 - 6)
                if br_len < 12:
                    continue
                pool.load([0], [h_start])
                if t1 > 0:
                    pool.wm_rollout([0], cur[None, :t1].astype(np.uint32))
                h_t1 = pool.save([0])[0]
                pads_pd, _ = closed_loop_pursuit_bridges(
                    pool, h_t1, I_ref[max(0, t1 - 1)], F_ref[max(0, t1 - 1)],
                    cur[t2:t2 + br_len], I_ref[t2:t2 + br_len], F_ref[t2:t2 + br_len],
                    br_len, n_arms=14,
                )
                rem = cur[t2 + br_len:]
                tails = np.stack([np.concatenate([pads_pd[a], rem, cush]) for a in range(len(pads_pd))])
                ids = list(range(len(pads_pd)))
                pool.load(ids, [h_t1] * len(pads_pd))
                Ip, _, _ = pool.wm_rollout(ids, tails.astype(np.uint32))
                pool.free([h_t1])
                for a in range(len(pads_pd)):
                    td = find_goal_frame(Ip[a], gspec)
                    if 0 < td and (t1 + td) < len(cur):
                        new_cur = np.concatenate([cur[:t1], tails[a, :td]])
                        sv = len(cur) - len(new_cur)
                        total_cut += sv
                        print(f"    [LoopCrush rd {rd}] PD-BRIDGED LOOP [{t1}..{t2}] d={d:.0f}u -> -{sv}f ({len(cur)}->{len(new_cur)})!", flush=True)
                        cur = new_cur
                        won = True
                        break
                if won:
                    break

        if not won:
            break
        # Refresh reference trajectory after committing the loop excision!
        pool.load([0], [h_start])
        I_ref, F_ref, _ = pool.wm_rollout([0], cur[None].astype(np.uint32))
        I_ref, F_ref = I_ref[0], F_ref[0]

    pool.free([h_start])
    return cur, total_cut


def main():
    ap = argparse.ArgumentParser(description="Test LoopCrush on the biggest late-game slogs (DDD2, DDD1, BitS, JRB, WDW, SSL, RR)")
    ap.add_argument("--movie", default=os.path.join(E.RUNS_DIR, "warpweave_120star.m64"))
    ap.add_argument("--threads", type=int, default=14)
    args = ap.parse_args()

    pool = E.make_pool(16, threads=args.threads)
    cur = E.read_movie(args.movie)
    orig_len = len(cur)
    print(f"[LoopCrush] Loaded {args.movie}: {orig_len}f ({orig_len/30/3600:.2f}h)", flush=True)

    info = locate_late_segments(pool, cur, approx_start=max(0, len(cur) - 180_000))
    # First crush BitS -> B3Pipe (zero downstream risk except B3!)
    s_b, e_b = info["bits_start"], info["b3_start"]
    print(f"\n=== LoopCrush BitS->B3Pipe [{s_b}..{e_b}] len={e_b - s_b}f ({(e_b-s_b)/30:.1f}s) ===", flush=True)
    new_b, cut_b = loop_crush_segment(pool, cur[:s_b + 1], cur[s_b + 1:e_b + 1], is_hub=True, require_coins=False)
    print(f"  BitS->B3Pipe cut={cut_b}f ({cut_b/30:.1f}s)!", flush=True)
    if cut_b > 0:
        cand, wf = verify_with_phase_align(pool, np.concatenate([cur[:s_b + 1], new_b]), cur[e_b + 1:], s_b, min(56, cut_b - 1))
        if cand is not None and len(cand) < len(cur):
            net = len(cur) - len(cand)
            cur = cand
            E.write_movie(args.movie, cur)
            print(f"  *** COMMITTED BitS LoopCrush (wf=+{wf}f): -{net}f (-{net/30:.1f}s) -> {len(cur)}f (vs 726580: -{726580-len(cur)}f = -{(726580-len(cur))/30:.2f}s!) ***", flush=True)

    # Next crush DDD2, DDD1, JRB, WDW, SSL, RR!
    info = locate_late_segments(pool, cur, approx_start=max(0, len(cur) - 180_000))
    for s in reversed(info["segs"]):
        if s["len"] < 2500:
            continue
        s0, e1 = s["start"], s["end"]
        is_100c = (s["stars_end"] - s["stars_start"] >= 2)
        print(f"\n=== LoopCrush L{s['lvl_start']}->L{s['lvl_end']} [{s0}..{e1}] len={s['len']}f ({s['len']/30:.1f}s) ===", flush=True)
        new_s, cut_s = loop_crush_segment(pool, cur[:s0 + 1], cur[s0 + 1:e1 + 1], is_hub=(s["kind"] == "hub"), require_coins=is_100c)
        print(f"  L{s['lvl_start']}->L{s['lvl_end']} cut={cut_s}f ({cut_s/30:.1f}s)!", flush=True)
        if cut_s > 0:
            cand, wf = verify_with_phase_align(pool, np.concatenate([cur[:s0 + 1], new_s]), cur[e1 + 1:], s0, min(28, cut_s - 1))
            if cand is not None and len(cand) < len(cur):
                net = len(cur) - len(cand)
                cur = cand
                E.write_movie(args.movie, cur)
                print(f"  *** COMMITTED L{s['lvl_start']}->L{s['lvl_end']} LoopCrush (wf=+{wf}f): -{net}f (-{net/30:.1f}s) -> {len(cur)}f (vs 726580: -{726580-len(cur)}f = -{(726580-len(cur))/30:.2f}s!) ***", flush=True)

    print(f"\n[LoopCrush DONE] {orig_len} -> {len(cur)} (session -{orig_len-len(cur)}f; total vs 726580: -{726580-len(cur)}f = -{(726580-len(cur))/30:.2f}s!)", flush=True)


if __name__ == "__main__":
    main()
