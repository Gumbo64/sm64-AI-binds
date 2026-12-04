"""Export Real-SM64 3D Scattershot Evolution Data + Playable .m64 Replays for sm64-viewer (?evo=).

Runs the EXACT same 5 strictly held-out `full-70star-U.m64` 600-frame (592f = 20s, ZERO WR curves) tasks across
ALL 7 model generations:
  0. pink_600f       — Random Pink-Noise Baseline (61.5%)
  1. backbone_v8     — 1.18M snaps, 7 heads (76.5% direct / 81.9% beam)
  2. backbone_v8_1   — +RNG_STREAM + 1f prec + subgoal fix
  3. backbone_v8_ei  — +RL Expert-Iteration Rd1 (78.2% direct)
  4. backbone_v9     — 3.89M expert-gated (WF=69.7%, iqe=0.53)
  5. backbone_v9_ei  — +RL Expert-Iteration Rd2 (84.9% direct!)
  6. backbone_v10    — 5.25M (+32 obrrt-v2 trees + 10-obj RL, 84.4% beam, p1f_edge=50.3%, subErr=798u, 16/36 blindspots!)

For EVERY `(model, task)`, exports:
  - All K=24 parallel 592-frame 3D trajectories (4f stride = 149 [x, y, z] pts/arm) + per-arm metrics
  - Playable power-on .m64 replay of the best arm (and top-3 arms!) so clicking Play in sm64-viewer jumps
    straight into the live WASM SM64 emulator at the exact rollout start frame!
  - Full benchmark & held-out metrics table with explicit up/down directions!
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

import backbone_v8 as BV8
import env as E
from sm64bb.model import unsymlog_t
from warpweave import CI_ACTION, CI_AREA, CI_CAM, CI_CTRL, CI_LEVEL, CI_PMODE, CF_PX, CF_PY, CF_PZ, rollout_world_closed_cam

OUT_DIR = os.path.join(E.RUNS_DIR, "evo_viz")
ANG2RAD = 2.0 * math.pi / 65536.0


def rollout_pink_600f(pool, h0, I0, F0, goal_xyz: np.ndarray = None, K: int = 24, H: int = 592, seed: int = 42):
    rng = np.random.default_rng(seed)
    p0 = np.array([F0[CF_PX], F0[CF_PY], F0[CF_PZ]], np.float32)
    gy = math.atan2(float(goal_xyz[0] - p0[0]), float(goal_xyz[2] - p0[2])) if goal_xyz is not None else 0.0
    th = np.zeros((K, H), np.float32)
    mg = np.ones((K, H), np.float32)
    btn = np.zeros((K, H, 3), np.float32)
    for k in range(K):
        ang = gy + (rng.uniform(-0.8, 0.8) if k < K // 2 else rng.uniform(-math.pi, math.pi))
        for t in range(H):
            ang += rng.normal(0.0, 0.10)
            th[k, t] = ang
        for b in range(3):
            p_p = 0.08 if b == 0 else 0.04
            t = 0
            while t < H:
                if rng.random() < p_p:
                    dur = int(rng.integers(2, 9))
                    btn[k, t:min(H, t + dur), b] = 1.0
                    t += dur + int(rng.integers(3, 10))
                else:
                    t += 1
    cam0 = np.full(K, float(I0[CI_CAM]) * ANG2RAD, np.float32)
    pads, Is, Fs = rollout_world_closed_cam(pool, [h0] * K, cam0, th, mg, btn, chunk=16)
    return Is, Fs, pads


@torch.no_grad()
def rollout_v8_600f(pool, model: BV8.BackboneV8, sch, dev: torch.device, h0, I0, F0,
                    goal_xyz: np.ndarray, mode: str = "direct", K: int = 24, H: int = 592, seed: int = 42):
    """Exact lineage-tracked K-arm H-frame rollout returning (Is, Fs, pads) — 100% power-on playable even for beam mode!"""
    torch.manual_seed(seed)
    G, Fc = sch.gi, sch.gf
    p0 = np.array([F0[CF_PX], F0[CF_PY], F0[CF_PZ]], np.float32)
    slots = list(range(K))
    pool.load(slots, [h0] * K)
    hierarchical = (mode == "subgoal")
    beam_entropy = (mode == "beam")
    rrt_fan = (mode == "rrt_fan")
    chunk = 16
    n_chunks = H // chunk
    H = n_chunks * chunk

    Is_out = np.zeros((K, H, len(I0)), dtype=I0.dtype)
    Fs_out = np.zeros((K, H, len(F0)), dtype=F0.dtype)
    pads_out = np.zeros((K, H), dtype=np.uint32)
    goal_t = torch.tensor(goal_xyz, dtype=torch.float32, device=dev)
    zero_wp = torch.zeros(K, 24, dtype=torch.float32, device=dev)
    zero_zg = torch.zeros(K, model.d, dtype=torch.float32, device=dev)
    no_star = torch.full((K,), BV8.NO_STAR_ID, dtype=torch.long, device=dev)
    active_target = goal_t[None, :].expand(K, -1).clone()
    # For `rrt_fan`: prevent neural mode collapse into walls by fanning targets across 3 regimes:
    #   Arms 0..7  : Direct target exploit (goal_xyz)
    #   Arms 8..15 : Subgoal / lateral-detour + upward-ramp targets (+/-50..120 deg around goal!)
    #   Arms 16..23: Wide 360-deg exploratory distant targets (matches pink-noise coverage with real SM64 movement tech!)
    if rrt_fan:
        rng_f = np.random.default_rng(seed)
        dp0 = goal_xyz - p0
        base_ang = math.atan2(float(dp0[0]), float(dp0[2]))
        base_r = max(1400.0, float(np.hypot(dp0[0], dp0[2])))
        fan_np = np.repeat(goal_xyz[None, :], K, axis=0).astype(np.float32)
        for k in range(8, 16):
            off = float(rng_f.choice([-1.0, 1.0]) * rng_f.uniform(0.65, 2.1))
            r_k = float(rng_f.uniform(1400.0, max(2400.0, base_r)))
            dy_k = float(dp0[1] + rng_f.uniform(0.0, 1100.0))
            fan_np[k] = [p0[0] + r_k * math.sin(base_ang + off), p0[1] + dy_k, p0[2] + r_k * math.cos(base_ang + off)]
        for k in range(16, K):
            ang_k = float(rng_f.uniform(-math.pi, math.pi))
            r_k = float(rng_f.uniform(1600.0, 4200.0))
            dy_k = float(rng_f.uniform(-400.0, 1400.0))
            fan_np[k] = [p0[0] + r_k * math.sin(ang_k), p0[1] + dy_k, p0[2] + r_k * math.cos(ang_k)]
        active_target = torch.from_numpy(fan_np).to(dev)
    sub_mode_arm = torch.arange(K, device=dev) % BV8.SUB_M
    visited_pts = [p0.copy()]
    hbuf = BV8.HistoryRingBuffer(K, len(I0), len(F0)) if getattr(model, "use_temporal", False) else None
    if hbuf is not None:
        hbuf.push_step(np.repeat(I0[None, :], K, 0), np.repeat(F0[None, :], K, 0), np.zeros(K, np.int64))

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
            if hierarchical and (ci % 8 == 0):
                far_full = BV8.mario_goal_vec(pos_a, yaw_a, goal_t[None, :].expand(K, -1))
                m2 = torch.full((K,), 2, dtype=torch.long, device=dev)
                g_ctx_far = model.build_goal_ctx(m2, zero_wp, far_full, zero_zg, no_star,
                                                 torch.zeros(K, device=dev), torch.ones(K, device=dev), torch.zeros(K, device=dev))
                h_idx = torch.where(torch.arange(K, device=dev) < K // 2, 2, 3)
                _, smu, sls, _ = model.predict_subgoal(za, g_ctx_far, h_idx)
                mu_sel = smu[torch.arange(K, device=dev), sub_mode_arm]
                sd_sel = sls[torch.arange(K, device=dev), sub_mode_arm].exp()
                dp_sub = unsymlog_t(mu_sel + 0.5 * sd_sel * torch.randn_like(mu_sel)) * 1000.0
                cand_t = pos_a + dp_sub
                dist_to_goal = (goal_t[None, :] - pos_a).norm(dim=-1)
                use_true = (dist_to_goal < 700.0) | (torch.arange(K, device=dev) < 4)
                active_target = torch.where(use_true[:, None], goal_t[None, :].expand(K, -1), cand_t)

            tgt = active_target if (hierarchical or rrt_fan) else goal_t[None, :].expand(K, -1)
            dist_now = (tgt - pos_a).norm(dim=-1)
            mode_id = torch.where(dist_now > 1200.0, 2, 1)
            far_f = BV8.mario_goal_vec(pos_a, yaw_a, tgt)
            g_ctx = model.build_goal_ctx(mode_id, zero_wp, far_f, zero_zg, no_star,
                                         torch.zeros(K, device=dev), torch.ones(K, device=dev), torch.zeros(K, device=dev))
            # Coherent flicker-free CVAE decoding: diversity purely from continuous latent `z_act` (0.0..z_hi),
            # ZERO frame-by-frame random button/stick flickering!
            z_hi = 1.45 if rrt_fan else (1.35 if beam_entropy else 1.25)
            ctx_c = model.cvae_ctx(torch.cat([za, ha[:, 1], g_ctx, pbtn], -1))
            pm_c, plv_c = model.p_head(ctx_c).chunk(2, -1)
            pstd_c = torch.exp(0.5 * plv_c.clamp(-6.0, 2.0))
            z_sc = torch.linspace(0.0, z_hi, K, device=dev)[:, None]
            z_sc[:min(2, K)] = 0.0
            z_act_c = pm_c + pstd_c * z_sc * torch.randn_like(pm_c)
            lb_c, ld_c, lm_c, dr_c = model.decode_chunk(ctx_c, z_act_c)
            b_cls_c = lb_c.argmax(-1)
            d_bin_c = ld_c.argmax(-1)
            m_bin_c = lm_c.argmax(-1)
            th_t = (yaw_a.float() * ANG2RAD)[:, None] + d_bin_c.float() * (2.0 * math.pi / BV8.N_DIR) + dr_c
            mg_t = BV8.MAG_VALS.to(dev)[m_bin_c]
            btn_t = torch.stack([((b_cls_c & 1) != 0).float(), ((b_cls_c & 2) != 0).float(), ((b_cls_c & 4) != 0).float()], dim=-1)

        th_np, mg_np, btn_np = th_t.float().cpu().numpy(), mg_t.float().cpu().numpy(), btn_t.float().cpu().numpy()
        btn_bits = (
            (btn_np[:, :, 0] > 0.5).astype(np.uint32) * E.A_BTN
            + (btn_np[:, :, 1] > 0.5).astype(np.uint32) * E.B_BTN
            + (btn_np[:, :, 2] > 0.5).astype(np.uint32) * E.Z_BTN
        )
        t_base = ci * chunk
        I_cur = s_np["gi"]
        # Step 16f chunk in 2f sub-steps + event-triggered 1f `prec1f` interrupt on `ACT_AIR_HIT_WALL` / `wall_kick_timer > 0`!
        for s0 in range(0, 16, 2):
            wk_mask = (I_cur[:, CI_ACTION] == 0x000008A7) | (I_cur[:, 12] > 0)
            if wk_mask.any() and getattr(model, "prec_btn", None) is not None:
                for dt in range(2):
                    sf = s0 + dt
                    cam_rad1 = I_cur[:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
                    pad1 = E.world_to_pad(th_np[:, sf:sf + 1], mg_np[:, sf:sf + 1], btn_bits[:, sf:sf + 1], cam_rad1)
                    wk_idx = np.flatnonzero((I_cur[:, CI_ACTION] == 0x000008A7) | (I_cur[:, 12] > 0)).tolist()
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
                        tgt_w = tgt[wk_idx]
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
                        pad1[wk_idx] = E.world_to_pad(th_w.float().cpu().numpy()[:, None], mg_w.float().cpu().numpy()[:, None], bb_w, cam_rad1[wk_idx])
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

        if beam_entropy and ci > 0 and (ci % 6 == 5) and (ci < n_chunks - 2):
            t_end = t_base + chunk
            cur_pos = np.stack([F_sub[:, -1, CF_PX], F_sub[:, -1, CF_PY], F_sub[:, -1, CF_PZ]], -1)
            alive = (I_cur[:, CI_LEVEL] == I0[CI_LEVEL]) & (I_cur[:, CI_CTRL] == 1)
            d_g = np.where(alive, np.linalg.norm(cur_pos - goal_xyz[None, :], axis=-1), 1e9)
            vis_arr = np.asarray(visited_pts, dtype=np.float32)
            d_vis = np.sqrt(((cur_pos[:, None, :] - vis_arr[None, :, :]) ** 2).sum(-1)).min(axis=1)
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
            hs = pool.save(elites)
            src_idx = [elites[k % len(elites)] for k in range(K)]
            # Preserve exact continuous trajectory + input lineage for every cloned beam arm!
            pads_out[:, :t_end] = pads_out[src_idx, :t_end]
            Is_out[:, :t_end] = Is_out[src_idx, :t_end]
            Fs_out[:, :t_end] = Fs_out[src_idx, :t_end]
            if hbuf is not None:
                hbuf.reorder(src_idx)
            pool.load(slots, [hs[k % len(hs)] for k in range(K)])
            pool.free(hs)

    return Is_out, Fs_out, pads_out


# Historical verified held-out & real-SM64 metrics for the progression chart & table (with explicit direction!)
MODEL_SPECS = [
    dict(
        id="pink", label="Pink Noise (Baseline)", short="Pink", color="#8b93a7",
        ckpt=None, mode="pink", data_snaps=0, params_m=0.0,
        held_iqe=None, held_sub_u=None, held_p1f_edge=None, blindspots="0/36",
        note="Correlated random stick + button holds — zero learned prior.",
    ),
    dict(
        id="v8", label="BackboneV8 (1.18M, 7 heads)", short="V8", color="#60a5fa",
        ckpt="backbone_v8.pt", mode="direct", data_snaps=1_180_000, params_m=30.5,
        held_iqe=0.70, held_sub_u=1296, held_p1f_edge=None, blindspots="12/36 (33%)",
        note="First unified 204-token Transformer (64 objs + 128 tris + IQE + 600f CVAE).",
    ),
    dict(
        id="v8_1", label="BackboneV8.1 (+RNG + 1f Prec)", short="V8.1", color="#22d3ee",
        ckpt="backbone_v8_1.pt", mode="direct", data_snaps=1_180_000, params_m=30.79,
        held_iqe=0.68, held_sub_u=814, held_p1f_edge=34.0, blindspots="14/36 (39%)",
        note="Added 205th exogenous RNG_STREAM token, 1f precision head, and cross-zone subgoal mask.",
    ),
    dict(
        id="v8_ei", label="BackboneV8-EI (+RL Distill Rd1)", short="V8-EI", color="#2dd4bf",
        ckpt="backbone_v8_ei.pt", mode="direct", data_snaps=1_180_000, params_m=30.79,
        held_iqe=0.66, held_sub_u=820, held_p1f_edge=38.0, blindspots="14/36 (39%)",
        note="Distilled IQE-shaped PPO winners back into V8.1; RL head discarded!",
    ),
    dict(
        id="v9", label="BackboneV9 (3.89M Expert-Gated)", short="V9", color="#c084fc",
        ckpt="backbone_v9.pt", mode="direct", data_snaps=3_894_141, params_m=30.79,
        held_iqe=0.53, held_sub_u=814, held_p1f_edge=49.4, blindspots="15/36 (42%)",
        note="Scaled to 3.89M snaps (+HER + obrrt-v1) with strict is_expert policy gating; WF=69.7%!",
    ),
    dict(
        id="v9_ei", label="BackboneV9-EI (+RL Distill Rd2)", short="V9-EI", color="#facc15",
        ckpt="backbone_v9_ei.pt", mode="direct", data_snaps=3_894_141, params_m=30.79,
        held_iqe=0.57, held_sub_u=818, held_p1f_edge=44.0, blindspots="13/36 (36%)",
        note="All-time single-shot 600f record (84.9% mean closed, CCM 89.3%, BoB 99.2%!).",
    ),
    dict(
        id="v10", label="BackboneV10 (5.25M + obrrt-v2 + 10-Obj RL)", short="V10", color="#34d399",
        ckpt="backbone_v10.pt", mode="direct", data_snaps=5_252_817, params_m=30.79,
        held_iqe=0.53, held_sub_u=798, held_p1f_edge=50.3, blindspots="16/36 (44%) / 22/36 port",
        note="5.25M snaps (+32 obrrt-v2 course/cap/BLJ trees + 10-obj RL); p1f_edge=50.3%, subErr=798u, 16/36 blindspots!",
    ),
    dict(
        id="v11", label="BackboneV11-Temporal (222 tok + ALL_GAME_RAM)", short="V11", color="#fb923c",
        ckpt="backbone_v11_temporal.pt", mode="direct", data_snaps=5_252_817, params_m=31.21,
        held_iqe=0.55, held_sub_u=801, held_p1f_edge=32.2, blindspots="14/36 (39%) / 22/36 port",
        note="Added ALL_GAME_RAM (all 89 gi + 46 gf + 20 global_timer harmonics); 80.9% direct, BoB=88.7%, WF beam=66.1%!",
    ),
    dict(
        id="v12", label="BackboneV12-WallRadar (238 tok + 6h Wall Escapes)", short="V12-Wall", color="#f43f5e",
        ckpt="backbone_v12_wallradar.pt", mode="subgoal", data_snaps=5_336_667, params_m=31.45,
        held_iqe=0.53, held_sub_u=792, held_p1f_edge=44.8, blindspots="17/36 (47%) / 22/36 port",
        note="16-sector GPU 3D Wall/Ledge/Cliff Radar + 16f causal-clean history + 84k 6h wall escapes; 84.7% subgoal, FIRST 1/1 Cap Switch & 4/5 Star Grabs!",
    ),
    dict(
        id="v13", label="BackboneV13-WholeLevelGeo (100% Zone Tris Perceiver!)", short="V13-Geo", color="#a855f7",
        ckpt="backbone_v13_wholegeo.pt", mode="direct", data_snaps=5_336_667, params_m=31.58,
        held_iqe=0.49, held_sub_u=746, held_p1f_edge=47.3, blindspots="17/36 (47%) / 22/36 port",
        note="ALL-TIME RECORD: 100% of ALL 886..2,976 zone triangles (every vertex, normal & ground type) via FlashAttention Perceiver! 87.4% raw single-shot (BoB 94.3%, CCM 97.5%, Castle 99.8%/7u, WF 64.8%!), iqe=0.49, dense32=90.7%, subErr=746u!",
    ),
    dict(
        id="v16", label="BackboneV16-GammaChop (ga.rs Exp-Gamma Prefix-Chop RL!)", short="V16-Gamma", color="#f59e0b",
        ckpt="backbone_v16_gammachop.pt", mode="direct", data_snaps=5_336_667, params_m=31.58,
        held_iqe=0.54, held_sub_u=755, held_p1f_edge=46.3, blindspots="17/36 (47%) / 23/36 port",
        note="Prior self-distilled on exact ga.rs exp-gamma (0.98/0.99/0.995) regret-chopped prefixes; WF 600f=70.3% (+2077u)!",
    ),
    dict(
        id="techforge", label="Savestate-Fork (Zero-WM, 16f Rollback + 12 SM64 Tech Skills)", short="SaveFork", color="#10b981",
        ckpt=None, mode="techforge", data_snaps=0, params_m=0.0,
        held_iqe=None, held_sub_u=None, held_p1f_edge=None, blindspots="Zero-WM Savestate Abuse",
        note="ZERO world model / 0% GPU! Direct 30Hz C++ SM64 savestate rollback every 16f + 12 state-reactive speedrun tech skills (LongJump, DiveRollout, TripleJump, Sideflip, Backflip, 1f Wall-Kick Chain, SlideKick, BLJ) + Pink superset!",
    ),
    dict(
        id="ref_graph", label="RefGraph (SoRB 0%-GPU, 24D Mario-State kNN + Dijkstra)", short="RefGraph", color="#22d3ee",
        ckpt=None, mode="ref_graph", data_snaps=1920000, params_m=0.0,
        held_iqe=None, held_sub_u=None, held_p1f_edge=None, blindspots="Parameter-Free SoRB",
        note="Parameter-free 24D Mario-state cKDTree + exact directed physics edges + Dijkstra (0% GPU, exact triangle ineq).",
    ),
    dict(
        id="crl_v4", label="WorldCRL-V4 (SameZone 18.4M Joint TF)", short="CRL-V4", color="#f472b6",
        ckpt="world_crl_v4_samezone_tf.pt", mode="crl_v4", data_snaps=1920000, params_m=18.4,
        held_iqe=0.60, held_sub_u=None, held_p1f_edge=None, blindspots="SameZone Contrastive",
        note="18.4M Full-Mario Joint World Transformer trained with 80% same-zone B=128 contrastive batches.",
    ),
    dict(
        id="crl_v5", label="WorldCRL-V5 (Tied Min-Frame QMet, 100% Tri-Ineq)", short="CRL-V5", color="#fbbf24",
        ckpt="world_crl_v5_true_qmet.pt", mode="crl_v5", data_snaps=1920000, params_m=18.4,
        held_iqe=0.50, held_sub_u=None, held_p1f_edge=None, blindspots="100% Tri-Ineq (rho=0.82)",
        note="18.4M Tied phi===psi (100% exact triangle ineq, ~1.0x real-frame calibration on 8-48f, held-70star rho=0.822).",
    ),
    dict(
        id="hnsw_crl", label="HNSW-CRL (Two-Tier 65k O(log N) + QD)", short="HNSW-CRL", color="#e879f9",
        ckpt="world_crl_v5_true_qmet.pt", mode="hnsw_crl", data_snaps=1618239, params_m=18.4,
        held_iqe=0.50, held_sub_u=None, held_p1f_edge=None, blindspots="Two-Tier 65k HNSW+QD",
        note="Two-Tier 65k O(log N) WorldCRL-V5 HNSW (all 1.62M states cell-deduped, 0.06s disk cache, 0.05ms live insert, camera-aligned 64f GA & novelty seeds across Obj-RRT, OSRRTV2, and HNSW-QD-RRT*!).",
    ),
]


def _load_compat(ckpt_path: str, dev: torch.device):
    """Load any V8 / V8.1 / V9 / V10 checkpoint cleanly (V8 had no RNG/1f head -> strict=False fallback)."""
    try:
        return BV8.load_backbone_v8(ckpt_path, dev)
    except RuntimeError:
        ck = torch.load(ckpt_path, map_location=dev, weights_only=False)
        from sm64bb.schema import Schema
        sch = Schema()
        cfg = ck["cfg"]
        m = BV8.BackboneV8(sch, d=cfg["d"], layers=cfg["layers"], heads=cfg["heads"]).to(dev)
        m.load_state_dict(ck["model"], strict=False)
        m.eval()
        return m, sch, ck


def summarize_rollout(Is, Fs, pads, lv0, start_xyz, goal_xyz):
    K, T, _ = Fs.shape
    pos = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)  # [K, T, 3]
    same_lv = (Is[:, :, CI_LEVEL] == lv0)
    dists = np.where(same_lv, np.linalg.norm(pos - goal_xyz[None, None, :], axis=-1), 1e9)
    init_d = float(np.linalg.norm(start_xyz - goal_xyz))

    arm_min_d = dists.min(axis=1)
    arm_best_t = dists.argmin(axis=1)
    arm_closed = np.clip(100.0 * (1.0 - arm_min_d / max(1.0, init_d)), 0.0, 100.0)
    best_k = int(np.argmin(arm_min_d))

    # Unique 300u spatial buckets & unique actions across all K arms
    cells = set()
    uniq_acts = set()
    arms_out = []
    stride = 4
    ts = list(range(0, T, stride))
    if ts[-1] != T - 1:
        ts.append(T - 1)

    for k in range(K):
        pts = [[round(float(start_xyz[0]), 1), round(float(start_xyz[1]), 1), round(float(start_xyz[2]), 1)]]
        max_dy = 0.0
        for t in range(T):
            if same_lv[k, t]:
                p = pos[k, t]
                cells.add((int(p[0] // 300), int(p[1] // 200), int(p[2] // 300)))
                uniq_acts.add(int(Is[k, t, CI_ACTION]))
                dy = float(p[1] - start_xyz[1])
                if dy > max_dy:
                    max_dy = dy
        last_valid = start_xyz.copy()
        for t in ts:
            if same_lv[k, t]:
                last_valid = pos[k, t]
            pts.append([round(float(last_valid[0]), 1), round(float(last_valid[1]), 1), round(float(last_valid[2]), 1)])
        arms_out.append(dict(
            k=k,
            closed=round(float(arm_closed[k]), 1),
            min_dist=round(float(arm_min_d[k]), 0),
            best_f=int(arm_best_t[k]),
            max_dy=round(float(max_dy), 0),
            pts=pts,
        ))

    return dict(
        best_k=best_k,
        closed=round(float(arm_closed[best_k]), 1),
        mean_closed=round(float(arm_closed.mean()), 1),
        min_dist=round(float(arm_min_d[best_k]), 0),
        buckets=len(cells),
        uniq_acts=len(uniq_acts),
        max_dy=round(float(max(a["max_dy"] for a in arms_out)), 0),
        arms=arms_out,
    )


def main():
    os.makedirs(os.path.join(OUT_DIR, "replays"), exist_ok=True)
    os.makedirs(os.path.join(OUT_DIR, "tasks"), exist_ok=True)
    dev = torch.device("cuda")
    pool = E.make_pool(28, threads=14)
    tas_p = os.path.join(E.V2, "ref/tas/full-70star-U.m64")
    tas = E.read_movie(tas_p)
    pool.reset([0])
    I_all, F_all, _ = pool.wm_rollout([0], tas[None, :15_000].astype(np.uint32))
    I_all, F_all = I_all[0], F_all[0]

    def first_ctrl_in(lv, min_f=0):
        idx = np.nonzero((I_all[:, CI_LEVEL] == lv) & (I_all[:, CI_CTRL] == 1) & (I_all[:, CI_PMODE] == 0) & (np.arange(len(I_all)) >= min_f))[0]
        return int(idx[0])

    task_defs = [
        dict(id="castle_bob", name="Castle Lobby → BoB Door", level=6, area=1, f0=first_ctrl_in(6, 500), goal=[-3200.0, 205.0, -740.0]),
        dict(id="bob_mountain", name="BoB → Mountain Mid", level=9, area=1, f0=first_ctrl_in(9, 500), goal=[-400.0, 850.0, 1100.0]),
        dict(id="wf_fortress", name="WF → Fortress Top", level=24, area=1, f0=first_ctrl_in(24, 2000), goal=[1500.0, 3200.0, 400.0]),
        dict(id="ccm_cabin", name="CCM → Lower Cabin", level=5, area=1, f0=first_ctrl_in(5, 5000), goal=[2500.0, -4400.0, 4800.0]),
        dict(id="grounds_door", name="Castle Grounds → Door", level=16, area=1, f0=first_ctrl_in(16, 100), goal=[-1328.0, 800.0, -1100.0]),
    ]

    # Prepare handles + start metadata
    tasks_meta = []
    handles = {}
    for td in task_defs:
        f0 = td["f0"]
        h0 = pool.replay(0, tas[:f0 + 1])
        handles[td["id"]] = h0
        I0, F0 = I_all[f0], F_all[f0]
        ar = int(I0[CI_AREA])
        start_xyz = np.array([F0[CF_PX], F0[CF_PY], F0[CF_PZ]], np.float32)
        goal_xyz = np.array(td["goal"], np.float32)
        # Also record the real held-out 70-star WR trajectory for reference ghost overlay!
        ref_pts = []
        for t in range(f0, min(len(F_all), f0 + 592), 4):
            if int(I_all[t, CI_LEVEL]) != td["level"]:
                break
            ref_pts.append([round(float(F_all[t, CF_PX]), 1), round(float(F_all[t, CF_PY]), 1), round(float(F_all[t, CF_PZ]), 1)])
        tasks_meta.append(dict(
            id=td["id"], name=td["name"], level=td["level"], area=ar, zone=td["level"] * 256 + ar,
            f0=f0, start=[round(float(x), 1) for x in start_xyz], goal=td["goal"],
            start_dist=round(float(np.linalg.norm(start_xyz - goal_xyz)), 0),
            ref_pts=ref_pts,
        ))

    # Run all 7 model generations on all 5 tasks!
    K = 24
    H = 592
    per_task_data = {tm["id"]: dict(task=tm, models={}) for tm in tasks_meta}
    model_summaries = []
    t0 = time.time()

    for spec in MODEL_SPECS:
        mid = spec["id"]
        print(f"\n[EvoViz] Exporting {spec['label']} (mode={spec['mode']})...", flush=True)
        model = sch = None
        if spec["ckpt"] is not None:
            cp = os.path.join(E.CKPT_DIR, spec["ckpt"])
            if not os.path.exists(cp):
                print(f"  Skipping missing {cp}", flush=True)
                continue
            model, sch, _ = _load_compat(cp, dev)

        closed_list, bkt_list = [], []
        for tm in tasks_meta:
            tid = tm["id"]
            f0 = tm["f0"]
            h0 = handles[tid]
            I0, F0 = I_all[f0], F_all[f0]
            start_xyz = np.array(tm["start"], np.float32)
            goal_xyz = np.array(tm["goal"], np.float32)

            if spec["mode"] == "pink":
                Is, Fs, pads = rollout_pink_600f(pool, h0, I0, F0, goal_xyz=goal_xyz, K=K, H=H)
            else:
                Is, Fs, pads = rollout_v8_600f(pool, model, sch, dev, h0, I0, F0, goal_xyz, mode=spec["mode"], K=K, H=H)

            res = summarize_rollout(Is, Fs, pads, tm["level"], start_xyz, goal_xyz)
            # Save playable .m64 for the best arm from power-on frame 0!
            bk = res["best_k"]
            full_m64 = np.concatenate([tas[:f0 + 1], pads[bk]]).astype(np.uint32)
            m64_rel = f"replays/{tid}_{mid}.m64"
            E.write_movie(os.path.join(OUT_DIR, m64_rel), full_m64)
            res["m64"] = m64_rel
            res["start_frame"] = max(0, f0 - 8)
            res["mode"] = spec["mode"]
            per_task_data[tid]["models"][mid] = res
            closed_list.append(res["closed"])
            bkt_list.append(res["buckets"])
            print(f"  {tid:14s}: closed={res['closed']:5.1f}% (dist={res['min_dist']:5.0f}u) bkt={res['buckets']:3d} dy=+{res['max_dy']:.0f}", flush=True)

        ms = dict(spec)
        ms["avg_closed"] = round(float(np.mean(closed_list)), 1)
        ms["avg_buckets"] = round(float(np.mean(bkt_list)), 1)
        ms["per_task_closed"] = {tm["id"]: c for tm, c in zip(tasks_meta, closed_list)}
        model_summaries.append(ms)

    # Write per-task JSON files & master index.json!
    for tid, payload in per_task_data.items():
        with open(os.path.join(OUT_DIR, f"tasks/{tid}.json"), "w") as f:
            json.dump(payload, f)

    index_payload = dict(
        ready=True,
        generated_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        horizon_frames=H,
        n_arms=K,
        stride_frames=4,
        source_movie="full-70star-U.m64 (strictly held-out, ZERO WR curves fed to models)",
        metrics_guide=[
            dict(key="avg_closed", label="600f Closure %", dir="up", fmt="%", desc="Closest distance closed toward 600f target across 24 real-SM64 arms"),
            dict(key="held_iqe", label="IQE Dist Error", dir="down", fmt="", desc="Held-out quasimetric frame-distance prediction error (lower = sharper value function)"),
            dict(key="held_sub_u", label="Subgoal Error (u)", dir="down", fmt="u", desc="Held-out 3D intermediate subgoal prediction error (lower = tighter route foresight)"),
            dict(key="held_p1f_edge", label="1f Button Edge %", dir="up", fmt="%", desc="Held-out frame-exact A/B/Z press-edge accuracy (higher = crisper tricks)"),
            dict(key="blindspots", label="36 Blindspots", dir="up", fmt="", desc="Hard held-out 70-star trick windows solved (leaps, slopes, BLJ, Wing Cap, stars)"),
        ],
        models=model_summaries,
        tasks=[{k: v for k, v in tm.items() if k != "ref_pts"} for tm in tasks_meta],
    )
    with open(os.path.join(OUT_DIR, "index.json"), "w") as f:
        json.dump(index_payload, f, indent=2)

    for h in handles.values():
        pool.free([h])
    print(f"\n[EvoViz DONE in {time.time()-t0:.1f}s] Exported {len(model_summaries)} models x {len(tasks_meta)} tasks -> {OUT_DIR}", flush=True)


if __name__ == "__main__":
    main()
