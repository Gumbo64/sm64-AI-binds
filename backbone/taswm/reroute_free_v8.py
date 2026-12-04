"""Reroute-Free-V8: Pure Reference-Free IQE Quasimetric + 600f Subgoal Real-SM64 Rerouter (NO ref_pos curve!).

Breaks out of unoptimized-movie local minima completely:
  - Uses ZERO intermediate reference waypoints (`ref_pos` is NEVER fed to the model or frontier!)
  - Pure Coarse Spatial + Milestone Entropy Frontier: `(level, area, grounded, x//300, y//200, z//300, red_coins, holding, save_flags)`
  - Priority scored by `BackboneV8.1`'s **IQE Quasimetric** `d(z(s), z_goal)` & `d_star(z(s), star_id)` + low-visit novelty!
  - Expands frontier nodes with long-horizon **192-320f** real-SM64 rollouts across 3 reference-free `BackboneV8.1` modes:
      1. Hierarchical 4-Mode Subgoal Mixture (`H_sub in {150, 300}f` — proposes genuinely alternate wall-detour routes!)
      2. Direct `FAR600` Goal Mode (raw distant `goal_xyz` only)
      3. Pure `GOAL_STATE(z_g) + STAR_ID` Mode (ZERO xyz — purely driven by 64 objects + 128 tris + milestone ID!)
  - Every claimed speedup MUST pass independent **Zero-Trust Power-On Milestone Auditing** (`audit_speedup` from frame 0)!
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

from sm64bb.data import KEY_GOAL, N_GOALS
from sm64bb.model import unsymlog_t

import backbone_v8 as BV8
import env as E
import mlf
from warpweave import (
    CI_ACTION, CI_AREA, CI_CAM, CI_CS0, CI_CS_END, CI_CTRL, CI_KEYS, CI_LEVEL, CI_PMODE, CI_SAVE, CI_STARS, CI_YAW,
    CF_PX, CF_PY, CF_PZ,
    find_goal_frame, make_goal_spec,
)
from warpweave_v3 import CI_HOLDING, CI_RED_COINS
from wr_recreate import segment_tas_stars
from wr_reroute_v8 import act_aware_cushion
from wr_speedup_stitch import audit_speedup

ANG2RAD = 2.0 * math.pi / 65536.0


def _to_t(s_np: dict, dev: torch.device) -> dict:
    return {k: torch.from_numpy(np.ascontiguousarray(s_np[k])).to(dev, non_blocking=True) for k in BV8.STATE_KEYS}


def infer_star_id(I_start: np.ndarray, I_end: np.ndarray) -> int:
    """Detect which star / key / cap-switch milestone ID (`0..N_MILESTONES-1`) this segment earns."""
    cs0 = I_start[CI_CS0:CI_CS_END].astype(np.int32)
    cs1 = I_end[CI_CS0:CI_CS_END].astype(np.int32)
    diff = (cs1 & ~cs0) & 0x7F
    nz = np.nonzero(diff)[0]
    if len(nz) > 0:
        c = int(nz[0])
        m = int(diff[c])
        for b in range(7):
            if (m >> b) & 1:
                return (c + 1) * 8 + b
    df = int(I_end[CI_SAVE]) & ~int(I_start[CI_SAVE])
    for b in range(7):
        if (df >> (24 + b)) & 1:
            return b
    for bi, bit in enumerate(BV8.SAVE_CAP_BITS):
        if (df >> bit) & 1:
            return N_GOALS + bi
    if int(I_end[CI_KEYS]) > int(I_start[CI_KEYS]):
        return KEY_GOAL + min(2, int(I_end[CI_KEYS]))
    return BV8.NO_STAR_ID


@torch.no_grad()
def rollout_ref_free_v8(
    pool, model: BV8.BackboneV8, sch, dev: torch.device,
    h_start, I_start, F_start,
    goal_xyz: np.ndarray, z_goal: torch.Tensor, star_id: int,
    mode: str = "subgoal", K: int = 24, n_chunks: int = 12, exec_steps: int = 16,
    z_scale: float = 1.45,
):
    """Run K parallel LONG-HORIZON (192-320f) reference-free rollouts directly in REAL SM64!"""
    G, Fc = sch.gi, sch.gf
    slots = list(range(K))
    pool.load(slots, [h_start] * K)
    H_tot = n_chunks * exec_steps
    pads_out = np.zeros((K, H_tot), dtype=np.uint32)
    Is_out = np.zeros((K, H_tot, len(I_start)), dtype=I_start.dtype)
    Fs_out = np.zeros((K, H_tot, len(F_start)), dtype=F_start.dtype)

    goal_t = torch.tensor(goal_xyz, dtype=torch.float32, device=dev)
    zero_wp = torch.zeros(K, 24, dtype=torch.float32, device=dev)
    zero_far = torch.zeros(K, 12, dtype=torch.float32, device=dev)
    zero_zg = torch.zeros(K, model.d, dtype=torch.float32, device=dev)
    zg_k = z_goal[None, :].expand(K, -1)
    star_k = torch.full((K,), star_id, dtype=torch.long, device=dev)
    no_star = torch.full((K,), BV8.NO_STAR_ID, dtype=torch.long, device=dev)

    active_target = goal_t[None, :].expand(K, -1).clone()
    sub_arm = torch.arange(K, device=dev) % BV8.SUB_M

    for ci in range(n_chunks):
        s_np = pool.read(slots)
        s_t = _to_t(s_np, dev)
        pos_a = torch.stack([s_t["gf"][:, Fc["pos_x"]], s_t["gf"][:, Fc["pos_y"]], s_t["gf"][:, Fc["pos_z"]]], -1)
        yaw_a = s_t["gi"][:, G["yaw"]]
        pp = s_t["pad_prev"]
        pbtn = torch.stack([((pp >> 16) & E.A_BTN != 0).float(), ((pp >> 16) & E.B_BTN != 0).float(), ((pp >> 16) & E.Z_BTN != 0).float()], -1)

        with torch.autocast("cuda", torch.bfloat16):
            za, ha, _ = model.encode_state(s_t)

            if mode == "subgoal" and (ci % 6 == 0):
                far_full = BV8.mario_goal_vec(pos_a, yaw_a, goal_t[None, :].expand(K, -1))
                m2 = torch.full((K,), 2, dtype=torch.long, device=dev)
                g_ctx_far = model.build_goal_ctx(m2, zero_wp, far_full, zero_zg, star_k,
                                                 torch.zeros(K, device=dev), torch.ones(K, device=dev), torch.zeros(K, device=dev))
                h_idx = torch.where(torch.arange(K, device=dev) < K // 2, 2, 3)  # 150f & 300f subgoals!
                _, smu, sls, _ = model.predict_subgoal(za, g_ctx_far, h_idx)
                mu_sel = smu[torch.arange(K, device=dev), sub_arm]
                sd_sel = sls[torch.arange(K, device=dev), sub_arm].exp()
                cand_t = pos_a + unsymlog_t(mu_sel + 0.55 * sd_sel * torch.randn_like(mu_sel)) * 1000.0
                d_to_g = (goal_t[None, :] - pos_a).norm(dim=-1)
                use_true = (d_to_g < 750.0) | (torch.arange(K, device=dev) < 4)
                active_target = torch.where(use_true[:, None], goal_t[None, :].expand(K, -1), cand_t)

            if mode == "state_star":
                m3 = torch.full((K,), 3, dtype=torch.long, device=dev)
                g_ctx = model.build_goal_ctx(m3, zero_wp, zero_far, zg_k, star_k,
                                             torch.zeros(K, device=dev), torch.zeros(K, device=dev), torch.ones(K, device=dev))
            else:
                tgt = active_target if mode == "subgoal" else goal_t[None, :].expand(K, -1)
                d_now = (tgt - pos_a).norm(dim=-1)
                m_id = torch.where(d_now > 1200.0, 2, 1)
                far_f = BV8.mario_goal_vec(pos_a, yaw_a, tgt)
                st_in = torch.where(m_id == 2, star_k, no_star)
                g_ctx = model.build_goal_ctx(m_id, zero_wp, far_f, zero_zg, st_in,
                                             torch.zeros(K, device=dev), torch.ones(K, device=dev), torch.zeros(K, device=dev))

            th_t, mg_t, btn_t = model.sample_chunks_from_enc(
                za, ha[:, 1], yaw_a, g_ctx, pbtn, z_scale=z_scale, temp_btn=0.40, temp_dir=0.40, n_mean_first=2,
            )

        th_np, mg_np, btn_np = th_t[:, :exec_steps].float().cpu().numpy(), mg_t[:, :exec_steps].float().cpu().numpy(), btn_t[:, :exec_steps].float().cpu().numpy()
        btn_bits = (btn_np[:, :, 0] > 0.5).astype(np.uint32) * E.A_BTN + (btn_np[:, :, 1] > 0.5).astype(np.uint32) * E.B_BTN + (btn_np[:, :, 2] > 0.5).astype(np.uint32) * E.Z_BTN
        t_base = ci * exec_steps
        half = exec_steps // 2
        I_cur = s_np["gi"]
        for s0, s1 in ((0, half), (half, exec_steps)):
            cam_rad = I_cur[:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
            pad_sub = E.world_to_pad(th_np[:, s0:s1], mg_np[:, s0:s1], btn_bits[:, s0:s1], cam_rad)
            I_sub, F_sub, _ = pool.wm_rollout(slots, pad_sub)
            pads_out[:, t_base + s0:t_base + s1] = pad_sub
            Is_out[:, t_base + s0:t_base + s1] = I_sub
            Fs_out[:, t_base + s0:t_base + s1] = F_sub
            I_cur = I_sub[:, -1]

    return pads_out, Is_out, Fs_out


@torch.no_grad()
def rollout_ref_free_prec1f(
    pool, model: BV8.BackboneV8, sch, dev: torch.device,
    h_start, I_start, F_start,
    goal_xyz: np.ndarray, star_id: int,
    K: int = 24, H_tot: int = 64,
):
    """Final-<350u Precision Closer: half arms run BackboneV8.1's 1-Frame Precision Head aimed at `goal_xyz`
    (ZERO ref_pos!), half arms run direct jump/dive/walk-into-star/painting approach shots!"""
    G, Fc = sch.gi, sch.gf
    slots = list(range(K))
    pool.load(slots, [h_start] * K)
    pads_out = np.zeros((K, H_tot), dtype=np.uint32)
    Is_out = np.zeros((K, H_tot, len(I_start)), dtype=I_start.dtype)
    Fs_out = np.zeros((K, H_tot, len(F_start)), dtype=F_start.dtype)

    n_v8 = K // 2
    goal_t = torch.tensor(goal_xyz, dtype=torch.float32, device=dev)[None, :].expand(n_v8, -1)
    zero_wp = torch.zeros(n_v8, 24, dtype=torch.float32, device=dev)
    zero_zg = torch.zeros(n_v8, model.d, dtype=torch.float32, device=dev)
    star_k = torch.full((n_v8,), star_id, dtype=torch.long, device=dev)
    rng = np.random.default_rng(int(I_start[CI_ACTION]) & 0xFFFF)

    # Pre-assign clean approach archetypes for the second half (direct run, jump, double-jump, dive, backflip/sideflip!)
    ang_j = rng.uniform(-0.35, 0.35, size=K - n_v8).astype(np.float32)
    jump_start = rng.integers(0, 18, size=K - n_v8)
    jump_type = np.arange(K - n_v8) % 4  # 0=run+A, 1=jump+dive, 2=pure walk/run, 3=high jump+Z

    for t in range(0, H_tot, 2):
        s_np = pool.read(slots)
        # 1) First n_v8 arms: BackboneV8.1 1-Frame Precision Head (Mode 1 single goal_xyz, ZERO ref_pos!)
        s_sub = {k: torch.from_numpy(np.ascontiguousarray(s_np[k][:n_v8])).to(dev, non_blocking=True) for k in BV8.STATE_KEYS}
        pos_a = torch.stack([s_sub["gf"][:, Fc["pos_x"]], s_sub["gf"][:, Fc["pos_y"]], s_sub["gf"][:, Fc["pos_z"]]], -1)
        yaw_a = s_sub["gi"][:, G["yaw"]]
        pp = s_sub["pad_prev"]
        pbtn = torch.stack([((pp >> 16) & E.A_BTN != 0).float(), ((pp >> 16) & E.B_BTN != 0).float(), ((pp >> 16) & E.Z_BTN != 0).float()], -1)
        with torch.autocast("cuda", torch.bfloat16):
            za, ha, _ = model.encode_state(s_sub)
            far_f = BV8.mario_goal_vec(pos_a, yaw_a, goal_t)
            g_ctx = model.build_goal_ctx(torch.ones(n_v8, dtype=torch.long, device=dev), zero_wp, far_f, zero_zg, star_k,
                                         torch.zeros(n_v8, device=dev), torch.ones(n_v8, device=dev), torch.zeros(n_v8, device=dev))
            th1, mg1, btn1 = model.sample_step1f_from_enc(za, ha[:, 1], yaw_a, g_ctx, pbtn, temp_btn=0.45, temp_dir=0.35, n_greedy=2)
        th_v8 = th1.float().cpu().numpy()
        mg_v8 = mg1.float().cpu().numpy()
        btn_v8 = btn1.float().cpu().numpy()
        bb_v8 = (btn_v8[:, 0] > 0.5).astype(np.uint32) * E.A_BTN + (btn_v8[:, 1] > 0.5).astype(np.uint32) * E.B_BTN + (btn_v8[:, 2] > 0.5).astype(np.uint32) * E.Z_BTN

        # 2) Second half: direct closed-loop goal-heading approach shots (converts 75u star / 101u painting into immediate grab!)
        gf_rest = s_np["gf"][n_v8:]
        dx = goal_xyz[0] - gf_rest[:, Fc["pos_x"]]
        dy = goal_xyz[1] - gf_rest[:, Fc["pos_y"]]
        dz = goal_xyz[2] - gf_rest[:, Fc["pos_z"]]
        th_dir = np.arctan2(dx, dz).astype(np.float32) + ang_j
        mg_dir = np.ones(K - n_v8, dtype=np.float32)
        bb_dir = np.zeros(K - n_v8, dtype=np.uint32)
        for j in range(K - n_v8):
            jt = int(jump_type[j])
            js = int(jump_start[j])
            if jt == 0 and (js <= t < js + 10 or (dy[j] > 40.0 and (t % 14) < 6)):
                bb_dir[j] = E.A_BTN
            elif jt == 1:
                if js <= t < js + 6:
                    bb_dir[j] = E.A_BTN
                elif js + 8 <= t < js + 12:
                    bb_dir[j] = E.B_BTN
            elif jt == 3:
                if js <= t < js + 10:
                    bb_dir[j] = E.A_BTN
                elif dy[j] < -60.0 and js + 12 <= t < js + 16:
                    bb_dir[j] = E.Z_BTN

        th_all = np.repeat(np.concatenate([th_v8, th_dir])[:, None], 2, axis=1)
        mg_all = np.repeat(np.concatenate([mg_v8, mg_dir])[:, None], 2, axis=1)
        bb_all = np.repeat(np.concatenate([bb_v8, bb_dir])[:, None], 2, axis=1)
        cam_rad = s_np["gi"][:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
        pad_sub = E.world_to_pad(th_all, mg_all, bb_all, cam_rad)
        I_sub, F_sub, _ = pool.wm_rollout(slots, pad_sub)
        pads_out[:, t:t + 2] = pad_sub
        Is_out[:, t:t + 2] = I_sub
        Fs_out[:, t:t + 2] = F_sub

    return pads_out, Is_out, Fs_out


@torch.no_grad()
def score_states_iqe(pool, model: BV8.BackboneV8, dev: torch.device, handles: list,
                     z_goal: torch.Tensor, star_id: int) -> np.ndarray:
    """Batch-encode live savestates in BackboneV8.1 and compute IQE quasimetric distance to goal/star!"""
    N = len(handles)
    out = np.zeros(N, dtype=np.float32)
    chunk = 24
    for i0 in range(0, N, chunk):
        hs = handles[i0:i0 + chunk]
        sl = list(range(len(hs)))
        pool.load(sl, hs)
        s_t = _to_t(pool.read(sl), dev)
        with torch.autocast("cuda", torch.bfloat16):
            z, _, _ = model.encode_state(s_t)
        d_g = model.distance(z, z_goal[None, :].expand(len(hs), -1))
        if star_id != BV8.NO_STAR_ID:
            d_s = model.distance_star(z, torch.full((len(hs),), star_id, dtype=torch.long, device=dev))
            d_comb = 0.5 * d_g + 0.5 * d_s
        else:
            d_comb = d_g
        out[i0:i0 + len(hs)] = d_comb.float().cpu().numpy()
    return out


def reroute_ref_free(
    pool, model: BV8.BackboneV8, sch, dev: torch.device,
    movie_pads: np.ndarray, seg: dict, next_seg: dict = None,
    max_iters: int = 50, max_secs: float = 25.0, K: int = 24,
    allow_slower_first_solve: bool = False, seed_checkpoints: int = 0,
):
    """ZERO-REFERENCE-CURVE Rerouter: discovers genuinely new routes using IQE quasimetric + 600f subgoal proposals!
    When `seed_checkpoints > 0`, seeds the spatial+IQE frontier with `seed_checkpoints` savestates along the unoptimized
    route (still feeding ZERO `ref_pos` curve to the policy or frontier!)."""
    t0 = time.time()
    rng = np.random.default_rng(77)
    a, b = seg["start"] + 1, seg["end"] + 1
    orig_len = b - a
    ref_seg = movie_pads[a:b]

    h_seg0 = pool.replay(0, movie_pads[:a])
    pool.load([0], [h_seg0])
    I_ref, F_ref, _ = pool.wm_rollout([0], ref_seg[None].astype(np.uint32))
    I_ref, F_ref = I_ref[0], F_ref[0]
    I_start0, I_end = I_ref[0].copy(), I_ref[-1].copy()

    ref_ctrl = (I_ref[:, CI_CTRL] == 1) & (I_ref[:, CI_PMODE] == 0)
    cidx_all = np.nonzero(ref_ctrl)[0]
    if len(cidx_all) < 20:
        pool.free([h_seg0])
        return dict(seg_idx=seg["id"], orig_len=orig_len, best_len=orig_len, saved=0, buckets=0, audit=None, secs=0.0)
    first_ctrl = int(cidx_all[0])
    start_lvl = int(I_ref[first_ctrl, CI_LEVEL])
    # Strictly pick end_ctrl inside the STARTING level (never post-warp destination level!)
    cidx_same = np.nonzero(ref_ctrl & (I_ref[:, CI_LEVEL] == start_lvl))[0]
    end_ctrl = int(cidx_same[-1]) if len(cidx_same) > 0 else int(cidx_all[-1])
    prefix_unskippable = ref_seg[:first_ctrl].copy()

    # Encode ONLY the single target end state `z_goal` (and single 3D point `goal_xyz`) — ZERO intermediate path!
    pool.load([0], [h_seg0])
    pool.wm_rollout([0], ref_seg[:end_ctrl + 1][None].astype(np.uint32))
    s_goal_t = _to_t(pool.read([0]), dev)
    with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
        z_goal, _, _ = model.encode_state(s_goal_t)
    z_goal = z_goal[0].detach()
    goal_xyz = np.array([F_ref[end_ctrl, CF_PX], F_ref[end_ctrl, CF_PY], F_ref[end_ctrl, CF_PZ]], dtype=np.float32)
    star_id = infer_star_id(I_start0, I_end)

    h_start = pool.replay(0, np.concatenate([movie_pads[:a], prefix_unskippable])) if len(prefix_unskippable) > 0 else h_seg0
    # Faster: derive h_start from h_seg0 instead of replaying 700k frames again!
    if len(prefix_unskippable) > 0:
        pool.load([0], [h_seg0])
        pool.wm_rollout([0], prefix_unskippable[None].astype(np.uint32))
        h_start = pool.save([0])[0]
    else:
        pool.load([0], [h_seg0])
        h_start = pool.save([0])[0]
    I_start, F_start = I_ref[first_ctrl].copy(), F_ref[first_ctrl].copy()

    next_pads = I_next_end = None
    if next_seg is not None:
        na, nb = next_seg["start"] + 1, next_seg["end"] + 1
        if na == b and (nb - na) > 10:
            next_pads = movie_pads[na:nb]
            pool.load([0], [h_seg0])
            Inx, _, _ = pool.wm_rollout([0], np.concatenate([ref_seg, next_pads])[None].astype(np.uint32))
            I_next_end = Inx[0, -1].copy()

    goal = make_goal_spec(I_end, is_hub=(seg["kind"] == "hub"))
    cap_len = int(orig_len * 1.45) if allow_slower_first_solve else orig_len

    def cell_key(Ir, Fr):
        g = int((int(Ir[CI_ACTION]) & 0x00000800) == 0)
        return (
            int(Ir[CI_LEVEL]), int(Ir[CI_AREA]), g,
            int(Fr[CF_PX] // 300), int(Fr[CF_PY] // 200), int(Fr[CF_PZ] // 300),
            int(Ir[CI_RED_COINS]), int(Ir[CI_HOLDING] > 0), int(Ir[CI_SAVE]),
        )

    iqe0 = float(score_states_iqe(pool, model, dev, [h_start], z_goal, star_id)[0])
    d0 = float(np.linalg.norm([F_start[CF_PX] - goal_xyz[0], F_start[CF_PY] - goal_xyz[1], F_start[CF_PZ] - goal_xyz[2]]))
    ck0 = cell_key(I_start, F_start)
    frontier = {ck0: dict(
        frame=first_ctrl, iqe=iqe0, dist=d0, visits=0, gain=0.0, is_seed=False,
        I_row=I_start.copy(), F_row=F_start.copy(),
        pads=prefix_unskippable.copy(), handle=h_start,
    )}
    all_cells = {ck0}

    # Optional: seed the reference-free spatial+IQE frontier with evenly spaced savestates from the unoptimized route
    # (NO ref_pos curve is ever fed to BackboneV8.1 or frontier scoring — purely lets exploration branch off ANY mid-leg point!)
    if seed_checkpoints > 0 and len(cidx_same) > 16:
        # Concentrate seeds in the FIRST 75% of the segment so exploration hunts BIG route shortcuts instead of polishing the last 20f!
        hi_idx = max(2, int(len(cidx_same) * 0.78))
        seed_idx = np.linspace(0, hi_idx, seed_checkpoints + 1, dtype=int)[1:]
        seed_handles, seed_meta = [], []
        for si in sorted(set(int(cidx_same[j]) for j in seed_idx)):
            if si <= first_ctrl + 8 or si >= end_ctrl - 25:
                continue
            pool.load([0], [h_seg0])
            pool.wm_rollout([0], ref_seg[:si][None].astype(np.uint32))
            hs = pool.save([0])[0]
            seed_handles.append(hs)
            seed_meta.append((si, I_ref[si].copy(), F_ref[si].copy(), ref_seg[:si].copy(), hs))
        if seed_handles:
            s_iqes = score_states_iqe(pool, model, dev, seed_handles, z_goal, star_id)
            for (si, Ir_s, Fr_s, ps_s, hs), iq in zip(seed_meta, s_iqes):
                ck = cell_key(Ir_s, Fr_s)
                all_cells.add(ck)
                d_s = float(np.linalg.norm([Fr_s[CF_PX] - goal_xyz[0], Fr_s[CF_PY] - goal_xyz[1], Fr_s[CF_PZ] - goal_xyz[2]]))
                if ck not in frontier or frontier[ck]["frame"] > si:
                    if ck in frontier:
                        pool.free([frontier[ck]["handle"]])
                    frontier[ck] = dict(frame=si, iqe=float(iq), dist=d_s, visits=0, gain=0.0, is_seed=True, I_row=Ir_s, F_row=Fr_s, pads=ps_s, handle=hs)
                else:
                    pool.free([hs])
    # Keep `h_seg0` alive for fast `h_prefix` auditing during inner search (freed at end!)

    best_len = cap_len
    best_audit = None
    best_pads = None
    best_iqe = min(v["iqe"] for v in frontier.values())
    best_dist = min(v["dist"] for v in frontier.values())

    for it in range(max_iters):
        if time.time() - t0 > max_secs:
            break
        nodes = list(frontier.values())
        # Priority = IQE savings gain + low (frame + IQE ETA) + early-branch exploration + strong anti-revisit entropy!
        etas = np.array([nd["frame"] + nd["iqe"] for nd in nodes], dtype=np.float64)
        dists = np.array([nd["dist"] for nd in nodes], dtype=np.float64)
        gains = np.array([nd["gain"] for nd in nodes], dtype=np.float64)
        frames = np.array([nd["frame"] for nd in nodes], dtype=np.float64)
        vis = np.array([nd["visits"] for nd in nodes], dtype=np.float64)
        z_eta = (etas - etas.min()) / max(60.0, etas.std() + 1.0)
        z_dst = (dists - dists.min()) / max(300.0, dists.std() + 1.0)
        z_gain = gains / max(40.0, np.abs(gains).max() + 1.0)
        z_early = (frames - frames.min()) / max(150.0, orig_len * 0.5)
        sc = -1.0 * z_eta - 0.85 * z_dst + 0.9 * z_gain - 0.45 * z_early - 0.90 * vis
        # Always prioritize closing any newly discovered node within 320u of the star/painting!
        close_bonus = np.where((dists < 320.0) & (vis < 3), 2.5, 0.0)
        sc = sc + close_bonus
        probs = np.exp((sc - sc.max()) * 1.5)
        probs /= probs.sum()
        nd = nodes[int(rng.choice(len(nodes), p=probs))]
        nd["visits"] += 1

        # Final-<350u Precision Closer OR long-horizon reference-free exploration across all 3 modes!
        m_pick = it % 3
        if nd["dist"] < 360.0 and (nd["visits"] <= 2 or m_pick == 0):
            mode = "prec1f_close"
            pads, Is, Fs = rollout_ref_free_prec1f(
                pool, model, sch, dev, nd["handle"], nd["I_row"], nd["F_row"],
                goal_xyz, star_id, K=K, H_tot=64,
            )
        else:
            near_goal = (nd["dist"] < 950.0) or (nd["iqe"] < 75.0)
            if near_goal and (m_pick != 2):
                mode, nc, es, zs = ("far600" if m_pick == 0 else "state_star"), 12, 8, 1.15
            elif m_pick == 0:
                mode, nc, es, zs = "subgoal", 12, 16, 1.45
            elif m_pick == 1:
                mode, nc, es, zs = "far600", 12, 16, 1.50
            else:
                mode, nc, es, zs = "state_star", 10, 16, 1.40

            pads, Is, Fs = rollout_ref_free_v8(
                pool, model, sch, dev, nd["handle"], nd["I_row"], nd["F_row"],
                goal_xyz, z_goal, star_id, mode=mode, K=K, n_chunks=nc, exec_steps=es, z_scale=zs,
            )

        # 1) Check direct goal completion + transition/door/act-select passthrough!
        extra_post_door = []
        for k in range(K):
            gf = find_goal_frame(Is[k], goal)
            cand_p = None
            if gf > 0 and (nd["frame"] + gf) < best_len:
                cand_p = np.concatenate([nd["pads"], pads[k, :gf]])
            else:
                trig = np.nonzero((Is[k, :, CI_STARS] > int(I_start0[CI_STARS])) | (Is[k, :, CI_LEVEL] != int(I_start0[CI_LEVEL])) | (Is[k, :, CI_CTRL] == 0))[0]
                if len(trig) > 0:
                    # Never truncate an earlier door animation! Append cushion at rollout end if still in CI_CTRL==0, else at last trigger!
                    t_tr = (Is.shape[1] - 1) if int(Is[k, -1, CI_CTRL]) == 0 else int(trig[-1])
                    rem = best_len - (nd["frame"] + t_tr + 1)
                    if rem > 4:
                        cush = act_aware_cushion(min(rem + 25, 220), target_act=goal["act"] if goal["is_hub"] else 1)
                        seq_try = np.concatenate([pads[k, :t_tr + 1], cush])
                        pool.load([0], [nd["handle"]])
                        Ic_r, Fc_r, _ = pool.wm_rollout([0], seq_try[None].astype(np.uint32))
                        Ic_r, Fc_r = Ic_r[0], Fc_r[0]
                        gf2 = find_goal_frame(Ic_r, goal)
                        if gf2 > 0 and (nd["frame"] + gf2) < best_len:
                            cand_p = np.concatenate([nd["pads"], seq_try[:gf2]])
                        elif int(Is[k, -1, CI_CTRL]) == 0:
                            after_c = np.nonzero((np.arange(len(Ic_r)) > t_tr) & (Ic_r[:, CI_CTRL] == 1) & (Ic_r[:, CI_PMODE] == 0) & (Ic_r[:, CI_LEVEL] == int(I_start[CI_LEVEL])))[0]
                            if len(after_c) > 0:
                                t_ok = int(after_c[0])
                                f_ok = nd["frame"] + t_ok + 1
                                if f_ok < best_len:
                                    extra_post_door.append((f_ok, Ic_r[t_ok].copy(), Fc_r[t_ok].copy(), seq_try[:t_ok + 1]))
            if cand_p is not None and (len(cand_p) < best_len or (best_audit is not None and not best_audit["cont_ok"] and len(cand_p) < cap_len)):
                aud = audit_speedup(pool, movie_pads, a, b, cand_p, I_start0, I_end, next_pads, I_next_end, h_prefix=h_seg0)
                if aud["seg_ok"]:
                    # Strictly prefer cont_ok=True over cont_ok=False so cumulative stitching NEVER breaks the next leg!
                    prev_ok = bool(best_audit is not None and best_audit["cont_ok"])
                    new_ok = bool(aud["cont_ok"])
                    better = (new_ok and not prev_ok) or (new_ok == prev_ok and len(cand_p) < best_len)
                    if better:
                        best_len = len(cand_p)
                        best_audit = aud
                        best_pads = cand_p.copy()
                        print(
                            f"    [REF-FREE AUDIT PASS @ it={it} mode={mode}] {aud['new_len']}/{aud['orig_len']}f "
                            f"(delta={-aud['saved']:+d}f) cont_ok={aud['cont_ok']} ms={aud['milestones_gained']}",
                            flush=True,
                        )

        # 2) Scan pure spatial-entropy frontier candidates (ZERO ref_pos projection!)
        new_cands = {}
        H_cur = pads.shape[1]
        for k in range(K):
            for t in range(31, H_cur, 32):
                if int(Is[k, t, CI_CTRL]) != 1 or int(Is[k, t, CI_PMODE]) != 0:
                    continue
                if int(Is[k, t, CI_LEVEL]) != int(I_start[CI_LEVEL]):
                    continue
                f_abs = nd["frame"] + t + 1
                if f_abs >= best_len - 20:
                    continue
                ck = cell_key(Is[k, t], Fs[k, t])
                all_cells.add(ck)
                old = frontier.get(ck)
                if old is not None and old["frame"] <= f_abs:
                    continue
                d_kt = float(np.linalg.norm([Fs[k, t, CF_PX] - goal_xyz[0], Fs[k, t, CF_PY] - goal_xyz[1], Fs[k, t, CF_PZ] - goal_xyz[2]]))
                if d_kt < best_dist:
                    best_dist = d_kt
                prev = new_cands.get(ck)
                if prev is None or f_abs < prev[0]:
                    new_cands[ck] = (f_abs, d_kt, k, t)

        # Save top 10 diverse newly discovered cells (5 closest to goal + 5 earliest/furthest-entropy!) & score with IQE!
        if new_cands or extra_post_door:
            items = list(new_cands.items())
            items.sort(key=lambda kv: (kv[1][1], kv[1][0]))
            picks = items[:6]
            if len(items) > 6:
                rest = items[6:]
                rest.sort(key=lambda kv: kv[1][0])
                picks.extend(rest[:4])

            saved_meta = []
            by_len = {}
            for ck, (f_abs, d_kt, k, t) in picks:
                by_len.setdefault(t + 1, []).append((ck, f_abs, d_kt, k, t))
            for _, grp in by_len.items():
                sl_ids = list(range(len(grp)))
                arr = np.stack([pads[k, :t + 1] for _, _, _, k, t in grp], 0).astype(np.uint32)
                pool.load(sl_ids, [nd["handle"]] * len(grp))
                pool.wm_rollout(sl_ids, arr)
                hs_l = pool.save(sl_ids)
                for (ck, f_abs, d_kt, k, t), hs in zip(grp, hs_l):
                    saved_meta.append((ck, f_abs, d_kt, Is[k, t].copy(), Fs[k, t].copy(), np.concatenate([nd["pads"], pads[k, :t + 1]]), hs))

            for f_ok, Ir_ok, Fr_ok, seq_ok in extra_post_door[:3]:
                ck = cell_key(Ir_ok, Fr_ok)
                all_cells.add(ck)
                old = frontier.get(ck)
                if old is None or old["frame"] > f_ok:
                    pool.load([0], [nd["handle"]])
                    pool.wm_rollout([0], seq_ok[None].astype(np.uint32))
                    hs_ok = pool.save([0])[0]
                    d_ok = float(np.linalg.norm([Fr_ok[CF_PX] - goal_xyz[0], Fr_ok[CF_PY] - goal_xyz[1], Fr_ok[CF_PZ] - goal_xyz[2]]))
                    saved_meta.append((ck, f_ok, d_ok, Ir_ok, Fr_ok, np.concatenate([nd["pads"], seq_ok]), hs_ok))

            if saved_meta:
                iqes = score_states_iqe(pool, model, dev, [x[6] for x in saved_meta], z_goal, star_id)
                for (ck, f_abs, d_kt, Ir_m, Fr_m, p_m, hs_m), iq in zip(saved_meta, iqes):
                    old = frontier.get(ck)
                    if old is not None:
                        pool.free([old["handle"]])
                    dt_step = max(1, f_abs - nd["frame"])
                    gain_new = float((nd["iqe"] - float(iq)) - dt_step)
                    frontier[ck] = dict(frame=f_abs, iqe=float(iq), dist=d_kt, visits=0, gain=gain_new, is_seed=False, I_row=Ir_m, F_row=Fr_m, pads=p_m, handle=hs_m)
                    if float(iq) < best_iqe:
                        best_iqe = float(iq)

            if len(frontier) > 120:
                ks = sorted(frontier.keys(), key=lambda k: frontier[k]["frame"] + frontier[k]["iqe"])
                for ev in ks[120:]:
                    pool.free([frontier[ev]["handle"]])
                    del frontier[ev]

    for v in frontier.values():
        pool.free([v["handle"]])
    pool.free([h_seg0])
    saved = (orig_len - best_len) if best_audit is not None else 0
    return dict(
        seg_idx=seg["id"],
        desc=f"{seg['kind']} L{seg['lvl_start']}->L{seg['lvl_end']} s{seg['stars_start']}->{seg['stars_end']} act={goal['act']}",
        orig_len=orig_len,
        best_len=best_len if best_audit is not None else orig_len,
        saved=saved,
        buckets=len(all_cells),
        best_dist=round(best_dist, 0),
        best_iqe=round(best_iqe, 1),
        audit=best_audit,
        best_pads=best_pads,
        secs=round(time.time() - t0, 2),
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default=os.path.join(E.CKPT_DIR, "backbone_v8_1.pt"))
    ap.add_argument("--movie", required=True)
    ap.add_argument("--segs", default="0,1,2,4,6,8,10,13,15")
    ap.add_argument("--max-secs", type=float, default=18.0)
    ap.add_argument("--allow-slower", action="store_true")
    ap.add_argument("--seed-checkpoints", type=int, default=8, help="Seed spatial+IQE frontier with N savestates (ZERO ref_pos curve!)")
    args = ap.parse_args()

    dev = torch.device("cuda")
    model, sch, ck = BV8.load_backbone_v8(args.ckpt, dev)
    pool = E.make_pool(28, threads=14)
    movie_pads = E.read_movie(args.movie)
    segs = segment_tas_stars(pool, movie_pads, max_frames=min(len(movie_pads), 60_000))
    pick_ids = [int(x) for x in args.segs.split(",") if x.strip()]
    mbase = os.path.basename(args.movie)
    print(f"=== REFERENCE-FREE IQE + 600f SUBGOAL REROUTER (ZERO ref_pos!) on {mbase} ===", flush=True)

    results = []
    tot_saved = 0
    n_solved = 0
    for sid in pick_ids:
        if sid >= len(segs):
            continue
        seg = segs[sid]
        nxt = segs[sid + 1] if sid + 1 < len(segs) else None
        print(f"\n[{mbase}] SEG {sid}: {seg['kind']} L{seg['lvl_start']}->L{seg['lvl_end']} s{seg['stars_start']}->{seg['stars_end']} (orig={seg['len']}f)", flush=True)
        r = reroute_ref_free(
            pool, model, sch, dev, movie_pads, seg, nxt,
            max_iters=50, max_secs=args.max_secs,
            allow_slower_first_solve=args.allow_slower,
            seed_checkpoints=args.seed_checkpoints,
        )
        r.pop("best_pads", None)
        results.append(r)
        aud = r["audit"]
        if aud and aud["seg_ok"]:
            n_solved += 1
            if aud["saved"] > 0:
                tot_saved += aud["saved"]
            print(f"  => ZERO-REF SOLVED & AUDITED: {aud['new_len']}/{aud['orig_len']}f (saved={aud['saved']:+d}f) cont_ok={aud['cont_ok']} bkt={r['buckets']} ({r['secs']}s)", flush=True)
        else:
            print(f"  => Unsolved in {r['secs']}s (bkt={r['buckets']}, min_dist={r['best_dist']:.0f}u, min_iqe={r['best_iqe']:.0f}f)", flush=True)

    out_p = os.path.join(E.RUNS_DIR, f"reroute_free_v8_{mbase}.json")
    json.dump(dict(movie=args.movie, ckpt=args.ckpt, total_verified_saved=tot_saved, n_solved=n_solved, results=results), open(out_p, "w"), indent=2)
    with mlf.start_run("taswm-reroute-free", f"ref_free_v8_{mbase}", vars(args)):
        mlf.log_metrics(dict(total_verified_saved=tot_saved, n_solved=n_solved, n_segs=len(results)))
        mlf.log_artifact(out_p)
    print(f"\n[Reroute-Free-V8 DONE on {mbase}] Solved={n_solved}/{len(results)}, Verified saved=-{tot_saved}f -> {out_p}", flush=True)


if __name__ == "__main__":
    main()
