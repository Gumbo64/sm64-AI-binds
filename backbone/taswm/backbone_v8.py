"""Backbone v8: Unified Big Multi-Head Long-Horizon (150-600f) SM64 Foundation Model!

One shared 30M+ multi-token Transformer backbone (`d=384, L=8, heads=8`) reading FULL SM64 RAM:
  - MARIO, SURFACE, CAMERA, PROGRESS (175 star bits + 32 save_flags), CONTEXT (RNG + timer phases),
    UI, PAD_PREV, WATER x4, OBJ x64 (moving platforms, bob-ombs, cap switches, stars, bosses, timers),
    GEO x128 (96 static zone tris + 32 dynamic moving-object tris)!
  - 100% train/inference parity with `sm64env.Pool.read(ids)` in the REAL SM64 emulator!

All 7 heads share `(z_cls, h_tok)` end-to-end to maximize shared knowledge across all data & goal types:
  1. Forward Dynamics (k in {4, 16, 64}: Mario state + next action + all 64 objects)
  2. Masked-Object Prediction (15% object masking -> bhv, rel_pos, vel, action)
  3. Multi-Horizon Events (k in {4, 16, 64} x 16 events: death, ledge, WK, BLJ, warp, star, key, grab...)
  4. IQE Quasimetric Distance (`d(z_a -> z_g)` up to 1200f + `d_star(z_a -> star_id)` + QRL push)
  5. Long-Horizon Multi-Modal Subgoal / Route Proposer (`H_sub in {32, 64, 150, 300}` toward 150-600f goals!)
     + Object Pointer (`[B, 64]` attention over OBJ x64: which bob-omb/platform/switch/star to interact with!)
  6. Unified Multi-Horizon Action-Chunk CVAE (`H=16, z_act in R^16`, camera-invariant!) conditioned on ALL 4 goal modes:
       - Mode 0: Dense tracking waypoints (+4, +10, +18, +32f)
       - Mode 1: Mid-range single goal (Delta in [48, 160]f, ZERO intermediate waypoints)
       - Mode 2: Long-horizon single goal (Delta in [160, 600]f, ZERO intermediate waypoints!)
       - Mode 3: Pure two-tower GOAL_STATE(z_g) + GOAL_STAR_ID (NO xyz required!)
  7. Goal-Conditioned Reachability (`P(reachable within budget B in [16..900]f)`)

Strictly holds out `full-70star-U.m64` (`74,227` frames) for validation & live 600-frame real-SM64 evaluation!
"""
import argparse
import glob
import math
import os
import sys
import time
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as Fn
from torch.utils.data import DataLoader, IterableDataset

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)

from sm64bb.data import N_GEO, N_GOALS, N_STATIC_GEO, GOAL_GEO, KEY_GOAL, Shard
from sm64bb.model import Encoder, KS, N_EVENTS, OBJ_START, iqe, mlp, symlog, u32, unsymlog_t
from sm64bb.schema import N_ACTION_ID, Schema, _random_u16

N_RNG_DRAWS = 32  # Exact next 32 exogenous random_u16()/65536 draws from current gRandomSeed16!


def build_rng_draws_table(n_draws: int = N_RNG_DRAWS) -> torch.Tensor:
    """Precompute [65536, n_draws] table of exact upcoming SM64 random_u16()/65536.0 draws (~8 MB, 0.02s)."""
    nxt = np.empty(65536, dtype=np.int32)
    for s in range(65536):
        nxt[s] = _random_u16(s)
    tbl = np.empty((65536, n_draws), dtype=np.float32)
    cur = np.arange(65536, dtype=np.int32)
    for k in range(n_draws):
        cur = nxt[cur]
        tbl[:, k] = cur.astype(np.float32) / 65536.0
    return torch.from_numpy(tbl)

import env as E
import mlf
from wr_chunk_cvae import H_CHUNK, MAG_VALS, N_BTN, N_DIR, N_MAG, Z_DIM, ResBlock

SUB_HORIZONS = (32, 64, 150, 300)  # intermediate route subgoals along 150..600f paths!
SUB_M = 4                           # 4-component Gaussian mixture for multi-modal alternate routes!
N_GOAL_MODES = 4                    # 0=dense_wp, 1=mid_goal(48..160), 2=far_goal(160..600), 3=state_or_star
STATE_KEYS = ("gi", "gf", "pad_prev", "oi", "of", "om", "tri", "tm")
TEMP_STATE_KEYS = ("hist_gi", "hist_gf", "hist_pad", "hist_m")
N_HIST = 16
SAVE_CAP_BITS = (1, 2, 3, 9)        # Wing(1), Metal(2), Vanish(3), Moat(9) -> extra milestone goal IDs!
N_MILESTONES = N_GOALS + len(SAVE_CAP_BITS) + 1  # +1 for "no star/milestone" (index N_MILESTONES-1)
NO_STAR_ID = N_MILESTONES - 1
ANG2RAD = 2.0 * math.pi / 65536.0


def mario_goal_vec(pos_a: torch.Tensor, yaw_a_s16: torch.Tensor, target_xyz: torch.Tensor) -> torch.Tensor:
    """12-dim camera-invariant features for a single 3D target relative to Mario's yaw."""
    yaw = yaw_a_s16.float() * ANG2RAD
    sin_y, cos_y = torch.sin(yaw), torch.cos(yaw)
    dp = target_xyz - pos_a
    dx, dy, dz = dp[:, 0], dp[:, 1], dp[:, 2]
    dist = torch.sqrt(dx * dx + dy * dy + dz * dz + 1e-4)
    fwd = dx * sin_y + dz * cos_y
    rgt = dx * cos_y - dz * sin_y
    return torch.stack([
        fwd / dist, dy / dist, rgt / dist,
        torch.log1p(dist / 300.0) * 0.5,
        symlog(fwd / 800.0), symlog(dy / 400.0), symlog(rgt / 800.0),
        (dy > 150.0).float(), (dy < -150.0).float(),
        (dist < 400.0).float(), (dist > 1800.0).float(),
        (torch.hypot(dx, dz) < 300.0).float(),
    ], dim=-1)


def dense_wp_vec(pos_a: torch.Tensor, yaw_a_s16: torch.Tensor, wps: torch.Tensor) -> torch.Tensor:
    """24-dim camera-invariant features for 4 local waypoints [B, 4, 3]."""
    yaw = yaw_a_s16.float() * ANG2RAD
    sin_y, cos_y = torch.sin(yaw)[:, None], torch.cos(yaw)[:, None]
    dp = wps - pos_a[:, None, :]
    dx, dy, dz = dp[..., 0], dp[..., 1], dp[..., 2]
    dist = torch.sqrt(dx * dx + dy * dy + dz * dz + 1e-4)
    fwd = dx * sin_y + dz * cos_y
    rgt = dx * cos_y - dz * sin_y
    return torch.stack([
        fwd / dist, dy / dist, rgt / dist,
        symlog(fwd / 400.0), symlog(dy / 250.0), symlog(rgt / 400.0),
    ], dim=-1).reshape(pos_a.shape[0], -1)


def _load_all_zone_meshes(n_tri: int = 18):
    """Load 100% of ALL static collision triangles (every vertex v0..v2, normal, ground/surface type, vel) for every SM64 zone!
    Total size across all ~45 zones is ~3 MB VRAM!"""
    z_map = {}
    for zdir in (
        os.path.join(BACKBONE_DIR, "data/tas120/zones"),
        os.path.join(BACKBONE_DIR, "data/v8/run_t1/zones"),
        os.path.join(BACKBONE_DIR, "data/v8/tas_2012/zones"),
        os.path.join(BACKBONE_DIR, "data/v8/tas_rikku/zones"),
    ):
        if not os.path.isdir(zdir):
            continue
        for zf in glob.glob(os.path.join(zdir, "*.f32")):
            lv, ar = map(int, os.path.basename(zf)[:-4].split("_"))
            raw = np.fromfile(zf, np.float32)
            if len(raw) % n_tri != 0:
                continue
            t = raw.reshape(-1, n_tri)
            if len(t) > len(z_map.get((lv, ar), ())):
                z_map[(lv, ar)] = t
    if not z_map:
        return torch.zeros((1, 1, n_tri), dtype=torch.float32), torch.zeros((1, 1), dtype=torch.bool), torch.full((1024,), -1, dtype=torch.long)
    keys = sorted(z_map.keys())
    max_t = max(len(z_map[k]) for k in keys)
    tris = np.zeros((len(keys), max_t, n_tri), dtype=np.float32)
    tmask = np.zeros((len(keys), max_t), dtype=bool)
    lut = np.full(1024, -1, dtype=np.int64)
    for idx, (lv, ar) in enumerate(keys):
        arr = z_map[(lv, ar)]
        tris[idx, :len(arr)] = arr
        tmask[idx, :len(arr)] = True
        code = ((lv & 63) << 4) | (ar & 15)
        lut[code] = idx
    return torch.from_numpy(tris), torch.from_numpy(tmask), torch.from_numpy(lut)


class WholeZoneGeoEncoder(nn.Module):
    """Perceiver Cross-Attention Encoder over 100% of ALL static triangles (886..2,976 tris) in the current SM64 zone!
    Ingests EVERY single vertex (v0, v1, v2), surface normal (nx, ny, nz), and ground/surface type (0..256),
    and compresses the ENTIRE level into `n_latents=32` Mario-conditioned geometry tokens via FlashAttention (~0.4ms)!"""

    def __init__(self, d_out: int = 384, n_latents: int = 32, d_geo: int = 128, n_heads: int = 4):
        super().__init__()
        self.n_latents = n_latents
        self.d_geo = d_geo
        self.n_heads = n_heads
        self.e_surf = nn.Embedding(257, 16)
        # Per-triangle input: 3 rotated vertices (9) + centroid+dist+ymin+ymax (6) + rotated normal (3) + surface emb (16) = 34
        self.tri_enc = nn.Sequential(nn.Linear(34, d_geo), nn.GELU(), nn.Linear(d_geo, d_geo), nn.LayerNorm(d_geo))
        # Zero-initialized residual branch for moving-platform 3D velocity (ovx,ovy,ovz), is_dynamic, and floor/ceil/wall list!
        # Guarantees BIT-FOR-BIT identical output to V13-WholeLevelGeo at step 0 (ZERO weight shock & ZERO slowdown!).
        self.dyn_vel_proj = nn.Linear(7, d_geo)
        nn.init.zeros_(self.dyn_vel_proj.weight)
        nn.init.zeros_(self.dyn_vel_proj.bias)
        # Learned spatial/topology queries conditioned on Mario's (vel, fwd, has_wall, floor_ny)
        self.base_q = nn.Parameter(torch.randn(n_latents, d_geo) * 0.02)
        self.q_cond = nn.Linear(8, d_geo)
        self.q_proj = nn.Linear(d_geo, d_geo)
        self.k_proj = nn.Linear(d_geo, d_geo)
        self.v_proj = nn.Linear(d_geo, d_geo)
        self.o_proj = nn.Sequential(nn.Linear(d_geo, d_out), nn.GELU(), nn.LayerNorm(d_out))
        self.geo_type = nn.Parameter(torch.randn(d_out) * 0.02)

    def forward(self, tri_all: torch.Tensor, tmask: torch.Tensor, m_pos: torch.Tensor, yaw_rad: torch.Tensor, m_cond: torch.Tensor):
        """tri_all: [B, T, 13], tmask: [B, T] bool, m_pos: [B, 3], yaw_rad: [B], m_cond: [B, 8] -> [B, n_latents, d_out]."""
        B, T, _ = tri_all.shape
        sy, cy = torch.sin(yaw_rad)[:, None], torch.cos(yaw_rad)[:, None]

        def rot_xz(v):
            dx, dy, dz = v[:, :, 0], v[:, :, 1], v[:, :, 2]
            return torch.stack([dx * sy + dz * cy, dy, dx * cy - dz * sy], dim=-1)

        v0 = tri_all[:, :, 0:3] - m_pos[:, None, :]
        v1 = tri_all[:, :, 3:6] - m_pos[:, None, :]
        v2 = tri_all[:, :, 6:9] - m_pos[:, None, :]
        vc = (v0 + v1 + v2) / 3.0
        r0, r1, r2, rc = rot_xz(v0), rot_xz(v1), rot_xz(v2), rot_xz(vc)
        rn = rot_xz(tri_all[:, :, 9:12])
        dist = torch.log1p(vc.norm(dim=-1, keepdim=True) / 300.0) * 0.5
        y_top = torch.maximum(torch.maximum(v0[:, :, 1], v1[:, :, 1]), v2[:, :, 1]).unsqueeze(-1)
        y_bot = torch.minimum(torch.minimum(v0[:, :, 1], v1[:, :, 1]), v2[:, :, 1]).unsqueeze(-1)
        stype = tri_all[:, :, 12].long().clamp(0, 256)
        s_emb = self.e_surf(stype)

        feat = torch.cat([
            symlog(r0 / 400.0), symlog(r1 / 400.0), symlog(r2 / 400.0),
            symlog(rc / 400.0), dist, symlog(y_top / 300.0), symlog(y_bot / 300.0),
            rn, s_emb,
        ], dim=-1)  # [B, T, 34]
        kv = self.tri_enc(feat)  # [B, T, d_geo]
        if tri_all.shape[-1] >= 18:
            tlist = tri_all[:, :, 13].long().clamp(0, 2)
            l_oh = Fn.one_hot(tlist, 3).to(kv.dtype)
            is_dyn = (tri_all[:, :, 14] > 0.5).to(kv.dtype).unsqueeze(-1)
            rov = symlog(rot_xz(tri_all[:, :, 15:18]) / 30.0).to(kv.dtype)
            kv = kv + self.dyn_vel_proj(torch.cat([rov, is_dyn, l_oh], dim=-1))

        q_in = self.base_q[None, :, :] + self.q_cond(m_cond)[:, None, :]
        H, dh = self.n_heads, self.d_geo // self.n_heads
        q = self.q_proj(q_in).view(B, self.n_latents, H, dh).transpose(1, 2)
        k = self.k_proj(kv).view(B, T, H, dh).transpose(1, 2)
        v = self.v_proj(kv).view(B, T, H, dh).transpose(1, 2)
        # Ensure at least 1 unmasked key per row so softmax never sees all-False
        safe_m = tmask.clone()
        empty = ~safe_m.any(dim=1)
        if empty.any():
            safe_m[empty, 0] = True
        attn_m = safe_m[:, None, None, :]  # [B, 1, 1, T] bool (True = attend!)
        out = Fn.scaled_dot_product_attention(q, k, v, attn_mask=attn_m)
        out = out.transpose(1, 2).reshape(B, self.n_latents, self.d_geo)
        return self.o_proj(out) + self.geo_type[None, None, :]


class WholeZoneGeoEncoderV2(nn.Module):
    """2-Hop Perceiver IO Encoder (`BackboneV14-GeoV2`) over 100% of ALL 18 triangle floats in the SM64 zone!
    Uses EVERY single channel: 3 vertices (v0,v1,v2), centroid, log-dist, y_top/y_bot, triangle area, surface normal,
    3D dynamic platform/elevator velocity (ovx,ovy,ovz), floor/ceil/wall list one-hot, dynamic owner flag,
    walkable-slope flag, and ground/surface type embedding (0..256)!
    Runs Cross-Attn (32 queries x ALL tris) -> Latent Self-Attn + FFN (multi-hop topology!) -> Cross-Attn Refine!"""

    def __init__(self, d_out: int = 384, n_latents: int = 32, d_geo: int = 192, n_heads: int = 6):
        super().__init__()
        self.n_latents = n_latents
        self.d_geo = d_geo
        self.n_heads = n_heads
        self.e_surf = nn.Embedding(257, 16)
        # 9(r0..2) + 3(rc) + 1(dist) + 2(y_top/bot) + 1(area) + 3(rn) + 3(rov) + 1(dyn) + 3(list) + 1(walk) + 16(surf) = 43
        self.tri_enc = nn.Sequential(nn.Linear(43, d_geo), nn.GELU(), nn.Linear(d_geo, d_geo), nn.LayerNorm(d_geo))
        self.base_q = nn.Parameter(torch.randn(n_latents, d_geo) * 0.02)
        self.q_cond = nn.Linear(8, d_geo)
        # Hop 1 Cross-Attention
        self.q1 = nn.Linear(d_geo, d_geo); self.k1 = nn.Linear(d_geo, d_geo); self.v1 = nn.Linear(d_geo, d_geo)
        self.n1 = nn.LayerNorm(d_geo)
        # Latent Self-Attention + FFN (computes multi-hop paths across ramps/bridges/elevators/towers!)
        self.sa_qkv = nn.Linear(d_geo, 3 * d_geo)
        self.sa_o = nn.Linear(d_geo, d_geo)
        self.n2 = nn.LayerNorm(d_geo)
        self.ffn = nn.Sequential(nn.Linear(d_geo, 2 * d_geo), nn.GELU(), nn.Linear(2 * d_geo, d_geo))
        self.n3 = nn.LayerNorm(d_geo)
        # Hop 2 Residual Cross-Attention Refinement
        self.q2 = nn.Linear(d_geo, d_geo); self.k2 = nn.Linear(d_geo, d_geo); self.v2 = nn.Linear(d_geo, d_geo)
        self.n4 = nn.LayerNorm(d_geo)
        self.o_proj = nn.Sequential(nn.Linear(d_geo, d_out), nn.GELU(), nn.LayerNorm(d_out))
        self.geo_type = nn.Parameter(torch.randn(d_out) * 0.02)

    def forward(self, tri_all: torch.Tensor, tmask: torch.Tensor, m_pos: torch.Tensor, yaw_rad: torch.Tensor, m_cond: torch.Tensor):
        B, T, C = tri_all.shape
        sy, cy = torch.sin(yaw_rad)[:, None], torch.cos(yaw_rad)[:, None]

        def rot_xz(v):
            dx, dy, dz = v[:, :, 0], v[:, :, 1], v[:, :, 2]
            return torch.stack([dx * sy + dz * cy, dy, dx * cy - dz * sy], dim=-1)

        v0 = tri_all[:, :, 0:3] - m_pos[:, None, :]
        v1 = tri_all[:, :, 3:6] - m_pos[:, None, :]
        v2 = tri_all[:, :, 6:9] - m_pos[:, None, :]
        vc = (v0 + v1 + v2) / 3.0
        r0, r1, r2, rc = rot_xz(v0), rot_xz(v1), rot_xz(v2), rot_xz(vc)
        rn = rot_xz(tri_all[:, :, 9:12])
        dist = torch.log1p(vc.norm(dim=-1, keepdim=True) / 300.0) * 0.5
        y_top = torch.maximum(torch.maximum(v0[:, :, 1], v1[:, :, 1]), v2[:, :, 1]).unsqueeze(-1)
        y_bot = torch.minimum(torch.minimum(v0[:, :, 1], v1[:, :, 1]), v2[:, :, 1]).unsqueeze(-1)
        cross = torch.cross(v1 - v0, v2 - v0, dim=-1)
        area = torch.log1p(0.5 * cross.norm(dim=-1, keepdim=True) / 1e4) * 0.5
        stype = tri_all[:, :, 12].long().clamp(0, 256)
        s_emb = self.e_surf(stype)
        if C >= 18:
            tlist = tri_all[:, :, 13].long().clamp(0, 2)
            l_oh = Fn.one_hot(tlist, 3).float()
            is_dyn = (tri_all[:, :, 14] > 0.5).float().unsqueeze(-1)
            rov = symlog(rot_xz(tri_all[:, :, 15:18]) / 30.0)
        else:
            l_oh = torch.zeros(B, T, 3, device=tri_all.device, dtype=tri_all.dtype)
            is_dyn = torch.zeros(B, T, 1, device=tri_all.device, dtype=tri_all.dtype)
            rov = torch.zeros(B, T, 3, device=tri_all.device, dtype=tri_all.dtype)
        walk = (tri_all[:, :, 10:11] > 0.78).float()

        feat = torch.cat([
            symlog(r0 / 400.0), symlog(r1 / 400.0), symlog(r2 / 400.0),
            symlog(rc / 400.0), dist, symlog(y_top / 300.0), symlog(y_bot / 300.0),
            area, rn, rov, is_dyn, l_oh, walk, s_emb,
        ], dim=-1)  # [B, T, 43]
        kv = self.tri_enc(feat)  # [B, T, d_geo]

        safe_m = tmask.clone()
        empty = ~safe_m.any(dim=1)
        if empty.any():
            safe_m[empty, 0] = True
        attn_m = safe_m[:, None, None, :]
        H, dh = self.n_heads, self.d_geo // self.n_heads

        # Hop 1 Cross-Attention
        lat = self.base_q[None, :, :] + self.q_cond(m_cond)[:, None, :]
        q = self.q1(lat).view(B, self.n_latents, H, dh).transpose(1, 2)
        k = self.k1(kv).view(B, T, H, dh).transpose(1, 2)
        v = self.v1(kv).view(B, T, H, dh).transpose(1, 2)
        h1 = Fn.scaled_dot_product_attention(q, k, v, attn_mask=attn_m).transpose(1, 2).reshape(B, self.n_latents, self.d_geo)
        lat = self.n1(lat + h1)

        # Latent Self-Attention + FFN (multi-hop level topology reasoning!)
        qkv = self.sa_qkv(lat).view(B, self.n_latents, 3, H, dh)
        sq, sk, sv = qkv[:, :, 0].transpose(1, 2), qkv[:, :, 1].transpose(1, 2), qkv[:, :, 2].transpose(1, 2)
        sa = Fn.scaled_dot_product_attention(sq, sk, sv).transpose(1, 2).reshape(B, self.n_latents, self.d_geo)
        lat = self.n2(lat + self.sa_o(sa))
        lat = self.n3(lat + self.ffn(lat))

        # Hop 2 Cross-Attention Refinement
        q2 = self.q2(lat).view(B, self.n_latents, H, dh).transpose(1, 2)
        k2 = self.k2(kv).view(B, T, H, dh).transpose(1, 2)
        v2 = self.v2(kv).view(B, T, H, dh).transpose(1, 2)
        h2 = Fn.scaled_dot_product_attention(q2, k2, v2, attn_mask=attn_m).transpose(1, 2).reshape(B, self.n_latents, self.d_geo)
        lat = self.n4(lat + h2)
        return self.o_proj(lat) + self.geo_type[None, None, :]


class BackboneV8(nn.Module):
    """Unified 30M+ Multi-Head Long-Horizon (150-600f) SM64 Foundation Backbone."""

    def __init__(self, sch: Schema, d: int = 384, layers: int = 8, heads: int = 8,
                 iqe_k: int = 16, iqe_l: int = 32, z_act_dim: int = Z_DIM, H: int = H_CHUNK,
                 use_temporal: bool = False, use_wall_radar: bool = False, use_whole_geo: bool = False,
                 use_geo_v2: bool = False):
        super().__init__()
        self.d = d
        self.layers = layers
        self.heads = heads
        self.iqe_k = iqe_k
        self.iqe_l = iqe_l
        self.z_act_dim = z_act_dim
        self.H = H
        self.use_temporal = use_temporal
        self.use_wall_radar = use_wall_radar
        self.use_whole_geo = use_whole_geo or use_geo_v2
        self.use_geo_v2 = use_geo_v2

        # 1) Shared Full-RAM Multi-Token Transformer Backbone
        self.enc = Encoder(sch, d=d, layers=layers, heads=heads)
        self.rng_seed_col = sch.gi["rng_seed"]
        self.global_timer_col = sch.gi["global_timer"]
        self.yaw_col = sch.gi["yaw"]
        self.lvl_col = sch.gi["level"]
        self.area_col = sch.gi["area"]
        self.has_wall_col = sch.gi["has_wall"]
        self.pos_cols = (sch.gf["pos_x"], sch.gf["pos_y"], sch.gf["pos_z"])
        self.vel_cols = (sch.gf["vel_x"], sch.gf["vel_y"], sch.gf["vel_z"], sch.gf["fwd_vel"], sch.gf["floor_ny"])
        self.register_buffer("rng_table", build_rng_draws_table(N_RNG_DRAWS), persistent=False)
        # 32 uniform draws [0,1) + sin/cos(2*pi*r) for first 16 draws = 64 features -> RNG_STREAM token!
        self.m_rng = mlp(N_RNG_DRAWS + 32, d)
        self.rng_type = nn.Parameter(torch.randn(d) * 0.02)

        if use_temporal:
            # Token 206: ALL_GAME_RAM (all 89 gi + all 46 gf + 20 global_timer harmonics = 155 dims)
            self.register_buffer("timer_periods", torch.tensor([16., 30., 60., 90., 120., 180., 240., 300., 360., 600.]), persistent=False)
            self.m_allram = mlp(sch.n_gi + sch.n_gf + 20, d)
            self.allram_type = nn.Parameter(torch.randn(d) * 0.02)
            # Tokens 207..222: 16-step Full-Game-Info + Controller-Input History over time (all 89 gi + 46 gf + 16 pad + 2 = 153 dims!)
            self.m_hist = mlp(sch.n_gi + sch.n_gf + 16 + 2, d)
            self.hist_pos = nn.Parameter(torch.randn(N_HIST, d) * 0.02)
            self.hist_type = nn.Parameter(torch.randn(d) * 0.02)

        if use_wall_radar:
            # 16 directional 22.5-deg 3D Wall/Ledge/Ramp/Cliff/Ceiling Collision Radar tokens (12 exact collision channels/sector!)
            self.m_radar = mlp(12, d)
            self.radar_pos = nn.Parameter(torch.randn(16, d) * 0.02)
            self.radar_type = nn.Parameter(torch.randn(d) * 0.02)
            # Explicit Collision / Wall-Hit / Hard-Stop Auxiliary Prediction Head (predicts future wall/bonk/stall!)
            self.coll_head = nn.Sequential(nn.Linear(d + 32, d // 2), nn.GELU(), nn.Linear(d // 2, 3))

        if self.use_whole_geo:
            z_tris, z_mask, z_lut = _load_all_zone_meshes(sch.n_tri)
            self.register_buffer("zone_tris", z_tris, persistent=False)
            self.register_buffer("zone_tmask", z_mask, persistent=False)
            self.register_buffer("zone_lut", z_lut, persistent=False)
            if self.use_geo_v2:
                self.whole_geo = WholeZoneGeoEncoderV2(d_out=d, n_latents=32, d_geo=192, n_heads=6)
            else:
                self.whole_geo = WholeZoneGeoEncoder(d_out=d, n_latents=32, d_geo=128, n_heads=4)

        # 2) Unified Goal Conditioning Module (fuses ANY combination of: 4 dense WPs, single 48..600f xyz goal,
        #    two-tower GOAL_STATE z_g, and GOAL_STAR/MILESTONE ID!)
        self.mode_emb = nn.Embedding(N_GOAL_MODES, 32)
        self.star_emb = nn.Embedding(N_MILESTONES, 64)
        self.g_wp_proj = mlp(24, d // 2)
        self.g_far_proj = mlp(12, d // 2)
        self.g_state_proj = mlp(d, d // 2)
        self.g_fuse = nn.Sequential(
            nn.Linear(32 + 64 + 3 * (d // 2), d),
            nn.GELU(),
            nn.LayerNorm(d),
            ResBlock(d, drop=0.08),
        )

        # 3) Head 1: Forward Dynamics (k in {4, 16, 64}: Mario + all 64 objects!)
        self.pad_in = mlp(14 + 2, d // 2)
        self.dyn_conv = nn.Sequential(
            nn.Conv1d(d // 2, d, kernel_size=4, stride=2, padding=1),
            nn.GELU(),
            nn.Conv1d(d, d, kernel_size=4, stride=2, padding=1),
            nn.GELU(),
            nn.AdaptiveAvgPool1d(2),
            nn.Flatten(),  # 2*d
        )
        self.k_emb = nn.Embedding(len(KS), 32)
        self.dyn_fuse = nn.Sequential(nn.Linear(d + 2 * d + 32, d), nn.GELU(), nn.LayerNorm(d))
        self.dyn_mario = nn.Sequential(nn.Linear(d, d), nn.GELU(), nn.Linear(d, 12 + N_ACTION_ID))
        self.dyn_obj = nn.Sequential(nn.Linear(2 * d, d), nn.GELU(), nn.Linear(d, 4))

        # 4) Head 2: Masked-Object Prediction (forces rich object identity/motion knowledge!)
        self.mask_out = nn.Sequential(nn.Linear(d, d), nn.GELU(), nn.Linear(d, sch.n_bhv + 6 + 64))

        # 5) Head 3: Multi-Horizon Events (k in {4, 16, 64} x 16 events)
        self.events_head = nn.Sequential(nn.Linear(d, d), nn.GELU(), nn.Linear(d, len(KS) * N_EVENTS))

        # 6) Head 4: IQE Quasimetric Distance (`d(z_a -> z_g)` & `d(z_a -> milestone_id)`)
        self.phi = nn.Sequential(nn.Linear(d, d), nn.GELU(), nn.Linear(d, iqe_k * iqe_l))
        self.star_phi = nn.Embedding(N_MILESTONES, iqe_k * iqe_l)
        self.iqe_alpha = nn.Parameter(torch.zeros(()))
        self.iqe_scale = nn.Parameter(torch.tensor(math.log(30.0)))

        # 7) Head 5: Long-Horizon Multi-Modal Subgoal Mixture (`H_sub in {32, 64, 150, 300}` toward 150..600f goals!)
        #    + Object Pointer (`[B, 64]` over live objects!)
        self.sub_h_emb = nn.Embedding(len(SUB_HORIZONS), 32)
        self.sub_head = nn.Sequential(
            nn.Linear(2 * d + 32, d),
            nn.GELU(),
            ResBlock(d, drop=0.08),
            nn.Linear(d, SUB_M * (1 + 3 + 3) + 1),
        )
        self.obj_ptr = nn.Sequential(
            nn.Linear(3 * d, d),
            nn.GELU(),
            nn.Linear(d, 1),
        )

        # 8) Head 6: End-to-End Unified Multi-Horizon Action-Chunk CVAE (`H=16, z_act in R^16`, camera-invariant!)
        self.cvae_ctx = nn.Sequential(
            nn.Linear(3 * d + 3, d),
            nn.GELU(),
            nn.LayerNorm(d),
            ResBlock(d, drop=0.10),
        )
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
        self.q_head = nn.Sequential(nn.Linear(d + 256, d), nn.SiLU(), nn.Linear(d, z_act_dim * 2))
        self.p_head = nn.Sequential(nn.Linear(d, d // 2), nn.SiLU(), nn.Linear(d // 2, z_act_dim * 2))

        self.z_proj = nn.Linear(z_act_dim, d)
        self.dec_blocks = nn.ModuleList([ResBlock(d, drop=0.10) for _ in range(3)])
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

        # 9) Head 7: Goal-Conditioned Reachability Head
        self.reach_head = nn.Sequential(nn.Linear(2 * d + 1, d // 2), nn.GELU(), nn.Linear(d // 2, 1))

        # 10) Head 8: 1-Frame Precision Policy Head (tight frame-exact wall-kicks, leap takeoffs, cap-switch ground-pounds!)
        self.prec_in = nn.Sequential(nn.Linear(3 * d + 3, d), nn.GELU(), nn.LayerNorm(d))
        self.prec_blocks = nn.ModuleList([ResBlock(d, drop=0.08) for _ in range(2)])
        self.prec_ln = nn.LayerNorm(d)
        self.prec_btn = nn.Linear(d, N_BTN)
        self.prec_dir = nn.Linear(d, N_DIR)
        self.prec_mag = nn.Linear(d, N_MAG)
        self.prec_res = nn.Linear(d, 1)

    def _decode_pad_16(self, pads_u32: torch.Tensor) -> torch.Tensor:
        """Decode uint32 pads [...] into 16 normalized floats: 14 button bits + (sx/80, sy/80)."""
        p = pads_u32.long()
        # 14 standard N64 button bits in upper 16 bits
        bits = torch.stack([((p >> (16 + b)) & 1).float() for b in range(14)], dim=-1)
        sx_u = (p >> 8) & 0xFF
        sy_u = p & 0xFF
        sx = torch.where(sx_u >= 128, sx_u - 256, sx_u).float() / 80.0
        sy = torch.where(sy_u >= 128, sy_u - 256, sy_u).float() / 80.0
        return torch.cat([bits, sx.unsqueeze(-1), sy.unsqueeze(-1)], dim=-1)

    def _compute_wall_radar_16(self, s: dict, tri_override: torch.Tensor = None, tm_override: torch.Tensor = None) -> torch.Tensor:
        """Vectorized GPU 16-sector 3D Wall/Ledge/Ramp/Cliff/Ceiling Collision Radar from exact triangles!
        When `tri_override` is passed (BackboneV13-WholeLevelGeo), scans 100% of ALL static+dynamic triangles in the ENTIRE zone!"""
        tri = torch.nan_to_num((tri_override if tri_override is not None else s["tri"]).float(), nan=0.0, posinf=1e4, neginf=-1e4)
        tm = (tm_override if tm_override is not None else s["tm"]).bool()
        B, T = tm.shape
        dev = tri.device
        px_c, py_c, pz_c = self.pos_cols
        m_pos = torch.nan_to_num(s["gf"][:, [px_c, py_c, pz_c]].float(), nan=0.0)   # [B, 3]
        yaw = s["gi"][:, self.yaw_col].float() * ANG2RAD                            # [B]
        sy, cy = torch.sin(yaw)[:, None], torch.cos(yaw)[:, None]

        # Extract v0, v1, v2 and centroid [B, 128, 4, 3] -> [B, 512, 3]
        v0, v1, v2 = tri[:, :, 0:3], tri[:, :, 3:6], tri[:, :, 6:9]
        vc = (v0 + v1 + v2) / 3.0
        pts = torch.stack([v0, v1, v2, vc], dim=2).reshape(B, T * 4, 3)            # [B, 512, 3]
        # Per-triangle min/max Y (tells Mario exact wall top/bottom height!) and normal (nx, ny, nz)
        y_top = torch.maximum(torch.maximum(v0[:, :, 1], v1[:, :, 1]), v2[:, :, 1])[:, :, None].expand(-1, -1, 4).reshape(B, T * 4)
        y_bot = torch.minimum(torch.minimum(v0[:, :, 1], v1[:, :, 1]), v2[:, :, 1])[:, :, None].expand(-1, -1, 4).reshape(B, T * 4)
        nrm = tri[:, :, 9:12][:, :, None, :].expand(-1, -1, 4, -1).reshape(B, T * 4, 3)
        valid = tm[:, :, None].expand(-1, -1, 4).reshape(B, T * 4)

        dp = pts - m_pos[:, None, :]                                                # [B, 512, 3]
        dx, dy, dz = dp[:, :, 0], dp[:, :, 1], dp[:, :, 2]
        fwd = dx * sy + dz * cy
        rgt = dx * cy - dz * sy
        horiz_d = torch.hypot(fwd, rgt).clamp_min(1.0)
        # Sector index 0..15 relative to Mario's forward yaw
        ang = torch.atan2(rgt, fwd)                                                 # [-pi, pi]
        sec = torch.floor(((ang + math.pi / 16.0) % (2.0 * math.pi)) / (2.0 * math.pi / 16.0)).long().clamp(0, 15)

        ny = nrm[:, :, 1]
        # Wall = |ny| < 0.5 AND vertically overlaps Mario's body/jump zone (y_top > mario_y + 20 & y_bot < mario_y + 380)
        is_wall = valid & (ny.abs() < 0.5) & (y_top > m_pos[:, 1:2] + 20.0) & (y_bot < m_pos[:, 1:2] + 380.0) & (horiz_d < 2200.0)
        is_floor = valid & (ny >= 0.5) & (horiz_d < 2200.0)
        is_ceil = valid & (ny <= -0.5) & (dy > 40.0) & (horiz_d < 450.0)

        # Head-on dot product: how directly does the wall face back toward Mario?
        ray_x, ray_z = dx / horiz_d, dz / horiz_d
        headon = -(nrm[:, :, 0] * ray_x + nrm[:, :, 2] * ray_z)                     # +1 = perpendicular hard stop!

        # Aggregate into 16 directional sectors using scatter_reduce (`amin` / `amax`)!
        BIG = 5000.0
        NEG = -5000.0
        w_dist_in = torch.where(is_wall, horiz_d, torch.full_like(horiz_d, BIG))
        w_min_d = torch.full((B, 16), BIG, device=dev).scatter_reduce(1, sec, w_dist_in, reduce="amin", include_self=True)
        has_w = (w_min_d < 2000.0).float()

        # Closest wall properties (weighted/near-wall <= 900u)
        near_w = is_wall & (horiz_d < 900.0)
        w_top_dy = torch.full((B, 16), NEG, device=dev).scatter_reduce(1, sec, torch.where(near_w, y_top - m_pos[:, 1:2], torch.full_like(y_top, NEG)), reduce="amax", include_self=True)
        w_top_dy = torch.where(w_top_dy > -4000.0, w_top_dy, torch.zeros_like(w_top_dy))
        w_bot_dy = torch.full((B, 16), BIG, device=dev).scatter_reduce(1, sec, torch.where(near_w, y_bot - m_pos[:, 1:2], torch.full_like(y_bot, BIG)), reduce="amin", include_self=True)
        w_bot_dy = torch.where(w_bot_dy < 4000.0, w_bot_dy, torch.zeros_like(w_bot_dy))
        w_headon = torch.full((B, 16), -1.0, device=dev).scatter_reduce(1, sec, torch.where(near_w, headon, torch.full_like(headon, -1.0)), reduce="amax", include_self=True)
        w_headon = torch.where(has_w > 0.5, w_headon, torch.zeros_like(w_headon))
        jumpable_ledge = ((has_w > 0.5) & (w_top_dy > 30.0) & (w_top_dy < 310.0)).float()

        # Floor height at near (<420u) and mid (420..1200u) + steepest slope ny + cliff drop detector!
        fl_near = is_floor & (horiz_d < 420.0) & (dy < 450.0)
        fl_mid = is_floor & (horiz_d >= 420.0) & (horiz_d < 1200.0) & (dy < 800.0)
        f_near_dy = torch.full((B, 16), NEG, device=dev).scatter_reduce(1, sec, torch.where(fl_near, dy, torch.full_like(dy, NEG)), reduce="amax", include_self=True)
        has_fl_near = (f_near_dy > -4000.0).float()
        f_near_dy = torch.where(has_fl_near > 0.5, f_near_dy, torch.full_like(f_near_dy, -800.0))

        f_mid_dy = torch.full((B, 16), NEG, device=dev).scatter_reduce(1, sec, torch.where(fl_mid, dy, torch.full_like(dy, NEG)), reduce="amax", include_self=True)
        f_mid_dy = torch.where(f_mid_dy > -4000.0, f_mid_dy, torch.full_like(f_mid_dy, -800.0))

        f_min_ny = torch.full((B, 16), 1.0, device=dev).scatter_reduce(1, sec, torch.where(fl_near | fl_mid, ny, torch.ones_like(ny)), reduce="amin", include_self=True)
        is_cliff = ((has_fl_near < 0.5) | (f_near_dy < -320.0)).float()

        c_dy = torch.full((B, 16), BIG, device=dev).scatter_reduce(1, sec, torch.where(is_ceil, dy, torch.full_like(dy, BIG)), reduce="amin", include_self=True)
        c_dy = torch.where(c_dy < 4000.0, c_dy, torch.full_like(c_dy, 1500.0))

        return torch.stack([
            has_w,
            torch.log1p(w_min_d.clamp(0.0, 2200.0) / 150.0) * 0.5,
            symlog(w_top_dy / 250.0),
            symlog(w_bot_dy / 250.0),
            w_headon,
            jumpable_ledge,
            has_fl_near,
            symlog(f_near_dy / 250.0),
            symlog(f_mid_dy / 350.0),
            f_min_ny,
            is_cliff,
            symlog(c_dy / 300.0),
        ], dim=-1)  # [B, 16, 12]

    def encode_state(self, s: dict, mask_obj=None):
        """Encode 204 RAM tokens + RNG_STREAM [+ ALL_GAME_RAM + 16 Full-Game-Info Temporal History tokens] through Transformer."""
        toks, pm = self.enc.tok(s, mask_obj)
        B = pm.shape[0]
        dev = pm.device
        seed = (s["gi"][:, self.rng_seed_col].long()) & 0xFFFF
        r = self.rng_table[seed]  # [B, 32] in [0, 1)
        ang_r = r[:, :16] * (2.0 * math.pi)
        rng_feat = torch.cat([r, torch.sin(ang_r), torch.cos(ang_r)], dim=-1)  # [B, 64]
        rng_tok = (self.m_rng(rng_feat) + self.rng_type).unsqueeze(1)          # [B, 1, d]

        extra_toks = [rng_tok]
        extra_pm = [torch.zeros(B, 1, dtype=torch.bool, device=dev)]

        if self.use_temporal:
            # 1) Token 206: ALL_GAME_RAM (every single gi[89] + gf[46] + 20 global_timer oscillation harmonics!)
            gi_f = symlog(s["gi"].float() * 0.01)
            gf_f = symlog(torch.nan_to_num(s["gf"].float(), nan=0.0, posinf=1e4, neginf=-1e4) * 0.01)
            gt = s["gi"][:, self.global_timer_col].float().unsqueeze(-1)
            ph = (2.0 * math.pi) * gt / self.timer_periods[None, :]
            allram_in = torch.cat([gi_f, gf_f, torch.sin(ph), torch.cos(ph)], dim=-1)
            allram_tok = (self.m_allram(allram_in) + self.allram_type).unsqueeze(1)
            extra_toks.append(allram_tok)
            extra_pm.append(torch.zeros(B, 1, dtype=torch.bool, device=dev))

            # 2) Tokens 207..222: 16-Step Full-Game-Info + Controller-Input History Stream over time!
            if "hist_gi" in s and s["hist_gi"] is not None:
                h_gi = s["hist_gi"]     # [B, 16, 89]
                h_gf = s["hist_gf"]     # [B, 16, 46]
                h_pad = s["hist_pad"]   # [B, 16]
                h_m = s["hist_m"]       # [B, 16] bool (True = valid)
            else:
                # Fallback if called without history buffer: place current frame at slot 15, mask 0..14
                h_gi = s["gi"].unsqueeze(1).expand(-1, N_HIST, -1)
                h_gf = s["gf"].unsqueeze(1).expand(-1, N_HIST, -1)
                h_pad = s["pad_prev"].unsqueeze(1).expand(-1, N_HIST)
                h_m = torch.zeros(B, N_HIST, dtype=torch.bool, device=dev)
                h_m[:, -1] = True

            # Express historical Mario xyz relative to current frame's Mario xyz for translation invariance!
            h_gf_clean = torch.nan_to_num(h_gf.float(), nan=0.0, posinf=1e4, neginf=-1e4).clone()
            px_c, py_c, pz_c = self.pos_cols
            cur_xyz = torch.nan_to_num(s["gf"][:, [px_c, py_c, pz_c]].float(), nan=0.0)
            h_gf_clean[:, :, px_c] = h_gf_clean[:, :, px_c] - cur_xyz[:, 0:1]
            h_gf_clean[:, :, py_c] = h_gf_clean[:, :, py_c] - cur_xyz[:, 1:2]
            h_gf_clean[:, :, pz_c] = h_gf_clean[:, :, pz_c] - cur_xyz[:, 2:3]

            h_gi_n = symlog(h_gi.float() * 0.01)
            h_gf_n = symlog(h_gf_clean * 0.01)
            h_pad_n = self._decode_pad_16(h_pad)
            # Causal-confusion fix: during training, mask out the 2 most recent pads & apply 40% pad-history dropout
            # so the 1f precision head NEVER lazily copies pad[t-1] and instead uses Mario's physics + collision state!
            if self.training:
                h_pad_n = h_pad_n.clone()
                h_pad_n[:, -2:, :] = 0.0
                drop_p = (torch.rand(B, 1, 1, device=dev) < 0.40).float()
                h_pad_n = h_pad_n * (1.0 - drop_p)
            h_seed = (h_gi[:, :, self.rng_seed_col].long()) & 0xFFFF
            h_r0 = self.rng_table[h_seed, 0:1]  # [B, 16, 1]
            h_lag = torch.linspace(-1.0, 0.0, N_HIST, device=dev).view(1, N_HIST, 1).expand(B, -1, -1)
            h_in = torch.cat([h_gi_n, h_gf_n, h_pad_n, h_r0, h_lag], dim=-1)  # [B, 16, 153]
            h_tok = self.m_hist(h_in) + self.hist_pos[None, :, :] + self.hist_type[None, None, :]
            extra_toks.append(h_tok)
            extra_pm.append(~h_m.bool())

        whole_tri_all = whole_tm_all = None
        if self.use_whole_geo:
            # Fetch 100% of ALL static collision triangles in the current SM64 zone + all 32 dynamic moving-object tris!
            zcode = ((s["gi"][:, self.lvl_col].long().clamp(0, 63)) << 4) | (s["gi"][:, self.area_col].long().clamp(0, 15))
            zidx = self.zone_lut[zcode]
            has_z = zidx >= 0
            safe_z = zidx.clamp_min(0)
            z_t = self.zone_tris[safe_z]                          # [B, MAX_T, 13]
            z_m = self.zone_tmask[safe_z] & has_z[:, None]        # [B, MAX_T]
            # Trim to max active triangle count in this batch (e.g. 886 in WF vs 2976 max!)
            max_active = int(z_m.sum(dim=1).max().item()) if has_z.any() else 1
            max_active = max(1, min(max_active, z_t.shape[1]))
            z_t = z_t[:, :max_active]
            z_m = z_m[:, :max_active]
            # Concatenate the 32 dynamic moving-object triangles from `s["tri"][:, N_STATIC_GEO:]`!
            dyn_t = torch.nan_to_num(s["tri"][:, N_STATIC_GEO:].float(), nan=0.0, posinf=1e4, neginf=-1e4)
            dyn_m = s["tm"][:, N_STATIC_GEO:].bool()
            whole_tri_all = torch.cat([z_t, dyn_t], dim=1)        # [B, max_active + 32, 13]
            whole_tm_all = torch.cat([z_m, dyn_m], dim=1)

            px_c, py_c, pz_c = self.pos_cols
            m_pos = torch.nan_to_num(s["gf"][:, [px_c, py_c, pz_c]].float(), nan=0.0)
            yaw_r = s["gi"][:, self.yaw_col].float() * ANG2RAD
            vx_c, vy_c, vz_c, fv_c, fny_c = self.vel_cols
            gf_c = torch.nan_to_num(s["gf"].float(), nan=0.0)
            m_cond = torch.stack([
                symlog(gf_c[:, vx_c] / 30.0), symlog(gf_c[:, vy_c] / 30.0), symlog(gf_c[:, vz_c] / 30.0),
                symlog(gf_c[:, fv_c] / 30.0), gf_c[:, fny_c],
                (s["gi"][:, self.has_wall_col] > 0).float(),
                torch.sin(yaw_r), torch.cos(yaw_r),
            ], dim=-1)
            wg_tok = self.whole_geo(whole_tri_all, whole_tm_all, m_pos, yaw_r, m_cond)  # [B, 32, d]
            extra_toks.append(wg_tok)
            extra_pm.append(torch.zeros(B, wg_tok.shape[1], dtype=torch.bool, device=dev))

        if self.use_wall_radar:
            rad = self._compute_wall_radar_16(s, whole_tri_all, whole_tm_all)  # [B, 16, 12] — scans 100% of zone tris if whole_geo!
            rad_tok = self.m_radar(rad) + self.radar_pos[None, :, :] + self.radar_type[None, None, :]
            extra_toks.append(rad_tok)
            extra_pm.append(torch.zeros(B, 16, dtype=torch.bool, device=dev))

        toks = torch.cat([toks] + extra_toks, dim=1)
        pm = torch.cat([pm] + extra_pm, dim=1)
        h = self.enc.norm(self.enc.tf(toks, src_key_padding_mask=pm))
        z = self.enc.z(torch.cat([h[:, 0], h[:, 1]], -1))
        return z, h, pm

    def forward_prec1f(self, za, ha_mario, goal_ctx, pbtn):
        h = self.prec_in(torch.cat([za, ha_mario, goal_ctx, pbtn], -1))
        for blk in self.prec_blocks:
            h = blk(h)
        h = self.prec_ln(h)
        return (
            self.prec_btn(h),
            self.prec_dir(h),
            self.prec_mag(h),
            torch.tanh(self.prec_res(h)).squeeze(-1) * (math.pi / N_DIR),
        )

    @torch.no_grad()
    def sample_step1f_from_enc(self, za, ha_mario, yaw_a_s16, goal_ctx, pbtn,
                               temp_btn: float = 0.45, temp_dir: float = 0.45, n_greedy: int = 2):
        """Sample B frame-exact 1-frame controls `(th [B], mg [B], btn [B, 3])` from the Precision Head!"""
        B = za.shape[0]
        lb, ld, lm, dr = self.forward_prec1f(za, ha_mario, goal_ctx, pbtn)
        if temp_btn <= 1e-4:
            b_cls = lb.argmax(-1)
        else:
            b_cls = torch.multinomial(Fn.softmax(lb / temp_btn, -1), 1).squeeze(-1)
        if temp_dir <= 1e-4:
            d_bin = ld.argmax(-1)
            m_bin = lm.argmax(-1)
        else:
            d_bin = torch.multinomial(Fn.softmax(ld / temp_dir, -1), 1).squeeze(-1)
            m_bin = torch.multinomial(Fn.softmax(lm / max(0.4, temp_dir), -1), 1).squeeze(-1)
        if n_greedy > 0:
            ng = min(B, n_greedy)
            b_cls[:ng] = lb[:ng].argmax(-1)
            d_bin[:ng] = ld[:ng].argmax(-1)
            m_bin[:ng] = lm[:ng].argmax(-1)
        th = yaw_a_s16.float() * ANG2RAD + d_bin.float() * (2.0 * math.pi / N_DIR) + dr
        mg = MAG_VALS.to(za.device)[m_bin]
        btn = torch.stack([
            ((b_cls & 1) != 0).float(),
            ((b_cls & 2) != 0).float(),
            ((b_cls & 4) != 0).float(),
        ], dim=-1)
        return th, mg, btn

    def build_goal_ctx(self, mode_id: torch.Tensor, wp_feat: torch.Tensor, far_feat: torch.Tensor,
                       z_g: torch.Tensor, star_id: torch.Tensor,
                       use_wp: torch.Tensor, use_far: torch.Tensor, use_zg: torch.Tensor) -> torch.Tensor:
        """Unified goal conditioning supporting all 4 goal types simultaneously or individually."""
        gw = self.g_wp_proj(wp_feat) * use_wp[:, None]
        gf = self.g_far_proj(far_feat) * use_far[:, None]
        gs = self.g_state_proj(z_g) * use_zg[:, None]
        x = torch.cat([self.mode_emb(mode_id), self.star_emb(star_id.clamp(0, N_MILESTONES - 1)), gw, gf, gs], dim=-1)
        return self.g_fuse(x)

    def distance(self, za: torch.Tensor, zg: torch.Tensor) -> torch.Tensor:
        with torch.autocast("cuda", enabled=False):
            pa = self.phi(za.float()).view(*za.shape[:-1], self.iqe_k, self.iqe_l)
            pg = self.phi(zg.float()).view(*zg.shape[:-1], self.iqe_k, self.iqe_l)
            comp = iqe(pa, pg)
            a = torch.sigmoid(self.iqe_alpha)
            return (a * comp.max(-1).values + (1 - a) * comp.mean(-1)) * torch.exp(self.iqe_scale)

    def distance_star(self, za: torch.Tensor, star_id: torch.Tensor) -> torch.Tensor:
        with torch.autocast("cuda", enabled=False):
            pa = self.phi(za.float()).view(*za.shape[:-1], self.iqe_k, self.iqe_l)
            pg = self.star_phi(star_id.clamp(0, N_MILESTONES - 1)).view(*star_id.shape, self.iqe_k, self.iqe_l)
            comp = iqe(pa, pg)
            a = torch.sigmoid(self.iqe_alpha)
            return (a * comp.max(-1).values + (1 - a) * comp.mean(-1)) * torch.exp(self.iqe_scale)

    def forward_dynamics(self, za, ha, k_idx, pads_u32, pmask):
        from sm64bb.model import pad_fields
        pb, sx, sy = pad_fields(pads_u32)
        px = torch.cat([pb, (sx.float() / 64.0).unsqueeze(-1), (sy.float() / 64.0).unsqueeze(-1)], -1)
        pt = self.pad_in(px) * pmask.unsqueeze(-1).to(px.dtype)  # [B, 64, d//2]
        pf = self.dyn_conv(pt.transpose(1, 2))                   # [B, 2*d]
        ctx = self.dyn_fuse(torch.cat([za, pf, self.k_emb(k_idx)], -1))
        dm = self.dyn_mario(ctx)
        ho = ha[:, OBJ_START:OBJ_START + 64]
        do = self.dyn_obj(torch.cat([ho, ctx[:, None, :].expand(-1, ho.shape[1], -1)], -1))
        return dm, do

    def predict_subgoal(self, za, goal_ctx, h_sub_idx):
        o = self.sub_head(torch.cat([za, goal_ctx, self.sub_h_emb(h_sub_idx)], -1)).float()
        logit = o[:, :SUB_M]
        mu = o[:, SUB_M:SUB_M + 3 * SUB_M].view(-1, SUB_M, 3)
        ls = o[:, SUB_M + 3 * SUB_M:SUB_M + 6 * SUB_M].view(-1, SUB_M, 3).clamp(-5.0, 2.0)
        z_chg = o[:, -1]
        return logit, mu, ls, z_chg

    def predict_obj_pointer(self, za, ha, pma, goal_ctx):
        ho = ha[:, OBJ_START:OBJ_START + 64]
        q = torch.cat([za, goal_ctx], -1)[:, None, :].expand(-1, ho.shape[1], -1)
        lg = self.obj_ptr(torch.cat([ho, q], -1))[..., 0].float()
        return lg.masked_fill(pma[:, OBJ_START:OBJ_START + 64], float("-inf"))

    def decode_chunk(self, ctx, z_act):
        B = ctx.shape[0]
        h = ctx + self.z_proj(z_act)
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

    def forward_cvae(self, za, ha_mario, goal_ctx, pbtn, tb_seq, td_seq, tm_seq):
        ctx = self.cvae_ctx(torch.cat([za, ha_mario, goal_ctx, pbtn], -1))
        ae = torch.cat([self.enc_btn(tb_seq), self.enc_dir(td_seq), self.enc_mag(tm_seq)], -1).transpose(1, 2)
        af = self.enc_conv(ae)
        qm, qlv = self.q_head(torch.cat([ctx, af], -1)).chunk(2, -1)
        qlv = qlv.clamp(-6.0, 2.0)
        z_act = qm + torch.exp(0.5 * qlv) * torch.randn_like(qm)
        pm, plv = self.p_head(ctx).chunk(2, -1)
        plv = plv.clamp(-6.0, 2.0)
        lb, ld, lm, dr = self.decode_chunk(ctx, z_act)
        return lb, ld, lm, dr, qm, qlv, pm, plv

    @torch.no_grad()
    def sample_chunks_from_enc(self, za, ha_mario, yaw_a_s16, goal_ctx, pbtn,
                               z_scale: float = 1.2, temp_btn: float = 0.38, temp_dir: float = 0.38,
                               n_mean_first: int = 2):
        """Sample B coherent H=16 world-frame chunks directly off backbone encoding `(za, ha_mario)`!"""
        B = za.shape[0]
        ctx = self.cvae_ctx(torch.cat([za, ha_mario, goal_ctx, pbtn], -1))
        pm, plv = self.p_head(ctx).chunk(2, -1)
        pstd = torch.exp(0.5 * plv.clamp(-6.0, 2.0))
        scales = torch.linspace(0.5, 1.8, B, device=za.device)[:, None] * z_scale
        z_act = pm + pstd * scales * torch.randn_like(pm)
        if n_mean_first > 0:
            z_act[:min(n_mean_first, B)] = pm[:min(n_mean_first, B)]
        lb, ld, lm, dr = self.decode_chunk(ctx, z_act)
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
        n_clean = min(B, max(n_mean_first, 6))
        b_cls[:n_clean] = lb[:n_clean].argmax(-1)
        d_bin[:n_clean] = ld[:n_clean].argmax(-1)
        m_bin[:n_clean] = lm[:n_clean].argmax(-1)

        mario_yaw0 = (yaw_a_s16.float() * ANG2RAD)[:, None]
        rel_ang = d_bin.float() * (2.0 * math.pi / N_DIR) + dr
        th = mario_yaw0 + rel_ang
        mg = MAG_VALS.to(za.device)[m_bin]
        btn = torch.stack([
            ((b_cls & 1) != 0).float(),
            ((b_cls & 2) != 0).float(),
            ((b_cls & 4) != 0).float(),
        ], dim=-1)
        return th, mg, btn


class V8Corpus:
    """Fast multi-movie full-RAM corpus (strictly keeps every future/goal/chunk inside its own movie!)."""

    def __init__(self, shard_specs: list, sch: Schema, include_hist: bool = False):
        """shard_specs: list of (dir_path, sampling_weight)."""
        self.sch = sch
        self.include_hist = include_hist
        self.shards = []
        self.weights = []
        self.zones = {}
        self.zone_cent = {}
        G, Fc = sch.gi, sch.gf

        for dpath, w in shard_specs:
            s0 = os.path.join(dpath, "s0")
            if not os.path.isdir(s0):
                continue
            sh = Shard(s0, sch)
            # Load zones
            for zf in glob.glob(os.path.join(dpath, "zones", "*.f32")):
                lv, ar = map(int, os.path.basename(zf)[:-4].split("_"))
                t = np.fromfile(zf, np.float32).reshape(-1, sch.n_tri)
                if len(t) > len(self.zones.get((lv, ar), ())):
                    self.zones[(lv, ar)] = t
            # Precompute lightweight per-shard arrays for zero-cost indexing!
            gi, gf = sh.gi, sh.gf
            pos = np.stack([gf[:, Fc["pos_x"]], gf[:, Fc["pos_y"]], gf[:, Fc["pos_z"]]], -1)
            ctrl = (gi[:, G["controllable"]] == 1) & (gi[:, G["play_mode"]] == 0) & (gi[:, G["level"]] > 2)
            # Precompute decoded world-frame actions for ALL frames in this shard (1-frame exact!)
            pads_cur = sh.pads[:, 3]  # pad that produced frame i -> action FROM i is pads_cur[i+1]!
            cam_rad = gi[:, G["cam_yaw"]].astype(np.float32) * ANG2RAD
            yaw_rad = gi[:, G["yaw"]].astype(np.float32) * ANG2RAD
            _, sx_r, sy_r = E.unpack_pads(pads_cur)
            sx_f, sy_f = sx_r.astype(np.float32), sy_r.astype(np.float32)
            xp = np.where(sx_f >= 8.0, sx_f - 6.0, np.where(sx_f <= -8.0, sx_f + 6.0, 0.0))
            yp = np.where(sy_f >= 8.0, sy_f - 6.0, np.where(sy_f <= -8.0, sy_f + 6.0, 0.0))
            r = np.hypot(xp, yp)
            mag = np.clip((r / 64.0) ** 2, 0.0, 1.0)
            # Note: pad at i+1 was executed under camera yaw at frame i!
            cam_prev = np.empty_like(cam_rad)
            cam_prev[0] = cam_rad[0]
            cam_prev[1:] = cam_rad[:-1]
            th_w = np.arctan2(xp, -yp) + cam_prev
            btn_cls = (
                ((pads_cur >> 16) & E.A_BTN != 0).astype(np.uint8)
                + 2 * ((pads_cur >> 16) & E.B_BTN != 0).astype(np.uint8)
                + 4 * ((pads_cur >> 16) & E.Z_BTN != 0).astype(np.uint8)
            )
            m_vals = MAG_VALS.numpy()
            m_bin = np.abs(mag[:, None] - m_vals[None, :]).argmin(axis=-1).astype(np.uint8)

            # Precompute next milestone (star, key, or cap switch) within 1500 frames!
            N = sh.n
            next_ms = np.full(N, NO_STAR_ID, dtype=np.int32)
            next_ms_dt = np.full(N, -1, dtype=np.int32)
            cs = np.stack([gi[:, G[f"cs{k}"]] for k in range(25)], -1)
            flags = gi[:, G["save_flags"]].astype(np.int64)
            keys = gi[:, G["keys"]].astype(np.int64)
            # Scan milestone events where any star bit, key, or cap switch flips 0 -> 1 (strictly within SAME episode!)
            ep_ids = sh.meta[:, 0]
            same_ep = (ep_ids[1:] == ep_ids[:-1])
            ms_events = []
            # Course stars (course 1..25, bits 0..6)
            dcs = np.where(same_ep[:, None], (cs[1:] & ~cs[:-1]) & 0x7F, 0)
            ri, ci = np.nonzero(dcs)
            for t, c in zip(ri + 1, ci):
                m = int(dcs[t - 1, c])
                for b in range(7):
                    if (m >> b) & 1:
                        ms_events.append((int(t), (int(c) + 1) * 8 + b))
            # Castle secret stars (save_flags bits 24..30 -> course 0)
            df = np.where(same_ep, flags[1:] & ~flags[:-1], 0)
            for t in np.nonzero(df)[0] + 1:
                m = int(df[t - 1])
                for b in range(7):
                    if (m >> (24 + b)) & 1:
                        ms_events.append((int(t), b))
                for bi, bit in enumerate(SAVE_CAP_BITS):
                    if (m >> bit) & 1:
                        ms_events.append((int(t), N_GOALS + bi))
            # Keys
            for t in np.nonzero(same_ep & (keys[1:] > keys[:-1]))[0] + 1:
                ms_events.append((int(t), KEY_GOAL + min(2, int(keys[t]))))
            ms_events.sort()
            last_t = 0
            for t_ev, ms_id in ms_events:
                # Never assign a milestone backwards across an episode boundary!
                ep_ev = ep_ids[t_ev]
                lo = max(last_t, t_ev - 1500)
                while lo < t_ev and ep_ids[lo] != ep_ev:
                    lo += 1
                if t_ev > lo:
                    next_ms[lo:t_ev] = ms_id
                    next_ms_dt[lo:t_ev] = t_ev - np.arange(lo, t_ev, dtype=np.int32)
                last_t = max(last_t, t_ev)

            # Precompute per-episode start & end index so multi-trajectory 1f shards NEVER bleed across episodes!
            ep_ids = sh.meta[:, 0]
            ep_start = np.zeros(N, dtype=np.int64)
            ep_end = np.full(N, N - 1, dtype=np.int64)
            chgs = np.flatnonzero(ep_ids[1:] != ep_ids[:-1])
            if len(chgs) > 0:
                starts = np.concatenate([[0], chgs + 1])
                ends = np.concatenate([chgs, [N - 1]])
                for s_e, e_e in zip(starts, ends):
                    ep_start[s_e:e_e + 1] = s_e
                    ep_end[s_e:e_e + 1] = e_e

            # Valid anchor indices: controllable frames with at least 64 frames remaining in the SAME episode!
            valid = np.flatnonzero(ctrl & ((ep_end - np.arange(N, dtype=np.int64)) >= 68))
            # Compute detour/climb/holding importance weights (2.5x on detours, climbs, holding, milestone approach!)
            p0 = pos[valid]
            p16 = pos[np.minimum(valid + 16, ep_end[valid])]
            p150 = pos[np.minimum(valid + 150, ep_end[valid])]
            d_imm = p16[:, [0, 2]] - p0[:, [0, 2]]
            d_far = p150[:, [0, 2]] - p0[:, [0, 2]]
            cos_dev = (d_imm * d_far).sum(-1) / np.maximum(np.linalg.norm(d_imm, axis=-1) * np.linalg.norm(d_far, axis=-1), 1e-3)
            is_hi = (
                ((np.linalg.norm(d_imm, axis=-1) > 100.0) & (np.linalg.norm(d_far, axis=-1) > 400.0) & (cos_dev < 0.85))
                | ((p150[:, 1] - p0[:, 1]) > 140.0)
                | (gi[valid, G["holding"]] > 0)
                | (gi[valid, G["floor_is_obj"]] > 0)
                | ((next_ms_dt[valid] > 0) & (next_ms_dt[valid] < 180))
            )
            vw = np.where(is_hi, 2.5, 1.0).astype(np.float64)
            vw /= vw.sum()

            # Precompute level+area change boundaries so distant goals stay inside-level when possible, or tag zone_change!
            za_code = (gi[:, G["level"]].astype(np.int32) << 4) | gi[:, G["area"]].astype(np.int32)

            self.shards.append(dict(
                name=os.path.basename(dpath), sh=sh, pos=pos, za_code=za_code, ep_start=ep_start, ep_end=ep_end,
                pads_cur=pads_cur, yaw_rad=yaw_rad, th_w=th_w, btn_cls=btn_cls, m_bin=m_bin,
                next_ms=next_ms, next_ms_dt=next_ms_dt, valid=valid, vw=vw,
                stars=gi[:, G["stars"]].astype(np.int32),
                events=sh.meta[:, 3].astype(np.int64),
            ))
            self.weights.append(w)
            print(f"  [V8Corpus] {os.path.basename(dpath):18s}: {N:7,d} frames | {len(valid):7,d} ctrl anchors | {len(ms_events):3d} milestones", flush=True)

        self.weights = np.array(self.weights, dtype=np.float64)
        self.weights /= self.weights.sum()
        self.zone_cent = {k: (t[:, 0:3] + t[:, 3:6] + t[:, 6:9]) / 3.0 for k, t in self.zones.items()}

    def read_states(self, sh_rec: dict, idx: np.ndarray, goal_pos: np.ndarray = None) -> dict:
        sh = sh_rec["sh"]
        sch = self.sch
        B = len(idx)
        oi = np.zeros((B, sch.max_obj, sch.n_oi), np.int32)
        of = np.zeros((B, sch.max_obj, sch.n_of), np.float32)
        om = np.zeros((B, sch.max_obj), bool)
        tri = np.zeros((B, N_GEO, sch.n_tri), np.float32)
        tm = np.zeros((B, N_GEO), bool)
        G = sch.gi
        gi_b = sh.gi[idx]
        gf_b = sh.gf[idx]
        pos_b = sh_rec["pos"][idx]
        for b, i in enumerate(idx):
            a_o, n_o = int(sh.ooff[i]), int(sh.on[i])
            if n_o > 0:
                oi[b, :n_o] = sh.oi[a_o:a_o + n_o]
                of[b, :n_o] = sh.of[a_o:a_o + n_o]
                om[b, :n_o] = True
            key = (int(gi_b[b, G["level"]]), int(gi_b[b, G["area"]]))
            t = self.zones.get(key)
            if t is not None and len(t):
                c = self.zone_cent[key]
                p = pos_b[b]
                d = np.linalg.norm(c - p, axis=1)
                chosen = []
                if goal_pos is not None and np.isfinite(goal_pos[b]).all():
                    seg = goal_pos[b] - p
                    L = float(np.linalg.norm(seg))
                    if L > 60.0:
                        u = seg / L
                        tpar = np.clip((c - p) @ u, 0.0, min(L, 3500.0))
                        ds = np.linalg.norm(c - p - tpar[:, None] * u, axis=1) + 0.1 * tpar
                        k = min(GOAL_GEO, len(t))
                        chosen = np.argpartition(ds, k - 1)[:k]
                        d = d.copy()
                        d[chosen] = np.inf
                rest = min(N_STATIC_GEO - len(chosen), len(t) - len(chosen))
                near = np.argpartition(d, rest - 1)[:rest] if rest > 0 else np.zeros(0, np.int64)
                sel = np.concatenate([np.asarray(chosen, np.int64), near])
                tri[b, :len(sel)] = t[sel]
                tm[b, :len(sel)] = True
            a_t, n_t = int(sh.toff[i]), int(sh.tn[i])
            if n_t > 0:
                n_t = min(n_t, N_GEO - N_STATIC_GEO)
                tri[b, N_STATIC_GEO:N_STATIC_GEO + n_t] = sh.tri[a_t:a_t + n_t]
                tm[b, N_STATIC_GEO:N_STATIC_GEO + n_t] = True
        out = dict(
            gi=gi_b, gf=gf_b, pad_prev=sh.pads[idx, 3].astype(np.int64),
            oi=oi, of=of, om=om, tri=tri, tm=tm,
        )
        if self.include_hist:
            # Extract exact 16-frame Full-Game-Info + Controller-Input History (t-15 .. t) within same episode!
            lags = np.arange(-N_HIST + 1, 1, dtype=np.int64)[None, :]  # [1, 16]: -15 .. 0
            h_idx_raw = idx[:, None] + lags
            ep_lo = sh_rec["ep_start"][idx][:, None]
            h_m = h_idx_raw >= ep_lo
            h_idx = np.clip(h_idx_raw, ep_lo, sh.n - 1)
            out["hist_gi"] = sh.gi[h_idx]
            out["hist_gf"] = sh.gf[h_idx]
            out["hist_pad"] = sh.pads[h_idx, 3].astype(np.int64)
            out["hist_m"] = h_m
        return out

    def sample_batch(self, B: int, rng: np.random.Generator) -> dict:
        """Build a full multi-head batch across all shards (strictly intra-movie futures up to 600f!)."""
        sch = self.sch
        Oi, Of, G = sch.oi, sch.of, sch.gi
        # Pick shard per sample proportional to shard weights, group by shard for fast slicing
        s_ids = rng.choice(len(self.shards), size=B, p=self.weights)
        step_ang = 2.0 * math.pi / N_DIR

        # Preallocate batch outputs
        sa_parts, sb_parts, sg_parts = [], [], []
        k_idx_all = np.zeros(B, np.int64)
        k_val_all = np.zeros(B, np.int64)
        pads64_all = np.zeros((B, 64), np.uint32)
        pmask64_all = np.zeros((B, 64), bool)
        ev_all = np.zeros((B, len(KS), N_EVENTS), np.float32)
        obj_d_all = np.zeros((B, sch.max_obj, 3), np.float32)
        obj_alive_all = np.zeros((B, sch.max_obj), np.float32)
        obj_dm_all = np.zeros((B, sch.max_obj), bool)

        # Multi-horizon goals, subgoals, object pointer, CVAE chunks, reachability!
        dist_all = np.zeros(B, np.float32)
        star_id_all = np.full(B, NO_STAR_ID, np.int64)
        star_dt_all = np.zeros(B, np.float32)
        star_m_all = np.zeros(B, bool)
        mode_all = np.zeros(B, np.int64)
        wps_all = np.zeros((B, 4, 3), np.float32)
        far_goal_all = np.zeros((B, 3), np.float32)
        pbtn_all = np.zeros((B, 3), np.float32)
        tb_all = np.zeros((B, H_CHUNK), np.int64)
        td_all = np.zeros((B, H_CHUNK), np.int64)
        tm_all = np.zeros((B, H_CHUNK), np.int64)
        tr_all = np.zeros((B, H_CHUNK), np.float32)

        sub_h_idx_all = np.zeros(B, np.int64)
        sub_dp_all = np.zeros((B, 3), np.float32)
        sub_zone_all = np.zeros(B, np.float32)
        sub_m_all = np.zeros(B, bool)
        obj_ptr_tgt_all = np.full(B, -1, np.int64)

        reach_bud_all = np.zeros(B, np.float32)
        reach_lbl_all = np.zeros(B, np.float32)

        out_pos = 0
        for si in range(len(self.shards)):
            cnt = int((s_ids == si).sum())
            if cnt == 0:
                continue
            rec = self.shards[si]
            N = rec["sh"].n
            # Mix 50% uniform + 50% detour/climb/milestone weighted anchors
            n_u = cnt // 2
            a_idx = np.concatenate([
                rec["valid"][rng.integers(0, len(rec["valid"]), size=n_u)],
                rng.choice(rec["valid"], size=cnt - n_u, p=rec["vw"]),
            ])

            ep_lim = rec["ep_end"][a_idx]
            # 1) k-step forward dynamics future b (k in {4, 16, 64})
            ki = rng.integers(0, len(KS), size=cnt)
            kv = np.array([KS[j] for j in ki], dtype=np.int64)
            b_idx = np.minimum(a_idx + kv, ep_lim)

            # 2) Multi-horizon goal g & mode selection:
            #    20% Mode 0 (dense 4-wp tracking +4,10,18,32f)
            #    25% Mode 1 (mid-range single goal 48..160f)
            #    35% Mode 2 (LONG-HORIZON 160..600f single goal!)
            #    20% Mode 3 (pure two-tower GOAL_STATE z_g + GOAL_STAR_ID, horizon 48..600f!)
            u_mode = rng.random(cnt)
            modes = np.where(u_mode < 0.20, 0, np.where(u_mode < 0.45, 1, np.where(u_mode < 0.80, 2, 3)))
            g_delta = np.where(
                modes == 0, rng.integers(32, 96, size=cnt),
                np.where(modes == 1, rng.integers(48, 161, size=cnt),
                         np.where(modes == 2, rng.integers(160, 601, size=cnt),
                                  rng.integers(48, 601, size=cnt)))
            )
            g_idx = np.minimum(a_idx + g_delta, ep_lim)
            # If goal crosses into a different zone, snap far_goal to last frame in same zone for spatial modes 0/1/2 (while keeping g_idx for cross-zone IQE!)
            za_a = rec["za_code"][a_idx]
            same_z = (rec["za_code"][g_idx] == za_a)
            far_idx = g_idx.copy()
            for j in np.flatnonzero(~same_z):
                # Find last frame in same zone before g_idx[j]
                seg_z = rec["za_code"][a_idx[j]:g_idx[j] + 1]
                chg = np.flatnonzero(seg_z != za_a[j])
                if len(chg) > 0:
                    far_idx[j] = a_idx[j] + max(1, int(chg[0]) - 1)
            far_pos = rec["pos"][far_idx]

            # Read full RAM states for a, b, g (passing far_pos for a so 24 static tris aim toward the distant goal!)
            sa = self.read_states(rec, a_idx, goal_pos=far_pos)
            sb = self.read_states(rec, b_idx)
            sg = self.read_states(rec, g_idx)
            sa_parts.append(sa); sb_parts.append(sb); sg_parts.append(sg)

            sl = slice(out_pos, out_pos + cnt)
            k_idx_all[sl] = ki
            k_val_all[sl] = kv
            dist_all[sl] = np.maximum(1.0, (g_idx - a_idx).astype(np.float32))
            mode_all[sl] = modes
            far_goal_all[sl] = far_pos

            # Dense 4 waypoints (+4, +10, +18, +32f, clamped inside same zone)
            for oi, off in enumerate((4, 10, 18, 32)):
                wi = np.minimum(a_idx + off, N - 1)
                wi = np.where(rec["za_code"][wi] == za_a, wi, far_idx)
                wps_all[sl, oi] = rec["pos"][wi]

            # Prev button & 16-frame action chunk targets (relative to Mario yaw at a_idx!)
            pp = rec["pads_cur"][a_idx]
            pbtn_all[sl, 0] = ((pp >> 16) & E.A_BTN != 0).astype(np.float32)
            pbtn_all[sl, 1] = ((pp >> 16) & E.B_BTN != 0).astype(np.float32)
            pbtn_all[sl, 2] = ((pp >> 16) & E.Z_BTN != 0).astype(np.float32)

            t_grid = np.minimum(a_idx[:, None] + np.arange(1, H_CHUNK + 1)[None, :], N - 1)
            tb_all[sl] = rec["btn_cls"][t_grid]
            tm_all[sl] = rec["m_bin"][t_grid]
            rel_m = (rec["th_w"][t_grid] - rec["yaw_rad"][a_idx][:, None] + math.pi) % (2.0 * math.pi) - math.pi
            rel_pos = rel_m % (2.0 * math.pi)
            td = np.round(rel_pos / step_ang).astype(np.int64) % N_DIR
            tr = ((rel_pos - td * step_ang + math.pi) % (2.0 * math.pi) - math.pi).astype(np.float32)
            td_all[sl] = td
            tr_all[sl] = tr

            # 64-frame pad sequence & multi-horizon events for forward dynamics + events heads
            for j in range(cnt):
                ai = int(a_idx[j])
                kjj = int(kv[j])
                end_p = min(ai + 1 + kjj, N)
                L_p = end_p - (ai + 1)
                pads64_all[out_pos + j, :L_p] = rec["pads_cur"][ai + 1:end_p]
                pmask64_all[out_pos + j, :L_p] = True
                for hi, hk in enumerate(KS):
                    acc = int(np.bitwise_or.reduce(rec["events"][ai + 1:min(ai + 1 + hk, N)]))
                    for eb in range(N_EVENTS):
                        if (acc >> eb) & 1:
                            ev_all[out_pos + j, hi, eb] = 1.0

                # Match objects between sa[j] and sb[j] by (slot, bhv) for 64-object dynamics!
                om_a, om_b = sa["om"][j], sb["om"][j]
                if om_a.any():
                    slots_a = sa["oi"][j, :, Oi["slot"]]
                    bhv_a = sa["oi"][j, :, Oi["bhv"]]
                    pos_oa = sa["of"][j][:, [Of["pos_x"], Of["pos_y"], Of["pos_z"]]]
                    map_b = {}
                    for ob in np.flatnonzero(om_b):
                        map_b[(int(sb["oi"][j, ob, Oi["slot"]]), int(sb["oi"][j, ob, Oi["bhv"]]))] = int(ob)
                    for oa in np.flatnonzero(om_a):
                        obj_dm_all[out_pos + j, oa] = True
                        ob = map_b.get((int(slots_a[oa]), int(bhv_a[oa])))
                        if ob is not None:
                            pos_ob = sb["of"][j, ob][[Of["pos_x"], Of["pos_y"], Of["pos_z"]]]
                            obj_d_all[out_pos + j, oa] = pos_ob - pos_oa[oa]
                            obj_alive_all[out_pos + j, oa] = 1.0

                # Object pointer target: which of the 64 visible objects at `a` does Mario get closest to / hold / stand on / defeat in next 96f?
                if om_a.any():
                    # Check Mario's trajectory over next 96 frames (sampled every 8 frames) against object positions at a
                    fut_i = np.minimum(ai + np.arange(8, 104, 8), N - 1)
                    fut_i = fut_i[rec["za_code"][fut_i] == za_a[j]]
                    if len(fut_i) > 0:
                        m_traj = rec["pos"][fut_i]  # [T, 3]
                        o_valid = np.flatnonzero(om_a)
                        o_pos = sa["of"][j, o_valid][:, [Of["pos_x"], Of["pos_y"], Of["pos_z"]]]  # [M, 3]
                        # Check if Mario held a new slot or stood on an object or touched within 140u
                        h_slots = rec["sh"].gi[fut_i, G["held_slot"]]
                        h_act = rec["sh"].gi[fut_i, G["holding"]]
                        picked_o = -1
                        if (h_act > 0).any():
                            hs0 = int(h_slots[np.flatnonzero(h_act > 0)[0]])
                            m_s = np.flatnonzero(sa["oi"][j, o_valid, Oi["slot"]] == hs0)
                            if len(m_s) > 0:
                                picked_o = int(o_valid[m_s[0]])
                        if picked_o < 0:
                            dmat = np.linalg.norm(m_traj[:, None, :] - o_pos[None, :, :], axis=-1)  # [T, M]
                            min_o = dmat.min(axis=0)
                            best_m = int(np.argmin(min_o))
                            if min_o[best_m] < 160.0:
                                picked_o = int(o_valid[best_m])
                        obj_ptr_tgt_all[out_pos + j] = picked_o

            # Next milestone (star/key/cap-switch)
            ms_id = rec["next_ms"][a_idx]
            ms_dt = rec["next_ms_dt"][a_idx]
            has_ms = (ms_dt > 0)
            star_id_all[sl] = np.where(has_ms, ms_id, NO_STAR_ID)
            star_dt_all[sl] = np.where(has_ms, ms_dt.astype(np.float32), 0.0)
            star_m_all[sl] = has_ms

            # Long-horizon subgoal target: pick an intermediate horizon H_sub in {32, 64, 150, 300} strictly < goal delta!
            for j in range(cnt):
                gd = int(g_idx[j] - a_idx[j])
                avail_h = [hi for hi, hh in enumerate(SUB_HORIZONS) if hh < gd]
                if avail_h:
                    hi = avail_h[int(rng.integers(len(avail_h)))]
                    si_sub = min(int(a_idx[j]) + SUB_HORIZONS[hi], N - 1)
                    sub_h_idx_all[out_pos + j] = hi
                    sub_dp_all[out_pos + j] = rec["pos"][si_sub] - rec["pos"][a_idx[j]]
                    sub_zone_all[out_pos + j] = float(rec["za_code"][si_sub] != za_a[j])
                    sub_m_all[out_pos + j] = True

            # Reachability head: 50% positive (budget >= 1.15 * dist), 50% negative (budget <= 0.45 * dist)!
            pos_r = rng.random(cnt) < 0.5
            d_loc = np.maximum(1.0, (g_idx - a_idx).astype(np.float32))
            reach_bud_all[sl] = np.where(
                pos_r,
                d_loc * rng.uniform(1.1, 2.2, size=cnt),
                d_loc * rng.uniform(0.15, 0.48, size=cnt),
            ).astype(np.float32)
            reach_lbl_all[sl] = pos_r.astype(np.float32)

            out_pos += cnt

        def cat_d(parts):
            return {k: np.concatenate([p[k] for p in parts], axis=0) for k in parts[0].keys()}

        return dict(
            a=cat_d(sa_parts), b=cat_d(sb_parts), g=cat_d(sg_parts),
            k_idx=k_idx_all, k_val=k_val_all, pads64=pads64_all, pmask64=pmask64_all,
            ev=ev_all, obj_d=obj_d_all, obj_alive=obj_alive_all, obj_dm=obj_dm_all,
            dist=dist_all, star_id=star_id_all, star_dt=star_dt_all, star_m=star_m_all,
            mode=mode_all, wps=wps_all, far_goal=far_goal_all, pbtn=pbtn_all,
            tb=tb_all, td=td_all, tm=tm_all, tr=tr_all,
            sub_h_idx=sub_h_idx_all, sub_dp=sub_dp_all, sub_zone=sub_zone_all, sub_m=sub_m_all,
            obj_ptr=obj_ptr_tgt_all, reach_bud=reach_bud_all, reach_lbl=reach_lbl_all,
        )


class V8Stream(IterableDataset):
    def __init__(self, corpus: V8Corpus, batch: int, seed: int = 42):
        self.corpus, self.batch, self.seed = corpus, batch, seed

    def __iter__(self):
        wi = torch.utils.data.get_worker_info()
        rng = np.random.default_rng(self.seed * 1000 + (wi.id if wi else 0))
        while True:
            yield self.corpus.sample_batch(self.batch, rng)


def keep_numpy(x):
    return x


def to_dev(x, dev):
    if isinstance(x, dict):
        return {k: to_dev(v, dev) for k, v in x.items()}
    return torch.from_numpy(np.asarray(x)).to(dev, non_blocking=True)


def compute_all_heads(model: BackboneV8, sch: Schema, bt: dict, mask_rate: float, beta_kl: float, train: bool = True):
    """Unified end-to-end forward + loss across ALL 8 heads on the shared BackboneV8!
    Respects `bt['is_expert']` (when present):
      - Offline / physics / representation heads (dynamics, 64-obj dynamics, masked-obj, events, IQE expectile, reachability)
        train on ALL data (RRT trees, HER off-road self-play, t1, WR TASes)!
      - Policy / imitation heads (CVAE, 1f Precision, Subgoal, Object Pointer) train STRICTLY on fast expert data
        (`is_expert == True`: human WR TASes, fast120_v3, RL winners) so slow RRT/random data NEVER degrades policy speed!"""
    sa, sb, sg = bt["a"], bt["b"], bt["g"]
    B = len(bt["k_idx"])
    dev = bt["k_idx"].device
    G, Fc = sch.gi, sch.gf
    is_exp = bt["is_expert"] if "is_expert" in bt else torch.ones(B, dtype=torch.bool, device=dev)

    # Single batched Transformer pass across (a, b_masked, g) = 3*B states!
    om_b = sb["om"]
    mask_obj = (torch.rand(om_b.shape, device=dev) < mask_rate) & om_b if train else torch.zeros_like(om_b)
    no_mask = torch.zeros_like(om_b)
    s_keys = [k for k in STATE_KEYS + TEMP_STATE_KEYS if k in sa]
    all_s = {k: torch.cat([sa[k], sb[k], sg[k]], 0) for k in s_keys}
    z_all, h_all, pm_all = model.encode_state(all_s, torch.cat([no_mask, mask_obj, no_mask], 0))
    za, zb, zg = z_all[:B], z_all[B:2 * B], z_all[2 * B:]
    ha, hb = h_all[:B], h_all[B:2 * B]
    pma = pm_all[:B]
    ha_mario = ha[:, 1]  # MARIO token!

    # Build unified goal_ctx across all 4 modes!
    pos_a = torch.stack([sa["gf"][:, Fc["pos_x"]], sa["gf"][:, Fc["pos_y"]], sa["gf"][:, Fc["pos_z"]]], -1)
    yaw_a = sa["gi"][:, G["yaw"]]
    wp_f = dense_wp_vec(pos_a, yaw_a, bt["wps"])
    far_f = mario_goal_vec(pos_a, yaw_a, bt["far_goal"])
    mode = bt["mode"]
    use_wp = (mode == 0).float()
    use_far = ((mode == 1) | (mode == 2)).float()
    use_zg = (mode == 3).float()
    star_in = torch.where((mode == 3) | ((mode == 2) & bt["star_m"]), bt["star_id"], torch.full_like(bt["star_id"], NO_STAR_ID))
    goal_ctx = model.build_goal_ctx(mode, wp_f, far_f, zg.detach(), star_in, use_wp, use_far, use_zg)

    L = {}
    M = {}

    # --- Head 1: Forward Dynamics (Mario + 64 Objects) ---
    pb = torch.stack([sb["gf"][:, Fc["pos_x"]], sb["gf"][:, Fc["pos_y"]], sb["gf"][:, Fc["pos_z"]]], -1)
    va = torch.stack([sa["gf"][:, Fc["vel_x"]], sa["gf"][:, Fc["vel_y"]], sa["gf"][:, Fc["vel_z"]]], -1)
    vb = torch.stack([sb["gf"][:, Fc["vel_x"]], sb["gf"][:, Fc["vel_y"]], sb["gf"][:, Fc["vel_z"]]], -1)
    dyaw = (sb["gi"][:, G["yaw"]] - sa["gi"][:, G["yaw"]]).float() * ANG2RAD
    mt = torch.cat([
        symlog((pb - pos_a) / 50.0), symlog((vb - va) / 10.0),
        symlog((sb["gf"][:, Fc["fwd_vel"]] - sa["gf"][:, Fc["fwd_vel"]]) / 10.0).unsqueeze(-1),
        torch.sin(dyaw).unsqueeze(-1), torch.cos(dyaw).unsqueeze(-1),
        ((sb["gi"][:, G["health"]] - sa["gi"][:, G["health"]]).float() / 256.0).unsqueeze(-1),
        symlog((sb["gi"][:, G["coins"]] - sa["gi"][:, G["coins"]]).float()).unsqueeze(-1),
        (sb["gi"][:, G["stars"]] - sa["gi"][:, G["stars"]]).float().unsqueeze(-1),
    ], -1)
    aid = u32(sb["gi"][:, G["action"]]) & 0x1FF
    dm, do = model.forward_dynamics(za, ha, bt["k_idx"], bt["pads64"], bt["pmask64"])
    L["dyn_mario"] = Fn.huber_loss(dm[:, :12].float(), mt, delta=1.0)
    L["dyn_act"] = 0.4 * Fn.cross_entropy(dm[:, 12:].float(), aid)
    om_d = bt["obj_dm"]
    if om_d.any():
        L["dyn_obj"] = 0.6 * Fn.huber_loss(do[..., :3].float()[om_d], symlog(bt["obj_d"][om_d] / 50.0), delta=1.0)
        L["dyn_alive"] = 0.3 * Fn.binary_cross_entropy_with_logits(do[..., 3].float()[om_d], bt["obj_alive"][om_d])
    M["dyn_act_acc"] = float((dm[:, 12:].argmax(-1) == aid).float().mean())

    # --- Head 2: Masked Object Prediction ---
    if mask_obj.any():
        mo = model.mask_out(hb[:, OBJ_START:OBJ_START + 64]).float()
        Oi, Of = sch.oi, sch.of
        nb = sch.n_bhv
        bhv = sb["oi"][..., Oi["bhv"]].long().clamp(0, nb - 1)
        rel_o = sb["of"][..., [Of["pos_x"], Of["pos_y"], Of["pos_z"]]] - pb[:, None]
        vel_o = sb["of"][..., [Of["vel_x"], Of["vel_y"], Of["vel_z"]]]
        oact = sb["oi"][..., Oi["action"]].long().clamp(0, 63)
        L["masked"] = 0.4 * (
            Fn.cross_entropy(mo[..., :nb][mask_obj], bhv[mask_obj])
            + Fn.huber_loss(mo[..., nb:nb + 3][mask_obj], symlog(rel_o[mask_obj] / 1000.0))
            + Fn.huber_loss(mo[..., nb + 3:nb + 6][mask_obj], symlog(vel_o[mask_obj] / 10.0))
            + 0.5 * Fn.cross_entropy(mo[..., nb + 6:][mask_obj], oact[mask_obj])
        )

    # --- Head 3: Multi-Horizon Events ---
    ev_lg = model.events_head(za).float().view(B, len(KS), N_EVENTS)
    L["events"] = 0.8 * Fn.binary_cross_entropy_with_logits(ev_lg, bt["ev"])

    # --- Head 3b: Explicit Collision / Wall-Hit / Hard-Stop Auxiliary Prediction (ALL 5.33M snaps!) ---
    if getattr(model, "use_wall_radar", False):
        c_lg = model.coll_head(torch.cat([za, model.k_emb(bt["k_idx"])], dim=-1)).float()
        fut_wall = (sb["gi"][:, G["has_wall"]] > 0).float()
        fut_wk = (sb["gi"][:, G["wall_kick_timer"]] > 0).float()
        fut_stall = ((sb["gf"][:, Fc["fwd_vel"]].abs() < 6.0) & (sb["gi"][:, G["controllable"]] == 1)).float()
        c_tgt = torch.stack([fut_wall, fut_wk, fut_stall], dim=-1)
        L["coll_aux"] = 0.5 * Fn.binary_cross_entropy_with_logits(c_lg, c_tgt)

    # --- Head 4: IQE Quasimetric Distance (Expectile: tight tau=0.5 on expert, upper-bound tau=0.2 on non-expert RRT/HER!) ---
    d_pred = model.distance(za, zg)
    u_iqe = torch.log1p(bt["dist"]) - torch.log1p(d_pred)
    tau_iqe = torch.where(is_exp, 0.5, 0.2)
    L["iqe_dist"] = 1.2 * (torch.abs(tau_iqe - (u_iqe < 0).float()) * (u_iqe ** 2)).mean()
    d_rand = model.distance(za, zg.roll(1, 0))
    L["iqe_qrl"] = 0.1 * Fn.relu(math.log1p(900.0) - torch.log1p(d_rand)).mean()
    if bt["star_m"].any():
        ds = model.distance_star(za[bt["star_m"]], bt["star_id"][bt["star_m"]])
        L["iqe_star"] = 0.6 * Fn.smooth_l1_loss(torch.log1p(ds), torch.log1p(bt["star_dt"][bt["star_m"]]))
    M["iqe_rel_err"] = float((torch.log1p(d_pred.detach()) - torch.log1p(bt["dist"])).abs().mean())

    # --- Head 5: Multi-Horizon Subgoal Mixture + Object Pointer (EXPERT ONLY — never imitate slow RRT detours!) ---
    sub_exp = bt["sub_m"] & is_exp
    if sub_exp.any():
        sm = sub_exp
        slg, smu, sls, sz = model.predict_subgoal(za[sm], goal_ctx[sm], bt["sub_h_idx"][sm])
        same_z = (bt["sub_zone"][sm] < 0.5)
        loss_z = 0.25 * Fn.binary_cross_entropy_with_logits(sz, bt["sub_zone"][sm])
        if same_z.any():
            y_sub = symlog(bt["sub_dp"][sm][same_z] / 1000.0)[:, None]
            comp = -0.5 * (((y_sub - smu[same_z]) / sls[same_z].exp()) ** 2 + 2.0 * sls[same_z] + math.log(2.0 * math.pi)).sum(-1)
            nll_sub = -torch.logsumexp(Fn.log_softmax(slg[same_z], -1) + comp, -1)
            L["subgoal"] = 0.25 * nll_sub.mean() + loss_z
            best_mu = smu[same_z].gather(1, slg[same_z].argmax(-1)[:, None, None].expand(-1, 1, 3))[:, 0]
            M["sub_err_u"] = float((unsymlog_t(best_mu.detach()) * 1000.0 - bt["sub_dp"][sm][same_z]).norm(dim=-1).mean())
        else:
            L["subgoal"] = loss_z

    has_ptr = (bt["obj_ptr"] >= 0) & is_exp
    if has_ptr.any():
        plg = model.predict_obj_pointer(za[has_ptr], ha[has_ptr], pma[has_ptr], goal_ctx[has_ptr])
        L["obj_ptr"] = 0.35 * Fn.cross_entropy(plg, bt["obj_ptr"][has_ptr])
        M["obj_ptr_acc"] = float((plg.argmax(-1) == bt["obj_ptr"][has_ptr]).float().mean())

    # --- Head 6: End-to-End Unified Multi-Horizon Action-Chunk CVAE (EXPERT ONLY — zero slow RRT/random imitation!) ---
    if is_exp.any():
        lb, ld, lm, dr, qm, qlv, pm, plv = model.forward_cvae(
            za[is_exp], ha_mario[is_exp], goal_ctx[is_exp], bt["pbtn"][is_exp],
            bt["tb"][is_exp], bt["td"][is_exp], bt["tm"][is_exp],
        )
        tb_e, td_e, tm_e, tr_e = bt["tb"][is_exp], bt["td"][is_exp], bt["tm"][is_exp], bt["tr"][is_exp]
        # 2.5x wall/hard-stop/steep-slope importance weight so policy masters wall-detours, wall-kicks & collision recovery!
        is_wall_ctx = (
            (sa["gi"][is_exp, G["has_wall"]] > 0)
            | (sa["gi"][is_exp, G["wall_kick_timer"]] > 0)
            | (sa["gf"][is_exp, Fc["floor_ny"]] < 0.85)
            | (sa["gf"][is_exp, Fc["fwd_vel"]].abs() < 8.0)
        ).float()
        w_ctx = 1.0 + 1.5 * is_wall_ctx  # [B_exp]
        loss_b = (Fn.cross_entropy(lb.float().reshape(-1, N_BTN), tb_e.reshape(-1), reduction="none").view_as(tb_e).mean(-1) * w_ctx).mean()
        mov = (tm_e > 0).float()
        loss_d = (Fn.cross_entropy(ld.float().reshape(-1, N_DIR), td_e.reshape(-1), reduction="none").view_as(mov) * mov * w_ctx[:, None]).sum() / (mov * w_ctx[:, None]).sum().clamp_min(1.0)
        loss_m = (Fn.cross_entropy(lm.float().reshape(-1, N_MAG), tm_e.reshape(-1), reduction="none").view_as(tm_e).mean(-1) * w_ctx).mean()
        loss_r = (Fn.smooth_l1_loss(dr.float(), tr_e, reduction="none") * mov * w_ctx[:, None]).sum() / (mov * w_ctx[:, None]).sum().clamp_min(1.0)
        kl = 0.5 * (plv.float() - qlv.float() + (torch.exp(qlv.float()) + (qm.float() - pm.float()) ** 2) / torch.exp(plv.float()) - 1.0).sum(dim=-1).mean()
        L["cvae_act"] = 1.4 * loss_b + 1.1 * loss_d + 0.5 * loss_m + 1.5 * loss_r + beta_kl * kl
        M["cvae_kl"] = float(kl.detach())
        M["cvae_rec_btn"] = float((lb.argmax(-1) == tb_e).float().mean())
        df_d = (ld.argmax(-1) - td_e).abs()
        df_d = torch.minimum(df_d, N_DIR - df_d)
        M["cvae_rec_dir11"] = float(((df_d <= 1) | (tm_e == 0)).float().mean())
    else:
        M["cvae_kl"] = 0.0

    # --- Head 7: Reachability (ALL data — RRT + HER + Expert!) ---
    rl = model.reach_head(torch.cat([za, goal_ctx, torch.log1p(bt["reach_bud"]).unsqueeze(-1)], -1)).squeeze(-1).float()
    L["reach"] = 0.4 * Fn.binary_cross_entropy_with_logits(rl, bt["reach_lbl"])
    M["reach_acc"] = float(((rl > 0) == (bt["reach_lbl"] > 0.5)).float().mean())

    # --- Head 8: 1-Frame Precision Policy Head (EXPERT ONLY!) ---
    if is_exp.any():
        pb0, pd0, pm0, pr0 = model.forward_prec1f(za[is_exp], ha_mario[is_exp], goal_ctx[is_exp], bt["pbtn"][is_exp])
        tb0, td0, tm0, tr0 = bt["tb"][is_exp, 0], bt["td"][is_exp, 0], bt["tm"][is_exp, 0], bt["tr"][is_exp, 0]
        pb_e = bt["pbtn"][is_exp]
        pbtn_cls = (pb_e[:, 0] > 0.5).long() + 2 * (pb_e[:, 1] > 0.5).long() + 4 * (pb_e[:, 2] > 0.5).long()
        is_edge = (tb0 != pbtn_cls).float()
        bw = 1.0 + 2.0 * is_edge
        lp_b = (Fn.cross_entropy(pb0.float(), tb0, reduction="none") * bw).mean()
        mov0 = (tm0 > 0).float()
        lp_d = (Fn.cross_entropy(pd0.float(), td0, reduction="none") * mov0).sum() / mov0.sum().clamp_min(1.0)
        lp_m = Fn.cross_entropy(pm0.float(), tm0)
        lp_r = (Fn.smooth_l1_loss(pr0.float(), tr0, reduction="none") * mov0).sum() / mov0.sum().clamp_min(1.0)
        L["prec1f"] = 0.8 * lp_b + 0.6 * lp_d + 0.3 * lp_m + 0.8 * lp_r
        M["prec1f_btn"] = float((pb0.argmax(-1) == tb0).float().mean())
        if is_edge.sum() > 0:
            M["prec1f_edge"] = float(((pb0.argmax(-1) == tb0).float() * is_edge).sum() / is_edge.sum())

    total = sum(L.values())
    return total, {k: float(v.detach()) for k, v in L.items()}, M


@torch.no_grad()
def eval_held_out(model: BackboneV8, sch: Schema, va_corpus: V8Corpus, dev: torch.device, n_batches: int = 8, B: int = 96):
    """Evaluate ALL 7 heads + Prior-Bo12 Chunk Recall across Dense(32f), Mid(48-160f), AND Long(160-600f) on strictly held-out 70-star!"""
    model.eval()
    rng = np.random.default_rng(999)
    agg = {}
    bo12_by_mode = {m: [] for m in range(N_GOAL_MODES)}
    bo12_btn_all = []
    G, Fc = sch.gi, sch.gf

    for _ in range(n_batches):
        bt = to_dev(va_corpus.sample_batch(B, rng), dev)
        with torch.autocast("cuda", torch.bfloat16):
            _, losses, metrics = compute_all_heads(model, sch, bt, mask_rate=0.0, beta_kl=0.04, train=False)
            # Also evaluate Prior-only Best-of-12 Chunk Recall per mode (real test-time generation without encoder!)
            sa, sg = bt["a"], bt["g"]
            za, ha, _ = model.encode_state(sa)
            zg, _, _ = model.encode_state(sg)
            pos_a = torch.stack([sa["gf"][:, Fc["pos_x"]], sa["gf"][:, Fc["pos_y"]], sa["gf"][:, Fc["pos_z"]]], -1)
            yaw_a = sa["gi"][:, G["yaw"]]
            wp_f = dense_wp_vec(pos_a, yaw_a, bt["wps"])
            far_f = mario_goal_vec(pos_a, yaw_a, bt["far_goal"])
            mode = bt["mode"]
            star_in = torch.where((mode == 3) | ((mode == 2) & bt["star_m"]), bt["star_id"], torch.full_like(bt["star_id"], NO_STAR_ID))
            g_ctx = model.build_goal_ctx(mode, wp_f, far_f, zg, star_in, (mode == 0).float(), ((mode == 1) | (mode == 2)).float(), (mode == 3).float())
            ctx = model.cvae_ctx(torch.cat([za, ha[:, 1], g_ctx, bt["pbtn"]], -1))
            pm, plv = model.p_head(ctx).chunk(2, -1)
            pstd = torch.exp(0.5 * plv.clamp(-6.0, 2.0))
            best_b = torch.zeros(B, device=dev)
            best_d = torch.zeros(B, device=dev)
            for ks in range(12):
                zk = pm if ks == 0 else (pm + pstd * 1.15 * torch.randn_like(pm))
                lbk, ldk, _, _ = model.decode_chunk(ctx, zk)
                ab = (lbk.argmax(-1) == bt["tb"]).float().mean(dim=-1)
                dk = (ldk.argmax(-1) - bt["td"]).abs()
                dk = torch.minimum(dk, N_DIR - dk)
                ad = ((dk <= 1) | (bt["tm"] == 0)).float().mean(dim=-1)
                best_b = torch.maximum(best_b, ab)
                best_d = torch.maximum(best_d, ad)
            bo12_btn_all.append(float(best_b.mean()))
            for m in range(N_GOAL_MODES):
                mm = (mode == m)
                if mm.any():
                    bo12_by_mode[m].append(float(best_d[mm].mean()))
        for k, v in {**losses, **metrics}.items():
            agg.setdefault(k, []).append(v)

    out = {k: float(np.mean(v)) for k, v in agg.items()}
    out["bo12_btn"] = float(np.mean(bo12_btn_all))
    out["bo12_dir_dense32"] = float(np.mean(bo12_by_mode[0])) if bo12_by_mode[0] else 0.0
    out["bo12_dir_mid160"] = float(np.mean(bo12_by_mode[1])) if bo12_by_mode[1] else 0.0
    out["bo12_dir_far600"] = float(np.mean(bo12_by_mode[2])) if bo12_by_mode[2] else 0.0
    out["bo12_dir_state_star"] = float(np.mean(bo12_by_mode[3])) if bo12_by_mode[3] else 0.0
    model.train()
    return out


class HistoryRingBuffer:
    """Fast [K, N_HIST=16] rolling ring buffer of full (gi[89], gf[46], pad) frames for live BackboneV11-Temporal rollouts!"""

    def __init__(self, K: int, n_gi: int, n_gf: int, n_hist: int = N_HIST):
        self.K = K
        self.n_hist = n_hist
        self.gi = np.zeros((K, n_hist, n_gi), dtype=np.int32)
        self.gf = np.zeros((K, n_hist, n_gf), dtype=np.float32)
        self.pad = np.zeros((K, n_hist), dtype=np.int64)
        self.mask = np.zeros((K, n_hist), dtype=bool)

    def push_step(self, gi_row: np.ndarray, gf_row: np.ndarray, pad_row: np.ndarray):
        """Append 1 new frame `[K, n_gi]`, `[K, n_gf]`, `[K]` into the rolling window."""
        self.gi[:, :-1] = self.gi[:, 1:]
        self.gf[:, :-1] = self.gf[:, 1:]
        self.pad[:, :-1] = self.pad[:, 1:]
        self.mask[:, :-1] = self.mask[:, 1:]
        self.gi[:, -1] = gi_row
        self.gf[:, -1] = gf_row
        self.pad[:, -1] = pad_row
        self.mask[:, -1] = True

    def push_chunk(self, I_sub: np.ndarray, F_sub: np.ndarray, pads_sub: np.ndarray):
        """Append up to `n_hist` frames from a `[K, T, ...]` rollout chunk."""
        T = I_sub.shape[1]
        take = min(T, self.n_hist)
        I_t = I_sub[:, -take:]
        F_t = F_sub[:, -take:]
        P_t = pads_sub[:, -take:].astype(np.int64)
        if take >= self.n_hist:
            self.gi[:] = I_t
            self.gf[:] = F_t
            self.pad[:] = P_t
            self.mask[:] = True
        else:
            keep = self.n_hist - take
            self.gi[:, :keep] = self.gi[:, take:]
            self.gf[:, :keep] = self.gf[:, take:]
            self.pad[:, :keep] = self.pad[:, take:]
            self.mask[:, :keep] = self.mask[:, take:]
            self.gi[:, keep:] = I_t
            self.gf[:, keep:] = F_t
            self.pad[:, keep:] = P_t
            self.mask[:, keep:] = True

    def reorder(self, src_idx):
        self.gi = self.gi[src_idx].copy()
        self.gf = self.gf[src_idx].copy()
        self.pad = self.pad[src_idx].copy()
        self.mask = self.mask[src_idx].copy()

    def attach(self, s_np: dict) -> dict:
        out = dict(s_np)
        out["hist_gi"] = self.gi
        out["hist_gf"] = self.gf
        out["hist_pad"] = self.pad
        out["hist_m"] = self.mask
        return out


def load_backbone_v8(ckpt_path: str, dev: torch.device):
    sch = Schema()
    ck = torch.load(ckpt_path, map_location=dev, weights_only=False)
    cfg = ck["cfg"]
    m = BackboneV8(sch, d=cfg["d"], layers=cfg["layers"], heads=cfg["heads"],
                   iqe_k=cfg.get("iqe_k", 16), iqe_l=cfg.get("iqe_l", 32),
                   z_act_dim=cfg.get("z_act_dim", Z_DIM), H=cfg.get("H", H_CHUNK),
                   use_temporal=cfg.get("use_temporal", False),
                   use_wall_radar=cfg.get("use_wall_radar", False),
                   use_whole_geo=cfg.get("use_whole_geo", False),
                   use_geo_v2=cfg.get("use_geo_v2", False)).to(dev)
    m.load_state_dict(ck["model"], strict=False)
    m.eval()
    return m, sch, ck


def train(args):
    dev = torch.device("cuda")
    torch.backends.cuda.matmul.allow_tf32 = True
    torch.backends.cudnn.benchmark = True

    sch = Schema()
    data_root = os.path.join(BACKBONE_DIR, "data")
    print("=== Loading Full-RAM V8 Multi-Source Corpus (64 Objects + 128 Tris EVERY FRAME; HOLDING OUT 70-star!) ===", flush=True)
    tr_corpus = V8Corpus([
        (os.path.join(data_root, "tas120"), 0.26),          # 2026 120-star WR TAS
        (os.path.join(data_root, "v8/tas_2012"), 0.24),     # 2012 120-star WR TAS
        (os.path.join(data_root, "v8/tas_rikku"), 0.22),    # Rikku 120-star WR TAS
        (os.path.join(data_root, "v8/run_t1"), 0.22),       # Autonomous obrrt2 120-star (wall detours/ramps/platforms!)
        (os.path.join(data_root, "v8/run_fast120_v3"), 0.06),
    ], sch)
    va_corpus = V8Corpus([
        (os.path.join(data_root, "v8/held_70star"), 1.0),   # STRICTLY HELD-OUT!
    ], sch)
    # Share zone meshes cleanly
    va_corpus.zones.update({k: v for k, v in tr_corpus.zones.items() if k not in va_corpus.zones})
    va_corpus.zone_cent = {k: (t[:, 0:3] + t[:, 3:6] + t[:, 6:9]) / 3.0 for k, t in va_corpus.zones.items()}

    model = BackboneV8(sch, d=args.d, layers=args.layers, heads=args.heads).to(dev)
    if args.init and os.path.exists(args.init):
        ck_init = torch.load(args.init, map_location=dev, weights_only=False)
        miss, unexp = model.load_state_dict(ck_init["model"], strict=False)
        print(f"[BackboneV8] Warm-started from {args.init} (step={ck_init.get('step')} | new params={len(miss)}, unexp={len(unexp)})", flush=True)
    n_params = sum(p.numel() for p in model.parameters())
    print(f"[BackboneV8] Params={n_params/1e6:.2f}M (d={args.d}, L={args.layers}, heads={args.heads}, 8 heads, 64-Obj + 128-Tri + 32-RNG)", flush=True)

    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=2e-4)
    def lr_fn(step):
        if step < args.warmup:
            return (step + 1) / max(1, args.warmup)
        p = (step - args.warmup) / max(1, args.steps - args.warmup)
        return 0.05 + 0.95 * 0.5 * (1.0 + math.cos(math.pi * p))
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lr_fn)

    loader = DataLoader(
        V8Stream(tr_corpus, args.batch, seed=42),
        batch_size=None, collate_fn=keep_numpy, num_workers=args.workers, prefetch_factor=2, pin_memory=False,
    )
    it_loader = iter(loader)

    t0 = time.time()
    best_score = -1.0
    best_m = {}
    with mlf.start_run("taswm-backbone-v8", f"backbone_v8_d{args.d}_L{args.layers}_600f", vars(args)):
        model.train()
        for step in range(1, args.steps + 1):
            bt = to_dev(next(it_loader), dev)
            beta_kl = args.beta * min(1.0, step / 400.0)
            with torch.autocast("cuda", torch.bfloat16):
                loss, losses, metrics = compute_all_heads(model, sch, bt, mask_rate=0.15, beta_kl=beta_kl, train=True)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            opt.step()
            sched.step()

            if step % 100 == 0:
                dt = time.time() - t0
                print(
                    f"  tr {step:4d}/{args.steps} ({dt:5.1f}s, {step/dt:4.1f}it/s) loss={float(loss.detach()):.2f} "
                    f"dynAct={100*metrics['dyn_act_acc']:.1f}% ptr={100*metrics.get('obj_ptr_acc',0):.1f}% "
                    f"subErr={metrics.get('sub_err_u',0):.0f}u p1f={100*metrics.get('prec1f_btn',0):.1f}%/{100*metrics.get('prec1f_edge',0):.1f}% kl={metrics['cvae_kl']:.1f}",
                    flush=True,
                )

            if step % args.eval_every == 0 or step == args.steps:
                mv = eval_held_out(model, sch, va_corpus, dev, n_batches=8, B=args.batch)
                dt = time.time() - t0
                score = (
                    mv["bo12_btn"] + mv["bo12_dir_dense32"] + mv["bo12_dir_mid160"]
                    + 1.5 * mv["bo12_dir_far600"] + mv["bo12_dir_state_star"]
                    + 0.6 * mv.get("prec1f_btn", 0.0) + 0.5 * mv.get("prec1f_edge", 0.0)
                    + 0.4 * mv.get("obj_ptr_acc", 0.0) - 0.3 * mv["iqe_rel_err"]
                )
                print(
                    f"  [HELD-70star @ {step:4d}, {dt:5.1f}s] Bo12: btn={100*mv['bo12_btn']:.1f}% | "
                    f"dense32={100*mv['bo12_dir_dense32']:.1f}% mid160={100*mv['bo12_dir_mid160']:.1f}% "
                    f"FAR600={100*mv['bo12_dir_far600']:.1f}% state/star={100*mv['bo12_dir_state_star']:.1f}% | "
                    f"p1f={100*mv.get('prec1f_btn',0):.1f}%/edge={100*mv.get('prec1f_edge',0):.1f}% "
                    f"ptr={100*mv.get('obj_ptr_acc',0):.1f}% subErr={mv.get('sub_err_u',0):.0f}u reach={100*mv['reach_acc']:.1f}%",
                    flush=True,
                )
                mlf.log_metrics({f"held_{k}": v for k, v in mv.items()}, step=step)
                if score > best_score:
                    best_score = score
                    best_m = mv
                    torch.save(dict(
                        cfg=dict(d=args.d, layers=args.layers, heads=args.heads, iqe_k=16, iqe_l=32, z_act_dim=Z_DIM, H=H_CHUNK),
                        model=model.state_dict(),
                        metrics=mv,
                        step=step,
                    ), args.out)
        mlf.log_metrics({f"best_held_{k}": v for k, v in best_m.items()})
        print(f"[BackboneV8 DONE] Saved best checkpoint -> {args.out} ({time.time()-t0:.1f}s)", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(E.CKPT_DIR, "backbone_v8.pt"))
    ap.add_argument("--init", default="", help="Optional warm-start checkpoint (strict=False)")
    ap.add_argument("--d", type=int, default=384)
    ap.add_argument("--layers", type=int, default=8)
    ap.add_argument("--heads", type=int, default=8)
    ap.add_argument("--batch", type=int, default=96)
    ap.add_argument("--steps", type=int, default=3200)
    ap.add_argument("--warmup", type=int, default=200)
    ap.add_argument("--eval-every", type=int, default=400)
    ap.add_argument("--lr", type=float, default=6e-4)
    ap.add_argument("--beta", type=float, default=0.04)
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    train(args)


if __name__ == "__main__":
    main()
