"""Local-Window Loop & Wander Shortcut Stitcher (`tail_shortcut_v13.py`) for 120-Star Autonomous Movies.

Targets the late-game segments (`#240 120th Star 14,023f`, `#241 Castle->BitS 2,355f`, `#242 BitS 9,310f`,
`#243 Bowser 3 2,099f`) of `runs/warpweave_120star_credits_verified.m64` (725,239f):
  1. Scans controllable frames for high-waste windows `(t_a, t_b)` where Mario takes `t_b - t_a >= 140f`
     to cover a small/medium 3D distance (`< 1,600u`, especially wander loops `< 280u`!).
  2. Bridges `t_a -> t_b` directly using `BackboneV13-WholeLevelGeo` (Direct + 1f-Precision Soft-Funnel) in
     far fewer frames (`<= (t_b - t_a) - 30`), converging tightly onto `pos[t_b], vel[t_b]` before splicing
     the remaining suffix `cur_pads[t_b:]`!
  3. ZERO-TRUST AUDIT: Every commit passes BOTH:
     - Fast cached-prefix suffix replay (`h_pref`, ~0.4s) verifying 120 stars, keys, save_flags, AND
       the authentic ending credits sequence (`{9, 24, 12}` -> `L16`), AND
     - Full 725,000-frame end-to-end power-on replay from frame 0 to 120 stars + credits!
"""
import argparse
import json
import math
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
from warpweave import (
    CI_ACTION, CI_AREA, CI_CAM, CI_CTRL, CI_KEYS, CI_LEVEL, CI_PMODE, CI_SAVE, CI_STARS,
    CF_PX, CF_PY, CF_PZ, CF_VX, CF_VY, CF_VZ,
)

ANG2RAD = 2.0 * math.pi / 65536.0


def find_waste_windows(I: np.ndarray, F: np.ndarray, t_start: int, t_end: int, top_k: int = 24):
    """Find top-K highest-waste `(t_a, t_b)` shortcut candidates inside `[t_start, t_end]`."""
    ctrl = (I[:, CI_CTRL] == 1) & (I[:, CI_PMODE] == 0)
    lv = I[:, CI_LEVEL]
    ar = I[:, CI_AREA]
    st = I[:, CI_STARS]
    sv = I[:, CI_SAVE]
    pos = np.stack([F[:, CF_PX], F[:, CF_PY], F[:, CF_PZ]], -1)

    cands = []
    # Sample candidate anchor frames every 16f
    ts = [t for t in range(t_start, t_end - 120, 16) if ctrl[t]]
    for i, ta in enumerate(ts):
        best_for_ta = None
        for tb in ts[i + 7:]:
            dt = tb - ta
            if dt > 1600:
                break
            # Must stay in exact same level/area and NOT skip any star/save_flag gain!
            if lv[tb] != lv[ta] or ar[tb] != ar[ta] or st[tb] != st[ta] or sv[tb] != sv[ta]:
                break
            if (lv[ta:tb + 1] != lv[ta]).any():
                break
            d = float(np.linalg.norm(pos[tb] - pos[ta]))
            # Expected direct travel frames (~d / 28u/f + 24f margin)
            est_f = int(d / 26.0) + 28
            gain = dt - est_f
            if d < 1500.0 and gain >= 90:
                score = gain - 0.15 * d + (300.0 if d < 260.0 else 0.0)
                if best_for_ta is None or score > best_for_ta[0]:
                    best_for_ta = (score, gain, d, ta, tb)
        if best_for_ta is not None:
            cands.append(best_for_ta)

    # Sort descending by score and greedily pick non-overlapping windows (late-to-early friendly!)
    cands.sort(key=lambda x: -x[0])
    picked = []
    for item in cands:
        _, gain, d, ta, tb = item
        if any(not (tb + 32 < pa or ta > pb + 32) for _, _, _, pa, pb in picked):
            continue
        picked.append(item)
        if len(picked) >= top_k:
            break
    # Process LATE-TO-EARLY so earlier indices never shift!
    picked.sort(key=lambda x: -x[3])
    return picked


def bridge_window_v13(
    pool, model: BV8.BackboneV8, sch, dev: torch.device,
    h_ta, pos_ref: np.ndarray, vel_ref: np.ndarray, act_ref: np.ndarray,
    ta: int, tb: int, lv0: int, K: int = 24, max_H: int = 200,
):
    """Bridge `ta -> tb` (or any frame `j in [tb - 24 .. tb + 48]`) using `BackboneV13-WholeLevelGeo` 1f precision!"""
    G, Fc = sch.gi, sch.gf
    slots = list(range(1, K + 1))  # Reserve slot 0 for suffix verification!
    pool.load(slots, [h_ta] * K)
    goal_xyz = pos_ref[tb].copy()
    goal_t = torch.tensor(goal_xyz, dtype=torch.float32, device=dev)[None, :].expand(K, -1)
    zero_wp = torch.zeros(K, 24, dtype=torch.float32, device=dev)
    zero_zg = torch.zeros(K, model.d, dtype=torch.float32, device=dev)
    no_star = torch.full((K,), BV8.NO_STAR_ID, dtype=torch.long, device=dev)

    # Target landing band around `tb`: `[tb - 16 .. min(len-1, tb + 48)]`
    j_lo = max(ta + 80, tb - 16)
    j_hi = min(len(pos_ref) - 1, tb + 48)
    tgt_pos = pos_ref[j_lo:j_hi + 1]
    tgt_vel = vel_ref[j_lo:j_hi + 1]
    tgt_act = act_ref[j_lo:j_hi + 1]

    pads_all = np.zeros((K, max_H), dtype=np.uint32)
    h_gi_r = h_gf_r = h_pad_r = None
    best_hits = []  # list of (dist_v, saved_f, bridge_pads, j_land)
    rng = np.random.default_rng(ta)
    ang_j = rng.uniform(-0.30, 0.30, size=K).astype(np.float32)

    for t in range(max_H):
        s_np = pool.read(slots)
        s_t = {k: torch.from_numpy(np.ascontiguousarray(s_np[k])).to(dev, non_blocking=True) for k in BV8.STATE_KEYS}
        if model.use_temporal:
            if h_gi_r is None:
                h_gi_r = s_t["gi"][:, None, :].expand(K, BV8.N_HIST, -1).clone()
                h_gf_r = s_t["gf"][:, None, :].expand(K, BV8.N_HIST, -1).clone()
                h_pad_r = s_t["pad_prev"][:, None].expand(K, BV8.N_HIST).clone()
            else:
                h_gi_r = torch.cat([h_gi_r[:, 1:], s_t["gi"][:, None, :]], dim=1)
                h_gf_r = torch.cat([h_gf_r[:, 1:], s_t["gf"][:, None, :]], dim=1)
                h_pad_r = torch.cat([h_pad_r[:, 1:], s_t["pad_prev"][:, None]], dim=1)
            s_t["hist_gi"], s_t["hist_gf"], s_t["hist_pad"] = h_gi_r, h_gf_r, h_pad_r
            s_t["hist_m"] = torch.ones((K, BV8.N_HIST), dtype=torch.bool, device=dev)

        pos_a = torch.stack([s_t["gf"][:, Fc["pos_x"]], s_t["gf"][:, Fc["pos_y"]], s_t["gf"][:, Fc["pos_z"]]], -1)
        yaw_a = s_t["gi"][:, G["yaw"]]
        pp = s_t["pad_prev"]
        pbtn = torch.stack([((pp >> 16) & E.A_BTN != 0).float(), ((pp >> 16) & E.B_BTN != 0).float(), ((pp >> 16) & E.Z_BTN != 0).float()], -1)
        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            za, ha, _ = model.encode_state(s_t)
            far_f = BV8.mario_goal_vec(pos_a, yaw_a, goal_t)
            g_ctx = model.build_goal_ctx(
                torch.ones(K, dtype=torch.long, device=dev), zero_wp, far_f, zero_zg, no_star,
                torch.zeros(K, device=dev), torch.ones(K, device=dev), torch.zeros(K, device=dev),
            )
            th1, mg1, btn1 = model.sample_step1f_from_enc(za, ha[:, 1], yaw_a, g_ctx, pbtn, temp_btn=0.45, temp_dir=0.40, n_greedy=4)
        th_n, mg_n, btn_n = th1.float().cpu().numpy(), mg1.float().cpu().numpy(), btn1.float().cpu().numpy()
        bb_n = (btn_n[:, 0] > 0.5).astype(np.uint32) * E.A_BTN + (btn_n[:, 1] > 0.5).astype(np.uint32) * E.B_BTN + (btn_n[:, 2] > 0.5).astype(np.uint32) * E.Z_BTN

        # Make last 6 arms pure closed-loop heading pursuit (great for short flat loops <250u!)
        gf_r = s_np["gf"][K - 6:]
        dx = goal_xyz[0] - gf_r[:, Fc["pos_x"]]
        dy = goal_xyz[1] - gf_r[:, Fc["pos_y"]]
        dz = goal_xyz[2] - gf_r[:, Fc["pos_z"]]
        th_n[K - 6:] = np.arctan2(dx, dz).astype(np.float32) + ang_j[K - 6:]
        mg_n[K - 6:] = np.where(np.hypot(dx, dz) > 40.0, 1.0, 0.35)
        bb_n[K - 6:] = np.where((dy > 40.0) & ((t % 16) < 6), E.A_BTN, 0).astype(np.uint32)

        cam_rad = s_np["gi"][:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
        pad_1f = E.world_to_pad(th_n[:, None], mg_n[:, None], bb_n[:, None], cam_rad)
        I_1, F_1, _ = pool.wm_rollout(slots, pad_1f)
        pads_all[:, t] = pad_1f[:, 0]

        for k in range(K):
            if int(I_1[k, 0, CI_LEVEL]) != lv0:
                continue
            p_k = np.array([F_1[k, 0, CF_PX], F_1[k, 0, CF_PY], F_1[k, 0, CF_PZ]], np.float32)
            v_k = np.array([F_1[k, 0, CF_VX], F_1[k, 0, CF_VY], F_1[k, 0, CF_VZ]], np.float32)
            ds = np.linalg.norm(tgt_pos - p_k[None, :], axis=-1)
            j_rel = int(np.argmin(ds))
            d_m = float(ds[j_rel])
            if d_m < 45.0:
                j_abs = j_lo + j_rel
                saved_f = (j_abs - ta) - (t + 1)
                dv_m = float(np.linalg.norm(tgt_vel[j_rel] - v_k))
                air_ok = ((int(I_1[k, 0, CI_ACTION]) & 0x00000800) == (int(tgt_act[j_rel]) & 0x00000800))
                if saved_f >= 20 and dv_m < 26.0 and air_ok:
                    best_hits.append((d_m + 0.8 * dv_m, saved_f, pads_all[k, :t + 1].copy(), j_abs))

    # Return up to 6 cleanest tightest-matching bridge candidates!
    best_hits.sort(key=lambda x: x[0])
    out = []
    seen = set()
    for score, sf, bp, ja in best_hits:
        key = (len(bp) // 2, ja // 2)
        if key in seen:
            continue
        seen.add(key)
        out.append((score, sf, bp, ja))
        if len(out) >= 6:
            break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default=os.path.join(E.CKPT_DIR, "backbone_v13_wholegeo.pt"))
    ap.add_argument("--in-movie", default=os.path.join(E.RUNS_DIR, "warpweave_120star_credits_verified.m64"))
    ap.add_argument("--out-movie", default=os.path.join(E.RUNS_DIR, "warpweave_120star_v13_verified.m64"))
    ap.add_argument("--tail-frames", type=int, default=42000)
    ap.add_argument("--top-k", type=int, default=20)
    args = ap.parse_args()

    dev = torch.device("cuda")
    model, sch, _ = BV8.load_backbone_v8(args.ckpt, dev)
    pool = E.make_pool(28, threads=14)
    in_pads = E.read_movie(args.in_movie)
    cur_pads = in_pads.copy()
    orig_total = len(in_pads)
    mbase = os.path.basename(args.in_movie)

    print(f"=== TAIL LOOP/WANDER SHORTCUT STITCHER on {mbase} ({orig_total:,d}f) ===", flush=True)
    t0 = time.time()
    pool.reset([0])
    I_gt, F_gt, _ = pool.wm_rollout([0], in_pads[None].astype(np.uint32))
    I_gt, F_gt = I_gt[0], F_gt[0]
    I_gt_end = I_gt[-1].copy()
    print(f"    Ground-truth replay ({orig_total:,d}f in {time.time()-t0:.1f}s): stars={int(I_gt_end[CI_STARS])}, keys={int(I_gt_end[CI_KEYS])}, lvl={int(I_gt_end[CI_LEVEL])}", flush=True)

    t_start = max(0, orig_total - args.tail_frames)
    t_end = orig_total - 8650  # Stop right before ending cutscene & credits (`716,605..725,238`)!
    windows = find_waste_windows(I_gt, F_gt, t_start, t_end, top_k=args.top_k)
    print(f"    Found {len(windows)} high-waste windows in [{t_start:,d}..{t_end:,d}] (processing LATE-TO-EARLY!):", flush=True)
    for sc, gn, d, ta, tb in windows:
        print(f"      [{ta:6d}..{tb:6d}] dt={tb-ta:4d}f d={d:6.1f}u est_gain=-{gn:4d}f L{int(I_gt[ta,CI_LEVEL]):2d}", flush=True)

    pos_gt = np.stack([F_gt[:, CF_PX], F_gt[:, CF_PY], F_gt[:, CF_PZ]], -1)
    vel_gt = np.stack([F_gt[:, CF_VX], F_gt[:, CF_VY], F_gt[:, CF_VZ]], -1)
    act_gt = I_gt[:, CI_ACTION].copy()

    def verify_suffix_then_full(cand_movie: np.ndarray, ta: int, h_ta) -> bool:
        try:
            pool.load([0], [h_ta])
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
            # Tier 2: Full power-on replay from frame 0!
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
            print(f"      [AUDIT PANIC caught: {e}]", flush=True)
            return False

    total_saved = 0
    commits = []
    min_committed_ta = orig_total
    # Cache savestate at `t_start` so reaching any `ta >= t_start` takes <1s instead of 38s!
    h_base = pool.replay(0, cur_pads[:t_start + 1])

    for wi, (sc, gn, d, ta, tb) in enumerate(windows):
        if tb >= min_committed_ta - 16:
            continue
        # Advance from `h_base` (`t_start`) to `ta` (since we iterate LATE-TO-EARLY, `cur_pads[:ta+1]` is UNCHANGED!)
        pool.load([0], [h_base])
        if ta > t_start:
            pool.wm_rollout([0], cur_pads[None, t_start + 1:ta + 1].astype(np.uint32))
        h_ta = pool.save([0])[0]
        lv0 = int(I_gt[ta, CI_LEVEL])
        max_H = min(220, max(48, (tb - ta) - 24))
        cands = bridge_window_v13(pool, model, sch, dev, h_ta, pos_gt[:min_committed_ta], vel_gt[:min_committed_ta], act_gt[:min_committed_ta], ta, tb, lv0, K=24, max_H=max_H)
        print(f"  [{wi+1:2d}/{len(windows)}] L{lv0:2d} [{ta}..{tb}] dt={tb-ta}f d={d:.0f}u -> {len(cands)} tight bridge cands", flush=True)

        # Also test direct 0-frame skip if Mario returned within 35u of exact same state!
        if d < 35.0:
            cands.insert(0, (d, tb - ta, np.zeros(0, dtype=np.uint32), tb))

        committed = False
        for score, sf, bp, ja in cands:
            if ja >= min_committed_ta:
                continue
            cand_m = np.concatenate([cur_pads[:ta + 1], bp, cur_pads[ja + 1:]])
            real_saved = len(cur_pads) - len(cand_m)
            if real_saved <= 0:
                continue
            if verify_suffix_then_full(cand_m, ta, h_ta):
                cur_pads = cand_m
                total_saved += real_saved
                min_committed_ta = ta
                commits.append(dict(ta=ta, tb=tb, ja=ja, lv=lv0, bridge_len=len(bp), saved=real_saved))
                E.write_movie(args.out_movie, cur_pads, header_from=args.in_movie)
                print(
                    f"    ==> COMMITTED SHORTCUT L{lv0} [{ta}..{ja}] (br={len(bp)}f): -{real_saved}f! "
                    f"FULL 120-STAR POWER-ON AUDIT PASS! Movie now {len(cur_pads):,d}f (total saved=-{total_saved}f)!",
                    flush=True,
                )
                committed = True
                break
        pool.free([h_ta])

    pool.free([h_base])
    rep_p = os.path.join(E.RUNS_DIR, "tail_shortcut_v13_report.json")
    json.dump(dict(
        in_movie=args.in_movie, out_movie=args.out_movie, ckpt=args.ckpt,
        orig_frames=orig_total, new_frames=len(cur_pads), total_verified_saved=total_saved,
        commits=commits,
    ), open(rep_p, "w"), indent=2)
    with mlf.start_run("taswm-compress-120star", "tail_shortcut_v13", vars(args)):
        mlf.log_metrics(dict(total_verified_saved=total_saved, n_commits=len(commits), new_frames=len(cur_pads)))
        mlf.log_artifact(rep_p)
    print(f"\n[TAIL-SHORTCUT DONE] Commits={len(commits)}, Verified saved=-{total_saved}f ({orig_total:,d}f -> {len(cur_pads):,d}f) -> {args.out_movie}", flush=True)


if __name__ == "__main__":
    main()
