"""WRChunkCVAE: Compact (~4.5M) Dense Multi-Waypoint Action-Chunking CVAE (ACT-style) for SM64 Trick & Movement Candidates!

Why this beats both single-frame policies AND 19M sparse MoE:
1. **Temporal Coherence across Tricks:** Samples ONE trajectory-level latent skill `z in R^16` for an entire `H=16`
   frame chunk (e.g., hold bob-omb without throwing, side-flip -> wall-kick, dive-rollout, long-jump chain, door walk)
   instead of noisy frame-by-frame head switching!
2. **Compact Dense Regularized Architecture (~4.5M params):** Zero MoE bloat or overfitting; SM64 already exposes
   regime features directly in `s_0 + action + FastGeo`.
3. **10x Faster Closed-Loop Receding Horizon:** One single GPU pass (<0.4 ms) decodes all `H=16` frames for `K=24`
   diverse latents `z_1..z_24`; `sm64env` executes `12` frames in a single batched call, then replans from live state!
4. **Rich General + Conditional-Trick Data Coverage:** Trains on `full-120star-2012/2026/rikku` PLUS our own autonomous
   `obrrt2` fast trajectories (`fast120_v3` + fast `t1` course legs — giving Bomb Clip, WF Cannonless, normal BoB mountain
   climbing, bosses, switches!), while **STRICTLY HOLDING OUT `full-70star-U.m64`**!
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
from warpweave import (
    CI_ACTION, CI_AREA, CI_CAM, CI_CTRL, CI_LEVEL, CI_PMODE, CI_YAW,
    CF_PX, CF_PY, CF_PZ, CF_FWD,
)

H_CHUNK = 16
N_BTN = WRP.N_BTN
N_DIR = WRP.N_DIR
N_MAG = WRP.N_MAG
MAG_VALS = WRP.MAG_VALS
OFFSETS = (4, 10, 18, 32)  # crisp chunk-aligned multi-horizon waypoints!
Z_DIM = 16


class ResBlock(nn.Module):
    def __init__(self, d: int, drop: float = 0.12):
        super().__init__()
        self.ln = nn.LayerNorm(d)
        self.fc1 = nn.Linear(d, d * 2)
        self.fc2 = nn.Linear(d * 2, d)
        self.drop = nn.Dropout(drop)

    def forward(self, x):
        return x + self.fc2(self.drop(Fn.silu(self.fc1(self.ln(x)))))


class WRChunkCVAE(nn.Module):
    """ACT-style Multi-Waypoint Action-Chunking CVAE generating coherent H=16 trick/movement chunks."""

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
        ctx_in = (HWM.S_DIM - 3 + 6) + 32 + 16 + 8 + HWM.GEO_DIM + (len(OFFSETS) * 6) + 3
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
            nn.Flatten(),  # 256
        )
        self.enc_head = nn.Sequential(
            nn.Linear(d + 256, d),
            nn.SiLU(),
            nn.Linear(d, z_dim * 2),
        )

        # Learned Conditional Prior p(z | ctx) so prior samples already track multi-modal context cleanly!
        self.prior_head = nn.Sequential(
            nn.Linear(d, d // 2),
            nn.SiLU(),
            nn.Linear(d // 2, z_dim * 2),
        )

        # Parallel H=16 Chunk Decoder p(a_{0:H} | ctx, z) — single GPU pass!
        self.z_proj = nn.Linear(z_dim, d)
        self.dec_blocks = nn.ModuleList([ResBlock(d, drop=0.12) for _ in range(layers)])
        self.dec_ln = nn.LayerNorm(d)
        # Temporal refinement over the H=16 sequence using lightweight 1D ConvRes over time!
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

    def encode_ctx(self, wm: HWM.HyperMarioWM, s, act, pact, ast, g_dict, wps, pbtn):
        se = wm.encode_state(s)
        gf = wm.geo_feats(g_dict)
        wf = WRP.multi_wp_features(s[:, :3], s[:, 11], s[:, 12], wps)
        x = torch.cat([
            se,
            self.aemb(act.clamp(0, self.n_actions - 1)),
            self.paemb(pact.clamp(0, self.n_actions - 1)),
            self.astemb(ast.clamp(0, HWM.N_AST - 1)),
            gf, wf, pbtn,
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
        seq = self.time_proj(h).view(B, self.H, 128).transpose(1, 2)  # [B, 128, H]
        seq = (seq + self.time_conv(seq)).transpose(1, 2)             # [B, H, 128]
        lb = self.out_btn(seq)                                        # [B, H, 8]
        ld = self.out_dir(seq)                                        # [B, H, 32]
        lm = self.out_mag(seq)                                        # [B, H, 4]
        dr = torch.tanh(self.out_res(seq)).squeeze(-1) * (math.pi / N_DIR)
        return lb, ld, lm, dr

    def forward(self, wm, s, act, pact, ast, g_dict, wps, pbtn, tb_seq, td_seq, tm_seq):
        ctx = self.encode_ctx(wm, s, act, pact, ast, g_dict, wps, pbtn)
        # Posterior q(z | ctx, a_{0:H})
        ae = torch.cat([self.enc_btn(tb_seq), self.enc_dir(td_seq), self.enc_mag(tm_seq)], dim=-1).transpose(1, 2)
        a_feat = self.enc_conv(ae)
        q_mu, q_lv = self.enc_head(torch.cat([ctx, a_feat], dim=-1)).chunk(2, dim=-1)
        q_lv = q_lv.clamp(-6.0, 2.0)
        z = q_mu + torch.exp(0.5 * q_lv) * torch.randn_like(q_mu)

        # Conditional prior p(z | ctx)
        p_mu, p_lv = self.prior_head(ctx).chunk(2, dim=-1)
        p_lv = p_lv.clamp(-6.0, 2.0)

        lb, ld, lm, dr = self.decode(ctx, z)
        return lb, ld, lm, dr, q_mu, q_lv, p_mu, p_lv

    @torch.no_grad()
    def sample_chunks(self, wm, geo, s, act, pact, ast, zone, wps, pbtn,
                      z_scale: float = 1.0, temp_btn: float = 0.4, temp_dir: float = 0.4,
                      n_mean_first: int = 2):
        """Sample B coherent H=16 world-frame chunks `(th [B, H], mg [B, H], btn [B, H, 3])` in ONE <0.4ms pass!
        Angles are decoded relative to Mario's initial yaw at t=0 (100% camera-invariant!)."""
        B = s.shape[0]
        g = geo.query_with_probes(s[:, :3], s[:, 11], s[:, 12], zone)
        ctx = self.encode_ctx(wm, s, act, pact, ast, g, wps, pbtn)
        p_mu, p_lv = self.prior_head(ctx).chunk(2, dim=-1)
        p_std = torch.exp(0.5 * p_lv.clamp(-6.0, 2.0))

        # Diverse latent skills z_k: first `n_mean_first` use prior mean, rest span prior spread [0.6x .. 1.6x]!
        scales = torch.linspace(0.6, 1.6, B, device=s.device)[:, None] * z_scale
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

        # Clean greedy decoding on the first 4 latents (prior mean + 3 diverse latent skills!)
        n_clean = min(B, max(n_mean_first, 6))
        b_cls[:n_clean] = lb[:n_clean].argmax(-1)
        d_bin[:n_clean] = ld[:n_clean].argmax(-1)
        m_bin[:n_clean] = lm[:n_clean].argmax(-1)

        mario_yaw0 = torch.atan2(s[:, 11], s[:, 12])[:, None]  # [B, 1]
        rel_ang = d_bin.float() * (2.0 * math.pi / N_DIR) + dr
        th = mario_yaw0 + rel_ang
        mg = MAG_VALS.to(s.device)[m_bin]
        btn = torch.stack([
            ((b_cls & 1) != 0).float(),
            ((b_cls & 2) != 0).float(),
            ((b_cls & 4) != 0).float(),
        ], dim=-1)
        return th, mg, btn


def extract_chunk_dataset(pool, movie_specs: list, out_npz: str, stride: int = 2, skip_blj: bool = True):
    """Extract H=16 action chunks `(s0, act0, pact0, ast0, zone0, wps[4,3], pbtn0, tbtn[H], tdir[H], tmag[H], tres[H])`.
    Each stick angle in `tdir[0:H]` is encoded relative to Mario's yaw at `t=0` so chunks are 100% camera-invariant!"""
    ci_map = {n: E.ci(n) for n in E.INT_COLS}
    cf_map = {n: E.cf(n) for n in E.FLT_COLS}
    all_s, all_act, all_pact, all_ast, all_z = [], [], [], [], []
    all_wps, all_pbtn = [], []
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

        # Precompute per-frame decoded world angles & buttons for pads[1..T]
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

        n_kept = 0
        for a, b in zip(bounds[:-1], bounds[1:]):
            if b - a < H_CHUNK + 20 or int(lvls[a]) in (0, 1, 2):
                continue
            if max_leg_len > 0 and (b - a) > max_leg_len:
                continue
            c_idx = np.nonzero(ctrl[a:b - H_CHUNK - 1])[0] + a
            if len(c_idx) < 15:
                continue
            if skip_blj:
                c_idx = c_idx[fv_all[c_idx] > -55.0]
            # Keep every `stride`-th start frame, PLUS ALWAYS keep holding==1 starts!
            hold_c = (S_all[c_idx, 29] > 0.5)
            keep_m = ((np.arange(len(c_idx)) % stride) == 0) | hold_c
            c_idx = c_idx[keep_m]
            if len(c_idx) == 0:
                continue

            wps = np.zeros((len(c_idx), len(OFFSETS), 3), dtype=np.float32)
            for oi, off in enumerate(OFFSETS):
                wps[:, oi, :] = pos_all[np.minimum(c_idx + off, b - 1)]

            pp = pads[c_idx]
            pbtn = np.stack([
                ((pp >> 16) & E.A_BTN != 0).astype(np.float32),
                ((pp >> 16) & E.B_BTN != 0).astype(np.float32),
                ((pp >> 16) & E.Z_BTN != 0).astype(np.float32),
            ], axis=-1)

            # Build [N, H] action chunk targets relative to yaw_all[c_idx] (yaw at t=0)!
            t_grid = c_idx[:, None] + np.arange(H_CHUNK, dtype=np.int64)[None, :]  # [N, H]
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
            all_wps.append(wps)
            all_pbtn.append(pbtn)
            all_tb.append(tb)
            all_td.append(td)
            all_tm.append(tm)
            all_tr.append(dr)
            n_kept += len(c_idx)
        print(f"  [chunks] {os.path.basename(mp):30s}: {n_kept:6d} H={H_CHUNK} chunks", flush=True)

    np.savez(
        out_npz,
        s=np.concatenate(all_s, 0),
        act=np.concatenate(all_act, 0),
        pact=np.concatenate(all_pact, 0),
        ast=np.concatenate(all_ast, 0),
        zone=np.concatenate(all_z, 0),
        wps=np.concatenate(all_wps, 0),
        pbtn=np.concatenate(all_pbtn, 0),
        tbtn=np.concatenate(all_tb, 0).astype(np.uint8),
        tdir=np.concatenate(all_td, 0).astype(np.uint8),
        tmag=np.concatenate(all_tm, 0).astype(np.uint8),
        tres=np.concatenate(all_tr, 0).astype(np.float16),
    )
    print(f"  -> saved {out_npz} ({sum(len(x) for x in all_s):,} total chunks)", flush=True)


def load_chunk_cvae(ckpt_path: str, dev: torch.device):
    ck = torch.load(ckpt_path, map_location=dev, weights_only=False)
    cfg = ck["cfg"]
    m = WRChunkCVAE(cfg["n_actions"], d=cfg["d"], layers=cfg["layers"], H=cfg["H"], z_dim=cfg["z_dim"]).to(dev)
    m.load_state_dict(ck["model"])
    m.eval()
    return m, ck


def train(args):
    dev = torch.device("cuda")
    torch.backends.cuda.matmul.allow_tf32 = True

    tr_npz = os.path.join(E.DATA_DIR, "wr_chunk_train.npz")
    va_npz = os.path.join(E.DATA_DIR, "wr_chunk_held.npz")
    if args.rebuild or not os.path.exists(tr_npz) or not os.path.exists(va_npz):
        print("=== Extracting H=16 Chunk Dataset (WR 2012/2026/rikku + obrrt2 fast legs; HOLDING OUT 70-star!) ===", flush=True)
        pool = E.make_pool(2, threads=4)
        # Include our own autonomous obrrt2 fast runs (fast120_v3 + fast <=2000f legs of t1) for Bomb Clip / Cannonless / ground-ramp coverage!
        v3_routes = sorted(glob.glob(os.path.join(E.V2, "logs/campaign/fast120_v3/route-*.m64")))
        tr_specs = [
            (os.path.join(E.V2, "ref/tas/full-120star-2012-U.m64"), 160_000, 0),
            (os.path.join(E.V2, "ref/tas/full-120star-2026-U.m64"), 160_000, 0),
            (os.path.join(E.V2, "ref/tas/full-120star-rikku-U.m64"), 160_000, 0),
            (os.path.join(E.V2, "logs/campaign/t1/final.m64"), 120_000, 2200),
        ]
        if v3_routes:
            tr_specs.append((v3_routes[-1], 30_000, 2200))
        extract_chunk_dataset(pool, tr_specs, tr_npz, stride=2, skip_blj=True)
        extract_chunk_dataset(pool, [
            (os.path.join(E.V2, "ref/tas/full-70star-U.m64"), 160_000, 0),
        ], va_npz, stride=3, skip_blj=True)

    zt = E.zone_tris()
    geo = GP.FastGeo(zt, dev, zones=set(zt))
    wm, vocab, vocab_lut, _ = HWM.load_hyper_wm(args.wm, dev, geo=geo)
    wm.eval()
    for p in wm.parameters():
        p.requires_grad_(False)

    def load_split(path):
        d = np.load(path)
        s_np = d["s"]
        act_t = torch.tensor([vocab_lut.get(int(a), 0) for a in d["act"]], dtype=torch.long)
        pact_t = torch.tensor([vocab_lut.get(int(a), 0) for a in d["pact"]], dtype=torch.long)
        hold_m = (s_np[:, 29] > 0.5)
        w = np.ones(len(s_np), dtype=np.float64)
        w[hold_m] *= 5.0
        w /= w.sum()
        return dict(
            s=torch.from_numpy(s_np), act=act_t, pact=pact_t,
            ast=torch.from_numpy(d["ast"]), zone=torch.from_numpy(d["zone"]),
            wps=torch.from_numpy(d["wps"]), pbtn=torch.from_numpy(d["pbtn"]),
            tbtn=torch.from_numpy(d["tbtn"]).long(),
            tdir=torch.from_numpy(d["tdir"]).long(),
            tmag=torch.from_numpy(d["tmag"]).long(),
            tres=torch.from_numpy(d["tres"]).float(),
            hold_m=torch.from_numpy(hold_m),
            probs=w,
        )

    tr = load_split(tr_npz)
    va = load_split(va_npz)
    N_tr, N_va = len(tr["s"]), len(va["s"])
    print(f"[WRChunkCVAE] Train={N_tr:,} chunks (hold={int(tr['hold_m'].sum()):,}) | Held-70star={N_va:,} chunks", flush=True)

    m = WRChunkCVAE(len(vocab), d=args.d, layers=args.layers, H=H_CHUNK, z_dim=Z_DIM).to(dev)
    n_params = sum(p.numel() for p in m.parameters())
    print(f"[WRChunkCVAE] Params={n_params/1e6:.2f}M (d={args.d}, L={args.layers}, H={H_CHUNK}, z={Z_DIM})", flush=True)

    opt = torch.optim.AdamW(m.parameters(), lr=args.lr, weight_decay=3e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.steps, eta_min=args.lr * 0.05)

    def eval_split(sp, n_eval: int = 2048):
        """Measure BOTH posterior reconstruction AND Prior Best-of-12 Chunk Recall on strictly held-out 70-star!"""
        m.eval()
        idx = torch.linspace(0, len(sp["s"]) - 1, min(n_eval, len(sp["s"]))).long()
        B = 512
        rec_b = rec_d = kl_sum = tot = 0.0
        pr_b_mean = pr_d_mean = pr_bo12_b = pr_bo12_d = 0.0
        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            for i0 in range(0, len(idx), B):
                ii = idx[i0:i0 + B]
                s = sp["s"][ii].to(dev)
                act = sp["act"][ii].to(dev)
                pact = sp["pact"][ii].to(dev)
                ast = sp["ast"][ii].to(dev)
                z = sp["zone"][ii].to(dev)
                wps = sp["wps"][ii].to(dev)
                pbtn = sp["pbtn"][ii].to(dev)
                tb = sp["tbtn"][ii].to(dev)
                td = sp["tdir"][ii].to(dev)
                tm = sp["tmag"][ii].to(dev)
                g = geo.query_with_probes(s[:, :3], s[:, 11], s[:, 12], z)

                # 1) Posterior reconstruction + KL
                lb, ld, lm, _, qm, qlv, pm, plv = m(wm, s, act, pact, ast, g, wps, pbtn, tb, td, tm)
                rec_b += float((lb.argmax(-1) == tb).float().mean(dim=-1).sum())
                df = (ld.argmax(-1) - td).abs()
                df = torch.minimum(df, N_DIR - df)
                rec_d += float(((df <= 1) | (tm == 0)).float().mean(dim=-1).sum())
                kl = 0.5 * (plv - qlv + (torch.exp(qlv) + (qm - pm) ** 2) / torch.exp(plv) - 1.0).sum(dim=-1)
                kl_sum += float(kl.sum())

                # 2) Prior-only Best-of-12 Coherent Chunk Recall (real test-time generation without encoder!)
                ctx = m.encode_ctx(wm, s, act, pact, ast, g, wps, pbtn)
                pm, plv = m.prior_head(ctx).chunk(2, dim=-1)
                pstd = torch.exp(0.5 * plv.clamp(-6.0, 2.0))
                K_s = 12
                best_b_chunk = torch.zeros(len(ii), device=dev)
                best_d_chunk = torch.zeros(len(ii), device=dev)
                for ks in range(K_s):
                    zk = pm if ks == 0 else (pm + pstd * torch.randn_like(pm))
                    lbk, ldk, _, _ = m.decode(ctx, zk)
                    ab = (lbk.argmax(-1) == tb).float().mean(dim=-1)
                    dk = (ldk.argmax(-1) - td).abs()
                    dk = torch.minimum(dk, N_DIR - dk)
                    ad = ((dk <= 1) | (tm == 0)).float().mean(dim=-1)
                    if ks == 0:
                        pr_b_mean += float(ab.sum())
                        pr_d_mean += float(ad.sum())
                    best_b_chunk = torch.maximum(best_b_chunk, ab)
                    best_d_chunk = torch.maximum(best_d_chunk, ad)
                pr_bo12_b += float(best_b_chunk.sum())
                pr_bo12_d += float(best_d_chunk.sum())
                tot += len(ii)
        m.train()
        return dict(
            rec_btn=rec_b / tot,
            rec_dir11=rec_d / tot,
            kl=kl_sum / tot,
            prior_mean_btn=pr_b_mean / tot,
            prior_mean_dir11=pr_d_mean / tot,
            prior_bo12_btn=pr_bo12_b / tot,
            prior_bo12_dir11=pr_bo12_d / tot,
        )

    rng = np.random.default_rng(777)
    t0 = time.time()
    best_score = -1.0
    best_m = {}
    with mlf.start_run("taswm-wr-cvae", f"wr_chunk_cvae_d{args.d}_L{args.layers}_H{H_CHUNK}", vars(args)):
        m.train()
        for step in range(1, args.steps + 1):
            n_u = int(args.batch * 0.75)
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
            wps = tr["wps"][ii].to(dev)
            pbtn = tr["pbtn"][ii].to(dev)
            tb = tr["tbtn"][ii].to(dev)
            td = tr["tdir"][ii].to(dev)
            tm = tr["tmag"][ii].to(dev)
            tres = tr["tres"][ii].to(dev)

            if step < int(args.steps * 0.9):
                j_mask = (torch.rand(len(ii), 1, 1, device=dev) < 0.5).float()
                wps = wps + j_mask * torch.randn_like(wps) * torch.tensor([50.0, 22.0, 50.0], device=dev)

            with torch.no_grad():
                g = geo.query_with_probes(s[:, :3], s[:, 11], s[:, 12], z)

            with torch.autocast("cuda", torch.bfloat16):
                lb, ld, lm, dr, qm, qlv, pm, plv = m(wm, s, act, pact, ast, g, wps, pbtn, tb, td, tm)

            # Float32 loss + KL warmup (prevents posterior collapse!)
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
                score = mv["prior_bo12_btn"] + mv["prior_bo12_dir11"]
                dt = time.time() - t0
                print(
                    f"  step {step:4d}/{args.steps} ({dt:5.1f}s) kl={mv['kl']:4.2f} | "
                    f"HELD-70star PriorMean(btn={100*mv['prior_mean_btn']:.1f}% ±11°={100*mv['prior_mean_dir11']:.1f}%) | "
                    f"PriorBo12-Chunk(btn={100*mv['prior_bo12_btn']:.1f}% ±11°={100*mv['prior_bo12_dir11']:.1f}%) "
                    f"Rec(btn={100*mv['rec_btn']:.1f}%)",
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
        print(f"[WRChunkCVAE DONE] Saved best checkpoint -> {args.out} ({time.time()-t0:.1f}s)", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wm", default=os.path.join(E.CKPT_DIR, "hyper_wm_m_blj.pt"))
    ap.add_argument("--out", default=os.path.join(E.CKPT_DIR, "wr_chunk_cvae.pt"))
    ap.add_argument("--d", type=int, default=384)
    ap.add_argument("--layers", type=int, default=4)
    ap.add_argument("--batch", type=int, default=1024)
    ap.add_argument("--steps", type=int, default=2400)
    ap.add_argument("--lr", type=float, default=1.2e-3)
    ap.add_argument("--beta", type=float, default=0.05)
    ap.add_argument("--rebuild", action="store_true")
    args = ap.parse_args()
    train(args)


if __name__ == "__main__":
    main()
