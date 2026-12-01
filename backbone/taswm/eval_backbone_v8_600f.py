"""Real-SM64 600-Frame Candidate Evaluator for BackboneV8 (ZERO World-Model Drift, ZERO WR Curves!).

Tests whether our 29M 7-head full-RAM `BackboneV8` (seeing 64 live objects + 128 tris + PROGRESS + IQE + Subgoals)
can generate genuinely distinct, high-entropy **600-frame (20-second) long-horizon candidates** directly in the
REAL SM64 emulator (`sm64env.Pool`, 12 threads) — going around walls, climbing fortresses, and reaching distant goals!

Compares 4 600-frame candidate generators (fixed budget: K=24 parallel 592-frame rollouts = 14,208 real frames/task!):
  1. `1_pink_600f`             : Classic 600f goal-biased pink-noise scattershot baseline
  2. `2_v8_direct_600f`        : Pure BackboneV8 Mode 2 (`far_goal` only, ZERO intermediate waypoints!) replanned every 16f
  3. `3_v8_subgoal_600f`       : BackboneV8 Hierarchical (4-component Subgoal Mixture + Mode 1/2 CVAE) for alternate routes!
  4. `4_v8_beam_entropy_600f`  : Real-SM64 600f Max-Entropy Beam (every 96 real frames, expands K=24 from high-entropy + goal-progress states!)

Logs full results to MLflow `taswm-v8-600f` and `runs/v8_600f_report.json`.
"""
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

from sm64bb.model import unsymlog_t

import backbone_v8 as BV8
import env as E
import mlf
from warpweave import (
    CI_ACTION, CI_AREA, CI_CAM, CI_CTRL, CI_LEVEL, CI_PMODE, CI_YAW,
    CF_PX, CF_PY, CF_PZ, CF_FWD,
    rollout_world_closed_cam,
)

ANG2RAD = 2.0 * math.pi / 65536.0
H_TOT = 592     # 37 chunks x 16 frames (~20 full seconds of real SM64!)
CHUNK = 16


def _to_torch_state(s_np: dict, dev: torch.device) -> dict:
    keys = [k for k in BV8.STATE_KEYS + BV8.TEMP_STATE_KEYS if k in s_np]
    return {k: torch.from_numpy(np.ascontiguousarray(s_np[k])).to(dev, non_blocking=True) for k in keys}


def _metrics_from_rollouts(Is: np.ndarray, Fs: np.ndarray, p0: np.ndarray, goal_xyz: np.ndarray,
                           lv0: int, secs: float) -> dict:
    """Compute goal closure, candidate entropy (buckets + pairwise endpoint spread + unique actions), and climb."""
    K, T = Is.shape[0], Is.shape[1]
    pos = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], axis=-1)  # [K, T, 3]
    same_lv = (Is[:, :, CI_LEVEL] == lv0)
    dists = np.where(same_lv, np.linalg.norm(pos - goal_xyz[None, None, :], axis=-1), 1e9)
    init_dist = float(np.linalg.norm(p0 - goal_xyz))
    best_dist = float(dists.min())
    closed_pct = 100.0 * max(0.0, init_dist - best_dist) / max(1.0, init_dist)

    # Unique coarse 3D spatial buckets visited across all K x 592 frames
    buckets = set()
    for k in range(K):
        for t in range(15, T, 16):
            if Is[k, t, CI_LEVEL] == lv0 and Is[k, t, CI_CTRL] == 1:
                g = int((int(Is[k, t, CI_ACTION]) & 0x00000800) == 0)
                buckets.add((g, int(Fs[k, t, CF_PX] // 300), int(Fs[k, t, CF_PY] // 200), int(Fs[k, t, CF_PZ] // 300)))

    # Candidate endpoint entropy: mean pairwise 3D distance among the K final positions + distinct final action IDs!
    end_pos = pos[:, -1, :]  # [K, 3]
    pdist = np.linalg.norm(end_pos[:, None, :] - end_pos[None, :, :], axis=-1)
    iu = np.triu_indices(K, k=1)
    mean_spread = float(pdist[iu].mean()) if len(iu[0]) > 0 else 0.0
    uniq_acts = len(set(int(Is[k, t, CI_ACTION]) & 0x1FF for k in range(K) for t in range(0, T, 32)))
    max_dy = float(np.where(same_lv, Fs[:, :, CF_PY], p0[1]).max() - p0[1])
    max_spd = float(np.abs(Fs[:, :, CF_FWD]).max())

    return dict(
        closed_pct=round(closed_pct, 1),
        best_dist=round(best_dist, 0),
        buckets=len(buckets),
        spread_u=round(mean_spread, 0),
        uniq_acts=uniq_acts,
        dy_gain=round(max_dy, 0),
        max_spd=round(max_spd, 1),
        secs=round(secs, 2),
    )


def eval_pink_600f(pool, h0, I0, F0, goal_xyz: np.ndarray, K: int = 24, seed: int = 42):
    t0 = time.time()
    rng = np.random.default_rng(seed)
    p0 = np.array([F0[CF_PX], F0[CF_PY], F0[CF_PZ]], np.float32)
    dp = goal_xyz - p0
    gy = math.atan2(float(dp[0]), float(dp[2]))
    th = np.zeros((K, H_TOT), np.float32)
    mg = np.ones((K, H_TOT), np.float32)
    btn = np.zeros((K, H_TOT, 3), np.float32)
    for k in range(K):
        ang = gy + (rng.uniform(-0.8, 0.8) if k < K // 2 else rng.uniform(-math.pi, math.pi))
        for t in range(H_TOT):
            ang += rng.normal(0.0, 0.10)
            th[k, t] = ang
        for b in range(3):
            p_p = 0.08 if b == 0 else 0.04
            t = 0
            while t < H_TOT:
                if rng.random() < p_p:
                    dur = int(rng.integers(2, 9))
                    btn[k, t:min(H_TOT, t + dur), b] = 1.0
                    t += dur + int(rng.integers(3, 10))
                else:
                    t += 1
    cam0 = np.full(K, float(I0[CI_CAM]) * ANG2RAD, np.float32)
    _, Is, Fs = rollout_world_closed_cam(pool, [h0] * K, cam0, th, mg, btn, chunk=16)
    return _metrics_from_rollouts(Is, Fs, p0, goal_xyz, int(I0[CI_LEVEL]), time.time() - t0)


@torch.no_grad()
def eval_v8_600f(pool, model: BV8.BackboneV8, sch, dev: torch.device, h0, I0, F0,
                 goal_xyz: np.ndarray, K: int = 24, hierarchical: bool = False,
                 beam_entropy: bool = False, seed: int = 42):
    """Run K=24 parallel 592-frame (20s) closed-loop candidates directly in REAL SM64 using BackboneV8!"""
    t0 = time.time()
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    G, Fc = sch.gi, sch.gf
    p0 = np.array([F0[CF_PX], F0[CF_PY], F0[CF_PZ]], np.float32)
    slots = list(range(K))
    pool.load(slots, [h0] * K)

    n_chunks = H_TOT // CHUNK
    Is_out = np.zeros((K, H_TOT, len(I0)), dtype=I0.dtype)
    Fs_out = np.zeros((K, H_TOT, len(F0)), dtype=F0.dtype)
    goal_t = torch.tensor(goal_xyz, dtype=torch.float32, device=dev)
    zero_wp = torch.zeros(K, 24, dtype=torch.float32, device=dev)
    zero_zg = torch.zeros(K, model.d, dtype=torch.float32, device=dev)
    no_star = torch.full((K,), BV8.NO_STAR_ID, dtype=torch.long, device=dev)

    # Hierarchical subgoal targets [K, 3] refreshed every 128f when `hierarchical=True`
    active_target = goal_t[None, :].expand(K, -1).clone()
    sub_mode_arm = torch.arange(K, device=dev) % BV8.SUB_M  # arm k follows subgoal mixture component k % 4!
    # Keep track of visited coarse positions for Max-Entropy Beam
    visited_pts = [p0.copy()]
    hbuf = BV8.HistoryRingBuffer(K, len(I0), len(F0)) if getattr(model, "use_temporal", False) else None
    if hbuf is not None:
        hbuf.push_step(np.repeat(I0[None, :], K, 0), np.repeat(F0[None, :], K, 0), np.zeros(K, np.int64))

    for ci in range(n_chunks):
        s_np = pool.read(slots)
        if hbuf is not None:
            s_np = hbuf.attach(s_np)
        s_t = _to_torch_state(s_np, dev)
        gi_t, gf_t = s_t["gi"], s_t["gf"]
        pos_a = torch.stack([gf_t[:, Fc["pos_x"]], gf_t[:, Fc["pos_y"]], gf_t[:, Fc["pos_z"]]], -1)
        yaw_a = gi_t[:, G["yaw"]]
        pp = s_t["pad_prev"]
        pbtn = torch.stack([
            ((pp >> 16) & E.A_BTN != 0).float(),
            ((pp >> 16) & E.B_BTN != 0).float(),
            ((pp >> 16) & E.Z_BTN != 0).float(),
        ], dim=-1)

        with torch.autocast("cuda", torch.bfloat16):
            za, ha, _ = model.encode_state(s_t)

            # Hierarchical Subgoal Proposal every 8 chunks (128f): propose 4 distinct intermediate 150f/300f routes!
            if hierarchical and (ci % 8 == 0):
                far_full = BV8.mario_goal_vec(pos_a, yaw_a, goal_t[None, :].expand(K, -1))
                m2 = torch.full((K,), 2, dtype=torch.long, device=dev)
                g_ctx_far = model.build_goal_ctx(m2, zero_wp, far_full, zero_zg, no_star,
                                                 torch.zeros(K, device=dev), torch.ones(K, device=dev), torch.zeros(K, device=dev))
                # Use H_sub=150f (idx 2) for first half, H_sub=300f (idx 3) for second half
                h_idx = torch.where(torch.arange(K, device=dev) < K // 2, 2, 3)
                slg, smu, sls, _ = model.predict_subgoal(za, g_ctx_far, h_idx)
                # First 4 arms take raw distant goal directly; remaining 20 follow distinct mixture modes + sampled spread!
                mu_sel = smu[torch.arange(K, device=dev), sub_mode_arm]
                sd_sel = sls[torch.arange(K, device=dev), sub_mode_arm].exp()
                dp_sub = unsymlog_t(mu_sel + 0.5 * sd_sel * torch.randn_like(mu_sel)) * 1000.0
                cand_t = pos_a + dp_sub
                dist_to_goal = (goal_t[None, :] - pos_a).norm(dim=-1)
                # If already close (<700u) or first 4 arms, aim straight at true goal_xyz!
                use_true = (dist_to_goal < 700.0) | (torch.arange(K, device=dev) < 4)
                active_target = torch.where(use_true[:, None], goal_t[None, :].expand(K, -1), cand_t)

            tgt = active_target if hierarchical else goal_t[None, :].expand(K, -1)
            dist_now = (tgt - pos_a).norm(dim=-1)
            mode_id = torch.where(dist_now > 1200.0, 2, 1)
            far_f = BV8.mario_goal_vec(pos_a, yaw_a, tgt)
            g_ctx = model.build_goal_ctx(mode_id, zero_wp, far_f, zero_zg, no_star,
                                         torch.zeros(K, device=dev), torch.ones(K, device=dev), torch.zeros(K, device=dev))
            th_t, mg_t, btn_t = model.sample_chunks_from_enc(
                za, ha[:, 1], yaw_a, g_ctx, pbtn,
                z_scale=1.35 if not beam_entropy else 1.55,
                temp_btn=0.38, temp_dir=0.38, n_mean_first=2,
            )

        th_np = th_t.float().cpu().numpy()
        mg_np = mg_t.float().cpu().numpy()
        btn_np = btn_t.float().cpu().numpy()
        btn_bits = (
            (btn_np[:, :, 0] > 0.5).astype(np.uint32) * E.A_BTN
            + (btn_np[:, :, 1] > 0.5).astype(np.uint32) * E.B_BTN
            + (btn_np[:, :, 2] > 0.5).astype(np.uint32) * E.Z_BTN
        )
        # Execute 16f in REAL SM64 in two 8f camera-closed sub-steps!
        t_base = ci * CHUNK
        I_cur = s_np["gi"]
        for s0, s1 in ((0, 8), (8, 16)):
            cam_rad = I_cur[:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
            pad_sub = E.world_to_pad(th_np[:, s0:s1], mg_np[:, s0:s1], btn_bits[:, s0:s1], cam_rad)
            I_sub, F_sub, _ = pool.wm_rollout(slots, pad_sub)
            Is_out[:, t_base + s0:t_base + s1] = I_sub
            Fs_out[:, t_base + s0:t_base + s1] = F_sub
            if hbuf is not None:
                hbuf.push_chunk(I_sub, F_sub, pad_sub)
            I_cur = I_sub[:, -1]

        # Real-SM64 Max-Entropy Beam Re-branching every 6 chunks (96f): prune stuck/dead arms & clone diverse frontier leaders!
        if beam_entropy and ci > 0 and (ci % 6 == 5) and (ci < n_chunks - 2):
            cur_pos = np.stack([F_sub[:, -1, CF_PX], F_sub[:, -1, CF_PY], F_sub[:, -1, CF_PZ]], -1)
            alive = (I_cur[:, CI_LEVEL] == I0[CI_LEVEL]) & (I_cur[:, CI_CTRL] == 1)
            d_g = np.where(alive, np.linalg.norm(cur_pos - goal_xyz[None, :], axis=-1), 1e9)
            vis_arr = np.asarray(visited_pts, dtype=np.float32)
            d_vis = np.sqrt(((cur_pos[:, None, :] - vis_arr[None, :, :]) ** 2).sum(-1)).min(axis=1)
            # Pick 8 diverse elite parents (3 closest to goal + 5 farthest-point high-entropy explorers!)
            elites = []
            for idx in np.argsort(d_g):
                if not alive[idx]:
                    continue
                if not elites or min(np.linalg.norm(cur_pos[idx] - cur_pos[j]) for j in elites) > 180.0:
                    elites.append(int(idx))
                if len(elites) >= 3:
                    break
            if not elites:
                elites = [int(np.argmin(d_g))]
            while len(elites) < min(8, int(alive.sum())):
                min_e = np.array([min(np.linalg.norm(cur_pos[i] - cur_pos[j]) for j in elites) for i in range(K)])
                sc = np.where(alive, min_e + 0.6 * d_vis - 0.15 * d_g, -1e9)
                for j in elites:
                    sc[j] = -1e9
                bi = int(np.argmax(sc))
                if sc[bi] < -1e8:
                    break
                elites.append(bi)
            for j in elites:
                visited_pts.append(cur_pos[j].copy())
            # Save elite states and fan out 3 children per elite across the K=24 live slots!
            hs = pool.save(elites)
            src_idx = [elites[k % len(elites)] for k in range(K)]
            if hbuf is not None:
                hbuf.reorder(src_idx)
            new_handles = [hs[k % len(hs)] for k in range(K)]
            pool.load(slots, new_handles)
            pool.free(hs)

    return _metrics_from_rollouts(Is_out, Fs_out, p0, goal_xyz, int(I0[CI_LEVEL]), time.time() - t0)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default=os.path.join(E.CKPT_DIR, "backbone_v8.pt"))
    args = ap.parse_args()
    dev = torch.device("cuda")
    ckpt = args.ckpt
    model, sch, ck = BV8.load_backbone_v8(ckpt, dev)
    print(f"[EvalV8-600f] Loaded {ckpt} (step={ck.get('step')}, d={ck['cfg']['d']}, L={ck['cfg']['layers']})", flush=True)

    pool = E.make_pool(24, threads=12)
    tas = E.read_movie(os.path.join(E.V2, "ref/tas/full-70star-U.m64"))
    pool.reset([0])
    I_all, F_all, _ = pool.wm_rollout([0], tas[None, :25_000].astype(np.uint32))
    I_all, F_all = I_all[0], F_all[0]

    def first_ctrl_in(lv, min_f=0):
        idx = np.nonzero((I_all[:, CI_LEVEL] == lv) & (I_all[:, CI_CTRL] == 1) & (I_all[:, CI_PMODE] == 0) & (np.arange(len(I_all)) >= min_f))[0]
        return int(idx[0])

    tasks = [
        ("CastleLobby->BoBDoor", first_ctrl_in(6, 500), np.array([-3200.0, 205.0, -740.0], np.float32)),
        ("BoB->MountainMid", first_ctrl_in(9, 500), np.array([-400.0, 850.0, 1100.0], np.float32)),
        ("WF->FortressTop", first_ctrl_in(24, 2000), np.array([1500.0, 3200.0, 400.0], np.float32)),
        ("CCM->LowerCabin", first_ctrl_in(5, 5000), np.array([2500.0, -4400.0, 4800.0], np.float32)),
        ("Grounds->CastleDoor", first_ctrl_in(16, 100), np.array([-1328.0, 800.0, -1100.0], np.float32)),
    ]

    methods = [
        "1_pink_600f",
        "2_v8_direct_600f",
        "3_v8_subgoal_600f",
        "4_v8_beam_entropy_600f",
    ]
    results = {m: [] for m in methods}
    print(f"=== REAL-SM64 600-FRAME ({H_TOT}f = 20s) CANDIDATE BENCHMARK (K=24 arms = 14.2k REAL frames/task, ZERO WR curves!) ===", flush=True)

    for tname, f0, gxyz in tasks:
        h0 = pool.replay(0, tas[:f0 + 1])
        I0, F0 = I_all[f0], F_all[f0]
        d0 = float(np.linalg.norm([F0[CF_PX] - gxyz[0], F0[CF_PY] - gxyz[1], F0[CF_PZ] - gxyz[2]]))
        print(f"\nTask: {tname} (L{int(I0[CI_LEVEL])}, start_dist={d0:.0f}u)", flush=True)
        for mname in methods:
            if mname == "1_pink_600f":
                r = eval_pink_600f(pool, h0, I0, F0, gxyz, K=24)
            elif mname == "2_v8_direct_600f":
                r = eval_v8_600f(pool, model, sch, dev, h0, I0, F0, gxyz, K=24, hierarchical=False, beam_entropy=False)
            elif mname == "3_v8_subgoal_600f":
                r = eval_v8_600f(pool, model, sch, dev, h0, I0, F0, gxyz, K=24, hierarchical=True, beam_entropy=False)
            elif mname == "4_v8_beam_entropy_600f":
                r = eval_v8_600f(pool, model, sch, dev, h0, I0, F0, gxyz, K=24, hierarchical=True, beam_entropy=True)
            results[mname].append(dict(task=tname, **r))
            print(
                f"  {mname:24s}: closed={r['closed_pct']:5.1f}% (dist={r['best_dist']:5.0f}u) "
                f"bkt={r['buckets']:3d} spread={r['spread_u']:4.0f}u acts={r['uniq_acts']:2d} "
                f"dy={r['dy_gain']:+5.0f} ({r['secs']}s)",
                flush=True,
            )
        pool.free([h0])

    print("\n=== AGGREGATE ACROSS ALL 5 REAL-SM64 600-FRAME TASKS ===")
    print(f"{'Method':24s} {'Closed%':>8s} {'Buckets':>8s} {'Spread':>8s} {'UniqAct':>8s} {'DyGain':>8s} {'Secs':>6s}")
    summary = {}
    for mname in methods:
        rs = results[mname]
        s = dict(
            mean_closed=round(float(np.mean([x["closed_pct"] for x in rs])), 2),
            mean_buckets=round(float(np.mean([x["buckets"] for x in rs])), 1),
            mean_spread=round(float(np.mean([x["spread_u"] for x in rs])), 0),
            mean_acts=round(float(np.mean([x["uniq_acts"] for x in rs])), 1),
            mean_dy=round(float(np.mean([x["dy_gain"] for x in rs])), 0),
            mean_secs=round(float(np.mean([x["secs"] for x in rs])), 2),
        )
        summary[mname] = s
        print(f"{mname:24s} {s['mean_closed']:7.1f}% {s['mean_buckets']:8.1f} {s['mean_spread']:7.0f}u {s['mean_acts']:8.1f} {s['mean_dy']:+8.0f} {s['mean_secs']:5.2f}s")

    out_p = os.path.join(E.RUNS_DIR, "v8_600f_report.json")
    json.dump(dict(summary=summary, details=results), open(out_p, "w"), indent=2)
    with mlf.start_run("taswm-v8-600f", "v8_real_sm64_600f_candidates", dict(H_TOT=H_TOT, K=24)):
        for mname, s in summary.items():
            mlf.log_metrics({f"{mname}_{k}": v for k, v in s.items()})
        mlf.log_artifact(out_p)
    print(f"\n[EvalV8-600f] DONE -> {out_p}", flush=True)


if __name__ == "__main__":
    main()
