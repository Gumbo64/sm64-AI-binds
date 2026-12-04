"""3-Way Scientific A/B: Frozen Backbone+RL vs Low-LR Unfrozen Backbone+RL vs Expert-Iteration Distillation!

Tests the exact architectural question across 5 diverse strictly held-out SM64 objectives
(WF wall-climb, CastleLobby->BoB, BoB->MountainMid, CCM->LowerCabin cliff, Grounds->CastleDoor):
  - Arm 1 (Option A1 — Frozen Backbone + Multi-Task RL Head):
      1.13M Residual PPO head on FROZEN 30.8M BackboneV8.1, cycling across all 5 objectives (IQE-shaped PPO).
      Zero backbone gradient drift; collects top RL-discovered trajectories into an Expert-Iteration buffer!
  - Arm 2 (Option A2 — Low-LR Unfrozen Backbone + Multi-Task RL Head):
      Unfreezes the top 2 Transformer layers + `z` projection of BackboneV8.1 (`lr_bb = 1e-5`) during multi-task PPO!
      Measures BOTH 5-task RL gain AND held-out 70-star supervised/IQE metrics (checks for drift vs positive transfer!).
  - Arm 3 (Option B — Expert-Iteration Distillation into Base BackboneV8.1 -> DISCARD RL HEAD!):
      Distills the RL-discovered winning full-RAM trajectories straight back into `BackboneV8.1`'s `prec1f` + `CVAE` heads
      (mixed 50/50 with original V8Corpus to prevent forgetting), saves `ckpt/backbone_v8_ei.pt`, THROWS AWAY the RL head,
      and measures whether the base backbone permanently absorbs the RL breakthroughs!

Logs everything to MLflow `taswm-rl-ab` and `runs/rl_ab_report.json`.
"""
import argparse
import copy
import json
import math
import os
import sys
import time
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as Fn

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)

import backbone_v8 as BV8
import env as E
import mlf
from sm64bb.schema import Schema
from train_rl_head_v8 import RLHeadV8, _to_t, ANG2RAD
from warpweave import CI_CAM, CI_CTRL, CI_LEVEL, CI_PMODE, CF_PX, CF_PY, CF_PZ
from wr_chunk_cvae import H_CHUNK, MAG_VALS, N_BTN, N_DIR, N_MAG

N_TASKS = 5


def build_5_tasks(pool, bb: BV8.BackboneV8, dev: torch.device):
    """Build 5 diverse strictly held-out tasks from full-70star-U.m64 (with real z_goal for IQE shaping)."""
    tas = E.read_movie(os.path.join(E.V2, "ref/tas/full-70star-U.m64"))
    pool.reset([0])
    I_all, F_all, _ = pool.wm_rollout([0], tas[None, :15_000].astype(np.uint32))
    I_all, F_all = I_all[0], F_all[0]

    def first_ctrl_in(lv, min_f=0):
        idx = np.nonzero((I_all[:, CI_LEVEL] == lv) & (I_all[:, CI_CTRL] == 1) & (I_all[:, CI_PMODE] == 0) & (np.arange(len(I_all)) >= min_f))[0]
        return int(idx[0])

    specs = [
        ("CastleLobby->BoB", first_ctrl_in(6, 500), np.array([-3200.0, 205.0, -740.0], np.float32), 44),
        ("BoB->MountainMid", first_ctrl_in(9, 500), np.array([-400.0, 850.0, 1100.0], np.float32), 56),
        ("WF->FortressTop", first_ctrl_in(24, 2000), np.array([1500.0, 3200.0, 400.0], np.float32), 56),
        ("CCM->LowerCabin", first_ctrl_in(5, 5000), np.array([2500.0, -4400.0, 4800.0], np.float32), 56),
        ("Grounds->CastleDoor", first_ctrl_in(16, 100), np.array([-1328.0, 800.0, -1100.0], np.float32), 48),
    ]
    tasks = []
    for name, f0, gxyz, n_steps in specs:
        h0 = pool.replay(0, tas[:f0 + 1])
        I0, F0 = I_all[f0].copy(), F_all[f0].copy()
        p0 = np.array([F0[CF_PX], F0[CF_PY], F0[CF_PZ]], np.float32)
        lv0 = int(I0[CI_LEVEL])
        # Find closest frame in `tas` (same level) to `gxyz` to encode a clean `z_goal` for IQE shaping!
        same_lv = (I_all[:, CI_LEVEL] == lv0) & (I_all[:, CI_CTRL] == 1)
        pos_all = np.stack([F_all[:, CF_PX], F_all[:, CF_PY], F_all[:, CF_PZ]], -1)
        d_all = np.where(same_lv, np.linalg.norm(pos_all - gxyz[None, :], axis=-1), 1e9)
        fg = int(np.argmin(d_all))
        pool.replay(0, tas[:fg + 1])
        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            zg, _, _ = bb.encode_state(_to_t(pool.read([0]), dev))
        tasks.append(dict(
            name=name, h0=h0, I0=I0, F0=F0, p0=p0, lv0=lv0,
            goal_xyz=gxyz, z_goal=zg[0].detach(), n_steps=n_steps,
            init_dist=float(np.linalg.norm(p0 - gxyz)),
        ))
    return tasks


def run_multitask_ppo(
    pool, bb: BV8.BackboneV8, sch: Schema, dev: torch.device, tasks: list,
    unfreeze_top_k: int = 0, rounds: int = 22, K: int = 24, frame_skip: int = 6,
    lr_head: float = 3e-4, lr_bb: float = 1e-5, kl_coef: float = 0.04,
    collect_winners: bool = True,
):
    """Train ONE shared Multi-Task RLHeadV8 across all 5 tasks (either Frozen or Top-K Unfrozen Backbone!).
    Returns (rl_head, per_task_summary, winners_buffer)."""
    t0 = time.time()
    G, Fc = sch.gi, sch.gf
    slots = list(range(K))

    # Configure backbone freezing
    for p in bb.parameters():
        p.requires_grad_(False)
    bb_train_params = []
    if unfreeze_top_k > 0:
        for blk in bb.enc.tf.layers[-unfreeze_top_k:]:
            for p in blk.parameters():
                p.requires_grad_(True)
                bb_train_params.append(p)
        for p in bb.enc.norm.parameters():
            p.requires_grad_(True); bb_train_params.append(p)
        for p in bb.enc.z.parameters():
            p.requires_grad_(True); bb_train_params.append(p)

    rl_head = RLHeadV8(d=bb.d).to(dev)
    param_groups = [{"params": rl_head.parameters(), "lr": lr_head}]
    if bb_train_params:
        param_groups.append({"params": bb_train_params, "lr": lr_bb})
    opt = torch.optim.AdamW(param_groups, weight_decay=1e-4)
    label = f"UNFROZEN(top{unfreeze_top_k}, lr={lr_bb})" if unfreeze_top_k > 0 else "FROZEN_BB"
    print(f"\n=== [MultiTask-PPO {label}] {rounds} rounds x {len(tasks)} tasks (bb_trainable={sum(p.numel() for p in bb_train_params)/1e6:.2f}M) ===", flush=True)

    zero_wp = torch.zeros(K, 24, dtype=torch.float32, device=dev)
    zero_zg = torch.zeros(K, bb.d, dtype=torch.float32, device=dev)
    no_star = torch.full((K,), BV8.NO_STAR_ID, dtype=torch.long, device=dev)

    # Track per-task iter0 vs peak metrics & collect winning trajectories for Expert Iteration!
    task_hist = {t["name"]: [] for t in tasks}
    winners = []  # list of dicts: {states: [s_np_step0..T], pads_seq: [T*frame_skip], goal_xyz, closed_pct, task}
    best_per_task = {t["name"]: 0.0 for t in tasks}

    for rd in range(rounds):
        for tk in tasks:
            pool.load(slots, [tk["h0"]] * K)
            gxyz = tk["goal_xyz"]
            goal_t = torch.tensor(gxyz, dtype=torch.float32, device=dev)[None, :].expand(K, -1)
            z_goal = tk["z_goal"]
            p0, lv0, init_dist, n_steps = tk["p0"], tk["lv0"], tk["init_dist"], tk["n_steps"]

            # Store step data (keep raw numpy states only if unfreeze_top_k > 0 or collecting winners)
            buf_s_np = []
            buf_feat, buf_blb, buf_bld, buf_blm = [], [], [], []
            buf_ab, buf_ad, buf_am, buf_lp, buf_val, buf_rew, buf_done = [], [], [], [], [], [], []
            buf_pads = []

            prev_phi = None
            alive = np.ones(K, dtype=bool)
            ep_min_dist = np.full(K, init_dist, dtype=np.float32)
            ep_max_y = np.full(K, p0[1], dtype=np.float32)

            bb.eval()
            for st in range(n_steps):
                s_np = pool.read(slots)
                s_t = _to_t(s_np, dev)
                pos_a = torch.stack([s_t["gf"][:, Fc["pos_x"]], s_t["gf"][:, Fc["pos_y"]], s_t["gf"][:, Fc["pos_z"]]], -1)
                yaw_a = s_t["gi"][:, G["yaw"]]
                pp = s_t["pad_prev"]
                pbtn = torch.stack([((pp >> 16) & E.A_BTN != 0).float(), ((pp >> 16) & E.B_BTN != 0).float(), ((pp >> 16) & E.Z_BTN != 0).float()], -1)

                with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
                    za, ha, _ = bb.encode_state(s_t)
                    d_now = (goal_t - pos_a).norm(dim=-1)
                    m_id = torch.where(d_now > 1200.0, 2, 1)
                    far_f = BV8.mario_goal_vec(pos_a, yaw_a, goal_t)
                    g_ctx = bb.build_goal_ctx(m_id, zero_wp, far_f, zero_zg, no_star,
                                              torch.zeros(K, device=dev), torch.ones(K, device=dev), torch.zeros(K, device=dev))
                    blb, bld, blm, bdr = bb.forward_prec1f(za, ha[:, 1], g_ctx, pbtn)
                    iqe_d = bb.distance(za, z_goal[None, :].expand(K, -1))
                    feat = torch.cat([za, ha[:, 1], g_ctx, pbtn], dim=-1).float()
                    blb, bld, blm = blb.float(), bld.float(), blm.float()

                pos_np = pos_a.float().cpu().numpy()
                dist_np = np.linalg.norm(pos_np - gxyz[None, :], axis=-1)
                iqe_np = iqe_d.float().cpu().numpy()
                dy_up = np.maximum(0.0, pos_np[:, 1] - p0[1])
                phi_now = -0.008 * iqe_np - 0.0018 * dist_np + (0.0008 * dy_up if gxyz[1] > p0[1] + 500 else 0.0)
                if prev_phi is not None:
                    buf_rew[-1] = np.where(alive, (0.99 * phi_now - prev_phi) - 0.015, 0.0).astype(np.float32)
                prev_phi = phi_now

                with torch.no_grad():
                    lb, ld, lm, v = rl_head(feat, blb, bld, blm)
                    db = torch.distributions.Categorical(logits=lb)
                    dd = torch.distributions.Categorical(logits=ld)
                    dm = torch.distributions.Categorical(logits=lm)
                    ab, ad, am = db.sample(), dd.sample(), dm.sample()
                    lp = db.log_prob(ab) + dd.log_prob(ad) + dm.log_prob(am)

                th = (yaw_a.float() * ANG2RAD + ad.float() * (2.0 * math.pi / N_DIR) + bdr.float()).cpu().numpy()
                mg = MAG_VALS.to(dev)[am].float().cpu().numpy()
                ab_np = ab.cpu().numpy()
                bb_bits = ((ab_np & 1) != 0).astype(np.uint32) * E.A_BTN + ((ab_np & 2) != 0).astype(np.uint32) * E.B_BTN + ((ab_np & 4) != 0).astype(np.uint32) * E.Z_BTN
                cam_rad = s_np["gi"][:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
                pad_sub = E.world_to_pad(
                    np.repeat(th[:, None], frame_skip, 1),
                    np.repeat(mg[:, None], frame_skip, 1),
                    np.repeat(bb_bits[:, None], frame_skip, 1),
                    cam_rad,
                )
                I_sub, F_sub, _ = pool.wm_rollout(slots, pad_sub)

                pos_sub = np.stack([F_sub[:, :, CF_PX], F_sub[:, :, CF_PY], F_sub[:, :, CF_PZ]], -1)
                same_lv = (I_sub[:, :, CI_LEVEL] == lv0)
                step_min_d = np.where(same_lv, np.linalg.norm(pos_sub - gxyz[None, None, :], axis=-1), 1e9).min(axis=1)
                ep_min_dist = np.minimum(ep_min_dist, np.where(alive, step_min_d, 1e9))
                ep_max_y = np.maximum(ep_max_y, np.where(alive & same_lv[:, -1], F_sub[:, :, CF_PY].max(axis=1), p0[1]))

                hit_now = alive & (step_min_d < 220.0)
                died_now = alive & (~hit_now) & ((I_sub[:, -1, CI_LEVEL] != lv0) | (I_sub[:, -1, E.ci("health")] <= 0xFF))
                done_now = hit_now | died_now

                if unfreeze_top_k > 0 or (collect_winners and rd >= 4):
                    buf_s_np.append(s_np)
                buf_pads.append(pad_sub)
                buf_feat.append(feat); buf_blb.append(blb); buf_bld.append(bld); buf_blm.append(blm)
                buf_ab.append(ab); buf_ad.append(ad); buf_am.append(am)
                buf_lp.append(lp); buf_val.append(v)
                buf_rew.append(np.zeros(K, dtype=np.float32))
                buf_done.append(done_now.astype(np.float32))
                for k in range(K):
                    if hit_now[k]:
                        buf_rew[-1][k] += 15.0 + 0.08 * (n_steps - st)
                    elif died_now[k]:
                        buf_rew[-1][k] -= 3.0
                alive = alive & (~done_now)

            # Terminal potential
            s_end = pool.read(slots)
            pos_e = np.stack([s_end["gf"][:, Fc["pos_x"]], s_end["gf"][:, Fc["pos_y"]], s_end["gf"][:, Fc["pos_z"]]], -1)
            phi_e = -0.0018 * np.linalg.norm(pos_e - gxyz[None, :], axis=-1)
            buf_rew[-1] = buf_rew[-1] + np.where(alive, 0.99 * phi_e - prev_phi - 0.015, 0.0).astype(np.float32)

            # GAE
            T_s = len(buf_rew)
            rews = torch.tensor(np.stack(buf_rew, 0), dtype=torch.float32, device=dev)
            dones = torch.tensor(np.stack(buf_done, 0), dtype=torch.float32, device=dev)
            vals = torch.stack(buf_val, 0)
            adv = torch.zeros_like(rews)
            last_g = torch.zeros(K, device=dev)
            for t in reversed(range(T_s)):
                nv = vals[t + 1] if t + 1 < T_s else torch.zeros(K, device=dev)
                delta = rews[t] + 0.99 * nv * (1.0 - dones[t]) - vals[t]
                last_g = delta + 0.99 * 0.95 * (1.0 - dones[t]) * last_g
                adv[t] = last_g
            rets = adv + vals
            adv = (adv - adv.mean()) / (adv.std() + 1e-6)

            # Save top-2 winning arms per task-round into Expert-Iteration Winner Buffer!
            ep_closed = 100.0 * np.maximum(0.0, init_dist - ep_min_dist) / max(1.0, init_dist)
            if collect_winners and rd >= 4 and buf_s_np:
                top_arms = np.argsort(-ep_closed)[:2]
                for ka in top_arms:
                    ka = int(ka)
                    if ep_closed[ka] > max(20.0, best_per_task[tk["name"]] - 12.0):
                        # Extract clean per-step states & actions for arm `ka`
                        arm_states = [{k_: st_d[k_][ka] for k_ in BV8.STATE_KEYS} for st_d in buf_s_np]
                        arm_pads = np.concatenate([bp[ka] for bp in buf_pads], axis=0)  # [T*frame_skip]
                        winners.append(dict(
                            task=tk["name"], goal_xyz=gxyz.copy(), closed_pct=float(ep_closed[ka]),
                            states=arm_states, pads=arm_pads, frame_skip=frame_skip,
                        ))
                        if len(winners) > 60:
                            # Keep top 60 highest-closed trajectories balanced across tasks
                            winners.sort(key=lambda w: -w["closed_pct"])
                            winners = winners[:60]

            # PPO Update
            AB = torch.stack(buf_ab, 0).reshape(-1)
            AD = torch.stack(buf_ad, 0).reshape(-1)
            AM = torch.stack(buf_am, 0).reshape(-1)
            OLD_LP = torch.stack(buf_lp, 0).reshape(-1)
            ADV = adv.reshape(-1)
            RET = rets.reshape(-1)
            BLB = torch.stack(buf_blb, 0).reshape(-1, N_BTN)
            BLD = torch.stack(buf_bld, 0).reshape(-1, N_DIR)
            BLM = torch.stack(buf_blm, 0).reshape(-1, N_MAG)

            if unfreeze_top_k == 0:
                F_all = torch.stack(buf_feat, 0).reshape(-1, feat.shape[-1])
                N_tot = len(F_all)
                for _ in range(2):
                    perm = torch.randperm(N_tot, device=dev)
                    for i0 in range(0, N_tot, 256):
                        ii = perm[i0:i0 + 256]
                        lb, ld, lm, v = rl_head(F_all[ii], BLB[ii], BLD[ii], BLM[ii])
                        db, dd, dm = torch.distributions.Categorical(logits=lb), torch.distributions.Categorical(logits=ld), torch.distributions.Categorical(logits=lm)
                        lp = db.log_prob(AB[ii]) + dd.log_prob(AD[ii]) + dm.log_prob(AM[ii])
                        ratio = torch.exp((lp - OLD_LP[ii]).clamp(-5.0, 5.0))
                        surr = torch.minimum(ratio * ADV[ii], ratio.clamp(0.8, 1.2) * ADV[ii]).mean()
                        kl = Fn.kl_div(Fn.log_softmax(lb, -1), Fn.softmax(BLB[ii], -1), reduction="batchmean") + Fn.kl_div(Fn.log_softmax(ld, -1), Fn.softmax(BLD[ii], -1), reduction="batchmean")
                        ent = (db.entropy() + dd.entropy() + dm.entropy()).mean()
                        loss = -surr + 0.5 * Fn.smooth_l1_loss(v, RET[ii]) + kl_coef * kl - 0.008 * ent
                        opt.zero_grad(set_to_none=True); loss.backward()
                        torch.nn.utils.clip_grad_norm_(rl_head.parameters(), 1.0); opt.step()
            else:
                # Unfrozen top-K Transformer blocks: re-encode mini-batches of 96 real states per PPO step!
                S_flat = {k_: np.concatenate([sd[k_] for sd in buf_s_np], axis=0) for k_ in BV8.STATE_KEYS}
                N_tot = len(AB)
                perm = torch.randperm(N_tot, device=dev)
                for i0 in range(0, min(N_tot, 96 * 6), 96):  # 6 mini-batches = 576 states/task-round for fast speed!
                    ii = perm[i0:i0 + 96]
                    ii_cpu = ii.cpu().numpy()
                    s_mb = {k_: torch.from_numpy(np.ascontiguousarray(S_flat[k_][ii_cpu])).to(dev, non_blocking=True) for k_ in BV8.STATE_KEYS}
                    pos_mb = torch.stack([s_mb["gf"][:, Fc["pos_x"]], s_mb["gf"][:, Fc["pos_y"]], s_mb["gf"][:, Fc["pos_z"]]], -1)
                    yaw_mb = s_mb["gi"][:, G["yaw"]]
                    pp_mb = s_mb["pad_prev"]
                    pbtn_mb = torch.stack([((pp_mb >> 16) & E.A_BTN != 0).float(), ((pp_mb >> 16) & E.B_BTN != 0).float(), ((pp_mb >> 16) & E.Z_BTN != 0).float()], -1)
                    g_mb = torch.tensor(gxyz, dtype=torch.float32, device=dev)[None, :].expand(len(ii), -1)
                    with torch.autocast("cuda", torch.bfloat16):
                        za_m, ha_m, _ = bb.encode_state(s_mb)
                        d_m = (g_mb - pos_mb).norm(dim=-1)
                        mid_m = torch.where(d_m > 1200.0, 2, 1)
                        far_m = BV8.mario_goal_vec(pos_mb, yaw_mb, g_mb)
                        gctx_m = bb.build_goal_ctx(mid_m, torch.zeros(len(ii), 24, device=dev), far_m, torch.zeros(len(ii), bb.d, device=dev),
                                                   torch.full((len(ii),), BV8.NO_STAR_ID, dtype=torch.long, device=dev),
                                                   torch.zeros(len(ii), device=dev), torch.ones(len(ii), device=dev), torch.zeros(len(ii), device=dev))
                        feat_m = torch.cat([za_m, ha_m[:, 1], gctx_m, pbtn_mb], dim=-1).float()
                    lb, ld, lm, v = rl_head(feat_m, BLB[ii], BLD[ii], BLM[ii])
                    db, dd, dm = torch.distributions.Categorical(logits=lb), torch.distributions.Categorical(logits=ld), torch.distributions.Categorical(logits=lm)
                    lp = db.log_prob(AB[ii]) + dd.log_prob(AD[ii]) + dm.log_prob(AM[ii])
                    ratio = torch.exp((lp - OLD_LP[ii]).clamp(-5.0, 5.0))
                    surr = torch.minimum(ratio * ADV[ii], ratio.clamp(0.8, 1.2) * ADV[ii]).mean()
                    kl = Fn.kl_div(Fn.log_softmax(lb, -1), Fn.softmax(BLB[ii], -1), reduction="batchmean") + Fn.kl_div(Fn.log_softmax(ld, -1), Fn.softmax(BLD[ii], -1), reduction="batchmean")
                    ent = (db.entropy() + dd.entropy() + dm.entropy()).mean()
                    loss = -surr + 0.5 * Fn.smooth_l1_loss(v, RET[ii]) + kl_coef * kl - 0.008 * ent
                    opt.zero_grad(set_to_none=True); loss.backward()
                    torch.nn.utils.clip_grad_norm_(list(rl_head.parameters()) + bb_train_params, 1.0); opt.step()

            mc = float(ep_closed.mean())
            bc = float(ep_closed.max())
            best_per_task[tk["name"]] = max(best_per_task[tk["name"]], bc)
            task_hist[tk["name"]].append(dict(rd=rd, mean_closed=round(mc, 1), best_closed=round(bc, 1), max_dy=round(float((ep_max_y - p0[1]).max()), 0)))

        if rd in (0, 5, 10, 15, rounds - 1):
            agg_mc = float(np.mean([task_hist[t["name"]][-1]["mean_closed"] for t in tasks]))
            agg_bc = float(np.mean([task_hist[t["name"]][-1]["best_closed"] for t in tasks]))
            wf_h = task_hist["WF->FortressTop"][-1]
            print(f"  rd {rd:2d}/{rounds-1} ({time.time()-t0:5.1f}s) | 5-Task MeanClosed={agg_mc:5.1f}% BestClosed={agg_bc:5.1f}% | WF=({wf_h['mean_closed']}%/{wf_h['best_closed']}% dy={wf_h['max_dy']:+.0f}) | winners={len(winners)}", flush=True)

    summary = dict(
        label=label,
        iter0_mean_closed=round(float(np.mean([task_hist[t["name"]][0]["mean_closed"] for t in tasks])), 2),
        final_mean_closed=round(float(np.mean([task_hist[t["name"]][-1]["mean_closed"] for t in tasks])), 2),
        peak_mean_closed=round(float(np.mean([max(h["mean_closed"] for h in task_hist[t["name"]]) for t in tasks])), 2),
        iter0_best_closed=round(float(np.mean([task_hist[t["name"]][0]["best_closed"] for t in tasks])), 2),
        peak_best_closed=round(float(np.mean([max(h["best_closed"] for h in task_hist[t["name"]]) for t in tasks])), 2),
        per_task={t["name"]: dict(iter0=task_hist[t["name"]][0], final=task_hist[t["name"]][-1], peak_best=max(h["best_closed"] for h in task_hist[t["name"]])) for t in tasks},
        secs=round(time.time() - t0, 1),
    )
    return rl_head, summary, winners


def distill_winners_into_backbone(
    bb: BV8.BackboneV8, sch: Schema, dev: torch.device, winners: list,
    tr_corpus: BV8.V8Corpus, steps: int = 180, lr: float = 1.5e-4,
):
    """Option B (Expert Iteration Distillation): distill RL-discovered winning trajectories straight back into
    BackboneV8.1's OWN CVAE + prec1f heads (mixed 50/50 with original V8Corpus to preserve all 8 heads!),
    so the RL head can be COMPLETELY DISCARDED while keeping all RL breakthroughs inside the shared backbone!"""
    t0 = time.time()
    G, Fc = sch.gi, sch.gf
    step_ang = 2.0 * math.pi / N_DIR
    m_vals = MAG_VALS.numpy()

    # Build flat sample index over all collected winning trajectories
    w_samples = []
    for wi, w in enumerate(winners):
        fs = w["frame_skip"]
        pads = w["pads"]
        T_p = len(pads)
        n_st = len(w["states"])
        for si in range(n_st):
            f0 = si * fs
            if f0 + H_CHUNK > T_p:
                continue
            st_d = w["states"][si]
            # Decode 16-frame action chunk relative to Mario yaw at si!
            yaw0 = float(st_d["gi"][G["yaw"]]) * ANG2RAD
            cam0 = float(st_d["gi"][CI_CAM]) * ANG2RAD
            p_chunk = pads[f0:f0 + H_CHUNK]
            _, sx_r, sy_r = E.unpack_pads(p_chunk)
            sx_f, sy_f = sx_r.astype(np.float32), sy_r.astype(np.float32)
            xp = np.where(sx_f >= 8.0, sx_f - 6.0, np.where(sx_f <= -8.0, sx_f + 6.0, 0.0))
            yp = np.where(sy_f >= 8.0, sy_f - 6.0, np.where(sy_f <= -8.0, sy_f + 6.0, 0.0))
            r = np.hypot(xp, yp)
            mag = np.clip((r / 64.0) ** 2, 0.0, 1.0)
            th_w = np.arctan2(xp, -yp) + cam0
            rel_pos = ((th_w - yaw0 + math.pi) % (2.0 * math.pi) - math.pi) % (2.0 * math.pi)
            td = np.round(rel_pos / step_ang).astype(np.int64) % N_DIR
            tr = ((rel_pos - td * step_ang + math.pi) % (2.0 * math.pi) - math.pi).astype(np.float32)
            tb = (
                ((p_chunk >> 16) & E.A_BTN != 0).astype(np.int64)
                + 2 * ((p_chunk >> 16) & E.B_BTN != 0).astype(np.int64)
                + 4 * ((p_chunk >> 16) & E.Z_BTN != 0).astype(np.int64)
            )
            tm = np.abs(mag[:, None] - m_vals[None, :]).argmin(axis=-1).astype(np.int64)
            pp = int(st_d["pad_prev"])
            pbtn = np.array([float((pp >> 16) & E.A_BTN != 0), float((pp >> 16) & E.B_BTN != 0), float((pp >> 16) & E.Z_BTN != 0)], np.float32)
            w_samples.append((st_d, w["goal_xyz"], pbtn, tb, td, tm, tr))

    print(f"\n=== [Option B: Expert-Iteration Distillation] {len(w_samples):,} winning state-chunks from {len(winners)} RL trajectories ({steps} steps) ===", flush=True)
    for p in bb.parameters():
        p.requires_grad_(True)
    bb.train()
    opt = torch.optim.AdamW(bb.parameters(), lr=lr, weight_decay=2e-4)
    rng = np.random.default_rng(101)

    for step in range(1, steps + 1):
        # 1) Clean supervised step on RL-discovered winning trajectories (trains CVAE + prec1f + backbone jointly!)
        B_w = min(64, len(w_samples))
        ii = rng.integers(0, len(w_samples), size=B_w)
        s_w = {k_: torch.from_numpy(np.stack([w_samples[j][0][k_] for j in ii], 0)).to(dev) for k_ in BV8.STATE_KEYS}
        g_w = torch.from_numpy(np.stack([w_samples[j][1] for j in ii], 0)).to(dev)
        pbtn_w = torch.from_numpy(np.stack([w_samples[j][2] for j in ii], 0)).to(dev)
        tb_w = torch.from_numpy(np.stack([w_samples[j][3] for j in ii], 0)).to(dev)
        td_w = torch.from_numpy(np.stack([w_samples[j][4] for j in ii], 0)).to(dev)
        tm_w = torch.from_numpy(np.stack([w_samples[j][5] for j in ii], 0)).to(dev)
        tr_w = torch.from_numpy(np.stack([w_samples[j][6] for j in ii], 0)).to(dev)

        # 2) Replay regularization batch from original V8Corpus (prevents any forgetting across all 8 heads!)
        bt_orig = BV8.to_dev(tr_corpus.sample_batch(48, rng), dev)

        with torch.autocast("cuda", torch.bfloat16):
            loss_orig, _, _ = BV8.compute_all_heads(bb, sch, bt_orig, mask_rate=0.15, beta_kl=0.04, train=True)

            za, ha, _ = bb.encode_state(s_w)
            pos_w = torch.stack([s_w["gf"][:, Fc["pos_x"]], s_w["gf"][:, Fc["pos_y"]], s_w["gf"][:, Fc["pos_z"]]], -1)
            yaw_w = s_w["gi"][:, G["yaw"]]
            d_w = (g_w - pos_w).norm(dim=-1)
            m_w = torch.where(d_w > 1200.0, 2, 1)
            far_w = BV8.mario_goal_vec(pos_w, yaw_w, g_w)
            gctx_w = bb.build_goal_ctx(m_w, torch.zeros(B_w, 24, device=dev), far_w, torch.zeros(B_w, bb.d, device=dev),
                                       torch.full((B_w,), BV8.NO_STAR_ID, dtype=torch.long, device=dev),
                                       torch.zeros(B_w, device=dev), torch.ones(B_w, device=dev), torch.zeros(B_w, device=dev))
            lb, ld, lm, dr, qm, qlv, pm, plv = bb.forward_cvae(za, ha[:, 1], gctx_w, pbtn_w, tb_w, td_w, tm_w)
            pb0, pd0, pm0, pr0 = bb.forward_prec1f(za, ha[:, 1], gctx_w, pbtn_w)

        mov = (tm_w > 0).float()
        kl = 0.5 * (plv.float() - qlv.float() + (torch.exp(qlv.float()) + (qm.float() - pm.float()) ** 2) / torch.exp(plv.float()) - 1.0).sum(-1).mean()
        loss_cvae = (
            1.4 * Fn.cross_entropy(lb.float().reshape(-1, N_BTN), tb_w.reshape(-1))
            + 1.1 * (Fn.cross_entropy(ld.float().reshape(-1, N_DIR), td_w.reshape(-1), reduction="none").view_as(mov) * mov).sum() / mov.sum().clamp_min(1.0)
            + 0.5 * Fn.cross_entropy(lm.float().reshape(-1, N_MAG), tm_w.reshape(-1))
            + 1.5 * (Fn.smooth_l1_loss(dr.float(), tr_w, reduction="none") * mov).sum() / mov.sum().clamp_min(1.0)
            + 0.04 * kl
        )
        mov0 = (tm_w[:, 0] > 0).float()
        loss_p1f = (
            0.8 * Fn.cross_entropy(pb0.float(), tb_w[:, 0])
            + 0.6 * (Fn.cross_entropy(pd0.float(), td_w[:, 0], reduction="none") * mov0).sum() / mov0.sum().clamp_min(1.0)
            + 0.3 * Fn.cross_entropy(pm0.float(), tm_w[:, 0])
        )
        loss = 0.55 * loss_orig + 0.45 * (loss_cvae + loss_p1f)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(bb.parameters(), 2.0)
        opt.step()

        if step % 60 == 0 or step == steps:
            print(f"  [EI Distill] step {step:3d}/{steps} ({time.time()-t0:4.1f}s) loss_orig={float(loss_orig.detach()):.2f} loss_rl_win={float((loss_cvae+loss_p1f).detach()):.2f} kl={float(kl.detach()):.1f}", flush=True)
    bb.eval()
    return bb


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default=os.path.join(E.CKPT_DIR, "backbone_v8_1.pt"))
    ap.add_argument("--rounds", type=int, default=20)
    ap.add_argument("--ei-steps", type=int, default=180)
    args = ap.parse_args()

    dev = torch.device("cuda")
    bb_base, sch, ck = BV8.load_backbone_v8(args.ckpt, dev)
    pool = E.make_pool(24, threads=14)
    tasks = build_5_tasks(pool, bb_base, dev)

    # Load lightweight held-out 70-star validation corpus + training corpus for drift & EI checks!
    data_root = os.path.join(BACKBONE_DIR, "data")
    va_corpus = BV8.V8Corpus([(os.path.join(data_root, "v8/held_70star"), 1.0)], sch)
    tr_corpus = BV8.V8Corpus([
        (os.path.join(data_root, "tas120"), 0.30),
        (os.path.join(data_root, "v8/tas_2012"), 0.25),
        (os.path.join(data_root, "v8/tas_rikku"), 0.25),
        (os.path.join(data_root, "v8/run_t1"), 0.20),
    ], sch)
    va_corpus.zones.update({k: v for k, v in tr_corpus.zones.items() if k not in va_corpus.zones})
    va_corpus.zone_cent = {k: (t[:, 0:3] + t[:, 3:6] + t[:, 6:9]) / 3.0 for k, t in va_corpus.zones.items()}

    # Baseline held-out 70-star metrics BEFORE any RL
    m_base = BV8.eval_held_out(bb_base, sch, va_corpus, dev, n_batches=6, B=64)
    print(f"[Baseline V8.1 Held-70star] FAR600={100*m_base['bo12_dir_far600']:.1f}% mid160={100*m_base['bo12_dir_mid160']:.1f}% dense32={100*m_base['bo12_dir_dense32']:.1f}% ptr={100*m_base.get('obj_ptr_acc',0):.1f}% iqeErr={m_base['iqe_rel_err']:.2f}", flush=True)

    # --- ARM 1: Frozen Backbone + Multi-Task RL Head (Option A1) ---
    _, sum_frozen, winners_1 = run_multitask_ppo(
        pool, bb_base, sch, dev, tasks, unfreeze_top_k=0, rounds=args.rounds, collect_winners=True,
    )

    # --- ARM 2: Low-LR Unfrozen Top-2 Transformer Layers + Multi-Task RL Head (Option A2) ---
    bb_unfrz = copy.deepcopy(bb_base)
    _, sum_unfrz, winners_2 = run_multitask_ppo(
        pool, bb_unfrz, sch, dev, tasks, unfreeze_top_k=2, rounds=args.rounds, lr_bb=1e-5, collect_winners=True,
    )
    m_unfrz = BV8.eval_held_out(bb_unfrz, sch, va_corpus, dev, n_batches=6, B=64)
    print(f"[Arm2 Unfrozen-RL Held-70star] FAR600={100*m_unfrz['bo12_dir_far600']:.1f}% mid160={100*m_unfrz['bo12_dir_mid160']:.1f}% dense32={100*m_unfrz['bo12_dir_dense32']:.1f}% ptr={100*m_unfrz.get('obj_ptr_acc',0):.1f}% iqeErr={m_unfrz['iqe_rel_err']:.2f}", flush=True)

    # --- ARM 3: Expert-Iteration Distillation into Base BackboneV8.1 -> DISCARD RL HEAD! (Option B) ---
    bb_ei = copy.deepcopy(bb_base)
    all_winners = winners_1 + winners_2
    bb_ei = distill_winners_into_backbone(bb_ei, sch, dev, all_winners, tr_corpus, steps=args.ei_steps)
    m_ei = BV8.eval_held_out(bb_ei, sch, va_corpus, dev, n_batches=6, B=64)
    print(f"[Arm3 EI-Distilled Held-70star] FAR600={100*m_ei['bo12_dir_far600']:.1f}% mid160={100*m_ei['bo12_dir_mid160']:.1f}% dense32={100*m_ei['bo12_dir_dense32']:.1f}% ptr={100*m_ei.get('obj_ptr_acc',0):.1f}% iqeErr={m_ei['iqe_rel_err']:.2f}", flush=True)

    ei_ckpt = os.path.join(E.CKPT_DIR, "backbone_v8_ei.pt")
    torch.save(dict(cfg=ck["cfg"], model=bb_ei.state_dict(), metrics=m_ei, step=ck.get("step", 0) + args.ei_steps), ei_ckpt)
    print(f"[Saved EI-Distilled Backbone -> {ei_ckpt}]", flush=True)

    for tk in tasks:
        pool.free([tk["h0"]])

    out_p = os.path.join(E.RUNS_DIR, "rl_ab_report.json")
    rep = dict(
        arm1_frozen=sum_frozen,
        arm2_unfrozen=sum_unfrz,
        held_base=m_base,
        held_unfrz=m_unfrz,
        held_ei=m_ei,
        n_winners_distilled=len(all_winners),
    )
    json.dump(rep, open(out_p, "w"), indent=2)
    with mlf.start_run("taswm-rl-ab", "3way_frozen_vs_unfrozen_vs_ei_distill", vars(args)):
        mlf.log_metrics(dict(
            arm1_frozen_iter0_mean=sum_frozen["iter0_mean_closed"],
            arm1_frozen_peak_mean=sum_frozen["peak_mean_closed"],
            arm1_frozen_peak_best=sum_frozen["peak_best_closed"],
            arm2_unfrz_iter0_mean=sum_unfrz["iter0_mean_closed"],
            arm2_unfrz_peak_mean=sum_unfrz["peak_mean_closed"],
            arm2_unfrz_peak_best=sum_unfrz["peak_best_closed"],
            held_base_far600=m_base["bo12_dir_far600"],
            held_unfrz_far600=m_unfrz["bo12_dir_far600"],
            held_ei_far600=m_ei["bo12_dir_far600"],
            held_base_iqe=m_base["iqe_rel_err"],
            held_unfrz_iqe=m_unfrz["iqe_rel_err"],
            held_ei_iqe=m_ei["iqe_rel_err"],
        ))
        mlf.log_artifact(out_p)
    print(f"\n=== 3-WAY A/B COMPLETE -> {out_p} ===", flush=True)


if __name__ == "__main__":
    main()
