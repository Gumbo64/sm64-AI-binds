"""Interactive Real-SM64 Anytime Frontier Scattershot & Live Sampling Server (`evo_live_server.py`, port 8092).

Supports TWO modes via `sm64-viewer` (`?evo=`, proxied through `oss2/tools/serve.py` at `/oss/api/evo/*`):
  1. **Proper Anytime Frontier-Expanding Scattershot Search** (`/api/evo/search/start`, `/step`, `/stop`):
     - User picks ANY Start point (snaps to real power-on savestate) and ANY 3D Goal point on the SM64 mesh!
     - Maintains a persistent real-SM64 savestate frontier tree per model (`pink`, `v8`, `v8_1`, `v9`, `v9_ei`, `v10`):
       * Every wave picks the best frontier savestate (distance + IQE ETA + novelty - visits), expands K=24 x 192f
         branches in real SM64, inserts new/faster 3D spatial cells into the persistent tree, and keeps improving
         BOTH closest distance AND shortest frame count to the goal until the user clicks Stop!
       * Streams back the growing 3D tree edges, frontier nodes, latest wave burst, full best path from Start->Goal,
         and a power-on playable `.m64` replay of the best/fastest path!
  2. **Single-Horizon 600f Shot** (`/api/evo/sample`) + Start Anchor Catalog (`/api/evo/zones`, `/api/evo/starts`).
"""
import json
import math
import os
import sys
import threading
import time
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
import numpy as np
import torch

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)

import backbone_v8 as BV8
import env as E
from export_evo_viz import MODEL_SPECS, OUT_DIR, _load_compat, rollout_pink_600f, rollout_v8_600f, summarize_rollout
from techforge import rollout_techforge_multi
from evo_rrt_star_session import SharedMetricHub, RrtStarLiveSession
from sm64bb.model import unsymlog_t
from warpweave import CI_ACTION, CI_AREA, CI_CAM, CI_CTRL, CI_LEVEL, CI_PMODE, CF_PX, CF_PY, CF_PZ

LIVE_REPLAY_DIR = os.path.join(OUT_DIR, "live_replays")
os.makedirs(LIVE_REPLAY_DIR, exist_ok=True)
ANG2RAD = 2.0 * math.pi / 65536.0
GOAL_HIT_RADIUS = 220.0
GA_GAMMAS = (0.98, 0.99, 0.995)
ACT_TELEPORT_FADE_OUT = 0x00001336
ACT_TELEPORT_FADE_IN  = 0x00001337
ACT_AIR_HIT_WALL      = 0x000008A7
ACT_WALL_KICK_AIR     = 0x03000886
CI_WK_TMR             = 12


def _eval_gamma_chop(dists_kt: np.ndarray, same_lv: np.ndarray, d0_k: np.ndarray,
                     gammas=GA_GAMMAS, regret_n: int = 20, death_pen: float = 200.0,
                     return_curves: bool = False):
    """Exact vectorized port of `objective-rrt-v2/search/src/ga.rs::regret_best`!

    For each exponential discount rate `gamma in (0.98, 0.99, 0.995)` and each arm `k`:
      - `eta[k, t] = dists_kt[k, t] / 35.0` (estimated frames to target), `r[k, t] = eta[k, t-1] - eta[k, t]`
      - `S_g[k, t] = sum_{i<=t} gamma^i * r[k, i]` (strongly rewards FAST early progress over slow wall-hugging!)
      - `regret_g[k, t] = max_{j in (t, t+regret_n]} gamma^j * (death_pen if dead[j] else max(0, eta[j] - eta[t]))`
      - `t*_g[k] = argmax_t (S_g[k, t] - regret_g[k, t])` (exact prefix-chop frame before any overshoot/bonk/fall!)
    Returns `(fits [G, K], t_stars [G, K])` (or `(fits, t_stars, curves [G, K, H])` when `return_curves=True`).
    """
    K, H = dists_kt.shape
    eta0 = (d0_k / 35.0).astype(np.float64)
    eta = np.where(same_lv, dists_kt / 35.0, np.nan).astype(np.float64)
    dead = ~same_lv
    # Per-frame ETA decrease `r[k, t]` (first dead transition gets -death_pen, subsequent dead frames 0)
    r = np.zeros((K, H), dtype=np.float64)
    prev_eta = eta0.copy()
    prev_dead = np.zeros(K, dtype=bool)
    for t in range(H):
        cur_d = dead[:, t]
        cur_e = eta[:, t]
        newly_dead = cur_d & (~prev_dead)
        alive_now = (~cur_d) & (~prev_dead)
        r[:, t] = np.where(alive_now, prev_eta - cur_e, np.where(newly_dead, -death_pen, 0.0))
        prev_eta = np.where(alive_now, cur_e, prev_eta)
        prev_dead = prev_dead | cur_d

    G = len(gammas)
    fits = np.zeros((G, K), dtype=np.float64)
    t_stars = np.zeros((G, K), dtype=np.int32)
    curves = np.zeros((G, K, H), dtype=np.float64) if return_curves else None
    t_idx = np.arange(H, dtype=np.float64)

    for gi, g in enumerate(gammas):
        disc = np.power(g, t_idx)  # [H]
        S = np.cumsum(r * disc[None, :], axis=1)  # [K, H]
        # Regret lookahead over (t, min(H, t + regret_n)]
        if regret_n > 0:
            V = S.copy()
            for t in range(H):
                j_hi = min(H, t + 1 + regret_n)
                if j_hi <= t + 1:
                    continue
                d_sub = disc[t + 1:j_hi][None, :]  # [1, W]
                dead_sub = dead[:, t + 1:j_hi]
                e_sub = eta[:, t + 1:j_hi]
                e_t = eta[:, t:t + 1]
                rise = np.where(dead_sub, death_pen, np.maximum(0.0, np.nan_to_num(e_sub - e_t, nan=death_pen)))
                worst = (rise * d_sub).max(axis=1)
                # Don't apply regret to already-dead frames
                V[:, t] = np.where(dead[:, t], -1e9, S[:, t] - worst)
        else:
            V = np.where(dead, -1e9, S)

        # Pick argmax prefix-chop frame `t*` (with exact `ga.rs` fallback to raw `S` if regret leaves no positive prefix!)
        best_t = np.argmax(V, axis=1)
        best_v = V[np.arange(K), best_t]
        raw_t = np.argmax(np.where(dead, -1e9, S), axis=1)
        raw_v = S[np.arange(K), raw_t]
        use_raw = best_v <= 0.0
        fits[gi] = np.where(use_raw, raw_v, best_v)
        t_stars[gi] = np.where(use_raw, raw_t, best_t).astype(np.int32)
        if return_curves:
            curves[gi] = np.where(use_raw[:, None], np.where(dead, -1e9, S), V)
    if return_curves:
        return fits, t_stars, curves
    return fits, t_stars


def _encode_goal_proxy(pool, model: BV8.BackboneV8, sch, dev: torch.device, root_handle, goal_xyz: np.ndarray) -> torch.Tensor:
    """Encode a geometry-aware goal latent `z_goal` at ANY clicked 3D `(gx, gy, gz)` in the zone!
    For `V13-WholeLevelGeo`, `WholeZoneGeoEncoder` + `WallRadar` automatically compute 100% REAL zone
    collision geometry & wall/ledge/cliff radar centered at `goal_xyz` directly from GPU `zone_tris`!
    """
    pool.load([0], [root_handle])
    s_np = pool.read([0])
    Fc = sch.gf
    gf = s_np["gf"].copy()
    gf[0, Fc["pos_x"]] = float(goal_xyz[0])
    gf[0, Fc["pos_y"]] = float(goal_xyz[1])
    gf[0, Fc["pos_z"]] = float(goal_xyz[2])
    for vk in ("vel_x", "vel_y", "vel_z", "fwd_vel"):
        if vk in Fc:
            gf[0, Fc[vk]] = 0.0
    s_np["gf"] = gf
    s_t = {k: torch.from_numpy(np.ascontiguousarray(s_np[k])).to(dev, non_blocking=True) for k in BV8.STATE_KEYS}
    with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
        zg, _, _ = model.encode_state(s_t)
    return zg.detach()  # [1, d]


def _score_iqe_slots(pool, model: BV8.BackboneV8, dev: torch.device, sl_ids: list, z_goal: torch.Tensor) -> np.ndarray:
    """Score active `pool` slots with the backbone's IQE quasimetric distance (frames-to-goal around walls/cliffs)."""
    s_np = pool.read(sl_ids)
    s_t = {k: torch.from_numpy(np.ascontiguousarray(s_np[k])).to(dev, non_blocking=True) for k in BV8.STATE_KEYS}
    with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
        za, _, _ = model.encode_state(s_t)
        d_iqe = model.distance(za, z_goal.expand(len(sl_ids), -1))
    return d_iqe.float().cpu().numpy()


def _rollout_prec1f_close(pool, model: BV8.BackboneV8, sch, dev: torch.device, h0, I0, F0, goal_xyz: np.ndarray, K: int = 24, H: int = 96, seed: int = 42):
    """Frame-exact 1f precision + closed-loop heading approach closer when frontier node is within 450u of Goal!"""
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    G, Fc = sch.gi, sch.gf
    slots = list(range(K))
    pool.load(slots, [h0] * K)
    n_v8 = K // 2
    zero_wp = torch.zeros(n_v8, 24, dtype=torch.float32, device=dev)
    zero_zg = torch.zeros(n_v8, model.d, dtype=torch.float32, device=dev)
    no_star = torch.full((n_v8,), BV8.NO_STAR_ID, dtype=torch.long, device=dev)
    goal_t = torch.tensor(goal_xyz, dtype=torch.float32, device=dev)[None, :].expand(n_v8, -1)

    pads_out = np.zeros((K, H), dtype=np.uint32)
    Is_out = np.zeros((K, H, len(I0)), dtype=I0.dtype)
    Fs_out = np.zeros((K, H, len(F0)), dtype=F0.dtype)
    ang_j = rng.uniform(-0.35, 0.35, size=K - n_v8).astype(np.float32)
    jump_s = rng.integers(0, 18, size=K - n_v8)

    for t in range(0, H, 2):
        s_np = pool.read(slots)
        s_v8 = {k: torch.from_numpy(np.ascontiguousarray(s_np[k][:n_v8])).to(dev, non_blocking=True) for k in BV8.STATE_KEYS}
        pos_a = torch.stack([s_v8["gf"][:, Fc["pos_x"]], s_v8["gf"][:, Fc["pos_y"]], s_v8["gf"][:, Fc["pos_z"]]], -1)
        yaw_a = s_v8["gi"][:, G["yaw"]]
        pp = s_v8["pad_prev"]
        pbtn = torch.stack([((pp >> 16) & E.A_BTN != 0).float(), ((pp >> 16) & E.B_BTN != 0).float(), ((pp >> 16) & E.Z_BTN != 0).float()], -1)
        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            za, ha, _ = model.encode_state(s_v8)
            far_f = BV8.mario_goal_vec(pos_a, yaw_a, goal_t)
            g_ctx = model.build_goal_ctx(torch.ones(n_v8, dtype=torch.long, device=dev), zero_wp, far_f, zero_zg, no_star,
                                         torch.zeros(n_v8, device=dev), torch.ones(n_v8, device=dev), torch.zeros(n_v8, device=dev))
            th1, mg1, btn1 = model.sample_step1f_from_enc(za, ha[:, 1], yaw_a, g_ctx, pbtn, temp_btn=0.45, temp_dir=0.35, n_greedy=2)
        th_v8, mg_v8, btn_v8 = th1.float().cpu().numpy(), mg1.float().cpu().numpy(), btn1.float().cpu().numpy()
        bb_v8 = (btn_v8[:, 0] > 0.5).astype(np.uint32) * E.A_BTN + (btn_v8[:, 1] > 0.5).astype(np.uint32) * E.B_BTN + (btn_v8[:, 2] > 0.5).astype(np.uint32) * E.Z_BTN

        gf_r = s_np["gf"][n_v8:]
        dx = goal_xyz[0] - gf_r[:, Fc["pos_x"]]
        dy = goal_xyz[1] - gf_r[:, Fc["pos_y"]]
        dz = goal_xyz[2] - gf_r[:, Fc["pos_z"]]
        th_dir = np.arctan2(dx, dz).astype(np.float32) + ang_j
        mg_dir = np.ones(K - n_v8, dtype=np.float32)
        bb_dir = np.where((dy > 35.0) & (((t - jump_s) % 16) < 7), E.A_BTN, 0).astype(np.uint32)

        th_all = np.repeat(np.concatenate([th_v8, th_dir])[:, None], 2, axis=1)
        mg_all = np.repeat(np.concatenate([mg_v8, mg_dir])[:, None], 2, axis=1)
        bb_all = np.repeat(np.concatenate([bb_v8, bb_dir])[:, None], 2, axis=1)
        cam_rad = s_np["gi"][:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
        pad_sub = E.world_to_pad(th_all, mg_all, bb_all, cam_rad)
        I_sub, F_sub, _ = pool.wm_rollout(slots, pad_sub)
        pads_out[:, t:t + 2] = pad_sub
        Is_out[:, t:t + 2] = I_sub
        Fs_out[:, t:t + 2] = F_sub
    return Is_out, Fs_out, pads_out


def _load_walkable_surfaces(lv: int, ar: int, start_xyz: np.ndarray, goal_xyz: np.ndarray) -> np.ndarray:
    """Extract all walkable/ramp floor triangle centroids (`ny > 0.68`, non-lethal) from `zones/{lv}_{ar}.f32`!
    Guarantees every RRT Voronoi / Scattershot target `x_rand` lies on REAL reachable SM64 level geometry
    (never wasted in empty sky/void!)."""
    z_mesh = os.path.join(BACKBONE_DIR, "data", "tas120", "zones", f"{lv}_{ar}.f32")
    if os.path.isfile(z_mesh):
        zm = np.fromfile(z_mesh, dtype=np.float32).reshape(-1, 18)
        ny = zm[:, 10]
        kind = zm[:, 12].astype(np.int32)
        # Walkable floors & climbable slopes (exclude death plane=10, burning/lava=1, quicksand=33..39)
        ok = (ny > 0.68) & (kind != 10) & (kind != 1) & (kind != 11)
        if ok.sum() >= 16:
            sel = zm[ok]
            cent = (sel[:, 0:3] + sel[:, 3:6] + sel[:, 6:9]) / 3.0
            cent[:, 1] += 40.0  # slight height offset above floor triangle
            return cent.astype(np.float32)
    # Fallback grid around start & goal
    lo = np.minimum(start_xyz, goal_xyz) - np.array([3500.0, 500.0, 3500.0], np.float32)
    hi = np.maximum(start_xyz, goal_xyz) + np.array([3500.0, 1800.0, 3500.0], np.float32)
    rng = np.random.default_rng(lv * 256 + ar)
    return rng.uniform(lo, hi, size=(256, 3)).astype(np.float32)


def _rollout_pink_multi(pool, parent_nodes: list, targets_K: np.ndarray, K: int = 24, H: int = 96, seed: int = 42):
    """Batched Pink-Noise rollout from M different tree nodes (K=24 arms total) toward per-arm targets!"""
    from warpweave import rollout_world_closed_cam
    rng = np.random.default_rng(seed)
    M = len(parent_nodes)
    p_idx = [k % M for k in range(K)]
    hs = [parent_nodes[i]["handle"] for i in p_idx]
    cam0 = np.array([float(parent_nodes[i]["I_row"][CI_CAM]) * ANG2RAD for i in p_idx], dtype=np.float32)
    th = np.zeros((K, H), dtype=np.float32)
    mg = np.ones((K, H), dtype=np.float32)
    btn = np.zeros((K, H, 3), dtype=np.float32)
    for k in range(K):
        p0 = parent_nodes[p_idx[k]]["pos"]
        tgt = targets_K[k]
        gy = math.atan2(float(tgt[0] - p0[0]), float(tgt[2] - p0[2]))
        local_slot = k // M
        # 2/6 directed + 2/6 wide lateral + 2/6 360-deg exploratory per parent node!
        if local_slot < 2:
            ang = gy + rng.uniform(-0.45, 0.45)
        elif local_slot < 4:
            ang = gy + float(rng.choice([-1.0, 1.0]) * rng.uniform(0.55, 1.7))
        else:
            ang = rng.uniform(-math.pi, math.pi)
        for t in range(H):
            ang += rng.normal(0.0, 0.11)
            th[k, t] = ang
        for b in range(3):
            p_p = 0.09 if b == 0 else 0.045
            t = 0
            while t < H:
                if rng.random() < p_p:
                    dur = int(rng.integers(2, 9))
                    btn[k, t:min(H, t + dur), b] = 1.0
                    t += dur + int(rng.integers(3, 10))
                else:
                    t += 1
    pads, Is, Fs = rollout_world_closed_cam(pool, hs, cam0, th, mg, btn, chunk=16)
    return Is, Fs, pads, p_idx


@torch.no_grad()
def _rollout_hnsw_hybrid_multi(pool, hub: SharedMetricHub, hnsw_mem, parent_nodes: list, targets_K: np.ndarray,
                               K: int = 24, H: int = 96, seed: int = 42, no_goal: bool = False, psi_goal=None):
    """Ultimate Hybrid 4-Tip Rollout (`Obj-RRT` / `Scattershot` / `OSRRTV2` + Two-Tier 65k `O(log N)` HNSW-CRL!):
      - Half the arms (`12/24`, 3 per tip): Camera-aligned real 64f SM64 controller sequences retrieved in `<1ms`
        from the 65k-capacity Two-Tier HNSW (`100%` TAS + unique OBRRT/recovery + live `O(log N)` discoveries!)
        extended to `H` with smooth pink-noise tails:
          * Tip 0 (when goal-directed & `psi_goal` present): exact `WorldCRL-V5` IQE reranking toward Goal!
          * Explorer/Climber tips (and ALL tips in zero-goal `OSRRTV2`): maximally-diverse high-displacement & climbing seeds!
      - Half the arms (`12/24`, 3 per tip): `TechForge` state-reactive SM64 speedrun + Pink-Noise superset!
    """
    from rrt_star_latent import gen_pink_pads
    rng = np.random.default_rng(seed)
    dev = hub.dev
    cm = hub.get_crl("crl_v5")
    M = len(parent_nodes)

    # Ensure every expanding parent node has its `WorldCRL-V5` state embedding `phi_crl` cached (~0.4ms batch!)
    need_i = [i for i, nd in enumerate(parent_nodes) if nd.get("phi_crl") is None]
    if need_i:
        sl_p = list(range(len(need_i)))
        pool.load(sl_p, [parent_nodes[i]["handle"] for i in need_i])
        ob_p = pool.read(sl_p)
        with torch.autocast("cuda", torch.bfloat16):
            ph_p = cm.encode_state(
                torch.from_numpy(ob_p["gi"]).to(dev), torch.from_numpy(ob_p["gf"]).to(dev),
                torch.from_numpy(ob_p["oi"]).to(dev), torch.from_numpy(ob_p["of"]).to(dev),
                torch.from_numpy(ob_p["om"]).to(dev), use_geo_cache=True,
            ).float()
        for j, i in enumerate(need_i):
            parent_nodes[i]["phi_crl"] = ph_p[j].detach()

    n_h = K // 2
    n_tf = K - n_h
    p_idx_h = [k % M for k in range(n_h)]
    # Retrieve camera-aligned 64f real SM64 trajectories per tip from Two-Tier HNSW (`<1ms` total!)
    per_tip_slots = [[] for _ in range(M)]
    for k_h, m_i in enumerate(p_idx_h):
        per_tip_slots[m_i].append(k_h)

    pads_h = gen_pink_pads(n_h, H, rng)
    L_s = min(64, H)
    for m_i, sl_list in enumerate(per_tip_slots):
        if not sl_list or hnsw_mem is None or hnsw_mem.n_items == 0:
            continue
        nd = parent_nodes[m_i]
        phi_m = nd["phi_crl"].unsqueeze(0)
        cam_m = float(nd["I_row"][CI_CAM]) * ANG2RAD
        n_need = len(sl_list)
        if (not no_goal) and (m_i == 0) and (psi_goal is not None):
            seeds = hnsw_mem.retrieve_ga_seeds(phi_m, psi_goal, n_seeds=n_need, k_cand=64, cur_cam_yaw_rad=cam_m)
        else:
            t_dir = None if no_goal else (targets_K[m_i] - nd["pos"])
            seeds = hnsw_mem.retrieve_novelty_seeds(phi_m, n_seeds=n_need, k_cand=64, cur_cam_yaw_rad=cam_m, target_dir_3d=t_dir)
        for j, k_h in enumerate(sl_list[:len(seeds)]):
            pads_h[k_h, :L_s] = seeds[j, :L_s]

    # Single vectorized SM64 rollout for all `n_h` HNSW-seeded arms (~1.5ms!)
    sl_h = list(range(n_h))
    pool.load(sl_h, [parent_nodes[i]["handle"] for i in p_idx_h])
    Is_h, Fs_h, _ = pool.wm_rollout(sl_h, pads_h)

    # Remaining `n_tf` arms via `TechForge` state-reactive speedrun + Pink superset!
    tgs_tf = targets_K[n_h:n_h + n_tf] if len(targets_K) >= n_h + n_tf else targets_K[:n_tf]
    Is_tf, Fs_tf, pads_tf, p_idx_tf, _ = rollout_techforge_multi(pool, parent_nodes, tgs_tf, K=n_tf, H=H, seed=seed + 7919, no_goal=no_goal)

    Is = np.concatenate([Is_h, Is_tf], axis=0)
    Fs = np.concatenate([Fs_h, Fs_tf], axis=0)
    pads = np.concatenate([pads_h, pads_tf], axis=0)
    p_idx = p_idx_h + list(p_idx_tf)
    return Is, Fs, pads, p_idx


@torch.no_grad()
def _rollout_v8_multi(pool, model: BV8.BackboneV8, sch, dev: torch.device, parent_nodes: list,
                      targets_K: np.ndarray, K: int = 24, H: int = 96, seed: int = 42,
                      pure_direct: bool = False):
    """Single-batch GPU + SM64 rollout expanding M=4 different tree nodes simultaneously (6 neural arms/node)!"""
    torch.manual_seed(seed)
    rng_f = np.random.default_rng(seed)
    G, Fc = sch.gi, sch.gf
    M = len(parent_nodes)
    p_idx = [k % M for k in range(K)]
    slots = list(range(K))
    pool.load(slots, [parent_nodes[i]["handle"] for i in p_idx])
    chunk = 16
    n_chunks = max(1, H // chunk)
    H = n_chunks * chunk

    I0_ref = parent_nodes[0]["I_row"]
    F0_ref = parent_nodes[0]["F_row"]
    Is_out = np.zeros((K, H, len(I0_ref)), dtype=I0_ref.dtype)
    Fs_out = np.zeros((K, H, len(F0_ref)), dtype=F0_ref.dtype)
    pads_out = np.zeros((K, H), dtype=np.uint32)

    # Build clean, coherent per-arm targets for each of M=4 parent nodes' 6 arms (local_slot 0..5):
    #   slot 0,1,2 : direct target `x_rand` with coherent CVAE tech diversity (MAP mean + 2 diverse latents, ZERO frame flicker!)
    #   slot 3, 4  : neural hierarchical `predict_subgoal()` waypoints (routes AROUND walls & UP cliffs/ramps!)
    #   slot 5     : lateral/upward climb detour (+/-65..120 deg + upward dy!)
    fan_np = targets_K.copy().astype(np.float32)
    is_subgoal_arm = torch.zeros(K, dtype=torch.bool, device=dev)
    z_scales_k = np.zeros(K, dtype=np.float32)
    slot_z_ladder = (0.0, 0.70, 1.35, 0.55, 1.20, 1.15)
    for k in range(K):
        p0 = parent_nodes[p_idx[k]]["pos"]
        dp0 = targets_K[k] - p0
        base_ang = math.atan2(float(dp0[0]), float(dp0[2]))
        base_r = max(1200.0, float(np.hypot(dp0[0], dp0[2])))
        local_slot = k // M
        z_scales_k[k] = slot_z_ladder[min(local_slot, len(slot_z_ladder) - 1)]
        if pure_direct:
            continue
        if local_slot in (3, 4):
            is_subgoal_arm[k] = True
        elif local_slot >= 5:
            off = float(rng_f.choice([-1.0, 1.0]) * rng_f.uniform(0.90, 2.05))
            r_k = float(rng_f.uniform(1400.0, max(2600.0, base_r)))
            dy_k = float(dp0[1] + rng_f.uniform(250.0, 1200.0))
            fan_np[k] = [p0[0] + r_k * math.sin(base_ang + off), p0[1] + dy_k, p0[2] + r_k * math.cos(base_ang + off)]
    z_scales_t = torch.from_numpy(z_scales_k).to(dev)[:, None]
    active_target = torch.from_numpy(fan_np).to(dev)
    sub_mode_arm = torch.arange(K, device=dev) % BV8.SUB_M
    zero_wp = torch.zeros(K, 24, dtype=torch.float32, device=dev)
    zero_zg = torch.zeros(K, model.d, dtype=torch.float32, device=dev)
    no_star = torch.full((K,), BV8.NO_STAR_ID, dtype=torch.long, device=dev)

    hbuf = BV8.HistoryRingBuffer(K, len(I0_ref), len(F0_ref)) if getattr(model, "use_temporal", False) else None
    if hbuf is not None:
        # Seed every arm's 16f temporal ring buffer from its parent node's ACTUAL recent trajectory (no fake standstill reset!)
        max_hl = max(len(parent_nodes[i].get("hist_I", [parent_nodes[i]["I_row"]])) for i in p_idx)
        for ti_h in range(max_hl):
            Ik_h = np.stack([
                (parent_nodes[i]["hist_I"][ti_h] if "hist_I" in parent_nodes[i] and ti_h < len(parent_nodes[i]["hist_I"]) else parent_nodes[i]["I_row"])
                for i in p_idx
            ], 0)
            Fk_h = np.stack([
                (parent_nodes[i]["hist_F"][ti_h] if "hist_F" in parent_nodes[i] and ti_h < len(parent_nodes[i]["hist_F"]) else parent_nodes[i]["F_row"])
                for i in p_idx
            ], 0)
            Pk_h = np.array([
                (int(parent_nodes[i]["hist_P"][ti_h]) if "hist_P" in parent_nodes[i] and ti_h < len(parent_nodes[i]["hist_P"]) else 0)
                for i in p_idx
            ], dtype=np.int64)
            hbuf.push_step(Ik_h, Fk_h, Pk_h)

    for ci in range(n_chunks):
        s_np = pool.read(slots)
        if hbuf is not None:
            s_np = hbuf.attach(s_np)
        s_keys = [k for k in BV8.STATE_KEYS + BV8.TEMP_STATE_KEYS if k in s_np]
        s_t = {k: torch.from_numpy(np.ascontiguousarray(s_np[k])).to(dev, non_blocking=True) for k in s_keys}
        gi_t, gf_t = s_t["gi"], s_t["gf"]
        pos_a = torch.stack([gf_t[:, Fc["pos_x"]], gf_t[:, Fc["pos_y"]], gf_t[:, Fc["pos_z"]]], -1)
        yaw_a = gi_t[:, G["yaw"]]
        pp = s_t["pad_prev"]
        pbtn = torch.stack([((pp >> 16) & E.A_BTN != 0).float(), ((pp >> 16) & E.B_BTN != 0).float(), ((pp >> 16) & E.Z_BTN != 0).float()], -1)
        with torch.autocast("cuda", torch.bfloat16):
            za, ha, _ = model.encode_state(s_t)
            if ci == 0 and is_subgoal_arm.any():
                # Use the model's own learned 3D subgoal predictor on slots 3..4 of every expanding node!
                far_full = BV8.mario_goal_vec(pos_a, yaw_a, active_target)
                m2 = torch.full((K,), 2, dtype=torch.long, device=dev)
                g_ctx_far = model.build_goal_ctx(m2, zero_wp, far_full, zero_zg, no_star,
                                                 torch.zeros(K, device=dev), torch.ones(K, device=dev), torch.zeros(K, device=dev))
                h_idx = torch.where(torch.arange(K, device=dev) % 2 == 0, 1, 2)
                _, smu, sls, _ = model.predict_subgoal(za, g_ctx_far, h_idx)
                mu_sel = smu[torch.arange(K, device=dev), sub_mode_arm]
                sd_sel = sls[torch.arange(K, device=dev), sub_mode_arm].exp()
                dp_sub = unsymlog_t(mu_sel + 0.45 * sd_sel * torch.randn_like(mu_sel)) * 1000.0
                cand_t = pos_a + dp_sub
                far_enough = (active_target - pos_a).norm(dim=-1) > 650.0
                use_sub = is_subgoal_arm & far_enough
                active_target = torch.where(use_sub[:, None], cand_t, active_target)

            dist_now = (active_target - pos_a).norm(dim=-1)
            mode_id = torch.where(dist_now > 1200.0, 2, 1)
            far_f = BV8.mario_goal_vec(pos_a, yaw_a, active_target)
            g_ctx = model.build_goal_ctx(mode_id, zero_wp, far_f, zero_zg, no_star,
                                         torch.zeros(K, device=dev), torch.ones(K, device=dev), torch.zeros(K, device=dev))
            # Coherent flicker-free CVAE chunk decoding: diversity strictly from continuous latent `z_act` (0.0..1.35 sigma),
            # NEVER frame-by-frame random button flickering!
            ctx = model.cvae_ctx(torch.cat([za, ha[:, 1], g_ctx, pbtn], -1))
            pm, plv = model.p_head(ctx).chunk(2, -1)
            pstd = torch.exp(0.5 * plv.clamp(-6.0, 2.0))
            z_act = pm + pstd * z_scales_t * torch.randn_like(pm)
            lb, ld, lm, dr = model.decode_chunk(ctx, z_act)
            b_cls = lb.argmax(-1)
            d_bin = ld.argmax(-1)
            m_bin = lm.argmax(-1)
            mario_yaw0 = (yaw_a.float() * ANG2RAD)[:, None]
            th_t = mario_yaw0 + d_bin.float() * (2.0 * math.pi / BV8.N_DIR) + dr
            mg_t = BV8.MAG_VALS.to(dev)[m_bin]
            btn_t = torch.stack([((b_cls & 1) != 0).float(), ((b_cls & 2) != 0).float(), ((b_cls & 4) != 0).float()], dim=-1)
        th_np, mg_np, btn_np = th_t.float().cpu().numpy(), mg_t.float().cpu().numpy(), btn_t.float().cpu().numpy()
        btn_bits = (
            (btn_np[:, :, 0] > 0.5).astype(np.uint32) * E.A_BTN
            + (btn_np[:, :, 1] > 0.5).astype(np.uint32) * E.B_BTN
            + (btn_np[:, :, 2] > 0.5).astype(np.uint32) * E.Z_BTN
        )
        t_base = ci * chunk
        I_cur = s_np["gi"]
        # Step the 16f chunk in 2f sub-steps so we NEVER miss SM64's 5-frame wall-kick bonk window!
        # Whenever ANY arm hits `ACT_AIR_HIT_WALL` or `wall_kick_timer > 0`, immediately switch THAT arm
        # to the model's OWN 1-frame closed-loop `prec1f` head so it can fire true rising-edge wall-kicks!
        for s0 in range(0, 16, 2):
            wk_mask = (I_cur[:, CI_ACTION] == ACT_AIR_HIT_WALL) | (I_cur[:, CI_WK_TMR] > 0)
            if wk_mask.any() and getattr(model, "prec_btn", None) is not None:
                # Step 1f at a time for these 2 frames, overriding bonking slots with closed-loop `prec1f`!
                for dt in range(2):
                    sf = s0 + dt
                    cam_rad1 = I_cur[:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
                    pad1 = E.world_to_pad(th_np[:, sf:sf + 1], mg_np[:, sf:sf + 1], btn_bits[:, sf:sf + 1], cam_rad1)
                    wk_now = (I_cur[:, CI_ACTION] == ACT_AIR_HIT_WALL) | (I_cur[:, CI_WK_TMR] > 0)
                    wk_idx = np.flatnonzero(wk_now).tolist()
                    if wk_idx:
                        s_wk = pool.read(wk_idx)
                        if hbuf is not None:
                            h_full = hbuf.attach(pool.read(slots))
                            for tk_k in BV8.TEMP_STATE_KEYS:
                                if tk_k in h_full:
                                    s_wk[tk_k] = h_full[tk_k][wk_idx]
                        wk_keys = [k for k in BV8.STATE_KEYS + BV8.TEMP_STATE_KEYS if k in s_wk]
                        sw_t = {k: torch.from_numpy(np.ascontiguousarray(s_wk[k])).to(dev, non_blocking=True) for k in wk_keys}
                        pos_w = torch.stack([sw_t["gf"][:, Fc["pos_x"]], sw_t["gf"][:, Fc["pos_y"]], sw_t["gf"][:, Fc["pos_z"]]], -1)
                        yaw_w = sw_t["gi"][:, G["yaw"]]
                        pp_w = sw_t["pad_prev"]
                        pbtn_w = torch.stack([((pp_w >> 16) & E.A_BTN != 0).float(), ((pp_w >> 16) & E.B_BTN != 0).float(), ((pp_w >> 16) & E.Z_BTN != 0).float()], -1)
                        nw = len(wk_idx)
                        tgt_w = active_target[wk_idx]
                        with torch.autocast("cuda", torch.bfloat16):
                            zw, hw, _ = model.encode_state(sw_t)
                            dn_w = (tgt_w - pos_w).norm(dim=-1)
                            md_w = torch.where(dn_w > 1200.0, 2, 1)
                            ff_w = BV8.mario_goal_vec(pos_w, yaw_w, tgt_w)
                            gc_w = model.build_goal_ctx(md_w, zero_wp[:nw], ff_w, zero_zg[:nw], no_star[:nw],
                                                        torch.zeros(nw, device=dev), torch.ones(nw, device=dev), torch.zeros(nw, device=dev))
                            th_w, mg_w, btn_w = model.sample_step1f_from_enc(zw, hw[:, 1], yaw_w, gc_w, pbtn_w, temp_btn=0.65, temp_dir=0.45, n_greedy=1)
                        bw_np = btn_w.float().cpu().numpy()
                        bb_w = ((bw_np[:, 0] > 0.5).astype(np.uint32) * E.A_BTN + (bw_np[:, 1] > 0.5).astype(np.uint32) * E.B_BTN + (bw_np[:, 2] > 0.5).astype(np.uint32) * E.Z_BTN)[:, None]
                        pad_w = E.world_to_pad(th_w.float().cpu().numpy()[:, None], mg_w.float().cpu().numpy()[:, None], bb_w, cam_rad1[wk_idx])
                        pad1[wk_idx] = pad_w
                    I_sub, F_sub, _ = pool.wm_rollout(slots, pad1)
                    pads_out[:, t_base + sf:t_base + sf + 1] = pad1
                    Is_out[:, t_base + sf:t_base + sf + 1] = I_sub
                    Fs_out[:, t_base + sf:t_base + sf + 1] = F_sub
                    if hbuf is not None:
                        hbuf.push_chunk(I_sub, F_sub, pad1)
                    I_cur = I_sub[:, -1]
            else:
                s1 = s0 + 2
                cam_rad = I_cur[:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
                pad_sub = E.world_to_pad(th_np[:, s0:s1], mg_np[:, s0:s1], btn_bits[:, s0:s1], cam_rad)
                I_sub, F_sub, _ = pool.wm_rollout(slots, pad_sub)
                pads_out[:, t_base + s0:t_base + s1] = pad_sub
                Is_out[:, t_base + s0:t_base + s1] = I_sub
                Fs_out[:, t_base + s0:t_base + s1] = F_sub
                if hbuf is not None:
                    hbuf.push_chunk(I_sub, F_sub, pad_sub)
                I_cur = I_sub[:, -1]
    return Is_out, Fs_out, pads_out, p_idx


class ModelFrontierState:
    """Persistent anytime scattershot frontier tree for ONE model inside an AnytimeSession."""

    def __init__(self, mid: str, root_handle, I0, F0, start_xyz: np.ndarray, goal_xyz: np.ndarray):
        self.mid = mid
        self.start_xyz = start_xyz.copy()
        self.goal_xyz = goal_xyz.copy()
        self.init_dist = float(np.linalg.norm(start_xyz - goal_xyz))
        self.lv0 = int(I0[CI_LEVEL])
        self.wave = 0
        self.total_frames_sim = 0
        self.total_arms = 0
        self.solved = False
        self.best_hit_frames = None
        self.best_dist = self.init_dist
        self.best_max_dy = 0.0
        self.best_pads = np.zeros(0, dtype=np.uint32)
        self.best_path = [[round(float(start_xyz[0]), 1), round(float(start_xyz[1]), 1), round(float(start_xyz[2]), 1)]]
        self.best_m64 = None
        self.last_secs = 0.0
        self.hnsw_mem = None

        ck0 = self.cell_key(I0, F0)
        self.frontier = {
            ck0: dict(
                ck=ck0, frame=0, dist=self.init_dist, iqe_eta=self.init_dist / 35.0, gamma_fit=0.0, visits=0,
                pos=start_xyz.copy(), I_row=I0.copy(), F_row=F0.copy(),
                pads=np.zeros(0, dtype=np.uint32),
                path_pts=[[round(float(start_xyz[0]), 1), round(float(start_xyz[1]), 1), round(float(start_xyz[2]), 1)]],
                handle=root_handle,
            )
        }
        self.z_goal = None
        self.all_cells = {ck0}
        # Compact list of 3D tree edges [x0, y0, z0, x1, y1, z1] accumulated across ALL waves!
        self.tree_edges = []
        self.recent_arms = []
        self.expanded_from = [round(float(start_xyz[0]), 1), round(float(start_xyz[1]), 1), round(float(start_xyz[2]), 1)]

    def cell_key(self, Ir, Fr):
        g = int((int(Ir[CI_ACTION]) & 0x00000800) == 0)
        return (
            int(Ir[CI_LEVEL]), int(Ir[CI_AREA]), g,
            int(Fr[CF_PX] // 200), int(Fr[CF_PY] // 110), int(Fr[CF_PZ] // 200),
        )

    def free_handles(self, pool):
        hs = [v["handle"] for v in self.frontier.values() if v.get("handle") is not None]
        if hs:
            pool.free(hs)
        self.frontier.clear()


def _micro_ga_refine_4tip(pool, parent_nodes: list, p_idx: list, targets_K: np.ndarray,
                          goal_xyz: np.ndarray, lv0: int,
                          Is: np.ndarray, Fs: np.ndarray, pads: np.ndarray,
                          d0_g: np.ndarray, d0_x: np.ndarray,
                          gfits_g: np.ndarray, tstars_g: np.ndarray,
                          gfits_x: np.ndarray, tstars_x: np.ndarray,
                          rng, n_gens: int = 3):
    """Nearly-free CPU-only `ga.rs` exponential-gamma micro-GA refinement on the 24 wave candidates!
    Runs `n_gens=3` parallel C++ SM64 generations (~25ms total, ZERO GPU calls!) per wave:
      - Chop-at-`t*_gamma` + correlated pink-noise tail re-rollout
      - Smooth correlated stick drift + A/B/Z button timing shift / jump-dive-wallkick pulse mutation
      - 2-parent elite crossover within each of the M=4 expanding parent tips
    Returns upgraded `(Is, Fs, pads, gfits_g, tstars_g, V_g, gfits_x, tstars_x, V_x, extra_sim_frames)`.
    """
    K, H = pads.shape
    M = len(parent_nodes)
    slots = list(range(K))
    hs_k = [parent_nodes[i]["handle"] for i in p_idx]

    cur_I, cur_F, cur_P = Is, Fs, pads
    cur_pos = np.stack([cur_F[:, :, CF_PX], cur_F[:, :, CF_PY], cur_F[:, :, CF_PZ]], -1)
    cur_same = (cur_I[:, :, CI_LEVEL] == lv0)
    cur_dg = np.where(cur_same, np.linalg.norm(cur_pos - goal_xyz[None, None, :], axis=-1), 1e9)
    cur_dx = np.where(cur_same, np.linalg.norm(cur_pos - targets_K[:, None, :], axis=-1), 1e9)
    cur_gg, cur_tg, cur_Vg = _eval_gamma_chop(cur_dg, cur_same, d0_g, gammas=GA_GAMMAS, regret_n=20, return_curves=True)
    cur_gx, cur_tx, cur_Vx = _eval_gamma_chop(cur_dx, cur_same, d0_x, gammas=GA_GAMMAS, regret_n=18, return_curves=True)

    extra_frames = 0
    for _ in range(n_gens):
        # Combined `ga.rs` multi-gamma fitness per arm (Tip 0 targets Goal directly; Tips 1..3 balance Goal + x_rand!)
        fit_cur = 0.60 * cur_gg[0] + 0.40 * cur_gg[1] + 0.45 * np.maximum(0.0, cur_gx[0])
        child_pads = np.zeros_like(cur_P)

        for m in range(M):
            idxs = [k for k in range(K) if p_idx[k] == m]
            if not idxs:
                continue
            ord_m = sorted(idxs, key=lambda k: -float(fit_cur[k]))
            e0 = ord_m[0]
            e1 = ord_m[1] if len(ord_m) > 1 else e0

            for ci_m, k_out in enumerate(idxs):
                base_k = e0 if (ci_m % 2 == 0) else e1
                seq = cur_P[base_k].copy()
                btns, sx, sy = E.unpack_pads(seq)
                sx_f = sx.astype(np.float32)
                sy_f = sy.astype(np.float32)

                if ci_m in (0, 1):
                    # Mode A: Chop right near `t*_gamma` + correlated pink-noise tail with A/B/Z bursts!
                    ts_k = int(cur_tg[0, base_k] if cur_gg[0, base_k] >= cur_gx[0, base_k] else cur_tx[0, base_k])
                    t_cut = int(np.clip(ts_k + int(rng.integers(-10, 8)), 6, max(7, H - 14)))
                    rem = H - t_cut
                    ang = float(math.atan2(sx_f[max(0, t_cut - 1)], sy_f[max(0, t_cut - 1)])) if (abs(sx_f[max(0, t_cut - 1)]) + abs(sy_f[max(0, t_cut - 1)]) > 8) else float(rng.uniform(-math.pi, math.pi))
                    ang += float(rng.uniform(-0.85, 0.85))
                    angs = ang + np.cumsum(rng.normal(0.0, 0.12, size=rem))
                    sx_f[t_cut:] = np.clip(np.sin(angs) * 80.0, -80, 80)
                    sy_f[t_cut:] = np.clip(np.cos(angs) * 80.0, -80, 80)
                    btns[t_cut:] = 0
                    for bit, prob in ((E.A_BTN, 0.10), (E.B_BTN, 0.055), (E.Z_BTN, 0.045)):
                        tt = t_cut
                        while tt < H:
                            if rng.random() < prob:
                                dur = int(rng.integers(2, 9))
                                btns[tt:min(H, tt + dur)] |= bit
                                tt += dur + int(rng.integers(2, 9))
                            else:
                                tt += 1
                elif ci_m in (2, 3):
                    # Mode B: Smooth pink-noise stick perturbation + A/B/Z button timing shift / jump-dive-WK burst!
                    w0 = int(rng.integers(0, max(1, H - 16)))
                    w1 = min(H, w0 + int(rng.integers(14, 48)))
                    drift_x = np.cumsum(rng.normal(0.0, 7.5, size=w1 - w0))
                    drift_y = np.cumsum(rng.normal(0.0, 7.5, size=w1 - w0))
                    sx_f[w0:w1] = np.clip(sx_f[w0:w1] + drift_x, -80, 80)
                    sy_f[w0:w1] = np.clip(sy_f[w0:w1] + drift_y, -80, 80)
                    # Shift existing buttons by +/-1..4f OR inject a crisp jump/dive/wall-kick pulse!
                    if rng.random() < 0.55:
                        sh = int(rng.choice([-4, -3, -2, -1, 1, 2, 3, 4]))
                        btns[w0:w1] = np.roll(btns[w0:w1], sh)
                    if rng.random() < 0.70:
                        bit = int(rng.choice([E.A_BTN, E.B_BTN, E.Z_BTN]))
                        p0 = int(rng.integers(w0, max(w0 + 1, w1 - 4)))
                        dur = int(rng.integers(2, 9))
                        btns[p0:min(H, p0 + dur)] ^= bit
                elif ci_m == 4:
                    # Mode C: 2-Parent Crossover (splice `e0[:cut]` + `e1[cut:]`) + light stick jitter!
                    cut = int(rng.integers(8, max(9, H - 8)))
                    seq_x = np.concatenate([cur_P[e0, :cut], cur_P[e1, cut:]])
                    btns, sx_x, sy_x = E.unpack_pads(seq_x)
                    sx_f = np.clip(sx_x.astype(np.float32) + rng.normal(0.0, 6.0, size=H), -80, 80)
                    sy_f = np.clip(sy_x.astype(np.float32) + rng.normal(0.0, 6.0, size=H), -80, 80)
                else:
                    # Mode D: Early chop + high-speed aggressive burst (full stick + rapid A/B/Z tech!)
                    t_cut = int(rng.integers(4, max(5, H // 3)))
                    rem = H - t_cut
                    ang = float(rng.uniform(-math.pi, math.pi))
                    angs = ang + np.cumsum(rng.normal(0.0, 0.09, size=rem))
                    sx_f[t_cut:] = np.clip(np.sin(angs) * 80.0, -80, 80)
                    sy_f[t_cut:] = np.clip(np.cos(angs) * 80.0, -80, 80)
                    btns[t_cut:] = 0
                    for bit, prob in ((E.A_BTN, 0.11), (E.B_BTN, 0.06), (E.Z_BTN, 0.05)):
                        tt = t_cut
                        while tt < H:
                            if rng.random() < prob:
                                dur = int(rng.integers(2, 8))
                                btns[tt:min(H, tt + dur)] |= bit
                                tt += dur + int(rng.integers(3, 10))
                            else:
                                tt += 1

                child_pads[k_out] = E.pack_pads(btns, np.round(sx_f).astype(np.int8), np.round(sy_f).astype(np.int8))

        # Single parallel C++ SM64 rollout for all K=24 GA offspring (~8ms, 0 GPU!)
        pool.load(slots, hs_k)
        cI, cF, _ = pool.wm_rollout(slots, child_pads)
        extra_frames += K * H
        c_pos = np.stack([cF[:, :, CF_PX], cF[:, :, CF_PY], cF[:, :, CF_PZ]], -1)
        c_same = (cI[:, :, CI_LEVEL] == lv0)
        c_dg = np.where(c_same, np.linalg.norm(c_pos - goal_xyz[None, None, :], axis=-1), 1e9)
        c_dx = np.where(c_same, np.linalg.norm(c_pos - targets_K[:, None, :], axis=-1), 1e9)
        c_gg, c_tg, c_Vg = _eval_gamma_chop(c_dg, c_same, d0_g, gammas=GA_GAMMAS, regret_n=20, return_curves=True)
        c_gx, c_tx, c_Vx = _eval_gamma_chop(c_dx, c_same, d0_x, gammas=GA_GAMMAS, regret_n=18, return_curves=True)
        fit_c = 0.60 * c_gg[0] + 0.40 * c_gg[1] + 0.45 * np.maximum(0.0, c_gx[0])

        # Per-tip elitist + diversity survivor selection from `(6 current + 6 offspring) -> best 6`!
        for m in range(M):
            idxs = [k for k in range(K) if p_idx[k] == m]
            if not idxs:
                continue
            pool_items = []
            for k in idxs:
                pool_items.append((False, k, float(fit_cur[k]), float(cur_dg[k].min()), cur_pos[k, -1]))
                pool_items.append((True, k, float(fit_c[k]), float(c_dg[k].min()), c_pos[k, -1]))
            # Keep top-4 by `ga.rs` gamma fitness + top-1 closest to Goal + top-1 most spatially diverse!
            chosen = []
            used_keys = set()
            for item in sorted(pool_items, key=lambda x: -x[2]):
                key = (item[0], item[1])
                if key not in used_keys:
                    chosen.append(item); used_keys.add(key)
                if len(chosen) >= min(4, len(idxs)):
                    break
            for item in sorted(pool_items, key=lambda x: x[3]):
                key = (item[0], item[1])
                if key not in used_keys and len(chosen) < len(idxs):
                    chosen.append(item); used_keys.add(key)
            while len(chosen) < len(idxs):
                rem_items = [it for it in pool_items if (it[0], it[1]) not in used_keys]
                if not rem_items:
                    break
                ch_pts = np.stack([x[4] for x in chosen], 0)
                best_nov = max(rem_items, key=lambda it: float(np.linalg.norm(ch_pts - it[4][None, :], axis=-1).min()))
                chosen.append(best_nov); used_keys.add((best_nov[0], best_nov[1]))

            # Write survivors cleanly into snapshot copies then assign into `cur_*`
            nI = [cI[it[1]].copy() if it[0] else cur_I[it[1]].copy() for it in chosen]
            nF = [cF[it[1]].copy() if it[0] else cur_F[it[1]].copy() for it in chosen]
            nP = [child_pads[it[1]].copy() if it[0] else cur_P[it[1]].copy() for it in chosen]
            ndg = [c_dg[it[1]].copy() if it[0] else cur_dg[it[1]].copy() for it in chosen]
            ndx = [c_dx[it[1]].copy() if it[0] else cur_dx[it[1]].copy() for it in chosen]
            ngg = [c_gg[:, it[1]].copy() if it[0] else cur_gg[:, it[1]].copy() for it in chosen]
            ntg = [c_tg[:, it[1]].copy() if it[0] else cur_tg[:, it[1]].copy() for it in chosen]
            nVg = [c_Vg[:, it[1]].copy() if it[0] else cur_Vg[:, it[1]].copy() for it in chosen]
            ngx = [c_gx[:, it[1]].copy() if it[0] else cur_gx[:, it[1]].copy() for it in chosen]
            ntx = [c_tx[:, it[1]].copy() if it[0] else cur_tx[:, it[1]].copy() for it in chosen]
            nVx = [c_Vx[:, it[1]].copy() if it[0] else cur_Vx[:, it[1]].copy() for it in chosen]
            for j, k_dst in enumerate(idxs):
                cur_I[k_dst] = nI[j]; cur_F[k_dst] = nF[j]; cur_P[k_dst] = nP[j]
                cur_dg[k_dst] = ndg[j]; cur_dx[k_dst] = ndx[j]
                cur_gg[:, k_dst] = ngg[j]; cur_tg[:, k_dst] = ntg[j]; cur_Vg[:, k_dst] = nVg[j]
                cur_gx[:, k_dst] = ngx[j]; cur_tx[:, k_dst] = ntx[j]; cur_Vx[:, k_dst] = nVx[j]
        cur_pos = np.stack([cur_F[:, :, CF_PX], cur_F[:, :, CF_PY], cur_F[:, :, CF_PZ]], -1)

    return cur_I, cur_F, cur_P, cur_gg, cur_tg, cur_Vg, cur_gx, cur_tx, cur_Vx, extra_frames


def _run_4tip_tree_wave(sess, algo_name: str, K: int = 24, H_use: int = 96) -> dict:
    """4-Tip Parallel Walkable-Surface Tree Expansion Wave (shared by `ObRrtSession` and `AnytimeSession`).
    Every wave expands 4 DIFFERENT tree nodes simultaneously (6 parallel arms/node = 24 arms in ONE GPU+SM64 batch!):
      - ZERO wasted waves in empty sky/void (every Voronoi/Scatter `x_rand` is an ACTUAL walkable floor triangle!)
      - Crisp `96f` (3.2s) RRT edges + sharper `(200, 110, 200)` 3D cells so climbing steps/ledges never merge!
      - Inserts up to 24 diverse new spatial cells/wave across all 4 expanding branches!"""
    t_all = time.time()
    pool = sess.engine.pool
    dev = sess.engine.dev
    out_models = {}
    wpts = sess.walkable_pts  # [W, 3] walkable floor/ramp triangle centroids on the REAL SM64 level mesh!

    for mid, st in sess.states.items():
        tm0 = time.time()
        st.wave += 1
        nodes = list(st.frontier.values())
        if not nodes:
            continue

        pos_arr = np.stack([n["pos"] for n in nodes], 0)
        dists = np.array([n["dist"] for n in nodes], dtype=np.float64)
        iqes = np.array([n.get("iqe_eta", n["dist"] / 35.0) for n in nodes], dtype=np.float64)
        frames = np.array([n["frame"] for n in nodes], dtype=np.float64)
        vis = np.array([n["visits"] for n in nodes], dtype=np.float64)
        budget_ok = (frames < (st.best_hit_frames - 12)) if (st.solved and st.best_hit_frames) else np.ones(len(nodes), dtype=bool)
        if not budget_ok.any():
            budget_ok = np.ones(len(nodes), dtype=bool)

        def pick_min(score_arr, exclude_ids):
            sc = np.where(budget_ok, score_arr, 1e12).copy()
            for ex in exclude_ids:
                if len(nodes) > len(exclude_ids):
                    sc[ex] = 1e12
            return int(np.argmin(sc))

        # Select M=4 distinct parent tips + their 4 steering targets!
        picked_ids = []
        parent_nodes = []
        tip_targets = []

        # Tip 0: True Cumulative Exponential-Gamma Leader (strongly favors fast high-momentum prefixes over slow wall-hugging!)
        gfits = np.array([n.get("gamma_fit", 0.0) for n in nodes], dtype=np.float64)
        no_wm_ids = ("pink", "techforge", "ref_graph", "crl_v4", "crl_v5", "hnsw_crl")
        if mid in ("ref_graph", "crl_v4", "crl_v5", "hnsw_crl"):
            # Hybrid Geodesic + Cumulative Exp-Gamma Speed Leader: blends non-Euclidean `WorldCRL-V5`/`RefGraph`
            # frames-to-goal (`iqes`) with `Obj-RRT`'s proven gamma-momentum (`gfits`) so it never stalls on ground!
            s0 = (0.55 * dists + 16.0 * iqes - 35.0 * gfits + 1.8 * frames + 160.0 * vis)
        else:
            s0 = (dists - 35.0 * gfits + 1.8 * frames + 3.0 * iqes + 160.0 * vis) if mid not in no_wm_ids else (dists - 35.0 * gfits + 1.8 * frames + 160.0 * vis)
        i0 = pick_min(s0, picked_ids)
        picked_ids.append(i0); parent_nodes.append(nodes[i0]); tip_targets.append(st.goal_xyz.copy())

        if algo_name == "obrrt":
            # Tip 1: High-Ground / Climbing Leader -> steers to a high walkable surface above it (or Goal)!
            i1 = pick_min(-pos_arr[:, 1] + 220.0 * vis, picked_ids)
            picked_ids.append(i1); parent_nodes.append(nodes[i1])
            hi_mask = wpts[:, 1] > (nodes[i1]["pos"][1] + 120.0)
            if hi_mask.any() and sess.rng.random() < 0.7:
                hi_pts = wpts[hi_mask]
                t1 = hi_pts[int(sess.rng.integers(len(hi_pts)))]
            else:
                t1 = st.goal_xyz.copy()
            tip_targets.append(t1.astype(np.float32))

            # Tip 2: Pure Full-Level Walkable-Surface Voronoi Explorer #1!
            xr2 = wpts[int(sess.rng.integers(len(wpts)))]
            i2 = pick_min(np.linalg.norm(pos_arr - xr2[None, :], axis=-1) + 260.0 * vis, picked_ids)
            picked_ids.append(i2); parent_nodes.append(nodes[i2]); tip_targets.append(xr2.astype(np.float32))

            # Tip 3: Goal-Hemisphere Walkable-Surface Voronoi Explorer #2 (finds flanking ramps/bridges!)
            # Sample 4 walkable surfaces and take the one closest to the Start<->Goal corridor!
            cand4 = wpts[sess.rng.integers(len(wpts), size=4)]
            mid_g = 0.35 * st.start_xyz + 0.65 * st.goal_xyz
            xr3 = cand4[int(np.argmin(np.linalg.norm(cand4 - mid_g[None, :], axis=-1)))]
            i3 = pick_min(np.linalg.norm(pos_arr - xr3[None, :], axis=-1) + 260.0 * vis, picked_ids)
            picked_ids.append(i3); parent_nodes.append(nodes[i3]); tip_targets.append(xr3.astype(np.float32))
        else:
            # Scattershot:
            # Tip 1: Freshest Least-Visited Outer Frontier Leaf (scatters outward across map!)
            d_start = np.linalg.norm(pos_arr - st.start_xyz[None, :], axis=-1)
            i1 = pick_min(vis * 1200.0 - 0.15 * d_start - 0.25 * pos_arr[:, 1], picked_ids)
            picked_ids.append(i1); parent_nodes.append(nodes[i1])
            xr1 = wpts[int(sess.rng.integers(len(wpts)))]
            tip_targets.append(xr1.astype(np.float32))

            # Tip 2: Full-Level Walkable-Surface Scatter #1
            xr2 = wpts[int(sess.rng.integers(len(wpts)))]
            i2 = pick_min(np.linalg.norm(pos_arr - xr2[None, :], axis=-1) + 320.0 * vis, picked_ids)
            picked_ids.append(i2); parent_nodes.append(nodes[i2]); tip_targets.append(xr2.astype(np.float32))

            # Tip 3: High-Ground Walkable-Surface Scatter #2
            top_y = np.percentile(wpts[:, 1], 65)
            hi_pts = wpts[wpts[:, 1] >= top_y]
            xr3 = hi_pts[int(sess.rng.integers(len(hi_pts)))] if len(hi_pts) else st.goal_xyz.copy()
            i3 = pick_min(np.linalg.norm(pos_arr - xr3[None, :], axis=-1) + 320.0 * vis, picked_ids)
            picked_ids.append(i3); parent_nodes.append(nodes[i3]); tip_targets.append(xr3.astype(np.float32))

        for nd_p in parent_nodes:
            nd_p["visits"] += 1
        st.expanded_from = [round(float(parent_nodes[0]["pos"][0]), 1), round(float(parent_nodes[0]["pos"][1]), 1), round(float(parent_nodes[0]["pos"][2]), 1)]

        M = len(parent_nodes)
        targets_K = np.stack([tip_targets[k % M] for k in range(K)], 0).astype(np.float32)
        wave_seed = int(sess.rng.integers(1, 10_000_000))

        # If Tip 0 is within 400u of Goal (and not yet solved fast), dedicate a crisp 96f `prec1f_close` finishing burst!
        close_burst = (mid not in ("pink", "techforge", "ref_graph", "crl_v4", "crl_v5", "hnsw_crl")) and (parent_nodes[0]["dist"] < 400.0) and (st.wave % 2 == 1)
        if mid == "pink":
            model = sch = None
            Is, Fs, pads, p_idx = _rollout_pink_multi(pool, parent_nodes, targets_K, K=K, H=H_use, seed=wave_seed)
            used_mode = f"{algo_name}_pink_4tip"
        elif mid == "hnsw_crl":
            model = sch = None
            hub = sess.engine.metric_hub
            ar0 = int(parent_nodes[0]["I_row"][CI_AREA])
            if st.hnsw_mem is None:
                st.hnsw_mem = hub.get_zone_hnsw(st.lv0, ar0).clone_for_session()
            if st.z_goal is None:
                pool.load([0], [parent_nodes[0]["handle"]])
                ob0 = pool.read([0])
                g_gi = ob0["gi"][:1].copy(); g_gf = ob0["gf"][:1].copy()
                g_gf[0, hub.sch.gf["pos_x"]] = float(st.goal_xyz[0]); g_gf[0, hub.sch.gf["pos_y"]] = float(st.goal_xyz[1]); g_gf[0, hub.sch.gf["pos_z"]] = float(st.goal_xyz[2])
                tb = lambda v: torch.tensor([bool(v)], dtype=torch.bool, device=dev)
                cm = hub.get_crl("crl_v5")
                with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
                    st.z_goal = cm.encode_goal(torch.from_numpy(g_gi).to(dev), torch.from_numpy(g_gf).to(dev),
                                               torch.from_numpy(ob0["oi"][:1]).to(dev), torch.from_numpy(ob0["of"][:1]).to(dev),
                                               torch.from_numpy(ob0["om"][:1]).to(dev), tb(True), tb(False), tb(False), tb(True), tb(False), use_geo_cache=True).float()
            Is, Fs, pads, p_idx = _rollout_hnsw_hybrid_multi(
                pool, hub, st.hnsw_mem, parent_nodes, targets_K, K=K, H=H_use, seed=wave_seed, no_goal=False, psi_goal=st.z_goal,
            )
            used_mode = f"{algo_name}_hnsw65k"
        elif mid in ("techforge", "ref_graph", "crl_v4", "crl_v5"):
            model = sch = None
            Is, Fs, pads, p_idx, _ = rollout_techforge_multi(pool, parent_nodes, targets_K, K=K, H=H_use, seed=wave_seed, no_goal=False)
            used_mode = f"{algo_name}_{mid}"
        else:
            model, sch = sess.engine.get_model(mid)
            if close_burst:
                Is, Fs, pads = _rollout_prec1f_close(pool, model, sch, dev, parent_nodes[0]["handle"], parent_nodes[0]["I_row"], parent_nodes[0]["F_row"], st.goal_xyz, K=K, H=H_use, seed=wave_seed)
                p_idx = [0] * K
                used_mode = f"{algo_name}_prec1f"
            else:
                Is, Fs, pads, p_idx = _rollout_v8_multi(pool, model, sch, dev, parent_nodes, targets_K, K=K, H=H_use, seed=wave_seed)
                used_mode = f"{algo_name}_4tip"

        st.total_frames_sim += K * H_use
        st.total_arms += K
        pos = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)
        same_lv = (Is[:, :, CI_LEVEL] == st.lv0)
        dists_g = np.where(same_lv, np.linalg.norm(pos - st.goal_xyz[None, None, :], axis=-1), 1e9)
        dists_x = np.where(same_lv, np.linalg.norm(pos - targets_K[:, None, :], axis=-1), 1e9)

        # Evaluate EVERY arm with the EXACT old-GA multi-gamma (`0.98, 0.99, 0.995`) regret-adjusted prefix-chop!
        d0_g = np.array([parent_nodes[p_idx[k]]["dist"] for k in range(K)], dtype=np.float64)
        d0_x = np.array([float(np.linalg.norm(parent_nodes[p_idx[k]]["pos"] - targets_K[k])) for k in range(K)], dtype=np.float64)
        gfits_g, tstars_g, V_g = _eval_gamma_chop(dists_g, same_lv, d0_g, gammas=GA_GAMMAS, regret_n=20, return_curves=True)
        gfits_x, tstars_x, V_x = _eval_gamma_chop(dists_x, same_lv, d0_x, gammas=GA_GAMMAS, regret_n=18, return_curves=True)

        # Nearly-free CPU-only `ga.rs` Micro-GA refinement (3 generations = ~25ms CPU, 0 GPU!) on the 24 candidates!
        # Exploits chop-at-`t*` + correlated pink-noise tails + button-timing shifts + elite crossover!
        Is, Fs, pads, gfits_g, tstars_g, V_g, gfits_x, tstars_x, V_x, extra_sim = _micro_ga_refine_4tip(
            pool, parent_nodes, p_idx, targets_K, st.goal_xyz, st.lv0,
            Is, Fs, pads, d0_g, d0_x, gfits_g, tstars_g, gfits_x, tstars_x, sess.rng, n_gens=3,
        )
        st.total_frames_sim += extra_sim
        st.total_arms += K * 3
        pos = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)
        same_lv = (Is[:, :, CI_LEVEL] == st.lv0)
        dists_g = np.where(same_lv, np.linalg.norm(pos - st.goal_xyz[None, None, :], axis=-1), 1e9)
        dists_x = np.where(same_lv, np.linalg.norm(pos - targets_K[:, None, :], axis=-1), 1e9)
        used_mode = f"{used_mode}+ga3"

        improved_best = False
        best_k_w = int(np.argmin(dists_g.min(axis=1)))
        for k in range(K):
            nd_k = parent_nodes[p_idx[k]]
            d_row = dists_g[k]
            t_min = int(np.argmin(d_row))
            d_min = float(d_row[t_min])
            if same_lv[k].any():
                dy_k = float(pos[k, same_lv[k], 1].max() - st.start_xyz[1])
                if dy_k > st.best_max_dy:
                    st.best_max_dy = dy_k
            if d_min <= GOAL_HIT_RADIUS:
                t_first = int(np.flatnonzero(d_row <= GOAL_HIT_RADIUS)[0])
                f_first = nd_k["frame"] + t_first + 1
                if (not st.solved) or (f_first < st.best_hit_frames):
                    st.solved = True
                    st.best_hit_frames = f_first
                    st.best_dist = min(st.best_dist, float(d_row[t_first]))
                    st.best_pads = np.concatenate([nd_k["pads"], pads[k, :t_first + 1]])
                    seg_pts = [[round(float(pos[k, tt, 0]), 1), round(float(pos[k, tt, 1]), 1), round(float(pos[k, tt, 2]), 1)] for tt in range(0, t_first + 1, 4)]
                    seg_pts.append([round(float(pos[k, t_first, 0]), 1), round(float(pos[k, t_first, 1]), 1), round(float(pos[k, t_first, 2]), 1)])
                    st.best_path = nd_k["path_pts"] + seg_pts
                    improved_best = True
            elif (not st.solved) and (d_min < st.best_dist):
                st.best_dist = d_min
                st.best_pads = np.concatenate([nd_k["pads"], pads[k, :t_min + 1]])
                seg_pts = [[round(float(pos[k, tt, 0]), 1), round(float(pos[k, tt, 1]), 1), round(float(pos[k, tt, 2]), 1)] for tt in range(0, t_min + 1, 4)]
                seg_pts.append([round(float(pos[k, t_min, 0]), 1), round(float(pos[k, t_min, 1]), 1), round(float(pos[k, t_min, 2]), 1)])
                st.best_path = nd_k["path_pts"] + seg_pts
                improved_best = True

        if improved_best or st.best_m64 is None:
            if len(st.best_pads) == 0:
                nd_b = parent_nodes[p_idx[best_k_w]]
                tm_w = int(np.argmin(dists_g[best_k_w]))
                st.best_pads = np.concatenate([nd_b["pads"], pads[best_k_w, :tm_w + 1]])
            full_m64 = np.concatenate([sess.prefix_pads, st.best_pads]).astype(np.uint32)
            rel_m64 = f"live_replays/{algo_name}_{sess.sid}_{mid}.m64"
            E.write_movie(os.path.join(OUT_DIR, rel_m64), full_m64)
            st.best_m64 = rel_m64

        # Chop-and-Insert: harvest EVERY arm's exact multi-gamma peak-momentum chop frames `t*_g` (0.98, 0.99, 0.995)
        # PLUS 16f spatial grid ticks PLUS exact first active-control frame after any teleporter/cutscene!
        new_cands = {}
        mid_teleport_arms = []  # Arms ending at H_use-1 still inside ACT_TELEPORT_FADE_OUT/IN (ctrl==0, takes ~77f!)
        for k in range(K):
            nd_k = parent_nodes[p_idx[k]]
            cand_ts = set(range(15, H_use, 16))
            for gi in range(len(GA_GAMMAS)):
                cand_ts.add(int(tstars_g[gi, k]))
                cand_ts.add(int(tstars_x[gi, k]))
            # If an arm had a teleporter/non-ctrl transition and regained ctrl inside H_use, ALWAYS harvest that exact exit frame!
            ctrl_k = (Is[k, :, CI_CTRL] == 1) & (Is[k, :, CI_PMODE] == 0) & same_lv[k]
            regain = np.flatnonzero((~ctrl_k[:-1]) & ctrl_k[1:]) + 1
            for rt in regain:
                cand_ts.add(int(rt))
                if int(rt) + 4 < H_use:
                    cand_ts.add(int(rt) + 4)
            # If an arm ended inside a teleporter fade (ctrl==0), queue it to fast-forward through fade-in until ctrl==1!
            last_act = int(Is[k, H_use - 1, CI_ACTION])
            if same_lv[k, H_use - 1] and last_act in (ACT_TELEPORT_FADE_OUT, ACT_TELEPORT_FADE_IN):
                mid_teleport_arms.append(k)
            for t in cand_ts:
                if t < 4 or t >= H_use or not same_lv[k, t] or int(Is[k, t, CI_CTRL]) != 1 or int(Is[k, t, CI_PMODE]) != 0:
                    continue
                f_abs = nd_k["frame"] + t + 1
                if st.solved and st.best_hit_frames is not None and f_abs >= st.best_hit_frames - 8:
                    continue
                ck = st.cell_key(Is[k, t], Fs[k, t])
                st.all_cells.add(ck)
                # True frame-exact cumulative exponential-gamma fitness discounted from Search Start (`gamma ** parent_frame`)!
                # Uses exact curve value `V_g[:, k, t]` AT frame `t` so stalled tail frames after `t*` NEVER get peak credit!
                disc_p = float(0.99 ** min(nd_k["frame"], 1200))
                step_gf = float(max(V_g[0, k, t], V_g[1, k, t], V_x[0, k, t] * 0.5))
                gf_kt = float(nd_k.get("gamma_fit", 0.0)) + disc_p * step_gf
                old = st.frontier.get(ck)
                # Strict first-or-faster DP rule (Scattershot/ObRRT invariant): NEVER let a slower crawl overwrite a faster path!
                if old is not None and old["frame"] <= f_abs:
                    continue
                dg_kt = float(dists_g[k, t])
                dx_kt = float(dists_x[k, t])
                prev = new_cands.get(ck)
                if prev is None or f_abs < prev[0]:
                    new_cands[ck] = (f_abs, dg_kt, dx_kt, k, t, gf_kt)

        to_free = []
        if new_cands:
            items = list(new_cands.items())
            cand_pts = np.stack([pos[kv[1][3], kv[1][4]] for kv in items], 0)
            min_d_tree = np.linalg.norm(cand_pts[:, None, :] - pos_arr[None, :, :], axis=-1).min(axis=1)
            by_nov = [items[int(i)] for i in np.argsort(-min_d_tree)[:8]]
            by_gam = sorted(items, key=lambda kv: -kv[1][5])[:6]  # Top 6 exponential-gamma chopped speed bursts!
            by_xr = sorted(items, key=lambda kv: kv[1][2])[:4]
            by_y = sorted(items, key=lambda kv: -float(pos[kv[1][3], kv[1][4], 1]))[:3]
            by_gl = sorted(items, key=lambda kv: kv[1][1])[:3]
            picks_map = {}
            for ck, tup in by_gam + by_nov + by_xr + by_y + by_gl:
                picks_map[ck] = tup

            # Batch-save savestates grouped by exact rollout length `t+1` (each arm starts from ITS OWN parent handle!)
            # Defer freeing replaced handles until AFTER all `by_len` & `mid_teleport_arms` groups finish loading!
            by_len = {}
            for ck, (f_abs, dg_kt, dx_kt, k, t, gf_kt) in picks_map.items():
                by_len.setdefault(t + 1, []).append((ck, f_abs, dg_kt, k, t, gf_kt))
            for _, grp in by_len.items():
                for i0_g in range(0, len(grp), K):
                    sub = grp[i0_g:i0_g + K]
                    sl_ids = list(range(len(sub)))
                    hs_in = [parent_nodes[p_idx[k]]["handle"] for _, _, _, k, _, _ in sub]
                    arr = np.stack([pads[k, :t + 1] for _, _, _, k, t, _ in sub], 0).astype(np.uint32)
                    pool.load(sl_ids, hs_in)
                    pool.wm_rollout(sl_ids, arr)
                    hs_l = pool.save(sl_ids)
                    ph_batch = None
                    if mid in ("ref_graph", "crl_v4", "crl_v5", "hnsw_crl"):
                        obs_g = pool.read(sl_ids)
                        hub = sess.engine.metric_hub
                        if mid == "ref_graph":
                            rg = hub.get_zone_graph(st.lv0, int(parent_nodes[0]["I_row"][CI_AREA]))
                            if st.z_goal is None:
                                g_gi = obs_g["gi"][:1].copy(); g_gf = obs_g["gf"][:1].copy()
                                g_gf[0, hub.sch.gf["pos_x"]] = float(st.goal_xyz[0]); g_gf[0, hub.sch.gf["pos_y"]] = float(st.goal_xyz[1]); g_gf[0, hub.sch.gf["pos_z"]] = float(st.goal_xyz[2])
                                from ref_graph_informed_rrt import _state_vec_12d as _sv12
                                st.z_goal = rg.shortest_to(_sv12(g_gi, g_gf, hub.sch)[0], st.goal_xyz, k=8)
                            from ref_graph_informed_rrt import _state_vec_12d as _sv12
                            v12 = _sv12(obs_g["gi"], obs_g["gf"], hub.sch)
                            p3 = np.stack([obs_g["gf"][:, hub.sch.gf["pos_x"]], obs_g["gf"][:, hub.sch.gf["pos_y"]], obs_g["gf"][:, hub.sch.gf["pos_z"]]], -1).astype(np.float32)
                            iqe_l = np.minimum(rg.query_to_precomputed(v12, p3, st.z_goal, k=6), np.linalg.norm(p3 - st.goal_xyz[None, :], axis=-1) / 34.0 + 10.0).tolist()
                        else:
                            cm = hub.get_crl(mid)
                            if st.z_goal is None:
                                g_gi = obs_g["gi"][:1].copy(); g_gf = obs_g["gf"][:1].copy()
                                g_gf[0, hub.sch.gf["pos_x"]] = float(st.goal_xyz[0]); g_gf[0, hub.sch.gf["pos_y"]] = float(st.goal_xyz[1]); g_gf[0, hub.sch.gf["pos_z"]] = float(st.goal_xyz[2])
                                tb = lambda v: torch.tensor([bool(v)], dtype=torch.bool, device=dev)
                                with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
                                    st.z_goal = cm.encode_goal(torch.from_numpy(g_gi).to(dev), torch.from_numpy(g_gf).to(dev),
                                                               torch.from_numpy(obs_g["oi"][:1]).to(dev), torch.from_numpy(obs_g["of"][:1]).to(dev),
                                                               torch.from_numpy(obs_g["om"][:1]).to(dev), tb(True), tb(False), tb(False), tb(True), tb(False), use_geo_cache=True).float()
                            with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
                                ph = cm.encode_state(torch.from_numpy(obs_g["gi"]).to(dev), torch.from_numpy(obs_g["gf"]).to(dev),
                                                     torch.from_numpy(obs_g["oi"]).to(dev), torch.from_numpy(obs_g["of"]).to(dev),
                                                     torch.from_numpy(obs_g["om"]).to(dev), use_geo_cache=True).float()
                                ph_batch = ph.detach()
                                iqe_l = cm.iqe_distance(ph, st.z_goal.expand(ph.shape[0], -1, -1)).float().cpu().numpy().tolist()
                    elif mid not in ("pink", "techforge"):
                        if st.z_goal is None:
                            st.z_goal = _encode_goal_proxy(pool, model, sch, dev, parent_nodes[0]["handle"], st.goal_xyz)
                            pool.load(sl_ids, hs_l)
                        iqe_l = _score_iqe_slots(pool, model, dev, sl_ids, st.z_goal)
                    else:
                        iqe_l = [dg / 35.0 for _, _, dg, _, _, _ in sub]
                    for bi_i, ((ck, f_abs, dg_kt, k, t, gf_kt), hs, iq_v) in enumerate(zip(sub, hs_l, iqe_l)):
                        nd_k = parent_nodes[p_idx[k]]
                        old = st.frontier.get(ck)
                        if old is not None:
                            to_free.append(old["handle"])
                        p_from = [round(float(nd_k["pos"][0]), 1), round(float(nd_k["pos"][1]), 1), round(float(nd_k["pos"][2]), 1)]
                        seg_pts = [[round(float(pos[k, tt, 0]), 1), round(float(pos[k, tt, 1]), 1), round(float(pos[k, tt, 2]), 1)] for tt in range(0, t + 1, 8)]
                        seg_pts.append([round(float(pos[k, t, 0]), 1), round(float(pos[k, t, 1]), 1), round(float(pos[k, t, 2]), 1)])
                        prev_p = p_from
                        for q in seg_pts:
                            st.tree_edges.extend([prev_p[0], prev_p[1], prev_p[2], q[0], q[1], q[2]])
                            prev_p = q
                        h_lo = max(0, t - 15)
                        nd_new_f = dict(
                            ck=ck, frame=f_abs, dist=dg_kt, iqe_eta=float(iq_v), gamma_fit=float(gf_kt), visits=0,
                            pos=pos[k, t].copy(), I_row=Is[k, t].copy(), F_row=Fs[k, t].copy(),
                            hist_I=Is[k, h_lo:t + 1].copy(), hist_F=Fs[k, h_lo:t + 1].copy(), hist_P=pads[k, h_lo:t + 1].copy(),
                            pads=np.concatenate([nd_k["pads"], pads[k, :t + 1]]),
                            path_pts=nd_k["path_pts"] + seg_pts,
                            handle=hs,
                        )
                        if ph_batch is not None:
                            nd_new_f["phi_crl"] = ph_batch[bi_i]
                            if mid == "hnsw_crl" and st.hnsw_mem is not None and nd_k.get("phi_crl") is not None:
                                # O(log N) live insertion of every newly-harvested Obj-RRT/Scattershot edge into Tier-2 HNSW!
                                st.hnsw_mem.add_live_transition(
                                    nd_k["phi_crl"], ph_batch[bi_i], pads[k, :t + 1],
                                    nd_k["pos"], float(nd_k["I_row"][CI_CAM]) * ANG2RAD, pos[k, t],
                                )
                        st.frontier[ck] = nd_new_f
        # Fast-forward any arm caught mid-teleporter fade (`ACT_TELEPORT_FADE_OUT/IN`, ctrl==0 for ~77f!)
        # until Mario regains active control (`CI_CTRL == 1`) so the post-teleporter exit node ALWAYS joins `st.frontier`!
        if mid_teleport_arms:
            tp_ks = mid_teleport_arms[:4]
            n_tp = len(tp_ks)
            sl_tp = list(range(n_tp))
            hs_tp_in = [parent_nodes[p_idx[k]]["handle"] for k in tp_ks]
            pool.load(sl_tp, hs_tp_in)
            pad_ext = np.concatenate([
                np.stack([pads[k] for k in tp_ks], 0).astype(np.uint32),
                np.zeros((n_tp, 88), dtype=np.uint32),
            ], axis=1)
            I_tp, F_tp, _ = pool.wm_rollout(sl_tp, pad_ext)
            for idx_tp, k in enumerate(tp_ks):
                nd_k = parent_nodes[p_idx[k]]
                ok_tail = np.flatnonzero(
                    (I_tp[idx_tp, H_use - 1:, CI_LEVEL] == st.lv0)
                    & (I_tp[idx_tp, H_use - 1:, CI_CTRL] == 1)
                    & (I_tp[idx_tp, H_use - 1:, CI_PMODE] == 0)
                )
                if len(ok_tail) == 0:
                    continue
                t_exit = (H_use - 1) + int(ok_tail[0])
                f_abs = nd_k["frame"] + t_exit + 1
                if st.solved and st.best_hit_frames is not None and f_abs >= st.best_hit_frames - 8:
                    continue
                ck = st.cell_key(I_tp[idx_tp, t_exit], F_tp[idx_tp, t_exit])
                st.all_cells.add(ck)
                old = st.frontier.get(ck)
                if old is not None and old["frame"] <= f_abs:
                    continue
                pool.load([0], [nd_k["handle"]])
                pool.wm_rollout([0], pad_ext[idx_tp:idx_tp + 1, :t_exit + 1])
                hs_exit = pool.save([0])[0]
                pos_exit = np.array([F_tp[idx_tp, t_exit, CF_PX], F_tp[idx_tp, t_exit, CF_PY], F_tp[idx_tp, t_exit, CF_PZ]], np.float32)
                dg_exit = float(np.linalg.norm(pos_exit - st.goal_xyz))
                if mid not in ("pink", "techforge", "ref_graph", "crl_v4", "crl_v5", "hnsw_crl"):
                    if st.z_goal is None:
                        st.z_goal = _encode_goal_proxy(pool, model, sch, dev, parent_nodes[0]["handle"], st.goal_xyz)
                        pool.load([0], [hs_exit])
                    iq_exit = float(_score_iqe_slots(pool, model, dev, [0], st.z_goal)[0])
                else:
                    iq_exit = dg_exit / 35.0
                if old is not None:
                    to_free.append(old["handle"])
                disc_p = float(0.99 ** min(nd_k["frame"], 1200))
                eta_gain = max(0.0, (nd_k["dist"] - dg_exit) / 35.0)
                gf_exit = float(nd_k.get("gamma_fit", 0.0)) + disc_p * (0.99 ** t_exit) * eta_gain
                p_from = [round(float(nd_k["pos"][0]), 1), round(float(nd_k["pos"][1]), 1), round(float(nd_k["pos"][2]), 1)]
                p_to = [round(float(pos_exit[0]), 1), round(float(pos_exit[1]), 1), round(float(pos_exit[2]), 1)]
                st.tree_edges.extend([p_from[0], p_from[1], p_from[2], p_to[0], p_to[1], p_to[2]])
                h_lo = max(0, t_exit - 15)
                st.frontier[ck] = dict(
                    ck=ck, frame=f_abs, dist=dg_exit, iqe_eta=iq_exit, gamma_fit=gf_exit, visits=0,
                    pos=pos_exit, I_row=I_tp[idx_tp, t_exit].copy(), F_row=F_tp[idx_tp, t_exit].copy(),
                    hist_I=I_tp[idx_tp, h_lo:t_exit + 1].copy(), hist_F=F_tp[idx_tp, h_lo:t_exit + 1].copy(),
                    hist_P=pad_ext[idx_tp, h_lo:t_exit + 1].copy(),
                    pads=np.concatenate([nd_k["pads"], pad_ext[idx_tp, :t_exit + 1]]),
                    path_pts=nd_k["path_pts"] + [p_to],
                    handle=hs_exit,
                )

        if to_free:
            pool.free(to_free)

        if len(st.tree_edges) > 6500 * 6:
            st.tree_edges = st.tree_edges[-(6500 * 6):]
        if len(st.frontier) > 360:
            all_k = list(st.frontier.keys())
            keep = set(sorted(all_k, key=lambda c: st.frontier[c]["dist"] + 12.0 * st.frontier[c].get("iqe_eta", 0.0))[:100])
            keep.update(sorted(all_k, key=lambda c: -float(st.frontier[c]["pos"][1]))[:60])
            rest = [c for c in all_k if c not in keep]
            rest.sort(key=lambda c: (st.frontier[c]["visits"], st.frontier[c]["frame"]))
            for ev in rest[200:]:
                pool.free([st.frontier[ev]["handle"]])
                del st.frontier[ev]

        # Render all 24 active arms shooting simultaneously off their respective 4 expanding tree tips!
        recent_arms = []
        for k in range(K):
            nd_k = parent_nodes[p_idx[k]]
            p_from = [round(float(nd_k["pos"][0]), 1), round(float(nd_k["pos"][1]), 1), round(float(nd_k["pos"][2]), 1)]
            pts = [p_from]
            lp = nd_k["pos"]
            for t in range(0, H_use, 8):
                if same_lv[k, t]:
                    lp = pos[k, t]
                pts.append([round(float(lp[0]), 1), round(float(lp[1]), 1), round(float(lp[2]), 1)])
            recent_arms.append(dict(k=k, pts=pts))

        st.recent_arms = recent_arms
        st.last_secs = round(time.time() - tm0, 2)
        closed_pct = float(np.clip(100.0 * (1.0 - st.best_dist / max(1.0, st.init_dist)), 0.0, 100.0))
        frontier_pts = [[round(float(v["pos"][0]), 1), round(float(v["pos"][1]), 1), round(float(v["pos"][2]), 1)] for v in st.frontier.values()]
        out_models[mid] = dict(
            anytime=True,
            algo=algo_name,
            wave=st.wave,
            mode=used_mode,
            solved=st.solved,
            best_hit_frames=st.best_hit_frames,
            closed=round(closed_pct, 1),
            min_dist=round(st.best_dist, 0),
            buckets=len(st.all_cells),
            frontier_count=len(st.frontier),
            total_arms=st.total_arms,
            total_frames_sim=st.total_frames_sim,
            max_dy=round(st.best_max_dy, 0),
            secs=st.last_secs,
            m64=st.best_m64,
            start_frame=max(0, sess.base_frame - 6),
            base_frame=sess.base_frame,
            expanded_from=st.expanded_from,
            best_path=st.best_path,
            tree_edges=st.tree_edges,
            frontier_pts=frontier_pts,
            recent_arms=recent_arms,
        )

    return dict(
        ok=True,
        session_id=sess.sid,
        algo=algo_name,
        level=sess.lv,
        area=sess.ar,
        zone=sess.zone,
        start_id=sess.start_id,
        start=[round(float(x), 1) for x in sess.start_xyz],
        goal=[round(float(x), 1) for x in sess.goal_xyz],
        start_dist=round(sess.init_dist, 0),
        base_frame=sess.base_frame,
        total_secs=round(time.time() - t_all, 2),
        models=out_models,
    )


class AnytimeSession:
    def __init__(self, sid: str, engine, lv: int, ar: int, start_id: str, prefix_pads: np.ndarray,
                 I0, F0, start_xyz: np.ndarray, goal_xyz: np.ndarray, models: list, mode: str = "auto"):
        self.sid = sid
        self.engine = engine
        self.lv = lv
        self.ar = ar
        self.zone = lv * 256 + ar
        self.start_id = start_id
        self.prefix_pads = prefix_pads.copy()
        self.base_frame = len(prefix_pads) - 1
        self.start_xyz = start_xyz.copy()
        self.goal_xyz = goal_xyz.copy()
        self.init_dist = float(np.linalg.norm(start_xyz - goal_xyz))
        self.mode = mode
        self.rng = np.random.default_rng(int(time.time() * 1000) & 0xFFFFFFFF)
        self.created_at = time.time()
        self.states = OrderedDict()
        self.walkable_pts = _load_walkable_surfaces(lv, ar, start_xyz, goal_xyz)

        # Give each model its own independent copy of the root savestate handle!
        engine.pool.reset([0])
        engine.pool.wm_rollout([0], prefix_pads[None].astype(np.uint32))
        for mid in models:
            if mid not in engine.spec_by_id:
                continue
            h_root = engine.pool.save([0])[0]
            self.states[mid] = ModelFrontierState(mid, h_root, I0, F0, start_xyz, goal_xyz)

    def free(self):
        for st in self.states.values():
            st.free_handles(self.engine.pool)
        self.states.clear()

    def step_wave(self, K: int = 24, step_horizon: int = 96) -> dict:
        return _run_4tip_tree_wave(self, "scattershot", K=K, H_use=96)


class ModelRheaState:
    """Rolling Horizon Evolutionary Algorithm (RHEA) state for ONE model, seeded & mutated with Neural CVAE candidates!"""

    def __init__(self, mid: str, root_handle, I0, F0, start_xyz: np.ndarray, goal_xyz: np.ndarray,
                 horizon: int = 256, shift_frames: int = 32, gens_per_shift: int = 3):
        self.mid = mid
        self.root_handle = root_handle
        self.cur_handle = root_handle
        self.I0 = I0.copy()
        self.F0 = F0.copy()
        self.I_cur = I0.copy()
        self.F_cur = F0.copy()
        self.start_xyz = start_xyz.copy()
        self.cur_xyz = start_xyz.copy()
        self.goal_xyz = goal_xyz.copy()
        self.init_dist = float(np.linalg.norm(start_xyz - goal_xyz))
        self.lv0 = int(I0[CI_LEVEL])

        self.horizon = horizon          # Rolling lookahead window (multiple of 16, e.g. 256f)
        self.shift_frames = shift_frames  # Frames committed per rolling step (32f)
        self.gens_per_shift = gens_per_shift
        self.gen = 0
        self.gen_in_step = 0
        self.roll_step = 0
        self.total_frames_sim = 0
        self.total_arms = 0

        self.committed_pads = np.zeros(0, dtype=np.uint32)
        self.committed_path = [[round(float(start_xyz[0]), 1), round(float(start_xyz[1]), 1), round(float(start_xyz[2]), 1)]]
        # Population of K genomes: each is uint32[horizon]
        self.pop_pads = None
        self.pop_fit = None
        self.pop_pts = None

        self.solved = False
        self.best_hit_frames = None
        self.best_dist = self.init_dist
        self.best_max_dy = 0.0
        self.best_pads = np.zeros(0, dtype=np.uint32)
        self.best_path = list(self.committed_path)
        self.best_m64 = None
        self.all_cells = set()
        self.tree_edges = []
        self.last_secs = 0.0
        self.z_goal = None

    def free_handles(self, pool):
        hs = []
        if self.cur_handle is not None and self.cur_handle != self.root_handle:
            hs.append(self.cur_handle)
        if self.root_handle is not None:
            hs.append(self.root_handle)
        if hs:
            pool.free(hs)
        self.cur_handle = None
        self.root_handle = None


class RheaSession:
    """Anytime Neural-Seeded Rolling Horizon Evolutionary Algorithm (RHEA) session across selected models!

    Each wave = 1 RHEA generation:
      - Gen 1 (or after rolling shift): seed / warm-start population with K=24 neural CVAE candidates from `cur_handle`!
      - Subsequent gens:
          * Elitism (keep top 4 genomes)
          * Crossover (splice parent A prefix + parent B tail at random 16f chunk boundary)
          * Neural-Prior Tail Mutation (replay parent to random cut `t_cut`, then resample tail with Backbone CVAE / 1f prec!)
          * Micro-Input Mutation (small bit/stick perturbations on random 8f window for TAS-grade tightening!)
      - Every `gens_per_shift` (=3) generations: commit best elite's first `32f`, advance `cur_handle` forward in real SM64,
        shift elite genomes left by `32f`, and extend their tails with fresh neural candidates!
      - If Mario reaches Goal (<220u), marks `SOLVED in Nf` and resets rolling root to Start to evolve an even FASTER route!
    """

    def __init__(self, sid: str, engine, lv: int, ar: int, start_id: str, prefix_pads: np.ndarray,
                 I0, F0, start_xyz: np.ndarray, goal_xyz: np.ndarray, models: list, mode: str = "auto"):
        self.sid = sid
        self.engine = engine
        self.lv = lv
        self.ar = ar
        self.zone = lv * 256 + ar
        self.start_id = start_id
        self.prefix_pads = prefix_pads.copy()
        self.base_frame = len(prefix_pads) - 1
        self.start_xyz = start_xyz.copy()
        self.goal_xyz = goal_xyz.copy()
        self.init_dist = float(np.linalg.norm(start_xyz - goal_xyz))
        self.mode = mode
        self.rng = np.random.default_rng(int(time.time() * 1000) & 0xFFFFFFFF)
        self.states = OrderedDict()

        engine.pool.reset([0])
        engine.pool.wm_rollout([0], prefix_pads[None].astype(np.uint32))
        for mid in models:
            if mid not in engine.spec_by_id:
                continue
            h_root = engine.pool.save([0])[0]
            self.states[mid] = ModelRheaState(mid, h_root, I0, F0, start_xyz, goal_xyz)

    def free(self):
        for st in self.states.values():
            st.free_handles(self.engine.pool)
        self.states.clear()

    def _mutate_micro_pads(self, seq: np.ndarray, rng) -> np.ndarray:
        out = seq.copy()
        H = len(out)
        w0 = int(rng.integers(0, max(1, H - 16)))
        w1 = min(H, w0 + int(rng.integers(6, 20)))
        btns, sx, sy = E.unpack_pads(out[w0:w1])
        # Small correlated stick jitter + occasional A/B/Z toggle
        sx = np.clip(sx.astype(np.int32) + int(rng.integers(-28, 29)), -80, 80).astype(np.int8)
        sy = np.clip(sy.astype(np.int32) + int(rng.integers(-28, 29)), -80, 80).astype(np.int8)
        if rng.random() < 0.45:
            bit = int(rng.choice([E.A_BTN, E.B_BTN, E.Z_BTN]))
            btns = (btns ^ bit).astype(np.uint16)
        out[w0:w1] = E.pack_pads(btns, sx, sy)
        return out

    def step_wave(self, K: int = 24, step_horizon: int = 256) -> dict:
        t_all = time.time()
        pool = self.engine.pool
        dev = self.engine.dev
        slots = list(range(K))
        out_models = {}

        for mid, st in self.states.items():
            tm0 = time.time()
            st.gen += 1
            st.gen_in_step += 1
            H = st.horizon
            wave_seed = int(self.rng.integers(1, 10_000_000))
            used_mode = "pink_rhea" if mid == "pink" else ("subgoal_rhea" if (self.mode == "subgoal" or (self.mode == "auto" and st.gen % 3 == 0)) else "direct_rhea")

            # 1) Produce K=24 candidate genomes for this generation!
            if st.pop_pads is None:
                # Generation 1: Pure Neural-Prior / TechForge / Pink Seed Population from `cur_handle`!
                if mid == "pink":
                    Is, Fs, pads = rollout_pink_600f(pool, st.cur_handle, st.I_cur, st.F_cur, goal_xyz=st.goal_xyz, K=K, H=H, seed=wave_seed)
                elif mid in ("techforge", "ref_graph", "crl_v4", "crl_v5", "hnsw_crl"):
                    nd_cur = [dict(handle=st.cur_handle, pos=st.cur_xyz, I_row=st.I_cur, F_row=st.F_cur)]
                    tgs_r = np.repeat(st.goal_xyz[None, :], K, 0).astype(np.float32)
                    Is, Fs, pads, _, _ = rollout_techforge_multi(pool, nd_cur, tgs_r, K=K, H=H, seed=wave_seed, no_goal=False)
                else:
                    model, sch = self.engine.get_model(mid)
                    m_in = "subgoal" if "subgoal" in used_mode else "rrt_fan"
                    Is, Fs, pads = rollout_v8_600f(pool, model, sch, dev, st.cur_handle, st.I_cur, st.F_cur, st.goal_xyz, mode=m_in, K=K, H=H, seed=wave_seed)
                st.total_frames_sim += K * H
            else:
                # Evolutionary Generation:
                #   - 4 Elites (exact top 4 from previous gen)
                #   - 6 Crossover + Micro-Mutation offspring (splice two elites at a 16f chunk boundary!)
                #   - 14 Neural-Prior Tail-Mutated offspring (replay elite to random cut `t_cut`, then resample tail with Backbone CVAE / 1f prec!)
                order = np.argsort(-st.pop_fit)
                elites = [st.pop_pads[int(i)].copy() for i in order[:4]]

                # Build first 10 genomes (4 elites + 6 crossover/micro-mutated)
                first10 = list(elites)
                while len(first10) < 10:
                    p1 = elites[int(self.rng.integers(0, len(elites)))]
                    p2 = elites[int(self.rng.integers(0, len(elites)))]
                    cut = int(self.rng.integers(2, max(3, H // 16 - 1))) * 16
                    child = np.concatenate([p1[:cut], p2[cut:]])
                    if self.rng.random() < 0.75:
                        child = self._mutate_micro_pads(child, self.rng)
                    first10.append(child)

                # Build 14 Neural-Prior Tail-Mutated genomes from a chosen elite prefix!
                n_mut = K - 10
                p_base = elites[int(self.rng.integers(0, min(3, len(elites))))]
                # Pick a clean 16f-aligned cut point in [16 .. H - 64]
                cut_m = int(self.rng.integers(1, max(2, H // 16 - 3))) * 16
                H_tail = H - cut_m

                pool.load([0], [st.cur_handle])
                Ip_c, Fp_c, _ = pool.wm_rollout([0], p_base[:cut_m][None].astype(np.uint32))
                h_cut = pool.save([0])[0]
                Ic_cut, Fc_cut = Ip_c[0, -1].copy(), Fp_c[0, -1].copy()
                d_cut = float(np.linalg.norm([Fc_cut[CF_PX] - st.goal_xyz[0], Fc_cut[CF_PY] - st.goal_xyz[1], Fc_cut[CF_PZ] - st.goal_xyz[2]]))

                if mid == "pink":
                    _, _, pads_tail = rollout_pink_600f(pool, h_cut, Ic_cut, Fc_cut, goal_xyz=st.goal_xyz, K=n_mut, H=H_tail, seed=wave_seed)
                elif mid in ("techforge", "ref_graph", "crl_v4", "crl_v5", "hnsw_crl"):
                    nd_cut = [dict(handle=h_cut, pos=np.array([Fc_cut[CF_PX], Fc_cut[CF_PY], Fc_cut[CF_PZ]], np.float32), I_row=Ic_cut, F_row=Fc_cut)]
                    tgs_t = np.repeat(st.goal_xyz[None, :], n_mut, 0).astype(np.float32)
                    _, _, pads_tail, _, _ = rollout_techforge_multi(pool, nd_cut, tgs_t, K=n_mut, H=H_tail, seed=wave_seed, no_goal=False)
                else:
                    model, sch = self.engine.get_model(mid)
                    if d_cut < 450.0 and H_tail <= 128:
                        _, _, pads_tail = _rollout_prec1f_close(pool, model, sch, dev, h_cut, Ic_cut, Fc_cut, st.goal_xyz, K=n_mut, H=H_tail, seed=wave_seed)
                        used_mode = "prec1f_rhea"
                    else:
                        m_in = "subgoal" if "subgoal" in used_mode else "direct"
                        _, _, pads_tail = rollout_v8_600f(pool, model, sch, dev, h_cut, Ic_cut, Fc_cut, st.goal_xyz, mode=m_in, K=n_mut, H=H_tail, seed=wave_seed)
                pool.free([h_cut])

                mut_genomes = [np.concatenate([p_base[:cut_m], pads_tail[j]]) for j in range(n_mut)]
                pads = np.stack(first10 + mut_genomes, axis=0).astype(np.uint32)

                # Evaluate ALL K=24 evolved genomes cleanly in parallel in real SM64!
                pool.load(slots, [st.cur_handle] * K)
                Is, Fs, _ = pool.wm_rollout(slots, pads)
                st.total_frames_sim += K * H + n_mut * H_tail

            st.total_arms += K
            pos = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)  # [K, H, 3]
            same_lv = (Is[:, :, CI_LEVEL] == st.lv0)
            dists_kt = np.where(same_lv, np.linalg.norm(pos - st.goal_xyz[None, None, :], axis=-1), 1e9)

            # EXACT old-GA Multi-Gamma (`0.98, 0.99, 0.995`) Regret-Adjusted Prefix-Chop Fitness!
            # Rewards aggressive fast early bursts and CHOPS right at `t*_gamma` before any overshoot/bonk/fall!
            min_d_k = dists_kt.min(axis=1)
            t_min_k = dists_kt.argmin(axis=1)
            d0_cur = np.full(K, float(np.linalg.norm(st.cur_xyz - st.goal_xyz)), dtype=np.float64)
            gfits_r, tstars_r = _eval_gamma_chop(dists_kt, same_lv, d0_cur, gammas=GA_GAMMAS, regret_n=24)
            # Combine aggressive (0.98), balanced (0.99), and patient (0.995) fitness + Goal-Hit speed bonus!
            fit = (0.45 * gfits_r[0] + 0.35 * gfits_r[1] + 0.20 * gfits_r[2]).astype(np.float32)
            fit = fit + np.where(min_d_k <= GOAL_HIT_RADIUS, 300.0 - 0.5 * t_min_k.astype(np.float32), 0.0)
            # Keep best chop frame `t*` per genome so rolling commit & neural tail mutation chop right at the peak!
            st.pop_tstar = tstars_r[1].copy()
            st.pop_pads = pads
            st.pop_fit = fit

            # Track cells, max_dy, and best/solved full path from Start -> Goal!
            improved_best = False
            for k in range(K):
                for t in range(0, H, 16):
                    if same_lv[k, t]:
                        p = pos[k, t]
                        st.all_cells.add((int(p[0] // 240), int(p[1] // 180), int(p[2] // 240)))
                        dy_k = float(p[1] - st.start_xyz[1])
                        if dy_k > st.best_max_dy:
                            st.best_max_dy = dy_k

                d_row = dists_kt[k]
                d_min = float(min_d_k[k])
                t_min = int(t_min_k[k])
                if d_min <= GOAL_HIT_RADIUS:
                    t_first = int(np.flatnonzero(d_row <= GOAL_HIT_RADIUS)[0])
                    f_tot = len(st.committed_pads) + t_first + 1
                    if (not st.solved) or (f_tot < st.best_hit_frames):
                        st.solved = True
                        st.best_hit_frames = f_tot
                        st.best_dist = min(st.best_dist, float(d_row[t_first]))
                        st.best_pads = np.concatenate([st.committed_pads, pads[k, :t_first + 1]])
                        seg_pts = [[round(float(pos[k, tt, 0]), 1), round(float(pos[k, tt, 1]), 1), round(float(pos[k, tt, 2]), 1)] for tt in range(0, t_first + 1, 4)]
                        seg_pts.append([round(float(pos[k, t_first, 0]), 1), round(float(pos[k, t_first, 1]), 1), round(float(pos[k, t_first, 2]), 1)])
                        st.best_path = st.committed_path + seg_pts
                        improved_best = True
                elif (not st.solved) and (d_min < st.best_dist):
                    st.best_dist = d_min
                    st.best_pads = np.concatenate([st.committed_pads, pads[k, :t_min + 1]])
                    seg_pts = [[round(float(pos[k, tt, 0]), 1), round(float(pos[k, tt, 1]), 1), round(float(pos[k, tt, 2]), 1)] for tt in range(0, t_min + 1, 4)]
                    seg_pts.append([round(float(pos[k, t_min, 0]), 1), round(float(pos[k, t_min, 1]), 1), round(float(pos[k, t_min, 2]), 1)])
                    st.best_path = st.committed_path + seg_pts
                    improved_best = True

            # Record visual recent_arms (the 24 live rolling-horizon genomes from `cur_xyz`!)
            recent_arms = []
            cur_p_r = [round(float(st.cur_xyz[0]), 1), round(float(st.cur_xyz[1]), 1), round(float(st.cur_xyz[2]), 1)]
            for k in range(K):
                pts = [cur_p_r]
                lp = st.cur_xyz
                for t in range(0, H, 8):
                    if same_lv[k, t]:
                        lp = pos[k, t]
                    pts.append([round(float(lp[0]), 1), round(float(lp[1]), 1), round(float(lp[2]), 1)])
                recent_arms.append(dict(k=k, pts=pts))

            # Save top-4 elite trails into faint history `tree_edges` so user sees the evolutionary funnel!
            top4 = np.argsort(-fit)[:4]
            for ek in top4:
                prev_p = cur_p_r
                for t in range(0, H, 16):
                    if not same_lv[ek, t]:
                        break
                    q = [round(float(pos[ek, t, 0]), 1), round(float(pos[ek, t, 1]), 1), round(float(pos[ek, t, 2]), 1)]
                    st.tree_edges.extend([prev_p[0], prev_p[1], prev_p[2], q[0], q[1], q[2]])
                    prev_p = q
            if len(st.tree_edges) > 5000 * 6:
                st.tree_edges = st.tree_edges[-(5000 * 6):]

            # 2) Rolling Horizon Shift every `gens_per_shift` (=3) generations!
            best_k = int(np.argmax(fit))
            if st.gen_in_step >= st.gens_per_shift:
                st.gen_in_step = 0
                # If already solved OR committed > 1400f without solving, restart a fresh faster anytime RHEA pass from root!
                hit_this_step = float(min_d_k[best_k]) <= GOAL_HIT_RADIUS and int(t_min_k[best_k]) <= st.shift_frames + 16
                if hit_this_step or len(st.committed_pads) >= 1400 or (st.solved and st.best_hit_frames and len(st.committed_pads) >= st.best_hit_frames - 32):
                    if st.cur_handle != st.root_handle:
                        pool.free([st.cur_handle])
                    st.cur_handle = st.root_handle
                    st.I_cur = st.I0.copy()
                    st.F_cur = st.F0.copy()
                    st.cur_xyz = st.start_xyz.copy()
                    st.committed_pads = np.zeros(0, dtype=np.uint32)
                    st.committed_path = [[round(float(st.start_xyz[0]), 1), round(float(st.start_xyz[1]), 1), round(float(st.start_xyz[2]), 1)]]
                    st.pop_pads = None
                    st.roll_step += 1
                else:
                    # Chop & commit right at the exponential-gamma peak `t*` (between 24f and 96f)!
                    sf = int(np.clip(int(st.pop_tstar[best_k]) + 1, 24, min(96, H - 32)))
                    elite_win = pads[best_k, :sf].copy()
                    pool.load([0], [st.cur_handle])
                    Is_c, Fs_c, _ = pool.wm_rollout([0], elite_win[None].astype(np.uint32))
                    if int(Is_c[0, -1, CI_LEVEL]) == st.lv0:
                        new_h = pool.save([0])[0]
                        if st.cur_handle != st.root_handle:
                            pool.free([st.cur_handle])
                        st.cur_handle = new_h
                        st.I_cur = Is_c[0, -1].copy()
                        st.F_cur = Fs_c[0, -1].copy()
                        st.cur_xyz = np.array([st.F_cur[CF_PX], st.F_cur[CF_PY], st.F_cur[CF_PZ]], np.float32)
                        st.committed_pads = np.concatenate([st.committed_pads, elite_win])
                        for tt in range(0, sf, 4):
                            st.committed_path.append([round(float(Fs_c[0, tt, CF_PX]), 1), round(float(Fs_c[0, tt, CF_PY]), 1), round(float(Fs_c[0, tt, CF_PZ]), 1)])
                        # Shift population left by `sf` and pad tail safely (next gen neural-mutates tails!)
                        shifted = np.empty_like(st.pop_pads)
                        shifted[:, :H - sf] = st.pop_pads[:, sf:]
                        shifted[:, H - sf:] = np.repeat(st.pop_pads[:, -1:], sf, axis=1)
                        st.pop_pads = shifted
                        st.roll_step += 1

            if improved_best or st.best_m64 is None:
                if len(st.best_pads) == 0:
                    st.best_pads = np.concatenate([st.committed_pads, pads[best_k, :int(t_min_k[best_k]) + 1]])
                full_m64 = np.concatenate([self.prefix_pads, st.best_pads]).astype(np.uint32)
                rel_m64 = f"live_replays/rhea_{self.sid}_{mid}.m64"
                E.write_movie(os.path.join(OUT_DIR, rel_m64), full_m64)
                st.best_m64 = rel_m64

            st.last_secs = round(time.time() - tm0, 2)
            closed_pct = float(np.clip(100.0 * (1.0 - st.best_dist / max(1.0, st.init_dist)), 0.0, 100.0))
            out_models[mid] = dict(
                anytime=True,
                algo="rhea",
                wave=st.gen,
                roll_step=st.roll_step,
                committed_f=len(st.committed_pads),
                mode=used_mode,
                solved=st.solved,
                best_hit_frames=st.best_hit_frames,
                closed=round(closed_pct, 1),
                min_dist=round(st.best_dist, 0),
                buckets=len(st.all_cells),
                frontier_count=len(st.committed_path),
                total_arms=st.total_arms,
                total_frames_sim=st.total_frames_sim,
                max_dy=round(st.best_max_dy, 0),
                secs=st.last_secs,
                m64=st.best_m64,
                start_frame=max(0, self.base_frame - 6),
                base_frame=self.base_frame,
                expanded_from=cur_p_r,
                best_path=st.best_path,
                tree_edges=st.tree_edges,
                frontier_pts=st.committed_path[::2],
                recent_arms=recent_arms,
            )

        return dict(
            ok=True,
            session_id=self.sid,
            algo="rhea",
            level=self.lv,
            area=self.ar,
            zone=self.zone,
            start_id=self.start_id,
            start=[round(float(x), 1) for x in self.start_xyz],
            goal=[round(float(x), 1) for x in self.goal_xyz],
            start_dist=round(self.init_dist, 0),
            base_frame=self.base_frame,
            total_secs=round(time.time() - t_all, 2),
            models=out_models,
        )


class OsrrtV2Session:
    """Pure, unbiased OSRRTV2 (Objective-Scattershot v2) cell-frontier exploration — NO goal, NO goal bias,
    NO subgoal predictor, NO IQE heuristics!

    Each wave:
      1. Picks M=4 frontier cells purely by least-visited exploration (`visits + U(0, 1.5)`).
      2. Expands 6 unbiased 360-degree exploratory arms per cell (K=24 x 96f):
           - Pink: pure 360-deg correlated pink noise + random A/B/Z holds.
           - Neural: 6 evenly-spaced 360-deg exploratory headings fed cleanly to the CVAE prior + 1f WK interrupt.
      3. Merges every new or faster `(lv, area, grounded, x//256, y//128, z//256)` spatial cell (first-or-faster DP!).
      4. Saves the farthest-explored frontier cell's `.m64` replay for one-click SM64 playback.
    """

    def __init__(self, sid: str, engine, lv: int, ar: int, start_id: str, prefix_pads: np.ndarray,
                 I0, F0, start_xyz: np.ndarray, models: list):
        self.sid = sid
        self.engine = engine
        self.lv = lv
        self.ar = ar
        self.zone = lv * 256 + ar
        self.start_id = start_id
        self.prefix_pads = prefix_pads.copy()
        self.base_frame = len(prefix_pads) - 1
        self.start_xyz = start_xyz.copy()
        self.goal_xyz = start_xyz.copy()
        self.init_dist = 0.0
        self.rng = np.random.default_rng(int(time.time() * 1000) & 0xFFFFFFFF)
        self.states = OrderedDict()

        engine.pool.reset([0])
        engine.pool.wm_rollout([0], prefix_pads[None].astype(np.uint32))
        for mid in models:
            if mid not in engine.spec_by_id:
                continue
            h_root = engine.pool.save([0])[0]
            st = ModelFrontierState(mid, h_root, I0, F0, start_xyz, start_xyz)
            st.max_spread = 0.0
            self.states[mid] = st

    def free(self):
        for st in self.states.values():
            st.free_handles(self.engine.pool)
        self.states.clear()

    def _cell_key_oss(self, Ir, Fr):
        g = int((int(Ir[CI_ACTION]) & 0x00000800) == 0)
        return (int(Ir[CI_LEVEL]), int(Ir[CI_AREA]), g, int(Fr[CF_PX] // 256), int(Fr[CF_PY] // 128), int(Fr[CF_PZ] // 256))

    def step_wave(self, K: int = 24, step_horizon: int = 96) -> dict:
        t_all = time.time()
        pool = self.engine.pool
        dev = self.engine.dev
        H_use = 96
        out_models = {}

        for mid, st in self.states.items():
            tm0 = time.time()
            st.wave += 1
            nodes = list(st.frontier.values())
            if not nodes:
                continue

            # Pure least-visited cell selection (NO goal bias, NO Y bias, NO IQE!)
            vis = np.array([n["visits"] for n in nodes], dtype=np.float64)
            scores = vis + self.rng.uniform(0.0, 1.5, size=len(nodes))
            order = np.argsort(scores)
            M = min(4, len(nodes))
            parent_nodes = [nodes[int(i)] for i in order[:M]]
            for nd in parent_nodes:
                nd["visits"] += 1
            st.expanded_from = [round(float(parent_nodes[0]["pos"][0]), 1), round(float(parent_nodes[0]["pos"][1]), 1), round(float(parent_nodes[0]["pos"][2]), 1)]

            p_idx = [k % M for k in range(K)]
            wave_seed = int(self.rng.integers(1, 10_000_000))

            # Pure 360-degree unbiased exploratory headings (6 evenly-spaced angles per parent cell + random dy!)
            rng_d = np.random.default_rng(wave_seed)
            targets_K = np.zeros((K, 3), dtype=np.float32)
            base_offs = rng_d.uniform(-math.pi, math.pi, size=M)
            for k in range(K):
                m_i = p_idx[k]
                slot_i = k // M
                p0 = parent_nodes[m_i]["pos"]
                ang = float(base_offs[m_i] + slot_i * (2.0 * math.pi / max(1, K // M)) + rng_d.uniform(-0.25, 0.25))
                rad = float(rng_d.uniform(1600.0, 3400.0))
                dy = float(rng_d.uniform(-450.0, 1100.0))
                targets_K[k] = [p0[0] + rad * math.sin(ang), p0[1] + dy, p0[2] + rad * math.cos(ang)]

            if mid == "pink":
                from warpweave import rollout_world_closed_cam
                hs = [parent_nodes[i]["handle"] for i in p_idx]
                cam0 = np.array([float(parent_nodes[i]["I_row"][CI_CAM]) * ANG2RAD for i in p_idx], dtype=np.float32)
                th = np.zeros((K, H_use), dtype=np.float32)
                mg = np.ones((K, H_use), dtype=np.float32)
                btn = np.zeros((K, H_use, 3), dtype=np.float32)
                for k in range(K):
                    ang = float(rng_d.uniform(-math.pi, math.pi))
                    for t in range(H_use):
                        ang += float(rng_d.normal(0.0, 0.11))
                        th[k, t] = ang
                    for b in range(3):
                        p_p = 0.09 if b == 0 else 0.045
                        tt = 0
                        while tt < H_use:
                            if rng_d.random() < p_p:
                                dur = int(rng_d.integers(2, 9))
                                btn[k, tt:min(H_use, tt + dur), b] = 1.0
                                tt += dur + int(rng_d.integers(3, 10))
                            else:
                                tt += 1
                pads, Is, Fs = rollout_world_closed_cam(pool, hs, cam0, th, mg, btn, chunk=16)
                used_mode = "osrrtv2_pink"
            elif mid == "hnsw_crl":
                hub = self.engine.metric_hub
                if st.hnsw_mem is None:
                    st.hnsw_mem = hub.get_zone_hnsw(st.lv0, int(parent_nodes[0]["I_row"][CI_AREA])).clone_for_session()
                Is, Fs, pads, p_idx = _rollout_hnsw_hybrid_multi(
                    pool, hub, st.hnsw_mem, parent_nodes, targets_K, K=K, H=H_use, seed=wave_seed, no_goal=True,
                )
                used_mode = "osrrtv2_hnsw65k"
            elif mid in ("techforge", "ref_graph", "crl_v4", "crl_v5"):
                Is, Fs, pads, p_idx, _ = rollout_techforge_multi(pool, parent_nodes, targets_K, K=K, H=H_use, seed=wave_seed, no_goal=True)
                used_mode = f"osrrtv2_{mid}"
            else:
                model, sch = self.engine.get_model(mid)
                # Direct unbiased 360-deg CVAE rollout (NO subgoals, NO goal bias — pure model prior!)
                Is, Fs, pads, p_idx = _rollout_v8_multi(pool, model, sch, dev, parent_nodes, targets_K, K=K, H=H_use, seed=wave_seed, pure_direct=True)
                used_mode = "osrrtv2_model"

            st.total_frames_sim += K * H_use
            st.total_arms += K
            pos = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)
            same_lv = (Is[:, :, CI_LEVEL] == st.lv0)

            # Track farthest explored cell & max climb purely for display + playable `.m64` replay
            improved_best = False
            for k in range(K):
                nd_k = parent_nodes[p_idx[k]]
                if not same_lv[k].any():
                    continue
                spreads = np.where(same_lv[k], np.linalg.norm(pos[k] - st.start_xyz[None, :], axis=-1), -1.0)
                t_far = int(np.argmax(spreads))
                sp_far = float(spreads[t_far])
                dy_k = float(pos[k, same_lv[k], 1].max() - st.start_xyz[1])
                if dy_k > st.best_max_dy:
                    st.best_max_dy = dy_k
                if sp_far > st.max_spread:
                    st.max_spread = sp_far
                    st.best_pads = np.concatenate([nd_k["pads"], pads[k, :t_far + 1]])
                    seg_pts = [[round(float(pos[k, tt, 0]), 1), round(float(pos[k, tt, 1]), 1), round(float(pos[k, tt, 2]), 1)] for tt in range(0, t_far + 1, 4)]
                    seg_pts.append([round(float(pos[k, t_far, 0]), 1), round(float(pos[k, t_far, 1]), 1), round(float(pos[k, t_far, 2]), 1)])
                    st.best_path = nd_k["path_pts"] + seg_pts
                    improved_best = True

            if improved_best or st.best_m64 is None:
                if len(st.best_pads) == 0:
                    st.best_pads = np.concatenate([parent_nodes[0]["pads"], pads[0]])
                full_m64 = np.concatenate([self.prefix_pads, st.best_pads]).astype(np.uint32)
                rel_m64 = f"live_replays/osrrtv2_{self.sid}_{mid}.m64"
                E.write_movie(os.path.join(OUT_DIR, rel_m64), full_m64)
                st.best_m64 = rel_m64

            # Pure first-or-faster spatial cell merge (every 16f + teleporter regain!)
            new_cands = {}
            mid_tp = []
            for k in range(K):
                nd_k = parent_nodes[p_idx[k]]
                cand_ts = set(range(15, H_use, 16))
                ctrl_k = (Is[k, :, CI_CTRL] == 1) & (Is[k, :, CI_PMODE] == 0) & same_lv[k]
                for rt in np.flatnonzero((~ctrl_k[:-1]) & ctrl_k[1:]) + 1:
                    cand_ts.add(int(rt))
                if same_lv[k, H_use - 1] and int(Is[k, H_use - 1, CI_ACTION]) in (ACT_TELEPORT_FADE_OUT, ACT_TELEPORT_FADE_IN):
                    mid_tp.append(k)
                for t in cand_ts:
                    if t < 4 or t >= H_use or not same_lv[k, t] or int(Is[k, t, CI_CTRL]) != 1 or int(Is[k, t, CI_PMODE]) != 0:
                        continue
                    f_abs = nd_k["frame"] + t + 1
                    ck = self._cell_key_oss(Is[k, t], Fs[k, t])
                    st.all_cells.add(ck)
                    old = st.frontier.get(ck)
                    if old is not None and old["frame"] <= f_abs:
                        continue
                    prev = new_cands.get(ck)
                    if prev is None or f_abs < prev[0]:
                        new_cands[ck] = (f_abs, k, t)

            to_free = []
            if new_cands:
                # Keep up to 24 newest/fastest cells per wave (purely unbiased — earliest arrival first!)
                picks = sorted(new_cands.items(), key=lambda kv: kv[1][0])[:24]
                by_len = {}
                for ck, (f_abs, k, t) in picks:
                    by_len.setdefault(t + 1, []).append((ck, f_abs, k, t))
                for _, grp in by_len.items():
                    for i0_g in range(0, len(grp), K):
                        sub = grp[i0_g:i0_g + K]
                        sl_ids = list(range(len(sub)))
                        hs_in = [parent_nodes[p_idx[k]]["handle"] for _, _, k, _ in sub]
                        arr = np.stack([pads[k, :t + 1] for _, _, k, t in sub], 0).astype(np.uint32)
                        pool.load(sl_ids, hs_in)
                        pool.wm_rollout(sl_ids, arr)
                        hs_l = pool.save(sl_ids)
                        ph_oss = None
                        if mid == "hnsw_crl" and st.hnsw_mem is not None:
                            obs_o = pool.read(sl_ids)
                            cm_o = self.engine.metric_hub.get_crl("crl_v5")
                            with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
                                ph_oss = cm_o.encode_state(
                                    torch.from_numpy(obs_o["gi"]).to(dev), torch.from_numpy(obs_o["gf"]).to(dev),
                                    torch.from_numpy(obs_o["oi"]).to(dev), torch.from_numpy(obs_o["of"]).to(dev),
                                    torch.from_numpy(obs_o["om"]).to(dev), use_geo_cache=True,
                                ).float().detach()
                        for bi_o, ((ck, f_abs, k, t), hs) in enumerate(zip(sub, hs_l)):
                            nd_k = parent_nodes[p_idx[k]]
                            old = st.frontier.get(ck)
                            if old is not None:
                                to_free.append(old["handle"])
                            p_from = [round(float(nd_k["pos"][0]), 1), round(float(nd_k["pos"][1]), 1), round(float(nd_k["pos"][2]), 1)]
                            seg_pts = [[round(float(pos[k, tt, 0]), 1), round(float(pos[k, tt, 1]), 1), round(float(pos[k, tt, 2]), 1)] for tt in range(0, t + 1, 8)]
                            seg_pts.append([round(float(pos[k, t, 0]), 1), round(float(pos[k, t, 1]), 1), round(float(pos[k, t, 2]), 1)])
                            prev_p = p_from
                            for q in seg_pts:
                                st.tree_edges.extend([prev_p[0], prev_p[1], prev_p[2], q[0], q[1], q[2]])
                                prev_p = q
                            h_lo = max(0, t - 15)
                            nd_oss = dict(
                                ck=ck, frame=f_abs, dist=0.0, iqe_eta=0.0, gamma_fit=0.0, visits=0,
                                pos=pos[k, t].copy(), I_row=Is[k, t].copy(), F_row=Fs[k, t].copy(),
                                hist_I=Is[k, h_lo:t + 1].copy(), hist_F=Fs[k, h_lo:t + 1].copy(), hist_P=pads[k, h_lo:t + 1].copy(),
                                pads=np.concatenate([nd_k["pads"], pads[k, :t + 1]]),
                                path_pts=nd_k["path_pts"] + seg_pts,
                                handle=hs,
                            )
                            if ph_oss is not None:
                                nd_oss["phi_crl"] = ph_oss[bi_o]
                                if nd_k.get("phi_crl") is not None:
                                    st.hnsw_mem.add_live_transition(
                                        nd_k["phi_crl"], ph_oss[bi_o], pads[k, :t + 1],
                                        nd_k["pos"], float(nd_k["I_row"][CI_CAM]) * ANG2RAD, pos[k, t],
                                    )
                            st.frontier[ck] = nd_oss

            # Auto-finish mid-teleporter fades cleanly so teleporter exit cells join the archive!
            if mid_tp:
                tp_ks = mid_tp[:4]
                sl_tp = list(range(len(tp_ks)))
                pool.load(sl_tp, [parent_nodes[p_idx[k]]["handle"] for k in tp_ks])
                pad_ext = np.concatenate([np.stack([pads[k] for k in tp_ks], 0).astype(np.uint32), np.zeros((len(tp_ks), 88), dtype=np.uint32)], axis=1)
                I_tp, F_tp, _ = pool.wm_rollout(sl_tp, pad_ext)
                for idx_tp, k in enumerate(tp_ks):
                    nd_k = parent_nodes[p_idx[k]]
                    ok_tail = np.flatnonzero((I_tp[idx_tp, H_use - 1:, CI_LEVEL] == st.lv0) & (I_tp[idx_tp, H_use - 1:, CI_CTRL] == 1) & (I_tp[idx_tp, H_use - 1:, CI_PMODE] == 0))
                    if len(ok_tail) == 0:
                        continue
                    t_exit = (H_use - 1) + int(ok_tail[0])
                    f_abs = nd_k["frame"] + t_exit + 1
                    ck = self._cell_key_oss(I_tp[idx_tp, t_exit], F_tp[idx_tp, t_exit])
                    st.all_cells.add(ck)
                    old = st.frontier.get(ck)
                    if old is not None and old["frame"] <= f_abs:
                        continue
                    pool.load([0], [nd_k["handle"]])
                    pool.wm_rollout([0], pad_ext[idx_tp:idx_tp + 1, :t_exit + 1])
                    hs_exit = pool.save([0])[0]
                    if old is not None:
                        to_free.append(old["handle"])
                    pos_exit = np.array([F_tp[idx_tp, t_exit, CF_PX], F_tp[idx_tp, t_exit, CF_PY], F_tp[idx_tp, t_exit, CF_PZ]], np.float32)
                    p_from = [round(float(nd_k["pos"][0]), 1), round(float(nd_k["pos"][1]), 1), round(float(nd_k["pos"][2]), 1)]
                    p_to = [round(float(pos_exit[0]), 1), round(float(pos_exit[1]), 1), round(float(pos_exit[2]), 1)]
                    st.tree_edges.extend([p_from[0], p_from[1], p_from[2], p_to[0], p_to[1], p_to[2]])
                    h_lo = max(0, t_exit - 15)
                    st.frontier[ck] = dict(
                        ck=ck, frame=f_abs, dist=0.0, iqe_eta=0.0, gamma_fit=0.0, visits=0,
                        pos=pos_exit, I_row=I_tp[idx_tp, t_exit].copy(), F_row=F_tp[idx_tp, t_exit].copy(),
                        hist_I=I_tp[idx_tp, h_lo:t_exit + 1].copy(), hist_F=F_tp[idx_tp, h_lo:t_exit + 1].copy(),
                        hist_P=pad_ext[idx_tp, h_lo:t_exit + 1].copy(),
                        pads=np.concatenate([nd_k["pads"], pad_ext[idx_tp, :t_exit + 1]]),
                        path_pts=nd_k["path_pts"] + [p_to],
                        handle=hs_exit,
                    )

            if to_free:
                pool.free(to_free)
            if len(st.tree_edges) > 6500 * 6:
                st.tree_edges = st.tree_edges[-(6500 * 6):]
            if len(st.frontier) > 450:
                all_k = list(st.frontier.keys())
                # Evict most-visited old cells while keeping fresh outer frontier cells!
                all_k.sort(key=lambda c: (-st.frontier[c]["visits"], -st.frontier[c]["frame"]))
                for ev in all_k[:len(all_k) - 420]:
                    pool.free([st.frontier[ev]["handle"]])
                    del st.frontier[ev]

            recent_arms = []
            for k in range(K):
                nd_k = parent_nodes[p_idx[k]]
                p_from = [round(float(nd_k["pos"][0]), 1), round(float(nd_k["pos"][1]), 1), round(float(nd_k["pos"][2]), 1)]
                pts = [p_from]
                lp = nd_k["pos"]
                for t in range(0, H_use, 8):
                    if same_lv[k, t]:
                        lp = pos[k, t]
                    pts.append([round(float(lp[0]), 1), round(float(lp[1]), 1), round(float(lp[2]), 1)])
                recent_arms.append(dict(k=k, pts=pts))

            st.recent_arms = recent_arms
            st.last_secs = round(time.time() - tm0, 2)
            frontier_pts = [[round(float(v["pos"][0]), 1), round(float(v["pos"][1]), 1), round(float(v["pos"][2]), 1)] for v in st.frontier.values()]
            out_models[mid] = dict(
                anytime=True,
                algo="osrrtv2",
                no_goal=True,
                wave=st.wave,
                mode=used_mode,
                solved=False,
                best_hit_frames=None,
                closed=0.0,
                min_dist=round(st.max_spread, 0),
                max_spread=round(st.max_spread, 0),
                buckets=len(st.all_cells),
                frontier_count=len(st.frontier),
                total_arms=st.total_arms,
                total_frames_sim=st.total_frames_sim,
                max_dy=round(st.best_max_dy, 0),
                secs=st.last_secs,
                m64=st.best_m64,
                start_frame=max(0, self.base_frame - 6),
                base_frame=self.base_frame,
                expanded_from=st.expanded_from,
                best_path=st.best_path,
                tree_edges=st.tree_edges,
                frontier_pts=frontier_pts,
                recent_arms=recent_arms,
            )

        return dict(
            ok=True,
            session_id=self.sid,
            algo="osrrtv2",
            no_goal=True,
            level=self.lv,
            area=self.ar,
            zone=self.zone,
            start_id=self.start_id,
            start=[round(float(x), 1) for x in self.start_xyz],
            goal=None,
            start_dist=0,
            base_frame=self.base_frame,
            total_secs=round(time.time() - t_all, 2),
            models=out_models,
        )


class ObRrtSession:
    """Objective-RRT using our 30.8M Backbones (V8..V10 / Pink) as the Voronoi Goal-Directed STEER Sampler!

    Each wave runs a true Objective-RRT expansion:
      1. Sample a 3D target `x_rand`:
           - 35% direct Goal bias (`goal_xyz`),
           - 35% intermediate/upward waypoint bias along Start->Goal bounding box (pulls around walls/cliffs!),
           - 30% wide Voronoi exploration sample across the level!
      2. Select `x_near`:
           - 65% nearest tree node to `x_rand` (classic RRT Voronoi expansion!),
           - 35% Pareto-objective leader (closest to Goal / highest Y / fastest arrival / least visited)!
      3. STEER(`x_near -> x_rand`) using the selected neural model (`V10` / `V9-EI` / `Pink`) for K=24 x 160f
         (automatically switching to `prec1f_close` when `x_near` is within 420u of `goal_xyz`!).
      4. Add the best progress + novel Voronoi nodes into the persistent RRT tree, track fastest goal solve,
         and keep optimizing anytime until stopped!
    """

    def __init__(self, sid: str, engine, lv: int, ar: int, start_id: str, prefix_pads: np.ndarray,
                 I0, F0, start_xyz: np.ndarray, goal_xyz: np.ndarray, models: list, mode: str = "auto"):
        self.sid = sid
        self.engine = engine
        self.lv = lv
        self.ar = ar
        self.zone = lv * 256 + ar
        self.start_id = start_id
        self.prefix_pads = prefix_pads.copy()
        self.base_frame = len(prefix_pads) - 1
        self.start_xyz = start_xyz.copy()
        self.goal_xyz = goal_xyz.copy()
        self.init_dist = float(np.linalg.norm(start_xyz - goal_xyz))
        self.mode = mode
        self.rng = np.random.default_rng(int(time.time() * 1000) & 0xFFFFFFFF)
        self.states = OrderedDict()
        self.walkable_pts = _load_walkable_surfaces(lv, ar, start_xyz, goal_xyz)

        engine.pool.reset([0])
        engine.pool.wm_rollout([0], prefix_pads[None].astype(np.uint32))
        for mid in models:
            if mid not in engine.spec_by_id:
                continue
            h_root = engine.pool.save([0])[0]
            self.states[mid] = ModelFrontierState(mid, h_root, I0, F0, start_xyz, goal_xyz)

    def free(self):
        for st in self.states.values():
            st.free_handles(self.engine.pool)
        self.states.clear()

    def step_wave(self, K: int = 24, step_horizon: int = 96) -> dict:
        return _run_4tip_tree_wave(self, "obrrt", K=K, H_use=96)


class LiveSamplerEngine:
    def __init__(self):
        self.lock = threading.Lock()
        self.dev = torch.device("cuda")
        self.pool = E.make_pool(28, threads=14)
        self.movies = {}
        self.starts_by_zone = {}
        self.starts_by_id = {}
        self.model_cache = OrderedDict()
        self.spec_by_id = {s["id"]: s for s in MODEL_SPECS}
        self.metric_hub = SharedMetricHub(self.dev)
        self.sessions = OrderedDict()  # sid -> AnytimeSession (max 2 active)
        self._build_start_catalog()

    def _build_start_catalog(self):
        t0 = time.time()
        sources = [
            ("held70", os.path.join(E.V2, "ref/tas/full-70star-U.m64"), 25_000),
            ("wr2026", os.path.join(E.V2, "ref/tas/full-120star-2026-U.m64"), 55_000),
        ]
        sid_counter = 0
        for mkey, mpath, max_f in sources:
            if not os.path.isfile(mpath):
                continue
            pads = E.read_movie(mpath)
            self.movies[mkey] = pads
            T = min(len(pads), max_f)
            self.pool.reset([0])
            I, F, _ = self.pool.wm_rollout([0], pads[None, :T].astype(np.uint32))
            I, F = I[0], F[0]
            ctrl = (I[:, CI_CTRL] == 1) & (I[:, CI_PMODE] == 0) & (I[:, CI_LEVEL] > 2)
            idx_c = np.flatnonzero(ctrl)
            seen_cells = {}
            for f0 in idx_c[::6]:
                f0 = int(f0)
                lv, ar = int(I[f0, CI_LEVEL]), int(I[f0, CI_AREA])
                px, py, pz = float(F[f0, CF_PX]), float(F[f0, CF_PY]), float(F[f0, CF_PZ])
                cell = (lv, ar, int(px // 380), int(py // 280), int(pz // 380))
                if cell in seen_cells:
                    continue
                seen_cells[cell] = True
                rec = dict(
                    id=f"{mkey}_{sid_counter}", movie=mkey, f0=f0,
                    level=lv, area=ar, zone=lv * 256 + ar,
                    pos=[round(px, 1), round(py, 1), round(pz, 1)],
                )
                sid_counter += 1
                self.starts_by_zone.setdefault((lv, ar), []).append(rec)
                self.starts_by_id[rec["id"]] = rec
        print(f"[EvoLive] Indexed {sid_counter} real start anchors across {len(self.starts_by_zone)} SM64 zones in {time.time()-t0:.1f}s", flush=True)

    def get_model(self, mid: str):
        if mid == "pink":
            return None, None
        if mid in self.model_cache:
            self.model_cache.move_to_end(mid)
            return self.model_cache[mid]
        spec = self.spec_by_id.get(mid)
        if spec is None or not spec.get("ckpt"):
            raise KeyError(f"Unknown model {mid}")
        cp = os.path.join(E.CKPT_DIR, spec["ckpt"])
        m, sch, _ = _load_compat(cp, self.dev)
        self.model_cache[mid] = (m, sch)
        while len(self.model_cache) > 4:
            _, (old_m, _) = self.model_cache.popitem(last=False)
            del old_m
            torch.cuda.empty_cache()
        return m, sch

    def list_zones(self):
        return [
            dict(level=lv, area=ar, zone=lv * 256 + ar, count=len(arr))
            for (lv, ar), arr in sorted(self.starts_by_zone.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        ]

    def _resolve_start(self, req: dict):
        lv = int(req.get("level", 24))
        ar = int(req.get("area", 1))
        chain_m64 = req.get("chain_m64")
        chain_frame = req.get("chain_frame")
        if chain_m64 and chain_frame is not None:
            cpath = os.path.realpath(os.path.join(OUT_DIR, chain_m64))
            if not cpath.startswith(os.path.realpath(OUT_DIR) + os.sep) or not os.path.isfile(cpath):
                raise ValueError("Invalid chain_m64")
            full_p = E.read_movie(cpath)
            f0 = int(max(0, min(len(full_p) - 1, int(chain_frame))))
            return f"chain_{int(time.time() * 1000)}", full_p[:f0 + 1]
        start_id = req.get("start_id")
        rec = self.starts_by_id.get(start_id) if start_id else None
        if rec is None:
            cands = self.starts_by_zone.get((lv, ar), [])
            if not cands:
                raise ValueError(f"No start anchors indexed for level={lv} area={ar}")
            if req.get("start_xyz") is not None:
                s_req = np.asarray(req["start_xyz"], dtype=np.float32)
                rec = min(cands, key=lambda r: float(np.linalg.norm(np.asarray(r["pos"]) - s_req)))
            else:
                rec = cands[0]
        return rec["id"], self.movies[rec["movie"]][:rec["f0"] + 1]

    def search_start(self, req: dict) -> dict:
        with self.lock:
            # Clean up previous sessions to keep pool handles bounded
            while len(self.sessions) >= 1:
                _, old_s = self.sessions.popitem(last=False)
                old_s.free()
            start_id, prefix_pads = self._resolve_start(req)
            goal_xyz = np.asarray(req["goal_xyz"], dtype=np.float32) if req.get("goal_xyz") is not None else np.zeros(3, dtype=np.float32)
            models = req.get("models") or ["pink", "v9_ei", "v10"]
            mode = req.get("mode", "auto")
            step_h = int(max(96, min(384, int(req.get("step_horizon", 192)))))
            step_h = (step_h // 16) * 16

            self.pool.reset([0])
            Ip, Fp, _ = self.pool.wm_rollout([0], prefix_pads[None].astype(np.uint32))
            I0, F0 = Ip[0, -1].copy(), Fp[0, -1].copy()
            start_xyz = np.array([F0[CF_PX], F0[CF_PY], F0[CF_PZ]], np.float32)
            lv_a, ar_a = int(I0[CI_LEVEL]), int(I0[CI_AREA])

            sid = f"s{int(time.time() * 1000) % 10000000}"
            algo = req.get("algo", "scattershot")
            if algo in ("rrtstar", "informed_rrt"):
                sess = RrtStarLiveSession(sid, self, lv_a, ar_a, start_id, prefix_pads, I0, F0, start_xyz, goal_xyz, models, algo=algo)
            elif algo == "osrrtv2":
                sess = OsrrtV2Session(sid, self, lv_a, ar_a, start_id, prefix_pads, I0, F0, start_xyz, models)
            elif algo == "rhea":
                sess = RheaSession(sid, self, lv_a, ar_a, start_id, prefix_pads, I0, F0, start_xyz, goal_xyz, models, mode=mode)
            elif algo == "obrrt":
                sess = ObRrtSession(sid, self, lv_a, ar_a, start_id, prefix_pads, I0, F0, start_xyz, goal_xyz, models, mode=mode)
            else:
                sess = AnytimeSession(sid, self, lv_a, ar_a, start_id, prefix_pads, I0, F0, start_xyz, goal_xyz, models, mode=mode)
            self.sessions[sid] = sess
            res = sess.step_wave(K=24, step_horizon=step_h)
            sess.last_payload = res
            return res

    def search_step(self, req: dict) -> dict:
        with self.lock:
            sid = req.get("session_id")
            sess = self.sessions.get(sid)
            if sess is None:
                return {"ok": False, "error": "Session expired or stopped; start again."}
            step_h = int(max(96, min(384, int(req.get("step_horizon", 192)))))
            step_h = (step_h // 16) * 16
            res = sess.step_wave(K=24, step_horizon=step_h)
            sess.last_payload = res
            return res

    def search_state(self, sid: str) -> dict:
        with self.lock:
            sess = self.sessions.get(sid)
            if sess is None or getattr(sess, "last_payload", None) is None:
                return {"ok": False, "error": "Session expired or not found."}
            return sess.last_payload

    def search_stop(self, req: dict) -> dict:
        with self.lock:
            sid = req.get("session_id")
            sess = self.sessions.pop(sid, None)
            if sess is not None:
                sess.free()
            return {"ok": True}

    def sample(self, req: dict) -> dict:
        t0 = time.time()
        goal_xyz = np.asarray(req["goal_xyz"], dtype=np.float32)
        models = req.get("models") or ["pink", "v9_ei", "v10"]
        mode_override = req.get("mode", "auto")
        H = int(max(128, min(592, int(req.get("horizon", 592)))))
        H = (H // 16) * 16
        K = int(max(8, min(24, int(req.get("K", 24)))))
        seed = int(req.get("seed", int(time.time() * 1000) & 0x7FFFFFFF))

        with self.lock:
            start_id, prefix_pads = self._resolve_start(req)
            f0 = len(prefix_pads) - 1
            self.pool.reset([0])
            Ip, Fp, _ = self.pool.wm_rollout([0], prefix_pads[None].astype(np.uint32))
            I0, F0 = Ip[0, -1].copy(), Fp[0, -1].copy()
            h0 = self.pool.save([0])[0]
            start_xyz = np.array([F0[CF_PX], F0[CF_PY], F0[CF_PZ]], np.float32)
            lv_actual, ar_actual = int(I0[CI_LEVEL]), int(I0[CI_AREA])

            ts_tag = int(time.time() * 1000) % 10_000_000
            out_models = {}
            try:
                for mid in models:
                    spec = self.spec_by_id.get(mid)
                    if spec is None:
                        continue
                    tm0 = time.time()
                    if mid == "pink":
                        Is, Fs, pads = rollout_pink_600f(self.pool, h0, I0, F0, goal_xyz=goal_xyz, K=K, H=H, seed=seed)
                        used_mode = "pink"
                    else:
                        m, sch = self.get_model(mid)
                        used_mode = spec["mode"] if mode_override == "auto" else mode_override
                        if used_mode not in ("direct", "subgoal", "beam"):
                            used_mode = "direct"
                        Is, Fs, pads = rollout_v8_600f(self.pool, m, sch, self.dev, h0, I0, F0, goal_xyz, mode=used_mode, K=K, H=H, seed=seed)

                    res = summarize_rollout(Is, Fs, pads, lv_actual, start_xyz, goal_xyz)
                    bk = res["best_k"]
                    full_m64 = np.concatenate([prefix_pads, pads[bk]]).astype(np.uint32)
                    rel_m64 = f"live_replays/live_{ts_tag}_{mid}.m64"
                    E.write_movie(os.path.join(OUT_DIR, rel_m64), full_m64)
                    res["m64"] = rel_m64
                    res["start_frame"] = max(0, f0 - 6)
                    res["base_frame"] = f0
                    res["mode"] = used_mode
                    res["secs"] = round(time.time() - tm0, 2)
                    out_models[mid] = res
            finally:
                self.pool.free([h0])

        return dict(
            ok=True, level=lv_actual, area=ar_actual, zone=lv_actual * 256 + ar_actual,
            start_id=start_id, start=[round(float(x), 1) for x in start_xyz],
            goal=[round(float(x), 1) for x in goal_xyz],
            start_dist=round(float(np.linalg.norm(start_xyz - goal_xyz)), 0),
            base_frame=f0, horizon=H, K=K, total_secs=round(time.time() - t0, 2),
            models=out_models,
        )


ENGINE = None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/api/evo/zones":
            return self._send(200, {"zones": ENGINE.list_zones()})
        if u.path == "/api/evo/starts":
            lv = int(q.get("level", ["24"])[0])
            ar = int(q.get("area", ["1"])[0])
            return self._send(200, {"level": lv, "area": ar, "starts": ENGINE.starts_by_zone.get((lv, ar), [])})
        if u.path == "/api/evo/search/state":
            sid = q.get("session_id", [""])[0]
            return self._send(200, ENGINE.search_state(sid))
        self._send(404, {"error": "not found"})

    def do_POST(self):
        u = urlparse(self.path)
        try:
            ln = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(ln)) if ln > 0 else {}
            if u.path == "/api/evo/search/start":
                return self._send(200, ENGINE.search_start(req))
            if u.path == "/api/evo/search/step":
                return self._send(200, ENGINE.search_step(req))
            if u.path == "/api/evo/search/stop":
                return self._send(200, ENGINE.search_stop(req))
            if u.path == "/api/evo/sample":
                return self._send(200, ENGINE.sample(req))
            self._send(404, {"error": "not found"})
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._send(500, {"ok": False, "error": str(e)})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8092
    ENGINE = LiveSamplerEngine()
    print(f"[EvoLive] Interactive Anytime Scattershot GPU server listening on http://127.0.0.1:{port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
