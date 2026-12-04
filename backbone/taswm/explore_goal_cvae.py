"""ExploreGoalCVAE: Sparse Single-Distant-Goal Exploratory Action-Chunk CVAE (ZERO intermediate waypoints!).

Why this exists alongside WRChunkCVAE:
- `WRChunkCVAE` excels at **tracking & tightening** along curved trajectories (`+4,+10,+18,+32f` waypoints),
  but because dense waypoints already steer around walls for it, it rarely learns to detour around walls on its own.
- `ExploreGoalCVAE` is conditioned ONLY on:
    1. Mario's state `s_t(36)`, `act/pact/ast`, `prev_btn(3)`
    2. **2-Ring 8-Direction Terrain Radar** (`r = 220u, 460u` at `y + 220u`) + **Goal-Line Wall Lookahead** (`p + 180u * u_goal`)
       giving explicit visibility of walls blocking the straight path, ramps/ledges up to +300u, and open corridors left/right!
    3. **ONE single distant 3D goal `pos[t + Delta]`** where `Delta ~ Uniform[48, 240]` frames ahead (1.6s - 8.0s away) —
       **ZERO intermediate waypoints and NO `Delta` input!**
    4. Latent route variable `z in R^16` so different `z` samples naturally encode genuinely distinct alternate routes
       (left vs right around a wall, climb ramp vs wall-kick vs jump) rather than micro-jitter!

Strictly holds out `full-70star-U.m64` (trains on `2012/2026/rikku` + autonomous `obrrt2` `t1` & `fast120_v3` legs,
3x upweighting active wall-detour / switchback chunks where immediate movement deviates >30 deg from straight-line goal!).
"""
import argparse
import glob
import math
import os
import time
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as Fn

import env as E
import geo_phys as GP
import hyper_wm as HWM
import mlf
import wr_policy as WRP
from wr_chunk_cvae import H_CHUNK, N_BTN, N_DIR, N_MAG, MAG_VALS, Z_DIM, ResBlock
from warpweave import (
    CI_ACTION, CI_AREA, CI_CAM, CI_CTRL, CI_LEVEL, CI_PMODE, CI_YAW,
    CF_PX, CF_PY, CF_PZ, CF_FWD,
)

RADAR_ANGLES = (0.0, 0.25 * math.pi, -0.25 * math.pi, 0.5 * math.pi, -0.5 * math.pi, 0.75 * math.pi, -0.75 * math.pi, math.pi)
RADAR_RADII = (220.0, 460.0)
N_RADAR = len(RADAR_ANGLES) * len(RADAR_RADII)  # 16 probes


def single_goal_features(pos: torch.Tensor, sin_y: torch.Tensor, cos_y: torch.Tensor, goal_xyz: torch.Tensor) -> torch.Tensor:
    """10-dim camera-invariant features for ONE single distant 3D goal (NO intermediate waypoints!)."""
    dp = goal_xyz - pos  # [B, 3]
    dx, dy, dz = dp[:, 0], dp[:, 1], dp[:, 2]
    dist = torch.sqrt(dx * dx + dy * dy + dz * dz + 1e-4)
    # SM64 yaw: forward = (sin_y, cos_y), right = (cos_y, -sin_y)
    fwd = dx * sin_y + dz * cos_y
    rgt = dx * cos_y - dz * sin_y
    ux = fwd / dist
    uy = dy / dist
    uz = rgt / dist
    return torch.stack([
        ux, uy, uz,
        torch.log1p(dist / 300.0) * 0.5,
        (fwd / 1200.0).clamp(-3.0, 3.0),
        (rgt / 1200.0).clamp(-3.0, 3.0),
        (dy / 600.0).clamp(-3.0, 3.0),
        (dy > 120.0).float(),
        (dy < -120.0).float(),
        (torch.hypot(dx, dz) < 350.0).float(),
    ], dim=-1)  # [B, 10]


@torch.no_grad()
def query_explore_radar(geo: GP.FastGeo, pos: torch.Tensor, sin_y: torch.Tensor, cos_y: torch.Tensor,
                        zone: torch.Tensor, goal_xyz: torch.Tensor) -> torch.Tensor:
    """Fast GPU obstacle & terrain radar around Mario + wall check along straight line to distant goal!
    Returns `[B, N_RADAR*3 + 8] = [B, 56]` normalized features in Mario's yaw frame."""
    B = pos.shape[0]
    dev = pos.device
    # 1) 16 elevated floor probes (8 angles x 2 radii at y + 220u -> sees ramps/ledges up to +298u AND cliffs/voids!)
    angs = torch.tensor(RADAR_ANGLES, dtype=torch.float32, device=dev)  # [8]
    ca, sa = torch.cos(angs), torch.sin(angs)
    # Direction relative to Mario's yaw: sin(yaw + a) = sin_y*ca + cos_y*sa, cos(yaw + a) = cos_y*ca - sin_y*sa
    dir_x = sin_y[:, None] * ca[None, :] + cos_y[:, None] * sa[None, :]  # [B, 8]
    dir_z = cos_y[:, None] * ca[None, :] - sin_y[:, None] * sa[None, :]  # [B, 8]
    pts_list = []
    for r in RADAR_RADII:
        px = pos[:, 0:1] + dir_x * r
        py = (pos[:, 1:2] + 220.0).expand(-1, len(RADAR_ANGLES))
        pz = pos[:, 2:3] + dir_z * r
        pts_list.append(torch.stack([px, py, pz], dim=-1))  # [B, 8, 3]
    pts = torch.cat(pts_list, dim=1).reshape(B * N_RADAR, 3)
    zk = zone[:, None].expand(B, N_RADAR).reshape(B * N_RADAR)
    pdy_elev, pn, phas = geo.query_floor(pts, zk)
    # Convert back to floor height relative to Mario's actual y: fh - y = (fh - (y+220)) + 220
    rel_h = torch.where(phas, (pdy_elev + 220.0) / 400.0, torch.full_like(pdy_elev, -3.0)).clamp(-3.0, 1.5)
    radar_f = torch.stack([
        rel_h.view(B, N_RADAR),
        pn[:, 1].view(B, N_RADAR),
        phas.float().view(B, N_RADAR),
    ], dim=-1).reshape(B, N_RADAR * 3)  # [B, 48]

    # 2) Direct goal-line wall lookahead at p + 180u * u_goal_xz (detects walls blocking straight path & their tangent!)
    dp = goal_xyz - pos
    xz_norm = torch.hypot(dp[:, 0], dp[:, 2]).clamp_min(1e-3)
    gx, gz = dp[:, 0] / xz_norm, dp[:, 2] / xz_norm
    p_ahead = torch.stack([pos[:, 0] + gx * 180.0, pos[:, 1] + 40.0, pos[:, 2] + gz * 180.0], dim=-1)
    ga = geo.query(p_ahead, zone)
    # Rotate ahead-wall normal into Mario's yaw frame!
    w0 = ga["walls"][:, 0]  # [dist/WALL_R, wnx, wnz]
    w1 = ga["walls"][:, 1]
    w0_fwd = w0[:, 1] * sin_y + w0[:, 2] * cos_y
    w0_rgt = w0[:, 1] * cos_y - w0[:, 2] * sin_y
    w1_fwd = w1[:, 1] * sin_y + w1[:, 2] * cos_y
    w1_rgt = w1[:, 1] * cos_y - w1[:, 2] * sin_y
    ahead_f = torch.stack([
        w0[:, 0], w0_fwd, w0_rgt, ga["wall_mask"][:, 0].float(),
        w1[:, 0], w1_fwd, w1_rgt, ga["wall_mask"][:, 1].float(),
    ], dim=-1)  # [B, 8]

    return torch.cat([radar_f, ahead_f], dim=-1)  # [B, 56]


class ExploreGoalCVAE(nn.Module):
    """Sparse Single-Distant-Goal CVAE (ZERO intermediate waypoints!) with 16-ray obstacle radar."""

    def __init__(self, n_actions: int, d: int = 384, layers: int = 4, H: int = H_CHUNK, z_dim: int = Z_DIM):
        super().__init__()
        self.n_actions = n_actions
        self.d = d
        self.layers = layers
        self.H = H
        self.z_dim = z_dim

        self.aemb = nn.Embedding(n_actions, 32)
        self.paemb = nn.Embedding(n_actions, 16)
        self.astemb = nn.Embedding(HWM.N_AST, 8)
        radar_dim = N_RADAR * 3 + 8  # 56
        goal_dim = 10
        ctx_in = (HWM.S_DIM - 3 + 6) + 32 + 16 + 8 + HWM.GEO_DIM + radar_dim + goal_dim + 3
        self.ctx_proj = nn.Linear(ctx_in, d)
        self.ctx_blocks = nn.ModuleList([ResBlock(d, drop=0.12) for _ in range(2)])
        self.ctx_ln = nn.LayerNorm(d)

        # CVAE Posterior Encoder q(z | ctx, a_{0:H}) — training only!
        self.enc_btn = nn.Embedding(N_BTN, 16)
        self.enc_dir = nn.Embedding(N_DIR, 16)
        self.enc_mag = nn.Embedding(N_MAG, 8)
        self.enc_conv = nn.Sequential(
            nn.Conv1d(40, 128, kernel_size=3, padding=1),
            nn.SiLU(),
            nn.Conv1d(128, 128, kernel_size=3, stride=2, padding=1),
            nn.SiLU(),
            nn.AdaptiveAvgPool1d(2),
            nn.Flatten(),
        )
        self.enc_head = nn.Sequential(
            nn.Linear(d + 256, d),
            nn.SiLU(),
            nn.Linear(d, z_dim * 2),
        )

        # Conditional Prior p(z | ctx) -> multi-modal detour distribution!
        self.prior_head = nn.Sequential(
            nn.Linear(d, d // 2),
            nn.SiLU(),
            nn.Linear(d // 2, z_dim * 2),
        )

        # Parallel H=16 Chunk Decoder p(a_{0:H} | ctx, z)
        self.z_proj = nn.Linear(z_dim, d)
        self.dec_blocks = nn.ModuleList([ResBlock(d, drop=0.12) for _ in range(layers)])
        self.dec_ln = nn.LayerNorm(d)
        self.time_proj = nn.Linear(d, H * 128)
        self.time_conv = nn.Sequential(
            nn.Conv1d(128, 128, kernel_size=3, padding=1),
            nn.SiLU(),
            nn.Conv1d(128, 128, kernel_size=3, padding=1),
            nn.SiLU(),
        )
        self.out_btn = nn.Linear(128, N_BTN)
        self.out_dir = nn.Linear(128, N_DIR)
        self.out_mag = nn.Linear(128, N_MAG)
        self.out_res = nn.Linear(128, 1)

    def encode_ctx(self, wm: HWM.HyperMarioWM, s, act, pact, ast, g_dict, radar_f, goal_xyz, pbtn):
        se = wm.encode_state(s)
        gf = wm.geo_feats(g_dict)
        goal_f = single_goal_features(s[:, :3], s[:, 11], s[:, 12], goal_xyz)
        x = torch.cat([
            se,
            self.aemb(act.clamp(0, self.n_actions - 1)),
            self.paemb(pact.clamp(0, self.n_actions - 1)),
            self.astemb(ast.clamp(0, HWM.N_AST - 1)),
            gf, radar_f, goal_f, pbtn,
        ], dim=-1)
        h = self.ctx_proj(x)
        for blk in self.ctx_blocks:
            h = blk(h)
        return self.ctx_ln(h)

    def decode(self, ctx, z):
        B = ctx.shape[0]
        h = ctx + self.z_proj(z)
        for blk in self.dec_blocks:
            h = blk(h)
        h = self.dec_ln(h)
        seq = self.time_proj(h).view(B, self.H, 128).transpose(1, 2)
        seq = (seq + self.time_conv(seq)).transpose(1, 2)
        lb = self.out_btn(seq)
        ld = self.out_dir(seq)
        lm = self.out_mag(seq)
        dr = torch.tanh(self.out_res(seq)).squeeze(-1) * (math.pi / N_DIR)
        return lb, ld, lm, dr

    def forward(self, wm, s, act, pact, ast, g_dict, radar_f, goal_xyz, pbtn, tb_seq, td_seq, tm_seq):
        ctx = self.encode_ctx(wm, s, act, pact, ast, g_dict, radar_f, goal_xyz, pbtn)
        ae = torch.cat([self.enc_btn(tb_seq), self.enc_dir(td_seq), self.enc_mag(tm_seq)], dim=-1).transpose(1, 2)
        a_feat = self.enc_conv(ae)
        q_mu, q_lv = self.enc_head(torch.cat([ctx, a_feat], dim=-1)).chunk(2, dim=-1)
        q_lv = q_lv.clamp(-6.0, 2.0)
        z = q_mu + torch.exp(0.5 * q_lv) * torch.randn_like(q_mu)
        p_mu, p_lv = self.prior_head(ctx).chunk(2, dim=-1)
        p_lv = p_lv.clamp(-6.0, 2.0)
        lb, ld, lm, dr = self.decode(ctx, z)
        return lb, ld, lm, dr, q_mu, q_lv, p_mu, p_lv

    @torch.no_grad()
    def sample_chunks(self, wm, geo, s, act, pact, ast, zone, goal_xyz, pbtn,
                      z_scale: float = 1.25, temp_btn: float = 0.4, temp_dir: float = 0.4,
                      n_mean_first: int = 2):
        """Sample B diverse H=16 world-frame detour chunks conditioned ONLY on single distant `goal_xyz [B, 3]`!"""
        B = s.shape[0]
        g = geo.query_with_probes(s[:, :3], s[:, 11], s[:, 12], zone)
        radar = query_explore_radar(geo, s[:, :3], s[:, 11], s[:, 12], zone, goal_xyz)
        ctx = self.encode_ctx(wm, s, act, pact, ast, g, radar, goal_xyz, pbtn)
        p_mu, p_lv = self.prior_head(ctx).chunk(2, dim=-1)
        p_std = torch.exp(0.5 * p_lv.clamp(-6.0, 2.0))

        # Span wide latent route diversity [0.5x .. 1.8x] so different z pick left/right/climb detours!
        scales = torch.linspace(0.5, 1.8, B, device=s.device)[:, None] * z_scale
        z = p_mu + p_std * scales * torch.randn_like(p_mu)
        if n_mean_first > 0:
            z[:min(n_mean_first, B)] = p_mu[:min(n_mean_first, B)]

        lb, ld, lm, dr = self.decode(ctx, z)
        if temp_btn <= 1e-4:
            b_cls = lb.argmax(-1)
        else:
            b_cls = torch.multinomial(Fn.softmax(lb.reshape(-1, N_BTN) / temp_btn, -1), 1).view(B, self.H)
        if temp_dir <= 1e-4:
            d_bin = ld.argmax(-1)
            m_bin = lm.argmax(-1)
        else:
            d_bin = torch.multinomial(Fn.softmax(ld.reshape(-1, N_DIR) / temp_dir, -1), 1).view(B, self.H)
            m_bin = torch.multinomial(Fn.softmax(lm.reshape(-1, N_MAG) / max(0.4, temp_dir), -1), 1).view(B, self.H)

        n_clean = min(B, max(n_mean_first, 8))
        b_cls[:n_clean] = lb[:n_clean].argmax(-1)
        d_bin[:n_clean] = ld[:n_clean].argmax(-1)
        m_bin[:n_clean] = lm[:n_clean].argmax(-1)

        mario_yaw0 = torch.atan2(s[:, 11], s[:, 12])[:, None]
        rel_ang = d_bin.float() * (2.0 * math.pi / N_DIR) + dr
        th = mario_yaw0 + rel_ang
        mg = MAG_VALS.to(s.device)[m_bin]
        btn = torch.stack([
            ((b_cls & 1) != 0).float(),
            ((b_cls & 2) != 0).float(),
            ((b_cls & 4) != 0).float(),
        ], dim=-1)
        return th, mg, btn


def extract_explore_dataset(pool, movie_specs: list, out_npz: str, stride: int = 2):
    """Extract chunks paired with 4 DISTANT future goals at Delta = (60, 110, 170, 240) frames ahead
    (2s to 8s ahead — ZERO intermediate waypoints!). During training we randomly pick one of the 4 distant goals
    per sample so the model learns distance-invariant obstacle routing!"""
    ci_map = {n: E.ci(n) for n in E.INT_COLS}
    cf_map = {n: E.cf(n) for n in E.FLT_COLS}
    GOAL_DELTAS = (60, 110, 170, 240)

    all_s, all_act, all_pact, all_ast, all_z = [], [], [], [], []
    all_goals, all_pbtn, all_detour = [], [], []
    all_tb, all_td, all_tm, all_tr = [], [], [], []

    for mp, max_f, max_leg_len in movie_specs:
        if not os.path.exists(mp):
            continue
        pads = E.read_movie(mp)
        T = min(len(pads), max_f)
        pool.reset([0])
        I, F, _ = pool.wm_rollout([0], pads[None, :T].astype(np.uint32))
        I, F = I[0], F[0]

        lvls = I[:, CI_LEVEL]
        ctrl = (I[:, CI_CTRL] == 1) & (I[:, CI_PMODE] == 0)
        chg = np.nonzero(lvls[1:] != lvls[:-1])[0] + 1
        bounds = [0] + [int(c) for c in chg] + [T]

        S_all = HWM.build_state_np(I, F, ci_map, cf_map)
        pos_all = S_all[:, :3]
        act_all = I[:, CI_ACTION].astype(np.int64)
        pact_all = I[:, ci_map["prev_action"]].astype(np.int64)
        ast_all = np.clip(I[:, ci_map["action_state"]], 0, HWM.N_AST - 1).astype(np.int64)
        z_all = (I[:, CI_LEVEL].astype(np.int64) << 4) | I[:, CI_AREA].astype(np.int64)
        fv_all = F[:, CF_FWD]
        cam_all = I[:, CI_CAM].astype(np.float32) * HWM.ANG2RAD
        yaw_all = I[:, CI_YAW].astype(np.float32) * HWM.ANG2RAD

        pad_next = np.zeros(T, dtype=np.uint32)
        pad_next[:-1] = pads[1:T]
        _, sx_raw, sy_raw = E.unpack_pads(pad_next)
        sx_f, sy_f = sx_raw.astype(np.float32), sy_raw.astype(np.float32)
        xp = np.where(sx_f >= 8.0, sx_f - 6.0, np.where(sx_f <= -8.0, sx_f + 6.0, 0.0))
        yp = np.where(sy_f >= 8.0, sy_f - 6.0, np.where(sy_f <= -8.0, sy_f + 6.0, 0.0))
        r = np.hypot(xp, yp)
        mag_all = np.clip((r / 64.0) ** 2, 0.0, 1.0)
        th_w_all = np.arctan2(xp, -yp) + cam_all
        btn_n_all = (
            ((pad_next >> 16) & E.A_BTN != 0).astype(np.int64)
            + 2 * ((pad_next >> 16) & E.B_BTN != 0).astype(np.int64)
            + 4 * ((pad_next >> 16) & E.Z_BTN != 0).astype(np.int64)
        )
        m_vals = MAG_VALS.numpy()
        m_bin_all = np.abs(mag_all[:, None] - m_vals[None, :]).argmin(axis=-1).astype(np.int64)
        step_ang = 2.0 * math.pi / N_DIR

        n_kept = n_detour = 0
        for a, b in zip(bounds[:-1], bounds[1:]):
            if b - a < 80 or int(lvls[a]) in (0, 1, 2):
                continue
            if max_leg_len > 0 and (b - a) > max_leg_len:
                continue
            # Require at least 48 frames of remaining trajectory inside this level/area!
            c_idx = np.nonzero(ctrl[a:b - 48])[0] + a
            if len(c_idx) < 15:
                continue
            c_idx = c_idx[fv_all[c_idx] > -55.0]
            if len(c_idx) == 0:
                continue

            # Detect ACTIVE WALL-DETOUR / SWITCHBACK chunks: immediate 16f displacement deviates >30 deg from distant 110f goal!
            p0 = pos_all[c_idx]
            p16 = pos_all[np.minimum(c_idx + 16, b - 1)]
            p110 = pos_all[np.minimum(c_idx + 110, b - 1)]
            d_imm = p16[:, [0, 2]] - p0[:, [0, 2]]
            d_far = p110[:, [0, 2]] - p0[:, [0, 2]]
            n_imm = np.linalg.norm(d_imm, axis=-1)
            n_far = np.linalg.norm(d_far, axis=-1)
            cos_dev = (d_imm * d_far).sum(-1) / np.maximum(n_imm * n_far, 1e-3)
            # Active detour if: moving >120u in 16f, goal >400u away, and angle deviation >30 deg (cos < 0.866) OR vertical climb >120u!
            is_detour = ((n_imm > 120.0) & (n_far > 400.0) & (cos_dev < 0.866)) | ((p110[:, 1] - p0[:, 1]) > 140.0)

            keep_m = ((np.arange(len(c_idx)) % stride) == 0) | is_detour
            c_idx = c_idx[keep_m]
            is_detour = is_detour[keep_m]
            if len(c_idx) == 0:
                continue

            # Store 4 distant goal candidates per start (picked randomly ONE at a time during training!)
            goals = np.zeros((len(c_idx), len(GOAL_DELTAS), 3), dtype=np.float32)
            for gi, dlt in enumerate(GOAL_DELTAS):
                goals[:, gi, :] = pos_all[np.minimum(c_idx + dlt, b - 1)]

            pp = pads[c_idx]
            pbtn = np.stack([
                ((pp >> 16) & E.A_BTN != 0).astype(np.float32),
                ((pp >> 16) & E.B_BTN != 0).astype(np.float32),
                ((pp >> 16) & E.Z_BTN != 0).astype(np.float32),
            ], axis=-1)

            t_grid = c_idx[:, None] + np.arange(H_CHUNK, dtype=np.int64)[None, :]
            tb = btn_n_all[t_grid]
            tm = m_bin_all[t_grid]
            rel_m = (th_w_all[t_grid] - yaw_all[c_idx][:, None] + math.pi) % (2.0 * math.pi) - math.pi
            rel_pos = rel_m % (2.0 * math.pi)
            td = np.round(rel_pos / step_ang).astype(np.int64) % N_DIR
            dr = ((rel_pos - td * step_ang + math.pi) % (2.0 * math.pi) - math.pi).astype(np.float32)

            all_s.append(S_all[c_idx])
            all_act.append(act_all[c_idx])
            all_pact.append(pact_all[c_idx])
            all_ast.append(ast_all[c_idx])
            all_z.append(z_all[c_idx])
            all_goals.append(goals)
            all_pbtn.append(pbtn)
            all_detour.append(is_detour.astype(np.uint8))
            all_tb.append(tb)
            all_td.append(td)
            all_tm.append(tm)
            all_tr.append(dr)
            n_kept += len(c_idx)
            n_detour += int(is_detour.sum())
        print(f"  [explore-data] {os.path.basename(mp):30s}: {n_kept:6d} chunks ({n_detour:6d} active detours/climbs!)", flush=True)

    np.savez(
        out_npz,
        s=np.concatenate(all_s, 0),
        act=np.concatenate(all_act, 0),
        pact=np.concatenate(all_pact, 0),
        ast=np.concatenate(all_ast, 0),
        zone=np.concatenate(all_z, 0),
        goals=np.concatenate(all_goals, 0),
        pbtn=np.concatenate(all_pbtn, 0),
        detour=np.concatenate(all_detour, 0),
        tbtn=np.concatenate(all_tb, 0).astype(np.uint8),
        tdir=np.concatenate(all_td, 0).astype(np.uint8),
        tmag=np.concatenate(all_tm, 0).astype(np.uint8),
        tres=np.concatenate(all_tr, 0).astype(np.float16),
    )
    print(f"  -> saved {out_npz} ({sum(len(x) for x in all_s):,} total chunks)", flush=True)


def load_explore_cvae(ckpt_path: str, dev: torch.device):
    ck = torch.load(ckpt_path, map_location=dev, weights_only=False)
    cfg = ck["cfg"]
    m = ExploreGoalCVAE(cfg["n_actions"], d=cfg["d"], layers=cfg["layers"], H=cfg["H"], z_dim=cfg["z_dim"]).to(dev)
    m.load_state_dict(ck["model"])
    m.eval()
    return m, ck


def train(args):
    dev = torch.device("cuda")
    torch.backends.cuda.matmul.allow_tf32 = True

    tr_npz = os.path.join(E.DATA_DIR, "explore_goal_train.npz")
    va_npz = os.path.join(E.DATA_DIR, "explore_goal_held.npz")
    if args.rebuild or not os.path.exists(tr_npz) or not os.path.exists(va_npz):
        print("=== Extracting Sparse Single-Distant-Goal Dataset (ZERO intermediate waypoints; HOLDING OUT 70-star!) ===", flush=True)
        pool = E.make_pool(2, threads=4)
        v3_routes = sorted(glob.glob(os.path.join(E.V2, "logs/campaign/fast120_v3/route-*.m64")))
        tr_specs = [
            (os.path.join(E.V2, "ref/tas/full-120star-2012-U.m64"), 160_000, 0),
            (os.path.join(E.V2, "ref/tas/full-120star-2026-U.m64"), 160_000, 0),
            (os.path.join(E.V2, "ref/tas/full-120star-rikku-U.m64"), 160_000, 0),
            (os.path.join(E.V2, "logs/campaign/t1/final.m64"), 160_000, 2600),
        ]
        if v3_routes:
            tr_specs.append((v3_routes[-1], 30_000, 2600))
        extract_explore_dataset(pool, tr_specs, tr_npz, stride=2)
        extract_explore_dataset(pool, [
            (os.path.join(E.V2, "ref/tas/full-70star-U.m64"), 160_000, 0),
        ], va_npz, stride=3)

    zt = E.zone_tris()
    geo = GP.FastGeo(zt, dev, zones=set(zt))
    wm, vocab, vocab_lut, _ = HWM.load_hyper_wm(args.wm, dev, geo=geo)
    wm.eval()
    for p in wm.parameters():
        p.requires_grad_(False)

    def load_split(path):
        d = np.load(path)
        s_np = d["s"]
        det = d["detour"].astype(bool)
        w = np.ones(len(s_np), dtype=np.float64)
        w[det] *= 3.0  # 3x upweight wall-detour & climb chunks!
        w /= w.sum()
        return dict(
            s=torch.from_numpy(s_np),
            act=torch.tensor([vocab_lut.get(int(a), 0) for a in d["act"]], dtype=torch.long),
            pact=torch.tensor([vocab_lut.get(int(a), 0) for a in d["pact"]], dtype=torch.long),
            ast=torch.from_numpy(d["ast"]),
            zone=torch.from_numpy(d["zone"]),
            goals=torch.from_numpy(d["goals"]),  # [N, 4, 3]
            pbtn=torch.from_numpy(d["pbtn"]),
            detour=torch.from_numpy(det),
            tbtn=torch.from_numpy(d["tbtn"]).long(),
            tdir=torch.from_numpy(d["tdir"]).long(),
            tmag=torch.from_numpy(d["tmag"]).long(),
            tres=torch.from_numpy(d["tres"]).float(),
            probs=w,
        )

    tr = load_split(tr_npz)
    va = load_split(va_npz)
    N_tr, N_va = len(tr["s"]), len(va["s"])
    print(f"[ExploreGoalCVAE] Train={N_tr:,} (detours={int(tr['detour'].sum()):,}) | Held-70star={N_va:,} (detours={int(va['detour'].sum()):,})", flush=True)

    m = ExploreGoalCVAE(len(vocab), d=args.d, layers=args.layers, H=H_CHUNK, z_dim=Z_DIM).to(dev)
    n_params = sum(p.numel() for p in m.parameters())
    print(f"[ExploreGoalCVAE] Params={n_params/1e6:.2f}M (d={args.d}, L={args.layers}, H={H_CHUNK}, z={Z_DIM}, 16-ray radar)", flush=True)

    opt = torch.optim.AdamW(m.parameters(), lr=args.lr, weight_decay=3e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.steps, eta_min=args.lr * 0.05)

    def eval_split(sp, n_eval: int = 2048):
        """Measure Posterior Rec + Prior Bo12 on BOTH all held-out 70-star AND specifically wall-detour chunks!"""
        m.eval()
        idx = torch.linspace(0, len(sp["s"]) - 1, min(n_eval, len(sp["s"]))).long()
        B = 512
        rec_b = rec_d = kl_sum = tot = 0.0
        pr_m_b = pr_m_d = pr_bo12_b = pr_bo12_d = det_bo12_d = det_tot = 0.0
        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            for i0 in range(0, len(idx), B):
                ii = idx[i0:i0 + B]
                s = sp["s"][ii].to(dev)
                act = sp["act"][ii].to(dev)
                pact = sp["pact"][ii].to(dev)
                ast = sp["ast"][ii].to(dev)
                z = sp["zone"][ii].to(dev)
                # Evaluate on the hard Delta=110f (~3.7s ahead) distant goal!
                goal = sp["goals"][ii, 1].to(dev)
                det_m = sp["detour"][ii].to(dev)
                pbtn = sp["pbtn"][ii].to(dev)
                tb = sp["tbtn"][ii].to(dev)
                td = sp["tdir"][ii].to(dev)
                tm = sp["tmag"][ii].to(dev)
                g = geo.query_with_probes(s[:, :3], s[:, 11], s[:, 12], z)
                radar = query_explore_radar(geo, s[:, :3], s[:, 11], s[:, 12], z, goal)

                lb, ld, lm, _, qm, qlv, pm, plv = m(wm, s, act, pact, ast, g, radar, goal, pbtn, tb, td, tm)
                rec_b += float((lb.argmax(-1) == tb).float().mean(dim=-1).sum())
                df = (ld.argmax(-1) - td).abs()
                df = torch.minimum(df, N_DIR - df)
                rec_d += float(((df <= 1) | (tm == 0)).float().mean(dim=-1).sum())
                kl = 0.5 * (plv - qlv + (torch.exp(qlv) + (qm - pm) ** 2) / torch.exp(plv) - 1.0).sum(dim=-1)
                kl_sum += float(kl.sum())

                ctx = m.encode_ctx(wm, s, act, pact, ast, g, radar, goal, pbtn)
                pm, plv = m.prior_head(ctx).chunk(2, dim=-1)
                pstd = torch.exp(0.5 * plv.clamp(-6.0, 2.0))
                best_b = torch.zeros(len(ii), device=dev)
                best_d = torch.zeros(len(ii), device=dev)
                for ks in range(12):
                    zk = pm if ks == 0 else (pm + pstd * 1.15 * torch.randn_like(pm))
                    lbk, ldk, _, _ = m.decode(ctx, zk)
                    ab = (lbk.argmax(-1) == tb).float().mean(dim=-1)
                    dk = (ldk.argmax(-1) - td).abs()
                    dk = torch.minimum(dk, N_DIR - dk)
                    ad = ((dk <= 1) | (tm == 0)).float().mean(dim=-1)
                    if ks == 0:
                        pr_m_b += float(ab.sum())
                        pr_m_d += float(ad.sum())
                    best_b = torch.maximum(best_b, ab)
                    best_d = torch.maximum(best_d, ad)
                pr_bo12_b += float(best_b.sum())
                pr_bo12_d += float(best_d.sum())
                if det_m.any():
                    det_bo12_d += float(best_d[det_m].sum())
                    det_tot += float(det_m.sum())
                tot += len(ii)
        m.train()
        return dict(
            rec_btn=rec_b / tot,
            rec_dir11=rec_d / tot,
            kl=kl_sum / tot,
            prior_mean_btn=pr_m_b / tot,
            prior_mean_dir11=pr_m_d / tot,
            prior_bo12_btn=pr_bo12_b / tot,
            prior_bo12_dir11=pr_bo12_d / tot,
            detour_bo12_dir11=det_bo12_d / max(1.0, det_tot),
        )

    rng = np.random.default_rng(1234)
    t0 = time.time()
    best_score = -1.0
    best_m = {}
    with mlf.start_run("taswm-explore-cvae", f"explore_goal_cvae_d{args.d}_L{args.layers}", vars(args)):
        m.train()
        for step in range(1, args.steps + 1):
            n_u = int(args.batch * 0.55)
            n_r = args.batch - n_u
            ii = torch.from_numpy(np.concatenate([
                rng.integers(0, N_tr, size=n_u),
                rng.choice(N_tr, size=n_r, p=tr["probs"]),
            ]))
            s = tr["s"][ii].to(dev)
            act = tr["act"][ii].to(dev)
            pact = tr["pact"][ii].to(dev)
            ast = tr["ast"][ii].to(dev)
            z = tr["zone"][ii].to(dev)
            # Randomly pick ONE distant horizon per sample from Delta in {60, 110, 170, 240} frames!
            g_idx = torch.randint(0, 4, (len(ii),))
            goal = tr["goals"][ii, g_idx].to(dev)
            # Add goal jitter (so the policy generalizes to arbitrary distant RRT target coordinates!)
            if step < int(args.steps * 0.9):
                goal = goal + torch.randn_like(goal) * torch.tensor([120.0, 55.0, 120.0], device=dev)
            pbtn = tr["pbtn"][ii].to(dev)
            tb = tr["tbtn"][ii].to(dev)
            td = tr["tdir"][ii].to(dev)
            tm = tr["tmag"][ii].to(dev)
            tres = tr["tres"][ii].to(dev)

            with torch.no_grad():
                g = geo.query_with_probes(s[:, :3], s[:, 11], s[:, 12], z)
                radar = query_explore_radar(geo, s[:, :3], s[:, 11], s[:, 12], z, goal)

            with torch.autocast("cuda", torch.bfloat16):
                lb, ld, lm, dr, qm, qlv, pm, plv = m(wm, s, act, pact, ast, g, radar, goal, pbtn, tb, td, tm)

            loss_b = Fn.cross_entropy(lb.float().reshape(-1, N_BTN), tb.reshape(-1))
            mov = (tm > 0).float()
            loss_d = (Fn.cross_entropy(ld.float().reshape(-1, N_DIR), td.reshape(-1), reduction="none").view_as(mov) * mov).sum() / mov.sum().clamp_min(1.0)
            loss_m = Fn.cross_entropy(lm.float().reshape(-1, N_MAG), tm.reshape(-1))
            loss_r = (Fn.smooth_l1_loss(dr.float(), tres, reduction="none") * mov).sum() / mov.sum().clamp_min(1.0)
            kl = 0.5 * (plv.float() - qlv.float() + (torch.exp(qlv.float()) + (qm.float() - pm.float()) ** 2) / torch.exp(plv.float()) - 1.0).sum(dim=-1).mean()
            beta = args.beta * min(1.0, step / 400.0)
            loss = 1.3 * loss_b + 1.0 * loss_d + 0.5 * loss_m + 1.5 * loss_r + beta * kl

            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(m.parameters(), 2.0)
            opt.step()
            sched.step()

            if step % 300 == 0 or step == args.steps:
                mv = eval_split(va)
                score = mv["prior_bo12_btn"] + mv["prior_bo12_dir11"] + 0.5 * mv["detour_bo12_dir11"]
                dt = time.time() - t0
                print(
                    f"  step {step:4d}/{args.steps} ({dt:5.1f}s) kl={mv['kl']:4.2f} | "
                    f"HELD-70star (Delta=110f, ZERO wps!) Mean(btn={100*mv['prior_mean_btn']:.1f}% ±11°={100*mv['prior_mean_dir11']:.1f}%) | "
                    f"Bo12(btn={100*mv['prior_bo12_btn']:.1f}% ±11°={100*mv['prior_bo12_dir11']:.1f}% DETOUR±11°={100*mv['detour_bo12_dir11']:.1f}%)",
                    flush=True,
                )
                mlf.log_metrics(dict(train_loss=float(loss.item()), **{f"held_{k}": v for k, v in mv.items()}), step=step)
                if score > best_score:
                    best_score = score
                    best_m = mv
                    torch.save(dict(
                        cfg=dict(n_actions=len(vocab), d=args.d, layers=args.layers, H=H_CHUNK, z_dim=Z_DIM),
                        model=m.state_dict(),
                        metrics=mv,
                        step=step,
                        n_train=N_tr,
                        n_held=N_va,
                    ), args.out)
        mlf.log_metrics({f"best_held_{k}": v for k, v in best_m.items()})
        print(f"[ExploreGoalCVAE DONE] Saved best checkpoint -> {args.out} ({time.time()-t0:.1f}s)", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wm", default=os.path.join(E.CKPT_DIR, "hyper_wm_m_blj.pt"))
    ap.add_argument("--out", default=os.path.join(E.CKPT_DIR, "explore_goal_cvae.pt"))
    ap.add_argument("--d", type=int, default=384)
    ap.add_argument("--layers", type=int, default=4)
    ap.add_argument("--batch", type=int, default=1024)
    ap.add_argument("--steps", type=int, default=2400)
    ap.add_argument("--lr", type=float, default=1.2e-3)
    ap.add_argument("--beta", type=float, default=0.04)
    ap.add_argument("--rebuild", action="store_true")
    args = ap.parse_args()
    train(args)


if __name__ == "__main__":
    main()
