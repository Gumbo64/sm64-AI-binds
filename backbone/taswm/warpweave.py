"""WarpWeave: Indefinite Speedup & Soft-Funnel Stitching Engine for SM64 TASes.

Upgraded v2 architecture:
1. Exact earliest-goal-frame detection (`find_goal_frame` with A-mash cutscene cushion):
   Never falsely rejects shortcuts that arrive slightly earlier or later at a star/painting/warp!
2. Three synergistic GPU+CPU speedup operators per segment:
   - Op 1 (End-Approach Direct Shortcut): Targets the final controllable span before a star grab,
     painting entry, or door warp using ComboProposer (modes 0..4) + HyperMarioWM fast screening +
     exact Hybrid BPTT -> shoots Mario straight into the star/warp earlier with ZERO suffix chaos!
   - Op 2 (Windowed LNS + Soft-Funnel Dense Track Stitcher): Shortens high-slack interior windows
     [ta, tb] via ComboProposer + HyperMarioWM screening + Hybrid BPTT + closed-loop PD/BPTT dense
     trajectory-tracking bridges (preserving C-buttons & action rhythm)!
   - Op 3 (Parallel Dead-Span & Slow-Turn Excision): Excises meandering/hesitation/menu-slack
     frames in parallel across 14 CPU threads + closed-loop PD mending!
3. Full-Movie Self-Healing Splicer: Assembles all improved segments chronologically from power-on,
   handling soft-funnel RNG/timer shifts via phase alignment, and verifies exact 120 stars + Grand Star!
"""
import argparse
import json
import math
import os
import time
import numpy as np
import torch
import torch.nn.functional as Fn

import env as E
import geo_phys as GP
import hyper_wm as HWM
import combo_proposer as CP
import mlf

CI_LEVEL = E.ci("level")
CI_AREA = E.ci("area")
CI_ACT = E.ci("act")
CI_STARS = E.ci("stars")
CI_KEYS = E.ci("keys")
CI_SAVE = E.ci("save_flags")
CI_CTRL = E.ci("controllable")
CI_PMODE = E.ci("play_mode")
CI_YAW = E.ci("yaw")
CI_CAM = E.ci("cam_yaw")
CI_ACTION = E.ci("action")
CI_CS0 = E.ci("cs0")
CI_CS_END = CI_CS0 + 25
CF_PX, CF_PY, CF_PZ = E.cf("pos_x"), E.cf("pos_y"), E.cf("pos_z")
CF_VX, CF_VY, CF_VZ = E.cf("vel_x"), E.cf("vel_y"), E.cf("vel_z")
CF_FWD = E.cf("fwd_vel")

# Keep CI_ACT alias for riftrrt compatibility (riftrrt uses CI_ACT for Mario action)
CI_MARIO_ACT = CI_ACTION


def milestone_sig(I_row: np.ndarray) -> tuple:
    """Exact progress & zone signature."""
    return (
        int(I_row[CI_LEVEL]),
        int(I_row[CI_AREA]),
        int(I_row[CI_STARS]),
        int(I_row[CI_KEYS]),
        int(I_row[CI_SAVE]),
        tuple(int(x) for x in I_row[CI_CS0:CI_CS_END]),
    )


def make_goal_spec(I_end_row: np.ndarray, I_next_row: np.ndarray = None, is_hub: bool = False) -> dict:
    """Exact target milestone spec for a segment (including the transition into next_level if present)."""
    ref = I_next_row if I_next_row is not None else I_end_row
    return dict(
        level=int(ref[CI_LEVEL]),
        area=int(ref[CI_AREA]),
        act=int(ref[CI_ACT]) if is_hub else -1,
        stars=int(ref[CI_STARS]),
        keys=int(ref[CI_KEYS]),
        save_flags=int(ref[CI_SAVE]),
        cs=tuple(int(x) for x in ref[CI_CS0:CI_CS_END]),
        is_hub=is_hub,
    )


def find_goal_frame(I_seq: np.ndarray, gspec: dict) -> int:
    """Scan rollout rows I_seq [T, NI] for the EARLIEST frame satisfying gspec.
    Returns 1-based length (number of pads needed), or -1 if unmet."""
    lvl = I_seq[:, CI_LEVEL]
    stars = I_seq[:, CI_STARS]
    keys = I_seq[:, CI_KEYS]
    save = I_seq[:, CI_SAVE]
    m = (lvl == gspec["level"]) & (stars >= gspec["stars"]) & (keys >= gspec["keys"]) & ((save & gspec["save_flags"]) == gspec["save_flags"])
    if gspec["area"] >= 0:
        m = m & (I_seq[:, CI_AREA] == gspec["area"])
    if gspec["is_hub"] and gspec["act"] >= 0:
        m = m & (I_seq[:, CI_ACT] == gspec["act"])
    cand = np.nonzero(m)[0]
    if len(cand) == 0:
        return -1
    tgt_cs = np.array(gspec["cs"], dtype=np.int32)
    for t in cand:
        # Must have at least all star bits of tgt_cs
        if ((I_seq[t, CI_CS0:CI_CS_END] & tgt_cs) == tgt_cs).all():
            return int(t) + 1
    return -1


def a_mash_cushion(n: int = 36) -> np.ndarray:
    """Alternating A-press cushion so star dances / save menus / transitions complete cleanly."""
    p = np.zeros(n, dtype=np.uint32)
    p[0::2] = np.uint32(E.A_BTN << 16)
    return p


def bptt_polish(
    wm: HWM.HyperMarioWM, geo: GP.FastGeo,
    s0, act0, pact0, ast0, zone, pbtn,
    th_init, mg_init, btn_fixed,
    target_pos: torch.Tensor, target_vel: torch.Tensor = None,
    iters: int = 16, lr: float = 0.08, use_hybrid: bool = True,
):
    """Differentiable HyperMarioWM BPTT optimizing continuous stick (theta, mag) for fixed discrete buttons."""
    B, H = th_init.shape
    th_p = th_init.detach().clone().requires_grad_(True)
    mlog = torch.logit(mg_init.detach().clamp(0.05, 0.95)).clone().requires_grad_(True)
    opt = torch.optim.Adam([{"params": [th_p], "lr": lr}, {"params": [mlog], "lr": lr * 3.0}])

    best_loss = torch.full((B,), 1e18, device=s0.device)
    best_th = th_init.detach().clone()
    best_mg = mg_init.detach().clone()

    for it in range(iters + 1):
        mg_p = torch.sigmoid(mlog)
        with torch.autocast("cuda", torch.bfloat16):
            outs = wm.rollout_actions(
                geo, s0, act0, pact0, ast0, zone, pbtn,
                th_p, mg_p, btn_fixed, use_hybrid=use_hybrid, use_st=True,
            )
        pos_seq = torch.stack([o[0][:, :3].float() for o in outs], dim=1)
        vel_seq = torch.stack([o[0][:, 3:6].float() for o in outs], dim=1)
        ev_seq = torch.stack([o[3].float() for o in outs], dim=1)
        dists = (pos_seq - target_pos[:, None, :]).norm(dim=-1)
        if target_vel is not None:
            v_err = (vel_seq[:, -1] - target_vel).norm(dim=-1)
            loss_b = dists[:, -1] + 0.35 * dists.min(dim=1).values + 4.0 * v_err
        else:
            time_pen = torch.arange(H, device=s0.device, dtype=torch.float32)[None, :] * 4.5
            eff = dists + time_pen
            soft_e = -25.0 * torch.logsumexp(-eff / 25.0, dim=1)
            loss_b = soft_e + 0.25 * dists.min(dim=1).values
        pdie = torch.sigmoid(ev_seq[:, :, 0]).max(dim=1).values
        loss_b = loss_b + 800.0 * pdie

        with torch.no_grad():
            imp = loss_b < best_loss
            best_loss = torch.where(imp, loss_b, best_loss)
            best_th[imp] = th_p.detach()[imp]
            best_mg[imp] = mg_p.detach()[imp]
        if it == iters:
            break
        opt.zero_grad(set_to_none=True)
        loss_b.sum().backward()
        torch.nn.utils.clip_grad_norm_([th_p, mlog], 8.0)
        opt.step()

    return best_th, best_mg, best_loss


def bptt_track_dense(
    wm: HWM.HyperMarioWM, geo: GP.FastGeo,
    s0, act0, pact0, ast0, zone, pbtn,
    th_init, mg_init, btn_fixed,
    ref_pos_seq: torch.Tensor, ref_vel_end: torch.Tensor, ref_yaw_end: torch.Tensor,
    iters: int = 18, lr: float = 0.09, use_hybrid: bool = True,
):
    """Dense trajectory-tracking Hybrid BPTT: converges (pos[0:B], vel[B-1], yaw[B-1]) onto reference!"""
    B, H = th_init.shape
    th_p = th_init.detach().clone().requires_grad_(True)
    mlog = torch.logit(mg_init.detach().clamp(0.05, 0.95)).clone().requires_grad_(True)
    opt = torch.optim.Adam([{"params": [th_p], "lr": lr}, {"params": [mlog], "lr": lr * 3.0}])

    best_loss = torch.full((B,), 1e18, device=s0.device)
    best_th = th_init.detach().clone()
    best_mg = mg_init.detach().clone()
    w_t = torch.linspace(0.4, 2.0, H, device=s0.device)[None, :]
    ref_sy = torch.sin(ref_yaw_end)
    ref_cy = torch.cos(ref_yaw_end)

    for it in range(iters + 1):
        mg_p = torch.sigmoid(mlog)
        with torch.autocast("cuda", torch.bfloat16):
            outs = wm.rollout_actions(
                geo, s0, act0, pact0, ast0, zone, pbtn,
                th_p, mg_p, btn_fixed, use_hybrid=use_hybrid, use_st=True,
            )
        pos_seq = torch.stack([o[0][:, :3].float() for o in outs], dim=1)
        vel_end = outs[-1][0][:, 3:6].float()
        sy_end, cy_end = outs[-1][0][:, 11].float(), outs[-1][0][:, 12].float()
        ev_seq = torch.stack([o[3].float() for o in outs], dim=1)

        d_seq = (pos_seq - ref_pos_seq[None, :, :]).norm(dim=-1)
        d_end = d_seq[:, -1]
        v_end = (vel_end - ref_vel_end[None, :]).norm(dim=-1)
        yaw_err = 1.0 - (sy_end * ref_sy + cy_end * ref_cy)
        pdie = torch.sigmoid(ev_seq[:, :, 0]).max(dim=1).values
        loss_b = (d_seq * w_t).mean(dim=1) + 2.5 * d_end + 4.0 * v_end + 50.0 * yaw_err + 800.0 * pdie

        with torch.no_grad():
            imp = loss_b < best_loss
            best_loss = torch.where(imp, loss_b, best_loss)
            best_th[imp] = th_p.detach()[imp]
            best_mg[imp] = mg_p.detach()[imp]
        if it == iters:
            break
        opt.zero_grad(set_to_none=True)
        loss_b.sum().backward()
        torch.nn.utils.clip_grad_norm_([th_p, mlog], 8.0)
        opt.step()

    return best_th, best_mg, best_loss


def closed_loop_pursuit_bridges(pool, start_h, I_start, F_start, ref_pads, I_ref, F_ref, B_frames: int, n_arms: int = 12):
    """Exact closed-loop pure-pursuit PD bridges in sm64env preserving reference buttons (incl. C-buttons!)."""
    ids = list(range(n_arms))
    pool.load(ids, [start_h] * n_arms)
    ref_pos = np.stack([F_ref[:B_frames, CF_PX], F_ref[:B_frames, CF_PY], F_ref[:B_frames, CF_PZ]], -1)
    ref_cam = I_ref[:B_frames, CI_CAM].astype(np.float32) * HWM.ANG2RAD
    th_ref, mg_ref, btn_ref = HWM.pads_to_world_actions_np(ref_pads[:B_frames], ref_cam)
    bits_ref = (
        (btn_ref[:, 0] > 0.5).astype(np.uint32) * E.A_BTN
        + (btn_ref[:, 1] > 0.5).astype(np.uint32) * E.B_BTN
        + (btn_ref[:, 2] > 0.5).astype(np.uint32) * E.Z_BTN
    )
    other_bits = ((ref_pads[:B_frames] >> 16) & 0xFFFF) & np.uint32(0xFFFF ^ (E.A_BTN | E.B_BTN | E.Z_BTN))

    configs = [
        (0.0, 2, 0, 0),   # exact verbatim ref pads!
        (0.35, 3, 0, 0),
        (0.60, 4, 0, 0),
        (0.85, 5, 0, 1),
        (1.00, 3, 0, 1),
        (1.00, 6, 0, 1),
        (1.00, 10, 0, 1),
        (0.75, 4, -1, 1),
        (0.75, 4, 1, 1),
        (0.90, 6, -2, 1),
        (0.90, 6, 2, 1),
        (1.00, 4, 0, 2),
    ][:n_arms]

    cur_pos = np.tile(np.array([F_start[CF_PX], F_start[CF_PY], F_start[CF_PZ]], dtype=np.float32), (n_arms, 1))
    cur_cam = np.full(n_arms, float(I_start[CI_CAM]) * HWM.ANG2RAD, dtype=np.float32)
    pads_out = np.zeros((n_arms, B_frames), dtype=np.uint32)
    step_k = 2
    for t0 in range(0, B_frames, step_k):
        t1 = min(B_frames, t0 + step_k)
        dt = t1 - t0
        p_chunk = np.zeros((n_arms, dt), dtype=np.uint32)
        for a_i, (alpha, lk, bsh, mm) in enumerate(configs):
            if alpha == 0.0 and bsh == 0 and mm == 0:
                p_chunk[a_i, :] = ref_pads[t0:t1]
                continue
            tgt_idx = min(B_frames - 1, t0 + lk)
            dp = ref_pos[tgt_idx] - cur_pos[a_i]
            dh = float(math.hypot(float(dp[0]), float(dp[2])))
            p_yaw = math.atan2(float(dp[0]), float(dp[2])) if dh > 3.0 else float(th_ref[t0])
            for k in range(dt):
                tk = t0 + k
                diff = ((p_yaw - float(th_ref[tk]) + math.pi) % (2 * math.pi)) - math.pi
                th_k = float(th_ref[tk]) + alpha * diff
                if mm == 0:
                    mg_k = float(mg_ref[tk])
                elif mm == 1:
                    mg_k = 1.0 if dh > 18.0 else float(mg_ref[tk])
                else:
                    mg_k = float(np.clip(dh / 90.0, 0.25, 1.0)) if dh > 8.0 else float(mg_ref[tk])
                b_idx = int(np.clip(tk + bsh, 0, B_frames - 1))
                b_full = int(bits_ref[b_idx]) | int(other_bits[tk])
                p_chunk[a_i, k] = int(E.world_to_pad(np.array([th_k]), np.array([mg_k]), np.array([b_full]), np.array([cur_cam[a_i]]))[0])
        pads_out[:, t0:t1] = p_chunk
        Ic, Fc, _ = pool.wm_rollout(ids, p_chunk)
        cur_pos = np.stack([Fc[:, -1, CF_PX], Fc[:, -1, CF_PY], Fc[:, -1, CF_PZ]], -1)
        cur_cam = Ic[:, -1, CI_CAM].astype(np.float32) * HWM.ANG2RAD

    end_vel = np.stack([Fc[:, -1, CF_VX], Fc[:, -1, CF_VY], Fc[:, -1, CF_VZ]], -1)
    tgt_pos = ref_pos[-1]
    tgt_vel = np.array([F_ref[B_frames - 1, CF_VX], F_ref[B_frames - 1, CF_VY], F_ref[B_frames - 1, CF_VZ]], dtype=np.float32)
    errs = np.linalg.norm(cur_pos - tgt_pos[None], axis=-1) + 2.0 * np.linalg.norm(end_vel - tgt_vel[None], axis=-1)
    return pads_out, errs


def make_seed_mutations(seed_pads: np.ndarray, cam_seq: np.ndarray, goal_yaw: float, H: int, n_mut: int, rng: np.random.Generator):
    """Smart seed-compression, frame-drop, and trick-injection proposals of length H."""
    L = len(seed_pads)
    th_s, mg_s, btn_s = HWM.pads_to_world_actions_np(seed_pads, cam_seq[:L])
    out_th = np.zeros((n_mut, H), dtype=np.float32)
    out_mg = np.zeros((n_mut, H), dtype=np.float32)
    out_btn = np.zeros((n_mut, H, 3), dtype=np.float32)

    for i in range(n_mut):
        kind = i % 6
        if kind == 0:
            drop = int(rng.integers(2, max(3, min(24, L // 2))))
            cut = int(rng.integers(0, max(1, L - drop - 2)))
            th_m = np.concatenate([th_s[:cut], th_s[cut + drop:]])
            mg_m = np.concatenate([mg_s[:cut], mg_s[cut + drop:]])
            bt_m = np.concatenate([btn_s[:cut], btn_s[cut + drop:]])
        elif kind == 1:
            th_m = np.full(H, goal_yaw + rng.uniform(-0.18, 0.18), dtype=np.float32)
            mg_m = np.ones(H, dtype=np.float32)
            bt_m = np.zeros((H, 3), dtype=np.float32)
            phase = int(rng.integers(0, 6))
            period = int(rng.choice([14, 18, 22, 26]))
            if rng.random() < 0.55:
                for t in range(phase, H, period):
                    bt_m[t:min(H, t + 2), 2] = 1.0
                    bt_m[min(H - 1, t + 1):min(H, t + 4), 0] = 1.0
            else:
                for t in range(phase, H, period):
                    bt_m[t:min(H, t + 2), 1] = 1.0
                    if t + 4 < H:
                        bt_m[t + 4:min(H, t + 6), 0] = 1.0
        elif kind == 2:
            alpha = rng.uniform(0.3, 0.9)
            diff = ((goal_yaw - th_s + math.pi) % (2 * math.pi)) - math.pi
            th_m = th_s + alpha * diff
            mg_m = np.clip(mg_s + rng.uniform(0.15, 0.5), 0.0, 1.0)
            sh = int(rng.integers(1, 7))
            bt_m = np.roll(btn_s, -sh, axis=0)
            bt_m[-sh:] = 0.0
        elif kind == 3:
            th_m = np.full(H, goal_yaw + rng.uniform(-0.12, 0.12), dtype=np.float32)
            mg_m = np.ones(H, dtype=np.float32)
            bt_m = np.zeros((H, 3), dtype=np.float32)
            t = int(rng.integers(0, 5))
            while t < H:
                dur = int(rng.integers(2, 6))
                bt_m[t:min(H, t + dur), 0] = 1.0
                t += int(rng.integers(12, 22))
        elif kind == 4:
            back_yaw = goal_yaw + math.pi + rng.uniform(-0.15, 0.15)
            th_m = np.full(H, back_yaw, dtype=np.float32)
            mg_m = np.ones(H, dtype=np.float32)
            bt_m = np.zeros((H, 3), dtype=np.float32)
            s0 = int(rng.integers(0, 4))
            bt_m[s0:, 2] = 1.0
            bt_m[s0::2, 0] = 1.0
        else:
            th_m = th_s + rng.normal(0, 0.14, size=L).astype(np.float32)
            mg_m = np.clip(mg_s + rng.normal(0, 0.1, size=L), 0.0, 1.0).astype(np.float32)
            bt_m = btn_s.copy()
            k_pos = int(rng.integers(0, max(1, L - 4)))
            bt_m[k_pos:k_pos + 3, int(rng.integers(0, 3))] = 1.0

        m_len = min(H, len(th_m))
        out_th[i, :m_len] = th_m[:m_len]
        out_mg[i, :m_len] = mg_m[:m_len]
        out_btn[i, :m_len] = bt_m[:m_len]
        if m_len < H:
            out_th[i, m_len:] = goal_yaw
            out_mg[i, m_len:] = 1.0
    return out_th, out_mg, out_btn


def rollout_world_closed_cam(pool, start_handles, cam0_rad, th_np, mg_np, btn_np, chunk: int = 6):
    """Run B world-frame trajectories [B, H] in parallel on sm64env, updating camera yaw every `chunk` frames."""
    B, H = th_np.shape
    ids = list(range(B))
    pool.load(ids, start_handles)
    cam = np.asarray(cam0_rad, dtype=np.float32).copy()
    pads_exec = np.zeros((B, H), dtype=np.uint32)
    I_chunks, F_chunks = [], []
    bits = (
        (btn_np[:, :, 0] > 0.5).astype(np.uint32) * E.A_BTN
        + (btn_np[:, :, 1] > 0.5).astype(np.uint32) * E.B_BTN
        + (btn_np[:, :, 2] > 0.5).astype(np.uint32) * E.Z_BTN
    )
    for t0 in range(0, H, chunk):
        t1 = min(H, t0 + chunk)
        p_c = E.world_to_pad(th_np[:, t0:t1], mg_np[:, t0:t1], bits[:, t0:t1], cam[:, None])
        pads_exec[:, t0:t1] = p_c
        Ic, Fc, _ = pool.wm_rollout(ids, p_c.astype(np.uint32))
        I_chunks.append(Ic)
        F_chunks.append(Fc)
        cam = Ic[:, -1, CI_CAM].astype(np.float32) * HWM.ANG2RAD
    return pads_exec, np.concatenate(I_chunks, axis=1), np.concatenate(F_chunks, axis=1)


class WarpWeave:
    """Indefinite Speedup & Soft-Funnel Stitching Engine (v2)."""

    def __init__(self, wm_ckpt: str, combo_ckpt: str, threads: int = 14, pool_size: int = 28, device: str = "cuda"):
        self.dev = torch.device(device)
        torch.backends.cuda.matmul.allow_tf32 = True
        self.zt = E.zone_tris()
        self.geo = GP.FastGeo(self.zt, self.dev, zones=set(self.zt))
        self.phys = GP.FastPhys(self.geo)
        self.wm, self.vocab, self.vocab_lut, _ = HWM.load_hyper_wm(wm_ckpt, self.dev, geo=self.geo, phys=self.phys)
        self.cp, _ = CP.load_combo_proposer(combo_ckpt, self.dev)
        self.pool_size = pool_size
        self.pool = E.make_pool(pool_size, threads=threads)
        self.rng = np.random.default_rng(1337)
        self.stats = dict(
            windows_tried=0, wm_screened=0, sim_checked=0,
            wins_excise=0, wins_direct=0, wins_bridge=0, wins_approach=0,
            total_saved=0,
        )

    def _propose_and_screen(self, s0, act0, pact0, ast0, zone, pbtn, goal_xyz, seed_sub, cam_sub, H, n_combo=128, n_mut=96, k_bptt=8):
        """Stage A + B: ComboProposer + seed mutations -> HyperMarioWM fast plain screen -> QD select -> Hybrid BPTT."""
        P = n_combo + n_mut
        dev = self.dev
        goal_t = torch.tensor(goal_xyz, dtype=torch.float32, device=dev)
        dp = goal_t - s0[0, :3]
        goal_yaw = float(math.atan2(dp[0].item(), dp[2].item()))

        s0_c = s0.expand(n_combo, -1)
        act0_c = act0.expand(n_combo)
        zone_c = zone.expand(n_combo)
        pbtn_c = pbtn.expand(n_combo, -1)
        goal_c = goal_t[None, :].expand(n_combo, -1)
        mode_np = self.rng.choice([0, 4, 2, 3, 1], size=n_combo, p=[0.40, 0.25, 0.15, 0.10, 0.10])
        mode_c = torch.tensor(mode_np, dtype=torch.long, device=dev)

        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            g0_c = self.geo.query_with_probes(s0_c[:, :3], s0_c[:, 11], s0_c[:, 12], zone_c)
            th_parts, mg_parts, btn_parts = [], [], []
            rem = H
            while rem > 0:
                hc = min(self.cp.H, rem)
                tc, mc, bc, _ = self.cp.sample(
                    self.wm, s0_c, act0_c, g0_c, goal_c, mode_c, pbtn_c,
                    H=hc, temp_btn=1.05, temp_dir=0.9, jitter_std=0.12,
                )
                th_parts.append(tc.float())
                mg_parts.append(mc.float())
                btn_parts.append(bc.float())
                rem -= hc
            th_c = torch.cat(th_parts, dim=1)
            mg_c = torch.cat(mg_parts, dim=1)
            btn_c = torch.cat(btn_parts, dim=1)

        th_m, mg_m, btn_m = make_seed_mutations(seed_sub, cam_sub, goal_yaw, H, n_mut, self.rng)
        th_all = torch.cat([th_c, torch.tensor(th_m, device=dev)], dim=0)
        mg_all = torch.cat([mg_c, torch.tensor(mg_m, device=dev)], dim=0)
        btn_all = torch.cat([btn_c, torch.tensor(btn_m, device=dev)], dim=0)

        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            outs = self.wm.rollout_actions(
                self.geo, s0.expand(P, -1), act0.expand(P), pact0.expand(P), ast0.expand(P),
                zone.expand(P), pbtn.expand(P, -1), th_all, mg_all, btn_all, use_hybrid=False,
            )
            pos_seq = torch.stack([o[0][:, :3].float() for o in outs], dim=1)
            ev_seq = torch.stack([o[3].float() for o in outs], dim=1)
            dists = (pos_seq - goal_t[None, None, :]).norm(dim=-1)
            pdie = torch.sigmoid(ev_seq[:, :, 0]).max(dim=1).values
            time_pen = torch.arange(H, device=dev, dtype=torch.float32)[None, :] * 3.5
            score = (dists + time_pen).min(dim=1).values + 900.0 * pdie
            _, best_t = dists.min(dim=1)
        self.stats["wm_screened"] += P

        order = torch.argsort(score).cpu().numpy()
        btn_sig = (btn_all.sum(dim=1) > 0.5).cpu().numpy()
        picked = []
        bucket_cnt = {}
        for idx in order:
            key = (int(idx >= n_combo), tuple(btn_sig[idx].tolist()), int(best_t[idx].item() // 12))
            if bucket_cnt.get(key, 0) < 2 or len(picked) < 4:
                picked.append(int(idx))
                bucket_cnt[key] = bucket_cnt.get(key, 0) + 1
            if len(picked) >= min(self.pool_size, 24):
                break

        bp_idx = picked[:k_bptt]
        th_bp, mg_bp, _ = bptt_polish(
            self.wm, self.geo,
            s0.expand(len(bp_idx), -1), act0.expand(len(bp_idx)), pact0.expand(len(bp_idx)),
            ast0.expand(len(bp_idx)), zone.expand(len(bp_idx)), pbtn.expand(len(bp_idx), -1),
            th_all[bp_idx], mg_all[bp_idx], btn_all[bp_idx],
            goal_t[None, :].expand(len(bp_idx), -1),
            iters=12, lr=0.07, use_hybrid=True,
        )
        raw_keep = picked[: self.pool_size - len(bp_idx)]
        th_fin = torch.cat([th_bp, th_all[raw_keep]], dim=0).cpu().numpy()
        mg_fin = torch.cat([mg_bp, mg_all[raw_keep]], dim=0).cpu().numpy()
        btn_fin = torch.cat([btn_all[bp_idx], btn_all[raw_keep]], dim=0).cpu().numpy()
        return th_fin, mg_fin, btn_fin

    def _track_bridge(self, start_h, I_start, F_start, pbtn_start, ref_pads_sub, I_ref_sub, F_ref_sub, B_frames: int = 24):
        """Dense Soft-Funnel Track Bridge (Closed-loop PD + Hybrid BPTT)."""
        dev = self.dev
        B_ref = min(len(ref_pads_sub), len(I_ref_sub), len(F_ref_sub))
        idx_r = np.linspace(0, B_ref - 1, B_frames).round().astype(np.int64)
        ref_pos_np = np.stack([F_ref_sub[idx_r, CF_PX], F_ref_sub[idx_r, CF_PY], F_ref_sub[idx_r, CF_PZ]], -1).astype(np.float32)
        tgt_pos = ref_pos_np[-1]
        tgt_vel = np.array([F_ref_sub[B_ref - 1, CF_VX], F_ref_sub[B_ref - 1, CF_VY], F_ref_sub[B_ref - 1, CF_VZ]], dtype=np.float32)
        tgt_yaw = float(I_ref_sub[B_ref - 1, CI_YAW]) * HWM.ANG2RAD

        pads_pd, errs_pd = closed_loop_pursuit_bridges(
            self.pool, start_h, I_start, F_start,
            ref_pads_sub[idx_r], I_ref_sub[idx_r], F_ref_sub[idx_r], B_frames, n_arms=12,
        )

        s0, act0, pact0, ast0, zone = HWM.state_from_pool_rows(I_start[None], F_start[None], self.vocab_lut, dev)
        pbtn = torch.tensor(pbtn_start[None], dtype=torch.float32, device=dev)
        ref_cam = I_ref_sub[idx_r, CI_CAM].astype(np.float32) * HWM.ANG2RAD
        th_r, mg_r, btn_r = HWM.pads_to_world_actions_np(ref_pads_sub[idx_r], ref_cam)

        K_bp = 8
        th_seed = np.tile(th_r[None], (K_bp, 1))
        mg_seed = np.tile(mg_r[None], (K_bp, 1))
        btn_seed = np.tile(btn_r[None], (K_bp, 1, 1))
        for si in range(1, K_bp):
            th_seed[si] += self.rng.normal(0, 0.10 * si, size=B_frames).astype(np.float32)
        btn_seed[2] = np.roll(btn_r, -1, axis=0)
        btn_seed[3] = np.roll(btn_r, 1, axis=0)

        th_bp, mg_bp, _ = bptt_track_dense(
            self.wm, self.geo,
            s0.expand(K_bp, -1), act0.expand(K_bp), pact0.expand(K_bp), ast0.expand(K_bp),
            zone.expand(K_bp), pbtn.expand(K_bp, -1),
            torch.tensor(th_seed, device=dev), torch.tensor(mg_seed, device=dev), torch.tensor(btn_seed, device=dev),
            torch.tensor(ref_pos_np, dtype=torch.float32, device=dev),
            torch.tensor(tgt_vel, dtype=torch.float32, device=dev),
            torch.tensor(tgt_yaw, dtype=torch.float32, device=dev),
            iters=14, lr=0.09, use_hybrid=True,
        )
        cam0 = np.full(K_bp, float(I_start[CI_CAM]) * HWM.ANG2RAD, dtype=np.float32)
        pads_bp, _, Fb = rollout_world_closed_cam(
            self.pool, [start_h] * K_bp, cam0,
            th_bp.cpu().numpy(), mg_bp.cpu().numpy(), btn_seed, chunk=3,
        )
        end_pos = np.stack([Fb[:, -1, CF_PX], Fb[:, -1, CF_PY], Fb[:, -1, CF_PZ]], -1)
        end_vel = np.stack([Fb[:, -1, CF_VX], Fb[:, -1, CF_VY], Fb[:, -1, CF_VZ]], -1)
        errs_bp = np.linalg.norm(end_pos - tgt_pos[None], axis=-1) + 2.0 * np.linalg.norm(end_vel - tgt_vel[None], axis=-1)

        all_pads = np.concatenate([pads_pd, pads_bp], axis=0)
        all_errs = np.concatenate([errs_pd, errs_bp], axis=0)
        order = np.argsort(all_errs)
        return all_pads[order], all_errs[order]

    def _try_excise_pass(self, h_start, cur_seg, I_ref, F_ref, gspec, n_trials: int = 24):
        """Op 3: Parallel excision of dead/hesitation/turning frames & menu slack across the segment!
        Tests up to 24 excision proposals simultaneously across all CPU workers."""
        L = len(cur_seg)
        ctrl = (I_ref[:, CI_CTRL] == 1) & (I_ref[:, CI_PMODE] == 0)
        pos = np.stack([F_ref[:, CF_PX], F_ref[:, CF_PY], F_ref[:, CF_PZ]], -1)
        spd = np.linalg.norm(np.diff(pos, axis=0, prepend=pos[:1]), axis=-1)

        # Find slow/idle runs (both controllable slow spans AND non-controllable menu/transition spans!)
        slow_pts = np.nonzero(spd < 18.0)[0]
        if len(slow_pts) < 8:
            slow_pts = np.arange(0, max(1, L - 20))

        cands = []
        # Test a mix of drop sizes (2..40f) at high-slack / menu / late-segment spots!
        drops = [3, 5, 8, 12, 18, 26, 36, 50]
        for ti in range(n_trials):
            d = drops[ti % len(drops)]
            if ti < 6:
                # Try trimming right near end / menu / cutscene slack!
                cut = int(self.rng.integers(max(0, L - 240), max(1, L - d - 2)))
            else:
                cut = int(slow_pts[int(self.rng.integers(0, len(slow_pts)))])
                cut = min(cut, max(0, L - d - 2))
            if cut + d >= L or d >= L - 4:
                continue
            cand = np.concatenate([cur_seg[:cut], cur_seg[cut + d:]])
            cands.append((cand, cut, d))

        if not cands:
            return None, 0, ""

        # Pad all candidates to equal length with A-mash cushion and run ALL in parallel in ONE wm_rollout call!
        max_l = max(len(c[0]) for c in cands) + 32
        cush = a_mash_cushion(max_l)
        batch_p = np.zeros((len(cands), max_l), dtype=np.uint32)
        for i, (cp, _, _) in enumerate(cands):
            batch_p[i, :len(cp)] = cp
            batch_p[i, len(cp):] = cush[:max_l - len(cp)]

        ids = list(range(len(cands)))
        self.pool.load(ids, [h_start] * len(cands))
        I_out, _, _ = self.pool.wm_rollout(ids, batch_p)
        self.stats["sim_checked"] += len(cands)

        best_len = L
        best_pads = None
        best_info = ""
        for i, (cp, cut, d) in enumerate(cands):
            t_done = find_goal_frame(I_out[i], gspec)
            if 0 < t_done < best_len:
                best_len = t_done
                best_pads = batch_p[i, :t_done].copy()
                best_info = f"excise(cut={cut},drop={d})"
        if best_pads is not None:
            return best_pads, L - best_len, best_info
        return None, 0, ""

    def optimize_segment(
        self, full_pads: np.ndarray, seg: dict,
        rounds: int = 8, max_secs: float = 25.0,
    ):
        """Optimize one segment [seg['start'], seg['end']] cleanly with exact goal detection."""
        t0 = time.time()
        s0_idx, e0_idx = seg["start"], seg["end"]
        # Include +1 frame past seg['end'] so gspec captures the exact destination level/area/act!
        next_idx = min(len(full_pads), e0_idx + 1)
        cur_seg = full_pads[s0_idx:next_idx].copy()
        orig_len = len(cur_seg)

        h_start = self.pool.replay(0, full_pads[:s0_idx])
        self.pool.load([0], [h_start])
        I_ref, F_ref, _ = self.pool.wm_rollout([0], cur_seg[None].astype(np.uint32))
        I_ref, F_ref = I_ref[0], F_ref[0]
        gspec = make_goal_spec(I_ref[-1], is_hub=(seg["kind"] == "hub"))
        # Tighten baseline to exact earliest frame already reaching gspec!
        t0_exact = find_goal_frame(I_ref, gspec)
        if 0 < t0_exact < len(cur_seg):
            cur_seg = cur_seg[:t0_exact]
            I_ref, F_ref = I_ref[:t0_exact], F_ref[:t0_exact]

        saved_total = orig_len - len(cur_seg)
        wins = []
        if saved_total > 0:
            wins.append(dict(round=-1, saved=saved_total, how="exact_trim", seg_len=len(cur_seg)))

        # Phase A: 2 fast parallel excision sweeps (catches slow turns, pauses, menu slack immediately!)
        for ex_rd in range(2):
            if time.time() - t0 > max_secs * 0.35:
                break
            new_p, sv, how = self._try_excise_pass(h_start, cur_seg, I_ref, F_ref, gspec, n_trials=min(24, self.pool_size))
            if new_p is not None and sv > 0:
                self.pool.load([0], [h_start])
                I_new, F_new, _ = self.pool.wm_rollout([0], new_p[None].astype(np.uint32))
                if find_goal_frame(I_new[0], gspec) == len(new_p):
                    cur_seg, I_ref, F_ref = new_p, I_new[0], F_new[0]
                    saved_total += sv
                    self.stats["wins_excise"] += 1
                    self.stats["total_saved"] += sv
                    wins.append(dict(round=ex_rd, saved=sv, how=how, seg_len=len(cur_seg)))
                    print(
                        f"  [WarpWeave seg {seg['id']:3d} {seg['name']:9s}->{seg['end_name']:9s}] "
                        f"-{sv:3d}f ({how}) | {orig_len}->{len(cur_seg)} (tot -{saved_total}f)",
                        flush=True,
                    )

        # Phase B: ComboProposer + HyperMarioWM + Hybrid BPTT Windowed LNS & End-Approach Shortcuts!
        for rd in range(rounds):
            if time.time() - t0 > max_secs:
                break
            L = len(cur_seg)
            ctrl = (I_ref[:, CI_CTRL] == 1) & (I_ref[:, CI_PMODE] == 0)
            pos = np.stack([F_ref[:, CF_PX], F_ref[:, CF_PY], F_ref[:, CF_PZ]], -1)
            spd = np.linalg.norm(np.diff(pos, axis=0, prepend=pos[:1]), axis=-1)

            # Find contiguous controllable spans
            spans = []
            i = 0
            while i < L - 20:
                if not ctrl[i]:
                    i += 1
                    continue
                j = i
                lv0, ar0 = I_ref[i, CI_LEVEL], I_ref[i, CI_AREA]
                while j < L and ctrl[j] and I_ref[j, CI_LEVEL] == lv0 and I_ref[j, CI_AREA] == ar0:
                    j += 1
                if j - i >= 36:
                    spans.append((i, j))
                i = j
            if not spans:
                break

            # Alternate between End-Approach Direct Shortcut (zero tail!) and Interior High-Slack Windows!
            end_mode = (rd % 2 == 0)
            if end_mode:
                si, sj = spans[-1]  # last controllable span right before star/painting/warp!
                W = min(sj - si, int(self.rng.integers(48, 128)))
                ta = sj - W
                tb = sj
            else:
                # Pick a high-slack window biased toward the back half (shorter tail = higher stitch rate!)
                cands = []
                for si, sj in spans:
                    sp_l = sj - si
                    W = min(sp_l, int(self.rng.integers(48, 120)))
                    for _ in range(min(3, max(1, sp_l // 50))):
                        ta_c = int(self.rng.integers(si, sj - W + 1))
                        tb_c = ta_c + W
                        disp = float(np.linalg.norm(pos[tb_c - 1] - pos[ta_c]))
                        tail_pen = (L - tb_c) * 0.015
                        sc = float((spd[ta_c:tb_c] < 26.0).sum()) + max(0.0, W - disp / 38.0) - tail_pen
                        cands.append((sc, ta_c, tb_c))
                if not cands:
                    break
                cands.sort(key=lambda x: -x[0])
                _, ta, tb = cands[int(self.rng.integers(0, min(3, len(cands))))]
                W = tb - ta

            H = max(24, W - 3)
            self.stats["windows_tried"] += 1

            self.pool.load([0], [h_start])
            if ta > 0:
                self.pool.wm_rollout([0], cur_seg[None, :ta].astype(np.uint32))
            h_ta = self.pool.save([0])[0]

            I_ta = I_ref[ta - 1] if ta > 0 else I_ref[0]
            F_ta = F_ref[ta - 1] if ta > 0 else F_ref[0]
            p_prev = int(cur_seg[ta - 1]) if ta > 0 else (int(full_pads[s0_idx - 1]) if s0_idx > 0 else 0)
            pbtn_np = np.array([
                float((p_prev >> 16) & E.A_BTN != 0),
                float((p_prev >> 16) & E.B_BTN != 0),
                float((p_prev >> 16) & E.Z_BTN != 0),
            ], dtype=np.float32)

            s0_t, act0_t, pact0_t, ast0_t, zone_t = HWM.state_from_pool_rows(I_ta[None], F_ta[None], self.vocab_lut, self.dev)
            pbtn_t = torch.tensor(pbtn_np[None], dtype=torch.float32, device=self.dev)
            goal_xyz = pos[tb - 1]
            cam_sub = I_ref[ta:tb, CI_CAM].astype(np.float32) * HWM.ANG2RAD

            th_c, mg_c, btn_c = self._propose_and_screen(
                s0_t, act0_t, pact0_t, ast0_t, zone_t, pbtn_t,
                goal_xyz, cur_seg[ta:tb], cam_sub, H=H,
            )

            K_sim = len(th_c)
            cam0_arr = np.full(K_sim, float(I_ta[CI_CAM]) * HWM.ANG2RAD, dtype=np.float32)
            pads_exec, Is, Fs = rollout_world_closed_cam(
                self.pool, [h_ta] * K_sim, cam0_arr, th_c, mg_c, btn_c, chunk=6,
            )
            self.stats["sim_checked"] += K_sim

            # Check if ANY candidate directly hit the goal (star / painting / warp) inside H!
            best_new_seg = None
            best_saved = 0
            best_how = ""

            for k in range(K_sim):
                td = find_goal_frame(Is[k], gspec)
                if td > 0 and (ta + td) < L:
                    cand = np.concatenate([cur_seg[:ta], pads_exec[k, :td]])
                    sv = L - len(cand)
                    if sv > best_saved:
                        best_saved, best_new_seg, best_how = sv, cand, "wm_approach_hit"

            # Check closest approaches to goal_xyz -> batch-verify direct suffix + cutscene cushion!
            sim_pos = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)
            d_goal = np.linalg.norm(sim_pos - goal_xyz[None, None, :], axis=-1)
            c_list = []
            for k in range(K_sim):
                t_best = int(np.argmin(d_goal[k]))
                d_best = float(d_goal[k, t_best])
                if d_best < 180.0 and (t_best + 1) <= W - 2:
                    c_list.append((d_best - 5.0 * (W - (t_best + 1)), k, t_best + 1, d_best))
            c_list.sort(key=lambda x: x[0])

            # Tier 1: Batch-verify top 12 direct suffix splices (with +32 A-mash cushion!) in ONE parallel call!
            top_d = c_list[:min(12, self.pool_size)]
            if top_d:
                suf = cur_seg[tb:]
                max_t = max(thit + len(suf) for _, _, thit, _ in top_d) + 32
                cush = a_mash_cushion(max_t)
                btails = np.zeros((len(top_d), max_t), dtype=np.uint32)
                for bi, (_, ki, thit, _) in enumerate(top_d):
                    seg_t = np.concatenate([pads_exec[ki, :thit], suf])
                    btails[bi, :len(seg_t)] = seg_t
                    btails[bi, len(seg_t):] = cush[:max_t - len(seg_t)]
                ids = list(range(len(top_d)))
                self.pool.load(ids, [h_ta] * len(top_d))
                I_d, _, _ = self.pool.wm_rollout(ids, btails)
                for bi, (_, ki, thit, dhit) in enumerate(top_d):
                    td = find_goal_frame(I_d[bi], gspec)
                    if td > 0 and (ta + td) < L:
                        cand = np.concatenate([cur_seg[:ta], btails[bi, :td]])
                        sv = L - len(cand)
                        if sv > best_saved:
                            best_saved, best_new_seg = sv, cand
                            best_how = f"wm_direct(d={dhit:.0f}u)"

            # Tier 2: Soft-Funnel Dense Track Bridge on top 3 close hits if direct didn't already win big!
            if best_saved < 6 and c_list:
                for _, ki, thit, dhit in c_list[:3]:
                    B_br = min(28, max(16, L - tb - 6))
                    if (W - thit) < 6 or tb + B_br >= L or dhit > 140.0:
                        continue
                    self.pool.load([0], [h_ta])
                    self.pool.wm_rollout([0], pads_exec[ki:ki + 1, :thit].astype(np.uint32))
                    h_hit = self.pool.save([0])[0]
                    pb_h = np.array([
                        float((int(pads_exec[ki, thit - 1]) >> 16) & E.A_BTN != 0),
                        float((int(pads_exec[ki, thit - 1]) >> 16) & E.B_BTN != 0),
                        float((int(pads_exec[ki, thit - 1]) >> 16) & E.Z_BTN != 0),
                    ], dtype=np.float32)
                    br_len = max(12, B_br - 4)
                    br_pads_all, br_errs = self._track_bridge(
                        h_hit, Is[ki, thit - 1], Fs[ki, thit - 1], pb_h,
                        cur_seg[tb:tb + B_br], I_ref[tb:tb + B_br], F_ref[tb:tb + B_br], B_frames=br_len,
                    )
                    n_chk = min(10, len(br_pads_all))
                    suf_rem = cur_seg[tb + B_br:]
                    max_t = br_len + len(suf_rem) + 32
                    cush = a_mash_cushion(max_t)
                    btails = np.zeros((n_chk, max_t), dtype=np.uint32)
                    for b in range(n_chk):
                        seg_t = np.concatenate([br_pads_all[b], suf_rem])
                        btails[b, :len(seg_t)] = seg_t
                        btails[b, len(seg_t):] = cush[:max_t - len(seg_t)]
                    self.pool.load(list(range(n_chk)), [h_hit] * n_chk)
                    I_chk, _, _ = self.pool.wm_rollout(list(range(n_chk)), btails)
                    for b in range(n_chk):
                        td = find_goal_frame(I_chk[b], gspec)
                        if td > 0 and (ta + thit + td) < L:
                            cand = np.concatenate([cur_seg[:ta], pads_exec[ki, :thit], btails[b, :td]])
                            sv = L - len(cand)
                            if sv > best_saved:
                                best_saved, best_new_seg = sv, cand
                                best_how = f"wm_bridge(d={dhit:.0f}u,br={br_errs[b]:.0f}u)"
                    self.pool.free([h_hit])
                    if best_saved > 0:
                        break

            self.pool.free([h_ta])

            if best_new_seg is not None and best_saved > 0:
                self.pool.load([0], [h_start])
                I_new, F_new, _ = self.pool.wm_rollout([0], best_new_seg[None].astype(np.uint32))
                if find_goal_frame(I_new[0], gspec) == len(best_new_seg):
                    cur_seg, I_ref, F_ref = best_new_seg, I_new[0], F_new[0]
                    saved_total += best_saved
                    self.stats["total_saved"] += best_saved
                    if "approach" in best_how:
                        self.stats["wins_approach"] += 1
                    elif "bridge" in best_how:
                        self.stats["wins_bridge"] += 1
                    else:
                        self.stats["wins_direct"] += 1
                    wins.append(dict(round=rd, ta=ta, tb=tb, saved=best_saved, how=best_how, seg_len=len(cur_seg)))
                    print(
                        f"  [WarpWeave seg {seg['id']:3d} {seg['name']:9s}->{seg['end_name']:9s}] "
                        f"rd {rd}: -{best_saved:3d}f ({best_how}) | {orig_len}->{len(cur_seg)} (tot -{saved_total}f)",
                        flush=True,
                    )

        self.pool.free([h_start])
        # Return cur_seg trimmed back by 1 frame (matching [start, end) exclusive slice!)
        # Wait: keep full [s0, e0+1) replacement length cleanly in report!
        rep = dict(
            seg_id=seg["id"], name=f"{seg['name']}->{seg['end_name']}", kind=seg["kind"],
            orig_len=orig_len, new_len=len(cur_seg), saved=saved_total,
            wins=wins, secs=round(time.time() - t0, 1),
        )
        return cur_seg, orig_len, saved_total, rep


def splice_and_verify_full_movie(
    orig_pads: np.ndarray, segments: list, improved_segs: dict,
    out_m64: str, pool,
):
    """Assemble improved segments into a complete power-on 120-star movie with exact verification.
    Uses exact non-overlapping [start+1 : end+1] boundaries, caches the unmodified prefix savestate
    for 10x faster late-game verification, and checks 120 stars + Grand Star/Credits ending!"""
    min_sid = min(improved_segs.keys()) if improved_segs else len(segments)
    first_seg = next((s for s in segments if s["id"] == min_sid), None)
    prefix_cut = min(len(orig_pads), first_seg["start"] + 1) if first_seg is not None else 0
    pool.reset([0])
    if prefix_cut > 0:
        pool.wm_rollout([0], orig_pads[None, :prefix_cut].astype(np.uint32))
    h_prefix = pool.save([0])[0]

    def verify_active(active_ids: set):
        """Rollout from prefix_cut to end; returns (full_pads, ok, fail_seg_id, aligned_list)."""
        pieces = [orig_pads[:prefix_cut]] if prefix_cut > 0 else []
        aligned = []
        pos = prefix_cut
        pool.load([0], [h_prefix])

        for seg in segments:
            s0 = min(len(orig_pads), seg["start"] + 1)
            e1 = min(len(orig_pads), seg["end"] + 1)
            if e1 <= prefix_cut:
                continue
            if s0 < pos:
                s0 = pos
            if s0 > pos:
                gap = orig_pads[pos:s0]
                pool.wm_rollout([0], gap[None].astype(np.uint32))
                pieces.append(gap)
                pos = s0
            if e1 <= s0:
                continue

            orig_chunk = orig_pads[s0:e1]
            cand_chunk = improved_segs[seg["id"]] if seg["id"] in active_ids else orig_chunk

            h_before = pool.save([0])[0]
            I_c, _, _ = pool.wm_rollout([0], cand_chunk[None].astype(np.uint32))
            ok_c = (
                int(I_c[0, -1, CI_STARS]) >= seg["stars_end"]
                and int(I_c[0, -1, CI_KEYS]) >= seg["keys_end"]
            )
            # For the final segment (BitS->B3->Ending), also verify Grand Star / Ending cutscene reached!
            if seg["id"] == segments[-1]["id"]:
                ok_c = ok_c and (int(I_c[0, -1, CI_LEVEL]) == 16 and int(I_c[0, -1, CI_ACTION]) == 0x1918)
            if ok_c:
                pieces.append(cand_chunk)
                pool.free([h_before])
                pos = e1
                continue

            # Fast parallel Soft-Funnel phase alignment fallback across all pool threads!
            fixed = False
            if len(orig_chunk) <= 15000:
                wfs = list(range(1, 25))
                n_par = min(len(wfs), 14)
                for chunk_start in range(0, len(wfs), n_par):
                    batch_wfs = wfs[chunk_start:chunk_start + n_par]
                    max_l = len(orig_chunk) + max(batch_wfs)
                    bt = np.zeros((len(batch_wfs), max_l), dtype=np.uint32)
                    for bi, wf in enumerate(batch_wfs):
                        bt[bi, wf:wf + len(orig_chunk)] = orig_chunk
                    ids_b = list(range(len(batch_wfs)))
                    pool.load(ids_b, [h_before] * len(batch_wfs))
                    I_w, _, _ = pool.wm_rollout(ids_b, bt)
                    for bi, wf in enumerate(batch_wfs):
                        end_i = wf + len(orig_chunk) - 1
                        ok_w = int(I_w[bi, end_i, CI_STARS]) >= seg["stars_end"] and int(I_w[bi, end_i, CI_KEYS]) >= seg["keys_end"]
                        if seg["id"] == segments[-1]["id"]:
                            ok_w = ok_w and (int(I_w[bi, end_i, CI_LEVEL]) == 16 and int(I_w[bi, end_i, CI_ACTION]) == 0x1918)
                        if ok_w:
                            pad_w = bt[bi, :wf + len(orig_chunk)].copy()
                            # Re-advance slot 0 to exact end state of pad_w!
                            pool.load([0], [h_before])
                            pool.wm_rollout([0], pad_w[None].astype(np.uint32))
                            pieces.append(pad_w)
                            aligned.append((seg["id"], seg["name"], f"phase_align(+{wf}f)"))
                            fixed = True
                            break
                    if fixed:
                        break
            pool.free([h_before])
            if not fixed:
                return None, False, seg["id"], aligned
            pos = e1

        if pos < len(orig_pads):
            tail = orig_pads[pos:]
            Itail, _, _ = pool.wm_rollout([0], tail[None].astype(np.uint32))
            # Verify final Credits Cake screen (action 0x131a) & 120 stars!
            if int(Itail[0, -1, CI_STARS]) < 120 or not (Itail[0, :, CI_ACTION] == 0x131a).any():
                return None, False, 9999, aligned
            pieces.append(tail)
        return np.concatenate(pieces), True, -1, aligned

    # Try ALL improved segments together first!
    active = set(improved_segs.keys())
    reverted = []
    full_new, ok, fail_id, aligned = verify_active(active)

    # If a downstream segment desynced, greedy-commit from LATEST segment backward
    # so one global-timer-shifting segment NEVER causes innocent segments to be dropped!
    if not ok:
        print(f"  [splice] batch desync at seg {fail_id}; running greedy reverse-order commit over {len(active)} improved segs...", flush=True)
        committed = set()
        best_len_so_far = len(orig_pads)
        for sid in sorted(improved_segs.keys(), reverse=True):
            trial = committed | {sid}
            fn_t, ok_t, fail_t, al_t = verify_active(trial)
            if ok_t and fn_t is not None and len(fn_t) < best_len_so_far:
                committed = trial
                full_new, ok, aligned = fn_t, True, al_t
                best_len_so_far = len(fn_t)
                print(f"    [splice] COMMIT seg {sid} -> movie len {len(fn_t)} (net -{len(orig_pads)-len(fn_t)}f)", flush=True)
            else:
                reverted.append((sid, f"desync_at_seg_{fail_t}" if not ok_t else "no_net_gain"))
        active = committed

    pool.free([h_prefix])
    if not ok or full_new is None:
        print("  [splice] verification failed even after rollback!", flush=True)
        return None, [], reverted

    accepted = []
    for seg in segments:
        if seg["id"] in active:
            s0 = min(len(orig_pads), seg["start"] + 1)
            e1 = min(len(orig_pads), seg["end"] + 1)
            accepted.append((seg["id"], seg["name"], (e1 - s0) - len(improved_segs[seg["id"]])))

    E.write_movie(out_m64, full_new)
    print(
        f"[WarpWeave splice] WROTE {out_m64}: {len(orig_pads)} -> {len(full_new)} frames "
        f"(net saved {len(orig_pads) - len(full_new)}f), accepted={len(accepted)} segs, "
        f"aligned={len(aligned)}, reverted={len(reverted)}",
        flush=True,
    )
    return full_new, accepted, reverted + aligned


def main():
    ap = argparse.ArgumentParser(description="WarpWeave v2: Indefinite Speedup & Soft-Funnel Stitching Engine")
    ap.add_argument("--movie", default=os.path.join(E.V2, "logs/campaign/t1/final.m64"))
    ap.add_argument("--segments", default=os.path.join(E.RUNS_DIR, "t1_segments.json"))
    ap.add_argument("--wm", default=os.path.join(E.CKPT_DIR, "hyper_wm.pt"))
    ap.add_argument("--combo", default=os.path.join(E.CKPT_DIR, "combo_proposer.pt"))
    ap.add_argument("--out", default=os.path.join(E.RUNS_DIR, "warpweave_120star.m64"))
    ap.add_argument("--top-segs", type=int, default=20)
    ap.add_argument("--max-seg-len", type=int, default=5500, help="Focus on fast-iterable segments <= this length")
    ap.add_argument("--rounds", type=int, default=8)
    ap.add_argument("--seg-secs", type=float, default=20.0)
    ap.add_argument("--passes", type=int, default=1, help="0 = indefinite")
    ap.add_argument("--threads", type=int, default=14)
    ap.add_argument("--seg-ids", default="")
    args = ap.parse_args()

    meta = json.load(open(args.segments))
    segments = meta["segments"]
    orig_pads = E.read_movie(args.movie)
    ww = WarpWeave(args.wm, args.combo, threads=args.threads)

    improved_segs = {}
    reports = []
    mlf_ctx = mlf.start_run("taswm-warpweave", f"warpweave_v2_top{args.top_segs}_r{args.rounds}", vars(args))
    mlf_ctx.__enter__()

    pass_idx = 0
    while args.passes == 0 or pass_idx < args.passes:
        pass_idx += 1
        if args.seg_ids:
            wanted = [int(x) for x in args.seg_ids.split(",") if x.strip()]
            targets = [s for s in segments if s["id"] in wanted]
        else:
            # Prefer high-slack segments that are fast to iterate (<= max_seg_len) and early-to-mid game first!
            pool_s = [s for s in segments if s["len"] <= args.max_seg_len and s["ctrl_frames"] >= 100]
            # Rank by slack / sqrt(start + 20000) so we hit fat segments with fast prefix replays first!
            targets = sorted(pool_s, key=lambda s: -(s["slack_est"] / math.sqrt(s["start"] + 25000.0)))[:args.top_segs]

        print(f"\n=== WarpWeave v2 Pass {pass_idx}: targeting {len(targets)} segments ===", flush=True)
        for seg in targets:
            new_seg, orig_l, saved, rep = ww.optimize_segment(orig_pads, seg, rounds=args.rounds, max_secs=args.seg_secs)
            reports.append(rep)
            print(
                f"[seg {seg['id']:3d} {seg['name']:9s}->{seg['end_name']:9s}] "
                f"len {orig_l}->{len(new_seg)} saved={saved}f ({rep['secs']}s)",
                flush=True,
            )
            if saved > 0:
                improved_segs[seg["id"]] = new_seg
                seg_dir = os.path.join(E.RUNS_DIR, "improved_segs")
                os.makedirs(seg_dir, exist_ok=True)
                E.write_movie(os.path.join(seg_dir, f"seg_{seg['id']:04d}_{seg['name']}_m{saved}f.m64"), new_seg)
            mlf.log_metrics(dict(ww.stats, seg_saved=saved, n_improved_segs=len(improved_segs)), step=len(reports))

        rep_path = os.path.join(E.RUNS_DIR, "warpweave_report.json")
        json.dump(dict(stats=ww.stats, reports=reports), open(rep_path, "w"), indent=2)
        mlf.log_artifact(rep_path)
        print(f"[WarpWeave Pass {pass_idx}] Stats: {ww.stats}", flush=True)

        if improved_segs:
            full_new, acc, rev = splice_and_verify_full_movie(orig_pads, segments, improved_segs, args.out, ww.pool)
            if full_new is not None and len(full_new) < len(orig_pads):
                mlf.log_metrics(dict(
                    full_movie_orig_frames=len(orig_pads),
                    full_movie_new_frames=len(full_new),
                    full_movie_saved_frames=len(orig_pads) - len(full_new),
                    full_movie_accepted_segs=len(acc),
                    full_movie_reverted_segs=len(rev),
                ), step=pass_idx)
    mlf_ctx.__exit__(None, None, None)


if __name__ == "__main__":
    main()
