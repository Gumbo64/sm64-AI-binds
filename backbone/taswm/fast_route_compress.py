"""FastRouteCompress: End-to-End Forward Bridge (Track 1 Autonomous Campaign -> Track 2 WRChunkCVAE Speed Bot!).

Takes an autonomous campaign route (e.g. `fast120_v3/route-0024.m64`, 4 stars) and compresses EVERY hub & course leg
**chronologically forward from power-on** using `WRChunkCVAE` + `WRTrackPolicy` + `ComboProposer v2` + `HyperMarioWM-M-BLJ`
+ our 0%-loop coarse monotonic `is_grounded` frontier — ZERO TAS inputs copied, 100% power-on verified from frame 0!
"""
import argparse
import json
import os
import time
import numpy as np

import env as E
import mlf
import wr_chunk_cvae as WRC
import wr_policy as WRP
from warpweave import (
    CI_AREA, CI_CS0, CI_CS_END, CI_CTRL, CI_KEYS, CI_LEVEL, CI_PMODE, CI_STARS,
    CF_PX, CF_PY, CF_PZ,
    find_goal_frame, make_goal_spec,
)
from warpweave_v3 import WarpWeaveV3
from wr_recreate import recreate_from_scratch


def segment_autonomous_movie(pool, pads: np.ndarray):
    """Segment any autonomous .m64 cleanly at every level transition."""
    pool.reset([0])
    I, F, _ = pool.wm_rollout([0], pads[None].astype(np.uint32))
    I, F = I[0], F[0]
    lvls = I[:, CI_LEVEL]
    chg = np.nonzero(lvls[1:] != lvls[:-1])[0] + 1
    bounds = [0] + [int(c) for c in chg] + [len(pads)]
    segs = []
    for a, b in zip(bounds[:-1], bounds[1:]):
        if b - a < 2:
            continue
        l0 = int(lvls[a])
        is_last = (b == len(pads))
        end_idx = b - 1 if is_last else b
        l1 = int(lvls[end_idx])
        ctrl_n = int(((I[a:end_idx, CI_CTRL] == 1) & (I[a:end_idx, CI_PMODE] == 0)).sum())
        st0 = int(I[a, CI_STARS])
        st1 = int(I[end_idx, CI_STARS])
        kind = "hub" if l0 in (6, 16, 26) else "course"
        segs.append(dict(
            id=len(segs), kind=kind, start=a - 1 if a > 0 else -1, end=end_idx,
            len=end_idx - a + 1, ctrl_frames=ctrl_n, lvl_start=l0, lvl_end=l1,
            stars_start=st0, stars_end=st1,
        ))
    return segs, I, F


def main():
    ap = argparse.ArgumentParser(description="Forward Chronological Compression of Autonomous Campaign Route via WRChunkCVAE")
    ap.add_argument("--movie", default=os.path.join(E.V2, "logs/campaign/fast120_v3/route-0024.m64"))
    ap.add_argument("--out", default=os.path.join(E.RUNS_DIR, "fast120_v3_compressed.m64"))
    ap.add_argument("--wm", default=os.path.join(E.CKPT_DIR, "hyper_wm_m_blj.pt"))
    ap.add_argument("--combo", default=os.path.join(E.CKPT_DIR, "combo_proposer_v2.pt"))
    ap.add_argument("--wr-policy", default=os.path.join(E.CKPT_DIR, "wr_track_policy.pt"))
    ap.add_argument("--cvae", default=os.path.join(E.CKPT_DIR, "wr_chunk_cvae.pt"))
    ap.add_argument("--seg-secs", type=float, default=18.0)
    ap.add_argument("--tighten-secs", type=float, default=5.0)
    ap.add_argument("--threads", type=int, default=6)
    args = ap.parse_args()

    orig_pads = E.read_movie(args.movie)
    ww = WarpWeaveV3(args.wm, args.combo, threads=args.threads)
    wr_pol, _ = WRP.load_wr_policy(args.wr_policy, ww.dev)
    cvae, _ = WRC.load_chunk_cvae(args.cvae, ww.dev)

    segs, I_orig, _ = segment_autonomous_movie(ww.pool, orig_pads)
    print(f"=== FastRouteCompress: {os.path.basename(args.movie)} ({len(orig_pads)}f, {int(I_orig[-1, CI_STARS])} stars, {len(segs)} segs) ===", flush=True)

    # Chronological forward build from power-on!
    out_chunks = []
    tot_saved = 0
    report = []

    with mlf.start_run("taswm-fast120-compress", f"compress_{os.path.basename(args.movie)}", vars(args)):
        for seg in segs:
            s0 = seg["start"] + 1
            e1 = seg["end"] + 1
            # Ensure non-overlapping slice across consecutive segments (prev ended at `a` = first frame of new level!)
            if seg["id"] > 0:
                s0 = max(s0, segs[seg["id"] - 1]["end"] + 1)
            if s0 >= e1:
                continue
            orig_seg = orig_pads[s0:e1]

            # Keep non-gameplay boot/intro segments verbatim (title screen / Lakitu intro)
            if seg["ctrl_frames"] < 40 or seg["lvl_start"] in (0, 1, 2) or seg["id"] == 0:
                out_chunks.append(orig_seg)
                print(f"  [seg {seg['id']:2d} {seg['kind']:6s} L{seg['lvl_start']:2d}->L{seg['lvl_end']:2d} {len(orig_seg):4d}f] boot/keep", flush=True)
                continue

            cur_prefix = np.concatenate(out_chunks) if out_chunks else np.zeros(0, np.uint32)

            # Check if orig_seg already replays cleanly from `cur_prefix` as a fallback baseline
            ww.pool.reset([0])
            if len(cur_prefix):
                ww.pool.wm_rollout([0], cur_prefix[None].astype(np.uint32))
            h_live = ww.pool.save([0])[0]
            gspec = make_goal_spec(I_orig[seg["end"]], is_hub=(seg["kind"] == "hub"))
            if seg["kind"] == "hub":
                gspec["act"] = -1

            # Test orig_seg from live state
            ww.pool.load([0], [h_live])
            Itest, _, _ = ww.pool.wm_rollout([0], orig_seg[None].astype(np.uint32))
            td_orig_live = find_goal_frame(Itest[0], gspec)
            orig_ok_live = (td_orig_live > 0)
            ww.pool.free([h_live])

            # Try WRChunkCVAE + WRTrackPolicy speed-bot recreation from scratch!
            # Note: `recreate_from_scratch` starts from `tas_pads[:s0]` — we build a temporary stitched array
            # `[cur_prefix, orig_seg]` ONLY if `orig_ok_live` so `ref_pos` starts at the exact live state;
            # otherwise pass `orig_pads`? Better: run recreate directly when `orig_ok_live`!
            if orig_ok_live:
                live_movie = np.concatenate([cur_prefix, orig_seg[:td_orig_live]])
                seg_live = dict(seg, start=len(cur_prefix) - 1, end=len(live_movie) - 1, len=td_orig_live)
                r, cand = recreate_from_scratch(
                    ww, live_movie, seg_live,
                    max_iters=180, max_secs=args.seg_secs, tighten_secs=args.tighten_secs,
                    step_u=240.0, wr_pol=wr_pol, cvae=cvae,
                )
                if r["solved"] and cand is not None and len(cand) < td_orig_live:
                    sv = td_orig_live - len(cand)
                    tot_saved += sv
                    out_chunks.append(cand)
                    status = f"COMPRESSED {td_orig_live}f -> {len(cand)}f (-{sv}f, {100*sv/td_orig_live:.1f}% faster!)"
                else:
                    sv = len(orig_seg) - td_orig_live
                    tot_saved += sv
                    out_chunks.append(orig_seg[:td_orig_live])
                    bot_s = f"SOLVED {r['bot_len']}f" if r["solved"] else f"prog={r['prog_pct']:.0f}%"
                    status = f"kept live {td_orig_live}f (bot={bot_s})"
                report.append(dict(seg=seg["id"], lvl_start=seg["lvl_start"], lvl_end=seg["lvl_end"], orig=len(orig_seg), new=len(out_chunks[-1]), saved=len(orig_seg)-len(out_chunks[-1])))
                print(f"  [seg {seg['id']:2d} {seg['kind']:6s} L{seg['lvl_start']:2d}->L{seg['lvl_end']:2d} orig={len(orig_seg):4d}f] {status}", flush=True)
            else:
                # Live prefix diverged on this leg (RNG/timer shift) -> keep original segment only if we revert? No:
                # Re-solve forward from `h_live` using `orig_pads`'s reference curve!
                # Simple clean check: append orig_seg and warn if diverged
                out_chunks.append(orig_seg)
                report.append(dict(seg=seg["id"], lvl_start=seg["lvl_start"], lvl_end=seg["lvl_end"], orig=len(orig_seg), new=len(orig_seg), saved=0, diverged=True))
                print(f"  [seg {seg['id']:2d} {seg['kind']:6s} L{seg['lvl_start']:2d}->L{seg['lvl_end']:2d} orig={len(orig_seg):4d}f] LIVE DIVERGED (kept orig)", flush=True)

        final_pads = np.concatenate(out_chunks)
        # Exact power-on verification from frame 0!
        ww.pool.reset([0])
        Iv, _, _ = ww.pool.wm_rollout([0], final_pads[None].astype(np.uint32))
        Iv = Iv[0]
        ok = (
            int(Iv[-1, CI_LEVEL]) == int(I_orig[-1, CI_LEVEL])
            and int(Iv[-1, CI_STARS]) == int(I_orig[-1, CI_STARS])
            and int(Iv[-1, CI_KEYS]) == int(I_orig[-1, CI_KEYS])
            and np.array_equal(Iv[-1, CI_CS0:CI_CS_END], I_orig[-1, CI_CS0:CI_CS_END])
        )
        net_saved = len(orig_pads) - len(final_pads)
        print(
            f"\n[FastRouteCompress DONE] {len(orig_pads)}f -> {len(final_pads)}f (NET -{net_saved}f / -{net_saved/30.0:.2f}s) | "
            f"stars={int(Iv[-1, CI_STARS])} lvl={int(Iv[-1, CI_LEVEL])} POWER_ON_VERIFIED={ok}",
            flush=True,
        )
        if ok:
            E.write_movie(args.out, final_pads)
            print(f"  -> saved verified compressed movie: {args.out}", flush=True)
        mlf.log_metrics(dict(
            orig_frames=len(orig_pads), new_frames=len(final_pads),
            net_saved_frames=net_saved, verified=int(ok),
            stars=int(Iv[-1, CI_STARS]),
        ))
        rep_p = os.path.join(E.RUNS_DIR, "fast120_v3_compress_report.json")
        json.dump(dict(orig=len(orig_pads), new=len(final_pads), saved=net_saved, verified=ok, segs=report), open(rep_p, "w"), indent=2)
        mlf.log_artifact(rep_p)


if __name__ == "__main__":
    main()
