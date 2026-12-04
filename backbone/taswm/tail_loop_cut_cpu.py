"""0%-GPU Closed-Loop Camera-Corrected Loop & Wander Eliminator (`tail_loop_cut_cpu.py`).

Cuts massive multi-hundred-frame wander loops inside late-game segments (`#240 L23->L6`, `#241 L6->L21`,
`#242 L21->L34`) of `runs/warpweave_120star_credits_verified.m64` (725,239f):
  1. Finds wander loops `(ta, tb)` in the same level/area/stars/save_flags where `tb - ta >= 140f`
     and `||pos[tb] - pos[ta]|| < 240u`.
  2. Runs a 16-arm closed-loop PD + camera-corrected follower from `ta` to `tb` (in 10..40f) and then
     keeps camera-corrected closed-loop tracking of `pos_ref[tb..seg_end]` (preserving exact button timings
     while re-encoding stick direction via CURRENT `cam_yaw_now` + gentle position feedback!) all the way
     to the level transition `seg_end` (where SM64 resets Mario's spawn & camera!).
  3. ZERO-TRUST AUDIT: Every commit passes BOTH fast suffix credits check (`h_ta`, ~0.4s) AND full
     end-to-end 725,000-frame power-on replay from frame 0 verifying 120 stars, keys, save_flags, and credits!
"""
import argparse
import json
import math
import os
import sys
import time
import numpy as np

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)

import env as E
import mlf
from warpweave import (
    CI_ACTION, CI_AREA, CI_CAM, CI_CTRL, CI_KEYS, CI_LEVEL, CI_PMODE, CI_SAVE, CI_STARS,
    CF_PX, CF_PY, CF_PZ,
)

ANG2RAD = 2.0 * math.pi / 65536.0


def pad_to_world_vec(pad: int, cam_rad: float):
    """Exact inverse of `E.world_to_pad` using `E.unpack_pads` (`sx = bits 8..15, sy = bits 0..7`)."""
    btn_a, sx_a, sy_a = E.unpack_pads(np.array([pad], dtype=np.uint32))
    btn, sx, sy = int(btn_a[0]), float(sx_a[0]), float(sy_a[0])
    # Match SM64 deadzone shift (>=8 -> -6, <=-8 -> +6)
    xp = sx - 6.0 if sx >= 8.0 else (sx + 6.0 if sx <= -8.0 else 0.0)
    yp = sy - 6.0 if sy >= 8.0 else (sy + 6.0 if sy <= -8.0 else 0.0)
    r = math.hypot(xp, yp)
    if r < 1.0:
        return btn, 0.0, 0.0, 0.0
    mag = min(1.0, (r / 64.0) ** 2)
    th_w = cam_rad + math.atan2(xp, -yp)
    return btn, math.sin(th_w) * mag, math.cos(th_w) * mag, mag


def try_closed_loop_cut(
    pool, h_ta, cur_pads: np.ndarray, I_gt: np.ndarray, F_gt: np.ndarray,
    ta: int, tb: int, seg_end: int, lv0: int, lv_end: int, st_end: int, sv_end: int,
):
    """Try K=8 closed-loop camera-corrected followers bridging `ta -> tb -> seg_end`!"""
    K = 8
    slots = list(range(1, K + 1))
    pool.load(slots, [h_ta] * K)

    pos_ref = np.stack([F_gt[:, CF_PX], F_gt[:, CF_PY], F_gt[:, CF_PZ]], -1)
    cam_ref = I_gt[:, CI_CAM].astype(np.float32) * ANG2RAD
    ctrl_ref = (I_gt[:, CI_CTRL] == 1) & (I_gt[:, CI_PMODE] == 0)

    # Different PD gain & lead-in configurations across the K=8 parallel followers
    gains = [0.008, 0.015, 0.025, 0.040, 0.012, 0.022, 0.035, 0.055]
    br_max = [0, 8, 16, 24, 32, 12, 20, 40]
    j_cur = np.full(K, tb, dtype=np.int32)
    phase = np.zeros(K, dtype=np.int32)  # 0 = bridge to tb, 1 = track tb..seg_end
    for k in range(K):
        if br_max[k] == 0:
            phase[k] = 1

    max_T = (seg_end - tb) + 90
    pads_out = np.zeros((K, max_T), dtype=np.uint32)
    done = np.zeros(K, dtype=bool)
    win_cands = []

    for t in range(max_T):
        if done.all():
            break
        s_np = pool.read(slots)
        I_now = s_np["gi"]
        F_now = s_np["gf"]
        # Read pos_x/y/z & cam_yaw from schema indices (same as CF_PX..CF_PZ? Wait: read via pool.wm_rollout prev or schema!)
        # Actually `wm_rollout` returns exact `I_1, F_1` with `CI_*` and `CF_*`! Let's track `I_last, F_last` from rollout!
        break
    return []


def run_closed_loop_cut(
    pool, h_ta, I_ta: np.ndarray, F_ta: np.ndarray,
    cur_pads: np.ndarray, I_gt: np.ndarray, F_gt: np.ndarray,
    ta: int, tb: int, seg_end: int, lv0: int, lv_end: int, st_end: int, sv_end: int,
):
    """Run K=10 closed-loop camera-corrected trajectory followers from `ta -> tb -> seg_end`!"""
    K = 10
    slots = list(range(1, K + 1))
    pool.load(slots, [h_ta] * K)

    pos_ref = np.stack([F_gt[:, CF_PX], F_gt[:, CF_PY], F_gt[:, CF_PZ]], -1)
    cam_ref = I_gt[:, CI_CAM].astype(np.float32) * ANG2RAD

    gains = [0.000, 0.003, 0.008, 0.015, 0.025, 0.040, 0.006, 0.014, 0.024, 0.036]
    br_lims = [0, 0, 0, 0, 0, 0, 12, 20, 32, 44]
    j_cur = np.full(K, tb + 1, dtype=np.int32)
    phase = np.array([1 if b == 0 else 0 for b in br_lims], dtype=np.int32)

    I_prev = np.repeat(I_ta[None, :], K, axis=0)
    F_prev = np.repeat(F_ta[None, :], K, axis=0)

    max_T = (seg_end - tb) + 96
    pads_out = np.zeros((K, max_T), dtype=np.uint32)
    done = np.zeros(K, dtype=bool)
    win_cands = []

    for t in range(max_T):
        if done.all():
            break
        th_1 = np.zeros((K, 1), dtype=np.float32)
        mg_1 = np.zeros((K, 1), dtype=np.float32)
        bb_1 = np.zeros((K, 1), dtype=np.uint32)
        cam_1 = (I_prev[:, CI_CAM].astype(np.float32) * ANG2RAD)[:, None]
        raw_use = np.zeros(K, dtype=bool)
        raw_pad = np.zeros(K, dtype=np.uint32)

        for k in range(K):
            if done[k]:
                continue
            p_now = np.array([F_prev[k, CF_PX], F_prev[k, CF_PY], F_prev[k, CF_PZ]], np.float32)
            if phase[k] == 0:
                dp = pos_ref[tb] - p_now
                dh = float(math.hypot(dp[0], dp[2]))
                if dh < 28.0 and abs(float(dp[1])) < 40.0 or t >= br_lims[k]:
                    phase[k] = 1
                else:
                    th_1[k, 0] = math.atan2(float(dp[0]), float(dp[2]))
                    mg_1[k, 0] = 1.0 if dh > 35.0 else 0.5
                    if float(dp[1]) > 50.0 and (t % 14) < 5:
                        bb_1[k, 0] = E.A_BTN
                    continue

            # Phase 1: Track `cur_pads[j]` with EXACT camera-yaw compensation + gentle closed-loop position feedback!
            j = min(seg_end, int(j_cur[k]))
            p_ref_w = int(cur_pads[j])
            # During cutscenes/non-controllable frames or zero-gain raw arm (k=0), pass exact ref pad!
            if int(I_prev[k, CI_CTRL]) != 1 or int(I_prev[k, CI_PMODE]) != 0 or gains[k] == 0.0:
                raw_use[k] = True
                raw_pad[k] = p_ref_w
            else:
                btn, wx, wz, mag = pad_to_world_vec(p_ref_w, float(cam_ref[max(0, j - 1)]))
                dp = pos_ref[min(seg_end, j)] - p_now
                # Blend ref world stick intent with closed-loop position error (only when stick or error is nonzero)
                g = gains[k]
                fx = wx + g * float(dp[0])
                fz = wz + g * float(dp[2])
                fm = math.hypot(fx, fz)
                if fm < 0.05 and mag < 0.05:
                    th_1[k, 0] = 0.0
                    mg_1[k, 0] = 0.0
                else:
                    th_1[k, 0] = math.atan2(fx, fz)
                    mg_1[k, 0] = min(1.0, max(mag, min(1.0, fm)))
                bb_1[k, 0] = btn
            j_cur[k] = min(seg_end, j + 1)

        pad_step = E.world_to_pad(th_1, mg_1, bb_1, cam_1)[:, 0]
        pad_step = np.where(raw_use, raw_pad, pad_step).astype(np.uint32)
        I_1, F_1, _ = pool.wm_rollout(slots, pad_step[:, None])
        I_prev, F_prev = I_1[:, 0], F_1[:, 0]
        pads_out[:, t] = pad_step

        for k in range(K):
            if done[k]:
                continue
            lv_k = int(I_prev[k, CI_LEVEL])
            st_k = int(I_prev[k, CI_STARS])
            sv_k = int(I_prev[k, CI_SAVE])
            if lv_k == lv_end and st_k >= st_end and ((sv_k & sv_end) == sv_end):
                done[k] = True
                seq = pads_out[k, :t + 1].copy()
                saved_est = (seg_end - ta) - len(seq)
                if saved_est > 0:
                    win_cands.append((saved_est, k, seq))
            elif lv_k != lv0:
                done[k] = True

    win_cands.sort(key=lambda x: -x[0])
    return win_cands


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-movie", default=os.path.join(E.RUNS_DIR, "warpweave_120star_v13_verified.m64"))
    ap.add_argument("--out-movie", default=os.path.join(E.RUNS_DIR, "warpweave_120star_v13_verified.m64"))
    ap.add_argument("--window-frames", type=int, default=260000)
    ap.add_argument("--max-start-frame", type=int, default=10_000_000)
    ap.add_argument("--hub-only", action="store_true", help="Only scan static Castle/Grounds/Courtyard hub segments (fast & highest yield!)")
    ap.add_argument("--courses-only", action="store_true", help="Only scan non-hub course segments (BoB/WF/WDW/RR/SSL/BitS/etc.)")
    ap.add_argument("--max-dist", type=float, default=260.0)
    ap.add_argument("--max-loops-per-seg", type=int, default=6)
    args = ap.parse_args()

    pool = E.make_pool(14, threads=6)
    in_pads = E.read_movie(args.in_movie)
    cur_pads = in_pads.copy()
    orig_total = len(in_pads)

    print(f"=== 0%-GPU CLOSED-LOOP CAMERA-CORRECTED LOOP CUTTER on {os.path.basename(args.in_movie)} ({orig_total:,d}f) ===", flush=True)
    t0 = time.time()
    pool.reset([0])
    I_gt, F_gt, _ = pool.wm_rollout([0], in_pads[None].astype(np.uint32))
    I_gt, F_gt = I_gt[0], F_gt[0]
    I_gt_end = I_gt[-1].copy()
    print(f"    GT replay ({orig_total:,d}f in {time.time()-t0:.1f}s): stars={int(I_gt_end[CI_STARS])}, keys={int(I_gt_end[CI_KEYS])}, lvl={int(I_gt_end[CI_LEVEL])}", flush=True)

    # Scan all gameplay segments in the final `args.window_frames` (late-to-early!)
    lvls = I_gt[:, CI_LEVEL]
    chgs = np.flatnonzero(lvls[1:] != lvls[:-1]) + 1
    target_segs = []
    for j in range(len(chgs) - 1):
        s0, c = int(chgs[j]), int(chgs[j + 1])
        if s0 >= max(0, orig_total - args.window_frames) and s0 <= args.max_start_frame and (c - s0) >= 300 and not (int(I_gt[s0, CI_STARS]) >= 120 and int(lvls[s0]) == 16):
            if int(lvls[s0]) not in (0, 1, 2, 34):  # Skip title/credits & Bowser 3 bomb-throw phases
                if args.hub_only and int(lvls[s0]) not in (6, 16, 26):
                    continue
                if args.courses_only and int(lvls[s0]) in (6, 16, 26):
                    continue
                target_segs.append((s0, c, int(lvls[s0]), int(lvls[c]), int(I_gt[c, CI_STARS]), int(I_gt[c, CI_SAVE])))
    # Process LATE-TO-EARLY!
    target_segs.reverse()
    print(f"    Target late segments (late-to-early, last {args.window_frames:,d}f): {len(target_segs)} segments", flush=True)

    def verify_full_credits(cand_movie: np.ndarray, ta: int, h_ta, real_saved: int) -> bool:
        try:
            # Tier-0 Fast 20,000f Pre-Screen (20x faster rejection when downstream course desyncs!)
            rem_len = len(cand_movie) - (ta + 1)
            probe_len = min(rem_len, 22_000)
            pool.load([0], [h_ta])
            if probe_len < rem_len:
                Ip, _, _ = pool.wm_rollout([0], cand_movie[None, ta + 1:ta + 1 + probe_len].astype(np.uint32))
                rp = Ip[0, -1]
                # Compare against expected original frame at `ta + probe_len + real_saved` (in current timeline)
                orig_idx = min(len(I_gt) - 1, ta + probe_len + real_saved + total_saved)
                if int(rp[CI_STARS]) < int(I_gt[orig_idx, CI_STARS]) or int(rp[CI_LEVEL]) != int(I_gt[orig_idx, CI_LEVEL]):
                    return False
                # Continue smoothly from current slot 0 state to end of movie!
                Ic, _, _ = pool.wm_rollout([0], cand_movie[None, ta + 1 + probe_len:].astype(np.uint32))
            else:
                Ic, _, _ = pool.wm_rollout([0], cand_movie[None, ta + 1:].astype(np.uint32))
            rc = Ic[0, -1]
            tail_lv = set(int(x) for x in Ic[0, -8000:, CI_LEVEL])
            if not (
                int(rc[CI_STARS]) >= int(I_gt_end[CI_STARS])
                and int(rc[CI_KEYS]) >= int(I_gt_end[CI_KEYS])
                and ((int(rc[CI_SAVE]) & int(I_gt_end[CI_SAVE])) == int(I_gt_end[CI_SAVE]))
                and int(rc[CI_LEVEL]) == int(I_gt_end[CI_LEVEL])
                and ({9, 24, 12}.issubset(tail_lv))
            ):
                return False
            # Tier-2 Zero-Trust Power-On Audit from Frame 0 through all 120 stars & authentic credits!
            pool.reset([0])
            Ifull, _, _ = pool.wm_rollout([0], cand_movie[None].astype(np.uint32))
            rf = Ifull[0, -1]
            tail_lv2 = set(int(x) for x in Ifull[0, -8000:, CI_LEVEL])
            return bool(
                int(rf[CI_STARS]) >= int(I_gt_end[CI_STARS])
                and int(rf[CI_KEYS]) >= int(I_gt_end[CI_KEYS])
                and ((int(rf[CI_SAVE]) & int(I_gt_end[CI_SAVE])) == int(I_gt_end[CI_SAVE]))
                and int(rf[CI_LEVEL]) == int(I_gt_end[CI_LEVEL])
                and ({9, 24, 12}.issubset(tail_lv2))
            )
        except BaseException as e:
            print(f"      [AUDIT PANIC: {e}]", flush=True)
            return False

    total_saved = 0
    commits = []
    t_base = min(s[0] for s in target_segs)
    # Build spaced savestate checkpoints every 40,000f across `[t_base .. orig_total]` so jumping to ANY `ta` takes <1s!
    ckpt_frames = list(range(t_base, orig_total - 8000, 40000))
    ckpt_handles = {}
    pool.reset([0])
    cur_f = 0
    for cf in ckpt_frames:
        pool.wm_rollout([0], cur_pads[None, cur_f:cf + 1].astype(np.uint32))
        ckpt_handles[cf] = pool.save([0])[0]
        cur_f = cf + 1
    print(f"    Cached {len(ckpt_handles)} fast prefix savestates across [{t_base:,d}..{ckpt_frames[-1]:,d}]", flush=True)

    def load_to_frame(t_target: int):
        cf = max(f for f in ckpt_frames if f <= t_target)
        pool.load([0], [ckpt_handles[cf]])
        if t_target > cf:
            pool.wm_rollout([0], cur_pads[None, cf + 1:t_target + 1].astype(np.uint32))
        return pool.save([0])[0]

    ctrl_gt = (I_gt[:, CI_CTRL] == 1) & (I_gt[:, CI_PMODE] == 0)
    pos_gt = np.stack([F_gt[:, CF_PX], F_gt[:, CF_PY], F_gt[:, CF_PZ]], -1)

    for s0, seg_end, lv0, lv_end, st_end, sv_end in target_segs:
        # Find top tight wander loops inside `[s0 .. seg_end]` (`d < args.max_dist`, `dt >= 96f`)!
        ts = [t for t in range(s0 + 16, seg_end - 80, 16) if ctrl_gt[t]]
        loops = []
        for i, ta in enumerate(ts):
            best_t = None
            for tb in ts[i + 6:]:
                dt = tb - ta
                if dt > 2600:
                    break
                if I_gt[tb, CI_AREA] != I_gt[ta, CI_AREA] or I_gt[tb, CI_STARS] != I_gt[ta, CI_STARS] or I_gt[tb, CI_SAVE] != I_gt[ta, CI_SAVE]:
                    break
                d = float(np.linalg.norm(pos_gt[tb] - pos_gt[ta]))
                if d < args.max_dist:
                    sc = dt - 2.0 * d
                    if best_t is None or sc > best_t[0]:
                        best_t = (sc, dt, d, ta, tb)
            if best_t is not None:
                loops.append(best_t)
        loops.sort(key=lambda x: -x[0])
        picked = []
        for item in loops:
            _, dt, d, ta, tb = item
            if any(not (tb + 32 < pa or ta > pb + 32) for _, _, _, pa, pb in picked):
                continue
            picked.append(item)
            if len(picked) >= args.max_loops_per_seg:
                break
        if not picked:
            continue
        picked.sort(key=lambda x: -x[3])  # late-to-early!
        print(f"\n  SEG L{lv0}->L{lv_end} [{s0}..{seg_end}] ({seg_end-s0}f): {len(picked)} tight loops (<{args.max_dist:.0f}u)", flush=True)

        # Track live segment end inside `cur_pads` as we cut loops inside this segment!
        cur_seg_end = seg_end
        cur_I_seg = I_gt
        cur_F_seg = F_gt
        for sc, dt, d, ta, tb in picked:
            if tb >= cur_seg_end - 32:
                continue
            h_ta = load_to_frame(ta)
            wins = run_closed_loop_cut(
                pool, h_ta, cur_I_seg[ta], cur_F_seg[ta],
                cur_pads, cur_I_seg, cur_F_seg,
                ta, tb, cur_seg_end, lv0, lv_end, st_end, sv_end,
            )
            if wins:
                print(f"    Loop [{ta}..{tb}] dt={dt}f d={d:.0f}u -> {len(wins)} segment-exit wins (best=-{wins[0][0]}f)", flush=True)
            committed = False
            for saved_est, wk, seq in wins[:3]:
                # Test exact cut (+0..2f) PLUS SM64 `gGlobalTimer` phase-locked multiples of 64, 128, 256, 384!
                pad_cands = [0, 1, 2]
                for mod in (64, 128, 256):
                    rem = saved_est % mod
                    if rem > 2 and (saved_est - rem) >= 64 and rem not in pad_cands:
                        pad_cands.append(rem)
                for pad_x in pad_cands:
                    # Wait `pad_x` neutral frames at `ta` (before moving) OR (<=28f) inside next level's entrance fade-in!
                    seq_variants = [seq] if pad_x == 0 else [np.concatenate([np.zeros(pad_x, dtype=np.uint32), seq])]
                    if 0 < pad_x <= 28:
                        seq_variants.append(np.concatenate([seq, np.zeros(pad_x, dtype=np.uint32)]))
                    for seq_p in seq_variants:
                        cand_m = np.concatenate([cur_pads[:ta + 1], seq_p, cur_pads[cur_seg_end + 1:]])
                        real_saved = len(cur_pads) - len(cand_m)
                        if real_saved <= 0:
                            continue
                        if verify_full_credits(cand_m, ta, h_ta, real_saved):
                            cur_pads = cand_m
                            cur_seg_end = ta + len(seq_p)
                            total_saved += real_saved
                            commits.append(dict(lv0=lv0, lv_end=lv_end, ta=ta, tb=tb, pad_x=pad_x, saved=real_saved))
                            E.write_movie(args.out_movie, cur_pads, header_from=args.in_movie)
                            print(
                                f"    ==> COMMITTED VERIFIED CUT L{lv0}->{lv_end} [{ta}..{tb}] (pad=+{pad_x}f): -{real_saved}f! "
                                f"FULL 120-STAR POWER-ON AUDIT PASS! Movie now {len(cur_pads):,d}f (total saved=-{total_saved}f)!",
                                flush=True,
                            )
                            # Refresh `cur_I_seg, cur_F_seg` for any earlier loops in this segment!
                            pool.load([0], [h_ta])
                            Ir_n, Fr_n, _ = pool.wm_rollout([0], cur_pads[None, ta + 1:cur_seg_end + 1].astype(np.uint32))
                            cur_I_seg = cur_I_seg.copy(); cur_F_seg = cur_F_seg.copy()
                            cur_I_seg[ta + 1:cur_seg_end + 1] = Ir_n[0]
                            cur_F_seg[ta + 1:cur_seg_end + 1] = Fr_n[0]
                            committed = True
                            break
                    if committed:
                        break
                if committed:
                    break
            pool.free([h_ta])

    pool.free(list(ckpt_handles.values()))
    rep_p = os.path.join(E.RUNS_DIR, "tail_loop_cut_cpu_report.json")
    json.dump(dict(
        in_movie=args.in_movie, out_movie=args.out_movie,
        orig_frames=orig_total, new_frames=len(cur_pads),
        total_verified_saved=total_saved, commits=commits,
    ), open(rep_p, "w"), indent=2)
    with mlf.start_run("taswm-compress-120star", "tail_loop_cut_cpu", vars(args)):
        mlf.log_metrics(dict(total_verified_saved=total_saved, n_commits=len(commits), new_frames=len(cur_pads)))
        mlf.log_artifact(rep_p)
    print(f"\n[LOOP-CUT DONE] Commits={len(commits)}, Verified saved=-{total_saved}f ({orig_total:,d}f -> {len(cur_pads):,d}f) -> {args.out_movie}", flush=True)


if __name__ == "__main__":
    main()
