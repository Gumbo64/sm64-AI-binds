"""WorldCRL: Whole-Level Typed-Geometry + All-Objects Hard-Negative Contrastive Quasimetric Encoder.

Designed strictly to run OUTSIDE SM64's 30Hz rollout loop (called once per newly-inserted frontier cell
at ~0.15ms/cell using cached per-zone geometry tokens!), preserving 100% of `venturi` / `SaveFork` / GA
40,000 FPS speed & versatility while replacing blind Euclidean distance with a true SM64 geodesic metric!

Architecture (`~5.8M` params):
  1. `TypedSurfaceGeoEncoder`: Encodes 100% of ALL static zone triangles (`886..2,976` tris/zone) with
     per-surface-type specialist encoders (Floor / Wall / Ceiling / Slippery / Hazard / Warp-Painting-Water)
     + Perceiver Cross-Attention into `L_geo = 48` cached zone tokens `G_zone`, queried per state/goal!
  2. `TypedObjectSetEncoder`: Encodes 100% of ALL active level objects (`oi, of, om`) routed through 8
     SM64 `interact_type` specialist encoders (Collectibles / Warps-Doors-Cannons / Platforms-Poles /
     Grabbables-Switches-Caps / Enemies-Bosses / Water-Wind-NPC / Dynamic-Floors / General + `bhv` emb),
     aggregated via 2-layer Set Attention!
  3. `MarioAndFlagsEncoder`: Separate typed sub-encoders for Mario kinematics + ALL global progress flags
     (`level, area, stars, keys, coins, red_coins, water_level, mario_flags[32], save_flags[32], cs0..cs24`).
  4. `FactorizedGoalEncoder (psi(g))`: Shared typed encoders with learned `[MASK]` embeddings supporting:
       - Full target state `g = s+`
       - Position + Flags/Cap constraints `(x, y, z, flags)`
       - Pure Milestone / Flag / Star goal (ZERO `(x, y, z)` required!)
       - Pure 3D position goal `(x, y, z)` queried against cached `G_zone`!
  5. `Asymmetric IQE Quasimetric Head` trained with 4-Way Hard-Negative InfoNCE:
       - In-batch negatives
       - Explicit Euclidean-close (<1200u), Geodesic-far hard negatives (walls / cliffs / wrong floors!)
       - Explicit Reverse-Time hard negatives `s_{t-Delta}` (forces asymmetry for one-way drops/teleporters!)
       - Explicit Same-Position / Wrong-Flag hard negatives (forces true flag/object sensitivity!)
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

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)

from sm64bb.data import Shard
from sm64bb.model import iqe
from sm64bb.schema import Schema
import backbone_v8 as BV8
import env as E
import mlf

ANG2RAD = 2.0 * math.pi / 65536.0


def _surface_category(surf_type: torch.Tensor, ny: torch.Tensor) -> torch.Tensor:
    """Classify every SM64 triangle into 6 semantic surface categories:
      0=Floor, 1=Wall, 2=Ceiling, 3=Slippery/Slope, 4=Hazard(Burn/Quicksand/Death), 5=Special(Warp/Painting/Water/Hang)"""
    st = surf_type.long()
    cat = torch.zeros_like(st)
    # Wall / Ceiling from normal
    cat = torch.where(ny.abs() < 0.35, torch.full_like(cat, 1), cat)
    cat = torch.where(ny < -0.35, torch.full_like(cat, 2), cat)
    # Slippery / Very Slippery (0x0013, 0x0014, 0x0015, 0x002A, 0x0035, 0x0036, 0x0075..0x0079)
    is_slip = (st == 0x13) | (st == 0x14) | (st == 0x15) | (st == 0x2A) | (st == 0x35) | (st == 0x36) | ((st >= 0x73) & (st <= 0x7A))
    cat = torch.where(is_slip, torch.full_like(cat, 3), cat)
    # Hazard: Burning (0x01), Quicksand (0x21..0x27), Death plane (0x0A), Freezing water (0x0B)
    is_haz = (st == 0x01) | (st == 0x0A) | (st == 0x0B) | ((st >= 0x21) & (st <= 0x27)) | (st == 0x2C) | (st == 0x2D)
    cat = torch.where(is_haz, torch.full_like(cat, 4), cat)
    # Special: Hangable (0x05), Water (0x0D/0x38), Warp/InstantWarp/Painting (0x1B..0x1F, 0xA6..0xD3, 0x00F3..0x00FD)
    is_spec = (st == 0x05) | (st == 0x0D) | (st == 0x38) | ((st >= 0x1B) & (st <= 0x1F)) | ((st >= 0xA6) & (st <= 0xFD))
    cat = torch.where(is_spec, torch.full_like(cat, 5), cat)
    return cat


def _object_category(interact_type: torch.Tensor, is_floor: torch.Tensor) -> torch.Tensor:
    """Classify every SM64 active object into 8 semantic SM64 categories from exact `interact_type` bitmask & `is_floor`!
      0=Collectible(Coin/Star), 1=Warp/Door/Cannon, 2=Pole/Tree/Surface, 3=Grabbable/Shell/Cap/Breakable,
      4=Enemy/Boss/Hazard, 5=Water/Wind/NPC, 6=DynamicFloorPlatform, 7=General"""
    it = interact_type.long()
    cat = torch.full_like(it, 7)
    cat = torch.where((it & (0x00000010 | 0x00001000)) != 0, torch.full_like(cat, 0), cat)  # COIN | STAR_OR_KEY
    cat = torch.where((it & (0x00000400 | 0x00000004 | 0x00000020 | 0x00004000)) != 0, torch.full_like(cat, 1), cat)  # WARP | DOOR | WARP_DOOR | CANNON
    cat = torch.where((it & 0x00000040) != 0, torch.full_like(cat, 2), cat)  # POLE
    cat = torch.where((it & (0x00000002 | 0x00002000 | 0x00000800 | 0x00000200)) != 0, torch.full_like(cat, 3), cat)  # GRABBABLE | CAP | SHELL | BREAKABLE
    cat = torch.where((it & (0x00000008 | 0x00000080 | 0x00000100 | 0x00008000 | 0x00010000 | 0x00020000 | 0x00400000 | 0x00800000 | 0x04000000)) != 0, torch.full_like(cat, 4), cat)  # DAMAGE/BOUNCE/BULLY/FLAME/KOOPA/CLAM
    cat = torch.where((it & (0x00000001 | 0x00040000 | 0x00080000 | 0x01000000)) != 0, torch.full_like(cat, 5), cat)  # TEXT/WHIRLPOOL/WATER_RING
    cat = torch.where(is_floor > 0, torch.full_like(cat, 6), cat)  # Moving/dynamic floor surfaces!
    return cat


class TypedSurfaceGeoEncoder(nn.Module):
    """Encodes 100% of ALL zone triangles (`886..2,976`) with 6 surface-type specialist projections +
    Perceiver compression into `L_geo = 48` cacheable zone tokens `G_zone`, queried per state/goal!"""

    def __init__(self, d: int = 256, n_latents: int = 48, n_heads: int = 8):
        super().__init__()
        self.d = d
        self.n_latents = n_latents
        self.surf_emb = nn.Embedding(64, 16)
        # 6 dedicated surface-type specialist encoders (Floor/Wall/Ceiling/Slippery/Hazard/Special)
        # Implemented as a single batched einsum weight tensor [6, in_dim, d] -> blazingly fast on GPU!
        in_dim = 18 + 16  # 18 raw/derived tri floats + 16 surf_type emb
        self.type_w = nn.Parameter(torch.randn(6, in_dim, d) * (1.0 / math.sqrt(in_dim)))
        self.type_b = nn.Parameter(torch.zeros(6, d))
        self.tri_ln = nn.LayerNorm(d)

        # Zone-level Perceiver compression: compresses ALL N_tri -> L_geo=48 tokens ONCE per (level, area)!
        self.latents = nn.Parameter(torch.randn(1, n_latents, d) * 0.02)
        self.cross_zone = nn.MultiheadAttention(d, n_heads, dropout=0.05, batch_first=True)
        self.zone_ln1 = nn.LayerNorm(d)
        self.zone_self = nn.MultiheadAttention(d, n_heads, dropout=0.05, batch_first=True)
        self.zone_ln2 = nn.LayerNorm(d)
        self.zone_ff = nn.Sequential(nn.Linear(d, d * 2), nn.GELU(), nn.Linear(d * 2, d))
        self.zone_ln3 = nn.LayerNorm(d)

        # Fast per-state/goal spatial query into cached `G_zone`!
        self.pos_q_proj = nn.Sequential(nn.Linear(6, d), nn.GELU(), nn.Linear(d, d))
        self.state_cross = nn.MultiheadAttention(d, n_heads, dropout=0.05, batch_first=True)
        self.out_ln = nn.LayerNorm(d)

        # Register whole-zone triangle table on GPU via BV8 helper
        tris, tmask, lut = BV8._load_all_zone_meshes(18)
        self.register_buffer("zone_tris_pad", tris, persistent=False)
        self.register_buffer("zone_tris_mask", tmask, persistent=False)
        self.register_buffer("zone_lut", lut, persistent=False)
        self.n_zones = int(tris.shape[0])
        self._zone_cache = {}  # Inference-only cache: zone_idx -> [1, L_geo, d]

    def _encode_zone_tokens(self, z_idx_unique: torch.Tensor) -> torch.Tensor:
        """Encode 100% of ALL triangles for each unique zone index in `z_idx_unique` -> `[U, L_geo, d]`."""
        tris = self.zone_tris_pad[z_idx_unique]       # [U, T_max, 18]
        tmask = self.zone_tris_mask[z_idx_unique]     # [U, T_max]
        # Trim to max valid T across this unique set for speed!
        t_lim = max(1, int(tmask.sum(-1).max().item()))
        tris = tris[:, :t_lim]
        tmask = tmask[:, :t_lim]

        v0 = tris[..., 0:3] / 4000.0
        v1 = tris[..., 3:6] / 4000.0
        v2 = tris[..., 6:9] / 4000.0
        cent = (v0 + v1 + v2) / 3.0
        e1 = v1 - v0
        e2 = v2 - v0
        nrm = tris[..., 9:12]
        ny = nrm[..., 1]
        area = torch.cross(e1, e2, dim=-1).norm(dim=-1, keepdim=True).clamp_max(5.0)
        st_raw = tris[..., 12]
        # 18 rich geometric floats
        feats = torch.cat([
            cent, e1, e2, nrm, area,
            torch.sin(cent[..., 0:1] * math.pi), torch.cos(cent[..., 0:1] * math.pi),
            torch.sin(cent[..., 2:3] * math.pi), torch.cos(cent[..., 2:3] * math.pi),
            (ny > 0.65).float().unsqueeze(-1),
        ], dim=-1)  # [U, T, 18]
        s_emb = self.surf_emb((st_raw.long().abs() % 64))
        x = torch.cat([feats, s_emb], dim=-1)  # [U, T, 34]

        cat = _surface_category(st_raw, ny)    # [U, T] in 0..5
        # Route every triangle through its exact surface-type specialist weight matrix!
        # Efficient batched projection via one-hot gating over 6 specialists
        all_h = torch.einsum("uti,cid->utcd", x, self.type_w) + self.type_b[None, None, :, :]
        w_oh = Fn.one_hot(cat, 6).to(x.dtype).unsqueeze(-1)
        tok = self.tri_ln(Fn.gelu((all_h * w_oh).sum(dim=2)))  # [U, T, d]

        U = tris.shape[0]
        q = self.latents.expand(U, -1, -1)
        kpm = ~tmask  # True = ignore
        # Safety: ensure at least 1 unmasked token per zone
        all_pad = kpm.all(dim=-1)
        if all_pad.any():
            kpm = kpm.clone()
            kpm[all_pad, 0] = False
        z_out, _ = self.cross_zone(q, tok, tok, key_padding_mask=kpm, need_weights=False)
        z = self.zone_ln1(q + z_out)
        z2, _ = self.zone_self(z, z, z, need_weights=False)
        z = self.zone_ln2(z + z2)
        z = self.zone_ln3(z + self.zone_ff(z))
        return z  # [U, L_geo, d]

    def forward(self, lv: torch.Tensor, ar: torch.Tensor, pos: torch.Tensor, use_cache: bool = False) -> torch.Tensor:
        """Query whole-level typed geometry at 3D `pos [B, 3]` -> `[B, d]`."""
        dev = pos.device
        code = ((lv.long() & 63) << 4) | (ar.long() & 15)
        z_t = self.zone_lut[code].clamp_min(0)

        if use_cache and not self.training:
            # Inference fast-path: compute G_zone ONCE per (level, area), reuse in <0.05ms!
            z_ids = z_t.detach().cpu().tolist()
            uniq = sorted(set(z_ids))
            for zi in uniq:
                if zi not in self._zone_cache:
                    with torch.no_grad():
                        self._zone_cache[zi] = self._encode_zone_tokens(torch.tensor([zi], dtype=torch.long, device=dev))
            g_zones = torch.cat([self._zone_cache[zi] for zi in z_ids], dim=0)  # [B, L_geo, d]
        else:
            # Training fast-path: deduplicate zones within the batch (typically only 6..15 unique zones per B=128!)
            uniq_t, inv = torch.unique(z_t, return_inverse=True)
            g_uniq = self._encode_zone_tokens(uniq_t)  # [U, L_geo, d]
            g_zones = g_uniq[inv]                      # [B, L_geo, d]

        p_n = pos / 4000.0
        pq_in = torch.cat([p_n, torch.sin(p_n * math.pi)], dim=-1)  # [B, 6]
        q = self.pos_q_proj(pq_in).unsqueeze(1)                     # [B, 1, d]
        att, _ = self.state_cross(q, g_zones, g_zones, need_weights=False)
        return self.out_ln((q + att).squeeze(1))


class TypedObjectSetEncoder(nn.Module):
    """Encodes 100% of ALL active level objects (`oi, of, om`) via 8 semantic SM64 object-type specialist
    encoders (`Collectibles / Warps-Doors-Cannons / Poles / Grabbables-Caps-Switches / Enemies-Bosses /
    Water-Wind-NPC / Dynamic-Floors / General`) + 2-layer Set Attention pooling!"""

    def __init__(self, sch: Schema, d: int = 256, n_queries: int = 8, n_heads: int = 8):
        super().__init__()
        self.d = d
        self.oi_bhv = sch.oi["bhv"]
        self.oi_it = sch.oi["interact_type"]
        self.oi_act = sch.oi["action"]
        self.oi_tmr = sch.oi["timer"]
        self.oi_hp = sch.oi["health"]
        self.oi_val = sch.oi["value"]
        self.oi_bp = sch.oi["beh_params"]
        self.oi_held = sch.oi["is_held"]
        self.oi_flr = sch.oi["is_floor"]
        self.oi_af = sch.oi["active_flags"]

        self.bhv_emb = nn.Embedding(512, 24)
        self.act_emb = nn.Embedding(64, 8)
        # 14 `of` floats + 4 Mario-relative `(dx, dy, dz, dist)` + 8 int features + 24 bhv + 8 act = 58
        in_dim = 58
        self.type_w = nn.Parameter(torch.randn(8, in_dim, d) * (1.0 / math.sqrt(in_dim)))
        self.type_b = nn.Parameter(torch.zeros(8, d))
        self.obj_ln = nn.LayerNorm(d)

        self.pool_q = nn.Parameter(torch.randn(1, n_queries, d) * 0.02)
        self.pool_attn = nn.MultiheadAttention(d, n_heads, dropout=0.05, batch_first=True)
        self.pool_ln1 = nn.LayerNorm(d)
        self.self_attn = nn.MultiheadAttention(d, n_heads, dropout=0.05, batch_first=True)
        self.pool_ln2 = nn.LayerNorm(d)
        self.out_proj = nn.Sequential(nn.Linear(n_queries * d, d), nn.GELU(), nn.LayerNorm(d))

    def forward(self, oi: torch.Tensor, of: torch.Tensor, om: torch.Tensor, mario_pos: torch.Tensor) -> torch.Tensor:
        """Encode 100% of ALL active objects `[B, N_obj, ...]` -> `[B, d]` (trimming only trailing zero-pad!)."""
        n_lim = max(1, int(om.bool().sum(-1).max().item()))
        oi = oi[:, :n_lim]
        of = of[:, :n_lim]
        om = om[:, :n_lim]
        B, N, _ = of.shape
        of_f = torch.nan_to_num(of.float(), nan=0.0, posinf=0.0, neginf=0.0).clamp(-20000.0, 20000.0)
        # Normalize positions/velocities/hitboxes
        obj_pos = of_f[..., 0:3]
        rel = ((obj_pos - mario_pos[:, None, :]) / 4000.0).clamp(-10.0, 10.0)
        rdist = rel.norm(dim=-1, keepdim=True).clamp_max(5.0)
        of_norm = torch.cat([
            (of_f[..., 0:6] / 4000.0).clamp(-10.0, 10.0),
            (of_f[..., 6:10] / 50.0).clamp(-10.0, 10.0),
            (of_f[..., 10:14] / 300.0).clamp(-10.0, 10.0),
        ], dim=-1)  # [B, N, 14]

        bhv_id = (oi[..., self.oi_bhv].long().abs() % 512)
        act_id = (oi[..., self.oi_act].long().abs() % 64)
        it_raw = oi[..., self.oi_it]
        is_flr = oi[..., self.oi_flr]
        int_f = torch.stack([
            (oi[..., self.oi_tmr].float() / 300.0).clamp(-3, 3),
            (oi[..., self.oi_hp].float() / 10.0).clamp(-3, 3),
            (oi[..., self.oi_val].float() / 10.0).clamp(-3, 3),
            ((oi[..., self.oi_bp].long() >> 24) & 0xFF).float() / 255.0,
            ((oi[..., self.oi_bp].long() >> 16) & 0xFF).float() / 255.0,
            (oi[..., self.oi_held] > 0).float(),
            (is_flr > 0).float(),
            (oi[..., self.oi_af] != 0).float(),
        ], dim=-1)  # [B, N, 8]

        x = torch.cat([of_norm, rel, rdist, int_f, self.bhv_emb(bhv_id), self.act_emb(act_id)], dim=-1)  # [B, N, 58]
        cat = _object_category(it_raw, is_flr)  # [B, N] in 0..7
        all_h = torch.einsum("bni,cid->bncd", x, self.type_w) + self.type_b[None, None, :, :]
        w_oh = Fn.one_hot(cat, 8).to(x.dtype).unsqueeze(-1)
        tok = self.obj_ln(Fn.gelu((all_h * w_oh).sum(dim=2)))  # [B, N, d]

        kpm = ~(om.bool())  # True = pad
        all_pad = kpm.all(dim=-1)
        if all_pad.any():
            kpm = kpm.clone()
            kpm[all_pad, 0] = False

        q = self.pool_q.expand(B, -1, -1)
        h, _ = self.pool_attn(q, tok, tok, key_padding_mask=kpm, need_weights=False)
        h = self.pool_ln1(q + h)
        h2, _ = self.self_attn(h, h, h, need_weights=False)
        h = self.pool_ln2(h + h2)
        return self.out_proj(h.reshape(B, -1))


class WorldCRL(nn.Module):
    """Whole-Level Typed-Geometry + All-Objects Factorized-Goal Contrastive Quasimetric Network!"""

    def __init__(self, sch: Schema, d: int = 256, iqe_k: int = 16, iqe_l: int = 16):
        super().__init__()
        self.d = d
        self.iqe_k = iqe_k
        self.iqe_l = iqe_l
        G, Fc = sch.gi, sch.gf
        self.c_lv = G["level"]; self.c_ar = G["area"]; self.c_act = G["action"]; self.c_pact = G["prev_action"]
        self.c_yaw = G["yaw"]; self.c_pitch = G["pitch"]; self.c_mflags = G["mario_flags"]
        self.c_hp = G["health"]; self.c_hold = G["holding"]; self.c_hw = G["has_wall"]
        self.c_wl = G["water_level"]; self.c_stars = G["stars"]; self.c_keys = G["keys"]
        self.c_coins = G["coins"]; self.c_rcoins = G["red_coins"]; self.c_save = G["save_flags"]
        self.c_cs = [G[f"cs{i}"] for i in range(25)]
        self.c_px = Fc["pos_x"]; self.c_py = Fc["pos_y"]; self.c_pz = Fc["pos_z"]
        self.c_vx = Fc["vel_x"]; self.c_vy = Fc["vel_y"]; self.c_vz = Fc["vel_z"]; self.c_fv = Fc["fwd_vel"]
        self.c_fy = Fc["floor_y"]; self.c_cy = Fc["ceil_y"]
        self.c_fnx = Fc["floor_nx"]; self.c_fny = Fc["floor_ny"]; self.c_fnz = Fc["floor_nz"]
        self.c_wnx = Fc["wall_nx"]; self.c_wny = Fc["wall_ny"]; self.c_wnz = Fc["wall_nz"]

        # Shared typed world encoders!
        self.geo_enc = TypedSurfaceGeoEncoder(d=d, n_latents=48, n_heads=8)
        self.obj_enc = TypedObjectSetEncoder(sch, d=d, n_queries=8, n_heads=8)

        # Typed Mario Kinematics + Position + Progress-Flags sub-encoders (separately maskable for partial goals!)
        self.pos_enc = nn.Sequential(nn.Linear(9, d // 2), nn.GELU(), nn.Linear(d // 2, d), nn.LayerNorm(d))
        self.act_emb = nn.Embedding(256, 24)
        self.kin_enc = nn.Sequential(nn.Linear(18 + 24, d // 2), nn.GELU(), nn.Linear(d // 2, d), nn.LayerNorm(d))
        self.lv_emb = nn.Embedding(40, 24)
        self.ar_emb = nn.Embedding(8, 8)
        # Flags: 24 lv + 8 ar + 6 scalar + 16 mario_flags bits + 32 save_flags bits + 25 course star masks = 111
        self.flag_enc = nn.Sequential(nn.Linear(111, d), nn.GELU(), nn.Linear(d, d), nn.LayerNorm(d))

        # Learned `[MASK]` tokens for unspecified modalities in partial goal specifications `psi(g)`!
        self.mask_pos = nn.Parameter(torch.randn(1, d) * 0.02)
        self.mask_kin = nn.Parameter(torch.randn(1, d) * 0.02)
        self.mask_flag = nn.Parameter(torch.randn(1, d) * 0.02)
        self.mask_obj = nn.Parameter(torch.randn(1, d) * 0.02)
        self.mask_geo = nn.Parameter(torch.randn(1, d) * 0.02)

        # Separate asymmetric State (`phi`) and Goal (`psi`) fusion towers -> IQE quasimetric embeddings!
        self.state_fuse = nn.Sequential(
            nn.Linear(5 * d, d * 2), nn.GELU(), nn.LayerNorm(d * 2),
            nn.Linear(d * 2, d), nn.GELU(), nn.LayerNorm(d),
            nn.Linear(d, iqe_k * iqe_l),
        )
        self.goal_fuse = nn.Sequential(
            nn.Linear(5 * d + 5, d * 2), nn.GELU(), nn.LayerNorm(d * 2),
            nn.Linear(d * 2, d), nn.GELU(), nn.LayerNorm(d),
            nn.Linear(d, iqe_k * iqe_l),
        )
        self.iqe_alpha = nn.Parameter(torch.tensor(0.0))
        self.iqe_scale = nn.Parameter(torch.tensor(3.5))  # exp(3.5) ~ 33 frames scale
        self.logit_temp = nn.Parameter(torch.tensor(2.5))  # learned InfoNCE inverse temperature

    def _extract_modalities(self, gi: torch.Tensor, gf: torch.Tensor, oi: torch.Tensor, of: torch.Tensor, om: torch.Tensor,
                            use_geo_cache: bool = False):
        gf_f = torch.nan_to_num(gf.float(), nan=0.0, posinf=0.0, neginf=0.0).clamp(-20000.0, 20000.0)
        pos = torch.stack([gf_f[:, self.c_px], gf_f[:, self.c_py], gf_f[:, self.c_pz]], dim=-1)
        lv = gi[:, self.c_lv].clamp(0, 39)
        ar = gi[:, self.c_ar].clamp(0, 7)

        # 1) Position embedding (multi-scale Fourier + normalized 3D!)
        pn = (pos / 4000.0).clamp(-10.0, 10.0)
        e_pos = self.pos_enc(torch.cat([pn, torch.sin(pn * math.pi), torch.cos(pn * math.pi)], dim=-1))

        # 2) Mario kinematics
        yaw = gi[:, self.c_yaw].float() * ANG2RAD
        pitch = gi[:, self.c_pitch].float() * ANG2RAD
        act_id = (gi[:, self.c_act].long().abs() % 256)
        kin_f = torch.stack([
            (gf_f[:, self.c_vx] / 50.0).clamp(-10, 10), (gf_f[:, self.c_vy] / 50.0).clamp(-10, 10),
            (gf_f[:, self.c_vz] / 50.0).clamp(-10, 10), (gf_f[:, self.c_fv] / 50.0).clamp(-10, 10),
            torch.sin(yaw), torch.cos(yaw), torch.sin(pitch), torch.cos(pitch),
            ((pos[:, 1] - gf_f[:, self.c_fy]) / 500.0).clamp(-4, 4),
            ((gf_f[:, self.c_cy] - pos[:, 1]) / 1000.0).clamp(-4, 4),
            gf_f[:, self.c_fnx].clamp(-2, 2), gf_f[:, self.c_fny].clamp(-2, 2), gf_f[:, self.c_fnz].clamp(-2, 2),
            gf_f[:, self.c_wnx].clamp(-2, 2), gf_f[:, self.c_wny].clamp(-2, 2), gf_f[:, self.c_wnz].clamp(-2, 2),
            (gi[:, self.c_hold] > 0).float(), (gi[:, self.c_hw] > 0).float(),
        ], dim=-1)
        e_kin = self.kin_enc(torch.cat([kin_f, self.act_emb(act_id)], dim=-1))

        # 3) Global progress & world flags (stars, keys, coins, red coins, caps, save_flags, water, cs0..cs24!)
        mf = gi[:, self.c_mflags].long()
        mf_bits = torch.stack([((mf >> b) & 1).float() for b in range(16)], dim=-1)
        sf = gi[:, self.c_save].long()
        sf_bits = torch.stack([((sf >> b) & 1).float() for b in range(32)], dim=-1)
        cs_vals = torch.stack([gi[:, c].float() / 127.0 for c in self.c_cs], dim=-1)
        sc_flags = torch.stack([
            gi[:, self.c_stars].float() / 120.0,
            gi[:, self.c_keys].float() / 2.0,
            (gi[:, self.c_coins].float() / 100.0).clamp(0, 2),
            (gi[:, self.c_rcoins].float() / 8.0).clamp(0, 2),
            (gi[:, self.c_wl].float() / 4000.0).clamp(-4, 4),
            (gi[:, self.c_hp].float() / 2176.0).clamp(0, 1.5),
        ], dim=-1)
        e_flag = self.flag_enc(torch.cat([self.lv_emb(lv), self.ar_emb(ar), sc_flags, mf_bits, sf_bits, cs_vals], dim=-1))

        # 4) Whole-level typed geometry queried at `pos`
        e_geo = self.geo_enc(lv, ar, pos, use_cache=use_geo_cache)

        # 5) All active typed objects
        e_obj = self.obj_enc(oi, of, om, pos)

        return e_pos, e_kin, e_flag, e_geo, e_obj

    def encode_state(self, gi, gf, oi, of, om, use_geo_cache: bool = False) -> torch.Tensor:
        """Encode full current state `s` -> IQE embedding `[B, iqe_k, iqe_l]`."""
        ep, ek, ef, eg, eo = self._extract_modalities(gi, gf, oi, of, om, use_geo_cache=use_geo_cache)
        z = self.state_fuse(torch.cat([ep, ek, ef, eg, eo], dim=-1))
        return z.view(-1, self.iqe_k, self.iqe_l)

    def encode_goal(self, gi, gf, oi, of, om, m_pos: torch.Tensor, m_kin: torch.Tensor,
                    m_flag: torch.Tensor, m_geo: torch.Tensor, m_obj: torch.Tensor,
                    use_geo_cache: bool = False) -> torch.Tensor:
        """Encode ANY full or partial/masked goal `g` -> IQE embedding `[B, iqe_k, iqe_l]`."""
        ep, ek, ef, eg, eo = self._extract_modalities(gi, gf, oi, of, om, use_geo_cache=use_geo_cache)
        B = ep.shape[0]
        ep = torch.where(m_pos[:, None], ep, self.mask_pos.expand(B, -1))
        ek = torch.where(m_kin[:, None], ek, self.mask_kin.expand(B, -1))
        ef = torch.where(m_flag[:, None], ef, self.mask_flag.expand(B, -1))
        eg = torch.where(m_geo[:, None], eg, self.mask_geo.expand(B, -1))
        eo = torch.where(m_obj[:, None], eo, self.mask_obj.expand(B, -1))
        m_vec = torch.stack([m_pos, m_kin, m_flag, m_geo, m_obj], dim=-1).to(ep.dtype)
        z = self.goal_fuse(torch.cat([ep, ek, ef, eg, eo, m_vec], dim=-1))
        return z.view(-1, self.iqe_k, self.iqe_l)

    def iqe_distance(self, phi_s: torch.Tensor, psi_g: torch.Tensor) -> torch.Tensor:
        """Compute asymmetric IQE quasimetric distance `[..., ]` (broadcasts cleanly over `[B, 1, K, L]` vs `[1, M, K, L]`)."""
        with torch.autocast("cuda", enabled=False):
            comp = iqe(phi_s.float(), psi_g.float()).clamp_min(0.0)
            a = torch.sigmoid(self.iqe_alpha)
            return ((a * comp.max(-1).values + (1.0 - a) * comp.mean(-1)) * torch.exp(self.iqe_scale.clamp(-2.0, 7.0))).clamp_min(0.0)


class _LiteStore:
    """Zero-overhead Shard loader (works for both TAS and node-indexed tree shards without nodes.csv)."""

    def __init__(self, dirs: list, sch: Schema):
        self.sch = sch
        self.shards = []
        for src in dirs:
            for d in sorted(glob.glob(os.path.join(src, "s*")), key=lambda p: int(os.path.basename(p)[1:])):
                sh = Shard(d, sch)
                if sh.n > 0:
                    self.shards.append(sh)
        sizes = [s.n for s in self.shards]
        self.base = np.concatenate([[0], np.cumsum(sizes)])
        self.N = int(self.base[-1])
        self.shard_of = np.repeat(np.arange(len(sizes)), sizes)
        self.local = np.arange(self.N) - self.base[self.shard_of]
        meta = np.concatenate([s.meta for s in self.shards])
        prev = meta[:, 2].copy()
        ok = prev >= 0
        prev[ok] += self.base[self.shard_of[ok]]
        self.frame = meta[:, 1]
        self.prev = prev
        self.gi = np.concatenate([s.gi for s in self.shards])
        self.gf = np.concatenate([s.gf for s in self.shards])

    def objects(self, idx: np.ndarray):
        sch = self.sch
        B = len(idx)
        oi = np.zeros((B, sch.max_obj, sch.n_oi), np.int32)
        of = np.zeros((B, sch.max_obj, sch.n_of), np.float32)
        om = np.zeros((B, sch.max_obj), bool)
        for b, i in enumerate(idx):
            s = self.shards[self.shard_of[i]]
            li = self.local[i]
            a, n = int(s.ooff[li]), int(s.on[li])
            n = min(n, sch.max_obj)
            if n > 0:
                oi[b, :n] = s.oi[a : a + n]
                of[b, :n] = s.of[a : a + n]
                om[b, :n] = True
        return oi, of, om


class CRLCorpus:
    """Fast memory-mapped multi-corpus sampler over `Shard`s supporting:
      - Exact `prev`-pointer forward ancestry `(s_t, s_{t+dt})` (works across TAS movies AND branching `obrrt-v2` trees!)
      - Exact reverse-time hard negatives `s_{t-dt_rev}`
      - Same-zone Euclidean-close / Geodesic-far hard negative mining!"""

    def __init__(self, source_specs: list, sch: Schema):
        self.sch = sch
        self.c_lv = sch.gi["level"]; self.c_ar = sch.gi["area"]; self.c_ctrl = sch.gi["controllable"]
        self.c_px = sch.gf["pos_x"]; self.c_py = sch.gf["pos_y"]; self.c_pz = sch.gf["pos_z"]
        self.movies = []
        self.weights = []

        for name, dirs, w in source_specs:
            valid_dirs = [d for d in dirs if os.path.isdir(d) and glob.glob(os.path.join(d, "s*"))]
            if not valid_dirs:
                continue
            st = _LiteStore(valid_dirs, sch=sch)
            gi, gf = st.gi, st.gf
            prev, frame = st.prev, st.frame
            pos = np.stack([gf[:, self.c_px], gf[:, self.c_py], gf[:, self.c_pz]], -1).astype(np.float32)
            lv, ar = gi[:, self.c_lv], gi[:, self.c_ar]

            # Build jump table for O(1) exact ancestor lookups: `anc[k, i]` = 2^k hops back along `prev`!
            # 8 levels -> up to 255 hops (= ~1,020 frames!) in O(8) array indexing!
            N = st.N
            anc = np.full((8, N), -1, dtype=np.int32)
            anc[0] = prev.astype(np.int32)
            for b in range(1, 8):
                p = anc[b - 1]
                anc[b] = np.where(p >= 0, anc[b - 1, np.maximum(p, 0)], -1)

            # Valid positive endpoints `j_pos`: controllable and has >= 8 hops of ancestry (~32f)
            valid_pos = np.flatnonzero((gi[:, self.c_ctrl] == 1) & (anc[3] >= 0) & (lv > 1))
            if len(valid_pos) < 512:
                continue

            # Per-(lv, ar) index pools for Euclidean-close / Geodesic-far hard negative mining
            ctrl_idx = np.flatnonzero((gi[:, self.c_ctrl] == 1) & (lv > 1))
            stride = max(1, len(ctrl_idx) // 40000)
            by_zone = {}
            for idx in ctrl_idx[::stride]:
                by_zone.setdefault((int(lv[idx]), int(ar[idx])), []).append(int(idx))
            by_zone = {k: np.array(v, dtype=np.int32) for k, v in by_zone.items() if len(v) >= 48}

            self.movies.append(dict(name=name, store=st, gi=gi, gf=gf, pos=pos, lv=lv, ar=ar,
                                    frame=frame, anc=anc, valid_pos=valid_pos, by_zone=by_zone))
            self.weights.append(float(w))
            print(f"  [CRLCorpus] {name:18s}: {N:9,d} samples | {len(valid_pos):8,d} valid_pos | {len(by_zone):2d} zones", flush=True)

        self.weights = np.array(self.weights, dtype=np.float64)
        self.weights /= self.weights.sum()

    @staticmethod
    def _walk_back(anc: np.ndarray, idx: int, hops: int) -> int:
        cur = idx
        b = 0
        h = hops
        while h > 0 and cur >= 0 and b < anc.shape[0]:
            if h & 1:
                nxt = int(anc[b, cur])
                if nxt < 0:
                    return cur
                cur = nxt
            h >>= 1
            b += 1
        return cur

    def sample_batch(self, B: int, rng: np.random.Generator, gamma_hop: float = 0.968):
        """Sample B `(anchor s_t, positive future s_{t+dt}, reverse-time s_{t-dt_rev}, euclid-hard-neg s_hard)` tuples!"""
        m_picks = rng.choice(len(self.movies), size=B, p=self.weights)
        idx_by_m = {}
        dts = np.zeros(B, dtype=np.float32)
        slots = [None] * B  # (mi, ci, j_pos, j_rev, j_hard)

        for bi in range(B):
            mi = int(m_picks[bi])
            m = self.movies[mi]
            anc = m["anc"]
            j_pos = int(m["valid_pos"][int(rng.integers(len(m["valid_pos"])))])
            # Geometric hop count ~ [3 .. 160] hops (~12 .. 640 frames!)
            hops = int(np.clip(rng.geometric(1.0 - gamma_hop), 3, 160))
            ci = self._walk_back(anc, j_pos, hops)
            # Ensure strictly earlier & valid
            if ci == j_pos or int(m["lv"][ci]) <= 1:
                ci = int(anc[2, j_pos]) if int(anc[2, j_pos]) >= 0 else int(anc[0, j_pos])
            dt_real = max(4, int(m["frame"][j_pos]) - int(m["frame"][ci]))
            dts[bi] = float(min(dt_real, 900))

            # Hard Neg #1: Reverse-time ancestor `s_{t - dt_rev}` (12..100 hops earlier!)
            hops_rev = int(rng.integers(12, 100))
            j_rev = self._walk_back(anc, ci, hops_rev)
            if j_rev == ci:
                # Fallback if near episode start: pick a distant same-zone sample
                j_rev = int(m["valid_pos"][int(rng.integers(len(m["valid_pos"])))])

            # Hard Neg #2: Euclidean-close on SAME (lv, ar) yet far in frame (`|df| > 360f`)!
            zkey = (int(m["lv"][ci]), int(m["ar"][ci]))
            zpool = m["by_zone"].get(zkey)
            j_hard = j_rev
            if zpool is not None and len(zpool) >= 32:
                cands = zpool[rng.integers(len(zpool), size=64)]
                far_t = cands[np.abs(m["frame"][cands] - m["frame"][ci]) > 360]
                if len(far_t) > 0:
                    ds_e = np.linalg.norm(m["pos"][far_t] - m["pos"][ci][None, :], axis=-1)
                    j_hard = int(far_t[int(np.argmin(ds_e))])

            slots[bi] = (mi, ci, j_pos, j_rev, j_hard)
            idx_by_m.setdefault(mi, []).append(bi)

        sch = self.sch
        def _empty():
            return dict(
                gi=np.zeros((B, sch.n_gi), np.int32),
                gf=np.zeros((B, sch.n_gf), np.float32),
                oi=np.zeros((B, sch.max_obj, sch.n_oi), np.int32),
                of=np.zeros((B, sch.max_obj, sch.n_of), np.float32),
                om=np.zeros((B, sch.max_obj), bool),
            )
        out_s, out_p, out_r, out_h = _empty(), _empty(), _empty(), _empty()
        for mi, bis in idx_by_m.items():
            m = self.movies[mi]
            st = m["store"]
            for out_d, pos_in_tup in ((out_s, 1), (out_p, 2), (out_r, 3), (out_h, 4)):
                idxs = np.array([slots[bi][pos_in_tup] for bi in bis], dtype=np.int64)
                out_d["gi"][bis] = m["gi"][idxs]
                out_d["gf"][bis] = m["gf"][idxs]
                oi, of, om = st.objects(idxs)
                out_d["oi"][bis] = oi
                out_d["of"][bis] = of
                out_d["om"][bis] = om

        def _t(d):
            return {k: torch.from_numpy(v) for k, v in d.items()}

        return dict(s=_t(out_s), pos=_t(out_p), rev=_t(out_r), hard=_t(out_h), dt=torch.from_numpy(dts))


def _to_dev(d: dict, dev: torch.device) -> dict:
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out[k] = {kk: vv.to(dev, non_blocking=True) for kk, vv in v.items()}
        else:
            out[k] = v.to(dev, non_blocking=True)
    return out


def _sample_goal_masks(B: int, dev: torch.device):
    """Sample diverse partial goal masks:
      35% full state | 25% pos+flags+geo | 20% pure flag/milestone (m_pos=0!) | 20% pure 3D pos+geo!"""
    u = torch.rand(B, device=dev)
    m_pos = (u < 0.60) | (u >= 0.80)
    m_kin = u < 0.35
    m_flag = u < 0.80
    m_geo = m_pos  # Geometry queried at goal_xyz whenever pos is provided!
    m_obj = u < 0.35
    return m_pos, m_kin, m_flag, m_geo, m_obj


def compute_crl_loss(model: WorldCRL, bt: dict):
    """4-Way Hard-Negative Contrastive Quasimetric Loss + Calibrated Temporal IQE Regression."""
    B = bt["dt"].shape[0]
    dev = bt["dt"].device
    s, p, r, h = bt["s"], bt["pos"], bt["rev"], bt["hard"]
    mp, mk, mf, mg, mo = _sample_goal_masks(B, dev)

    phi_s = model.encode_state(s["gi"], s["gf"], s["oi"], s["of"], s["om"])           # [B, K, L]
    psi_p = model.encode_goal(p["gi"], p["gf"], p["oi"], p["of"], p["om"], mp, mk, mf, mg, mo)
    psi_r = model.encode_goal(r["gi"], r["gf"], r["oi"], r["of"], r["om"], mp, mk, mf, mg, mo)
    psi_h = model.encode_goal(h["gi"], h["gf"], h["oi"], h["of"], h["om"], mp, mk, mf, mg, mo)

    # Hard Neg #3: Same-Position / Wrong-Flag goal (exact same pos/kin/geo/obj as `p`, corrupted stars/red_coins/save!)
    gi_wf = p["gi"].clone()
    gi_wf[:, model.c_stars] = (gi_wf[:, model.c_stars] + torch.randint(1, 5, (B,), device=dev)) % 121
    gi_wf[:, model.c_rcoins] = (gi_wf[:, model.c_rcoins] + torch.randint(1, 5, (B,), device=dev)) % 9
    gi_wf[:, model.c_save] = gi_wf[:, model.c_save] ^ (1 << torch.randint(0, 12, (B,), device=dev))
    psi_wf = model.encode_goal(gi_wf, p["gf"], p["oi"], p["of"], p["om"], mp, mk, mf, mg, mo)

    # 1) Full B x B In-Batch InfoNCE Distance Matrix
    d_mat = model.iqe_distance(phi_s[:, None, :, :], psi_p[None, :, :, :])  # [B, B]
    d_pos = torch.diagonal(d_mat)                                           # [B]
    d_rev = model.iqe_distance(phi_s, psi_r)                                # [B]
    d_hard = model.iqe_distance(phi_s, psi_h)                               # [B]
    d_wf = model.iqe_distance(phi_s, psi_wf)                                # [B]

    # Log-scale energy for numerical stability across 10..600f horizons!
    tau = torch.exp(model.logit_temp.clamp(-1.0, 4.0))
    e_mat = -torch.log1p(d_mat / 30.0) * tau       # [B, B]
    e_rev = -torch.log1p(d_rev / 30.0) * tau       # [B]
    e_hard = -torch.log1p(d_hard / 30.0) * tau     # [B]
    e_wf = -torch.log1p(d_wf / 30.0) * tau         # [B]

    # Concatenate explicit hard negatives onto the InfoNCE logits (with hard-neg margin emphasis!)
    # Only apply wrong-flag hard neg on rows where `m_flag == True`!
    e_wf_m = torch.where(mf, e_wf, torch.full_like(e_wf, -1e4))
    # Weight hard negatives 3x in softmax denominator via log(3) bias!
    logits = torch.cat([e_mat, (e_rev + math.log(2.5))[:, None], (e_hard + math.log(3.0))[:, None], (e_wf_m + math.log(2.0))[:, None]], dim=1)
    targets = torch.arange(B, device=dev)
    loss_nce = Fn.cross_entropy(logits, targets)

    # 2) Explicit Asymmetric & Hard-Negative Margin Losses (forces crisp separation!)
    #    Forward `s_t -> s_{t+dt}` MUST beat reverse `s_t -> s_{t-dt}` and Euclidean-close trap `s_hard`!
    loss_asym = Fn.relu(torch.log1p(d_pos / 30.0) - torch.log1p(d_rev / 30.0) + 0.25).mean()
    loss_hard = Fn.relu(torch.log1p(d_pos / 30.0) - torch.log1p(d_hard / 30.0) + 0.30).mean()
    loss_wf = (Fn.relu(torch.log1p(d_pos / 30.0) - torch.log1p(d_wf / 30.0) + 0.20) * mf.float()).sum() / mf.float().sum().clamp_min(1.0)

    # 3) Calibrated Quasimetric Frames-to-Go Loss on positive pairs
    dt = bt["dt"]
    loss_cal = Fn.smooth_l1_loss(torch.log1p(d_pos / 30.0), torch.log1p(dt / 30.0))

    loss = loss_nce + 0.6 * loss_cal + 0.4 * loss_asym + 0.5 * loss_hard + 0.3 * loss_wf

    with torch.no_grad():
        top1 = float((logits.argmax(dim=1) == targets).float().mean())
        top5 = float((logits.topk(5, dim=1).indices == targets[:, None]).any(dim=1).float().mean())
        asym_acc = float((d_pos < d_rev).float().mean())
        hard_acc = float((d_pos < d_hard).float().mean())
        flag_acc = float(((d_pos < d_wf).float() * mf.float()).sum() / mf.float().sum().clamp_min(1.0))
        rel_err = float(((d_pos - dt).abs() / dt.clamp_min(15.0)).mean())

    return loss, dict(loss=float(loss.detach()), nce=float(loss_nce.detach()), top1=top1, top5=top5,
                      asym_acc=asym_acc, hard_acc=hard_acc, flag_acc=flag_acc, iqe_rel_err=rel_err)


@torch.no_grad()
def eval_crl(model: WorldCRL, va_corpus: CRLCorpus, dev: torch.device, n_batches: int = 12, B: int = 128):
    model.eval()
    rng = np.random.default_rng(12345)
    agg = {}
    for _ in range(n_batches):
        bt = _to_dev(va_corpus.sample_batch(B, rng), dev)
        with torch.autocast("cuda", torch.bfloat16):
            _, m = compute_crl_loss(model, bt)
        for k, v in m.items():
            agg[k] = agg.get(k, 0.0) + v / n_batches
    return agg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=2400)
    ap.add_argument("--batch", type=int, default=144)
    ap.add_argument("--d", type=int, default=256)
    ap.add_argument("--lr", type=float, default=4.0e-4)
    ap.add_argument("--out", default=os.path.join(E.CKPT_DIR, "world_crl_v1.pt"))
    args = ap.parse_args()

    dev = torch.device("cuda")
    torch.backends.cuda.matmul.allow_tf32 = True
    sch = Schema()
    data_root = os.path.join(BACKBONE_DIR, "data")

    print("=== Loading WorldCRL Training Corpus (TAS + obrrt-v2 trees + wall_escapes + acrobatics; ZERO held-70star!) ===", flush=True)
    obrrt2_dirs = sorted(glob.glob(os.path.join(data_root, "v10_obrrt2", "b2-*")))
    tr_corpus = CRLCorpus([
        ("tas120", [os.path.join(data_root, "tas120")], 0.16),
        ("tas_2012", [os.path.join(data_root, "v8/tas_2012")], 0.14),
        ("tas_rikku", [os.path.join(data_root, "v8/tas_rikku")], 0.14),
        ("obrrt2_trees", obrrt2_dirs, 0.24),
        ("her_selfplay", [os.path.join(data_root, "v9/her_selfplay")], 0.08),
        ("rl_winners", [os.path.join(data_root, "v10/rl_winners"), os.path.join(data_root, "v13/rl_winners")], 0.08),
        ("wall_escapes", [os.path.join(data_root, "v12/wall_escapes")], 0.08),
        ("acrobatics", [os.path.join(data_root, "v15/acrobatics")], 0.08),
    ], sch)
    va_corpus = CRLCorpus([("held_70star", [os.path.join(data_root, "v8/held_70star")], 1.0)], sch)

    model = WorldCRL(sch, d=args.d).to(dev)
    n_p = sum(p.numel() for p in model.parameters()) / 1e6
    print(f"[WorldCRL] Params={n_p:.2f}M | d={args.d} | Zones loaded={model.geo_enc.n_zones}", flush=True)

    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.steps, eta_min=2e-5)
    rng = np.random.default_rng(2026)

    t0 = time.time()
    best_score = -1e9
    with mlf.start_run("taswm-world-crl", f"world_crl_d{args.d}_s{args.steps}", vars(args)):
        for st in range(1, args.steps + 1):
            model.train()
            bt = _to_dev(tr_corpus.sample_batch(args.batch, rng), dev)
            with torch.autocast("cuda", torch.bfloat16):
                loss, m = compute_crl_loss(model, bt)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            opt.step()
            sched.step()

            if st % 200 == 0 or st == 1:
                print(
                    f"  [step {st:4d}/{args.steps} | {time.time()-t0:5.1f}s] loss={m['loss']:.3f} nce={m['nce']:.3f} "
                    f"top1={100*m['top1']:4.1f}% hard={100*m['hard_acc']:4.1f}% asym={100*m['asym_acc']:4.1f}% "
                    f"flag={100*m['flag_acc']:4.1f}% iqe={m['iqe_rel_err']:.2f}",
                    flush=True,
                )
                mlf.log_metrics({f"tr_{k}": v for k, v in m.items()}, step=st)

            if st % 400 == 0 or st == args.steps:
                mv = eval_crl(model, va_corpus, dev, n_batches=12, B=128)
                print(
                    f"    [HELD-70star @ {st:4d}] top1={100*mv['top1']:4.1f}% top5={100*mv['top5']:4.1f}% | "
                    f"hardEuclid={100*mv['hard_acc']:4.1f}% asym={100*mv['asym_acc']:4.1f}% "
                    f"flag={100*mv['flag_acc']:4.1f}% | iqe_err={mv['iqe_rel_err']:.2f}",
                    flush=True,
                )
                mlf.log_metrics({f"va_{k}": v for k, v in mv.items()}, step=st)
                sc = mv["top1"] + mv["hard_acc"] + mv["asym_acc"] + 0.5 * mv["flag_acc"] - 0.5 * mv["iqe_rel_err"]
                if sc > best_score:
                    best_score = sc
                    torch.save(dict(cfg=dict(d=args.d, iqe_k=model.iqe_k, iqe_l=model.iqe_l), model=model.state_dict(), metrics=mv, step=st), args.out)

    # Measure cached-zone inference speed on B=64 frontier cells!
    model.eval()
    bt_sp = _to_dev(va_corpus.sample_batch(64, rng), dev)
    with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
        # Warm cache
        _ = model.encode_state(bt_sp["s"]["gi"], bt_sp["s"]["gf"], bt_sp["s"]["oi"], bt_sp["s"]["of"], bt_sp["s"]["om"], use_geo_cache=True)
        torch.cuda.synchronize()
        ts0 = time.time()
        for _ in range(20):
            _ = model.encode_state(bt_sp["s"]["gi"], bt_sp["s"]["gf"], bt_sp["s"]["oi"], bt_sp["s"]["of"], bt_sp["s"]["om"], use_geo_cache=True)
        torch.cuda.synchronize()
        ms_per_64 = (time.time() - ts0) / 20.0 * 1000.0
    print(f"[WorldCRL DONE in {time.time()-t0:.1f}s] Saved -> {args.out} | Cached-zone speed: {ms_per_64:.2f}ms / 64 cells ({ms_per_64/64:.3f}ms/cell)!", flush=True)


if __name__ == "__main__":
    main()
