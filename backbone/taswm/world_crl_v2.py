"""WorldCRL-V3 (Full-Mario-Struct Joint World Transformer, ~29M params, d=512, 6 layers):
Reads 100% of the Mario struct + camera + water boxes + all 32 save_flags + all 175 course-star bits
+ 100% of static level geometry (6 surface-type specialists -> 64 cached G_zone tokens)
+ 100% of active objects (all 23 oi + 14 of fields, 8 interact_type specialists -> 32 object tokens)
attending JOINTLY in a 6-layer Pre-LN FlashAttention Transformer with a direct Mario+Progress residual readout!

Loss: Hard + Medium (Semi-Hard) + 3-Horizon Monotonic Contrastive Quasimetric (IQE) Loss.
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
from scipy.stats import spearmanr

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)
TASWM_DIR = os.path.dirname(os.path.abspath(__file__))
if TASWM_DIR not in sys.path:
    sys.path.insert(0, TASWM_DIR)

from sm64bb.model import iqe
from sm64bb.schema import Schema
import backbone_v8 as BV8
import env as E
import mlf
from world_crl import _surface_category, _object_category, _LiteStore, ANG2RAD


def _unpack_bits(x: torch.Tensor, n_bits: int) -> torch.Tensor:
    """Fast vectorized bit-unpacking `[..., ]` -> `[..., n_bits]` float in {0, 1}."""
    shifts = torch.arange(n_bits, device=x.device, dtype=torch.long)
    return ((x.long().unsqueeze(-1) >> shifts) & 1).float()


class TypedSurfaceGeoPerceiver(nn.Module):
    """Encodes 100% of ALL static triangles in each SM64 zone via 6 surface-type specialist encoders
    -> 2-layer Perceiver -> `n_latents = 64` cacheable `G_zone` tokens (`[U, 64, d]`)!"""

    def __init__(self, d: int = 512, n_latents: int = 64, n_heads: int = 8):
        super().__init__()
        self.d = d
        self.n_latents = n_latents
        self.surf_emb = nn.Embedding(64, 24)
        in_dim = 18 + 24
        self.type_w = nn.Parameter(torch.randn(6, in_dim, d) * (1.0 / math.sqrt(in_dim)))
        self.type_b = nn.Parameter(torch.zeros(6, d))
        self.tri_ln = nn.LayerNorm(d)

        self.latents = nn.Parameter(torch.randn(1, n_latents, d) * 0.02)
        self.cross1 = nn.MultiheadAttention(d, n_heads, dropout=0.05, batch_first=True)
        self.ln1 = nn.LayerNorm(d)
        self.ff1 = nn.Sequential(nn.Linear(d, d * 2), nn.GELU(), nn.Linear(d * 2, d))
        self.ln2 = nn.LayerNorm(d)
        self.self1 = nn.MultiheadAttention(d, n_heads, dropout=0.05, batch_first=True)
        self.ln3 = nn.LayerNorm(d)
        self.ff2 = nn.Sequential(nn.Linear(d, d * 2), nn.GELU(), nn.Linear(d * 2, d))
        self.ln4 = nn.LayerNorm(d)

        tris, tmask, lut = BV8._load_all_zone_meshes(18)
        self.register_buffer("zone_tris_pad", tris, persistent=False)
        self.register_buffer("zone_tris_mask", tmask, persistent=False)
        self.register_buffer("zone_lut", lut, persistent=False)
        self.n_zones = int(tris.shape[0])
        self._zone_cache = {}

    def encode_unique_zones(self, z_idx_unique: torch.Tensor) -> torch.Tensor:
        tris = self.zone_tris_pad[z_idx_unique]
        tmask = self.zone_tris_mask[z_idx_unique]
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
        feats = torch.cat([
            cent, e1, e2, nrm, area,
            torch.sin(cent[..., 0:1] * math.pi), torch.cos(cent[..., 0:1] * math.pi),
            torch.sin(cent[..., 2:3] * math.pi), torch.cos(cent[..., 2:3] * math.pi),
            (ny > 0.65).float().unsqueeze(-1),
        ], dim=-1)
        x = torch.cat([feats, self.surf_emb(st_raw.long().abs() % 64)], dim=-1)
        cat = _surface_category(st_raw, ny)
        all_h = torch.einsum("uti,cid->utcd", x, self.type_w) + self.type_b[None, None, :, :]
        tok = self.tri_ln(Fn.gelu((all_h * Fn.one_hot(cat, 6).to(x.dtype).unsqueeze(-1)).sum(dim=2)))

        U = tris.shape[0]
        q = self.latents.expand(U, -1, -1)
        kpm = ~tmask
        all_pad = kpm.all(dim=-1)
        if all_pad.any():
            kpm = kpm.clone()
            kpm[all_pad, 0] = False
        z_att, _ = self.cross1(self.ln1(q), tok, tok, key_padding_mask=kpm, need_weights=False)
        z = q + z_att
        z = z + self.ff1(self.ln2(z))
        z_n = self.ln3(z)
        z_s, _ = self.self1(z_n, z_n, z_n, need_weights=False)
        z = z + z_s
        z = z + self.ff2(self.ln4(z))
        return z

    def get_zone_tokens(self, lv: torch.Tensor, ar: torch.Tensor, use_cache: bool = False) -> torch.Tensor:
        dev = lv.device
        code = ((lv.long() & 63) << 4) | (ar.long() & 15)
        z_t = self.zone_lut[code].clamp_min(0)
        if use_cache and not self.training:
            z_ids = z_t.detach().cpu().tolist()
            for zi in set(z_ids):
                if zi not in self._zone_cache:
                    with torch.no_grad():
                        self._zone_cache[zi] = self.encode_unique_zones(torch.tensor([zi], dtype=torch.long, device=dev))
            return torch.cat([self._zone_cache[zi] for zi in z_ids], dim=0)
        uniq_t, inv = torch.unique(z_t, return_inverse=True)
        g_uniq = self.encode_unique_zones(uniq_t)
        return g_uniq[inv]


class TypedObjectTokenizer(nn.Module):
    """Encodes 100% of ALL active SM64 objects (ALL 23 `oi` + 14 `of` fields!) via 8 `interact_type`
    specialist encoders -> `n_obj_tok = 32` rich object tokens!"""

    def __init__(self, sch: Schema, d: int = 512, n_obj_tok: int = 32, n_heads: int = 8):
        super().__init__()
        O = sch.oi
        self.o_bhv = O["bhv"]; self.o_it = O["interact_type"]; self.o_is = O["interact_status"]
        self.o_act = O["action"]; self.o_sact = O["sub_action"]; self.o_tmr = O["timer"]
        self.o_hp = O["health"]; self.o_val = O["value"]; self.o_loot = O["loot_coins"]
        self.o_bp = O["beh_params"]; self.o_hstate = O["held_state"]; self.o_intang = O["intangible_timer"]
        self.o_fyaw = O["face_yaw"]; self.o_myaw = O["move_yaw"]; self.o_ayaw = O["angvel_yaw"]
        self.o_af = O["active_flags"]; self.o_held = O["is_held"]; self.o_flr = O["is_floor"]
        self.o_r0 = O["raw0"]; self.o_r1 = O["raw1"]; self.o_r2 = O["raw2"]; self.o_r3 = O["raw3"]

        self.bhv_emb = nn.Embedding(512, 32)
        self.act_emb = nn.Embedding(64, 16)
        # 14 of_norm + 3 rel + 1 rdist + 23 rich int/angle/raw features + 32 bhv + 16 act = 89
        in_dim = 14 + 3 + 1 + 23 + 32 + 16
        self.type_w = nn.Parameter(torch.randn(8, in_dim, d) * (1.0 / math.sqrt(in_dim)))
        self.type_b = nn.Parameter(torch.zeros(8, d))
        self.obj_ln = nn.LayerNorm(d)

        self.obj_q = nn.Parameter(torch.randn(1, n_obj_tok, d) * 0.02)
        self.cross = nn.MultiheadAttention(d, n_heads, dropout=0.05, batch_first=True)
        self.ln1 = nn.LayerNorm(d)
        self.ff = nn.Sequential(nn.Linear(d, d * 2), nn.GELU(), nn.Linear(d * 2, d))
        self.ln2 = nn.LayerNorm(d)

    def forward(self, oi: torch.Tensor, of: torch.Tensor, om: torch.Tensor, mario_pos: torch.Tensor) -> torch.Tensor:
        n_lim = max(1, int(om.bool().sum(-1).max().item()))
        oi, of, om = oi[:, :n_lim], of[:, :n_lim], om[:, :n_lim]
        B = of.shape[0]
        of_f = torch.nan_to_num(of.float(), nan=0.0, posinf=0.0, neginf=0.0).clamp(-20000.0, 20000.0)
        obj_pos = of_f[..., 0:3]
        rel = ((obj_pos - mario_pos[:, None, :]) / 4000.0).clamp(-10.0, 10.0)
        rdist = rel.norm(dim=-1, keepdim=True).clamp_max(5.0)
        of_norm = torch.cat([
            (of_f[..., 0:6] / 4000.0).clamp(-10.0, 10.0),
            (of_f[..., 6:10] / 50.0).clamp(-10.0, 10.0),
            (of_f[..., 10:14] / 300.0).clamp(-10.0, 10.0),
        ], dim=-1)
        bhv_id = oi[..., self.o_bhv].long().abs() % 512
        act_id = oi[..., self.o_act].long().abs() % 64
        it_raw = oi[..., self.o_it]
        is_flr = oi[..., self.o_flr]
        fy = oi[..., self.o_fyaw].float() * ANG2RAD
        my = oi[..., self.o_myaw].float() * ANG2RAD
        int_f = torch.stack([
            (oi[..., self.o_tmr].float() / 300.0).clamp(-3, 3),
            (oi[..., self.o_hp].float() / 10.0).clamp(-3, 3),
            (oi[..., self.o_val].float() / 10.0).clamp(-3, 3),
            (oi[..., self.o_loot].float() / 10.0).clamp(-3, 3),
            (oi[..., self.o_sact].float() / 10.0).clamp(-3, 3),
            (oi[..., self.o_hstate].float() / 4.0).clamp(-2, 2),
            (oi[..., self.o_intang].float() / 60.0).clamp(-2, 2),
            (oi[..., self.o_is].float() / 256.0).clamp(-4, 4),
            ((oi[..., self.o_bp].long() >> 24) & 0xFF).float() / 255.0,
            ((oi[..., self.o_bp].long() >> 16) & 0xFF).float() / 255.0,
            ((oi[..., self.o_bp].long() >> 8) & 0xFF).float() / 255.0,
            torch.sin(fy), torch.cos(fy), torch.sin(my), torch.cos(my),
            (oi[..., self.o_ayaw].float() / 4096.0).clamp(-4, 4),
            (oi[..., self.o_held] > 0).float(),
            (is_flr > 0).float(),
            (oi[..., self.o_af] != 0).float(),
            (oi[..., self.o_r0].float() / 1000.0).clamp(-4, 4),
            (oi[..., self.o_r1].float() / 1000.0).clamp(-4, 4),
            (oi[..., self.o_r2].float() / 1000.0).clamp(-4, 4),
            (oi[..., self.o_r3].float() / 1000.0).clamp(-4, 4),
        ], dim=-1)  # [B, N, 23]

        x = torch.cat([of_norm, rel, rdist, int_f, self.bhv_emb(bhv_id), self.act_emb(act_id)], dim=-1)
        cat = _object_category(it_raw, is_flr)
        all_h = torch.einsum("bni,cid->bncd", x, self.type_w) + self.type_b[None, None, :, :]
        tok = self.obj_ln(Fn.gelu((all_h * Fn.one_hot(cat, 8).to(x.dtype).unsqueeze(-1)).sum(dim=2)))

        kpm = ~(om.bool())
        all_pad = kpm.all(dim=-1)
        if all_pad.any():
            kpm = kpm.clone()
            kpm[all_pad, 0] = False
        q = self.obj_q.expand(B, -1, -1)
        h_att, _ = self.cross(self.ln1(q), tok, tok, key_padding_mask=kpm, need_weights=False)
        h = q + h_att
        h = h + self.ff(self.ln2(h))
        return h  # [B, n_obj_tok, d]


class LayerScaleBlock(nn.Module):
    """Pre-LN FlashAttention Transformer block with learned LayerScale (`init=0.1`) so Mario+Progress tokens
    have 100% clean signal at step 1 while all 6 layers smoothly ramp up joint Geo+Object cross-attention!"""

    def __init__(self, d: int = 512, n_heads: int = 8, ls_init: float = 0.1):
        super().__init__()
        self.ln1 = nn.LayerNorm(d)
        self.attn = nn.MultiheadAttention(d, n_heads, dropout=0.05, batch_first=True)
        self.g1 = nn.Parameter(torch.full((d,), ls_init))
        self.ln2 = nn.LayerNorm(d)
        self.ff = nn.Sequential(nn.Linear(d, d * 4), nn.GELU(), nn.Dropout(0.05), nn.Linear(d * 4, d))
        self.g2 = nn.Parameter(torch.full((d,), ls_init))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.ln1(x)
        a, _ = self.attn(h, h, h, need_weights=False)
        x = x + self.g1 * a
        x = x + self.g2 * self.ff(self.ln2(x))
        return x


class WorldCRLTransformer(nn.Module):
    """Full-Mario-Struct Joint World Transformer (~29M params, d=512, 6 layers):
      Token 0: `[CLS]` (state vs goal)
      Token 1: `Mario_Pos` (3D multi-scale Fourier coords: 1x, 4x, 16x spatial freq!)
      Token 2: `Mario_FullStruct` (ENCODES THE ENTIRE MARIO STRUCT: vel/slide/peak/quicksand/intended_mag,
               yaw/pitch/twirl/slide/intended_yaw + angvel[xyz], ALL 32 exact SM64 `action` flags + action/prev_action embs
               + action_state/arg/timer, ALL 32 `mario_flags` incl. Wing/Metal/Vanish/Normal Cap + cap/invinc/squish/hurt/heal/
               wall_kick/double_jump/frames_since_A_B timers, holding + held_slot + collided_types,
               floor/ceil/wall normals & floor_type & floor_is_obj & moving platform vel, camera state!)
      Token 3: `World_Progress` (level/area/act/course/play_mode/transition/controllable, stars/keys/coins/red_coins/lives,
               ALL 32 `save_flags` incl. Cap Switches & castle doors, ALL 175 individual course-star bits `cs0..cs24`, dialog/menu!)
      Token 4: `Water_Boxes` (water_level + all 4 water box bounds `w0..w3` + Mario-inside-box indicators!)
      Tokens 5..68: `64` cached `G_zone` Typed-Surface Geometry tokens (100% of ALL level triangles!)
      Tokens 69..100: `32` Typed-Object tokens (100% of ALL active objects, all 23 oi + 14 of fields!)

    CRITICAL CONVERGENCE DESIGN:
      Final IQE embedding reads `[CLS_out, Mario_Pos_out, Mario_FullStruct_out, World_Progress_out]`
      (direct residual highway for Mario + Progress while absorbing 6 layers of full joint Geo+Obj attention!).
    """

    def __init__(self, sch: Schema, d: int = 512, n_layers: int = 6, n_heads: int = 8,
                 n_geo_tok: int = 64, n_obj_tok: int = 32, iqe_k: int = 16, iqe_l: int = 16):
        super().__init__()
        self.d = d
        self.n_geo_tok = n_geo_tok
        self.n_obj_tok = n_obj_tok
        self.iqe_k = iqe_k
        self.iqe_l = iqe_l
        G, Fc = sch.gi, sch.gf

        # Store EVERY column index from schema.json!
        self.c_act = G["action"]; self.c_pact = G["prev_action"]; self.c_ast = G["action_state"]
        self.c_aarg = G["action_arg"]; self.c_atmr = G["action_timer"]
        self.c_mflags = G["mario_flags"]; self.c_hp = G["health"]; self.c_captmr = G["cap_timer"]
        self.c_inv = G["invinc_timer"]; self.c_squish = G["squish_timer"]; self.c_hurt = G["hurt_counter"]
        self.c_heal = G["heal_counter"]; self.c_wkt = G["wall_kick_timer"]; self.c_djt = G["double_jump_timer"]
        self.c_fsa = G["frames_since_a"]; self.c_fsb = G["frames_since_b"]
        self.c_yaw = G["yaw"]; self.c_pitch = G["pitch"]
        self.c_avx = G["angvel_x"]; self.c_avy = G["angvel_y"]; self.c_avz = G["angvel_z"]
        self.c_tyaw = G["twirl_yaw"]; self.c_syaw = G["slide_yaw"]; self.c_iyaw = G["intended_yaw"]
        self.c_hold = G["holding"]; self.c_hslot = G["held_slot"]
        self.c_ftype = G["floor_type"]; self.c_fobj = G["floor_is_obj"]; self.c_hw = G["has_wall"]
        self.c_wl = G["water_level"]; self.c_coll = G["collided_types"]
        self.c_cyaw = G["cam_yaw"]; self.c_cmode = G["cam_mode"]; self.c_ccut = G["cam_cutscene"]
        self.c_csel = G["cam_selection"]; self.c_cmf = G["cam_move_flags"]; self.c_csyaw = G["cam_c_side_yaw"]
        self.c_lv = G["level"]; self.c_ar = G["area"]; self.c_actnum = G["act"]; self.c_course = G["course"]
        self.c_pmode = G["play_mode"]; self.c_trans = G["transition"]; self.c_ctrl = G["controllable"]
        self.c_stars = G["stars"]; self.c_keys = G["keys"]; self.c_coins = G["coins"]
        self.c_rcoins = G["red_coins"]; self.c_lives = G["lives"]; self.c_save = G["save_flags"]
        self.c_dlg = G["dialog"]; self.c_dlgst = G["dialog_state"]; self.c_menum = G["menu_mode"]; self.c_actsel = G["act_select"]
        self.c_cs = [G[f"cs{i}"] for i in range(25)]

        self.c_px = Fc["pos_x"]; self.c_py = Fc["pos_y"]; self.c_pz = Fc["pos_z"]
        self.c_vx = Fc["vel_x"]; self.c_vy = Fc["vel_y"]; self.c_vz = Fc["vel_z"]; self.c_fv = Fc["fwd_vel"]
        self.c_svx = Fc["slide_vel_x"]; self.c_svz = Fc["slide_vel_z"]
        self.c_peak = Fc["peak_height"]; self.c_qsand = Fc["quicksand_depth"]; self.c_imag = Fc["intended_mag"]
        self.c_fy = Fc["floor_y"]; self.c_cy = Fc["ceil_y"]
        self.c_fnx = Fc["floor_nx"]; self.c_fny = Fc["floor_ny"]; self.c_fnz = Fc["floor_nz"]
        self.c_wnx = Fc["wall_nx"]; self.c_wny = Fc["wall_ny"]; self.c_wnz = Fc["wall_nz"]
        self.c_fovy = Fc["floor_obj_vy"]; self.c_foy = Fc["floor_obj_y"]
        self.c_wbox = [[Fc[f"w{w}_{k}"] for k in ("id", "lox", "loz", "hix", "hiz", "y")] for w in range(4)]

        # 1) Whole-Level Typed Geometry & Object Tokenizers + Explicit Local Spatial Geo Query!
        self.geo_enc = TypedSurfaceGeoPerceiver(d=d, n_latents=n_geo_tok, n_heads=n_heads)
        self.geo_pos_q = nn.Sequential(nn.Linear(21, d), nn.GELU(), nn.Linear(d, d))
        self.geo_local_cross = nn.MultiheadAttention(d, n_heads, dropout=0.05, batch_first=True)
        self.geo_local_ln = nn.LayerNorm(d)
        self.obj_enc = TypedObjectTokenizer(sch, d=d, n_obj_tok=n_obj_tok, n_heads=n_heads)

        # 2) Rich Multi-Scale Position Token (21 dims: raw + 1x/4x/16x sin/cos!)
        self.pos_tok = nn.Sequential(nn.Linear(21, d), nn.GELU(), nn.Linear(d, d), nn.LayerNorm(d))

        # 3) SUPER-DENSE Full Mario Struct Token (reads EVERYTHING in MarioState + Camera!)
        #    action_emb(32) + prev_action_emb(24) + floor_type_emb(16) + cam_mode_emb(12)
        #    + 32 exact SM64 action bitflags + 32 exact mario_flags bits (caps/punch/kick/teleport!)
        #    + 16 collided_types bits + 47 continuous Mario/kinematics/timers/angles/surfaces/camera floats = 211 dims!
        self.act_emb = nn.Embedding(512, 32)
        self.pact_emb = nn.Embedding(512, 24)
        self.ftype_emb = nn.Embedding(64, 16)
        self.cmode_emb = nn.Embedding(32, 12)
        mario_in_dim = 32 + 24 + 16 + 12 + 32 + 32 + 16 + 55
        self.mario_tok = nn.Sequential(
            nn.Linear(mario_in_dim, d * 2), nn.GELU(), nn.LayerNorm(d * 2),
            nn.Linear(d * 2, d), nn.GELU(), nn.LayerNorm(d),
        )

        # 4) Global World & Progress Token (level/area/act/course + ALL 32 save_flags + ALL 175 course-star bits!)
        self.lv_emb = nn.Embedding(40, 32)
        self.ar_emb = nn.Embedding(8, 12)
        self.course_emb = nn.Embedding(32, 16)
        # 32 + 12 + 16 + 14 scalars + 32 save_flags bits + 175 course-star bits = 281 dims!
        prog_in_dim = 32 + 12 + 16 + 14 + 32 + 175
        self.prog_tok = nn.Sequential(
            nn.Linear(prog_in_dim, d * 2), nn.GELU(), nn.LayerNorm(d * 2),
            nn.Linear(d * 2, d), nn.GELU(), nn.LayerNorm(d),
        )

        # 5) Water-Box & Fluid Environment Token (water_level + 4 water boxes x 7 features = 30 dims)
        self.water_tok = nn.Sequential(nn.Linear(30, d), nn.GELU(), nn.Linear(d, d), nn.LayerNorm(d))

        # Modality embeddings + State/Goal CLS + Learned [MASK] tokens
        self.cls_state = nn.Parameter(torch.randn(1, 1, d) * 0.02)
        self.cls_goal = nn.Parameter(torch.randn(1, 1, d) * 0.02)
        self.mod_emb = nn.Parameter(torch.randn(8, d) * 0.02)  # 0=CLS, 1=Pos, 2=MarioStruct, 3=Progress, 4=GeoLocal, 5=Water, 6=Geo64, 7=Obj32
        self.mask_pos = nn.Parameter(torch.randn(1, 1, d) * 0.02)
        self.mask_mario = nn.Parameter(torch.randn(1, 1, d) * 0.02)
        self.mask_prog = nn.Parameter(torch.randn(1, 1, d) * 0.02)
        self.mask_geo_loc = nn.Parameter(torch.randn(1, 1, d) * 0.02)
        self.mask_obj = nn.Parameter(torch.randn(1, n_obj_tok, d) * 0.02)
        self.goal_mask_proj = nn.Linear(5, d)

        # 6) 6-Layer Pre-LN LayerScale Joint World Transformer (FlashAttention over all 102 tokens!)
        self.world_tf = nn.Sequential(*[LayerScaleBlock(d=d, n_heads=n_heads, ls_init=0.05) for _ in range(n_layers)])
        self.final_ln = nn.LayerNorm(d)

        # 7) Direct Mario+GeoLocal+Progress Residual Readout (`concat([CLS, Pos, MarioStruct, Progress, GeoLocal])` -> `5*d` -> IQE!)
        self.head_state = nn.Sequential(
            nn.Linear(5 * d, d), nn.GELU(), nn.Linear(d, iqe_k * iqe_l),
        )
        self.head_goal = nn.Sequential(
            nn.Linear(5 * d, d), nn.GELU(), nn.Linear(d, iqe_k * iqe_l),
        )
        self.iqe_alpha = nn.Parameter(torch.tensor(0.0))
        self.iqe_scale = nn.Parameter(torch.tensor(3.5))
        self.logit_temp = nn.Parameter(torch.tensor(2.5))

    def _tokenize(self, gi, gf, oi, of, om, g_zone_override=None, use_geo_cache: bool = False):
        gf_f = torch.nan_to_num(gf.float(), nan=0.0, posinf=0.0, neginf=0.0).clamp(-20000.0, 20000.0)
        pos = torch.stack([gf_f[:, self.c_px], gf_f[:, self.c_py], gf_f[:, self.c_pz]], dim=-1)
        lv = gi[:, self.c_lv].clamp(0, 39)
        ar = gi[:, self.c_ar].clamp(0, 7)

        # 1) Multi-scale Fourier 3D Position Token (1x, 4x, 16x spatial frequencies!)
        pn = (pos / 4000.0).clamp(-10.0, 10.0)
        pos_fourier = torch.cat([
            pn,
            torch.sin(pn * math.pi), torch.cos(pn * math.pi),
            torch.sin(pn * 4.0 * math.pi), torch.cos(pn * 4.0 * math.pi),
            torch.sin(pn * 16.0 * math.pi), torch.cos(pn * 16.0 * math.pi),
        ], dim=-1)
        t_pos = self.pos_tok(pos_fourier).unsqueeze(1)

        # 2) FULL MARIO STRUCT + CAMERA TOKEN!
        act_raw = gi[:, self.c_act]
        pact_raw = gi[:, self.c_pact]
        # Hash exact SM64 action ID cleanly into 512 buckets + preserve ALL 32 exact SM64 action flag bits!
        act_id = ((act_raw.long() & 0x1FF) ^ ((act_raw.long() >> 9) & 0x1FF)) % 512
        pact_id = ((pact_raw.long() & 0x1FF) ^ ((pact_raw.long() >> 9) & 0x1FF)) % 512
        act_bits = _unpack_bits(act_raw, 32)
        mf_bits = _unpack_bits(gi[:, self.c_mflags], 32)  # ALL 32 Mario flags (Normal/Vanish/Metal/Wing Cap, punch, kick, etc.)
        coll_bits = _unpack_bits(gi[:, self.c_coll], 16)

        yaw = gi[:, self.c_yaw].float() * ANG2RAD
        pitch = gi[:, self.c_pitch].float() * ANG2RAD
        tyaw = gi[:, self.c_tyaw].float() * ANG2RAD
        syaw = gi[:, self.c_syaw].float() * ANG2RAD
        iyaw = gi[:, self.c_iyaw].float() * ANG2RAD
        cyaw = gi[:, self.c_cyaw].float() * ANG2RAD
        csyaw = gi[:, self.c_csyaw].float() * ANG2RAD

        m_floats = torch.stack([
            # Velocities & momentum (9)
            (gf_f[:, self.c_vx] / 50.0).clamp(-10, 10), (gf_f[:, self.c_vy] / 50.0).clamp(-10, 10),
            (gf_f[:, self.c_vz] / 50.0).clamp(-10, 10), (gf_f[:, self.c_fv] / 50.0).clamp(-10, 10),
            (gf_f[:, self.c_svx] / 50.0).clamp(-10, 10), (gf_f[:, self.c_svz] / 50.0).clamp(-10, 10),
            ((gf_f[:, self.c_peak] - pos[:, 1]) / 1000.0).clamp(-6, 6),
            (gf_f[:, self.c_qsand] / 100.0).clamp(-2, 4),
            (gf_f[:, self.c_imag] / 32.0).clamp(-2, 2),
            # Angles & angular velocities (17)
            torch.sin(yaw), torch.cos(yaw), torch.sin(pitch), torch.cos(pitch),
            torch.sin(tyaw), torch.cos(tyaw), torch.sin(syaw), torch.cos(syaw),
            torch.sin(iyaw), torch.cos(iyaw),
            (gi[:, self.c_avx].float() / 4096.0).clamp(-4, 4),
            (gi[:, self.c_avy].float() / 4096.0).clamp(-4, 4),
            (gi[:, self.c_avz].float() / 4096.0).clamp(-4, 4),
            torch.sin(cyaw), torch.cos(cyaw), torch.sin(csyaw), torch.cos(csyaw),
            # Action state machine & all Mario timers/counters (12)
            (gi[:, self.c_ast].float() / 8.0).clamp(-4, 4),
            (gi[:, self.c_aarg].float() / 8.0).clamp(-4, 4),
            (gi[:, self.c_atmr].float() / 60.0).clamp(0, 6),
            (gi[:, self.c_hp].float() / 2176.0).clamp(0, 1.5),
            (gi[:, self.c_captmr].float() / 600.0).clamp(0, 4),
            (gi[:, self.c_inv].float() / 60.0).clamp(0, 4),
            (gi[:, self.c_squish].float() / 30.0).clamp(0, 4),
            (gi[:, self.c_hurt].float() / 16.0).clamp(0, 4),
            (gi[:, self.c_heal].float() / 16.0).clamp(0, 4),
            (gi[:, self.c_wkt].float() / 5.0).clamp(0, 2),
            (gi[:, self.c_djt].float() / 5.0).clamp(0, 2),
            ((gi[:, self.c_fsa].float().clamp(0, 30) - gi[:, self.c_fsb].float().clamp(0, 30)) / 30.0),
            # Holding, floor/wall/ceiling contact & camera flags (9)
            (gi[:, self.c_hold] > 0).float(),
            (gi[:, self.c_hslot].float() / 240.0).clamp(-1, 2),
            (gi[:, self.c_fobj] > 0).float(),
            (gi[:, self.c_hw] > 0).float(),
            ((pos[:, 1] - gf_f[:, self.c_fy]) / 500.0).clamp(-4, 4),
            ((gf_f[:, self.c_cy] - pos[:, 1]) / 1000.0).clamp(-4, 4),
            ((gf_f[:, self.c_foy] - pos[:, 1]) / 500.0).clamp(-4, 4),
            (gf_f[:, self.c_fovy] / 50.0).clamp(-4, 4),
            gf_f[:, self.c_fnx].clamp(-2, 2), gf_f[:, self.c_fny].clamp(-2, 2), gf_f[:, self.c_fnz].clamp(-2, 2),
            gf_f[:, self.c_wnx].clamp(-2, 2), gf_f[:, self.c_wny].clamp(-2, 2), gf_f[:, self.c_wnz].clamp(-2, 2),
            (gi[:, self.c_ccut] > 0).float(),
            (gi[:, self.c_csel].float() / 16.0).clamp(-2, 2),
            (gi[:, self.c_cmf].float() / 256.0).clamp(-4, 4),
        ], dim=-1)  # 9+17+12+17 = 55 continuous Mario/surface/camera floats!
        t_mario = self.mario_tok(torch.cat([
            self.act_emb(act_id), self.pact_emb(pact_id),
            self.ftype_emb(gi[:, self.c_ftype].long().abs() % 64),
            self.cmode_emb(gi[:, self.c_cmode].long().abs() % 32),
            act_bits, mf_bits, coll_bits, m_floats,
        ], dim=-1)).unsqueeze(1)

        # 3) GLOBAL WORLD & PROGRESS TOKEN (ALL 32 save_flags + ALL 175 course-star bits!)
        sf_bits = _unpack_bits(gi[:, self.c_save], 32)
        cs_bits = torch.cat([_unpack_bits(gi[:, c], 7) for c in self.c_cs], dim=-1)  # 25 * 7 = 175 exact star bits!
        p_scalars = torch.stack([
            gi[:, self.c_stars].float() / 120.0,
            gi[:, self.c_keys].float() / 2.0,
            (gi[:, self.c_coins].float() / 100.0).clamp(0, 2),
            (gi[:, self.c_rcoins].float() / 8.0).clamp(0, 2),
            (gi[:, self.c_lives].float() / 10.0).clamp(0, 4),
            (gi[:, self.c_actnum].float() / 6.0).clamp(0, 2),
            (gi[:, self.c_pmode].float() / 4.0).clamp(0, 2),
            (gi[:, self.c_trans] != 0).float(),
            (gi[:, self.c_ctrl] > 0).float(),
            (gi[:, self.c_dlg] >= 0).float(),
            (gi[:, self.c_dlgst].float() / 4.0).clamp(0, 2),
            (gi[:, self.c_menum] >= 0).float(),
            (gi[:, self.c_actsel] > 0).float(),
            (gi[:, self.c_fsa].float().clamp(0, 30) / 30.0),
        ], dim=-1)  # 14 scalars
        t_prog = self.prog_tok(torch.cat([
            self.lv_emb(lv), self.ar_emb(ar), self.course_emb(gi[:, self.c_course].long().clamp(0, 31)),
            p_scalars, sf_bits, cs_bits,
        ], dim=-1)).unsqueeze(1)

        # 4) WATER BOXES + FLOOR/WALL NORMALS TOKEN!
        wl = (gi[:, self.c_wl].float() / 4000.0).clamp(-4, 4)
        subm = ((gi[:, self.c_wl].float() - pos[:, 1]) / 1000.0).clamp(-4, 4)
        wb_feats = [wl, subm]
        for wb in self.c_wbox:
            wid = (gf_f[:, wb[0]] >= 0).float()
            lox, loz, hix, hiz, wy = gf_f[:, wb[1]], gf_f[:, wb[2]], gf_f[:, wb[3]], gf_f[:, wb[4]], gf_f[:, wb[5]]
            inside = ((pos[:, 0] >= lox) & (pos[:, 0] <= hix) & (pos[:, 2] >= loz) & (pos[:, 2] <= hiz) & (wid > 0)).float()
            wb_feats.extend([
                wid, inside,
                ((lox - pos[:, 0]) / 4000.0).clamp(-4, 4), ((hix - pos[:, 0]) / 4000.0).clamp(-4, 4),
                ((loz - pos[:, 2]) / 4000.0).clamp(-4, 4), ((hiz - pos[:, 2]) / 4000.0).clamp(-4, 4),
                ((wy - pos[:, 1]) / 2000.0).clamp(-4, 4),
            ])
        t_water = self.water_tok(torch.stack(wb_feats, dim=-1)).unsqueeze(1)  # 2 + 4*7 = 30 dims!

        # 5) 100% Static Geometry (`64` cached `G_zone` tokens + Explicit Local Spatial Query!) & 100% Active Objects
        t_geo = g_zone_override if g_zone_override is not None else self.geo_enc.get_zone_tokens(lv, ar, use_cache=use_geo_cache)
        q_loc = self.geo_pos_q(pos_fourier).unsqueeze(1)
        g_loc_att, _ = self.geo_local_cross(q_loc, t_geo, t_geo, need_weights=False)
        t_geo_loc = self.geo_local_ln(q_loc + g_loc_att)
        t_obj = self.obj_enc(oi, of, om, pos)
        return t_pos, t_mario, t_prog, t_geo_loc, t_water, t_geo, t_obj

    def encode_state(self, gi, gf, oi, of, om, g_zone_override=None, use_geo_cache: bool = False) -> torch.Tensor:
        t_pos, t_mario, t_prog, t_geo_loc, t_water, t_geo, t_obj = self._tokenize(gi, gf, oi, of, om, g_zone_override, use_geo_cache)
        B = t_pos.shape[0]
        seq = torch.cat([
            self.cls_state.expand(B, -1, -1) + self.mod_emb[0],
            t_pos + self.mod_emb[1],
            t_mario + self.mod_emb[2],
            t_prog + self.mod_emb[3],
            t_geo_loc + self.mod_emb[4],
            t_water + self.mod_emb[5],
            t_geo + self.mod_emb[6],
            t_obj + self.mod_emb[7],
        ], dim=1)  # [B, 102, d]
        out = self.final_ln(self.world_tf(seq))
        fused = out[:, 0:5].reshape(B, 5 * self.d)
        return self.head_state(fused).view(B, self.iqe_k, self.iqe_l)

    def encode_goal(self, gi, gf, oi, of, om, m_pos, m_kin, m_flag, m_geo, m_obj,
                    g_zone_override=None, use_geo_cache: bool = False) -> torch.Tensor:
        t_pos, t_mario, t_prog, t_geo_loc, t_water, t_geo, t_obj = self._tokenize(gi, gf, oi, of, om, g_zone_override, use_geo_cache)
        B = t_pos.shape[0]
        t_pos = torch.where(m_pos[:, None, None], t_pos, self.mask_pos.expand(B, -1, -1))
        t_mario = torch.where(m_kin[:, None, None], t_mario, self.mask_mario.expand(B, -1, -1))
        t_prog = torch.where(m_flag[:, None, None], t_prog, self.mask_prog.expand(B, -1, -1))
        t_geo_loc = torch.where(m_geo[:, None, None], t_geo_loc, self.mask_geo_loc.expand(B, -1, -1))
        t_obj = torch.where(m_obj[:, None, None], t_obj, self.mask_obj.expand(B, -1, -1))
        m_vec = torch.stack([m_pos, m_kin, m_flag, m_geo, m_obj], dim=-1).to(t_pos.dtype)
        cls_g = self.cls_goal.expand(B, -1, -1) + self.goal_mask_proj(m_vec).unsqueeze(1)
        seq = torch.cat([
            cls_g + self.mod_emb[0],
            t_pos + self.mod_emb[1],
            t_mario + self.mod_emb[2],
            t_prog + self.mod_emb[3],
            t_geo_loc + self.mod_emb[4],
            t_water + self.mod_emb[5],
            t_geo + self.mod_emb[6],
            t_obj + self.mod_emb[7],
        ], dim=1)
        out = self.final_ln(self.world_tf(seq))
        fused = out[:, 0:5].reshape(B, 5 * self.d)
        return self.head_goal(fused).view(B, self.iqe_k, self.iqe_l)

    def iqe_distance(self, phi_s: torch.Tensor, psi_g: torch.Tensor) -> torch.Tensor:
        with torch.autocast("cuda", enabled=False):
            comp = iqe(phi_s.float(), psi_g.float()).clamp_min(0.0)
            a = torch.sigmoid(self.iqe_alpha)
            return ((a * comp.max(-1).values + (1.0 - a) * comp.mean(-1)) * torch.exp(self.iqe_scale.clamp(-2.0, 7.0))).clamp_min(0.0)


class MultiHorizonCRLCorpus:
    """Samples 3 ordered future positives (`short`, `med`, `long` along exact `prev`-chain)
    + Reverse-time hard neg + Hard Euclidean-trap neg + Medium (25th-65th pct) spatial neg!"""

    def __init__(self, source_specs: list, sch: Schema):
        self.sch = sch
        self.c_lv = sch.gi["level"]; self.c_ar = sch.gi["area"]; self.c_ctrl = sch.gi["controllable"]
        self.c_px = sch.gf["pos_x"]; self.c_py = sch.gf["pos_y"]; self.c_pz = sch.gf["pos_z"]
        self.movies, self.weights = [], []
        for name, dirs, w in source_specs:
            vdirs = [d for d in dirs if os.path.isdir(d) and glob.glob(os.path.join(d, "s*"))]
            if not vdirs:
                continue
            st = _LiteStore(vdirs, sch=sch)
            gi, gf, prev, frame = st.gi, st.gf, st.prev, st.frame
            pos = np.stack([gf[:, self.c_px], gf[:, self.c_py], gf[:, self.c_pz]], -1).astype(np.float32)
            lv, ar = gi[:, self.c_lv], gi[:, self.c_ar]
            N = st.N
            anc = np.full((9, N), -1, dtype=np.int32)
            anc[0] = prev.astype(np.int32)
            for b in range(1, 9):
                p = anc[b - 1]
                anc[b] = np.where(p >= 0, anc[b - 1, np.maximum(p, 0)], -1)
            valid_long = np.flatnonzero((gi[:, self.c_ctrl] == 1) & (anc[6] >= 0) & (lv > 1))
            if len(valid_long) < 512:
                continue
            ctrl_idx = np.flatnonzero((gi[:, self.c_ctrl] == 1) & (lv > 1))
            stride = max(1, len(ctrl_idx) // 45000)
            by_zone = {}
            for idx in ctrl_idx[::stride]:
                by_zone.setdefault((int(lv[idx]), int(ar[idx])), []).append(int(idx))
            by_zone = {k: np.array(v, dtype=np.int32) for k, v in by_zone.items() if len(v) >= 64}
            self.movies.append(dict(name=name, store=st, gi=gi, gf=gf, pos=pos, lv=lv, ar=ar,
                                    frame=frame, anc=anc, valid_long=valid_long, by_zone=by_zone))
            self.weights.append(float(w))
            print(f"  [V3Corpus] {name:16s}: {N:9,d} samples | {len(valid_long):8,d} long_end | {len(by_zone):2d} zones", flush=True)
        self.weights = np.array(self.weights, dtype=np.float64)
        self.weights /= self.weights.sum()

    @staticmethod
    def _walk(anc: np.ndarray, idx: int, hops: int) -> int:
        cur, b, h = idx, 0, hops
        while h > 0 and cur >= 0 and b < anc.shape[0]:
            if h & 1:
                nxt = int(anc[b, cur])
                if nxt < 0:
                    return cur
                cur = nxt
            h >>= 1
            b += 1
        return cur

    def sample_batch(self, B: int, rng: np.random.Generator):
        m_picks = rng.choice(len(self.movies), size=B, p=self.weights)
        idx_by_m = {}
        dt1 = np.zeros(B, np.float32); dt2 = np.zeros(B, np.float32); dt3 = np.zeros(B, np.float32)
        slots = [None] * B

        for bi in range(B):
            mi = int(m_picks[bi])
            m = self.movies[mi]
            anc = m["anc"]
            j3 = int(m["valid_long"][int(rng.integers(len(m["valid_long"])))])
            h_tot = int(rng.integers(24, 155))  # ~96..620f (matches true SM64 navigation horizon!)
            ci = self._walk(anc, j3, h_tot)
            h1 = int(rng.integers(3, max(4, min(20, h_tot // 3))))
            h2 = int(rng.integers(max(h1 + 4, h_tot // 3), max(h1 + 6, (2 * h_tot) // 3)))
            j2 = self._walk(anc, j3, max(1, h_tot - h2))
            j1 = self._walk(anc, j3, max(1, h_tot - h1))

            f_s = int(m["frame"][ci])
            dt1[bi] = float(np.clip(int(m["frame"][j1]) - f_s, 4, 1000))
            dt2[bi] = float(np.clip(int(m["frame"][j2]) - f_s, dt1[bi] + 4, 1000))
            dt3[bi] = float(np.clip(int(m["frame"][j3]) - f_s, dt2[bi] + 4, 1200))

            j_rev = self._walk(anc, ci, int(rng.integers(14, 110)))
            if j_rev == ci:
                j_rev = int(m["valid_long"][int(rng.integers(len(m["valid_long"])))])

            zkey = (int(m["lv"][ci]), int(m["ar"][ci]))
            zpool = m["by_zone"].get(zkey)
            j_hard, j_med = j_rev, j_rev
            if zpool is not None and len(zpool) >= 48:
                cands = zpool[rng.integers(len(zpool), size=64)]
                far_t = cands[np.abs(m["frame"][cands] - f_s) > 360]
                if len(far_t) >= 8:
                    ds_e = np.linalg.norm(m["pos"][far_t] - m["pos"][ci][None, :], axis=-1)
                    ord_e = np.argsort(ds_e)
                    j_hard = int(far_t[ord_e[0]])
                    lo, hi = int(0.25 * len(ord_e)), max(int(0.25 * len(ord_e)) + 1, int(0.65 * len(ord_e)))
                    j_med = int(far_t[ord_e[int(rng.integers(lo, hi))]])

            slots[bi] = (mi, ci, j1, j2, j3, j_rev, j_med, j_hard)
            idx_by_m.setdefault(mi, []).append(bi)

        sch = self.sch
        def _empty():
            return dict(
                gi=np.zeros((B, sch.n_gi), np.int32), gf=np.zeros((B, sch.n_gf), np.float32),
                oi=np.zeros((B, sch.max_obj, sch.n_oi), np.int32), of=np.zeros((B, sch.max_obj, sch.n_of), np.float32),
                om=np.zeros((B, sch.max_obj), bool),
            )
        keys = ("s", "p1", "p2", "p3", "rev", "med", "hard")
        outs = {k: _empty() for k in keys}
        for mi, bis in idx_by_m.items():
            m = self.movies[mi]
            st = m["store"]
            for pos_i, k in enumerate(keys, start=1):
                idxs = np.array([slots[bi][pos_i] for bi in bis], dtype=np.int64)
                outs[k]["gi"][bis] = m["gi"][idxs]
                outs[k]["gf"][bis] = m["gf"][idxs]
                oi, of, om = st.objects(idxs)
                outs[k]["oi"][bis] = oi; outs[k]["of"][bis] = of; outs[k]["om"][bis] = om

        out = {k: {kk: torch.from_numpy(vv) for kk, vv in d.items()} for k, d in outs.items()}
        out["dt1"] = torch.from_numpy(dt1); out["dt2"] = torch.from_numpy(dt2); out["dt3"] = torch.from_numpy(dt3)
        return out


def _to_dev(d, dev):
    return {k: ({kk: vv.to(dev, non_blocking=True) for kk, vv in v.items()} if isinstance(v, dict) else v.to(dev, non_blocking=True)) for k, v in d.items()}


def _sample_goal_masks(B: int, dev: torch.device):
    u = torch.rand(B, device=dev)
    m_pos = (u < 0.60) | (u >= 0.80)
    m_kin = u < 0.35
    m_flag = u < 0.80
    m_geo = m_pos
    m_obj = u < 0.35
    return m_pos, m_kin, m_flag, m_geo, m_obj


def compute_v2_loss(model: WorldCRLTransformer, bt: dict):
    B = bt["dt1"].shape[0]
    dev = bt["dt1"].device
    mp, mk, mf, mg, mo = _sample_goal_masks(B, dev)

    keys = ("s", "p1", "p2", "p3", "rev", "med", "hard")
    all_lv = torch.cat([bt[k]["gi"][:, model.c_lv].clamp(0, 39) for k in keys], dim=0)
    all_ar = torch.cat([bt[k]["gi"][:, model.c_ar].clamp(0, 7) for k in keys], dim=0)
    all_gz = model.geo_enc.get_zone_tokens(all_lv, all_ar, use_cache=False)
    gz = {k: all_gz[i * B:(i + 1) * B] for i, k in enumerate(keys)}

    s = bt["s"]
    phi_s = model.encode_state(s["gi"], s["gf"], s["oi"], s["of"], s["om"], g_zone_override=gz["s"])

    def _enc_g(k, gi_ov=None):
        d = bt[k]
        return model.encode_goal(gi_ov if gi_ov is not None else d["gi"], d["gf"], d["oi"], d["of"], d["om"],
                                 mp, mk, mf, mg, mo, g_zone_override=gz[k])

    psi_1 = _enc_g("p1")
    psi_2 = _enc_g("p2")
    psi_3 = _enc_g("p3")
    psi_r = _enc_g("rev")
    psi_m = _enc_g("med")
    psi_h = _enc_g("hard")

    pick = torch.randint(0, 3, (B,), device=dev)
    psi_p = torch.where((pick == 0)[:, None, None], psi_1, torch.where((pick == 1)[:, None, None], psi_2, psi_3))
    dt_p = torch.where(pick == 0, bt["dt1"], torch.where(pick == 1, bt["dt2"], bt["dt3"]))
    gi_wf = bt["p2"]["gi"].clone()
    gi_wf[:, model.c_stars] = (gi_wf[:, model.c_stars] + torch.randint(1, 5, (B,), device=dev)) % 121
    gi_wf[:, model.c_rcoins] = (gi_wf[:, model.c_rcoins] + torch.randint(1, 5, (B,), device=dev)) % 9
    gi_wf[:, model.c_save] = gi_wf[:, model.c_save] ^ (1 << torch.randint(0, 12, (B,), device=dev))
    psi_wf = _enc_g("p2", gi_ov=gi_wf)

    d_mat = model.iqe_distance(phi_s[:, None, :, :], psi_p[None, :, :, :])
    d_pos = torch.diagonal(d_mat)
    d1 = model.iqe_distance(phi_s, psi_1)
    d2 = model.iqe_distance(phi_s, psi_2)
    d3 = model.iqe_distance(phi_s, psi_3)
    d_rev = model.iqe_distance(phi_s, psi_r)
    d_med = model.iqe_distance(phi_s, psi_m)
    d_hard = model.iqe_distance(phi_s, psi_h)
    d_wf = model.iqe_distance(phi_s, psi_wf)

    tau = torch.exp(model.logit_temp.clamp(-1.0, 4.0))
    lp = lambda d: torch.log1p(d / 30.0)
    e_wf_m = torch.where(mf, -lp(d_wf) * tau, torch.full_like(d_wf, -1e4))
    logits = torch.cat([
        -lp(d_mat) * tau,
        (-lp(d_rev) * tau + math.log(2.0))[:, None],
        (-lp(d_med) * tau + math.log(2.0))[:, None],
        (-lp(d_hard) * tau + math.log(2.5))[:, None],
        (e_wf_m + math.log(2.0))[:, None],
    ], dim=1)
    targets = torch.arange(B, device=dev)
    loss_nce = Fn.cross_entropy(logits, targets)

    eye_m = torch.eye(B, dtype=torch.bool, device=dev)
    semi_mask = (~eye_m) & (d_mat > 0.75 * d_pos[:, None])
    d_semi = torch.where(semi_mask, d_mat, torch.full_like(d_mat, 1e6)).min(dim=1).values
    has_semi = semi_mask.any(dim=1).float()
    loss_semi = (Fn.relu(lp(d_pos) - lp(d_semi) + 0.30) * has_semi).sum() / has_semi.sum().clamp_min(1.0)

    loss_mono = (
        Fn.relu(lp(d1) - lp(d2) + 0.22).mean()
        + Fn.relu(lp(d2) - lp(d3) + 0.22).mean()
        + Fn.relu(lp(d1) - lp(d3) + 0.45).mean()
    )
    loss_cal = (
        Fn.smooth_l1_loss(lp(d1), lp(bt["dt1"]))
        + Fn.smooth_l1_loss(lp(d2), lp(bt["dt2"]))
        + Fn.smooth_l1_loss(lp(d3), lp(bt["dt3"]))
    ) / 3.0

    loss_asym = Fn.relu(lp(d_pos) - lp(d_rev) + 0.22).mean()
    loss_med = Fn.relu(lp(d_pos) - lp(d_med) + 0.22).mean()
    loss_hard = Fn.relu(lp(d_pos) - lp(d_hard) + 0.25).mean()
    loss_wf = (Fn.relu(lp(d2) - lp(d_wf) + 0.20) * mf.float()).sum() / mf.float().sum().clamp_min(1.0)

    # Gentle VICReg variance floor (keeps phi/psi from collapsing to a constant vector early in Transformer training!)
    loss_var = (
        Fn.relu(0.40 - phi_s.float().reshape(B, -1).std(dim=0)).mean()
        + Fn.relu(0.40 - psi_p.float().reshape(B, -1).std(dim=0)).mean()
    )

    loss = (
        1.5 * loss_nce
        + 0.55 * loss_cal
        + 0.45 * loss_mono
        + 0.25 * loss_semi
        + 0.40 * loss_asym
        + 0.25 * loss_med
        + 0.45 * loss_hard
        + 0.30 * loss_wf
        + 0.30 * loss_var
    )

    with torch.no_grad():
        top1 = float((logits.argmax(dim=1) == targets).float().mean())
        top5 = float((logits.topk(5, dim=1).indices == targets[:, None]).any(dim=1).float().mean())
        mono_acc = float(((d1 < d2) & (d2 < d3)).float().mean())
        asym_acc = float((d_pos < d_rev).float().mean())
        med_acc = float((d_pos < d_med).float().mean())
        hard_acc = float((d_pos < d_hard).float().mean())
        flag_acc = float(((d2 < d_wf).float() * mf.float()).sum() / mf.float().sum().clamp_min(1.0))
        rel_err = float(((d_pos - dt_p).abs() / dt_p.clamp_min(15.0)).mean())
        all_dt = torch.cat([bt["dt1"], bt["dt2"], bt["dt3"]]).cpu().numpy()
        all_dp = torch.cat([d1, d2, d3]).float().cpu().numpy()
        rho = float(spearmanr(all_dt, all_dp).statistic)

    return loss, dict(loss=float(loss.detach()), nce=float(loss_nce.detach()), top1=top1, top5=top5,
                      mono=mono_acc, asym=asym_acc, med=med_acc, hard=hard_acc, flag=flag_acc, iqe=rel_err, rho=rho)


@torch.no_grad()
def eval_v2(model: WorldCRLTransformer, va_corpus: MultiHorizonCRLCorpus, dev: torch.device, n_batches: int = 10, B: int = 64):
    model.eval()
    rng = np.random.default_rng(12345)
    agg = {}
    for _ in range(n_batches):
        bt = _to_dev(va_corpus.sample_batch(B, rng), dev)
        with torch.autocast("cuda", torch.bfloat16):
            _, m = compute_v2_loss(model, bt)
        for k, v in m.items():
            agg[k] = agg.get(k, 0.0) + v / n_batches
    return agg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=2600)
    ap.add_argument("--batch", type=int, default=64)
    ap.add_argument("--d", type=int, default=512)
    ap.add_argument("--layers", type=int, default=6)
    ap.add_argument("--lr", type=float, default=3.2e-4)
    ap.add_argument("--out", default=os.path.join(E.CKPT_DIR, "world_crl_v3_fullmario_tf.pt"))
    args = ap.parse_args()

    dev = torch.device("cuda")
    torch.backends.cuda.matmul.allow_tf32 = True
    sch = Schema()
    data_root = os.path.join(BACKBONE_DIR, "data")

    print("=== Loading WorldCRL-V3 Full-Mario Joint Transformer Corpus (ZERO held-70star!) ===", flush=True)
    obrrt2_dirs = sorted(glob.glob(os.path.join(data_root, "v10_obrrt2", "b2-*")))
    tr_corpus = MultiHorizonCRLCorpus([
        ("tas120", [os.path.join(data_root, "tas120")], 0.16),
        ("tas_2012", [os.path.join(data_root, "v8/tas_2012")], 0.14),
        ("tas_rikku", [os.path.join(data_root, "v8/tas_rikku")], 0.14),
        ("obrrt2_trees", obrrt2_dirs, 0.24),
        ("her_selfplay", [os.path.join(data_root, "v9/her_selfplay")], 0.08),
        ("rl_winners", [os.path.join(data_root, "v10/rl_winners"), os.path.join(data_root, "v13/rl_winners")], 0.08),
        ("wall_escapes", [os.path.join(data_root, "v12/wall_escapes")], 0.08),
        ("acrobatics", [os.path.join(data_root, "v15/acrobatics")], 0.08),
    ], sch)
    va_corpus = MultiHorizonCRLCorpus([("held_70star", [os.path.join(data_root, "v8/held_70star")], 1.0)], sch)

    model = WorldCRLTransformer(sch, d=args.d, n_layers=args.layers, n_heads=8).to(dev)
    n_p = sum(p.numel() for p in model.parameters()) / 1e6
    print(f"[WorldCRL-V3-FullMario-TF] Params={n_p:.2f}M | d={args.d} | layers={args.layers} | Zones={model.geo_enc.n_zones}", flush=True)

    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    def lr_fn(st):
        if st < 100:
            return float(st + 1) / 100.0
        p = float(st - 100) / max(1, args.steps - 100)
        return 0.06 + 0.94 * 0.5 * (1.0 + math.cos(math.pi * p))
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lr_fn)
    rng = np.random.default_rng(2026)

    t0 = time.time()
    best_sc = -1e9
    with mlf.start_run("taswm-world-crl", f"world_crl_v3_fullmario_d{args.d}_L{args.layers}", vars(args)):
        for st in range(1, args.steps + 1):
            model.train()
            bt = _to_dev(tr_corpus.sample_batch(args.batch, rng), dev)
            with torch.autocast("cuda", torch.bfloat16):
                loss, m = compute_v2_loss(model, bt)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.5)
            opt.step()
            sched.step()

            if st % 200 == 0 or st == 1:
                print(
                    f"  [step {st:4d}/{args.steps} | {time.time()-t0:5.1f}s] loss={m['loss']:.3f} rho={m['rho']:.3f} "
                    f"mono={100*m['mono']:4.1f}% top1={100*m['top1']:4.1f}% hard={100*m['hard']:4.1f}% "
                    f"med={100*m['med']:4.1f}% asym={100*m['asym']:4.1f}% flag={100*m['flag']:4.1f}% iqe={m['iqe']:.2f}",
                    flush=True,
                )
                mlf.log_metrics({f"tr_{k}": v for k, v in m.items()}, step=st)

            if st % 400 == 0 or st == args.steps:
                mv = eval_v2(model, va_corpus, dev, n_batches=10, B=64)
                print(
                    f"    [HELD-70star @ {st:4d}] rho={mv['rho']:.3f} mono={100*mv['mono']:4.1f}% top1={100*mv['top1']:4.1f}% "
                    f"top5={100*mv['top5']:4.1f}% | hard={100*mv['hard']:4.1f}% med={100*mv['med']:4.1f}% "
                    f"asym={100*mv['asym']:4.1f}% flag={100*mv['flag']:4.1f}% | iqe={mv['iqe']:.2f}",
                    flush=True,
                )
                mlf.log_metrics({f"va_{k}": v for k, v in mv.items()}, step=st)
                sc = mv["rho"] + mv["mono"] + mv["hard"] + mv["asym"] + 0.5 * mv["med"] + 0.5 * mv["top1"] - 0.5 * mv["iqe"]
                if sc > best_sc:
                    best_sc = sc
                    torch.save(dict(
                        arch="WorldCRLTransformerV3",
                        cfg=dict(d=args.d, n_layers=args.layers, n_heads=8, n_geo_tok=model.n_geo_tok,
                                 n_obj_tok=model.n_obj_tok, iqe_k=model.iqe_k, iqe_l=model.iqe_l),
                        model=model.state_dict(), metrics=mv, step=st,
                    ), args.out)

    model.eval()
    bt_sp = _to_dev(va_corpus.sample_batch(64, rng), dev)
    with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
        _ = model.encode_state(bt_sp["s"]["gi"], bt_sp["s"]["gf"], bt_sp["s"]["oi"], bt_sp["s"]["of"], bt_sp["s"]["om"], use_geo_cache=True)
        torch.cuda.synchronize()
        ts0 = time.time()
        for _ in range(20):
            _ = model.encode_state(bt_sp["s"]["gi"], bt_sp["s"]["gf"], bt_sp["s"]["oi"], bt_sp["s"]["of"], bt_sp["s"]["om"], use_geo_cache=True)
        torch.cuda.synchronize()
        ms_per_64 = (time.time() - ts0) / 20.0 * 1000.0
    print(f"[WorldCRL-V3-FullMario-TF DONE in {time.time()-t0:.1f}s] Saved -> {args.out} | Cached-zone speed: {ms_per_64:.2f}ms / 64 cells ({ms_per_64/64:.3f}ms/cell)!", flush=True)


if __name__ == "__main__":
    main()
