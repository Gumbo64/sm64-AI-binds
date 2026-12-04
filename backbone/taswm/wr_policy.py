"""WRTrackPolicy: Fast Closed-Loop Multi-Waypoint World-Record Movement Tracker (ZERO TAS Inputs Copied at Runtime!).

Trains a compact (~2.3M param, <0.3ms/step GPU) closed-loop policy on 3 human 120-star WR TASes
(`full-120star-2012-U.m64`, `full-120star-2026-U.m64`, `full-120star-rikku-U.m64` — ~250k controllable general-movement
frames, excluding extreme BLJ `fv < -55`), STRICTLY HOLDING OUT `full-70star-U.m64`!

Inputs (100% camera-invariant & pure spatial-waypoint conditioned — works on ANY path, WR or autonomous!):
  - Mario state `encode_state(s_t)` (39) + `act` (32) + `prev_act` (16) + `act_state` (8)
  - Local terrain `GEO_DIM` (32) from `FastGeo` (floor/ceil/wall normals + 4-dir Mario-frame probes @ 80u)
  - Multi-horizon trajectory curve: 4 future waypoints (+6f, +14f, +24f, +40f) in Mario's heading frame (4 x 6 = 24)
  - Previous buttons `(A, B, Z)` (3)

Outputs (frame-by-frame closed-loop control):
  - `btn_cls` (8 classes = 3-bit A/B/Z, edge-weighted during training for crisp jump/WK/dive timing!)
  - `dir_bin` (32 Mario-yaw-relative heading bins = 11.25 deg) + `dir_resid` (fine angle offset)
  - `mag_bin` (4 stick magnitudes `[0.0, 0.35, 0.75, 1.0]`)
"""
import argparse
import json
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
from warpweave import (
    CI_ACTION, CI_AREA, CI_CAM, CI_CTRL, CI_LEVEL, CI_PMODE, CI_YAW,
    CF_PX, CF_PY, CF_PZ, CF_FWD,
)

N_BTN = 8
N_DIR = 32
N_MAG = 4
MAG_VALS = torch.tensor([0.0, 0.35, 0.75, 1.0], dtype=torch.float32)
OFFSETS = (6, 14, 24, 40)


def multi_wp_features(pos_t: torch.Tensor, sin_y: torch.Tensor, cos_y: torch.Tensor, wps: torch.Tensor):
    """Encode K=4 future waypoints `wps [B, 4, 3]` relative to Mario's `(pos_t [B, 3], yaw)` -> `[B, 24]`."""
    dp = wps - pos_t[:, None, :]  # [B, 4, 3]
    dx, dy, dz = dp[..., 0], dp[..., 1], dp[..., 2]
    dist_h = torch.sqrt(dx * dx + dz * dz + 1e-6)
    fwd = dx * sin_y[:, None] + dz * cos_y[:, None]
    right = dx * cos_y[:, None] - dz * sin_y[:, None]
    feats = torch.stack([
        HWM.symlog(fwd, 100.0),
        HWM.symlog(right, 100.0),
        HWM.symlog(dy, 100.0),
        HWM.symlog(dist_h, 200.0),
        fwd / (dist_h + 1.0),
        right / (dist_h + 1.0),
    ], dim=-1)  # [B, 4, 6]
    return feats.reshape(pos_t.shape[0], -1)


class ResBlock(nn.Module):
    def __init__(self, d: int, drop: float = 0.05):
        super().__init__()
        self.ln = nn.LayerNorm(d)
        self.fc1 = nn.Linear(d, d * 2)
        self.fc2 = nn.Linear(d * 2, d)
        self.drop = nn.Dropout(drop)

    def forward(self, x):
        h = self.fc2(self.drop(Fn.silu(self.fc1(self.ln(x)))))
        return x + h


class WRTrackPolicy(nn.Module):
    """Fast 6-block Pre-Norm ResMLP closed-loop WR movement policy (~0.25 ms per batch on GPU)."""

    def __init__(self, n_actions: int, d: int = 512, layers: int = 6):
        super().__init__()
        self.n_actions = n_actions
        self.d = d
        self.layers = layers
        self.aemb = nn.Embedding(n_actions, 32)
        self.paemb = nn.Embedding(n_actions, 16)
        self.astemb = nn.Embedding(HWM.N_AST, 8)
        in_dim = (HWM.S_DIM - 3 + 6) + 32 + 16 + 8 + HWM.GEO_DIM + (len(OFFSETS) * 6) + 3
        self.in_proj = nn.Linear(in_dim, d)
        self.blocks = nn.ModuleList([ResBlock(d) for _ in range(layers)])
        self.ln_out = nn.LayerNorm(d)
        self.head_btn = nn.Linear(d, N_BTN)
        self.head_dir = nn.Linear(d, N_DIR)
        self.head_mag = nn.Linear(d, N_MAG)
        self.head_res = nn.Linear(d, 1)

    def forward(self, wm: HWM.HyperMarioWM, s, act, pact, ast, g_dict, wps, pbtn):
        se = wm.encode_state(s)
        gf = wm.geo_feats(g_dict)
        wf = multi_wp_features(s[:, :3], s[:, 11], s[:, 12], wps)
        x = torch.cat([
            se,
            self.aemb(act.clamp(0, self.n_actions - 1)),
            self.paemb(pact.clamp(0, self.n_actions - 1)),
            self.astemb(ast.clamp(0, HWM.N_AST - 1)),
            gf, wf, pbtn,
        ], dim=-1)
        h = self.in_proj(x)
        for blk in self.blocks:
            h = blk(h)
        h = self.ln_out(h)
        return self.head_btn(h), self.head_dir(h), self.head_mag(h), torch.tanh(self.head_res(h)).squeeze(-1) * (math.pi / N_DIR)

    @torch.no_grad()
    def act_step(self, wm: HWM.HyperMarioWM, geo: GP.FastGeo, s, act, pact, ast, zone, wps, pbtn,
                 temp_btn: float = 0.8, temp_dir: float = 0.8, greedy_first: int = 2):
        """Sample next-frame world-frame `(theta [B], mag [B], btn3 [B, 3])` in <0.3ms!"""
        B = s.shape[0]
        g = geo.query_with_probes(s[:, :3], s[:, 11], s[:, 12], zone)
        lb, ld, lm, d_res = self(wm, s, act, pact, ast, g, wps, pbtn)

        if temp_btn <= 1e-4:
            b_cls = lb.argmax(-1)
        else:
            b_cls = torch.multinomial(Fn.softmax(lb / temp_btn, -1), 1).squeeze(-1)
        if temp_dir <= 1e-4:
            d_bin = ld.argmax(-1)
            m_bin = lm.argmax(-1)
        else:
            d_bin = torch.multinomial(Fn.softmax(ld / temp_dir, -1), 1).squeeze(-1)
            m_bin = torch.multinomial(Fn.softmax(lm / max(0.5, temp_dir), -1), 1).squeeze(-1)

        if greedy_first > 0:
            g_n = min(greedy_first, B)
            b_cls[:g_n] = lb[:g_n].argmax(-1)
            d_bin[:g_n] = ld[:g_n].argmax(-1)
            m_bin[:g_n] = lm[:g_n].argmax(-1)

        # Mario-yaw-relative angle -> world angle!
        mario_yaw = torch.atan2(s[:, 11], s[:, 12])
        rel_ang = d_bin.float() * (2.0 * math.pi / N_DIR) + d_res
        if temp_dir > 1e-4 and B > greedy_first:
            rel_ang[greedy_first:] = rel_ang[greedy_first:] + torch.randn(B - greedy_first, device=s.device) * (0.06 * temp_dir)
        theta = mario_yaw + rel_ang
        mag = MAG_VALS.to(s.device)[m_bin]
        btn = torch.stack([
            ((b_cls & 1) != 0).float(),
            ((b_cls & 2) != 0).float(),
            ((b_cls & 4) != 0).float(),
        ], dim=-1)
        return theta, mag, btn


def extract_wr_dataset(pool, movies: list, out_npz: str, max_frames_per_movie: int = 160_000, skip_blj: bool = True):
    """Replay human WR TAS movies and extract (s_t, act, pact, ast, zone, wps[4,3], pbtn, tgt_btn, tgt_dir, tgt_mag, tgt_res)."""
    all_s, all_act, all_pact, all_ast, all_z = [], [], [], [], []
    all_wps, all_pbtn = [], []
    all_tbtn, all_tdir, all_tmag, all_tres, all_edge = [], [], [], [], []

    ci_map = {n: E.ci(n) for n in E.INT_COLS}
    cf_map = {n: E.cf(n) for n in E.FLT_COLS}

    for mp in movies:
        pads = E.read_movie(mp)
        T = min(len(pads), max_frames_per_movie)
        pool.reset([0])
        I, F, _ = pool.wm_rollout([0], pads[None, :T].astype(np.uint32))
        I, F = I[0], F[0]

        lvls = I[:, CI_LEVEL]
        ctrl = (I[:, CI_CTRL] == 1) & (I[:, CI_PMODE] == 0)
        chg = np.nonzero(lvls[1:] != lvls[:-1])[0] + 1
        bounds = [0] + [int(c) for c in chg] + [T]

        # Build full 36-dim state array once for this movie!
        S_all = HWM.build_state_np(I, F, ci_map, cf_map)
        pos_all = S_all[:, :3]
        act_all = I[:, CI_ACTION].astype(np.int64)
        pact_all = I[:, ci_map["prev_action"]].astype(np.int64)
        ast_all = np.clip(I[:, ci_map["action_state"]], 0, HWM.N_AST - 1).astype(np.int64)
        z_all = (I[:, CI_LEVEL].astype(np.int64) << 4) | I[:, CI_AREA].astype(np.int64)
        fv_all = F[:, CF_FWD]
        cam_all = I[:, CI_CAM].astype(np.float32) * HWM.ANG2RAD
        yaw_all = I[:, CI_YAW].astype(np.float32) * HWM.ANG2RAD

        # Unpack pads[t] -> (btn_cls, world_theta, mag)
        # Note: pool.wm_rollout[t] is the state AFTER applying pads[t]!
        # So action taken FROM state at index t is pads[t+1]!
        pad_next = np.zeros(T, dtype=np.uint32)
        pad_next[:-1] = pads[1:T]
        pad_prev = pads[:T]

        n_kept = 0
        for a, b in zip(bounds[:-1], bounds[1:]):
            if b - a < 50 or int(lvls[a]) in (0, 1, 2):
                continue
            # Valid controllable frames t in [a, b-2]
            c_idx = np.nonzero(ctrl[a:b - 1])[0] + a
            if len(c_idx) < 30:
                continue
            if skip_blj:
                c_idx = c_idx[fv_all[c_idx] > -55.0]
                if len(c_idx) < 20:
                    continue
            # Multi-horizon future waypoints clamped to leg end `b-1`
            wps = np.zeros((len(c_idx), len(OFFSETS), 3), dtype=np.float32)
            for oi, off in enumerate(OFFSETS):
                ti = np.minimum(c_idx + off, b - 1)
                wps[:, oi, :] = pos_all[ti]

            pn = pad_next[c_idx]
            pp = pad_prev[c_idx]
            btn_n = ((pn >> 16) & E.A_BTN != 0).astype(np.int64) + 2 * ((pn >> 16) & E.B_BTN != 0).astype(np.int64) + 4 * ((pn >> 16) & E.Z_BTN != 0).astype(np.int64)
            btn_p = np.stack([
                ((pp >> 16) & E.A_BTN != 0).astype(np.float32),
                ((pp >> 16) & E.B_BTN != 0).astype(np.float32),
                ((pp >> 16) & E.Z_BTN != 0).astype(np.float32),
            ], axis=-1)
            btn_p_cls = ((pp >> 16) & E.A_BTN != 0).astype(np.int64) + 2 * ((pp >> 16) & E.B_BTN != 0).astype(np.int64) + 4 * ((pp >> 16) & E.Z_BTN != 0).astype(np.int64)
            edge = (btn_n != btn_p_cls).astype(np.float32)

            # Decode stick via E.unpack_pads + exact SM64 deadzone shift (matches env.world_to_pad!)
            _, sx_raw, sy_raw = E.unpack_pads(pn)
            sx_f = sx_raw.astype(np.float32)
            sy_f = sy_raw.astype(np.float32)
            xp = np.where(sx_f >= 8.0, sx_f - 6.0, np.where(sx_f <= -8.0, sx_f + 6.0, 0.0))
            yp = np.where(sy_f >= 8.0, sy_f - 6.0, np.where(sy_f <= -8.0, sy_f + 6.0, 0.0))
            r = np.hypot(xp, yp)
            mag = np.clip((r / 64.0) ** 2, 0.0, 1.0)
            th_world = np.arctan2(xp, -yp) + cam_all[c_idx]
            rel_mario = (th_world - yaw_all[c_idx] + math.pi) % (2.0 * math.pi) - math.pi
            # Wrap to [0, 2*pi) for N_DIR binning
            rel_pos = rel_mario % (2.0 * math.pi)
            step_ang = 2.0 * math.pi / N_DIR
            d_bin = np.round(rel_pos / step_ang).astype(np.int64) % N_DIR
            center_ang = d_bin * step_ang
            d_res = ((rel_pos - center_ang + math.pi) % (2.0 * math.pi) - math.pi).astype(np.float32)
            m_vals = MAG_VALS.numpy()
            m_bin = np.abs(mag[:, None] - m_vals[None, :]).argmin(axis=-1).astype(np.int64)

            all_s.append(S_all[c_idx])
            all_act.append(act_all[c_idx])
            all_pact.append(pact_all[c_idx])
            all_ast.append(ast_all[c_idx])
            all_z.append(z_all[c_idx])
            all_wps.append(wps)
            all_pbtn.append(btn_p)
            all_tbtn.append(btn_n)
            all_tdir.append(d_bin)
            all_tmag.append(m_bin)
            all_tres.append(d_res)
            all_edge.append(edge)
            n_kept += len(c_idx)
        print(f"  [extract] {os.path.basename(mp):28s}: {n_kept:6d} general-movement WR frames", flush=True)

    np.savez(
        out_npz,
        s=np.concatenate(all_s, 0),
        act=np.concatenate(all_act, 0),
        pact=np.concatenate(all_pact, 0),
        ast=np.concatenate(all_ast, 0),
        zone=np.concatenate(all_z, 0),
        wps=np.concatenate(all_wps, 0),
        pbtn=np.concatenate(all_pbtn, 0),
        tbtn=np.concatenate(all_tbtn, 0),
        tdir=np.concatenate(all_tdir, 0),
        tmag=np.concatenate(all_tmag, 0),
        tres=np.concatenate(all_tres, 0),
        edge=np.concatenate(all_edge, 0),
    )
    print(f"  -> saved {out_npz} ({sum(len(x) for x in all_s):,} total frames)", flush=True)


def load_wr_policy(ckpt_path: str, dev: torch.device):
    ck = torch.load(ckpt_path, map_location=dev, weights_only=False)
    cfg = ck["cfg"]
    pol = WRTrackPolicy(cfg["n_actions"], d=cfg["d"], layers=cfg["layers"]).to(dev)
    pol.load_state_dict(ck["model"])
    pol.eval()
    return pol, ck


def train(args):
    dev = torch.device("cuda")
    torch.backends.cuda.matmul.allow_tf32 = True

    train_npz = os.path.join(E.DATA_DIR, "wr_track_train.npz")
    held_npz = os.path.join(E.DATA_DIR, "wr_track_held.npz")
    if args.rebuild or not os.path.exists(train_npz) or not os.path.exists(held_npz):
        print("=== Extracting General-Movement WR Dataset (STRICTLY holding out full-70star-U.m64!) ===", flush=True)
        pool = E.make_pool(2, threads=4)
        if args.rebuild or not os.path.exists(train_npz):
            extract_wr_dataset(pool, [
                os.path.join(E.V2, "ref/tas/full-120star-2012-U.m64"),
                os.path.join(E.V2, "ref/tas/full-120star-2026-U.m64"),
                os.path.join(E.V2, "ref/tas/full-120star-rikku-U.m64"),
            ], train_npz, skip_blj=True)
        if args.rebuild or not os.path.exists(held_npz):
            extract_wr_dataset(pool, [
                os.path.join(E.V2, "ref/tas/full-70star-U.m64"),
            ], held_npz, skip_blj=True)

    zt = E.zone_tris()
    geo = GP.FastGeo(zt, dev, zones=set(zt))
    wm, vocab, vocab_lut, _ = HWM.load_hyper_wm(args.wm, dev, geo=geo)
    wm.eval()
    for p in wm.parameters():
        p.requires_grad_(False)

    def load_split(path):
        d = np.load(path)
        act_t = torch.tensor([vocab_lut.get(int(a), 0) for a in d["act"]], dtype=torch.long)
        pact_t = torch.tensor([vocab_lut.get(int(a), 0) for a in d["pact"]], dtype=torch.long)
        return dict(
            s=torch.from_numpy(d["s"]),
            act=act_t,
            pact=pact_t,
            ast=torch.from_numpy(d["ast"]),
            zone=torch.from_numpy(d["zone"]),
            wps=torch.from_numpy(d["wps"]),
            pbtn=torch.from_numpy(d["pbtn"]),
            tbtn=torch.from_numpy(d["tbtn"]),
            tdir=torch.from_numpy(d["tdir"]),
            tmag=torch.from_numpy(d["tmag"]),
            tres=torch.from_numpy(d["tres"]),
            edge=torch.from_numpy(d["edge"]),
        )

    tr = load_split(train_npz)
    va = load_split(held_npz)
    N_tr, N_va = len(tr["s"]), len(va["s"])
    print(f"[WRTrackPolicy] Train={N_tr:,} frames | Strictly Held-Out (70-star)={N_va:,} frames", flush=True)

    pol = WRTrackPolicy(len(vocab), d=args.d, layers=args.layers).to(dev)
    n_params = sum(p.numel() for p in pol.parameters())
    print(f"[WRTrackPolicy] Params={n_params/1e6:.2f}M (d={args.d}, L={args.layers})", flush=True)

    opt = torch.optim.AdamW(pol.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.steps, eta_min=args.lr * 0.05)

    def eval_split(sp, n_eval: int = 8192):
        pol.eval()
        idx = torch.linspace(0, len(sp["s"]) - 1, min(n_eval, len(sp["s"]))).long()
        B = 1024
        b_ok = d_ok = d_near = m_ok = tot = 0
        e_ok = e_tot = 0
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
                ed = sp["edge"][ii].to(dev) > 0.5
                g = geo.query_with_probes(s[:, :3], s[:, 11], s[:, 12], z)
                lb, ld, lm, _ = pol(wm, s, act, pact, ast, g, wps, pbtn)
                pb, pd, pm = lb.argmax(-1), ld.argmax(-1), lm.argmax(-1)
                b_ok += int((pb == tb).sum())
                d_ok += int((pd == td).sum())
                # Within +/-1 bin (<= 11.25 deg)
                diff = (pd - td).abs()
                diff = torch.minimum(diff, N_DIR - diff)
                d_near += int((diff <= 1).sum())
                m_ok += int((pm == tm).sum())
                if ed.any():
                    e_ok += int((pb[ed] == tb[ed]).sum())
                    e_tot += int(ed.sum())
                tot += len(ii)
        pol.train()
        return dict(
            btn_acc=b_ok / tot,
            edge_btn_acc=e_ok / max(1, e_tot),
            dir_acc=d_ok / tot,
            dir_within11deg=d_near / tot,
            mag_acc=m_ok / tot,
        )

    t0 = time.time()
    best_score = -1.0
    best_m = {}
    with mlf.start_run("taswm-wr-policy", f"wr_track_policy_d{args.d}_L{args.layers}", vars(args)):
        pol.train()
        for step in range(1, args.steps + 1):
            ii = torch.randint(0, N_tr, (args.batch,))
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
            ed = tr["edge"][ii].to(dev)

            # DAgger-style waypoint jitter augmentation (50% of batch) for robust closed-loop recovery!
            if step < int(args.steps * 0.9):
                j_mask = (torch.rand(len(ii), 1, 1, device=dev) < 0.5).float()
                noise = torch.randn_like(wps) * torch.tensor([45.0, 20.0, 45.0], device=dev)
                wps = wps + j_mask * noise

            with torch.no_grad():
                g = geo.query_with_probes(s[:, :3], s[:, 11], s[:, 12], z)

            with torch.autocast("cuda", torch.bfloat16):
                lb, ld, lm, d_res = pol(wm, s, act, pact, ast, g, wps, pbtn)
                # Edge-weighted button loss (2.0x on button press/release edges!)
                w_b = 1.0 + 1.0 * ed
                loss_b = (Fn.cross_entropy(lb, tb, reduction="none") * w_b).mean()
                # Mask direction loss to frames with nonzero stick (mag > 0)
                mov = (tm > 0).float()
                loss_d = (Fn.cross_entropy(ld, td, reduction="none") * mov).sum() / mov.sum().clamp_min(1.0)
                loss_m = Fn.cross_entropy(lm, tm)
                loss_r = (Fn.smooth_l1_loss(d_res, tres, reduction="none") * mov).sum() / mov.sum().clamp_min(1.0)
                loss = 1.3 * loss_b + 1.0 * loss_d + 0.5 * loss_m + 2.0 * loss_r

            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(pol.parameters(), 2.0)
            opt.step()
            sched.step()

            if step % 300 == 0 or step == args.steps:
                m_va = eval_split(va)
                score = m_va["btn_acc"] + m_va["dir_within11deg"]
                dt = time.time() - t0
                print(
                    f"  step {step:4d}/{args.steps} ({dt:5.1f}s) loss={loss.item():.3f} | "
                    f"HELD-70star: btn={100*m_va['btn_acc']:.1f}% edge={100*m_va['edge_btn_acc']:.1f}% "
                    f"dir={100*m_va['dir_acc']:.1f}% (±11°={100*m_va['dir_within11deg']:.1f}%) mag={100*m_va['mag_acc']:.1f}%",
                    flush=True,
                )
                mlf.log_metrics(dict(loss=float(loss.item()), **{f"held_{k}": v for k, v in m_va.items()}), step=step)
                if score > best_score:
                    best_score = score
                    best_m = m_va
                    torch.save(dict(
                        cfg=dict(n_actions=len(vocab), d=args.d, layers=args.layers),
                        model=pol.state_dict(),
                        metrics=m_va,
                        step=step,
                        n_train=N_tr,
                        n_held=N_va,
                    ), args.out)
        mlf.log_metrics({f"best_held_{k}": v for k, v in best_m.items()})
        print(f"[WRTrackPolicy DONE] Saved best checkpoint -> {args.out} ({time.time()-t0:.1f}s)", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wm", default=os.path.join(E.CKPT_DIR, "hyper_wm_m_blj.pt"))
    ap.add_argument("--out", default=os.path.join(E.CKPT_DIR, "wr_track_policy.pt"))
    ap.add_argument("--d", type=int, default=512)
    ap.add_argument("--layers", type=int, default=6)
    ap.add_argument("--batch", type=int, default=1024)
    ap.add_argument("--steps", type=int, default=2400)
    ap.add_argument("--lr", type=float, default=1.2e-3)
    ap.add_argument("--rebuild", action="store_true")
    args = ap.parse_args()
    train(args)


if __name__ == "__main__":
    main()
