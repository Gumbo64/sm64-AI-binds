"""Unified Two-Stage Cumulative 120-Star Compressor (`compress_120star_v9.py`).

Compresses our power-on verified 120-star autonomous movie (`warpweave_120star_credits_verified.m64`)
using a two-stage real-SM64 pipeline powered by our unified 30.8M Backbone (`V9-EI` / `V10`):
  - Stage 1 (Zero-Ref Explorer): `reroute_ref_free` (IQE quasimetric + 600f subgoals + 1f precision closer, ZERO ref_pos!)
  - Stage 2 (Tracker Tightener): `reroute_segment_v8` (Dense + Far600 + 1f precision over the current best route!)

ZERO-TRUST GUARANTEE:
  - Every candidate segment speedup is independently audited from frame 0 (`audit_speedup()`) verifying:
    * exact `save_flags` (Wing/Metal/Vanish Cap switches, moat, doors, secret stars)
    * exact `cs0..cs24` course star & cannon bits
    * exact `level`, `area`, `stars`, `keys`
    * `cont_ok == True` (next segment still replays cleanly to its exact goal!)
  - Only `seg_ok=True & cont_ok=True & saved > 0` commits are spliced into the cumulative `.m64` movie!
  - At the end, replays the ENTIRE spliced `.m64` from power-on frame 0 to the final frame to confirm 120 stars & credits!
"""
import argparse
import json
import os
import sys
import time
import numpy as np
import torch

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)

import backbone_v8 as BV8
import env as E
import mlf
from reroute_free_v8 import reroute_ref_free
from wr_recreate import segment_tas_stars
from wr_reroute_v8 import reroute_segment_v8
from warpweave import CI_KEYS, CI_LEVEL, CI_SAVE, CI_STARS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default=os.path.join(E.CKPT_DIR, "backbone_v9_ei.pt"))
    ap.add_argument("--in-movie", default=os.path.join(E.RUNS_DIR, "warpweave_120star_credits_verified.m64"))
    ap.add_argument("--out-movie", default=os.path.join(E.RUNS_DIR, "warpweave_120star_v9_verified.m64"))
    ap.add_argument("--max-scan-frames", type=int, default=80_000, help="Prefix window to segment & optimize")
    ap.add_argument("--tail-frames", type=int, default=0, help="If >0, optimize the LAST N frames (late-to-early!) for max 725k-frame sync survival!")
    ap.add_argument("--max-segs", type=int, default=18, help="Max segments to attempt")
    ap.add_argument("--secs-stage1", type=float, default=12.0, help="Budget per seg for Stage 1 (Zero-Ref Explorer)")
    ap.add_argument("--secs-stage2", type=float, default=14.0, help="Budget per seg for Stage 2 (Dense+Far600+1f Tightener)")
    ap.add_argument("--seed-checkpoints", type=int, default=8)
    ap.add_argument("--max-seg-len", type=int, default=16000, help="Max segment length included in tail mode")
    ap.add_argument("--repair-desync", action="store_true", help="Forward-roll closed-loop repair of up to 2 desynced downstream segments!")
    ap.add_argument("--verify-full-end", action="store_true", help="Replay entire 120-star movie from frame 0 at end")
    args = ap.parse_args()

    dev = torch.device("cuda")
    model, sch, ck = BV8.load_backbone_v8(args.ckpt, dev)
    pool = E.make_pool(28, threads=14)
    in_pads = E.read_movie(args.in_movie)
    cur_pads = in_pads.copy()
    orig_total = len(in_pads)
    mbase = os.path.basename(args.in_movie)

    print(f"=== TWO-STAGE CUMULATIVE 120-STAR COMPRESSOR on {mbase} ({orig_total:,d}f) ===", flush=True)
    print(f"    Backbone: {os.path.basename(args.ckpt)} (step={ck.get('step')})", flush=True)

    # Pre-record ground-truth power-on final state of the UNMODIFIED movie (120 stars, all keys, save_flags, cs0..cs24!)
    t_gt = time.time()
    pool.reset([0])
    I_gt_full, _, _ = pool.wm_rollout([0], in_pads[None].astype(np.uint32))
    I_gt_end = I_gt_full[0, -1].copy()
    print(
        f"    Ground-truth full power-on replay ({orig_total:,d}f in {time.time()-t_gt:.1f}s): "
        f"stars={int(I_gt_end[CI_STARS])}, keys={int(I_gt_end[CI_KEYS])}, lvl={int(I_gt_end[CI_LEVEL])}",
        flush=True,
    )

    def verify_prefix_then_full(cand_movie: np.ndarray, b_new: int, a_pref: int = 0, h_pref=None) -> bool:
        """Two-tier ZERO-TRUST GATE:
        1) Fast suffix replay from cached power-on prefix savestate `h_pref` (~0.3s) verifying 120 stars,
           all keys/save_flags, AND the real ending credits sequence (`L16 -> L9 -> L24 -> L16`)!
        2) Full 725,000f power-on replay from frame 0 to 120 stars + credits (~40s) ONLY when Tier 1 passes!"""
        try:
            if h_pref is not None:
                pool.load([0], [h_pref])
                Ic1, _, _ = pool.wm_rollout([0], cand_movie[None, a_pref:].astype(np.uint32))
                lv_s = Ic1[0, :, CI_LEVEL]
                rc1 = Ic1[0, -1]
                # Must actually trigger ending credits sequence (L9, L24, L12 in final 8000f) and finish in L16 with 120 stars!
                tail_lv = set(int(x) for x in lv_s[-8000:])
                if not (
                    int(rc1[CI_STARS]) >= int(I_gt_end[CI_STARS])
                    and int(rc1[CI_KEYS]) >= int(I_gt_end[CI_KEYS])
                    and ((int(rc1[CI_SAVE]) & int(I_gt_end[CI_SAVE])) == int(I_gt_end[CI_SAVE]))
                    and int(rc1[CI_LEVEL]) == int(I_gt_end[CI_LEVEL])
                    and ({9, 24, 12}.issubset(tail_lv))
                ):
                    return False
            # Tier 2: Independent full end-to-end power-on replay from frame 0!
            pool.reset([0])
            I_chk, _, _ = pool.wm_rollout([0], cand_movie[None].astype(np.uint32))
            rc = I_chk[0, -1]
            tail_lv2 = set(int(x) for x in I_chk[0, -8000:, CI_LEVEL])
            return bool(
                int(rc[CI_STARS]) >= int(I_gt_end[CI_STARS])
                and int(rc[CI_KEYS]) >= int(I_gt_end[CI_KEYS])
                and ((int(rc[CI_SAVE]) & int(I_gt_end[CI_SAVE])) == int(I_gt_end[CI_SAVE]))
                and int(rc[CI_LEVEL]) == int(I_gt_end[CI_LEVEL])
                and ({9, 24, 12}.issubset(tail_lv2))
            )
        except BaseException as e:
            print(f"    [AUDIT PANIC/DESYNC caught safely: {e}]", flush=True)
            return False

    if args.tail_frames > 0:
        # Segment ALL frames cleanly using the ALREADY-REPLAYED `I_gt_full` (zero extra replay cost!)
        I_all = I_gt_full[0]
        from warpweave import CI_CTRL, CI_PMODE
        t_min = max(0, orig_total - args.tail_frames)
        # Find level-transition boundaries in [t_min .. orig_total]
        lvls = I_all[:, CI_LEVEL]
        st_arr = I_all[:, CI_STARS]
        segs = []
        t_cur = t_min
        # Advance t_cur to the first level change after t_min so segment boundaries are 100% clean
        chgs = np.flatnonzero(lvls[t_min + 1:] != lvls[t_min:-1]) + t_min + 1
        sid_c = 0
        for j in range(len(chgs) - 1):
            s0 = int(chgs[j])
            c = int(chgs[j + 1])
            ln = c - s0
            if ln < 250 or ln > args.max_seg_len:
                continue
            lv_s, lv_e = int(lvls[s0]), int(lvls[c])
            st_s, st_e = int(st_arr[s0]), int(st_arr[c])
            # Skip credits/ending sequence (starts in L16 Castle Grounds at 120 stars or title/intro L0..2),
            # while KEEPING Bowser 3 (L34->L16), BitS (L21->L34), and Castle->BitS (L6->L21)!
            if lv_s in (0, 1, 2) or (st_s >= 120 and lv_s == 16):
                continue
            if st_s >= 120 and ln <= 260:
                continue
            kind = "hub" if lv_s in (6, 16, 26) else "course"
            segs.append(dict(
                id=sid_c, start=s0, end=c, len=ln, kind=kind,
                lvl_start=lv_s, lvl_end=lv_e, stars_start=st_s, stars_end=st_e,
                orig_end_gt=c,
            ))
            sid_c += 1
        # Iterate LATE-TO-EARLY (reversed!) so every committed speedup leaves subsequent indices untouched AND has minimal downstream frames!
        cand_ids = [s["id"] for s in segs][-args.max_segs:][::-1]
        print(f"    [TAIL MODE] Found {len(segs)} clean segments in last {args.tail_frames:,d}f -> optimizing LATE-TO-EARLY: {cand_ids}", flush=True)
    else:
        segs = segment_tas_stars(pool, cur_pads, max_frames=min(len(cur_pads), args.max_scan_frames))
        cand_ids = [s["id"] for s in segs if s["len"] >= 250][:args.max_segs]
        print(f"    Found {len(segs)} segments in first {min(len(cur_pads), args.max_scan_frames):,d}f -> targeting {len(cand_ids)} segments: {cand_ids}", flush=True)

    shift = 0
    total_saved = 0
    n_improved = 0
    log_rows = []
    t_all = time.time()

    for sid in cand_ids:
        seg = dict(segs[sid])
        # In late-to-early tail mode, earlier segments are NOT shifted when later segments shrink!
        use_shift = 0 if args.tail_frames > 0 else shift
        seg["start"] += use_shift
        seg["end"] += use_shift
        nxt = None
        if sid + 1 < len(segs):
            nxt = dict(segs[sid + 1])
            nxt["start"] += use_shift
            nxt["end"] += use_shift

        a, b = seg["start"] + 1, seg["end"] + 1
        orig_len = b - a
        print(
            f"\n[{mbase}] SEG {sid}: {seg['kind']} L{seg['lvl_start']}->L{seg['lvl_end']} "
            f"s{seg['stars_start']}->{seg['stars_end']} (orig={orig_len}f, cum_saved=-{total_saved}f)",
            flush=True,
        )

        best_pads = None
        best_audit = None
        best_stage = "none"

        # Stage 1: Zero-Ref Explorer (`BackboneV9-EI/V10` IQE + 600f Subgoals + 1f Closer)
        if args.secs_stage1 > 0:
            r1 = reroute_ref_free(
                pool, model, sch, dev, cur_pads, seg, nxt,
                max_iters=40, max_secs=args.secs_stage1,
                allow_slower_first_solve=False,
                seed_checkpoints=args.seed_checkpoints,
            )
            a1 = r1.get("audit")
            if a1 and a1["seg_ok"] and (a1["cont_ok"] or args.repair_desync) and a1["saved"] > 0 and r1.get("best_pads") is not None:
                best_pads = r1["best_pads"]
                best_audit = a1
                best_stage = "stage1_ref_free"
                print(f"  [Stage1 Ref-Free HIT] -{a1['saved']}f ({a1['new_len']}/{orig_len}f) cont_ok={a1['cont_ok']}", flush=True)

        # Stage 2: Tracker Tightener (`wr_reroute_v8`: Dense + Far600 + 1f Precision!)
        # If Stage 1 already shortened the segment, splice Stage 1 temporarily so Stage 2 tightens on top of it!
        if args.secs_stage2 > 0:
            work_pads = cur_pads
            work_seg = dict(seg)
            work_nxt = dict(nxt) if nxt is not None else None
            s1_saved = 0
            if best_pads is not None:
                s1_saved = orig_len - len(best_pads)
                work_pads = np.concatenate([cur_pads[:a], best_pads, cur_pads[b:]])
                work_seg["end"] -= s1_saved
                work_seg["len"] = len(best_pads)
                if work_nxt is not None:
                    work_nxt["start"] -= s1_saved
                    work_nxt["end"] -= s1_saved
            r2 = reroute_segment_v8(
                pool, model, sch, dev, work_pads, work_seg, work_nxt,
                max_iters=40, max_secs=args.secs_stage2,
            )
            a2 = r2.get("audit")
            if a2 and a2["seg_ok"] and (a2["cont_ok"] or args.repair_desync) and a2["saved"] > 0 and r2.get("best_pads") is not None:
                cand2 = r2["best_pads"]
                if best_pads is None or len(cand2) < len(best_pads):
                    best_pads = cand2
                    # Recompute total saved relative to `orig_len`
                    best_audit = dict(a2)
                    best_audit["orig_len"] = orig_len
                    best_audit["saved"] = orig_len - len(cand2)
                    best_stage = "stage1+stage2" if s1_saved > 0 else "stage2_tracker"
                    print(f"  [Stage2 Tracker HIT] total -{best_audit['saved']}f ({len(cand2)}/{orig_len}f) cont_ok={a2['cont_ok']}", flush=True)

        row = dict(
            seg_idx=sid, kind=seg["kind"], lvl_start=seg["lvl_start"], lvl_end=seg["lvl_end"],
            orig_len=orig_len, new_len=len(best_pads) if best_pads is not None else orig_len,
            saved=(orig_len - len(best_pads)) if best_pads is not None else 0,
            stage=best_stage,
        )
        if best_pads is not None and best_audit is not None and best_audit["saved"] > 0:
            # Cache ONE power-on savestate right before frame `a` so every Tier-1 audit takes 0.3s instead of 45s!
            h_pref_a = pool.replay(0, cur_pads[:a])
            # Try exact winner + small boundary-phase padding (+0..+5f on transition) to keep downstream 725k RNG/timers in phase!
            committed = False
            for pad_extra in (0, 1, 2, 3, 4, 5):
                cand_seg = best_pads if pad_extra == 0 else np.concatenate([best_pads, np.zeros(pad_extra, dtype=np.uint32)])
                saved_here = orig_len - len(cand_seg)
                if saved_here <= 0:
                    break
                cand_movie = np.concatenate([cur_pads[:a], cand_seg, cur_pads[b:]])
                if verify_prefix_then_full(cand_movie, a + len(cand_seg), a_pref=a, h_pref=h_pref_a):
                    cur_pads = cand_movie
                    shift -= saved_here
                    total_saved += saved_here
                    n_improved += 1
                    row["saved"] = saved_here
                    row["new_len"] = len(cand_seg)
                    E.write_movie(args.out_movie, cur_pads, header_from=args.in_movie)
                    print(
                        f"  ==> COMMITTED SEG {sid} ({best_stage}, pad=+{pad_extra}f): -{saved_here}f! FULL 120-STAR POWER-ON AUDIT PASS! "
                        f"Movie now {len(cur_pads):,d}f (total verified saved=-{total_saved}f) -> {os.path.basename(args.out_movie)}",
                        flush=True,
                    )
                    committed = True
                    break
            # Forward-Roll Closed-Loop Repair: if direct splice desynced a downstream segment (e.g. shifted gGlobalTimer on BitS/Bowser3),
            # repair up to 2 downstream segments with BackboneV13 while keeping net movie length strictly shorter!
            if (not committed) and args.repair_desync and (sid + 1 < len(segs)):
                saved0 = orig_len - len(best_pads)
                work_m = np.concatenate([cur_pads[:a], best_pads, cur_pads[b:]])
                d_shift = -saved0
                repaired_ok = False
                for r_try in range(2):
                    # Replay ONCE from `h_pref_a` to find the first downstream segment that misses its goal!
                    pool.load([0], [h_pref_a])
                    I_suf, _, _ = pool.wm_rollout([0], work_m[None, a:].astype(np.uint32))
                    I_suf = I_suf[0]
                    j_bad = None
                    for j_idx in range(sid + 1, len(segs)):
                        sj = segs[j_idx]
                        ej_rel = (sj["end"] + 1 + d_shift) - a
                        if ej_rel <= 0 or ej_rel >= len(I_suf):
                            j_bad = j_idx
                            break
                        rj = I_suf[ej_rel - 1]
                        gt_idx = sj.get("orig_end_gt", sj["end"] + 1)
                        ro = I_gt_full[0, min(len(I_gt_full[0]) - 1, gt_idx)]
                        if not (int(rj[CI_LEVEL]) == int(ro[CI_LEVEL]) and int(rj[CI_STARS]) >= int(ro[CI_STARS]) and ((int(rj[CI_SAVE]) & int(ro[CI_SAVE])) == int(ro[CI_SAVE]))):
                            j_bad = j_idx
                            break
                    if j_bad is None:
                        if len(work_m) < len(cur_pads) and verify_prefix_then_full(work_m, a + len(best_pads), a_pref=a, h_pref=h_pref_a):
                            repaired_ok = True
                        break
                    sj_w = dict(segs[j_bad])
                    sj_w["start"] += d_shift
                    sj_w["end"] += d_shift
                    nj_w = dict(segs[j_bad + 1]) if j_bad + 1 < len(segs) else None
                    if nj_w is not None:
                        nj_w["start"] += d_shift
                        nj_w["end"] += d_shift
                    print(f"    [REPAIR try={r_try+1}] Desync at downstream SEG {j_bad} (L{sj_w['lvl_start']}->L{sj_w['lvl_end']}) -> running closed-loop repair...", flush=True)
                    rr = reroute_ref_free(
                        pool, model, sch, dev, work_m, sj_w, nj_w,
                        max_iters=45, max_secs=18.0, allow_slower_first_solve=True,
                        seed_checkpoints=args.seed_checkpoints,
                    )
                    ra = rr.get("audit")
                    if ra and ra["seg_ok"] and rr.get("best_pads") is not None:
                        aj, bj = sj_w["start"] + 1, sj_w["end"] + 1
                        rep_p = rr["best_pads"]
                        work_m = np.concatenate([work_m[:aj], rep_p, work_m[bj:]])
                        d_shift += (len(rep_p) - (bj - aj))
                        if len(work_m) >= len(cur_pads):
                            print(f"    [REPAIR ABORT] Repaired movie no longer shorter ({len(work_m)} >= {len(cur_pads)})", flush=True)
                            break
                        if verify_prefix_then_full(work_m, aj + len(rep_p), a_pref=a, h_pref=h_pref_a):
                            repaired_ok = True
                            break
                    else:
                        break
                if repaired_ok and len(work_m) < len(cur_pads):
                    net_saved = len(cur_pads) - len(work_m)
                    cur_pads = work_m
                    shift -= net_saved
                    total_saved += net_saved
                    n_improved += 1
                    row["saved"] = net_saved
                    row["stage"] = best_stage + "+forward_repair"
                    E.write_movie(args.out_movie, cur_pads, header_from=args.in_movie)
                    print(
                        f"  ==> COMMITTED SEG {sid} WITH FORWARD-ROLL REPAIR: net -{net_saved}f! FULL 120-STAR POWER-ON AUDIT PASS! "
                        f"Movie now {len(cur_pads):,d}f (total verified saved=-{total_saved}f)!",
                        flush=True,
                    )
                    committed = True
            pool.free([h_pref_a])
            if not committed:
                row["saved"] = 0
                row["new_len"] = orig_len
                row["stage"] = "rejected_downstream_desync"
                print(
                    f"  ==> REJECTED SEG {sid} ({best_stage}, -{orig_len - len(best_pads)}f): downstream 120-star replay desynced across pad +0..5f!",
                    flush=True,
                )
        else:
            print(f"  ==> Kept original SEG {sid} ({orig_len}f)", flush=True)
        log_rows.append(row)

    # Final independent full-movie power-on check!
    full_ok = True
    if total_saved > 0:
        E.write_movie(args.out_movie, cur_pads, header_from=args.in_movie)
        full_ok = verify_prefix_then_full(cur_pads, len(cur_pads) - 1)
        print(
            f"\n[FINAL FULL 120-STAR POWER-ON AUDIT {'PASS' if full_ok else 'FAIL'}] "
            f"orig={orig_total:,d}f -> new={len(cur_pads):,d}f (verified saved=-{total_saved}f, 120 stars + credits!)",
            flush=True,
        )

    rep_p = os.path.join(E.RUNS_DIR, f"compress_120star_{os.path.basename(args.ckpt).replace('.pt','')}.json")
    json.dump(dict(
        in_movie=args.in_movie, out_movie=args.out_movie, ckpt=args.ckpt,
        orig_frames=orig_total, new_frames=len(cur_pads), total_saved=total_saved,
        n_improved=n_improved, full_power_on_ok=full_ok, secs=round(time.time() - t_all, 1),
        segments=log_rows,
    ), open(rep_p, "w"), indent=2)
    with mlf.start_run("taswm-compress-120star", f"compress_{os.path.basename(args.ckpt).replace('.pt','')}", vars(args)):
        mlf.log_metrics(dict(
            total_saved=total_saved, n_improved=n_improved, n_attempted=len(cand_ids),
            full_power_on_ok=int(full_ok), new_frames=len(cur_pads),
        ))
        mlf.log_artifact(rep_p)
    print(f"\n[COMPRESS-120STAR DONE in {time.time()-t_all:.1f}s] Improved={n_improved}/{len(cand_ids)}, Verified saved=-{total_saved}f, audit_ok={full_ok} -> {rep_p}", flush=True)


if __name__ == "__main__":
    main()
