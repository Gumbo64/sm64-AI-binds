"""Reference-Free Sampler Benchmark: Pink/Random Scattershot vs ComboProposer v2 vs WRChunkCVAE vs WRChunkCVAE+HyperMarioWM!

Tests the exact question: "Do these models work well as reference-free directional samplers for RRT/scattershot?"
NO WR trajectory backbone is used anywhere — each task gives ONLY:
  - A starting savestate `h0`
  - A single 3D goal point `goal_xyz` (exactly like an Objective RRT direction!)
  - Fixed simulator budget: `25` iterations x `24` arms x `48` frames = `28,800` frames per task
  - Pure coarse spatial frontier (`300u` XZ, `200u` Y, `is_grounded`, `level`, `area`)

Measures & logs to MLflow `taswm-sampler-bench`:
  - Unique coarse buckets discovered (exploration breadth)
  - Best 3D distance to `goal_xyz` & % distance closed (goal-directed speed)
  - Peak vertical height gained & peak speed
  - Wall-clock seconds per 28.8k frames
"""
import json
import math
import os
import time
import numpy as np
import torch

import env as E
import explore_goal_cvae as EGC
import hyper_wm as HWM
import mlf
import wr_chunk_cvae as WRC
from warpweave import (
    CI_ACTION, CI_AREA, CI_CAM, CI_CTRL, CI_LEVEL, CI_PMODE, CI_YAW,
    CF_PX, CF_PY, CF_PZ, CF_FWD,
    rollout_world_closed_cam,
)
from warpweave_v3 import WarpWeaveV3


def make_straight_wps(pos_k: np.ndarray, goal_xyz: np.ndarray, step_dists=(160.0, 420.0, 780.0, 1300.0)):
    """Reference-free 4-waypoint lookahead purely from current pos -> single `goal_xyz` (NO WR curve!)."""
    # pos_k: [K, 3], goal_xyz: [3] -> wps: [K, 4, 3]
    dp = goal_xyz[None, :] - pos_k  # [K, 3]
    dist = np.linalg.norm(dp, axis=-1, keepdims=True).clip(1e-3, None)  # [K, 1]
    u = dp / dist  # [K, 3]
    K = len(pos_k)
    wps = np.zeros((K, 4, 3), dtype=np.float32)
    for i, sd in enumerate(step_dists):
        step = np.minimum(dist, sd)
        wps[:, i, :] = pos_k + u * step
    return wps


def rollout_pink_noise(ww: WarpWeaveV3, node: dict, goal_xyz: np.ndarray, K: int = 24, H: int = 48):
    """Classic scattershot baseline: goal-biased pink-noise stick + random A/B/Z bursts."""
    pos0 = np.array([node["F_row"][CF_PX], node["F_row"][CF_PY], node["F_row"][CF_PZ]], np.float32)
    dp = goal_xyz - pos0
    gy = math.atan2(float(dp[0]), float(dp[2]))
    th = np.zeros((K, H), np.float32)
    mg = np.ones((K, H), np.float32)
    btn = np.zeros((K, H, 3), np.float32)
    for k in range(K):
        # Smooth AR(1) angular wander around goal_yaw (half biased toward goal, half fully exploratory)
        ang = gy + (ww.rng.uniform(-0.8, 0.8) if k < K // 2 else ww.rng.uniform(-math.pi, math.pi))
        for t in range(H):
            ang += ww.rng.normal(0.0, 0.14)
            th[k, t] = ang
        # Random A/B/Z button bursts (duration 2..8 frames)
        for b in range(3):
            p_press = 0.08 if b == 0 else 0.04
            t = 0
            while t < H:
                if ww.rng.random() < p_press:
                    dur = int(ww.rng.integers(2, 9))
                    btn[k, t:min(H, t + dur), b] = 1.0
                    t += dur + int(ww.rng.integers(3, 10))
                else:
                    t += 1
    cam0 = np.full(K, float(node["I_row"][CI_CAM]) * HWM.ANG2RAD, np.float32)
    return rollout_world_closed_cam(ww.pool, [node["handle"]] * K, cam0, th, mg, btn, chunk=6)


def rollout_combo_wm(ww: WarpWeaveV3, node: dict, goal_xyz: np.ndarray, K: int = 24, H: int = 48):
    """ComboProposer v2 + HyperMarioWM screening (existing WarpWeave sampler)."""
    p_prev = int(node["pads"][-1]) if len(node["pads"]) else 0
    pbtn_np = np.array([
        float((p_prev >> 16) & E.A_BTN != 0),
        float((p_prev >> 16) & E.B_BTN != 0),
        float((p_prev >> 16) & E.Z_BTN != 0),
    ], dtype=np.float32)
    th_c, mg_c, btn_c = ww._generate_and_screen(
        node["I_row"], node["F_row"], pbtn_np, goal_xyz, H=H, n_cp=96, n_tech=140, do_bptt=False,
    )
    th_c, mg_c, btn_c = th_c[:K], mg_c[:K], btn_c[:K]
    k_act = len(th_c)
    cam0 = np.full(k_act, float(node["I_row"][CI_CAM]) * HWM.ANG2RAD, np.float32)
    return rollout_world_closed_cam(ww.pool, [node["handle"]] * k_act, cam0, th_c, mg_c, btn_c, chunk=6)


def rollout_cvae_ref_free(ww: WarpWeaveV3, cvae: WRC.WRChunkCVAE, node: dict, goal_xyz: np.ndarray,
                          K: int = 24, n_chunks: int = 4, exec_steps: int = 12, use_wm_screen: bool = False):
    """Pure Reference-Free WRChunkCVAE sampler: feeds ONLY 4 interpolated waypoints toward `goal_xyz`!
    If `use_wm_screen=True`, generates 128 latent skill chunks on GPU, screens all 128 in 2ms with HyperMarioWM-M-BLJ,
    and executes the top-K diverse survivors in sm64env!"""
    dev = ww.dev
    H_tot = n_chunks * exec_steps
    slots = list(range(K))
    ww.pool.load(slots, [node["handle"]] * K)

    I_cur = np.repeat(node["I_row"][None, :], K, axis=0)
    F_cur = np.repeat(node["F_row"][None, :], K, axis=0)
    p_prev = int(node["pads"][-1]) if len(node["pads"]) else 0
    pbtn_np = np.tile(np.array([
        float((p_prev >> 16) & E.A_BTN != 0),
        float((p_prev >> 16) & E.B_BTN != 0),
        float((p_prev >> 16) & E.Z_BTN != 0),
    ], dtype=np.float32), (K, 1))
    goal_t = torch.tensor(goal_xyz, dtype=torch.float32, device=dev)

    pads_out = np.zeros((K, H_tot), dtype=np.uint32)
    Is_out = np.zeros((K, H_tot, I_cur.shape[1]), dtype=I_cur.dtype)
    Fs_out = np.zeros((K, H_tot, F_cur.shape[1]), dtype=F_cur.dtype)

    for ci in range(n_chunks):
        pos_k = np.stack([F_cur[:, CF_PX], F_cur[:, CF_PY], F_cur[:, CF_PZ]], axis=-1)
        # Add subtle lateral/vertical directional jitter on half the arms for obstacle avoidance (pure RRT direction noise!)
        if ci == 0 and use_wm_screen:
            # Generate P=128 latent chunks from node state -> screen in HyperMarioWM -> pick top K diverse!
            P = 128
            s0, act0, pact0, ast0, zone0 = HWM.state_from_pool_rows(I_cur[:1], F_cur[:1], ww.vocab_lut, dev)
            wps0 = make_straight_wps(pos_k[:1], goal_xyz)  # [1, 4, 3]
            wps_p = torch.from_numpy(np.repeat(wps0, P, axis=0)).to(dev)
            # Slight angular spread on second half of P so WM screening can route around walls/pillars!
            ang_j = torch.randn(P // 2, 1, device=dev) * 0.45
            dp_w = wps_p[P // 2:] - s0[:, :3][:, None, :]
            ca, sa = torch.cos(ang_j), torch.sin(ang_j)
            rx = dp_w[..., 0] * ca + dp_w[..., 2] * sa
            rz = -dp_w[..., 0] * sa + dp_w[..., 2] * ca
            wps_p[P // 2:, :, 0] = s0[:, 0:1] + rx
            wps_p[P // 2:, :, 2] = s0[:, 2:3] + rz
            pbtn_p = torch.from_numpy(np.repeat(pbtn_np[:1], P, axis=0)).to(dev)

            with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
                th_p, mg_p, btn_p = cvae.sample_chunks(
                    ww.wm, ww.geo, s0.expand(P, -1), act0.expand(P), pact0.expand(P), ast0.expand(P),
                    zone0.expand(P), wps_p, pbtn_p, z_scale=1.2, temp_btn=0.35, temp_dir=0.35, n_mean_first=2,
                )
                outs = ww.wm.rollout_actions(
                    ww.geo, s0.expand(P, -1), act0.expand(P), pact0.expand(P), ast0.expand(P),
                    zone0.expand(P), pbtn_p, th_p[:, :exec_steps], mg_p[:, :exec_steps], btn_p[:, :exec_steps],
                    use_hybrid=False,
                )
                pos_end = outs[-1][0][:, :3].float()
                ev_seq = torch.stack([o[3].float() for o in outs], 1)
                pdie = torch.sigmoid(ev_seq[:, :, 0]).max(1).values
                diff = pos_end - goal_t[None, :]
                climbing = float(goal_xyz[1] - pos_k[0, 1]) > 150.0
                if climbing:
                    d_sc = torch.sqrt(diff[:, 0] ** 2 + (2.5 * diff[:, 1]) ** 2 + diff[:, 2] ** 2 + 1e-6)
                else:
                    d_sc = diff.norm(dim=-1)
                score = d_sc + 800.0 * pdie
                order = torch.argsort(score).cpu().numpy()
                # Take top 16 by WM score + 8 spatially diverse exploration chunks!
                picked = list(order[:16])
                pos_np = pos_end.cpu().numpy()
                for idx in order[16:]:
                    if len(picked) >= K:
                        break
                    # Farthest-point diversity filter (>120u from already picked WM endpoints)
                    if all(np.linalg.norm(pos_np[idx] - pos_np[j]) > 120.0 for j in picked):
                        picked.append(int(idx))
                for idx in order[16:]:
                    if len(picked) >= K:
                        break
                    if int(idx) not in picked:
                        picked.append(int(idx))
                th_t, mg_t, btn_t = th_p[picked], mg_p[picked], btn_p[picked]
        else:
            wps_np = make_straight_wps(pos_k, goal_xyz)
            # Mild directional fan on half the arms to get around obstacles without a WR curve
            for k in range(K // 2, K):
                ang = float(ww.rng.uniform(-0.55, 0.55))
                ca, sa = math.cos(ang), math.sin(ang)
                d = wps_np[k] - pos_k[k]
                wps_np[k, :, 0] = pos_k[k, 0] + d[:, 0] * ca + d[:, 2] * sa
                wps_np[k, :, 2] = pos_k[k, 2] - d[:, 0] * sa + d[:, 2] * ca
            s, act, pact, ast, zone = HWM.state_from_pool_rows(I_cur, F_cur, ww.vocab_lut, dev)
            wps_t = torch.from_numpy(wps_np).to(dev)
            pbtn_t = torch.from_numpy(pbtn_np).to(dev)
            with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
                th_t, mg_t, btn_t = cvae.sample_chunks(
                    ww.wm, ww.geo, s, act, pact, ast, zone, wps_t, pbtn_t,
                    z_scale=1.15, temp_btn=0.35, temp_dir=0.35, n_mean_first=2,
                )

        th_np = th_t[:, :exec_steps].float().cpu().numpy()
        mg_np = mg_t[:, :exec_steps].float().cpu().numpy()
        btn_np = btn_t[:, :exec_steps].float().cpu().numpy()
        btn_bits = (
            (btn_np[:, :, 0] > 0.5).astype(np.uint32) * E.A_BTN
            + (btn_np[:, :, 1] > 0.5).astype(np.uint32) * E.B_BTN
            + (btn_np[:, :, 2] > 0.5).astype(np.uint32) * E.Z_BTN
        )
        t_base = ci * exec_steps
        half = exec_steps // 2
        for sub_s, sub_e in ((0, half), (half, exec_steps)):
            cam_rad = I_cur[:, CI_CAM].astype(np.float32)[:, None] * HWM.ANG2RAD
            pad_sub = E.world_to_pad(th_np[:, sub_s:sub_e], mg_np[:, sub_s:sub_e], btn_bits[:, sub_s:sub_e], cam_rad)
            I_sub, F_sub, _ = ww.pool.wm_rollout(slots, pad_sub)
            pads_out[:, t_base + sub_s:t_base + sub_e] = pad_sub
            Is_out[:, t_base + sub_s:t_base + sub_e] = I_sub
            Fs_out[:, t_base + sub_s:t_base + sub_e] = F_sub
            I_cur, F_cur = I_sub[:, -1], F_sub[:, -1]
        pbtn_np = btn_np[:, -1]

    return pads_out, Is_out, Fs_out


def rollout_max_entropy_wm(
    ww: WarpWeaveV3, cvae: WRC.WRChunkCVAE, node: dict, goal_xyz: np.ndarray,
    visited_pts: np.ndarray, K: int = 24, H: int = 48,
):
    """Max-Entropy Exploratory Sampler inside HyperMarioWM-M-BLJ!
    Proposes P=256 diverse candidates across:
      - 128 WRChunkCVAE latent chunks fanned across 8 detour headings (0, +-35, +-75, +-115, 180 deg) + vertical climb!
      - 128 Ukikipedia jump-type primitives (run, LJ, dive-rollout, side-flip/WK, triple-jump, slide-kick) across 360 deg!
    Rolls all 256 out in HyperMarioWM (~2.5ms), then greedily selects K=24 maximizing:
      3D endpoint spread (Farthest-Point) + distinct jump/action-type bonus + frontier novelty - death!"""
    dev = ww.dev
    pos0 = np.array([node["F_row"][CF_PX], node["F_row"][CF_PY], node["F_row"][CF_PZ]], dtype=np.float32)
    dp = goal_xyz - pos0
    gy = float(math.atan2(float(dp[0]), float(dp[2])))
    my = float(node["I_row"][CI_YAW]) * HWM.ANG2RAD
    fny = float(node["F_row"][E.cf("floor_ny")])
    hwall = bool(node["I_row"][E.ci("has_wall")] > 0)
    goal_t = torch.tensor(goal_xyz, dtype=torch.float32, device=dev)

    p_prev = int(node["pads"][-1]) if len(node["pads"]) else 0
    pbtn_np = np.array([
        float((p_prev >> 16) & E.A_BTN != 0),
        float((p_prev >> 16) & E.B_BTN != 0),
        float((p_prev >> 16) & E.Z_BTN != 0),
    ], dtype=np.float32)

    s0, act0, pact0, ast0, zone0 = HWM.state_from_pool_rows(node["I_row"][None], node["F_row"][None], ww.vocab_lut, dev)
    pbtn_t = torch.tensor(pbtn_np[None], dtype=torch.float32, device=dev)

    # 1) 128 WRChunkCVAE chunks fanned across 8 detour angles + vertical climb variations!
    n_cvae = 128
    detour_angs = np.array([0.0, 0.0, 0.55, -0.55, 1.15, -1.15, 1.85, -1.85, 2.5, -2.5, math.pi, 0.3, -0.3, 0.85, -0.85, 1.45], dtype=np.float32)
    angs_c = detour_angs[np.arange(n_cvae) % len(detour_angs)] + ww.rng.normal(0.0, 0.12, size=n_cvae).astype(np.float32)
    dy_offs = np.where((np.arange(n_cvae) % 4) == 1, 320.0, np.where((np.arange(n_cvae) % 4) == 2, -180.0, float(np.clip(dp[1], -400.0, 500.0))))
    step_dists = (160.0, 420.0, 780.0, 1300.0)
    wps_np = np.zeros((n_cvae, 4, 3), dtype=np.float32)
    for i, sd in enumerate(step_dists):
        frac = (i + 1) / 4.0
        wps_np[:, i, 0] = pos0[0] + sd * np.sin(gy + angs_c)
        wps_np[:, i, 1] = pos0[1] + dy_offs * frac
        wps_np[:, i, 2] = pos0[2] + sd * np.cos(gy + angs_c)
    wps_t = torch.from_numpy(wps_np).to(dev)

    H_scr = 24  # screen 24 frames (~0.8s of SM64!) in HyperMarioWM
    with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
        th_c, mg_c, btn_c = cvae.sample_chunks(
            ww.wm, ww.geo, s0.expand(n_cvae, -1), act0.expand(n_cvae), pact0.expand(n_cvae), ast0.expand(n_cvae),
            zone0.expand(n_cvae), wps_t, pbtn_t.expand(n_cvae, -1),
            z_scale=1.6, temp_btn=0.45, temp_dir=0.45, n_mean_first=2,
        )
        # Tile 16f CVAE chunks cleanly to H=48 (keep first 16f exact + smooth continuation)
        reps = (H + th_c.shape[1] - 1) // th_c.shape[1]
        th_c_full = th_c.float().repeat(1, reps)[:, :H]
        mg_c_full = mg_c.float().repeat(1, reps)[:, :H]
        btn_c_full = btn_c.float().repeat(1, reps, 1)[:, :H]

    # 2) 128 diverse jump-type primitives fanned around 360 deg (distinct jump archetypes: run, LJ, dive, side-flip/WK, TJ, slide-kick!)
    from warpweave_v3 import ukikipedia_tech_shots
    n_uk = 128
    th_uk_list, mg_uk_list, btn_uk_list = [], [], []
    # 4 directional sectors (toward goal, left +90, right -90, back/diagonal) x 32 tech shots each
    for sector_off in (0.0, 1.35, -1.35, 2.55):
        tu, mu, bu = ukikipedia_tech_shots(gy + sector_off, my, fny, hwall, H, n_uk // 4, ww.rng)
        th_uk_list.append(tu); mg_uk_list.append(mu); btn_uk_list.append(bu)
    th_uk = torch.tensor(np.concatenate(th_uk_list, 0), device=dev)
    mg_uk = torch.tensor(np.concatenate(mg_uk_list, 0), device=dev)
    btn_uk = torch.tensor(np.concatenate(btn_uk_list, 0), device=dev)

    th_all = torch.cat([th_c_full, th_uk], 0)
    mg_all = torch.cat([mg_c_full, mg_uk], 0)
    btn_all = torch.cat([btn_c_full, btn_uk], 0)
    P = len(th_all)

    # 3) Fast 2.5ms HyperMarioWM rollout across ALL P=256 diverse candidates!
    with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
        outs = ww.wm.rollout_actions(
            ww.geo, s0.expand(P, -1), act0.expand(P), pact0.expand(P), ast0.expand(P),
            zone0.expand(P), pbtn_t.expand(P, -1),
            th_all[:, :H_scr], mg_all[:, :H_scr], btn_all[:, :H_scr],
            use_hybrid=False,
        )
        pos_seq = torch.stack([o[0][:, :3].float() for o in outs], 1)     # [P, H_scr, 3]
        act_seq = torch.stack([o[1].argmax(-1) for o in outs], 1)        # [P, H_scr]
        ev_seq = torch.stack([o[3].float() for o in outs], 1)
        pdie = torch.sigmoid(ev_seq[:, :, 0]).max(1).values.cpu().numpy()

    pos_end = pos_seq[:, -1].cpu().numpy()                               # [P, 3]
    pos_mid = pos_seq[:, H_scr // 2].cpu().numpy()                       # [P, 3]
    # Weighted 6D trajectory signature: endpoint + midpoint + 2x vertical height (forces vertical & curved route diversity!)
    traj_sig = np.concatenate([
        pos_end * np.array([1.0, 1.8, 1.0], np.float32),
        0.5 * pos_mid * np.array([1.0, 1.5, 1.0], np.float32),
    ], axis=-1)                                                          # [P, 6]
    # Dominant non-idle action class per candidate (forces distinct jump/movement archetypes!)
    act_np = act_seq.cpu().numpy()
    act_dom = np.array([int(act_np[i, -1]) for i in range(P)])
    d_goal = np.linalg.norm(pos_end - goal_xyz[None, :], axis=-1)

    # Frontier novelty: distance from nearest ALREADY-VISITED frontier state!
    if len(visited_pts) > 0:
        d_vis = np.sqrt(((pos_end[:, None, :] - visited_pts[None, :, :]) ** 2).sum(-1)).min(axis=1)
    else:
        d_vis = np.zeros(P, dtype=np.float32)

    # 4) Greedy Max-Entropy / Farthest-Point Selection!
    #    - First 4 slots: top goal-directed + safe candidates (ensures fast direct progress when path is open!)
    #    - Next K-4 slots: MAXIMIZE 3D trajectory spread + unseen jump-type bonus + frontier novelty!
    picked = []
    used = np.zeros(P, dtype=bool)
    base_sc = -d_goal + 0.5 * d_vis - 1200.0 * pdie
    order0 = np.argsort(-base_sc)
    for idx in order0:
        idx = int(idx)
        if len(picked) < 4:
            if not picked or min(np.linalg.norm(pos_end[idx] - pos_end[j]) for j in picked) > 90.0:
                picked.append(idx)
                used[idx] = True
        if len(picked) >= 4:
            break

    # Precompute min distance to already-picked trajectory signatures
    min_d_sel = np.full(P, 1e9, dtype=np.float32)
    seen_acts = set()
    for j in picked:
        d_j = np.linalg.norm(traj_sig - traj_sig[j][None, :], axis=-1)
        min_d_sel = np.minimum(min_d_sel, d_j)
        seen_acts.add(act_dom[j])

    while len(picked) < K:
        act_bonus = np.array([220.0 if act_dom[i] not in seen_acts else 0.0 for i in range(P)], dtype=np.float32)
        # Explicitly reward: trajectory spread (alternate routes!) + new jump type + unexplored space - death!
        ent_sc = min_d_sel + act_bonus + 0.75 * d_vis - 0.12 * d_goal - 1200.0 * pdie
        ent_sc[used] = -1e12
        best_i = int(np.argmax(ent_sc))
        picked.append(best_i)
        used[best_i] = True
        seen_acts.add(act_dom[best_i])
        d_new = np.linalg.norm(traj_sig - traj_sig[best_i][None, :], axis=-1)
        min_d_sel = np.minimum(min_d_sel, d_new)

    th_fin = th_all[picked].cpu().numpy()
    mg_fin = mg_all[picked].cpu().numpy()
    btn_fin = btn_all[picked].cpu().numpy()
    cam0 = np.full(len(picked), float(node["I_row"][CI_CAM]) * HWM.ANG2RAD, dtype=np.float32)
    return rollout_world_closed_cam(ww.pool, [node["handle"]] * len(picked), cam0, th_fin, mg_fin, btn_fin, chunk=6)


def rollout_explore_goal_cvae(
    ww: WarpWeaveV3, ecvae: EGC.ExploreGoalCVAE, node: dict, goal_xyz: np.ndarray,
    K: int = 24, n_chunks: int = 4, exec_steps: int = 12,
):
    """PURE Sparse-Goal ExploreGoalCVAE: NO intermediate waypoints, NO manual angle fanning —
    feeds ONLY the raw distant `goal_xyz` + 16-ray FastGeo obstacle radar + latent `z`!"""
    dev = ww.dev
    H_tot = n_chunks * exec_steps
    slots = list(range(K))
    ww.pool.load(slots, [node["handle"]] * K)

    I_cur = np.repeat(node["I_row"][None, :], K, axis=0)
    F_cur = np.repeat(node["F_row"][None, :], K, axis=0)
    p_prev = int(node["pads"][-1]) if len(node["pads"]) else 0
    pbtn_np = np.tile(np.array([
        float((p_prev >> 16) & E.A_BTN != 0),
        float((p_prev >> 16) & E.B_BTN != 0),
        float((p_prev >> 16) & E.Z_BTN != 0),
    ], dtype=np.float32), (K, 1))
    goal_k = torch.tensor(goal_xyz, dtype=torch.float32, device=dev)[None, :].expand(K, -1)

    pads_out = np.zeros((K, H_tot), dtype=np.uint32)
    Is_out = np.zeros((K, H_tot, I_cur.shape[1]), dtype=I_cur.dtype)
    Fs_out = np.zeros((K, H_tot, F_cur.shape[1]), dtype=F_cur.dtype)

    for ci in range(n_chunks):
        s, act, pact, ast, zone = HWM.state_from_pool_rows(I_cur, F_cur, ww.vocab_lut, dev)
        pbtn_t = torch.from_numpy(pbtn_np).to(dev)
        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            th_t, mg_t, btn_t = ecvae.sample_chunks(
                ww.wm, ww.geo, s, act, pact, ast, zone, goal_k, pbtn_t,
                z_scale=1.35, temp_btn=0.40, temp_dir=0.40, n_mean_first=2,
            )
        th_np = th_t[:, :exec_steps].float().cpu().numpy()
        mg_np = mg_t[:, :exec_steps].float().cpu().numpy()
        btn_np = btn_t[:, :exec_steps].float().cpu().numpy()
        btn_bits = (
            (btn_np[:, :, 0] > 0.5).astype(np.uint32) * E.A_BTN
            + (btn_np[:, :, 1] > 0.5).astype(np.uint32) * E.B_BTN
            + (btn_np[:, :, 2] > 0.5).astype(np.uint32) * E.Z_BTN
        )
        t_base = ci * exec_steps
        half = exec_steps // 2
        for sub_s, sub_e in ((0, half), (half, exec_steps)):
            cam_rad = I_cur[:, CI_CAM].astype(np.float32)[:, None] * HWM.ANG2RAD
            pad_sub = E.world_to_pad(th_np[:, sub_s:sub_e], mg_np[:, sub_s:sub_e], btn_bits[:, sub_s:sub_e], cam_rad)
            I_sub, F_sub, _ = ww.pool.wm_rollout(slots, pad_sub)
            pads_out[:, t_base + sub_s:t_base + sub_e] = pad_sub
            Is_out[:, t_base + sub_s:t_base + sub_e] = I_sub
            Fs_out[:, t_base + sub_s:t_base + sub_e] = F_sub
            I_cur, F_cur = I_sub[:, -1], F_sub[:, -1]
        pbtn_np = btn_np[:, -1]

    return pads_out, Is_out, Fs_out


def rollout_explore_max_entropy_wm(
    ww: WarpWeaveV3, ecvae: EGC.ExploreGoalCVAE, node: dict, goal_xyz: np.ndarray,
    visited_pts: np.ndarray, K: int = 24, H: int = 48,
):
    """Best-of-Both-Worlds Exploratory Sampler:
    1) 128 Sparse-Goal `ExploreGoalCVAE` detour chunks (natively reading 16-ray obstacle radar + latent z to route around walls!)
       — half given true `goal_xyz`, half given perturbed distant goals for multi-branch wall detours!
    2) 128 Ukikipedia jump-type primitives across 360 deg (LJ, dive, side-flip/WK, triple-jump, slide-kick)
    3) HyperMarioWM-M-BLJ 24f fast rollout + Greedy Max-Entropy Farthest-Point + Action-Type + Frontier-Novelty selection!"""
    dev = ww.dev
    pos0 = np.array([node["F_row"][CF_PX], node["F_row"][CF_PY], node["F_row"][CF_PZ]], dtype=np.float32)
    dp = goal_xyz - pos0
    gy = float(math.atan2(float(dp[0]), float(dp[2])))
    my = float(node["I_row"][CI_YAW]) * HWM.ANG2RAD
    fny = float(node["F_row"][E.cf("floor_ny")])
    hwall = bool(node["I_row"][E.ci("has_wall")] > 0)

    p_prev = int(node["pads"][-1]) if len(node["pads"]) else 0
    pbtn_np = np.array([
        float((p_prev >> 16) & E.A_BTN != 0),
        float((p_prev >> 16) & E.B_BTN != 0),
        float((p_prev >> 16) & E.Z_BTN != 0),
    ], dtype=np.float32)

    s0, act0, pact0, ast0, zone0 = HWM.state_from_pool_rows(node["I_row"][None], node["F_row"][None], ww.vocab_lut, dev)
    pbtn_t = torch.tensor(pbtn_np[None], dtype=torch.float32, device=dev)

    # 1) 128 ExploreGoalCVAE chunks: first 64 aimed straight at distant `goal_xyz` (letting radar+z pick wall detours!),
    #    second 64 aimed at rotated distant sub-goals (+-60, +-120, 180 deg) for full 360-degree alternate-route entropy!
    n_eg = 128
    goals_np = np.repeat(goal_xyz[None, :], n_eg, axis=0)
    dist_g = max(800.0, float(np.linalg.norm(dp)))
    sub_angs = np.array([0.85, -0.85, 1.55, -1.55, 2.35, -2.35, math.pi, 0.45], dtype=np.float32)
    for idx in range(64, n_eg):
        ang = gy + float(sub_angs[(idx - 64) % len(sub_angs)]) + float(ww.rng.normal(0.0, 0.15))
        dy_s = float(dp[1]) if (idx % 3 != 1) else 380.0
        goals_np[idx] = np.array([pos0[0] + dist_g * math.sin(ang), pos0[1] + dy_s, pos0[2] + dist_g * math.cos(ang)], np.float32)
    goals_t = torch.from_numpy(goals_np).to(dev)

    H_scr = 24
    with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
        th_c, mg_c, btn_c = ecvae.sample_chunks(
            ww.wm, ww.geo, s0.expand(n_eg, -1), act0.expand(n_eg), pact0.expand(n_eg), ast0.expand(n_eg),
            zone0.expand(n_eg), goals_t, pbtn_t.expand(n_eg, -1),
            z_scale=1.5, temp_btn=0.42, temp_dir=0.42, n_mean_first=2,
        )
        # Chained 2nd-step WM-predicted ExploreGoalCVAE chunk? Even cleaner: roll 16f in WM, query ExploreGoalCVAE AGAIN at t=16 for coherent 32f wall-rounding!
        outs16 = ww.wm.rollout_actions(
            ww.geo, s0.expand(n_eg, -1), act0.expand(n_eg), pact0.expand(n_eg), ast0.expand(n_eg),
            zone0.expand(n_eg), pbtn_t.expand(n_eg, -1), th_c, mg_c, btn_c, use_hybrid=False,
        )
        s16 = outs16[-1][0]
        act16 = outs16[-1][1].argmax(-1)
        ast16 = outs16[-1][2].argmax(-1)
        th_c2, mg_c2, btn_c2 = ecvae.sample_chunks(
            ww.wm, ww.geo, s16, act16, act0.expand(n_eg), ast16,
            zone0.expand(n_eg), goals_t, btn_c[:, -1],
            z_scale=1.1, temp_btn=0.35, temp_dir=0.35, n_mean_first=4,
        )
        # 32f closed-loop WM-chained detour + 16f continuation -> 48f!
        th_c_full = torch.cat([th_c.float(), th_c2.float(), th_c2.float()], dim=1)[:, :H]
        mg_c_full = torch.cat([mg_c.float(), mg_c2.float(), mg_c2.float()], dim=1)[:, :H]
        btn_c_full = torch.cat([btn_c.float(), btn_c2.float(), btn_c2.float()], dim=1)[:, :H]

    from warpweave_v3 import ukikipedia_tech_shots
    n_uk = 128
    th_uk_list, mg_uk_list, btn_uk_list = [], [], []
    for sector_off in (0.0, 1.35, -1.35, 2.55):
        tu, mu, bu = ukikipedia_tech_shots(gy + sector_off, my, fny, hwall, H, n_uk // 4, ww.rng)
        th_uk_list.append(tu); mg_uk_list.append(mu); btn_uk_list.append(bu)
    th_uk = torch.tensor(np.concatenate(th_uk_list, 0), device=dev)
    mg_uk = torch.tensor(np.concatenate(mg_uk_list, 0), device=dev)
    btn_uk = torch.tensor(np.concatenate(btn_uk_list, 0), device=dev)

    th_all = torch.cat([th_c_full, th_uk], 0)
    mg_all = torch.cat([mg_c_full, mg_uk], 0)
    btn_all = torch.cat([btn_c_full, btn_uk], 0)
    P = len(th_all)

    with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
        outs = ww.wm.rollout_actions(
            ww.geo, s0.expand(P, -1), act0.expand(P), pact0.expand(P), ast0.expand(P),
            zone0.expand(P), pbtn_t.expand(P, -1),
            th_all[:, :H_scr], mg_all[:, :H_scr], btn_all[:, :H_scr],
            use_hybrid=False,
        )
        pos_seq = torch.stack([o[0][:, :3].float() for o in outs], 1)
        act_seq = torch.stack([o[1].argmax(-1) for o in outs], 1)
        ev_seq = torch.stack([o[3].float() for o in outs], 1)
        pdie = torch.sigmoid(ev_seq[:, :, 0]).max(1).values.cpu().numpy()

    pos_end = pos_seq[:, -1].cpu().numpy()
    pos_mid = pos_seq[:, H_scr // 2].cpu().numpy()
    traj_sig = np.concatenate([
        pos_end * np.array([1.0, 1.8, 1.0], np.float32),
        0.5 * pos_mid * np.array([1.0, 1.5, 1.0], np.float32),
    ], axis=-1)
    act_np = act_seq.cpu().numpy()
    act_dom = np.array([int(act_np[i, -1]) for i in range(P)])
    d_goal = np.linalg.norm(pos_end - goal_xyz[None, :], axis=-1)
    if len(visited_pts) > 0:
        d_vis = np.sqrt(((pos_end[:, None, :] - visited_pts[None, :, :]) ** 2).sum(-1)).min(axis=1)
    else:
        d_vis = np.zeros(P, dtype=np.float32)

    picked = []
    used = np.zeros(P, dtype=bool)
    base_sc = -d_goal + 0.5 * d_vis - 1200.0 * pdie
    for idx in np.argsort(-base_sc):
        idx = int(idx)
        if len(picked) < 4:
            if not picked or min(np.linalg.norm(pos_end[idx] - pos_end[j]) for j in picked) > 90.0:
                picked.append(idx)
                used[idx] = True
        if len(picked) >= 4:
            break

    min_d_sel = np.full(P, 1e9, dtype=np.float32)
    seen_acts = set()
    for j in picked:
        min_d_sel = np.minimum(min_d_sel, np.linalg.norm(traj_sig - traj_sig[j][None, :], axis=-1))
        seen_acts.add(act_dom[j])

    while len(picked) < K:
        act_bonus = np.array([220.0 if act_dom[i] not in seen_acts else 0.0 for i in range(P)], dtype=np.float32)
        ent_sc = min_d_sel + act_bonus + 0.75 * d_vis - 0.12 * d_goal - 1200.0 * pdie
        ent_sc[used] = -1e12
        best_i = int(np.argmax(ent_sc))
        picked.append(best_i)
        used[best_i] = True
        seen_acts.add(act_dom[best_i])
        min_d_sel = np.minimum(min_d_sel, np.linalg.norm(traj_sig - traj_sig[best_i][None, :], axis=-1))

    th_fin = th_all[picked].cpu().numpy()
    mg_fin = mg_all[picked].cpu().numpy()
    btn_fin = btn_all[picked].cpu().numpy()
    cam0 = np.full(len(picked), float(node["I_row"][CI_CAM]) * HWM.ANG2RAD, dtype=np.float32)
    return rollout_world_closed_cam(ww.pool, [node["handle"]] * len(picked), cam0, th_fin, mg_fin, btn_fin, chunk=6)


def run_task(ww: WarpWeaveV3, cvae: WRC.WRChunkCVAE, ecvae: EGC.ExploreGoalCVAE, h_start, I0, F0, goal_xyz: np.ndarray,
             sampler_name: str, iters: int = 25, K: int = 24, H: int = 48):
    """Run pure reference-free directional scattershot for `iters` steps from `h_start` toward `goal_xyz`."""
    t0 = time.time()
    p0 = np.array([F0[CF_PX], F0[CF_PY], F0[CF_PZ]], np.float32)
    init_dist = float(np.linalg.norm(p0 - goal_xyz))
    best_dist = init_dist
    max_y = float(p0[1])
    max_spd = 0.0

    def cell_key(Ir, Fr):
        g = int((int(Ir[CI_ACTION]) & 0x00000800) == 0)
        return (int(Ir[CI_LEVEL]), int(Ir[CI_AREA]), g, int(Fr[CF_PX] // 300), int(Fr[CF_PY] // 200), int(Fr[CF_PZ] // 300))

    ww.pool.load([0], [h_start])
    h_copy = ww.pool.save([0])[0]
    ck0 = cell_key(I0, F0)
    frontier = {ck0: dict(frame=0, dist=init_dist, visits=0, I_row=I0.copy(), F_row=F0.copy(), pads=np.zeros(0, np.uint32), handle=h_copy)}
    all_buckets = {ck0}

    for it in range(iters):
        items = list(frontier.items())
        # UCB-like selection favoring closest-to-goal + low-visit frontier buckets
        ws = np.array([1.0 / ((v["dist"] + 250.0) * (1.0 + 1.2 * v["visits"])) for _, v in items], dtype=np.float64)
        ws /= ws.sum()
        ck_s, node = items[int(ww.rng.choice(len(items), p=ws))]
        node["visits"] += 1

        if sampler_name == "1_pink_noise":
            pads, Is, Fs = rollout_pink_noise(ww, node, goal_xyz, K=K, H=H)
        elif sampler_name == "2_combo_v2":
            pads, Is, Fs = rollout_combo_wm(ww, node, goal_xyz, K=K, H=H)
        elif sampler_name == "3_cvae_direct":
            pads, Is, Fs = rollout_cvae_ref_free(ww, cvae, node, goal_xyz, K=K, n_chunks=H // 12, exec_steps=12, use_wm_screen=False)
        elif sampler_name == "4_cvae_wm_screen":
            pads, Is, Fs = rollout_cvae_ref_free(ww, cvae, node, goal_xyz, K=K, n_chunks=H // 12, exec_steps=12, use_wm_screen=True)
        elif sampler_name == "5_portfolio_3way":
            # 3-way adaptive portfolio: 40% CVAE+WM (fast open-terrain/path), 30% Combo+Ukikipedia (climbs/tricks), 30% pink_noise (breadth/escapes)!
            m = it % 10
            if m in (0, 1, 2, 3):
                pads, Is, Fs = rollout_cvae_ref_free(ww, cvae, node, goal_xyz, K=K, n_chunks=H // 12, exec_steps=12, use_wm_screen=True)
            elif m in (4, 5, 6):
                pads, Is, Fs = rollout_combo_wm(ww, node, goal_xyz, K=K, H=H)
            else:
                pads, Is, Fs = rollout_pink_noise(ww, node, goal_xyz, K=K, H=H)
        elif sampler_name == "6_max_entropy_wm":
            vis_pts = np.array([[v["F_row"][CF_PX], v["F_row"][CF_PY], v["F_row"][CF_PZ]] for v in frontier.values()], dtype=np.float32)
            pads, Is, Fs = rollout_max_entropy_wm(ww, cvae, node, goal_xyz, vis_pts, K=K, H=H)
        elif sampler_name == "7_explore_cvae_raw":
            pads, Is, Fs = rollout_explore_goal_cvae(ww, ecvae, node, goal_xyz, K=K, n_chunks=H // 12, exec_steps=12)
        elif sampler_name == "8_explore_max_ent":
            vis_pts = np.array([[v["F_row"][CF_PX], v["F_row"][CF_PY], v["F_row"][CF_PZ]] for v in frontier.values()], dtype=np.float32)
            pads, Is, Fs = rollout_explore_max_entropy_wm(ww, ecvae, node, goal_xyz, vis_pts, K=K, H=H)
        else:
            raise ValueError(sampler_name)

        # Scan intermediate states (every 6 frames + end) and update coarse spatial frontier
        pos_all = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)
        dists = np.linalg.norm(pos_all - goal_xyz[None, None, :], axis=-1)
        max_spd = max(max_spd, float(np.abs(Fs[:, :, CF_FWD]).max()))
        max_y = max(max_y, float(Fs[:, :, CF_PY].max()))

        new_cands = {}
        for k in range(len(pads)):
            for t in (11, 23, 35, H - 1):
                if Is[k, t, CI_CTRL] != 1 or Is[k, t, CI_PMODE] != 0:
                    continue
                if Is[k, t, CI_LEVEL] != I0[CI_LEVEL]:
                    continue
                d_kt = float(dists[k, t])
                if d_kt < best_dist:
                    best_dist = d_kt
                ck = cell_key(Is[k, t], Fs[k, t])
                all_buckets.add(ck)
                f_abs = node["frame"] + t + 1
                old = frontier.get(ck)
                if old is not None and old["frame"] <= f_abs:
                    continue
                prev = new_cands.get(ck)
                if prev is None or f_abs < prev[0]:
                    new_cands[ck] = (f_abs, d_kt, k, t)

        if new_cands:
            # Keep top 8 closest-to-goal newly discovered buckets
            picks = sorted(new_cands.items(), key=lambda kv: (kv[1][1], kv[1][0]))[:8]
            by_len = {}
            for ck, (f_abs, d_kt, k, t) in picks:
                by_len.setdefault(t + 1, []).append((ck, f_abs, d_kt, k, t))
            for L_seq, grp in by_len.items():
                slots = list(range(len(grp)))
                arr = np.stack([pads[k, :t + 1] for _, _, _, k, t in grp], 0).astype(np.uint32)
                ww.pool.load(slots, [node["handle"]] * len(grp))
                ww.pool.wm_rollout(slots, arr)
                hs_list = ww.pool.save(slots)
                for (ck, f_abs, d_kt, k, t), hs in zip(grp, hs_list):
                    if ck == ck_s:
                        ww.pool.free([hs])
                        continue
                    old = frontier.get(ck)
                    if old is not None:
                        ww.pool.free([old["handle"]])
                    frontier[ck] = dict(
                        frame=f_abs, dist=d_kt, visits=0,
                        I_row=Is[k, t].copy(), F_row=Fs[k, t].copy(),
                        pads=np.concatenate([node["pads"], pads[k, :t + 1]]), handle=hs,
                    )
            # Cap frontier size at 120 nodes (keep closest + earliest)
            if len(frontier) > 120:
                ks = [k for k in frontier if k != ck_s]
                ks.sort(key=lambda k: frontier[k]["dist"])
                for ev in ks[119:]:
                    ww.pool.free([frontier[ev]["handle"]])
                    del frontier[ev]

    for v in frontier.values():
        ww.pool.free([v["handle"]])
    closed_pct = 100.0 * max(0.0, init_dist - best_dist) / max(1.0, init_dist)
    return dict(
        buckets=len(all_buckets),
        init_dist=round(init_dist, 0),
        best_dist=round(best_dist, 0),
        closed_pct=round(closed_pct, 1),
        dy_gain=round(max_y - float(p0[1]), 0),
        max_spd=round(max_spd, 1),
        secs=round(time.time() - t0, 2),
    )


def main():
    ww = WarpWeaveV3(
        os.path.join(E.CKPT_DIR, "hyper_wm_m_blj.pt"),
        os.path.join(E.CKPT_DIR, "combo_proposer_v2.pt"),
        threads=6,
    )
    cvae, _ = WRC.load_chunk_cvae(os.path.join(E.CKPT_DIR, "wr_chunk_cvae.pt"), ww.dev)
    ecvae, _ = EGC.load_explore_cvae(os.path.join(E.CKPT_DIR, "explore_goal_cvae.pt"), ww.dev)

    # Extract 5 clean starting savestates from strictly held-out full-70star-U.m64 (ZERO inputs copied!)
    tas = E.read_movie(os.path.join(E.V2, "ref/tas/full-70star-U.m64"))
    ww.pool.reset([0])
    I_all, F_all, _ = ww.pool.wm_rollout([0], tas[None, :15_000].astype(np.uint32))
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

    samplers = [
        "1_pink_noise", "3_cvae_direct", "6_max_entropy_wm",
        "7_explore_cvae_raw", "8_explore_max_ent",
    ]
    results = {s: [] for s in samplers}
    print("=== REFERENCE-FREE DIRECTIONAL SAMPLER BENCHMARK (5 tasks x 28,800 frames each, ZERO WR curves!) ===", flush=True)

    for tname, f0, gxyz in tasks:
        h0 = ww.pool.replay(0, tas[:f0 + 1])
        I0, F0 = I_all[f0], F_all[f0]
        print(f"\nTask: {tname} (L{int(I0[CI_LEVEL])}, start_dist={np.linalg.norm([F0[CF_PX]-gxyz[0], F0[CF_PY]-gxyz[1], F0[CF_PZ]-gxyz[2]]):.0f}u)", flush=True)
        for sname in samplers:
            ww.rng = np.random.default_rng(42)
            r = run_task(ww, cvae, ecvae, h0, I0, F0, gxyz, sname, iters=25, K=24, H=48)
            results[sname].append(dict(task=tname, **r))
            print(
                f"  {sname:18s}: closed={r['closed_pct']:5.1f}% (dist={r['best_dist']:5.0f}u) "
                f"buckets={r['buckets']:3d} dy={r['dy_gain']:+5.0f} maxSpd={r['max_spd']:4.1f} ({r['secs']}s)",
                flush=True,
            )
        ww.pool.free([h0])

    print("\n=== AGGREGATE ACROSS ALL 5 REFERENCE-FREE TASKS ===")
    print(f"{'Sampler':18s} {'MeanClosed%':>11s} {'MeanBuckets':>11s} {'MeanDyGain':>10s} {'MeanMaxSpd':>10s} {'MeanSecs':>8s}")
    summary = {}
    for sname in samplers:
        rs = results[sname]
        mc = float(np.mean([x["closed_pct"] for x in rs]))
        mb = float(np.mean([x["buckets"] for x in rs]))
        md = float(np.mean([x["dy_gain"] for x in rs]))
        ms = float(np.mean([x["max_spd"] for x in rs]))
        mt = float(np.mean([x["secs"] for x in rs]))
        summary[sname] = dict(mean_closed_pct=round(mc, 2), mean_buckets=round(mb, 1), mean_dy=round(md, 1), mean_spd=round(ms, 1), mean_secs=round(mt, 2))
        print(f"{sname:18s} {mc:10.1f}% {mb:11.1f} {md:+10.0f} {ms:10.1f} {mt:7.2f}s")

    out_p = os.path.join(E.RUNS_DIR, "sampler_bench_report.json")
    json.dump(dict(summary=summary, details=results), open(out_p, "w"), indent=2)
    with mlf.start_run("taswm-sampler-bench", "ref_free_sampler_head_to_head", dict(iters=25, K=24, H=48)):
        for sname, s in summary.items():
            mlf.log_metrics({f"{sname}_{k}": v for k, v in s.items()})
        mlf.log_artifact(out_p)
    print(f"\n[bench_samplers] DONE -> {out_p}", flush=True)


if __name__ == "__main__":
    main()
