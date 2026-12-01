"""WorldCRL-V5-TrueMinQuasimetric: Exact Tied-Encoder IQE Quasimetric (`100%` Triangle Inequality)
with TAS-Anchored + Lower-Expectile Minimum-Frame-Time Calibration & Pure Physical Unidirectionality!

Fixes all 3 mathematical flaws identified in our V4 diagnostic probe:
  1. **Tied Encoder (`phi === psi` for full states!):**
     Single shared `cls_tok` & `head_iqe` -> guarantees `d(x, x) == 0` and
     **`100.0%` EXACT Triangle Inequality** `d(a, c) <= d(a, b) + d(b, c)` by IQE theorem!
  2. **Exact Minimum-Frame-Time Calibration (`1.0x` true frames, NOT compressed `0.25x`!):**
     - Decouples InfoNCE scale (`-d / tau_nce`, NOT `log1p(d/12)` pulling `d_pos -> 0`!)
     - For near-optimal **TAS pairs** (`tas120, tas_2012, tas_rikku`): symmetric Huber loss `|d - dt|` anchors `1.00x` min frame time!
     - For suboptimal **exploratory pairs** (`obrrt2_trees, her_selfplay, wall_escapes, acrobatics`):
       **Lower-Expectile loss (`tau=0.15`)** -> strongly penalizes `d > dt` (since `dt` is a valid physical upper bound `d* <= dt`!),
       gently weights `d < dt` (since faster shortcuts exist!) -> converges cleanly toward **true minimum frame time `d*(s, g)`**!
  3. **Pure Physical Unidirectionality (NO blanket reverse-time bias!):**
     - Drops the blanket `loss_asym` that falsely penalized dropping down cliffs!
     - Asymmetry emerges naturally from forward-only reachability in `85%` Same-Zone InfoNCE + IQE geometry
       (so falling down a cliff is FAST while climbing back up is SLOW!).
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
import env as E
import mlf
from world_crl_v2 import WorldCRLTransformer, _to_dev, _sample_goal_masks
from world_crl_v4_samezone import SameZoneCorpus


class TiedWorldCRL(WorldCRLTransformer):
    """Exact Tied-Encoder (`phi === psi`) Full-Mario Joint World Transformer IQE Quasimetric!
    Uses `cls_state` + `head_state` for BOTH full states AND goals (`m_all=1` -> identically `phi === psi`,
    guaranteeing `100.0%` exact triangle inequality & `d(x, x) = 0`!). Partial goals simply swap masked tokens."""

    def __init__(self, sch: Schema, d: int = 384, n_layers: int = 6, n_heads: int = 8,
                 n_geo_tok: int = 64, n_obj_tok: int = 32, iqe_k: int = 16, iqe_l: int = 16):
        super().__init__(sch, d=d, n_layers=n_layers, n_heads=n_heads,
                         n_geo_tok=n_geo_tok, n_obj_tok=n_obj_tok, iqe_k=iqe_k, iqe_l=iqe_l)
        # Separate InfoNCE temperature `tau_nce` (frames per logit unit) decoupled from exact frame-calibrated `iqe_scale`!
        self.log_tau_nce = nn.Parameter(torch.tensor(math.log(35.0)))

    def encode_goal(self, gi, gf, oi, of, om, m_pos, m_kin, m_flag, m_geo, m_obj,
                    g_zone_override=None, use_geo_cache: bool = False) -> torch.Tensor:
        """Tied encoder! When all masks are True (full state), returns IDENTICAL embedding to `encode_state`!"""
        t_pos, t_mario, t_prog, t_geo_loc, t_water, t_geo, t_obj = self._tokenize(gi, gf, oi, of, om, g_zone_override, use_geo_cache)
        B = t_pos.shape[0]
        all_full = bool(m_pos.all() and m_kin.all() and m_flag.all() and m_geo.all() and m_obj.all())
        if all_full:
            cls_tok = self.cls_state.expand(B, -1, -1)
        else:
            t_pos = torch.where(m_pos[:, None, None], t_pos, self.mask_pos.expand(B, -1, -1))
            t_mario = torch.where(m_kin[:, None, None], t_mario, self.mask_mario.expand(B, -1, -1))
            t_prog = torch.where(m_flag[:, None, None], t_prog, self.mask_prog.expand(B, -1, -1))
            t_geo_loc = torch.where(m_geo[:, None, None], t_geo_loc, self.mask_geo_loc.expand(B, -1, -1))
            t_obj = torch.where(m_obj[:, None, None], t_obj, self.mask_obj.expand(B, -1, -1))
            # Zero delta when all 5 masks are True!
            m_miss = (~torch.stack([m_pos, m_kin, m_flag, m_geo, m_obj], dim=-1)).to(t_pos.dtype)
            cls_tok = self.cls_state.expand(B, -1, -1) + self.goal_mask_proj(m_miss).unsqueeze(1) * (m_miss.sum(-1, keepdim=True) > 0).unsqueeze(1).to(t_pos.dtype)

        seq = torch.cat([
            cls_tok + self.mod_emb[0],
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
        return self.head_state(fused).view(B, self.iqe_k, self.iqe_l)


class TASTaggedSameZoneCorpus(SameZoneCorpus):
    """Extends `SameZoneCorpus` with exact `is_tas` boolean tag per sample so TAS pairs anchor exact `1.0x` min frame time
    while exploratory `obrrt-v2` pairs use Lower-Expectile upper-bound regression (`d* <= dt`)!"""

    def sample_batch(self, B: int, rng: np.random.Generator, same_zone_prob: float = 0.85):
        same_zone = (rng.random() < same_zone_prob) and len(self.zones) > 0
        z_pick = self.zones[int(rng.choice(len(self.zones), p=self.zone_w))] if same_zone else None

        idx_by_m = {}
        dt1 = np.zeros(B, np.float32); dt2 = np.zeros(B, np.float32); dt3 = np.zeros(B, np.float32)
        dt_m = np.zeros(B, np.float32)
        is_tas = np.zeros(B, dtype=bool)
        slots = [None] * B

        if same_zone:
            ents = self.zone_entries[z_pick]
            ew = np.array([w * math.sqrt(len(arr)) for _, arr, w in ents], dtype=np.float64)
            ew /= ew.sum()

        for bi in range(B):
            if same_zone:
                ei = int(rng.choice(len(ents), p=ew))
                mi, pool_arr, _ = ents[ei]
                m = self.movies[mi]
                j3 = int(pool_arr[int(rng.integers(len(pool_arr)))])
            else:
                mi = int(rng.choice(len(self.movies), p=self.movie_w))
                m = self.movies[mi]
                j3 = int(m["valid"][int(rng.integers(len(m["valid"])))])

            is_tas[bi] = m["name"].startswith("tas") or m["name"] == "held_70star"
            anc = m["anc"]
            h_tot = int(np.clip(round(math.exp(rng.uniform(math.log(16), math.log(150)))), 16, 150))
            ci = self._walk(anc, j3, h_tot)
            if same_zone and (int(m["lv"][ci]), int(m["ar"][ci])) != z_pick:
                h_tot = min(h_tot, 24)
                ci = self._walk(anc, j3, h_tot)

            h1 = int(rng.integers(2, max(3, min(13, h_tot // 3))))
            h2 = int(rng.integers(max(h1 + 3, h_tot // 3), max(h1 + 5, (2 * h_tot) // 3)))
            j1 = self._walk(anc, j3, max(1, h_tot - h1))
            j2 = self._walk(anc, j3, max(1, h_tot - h2))

            hm = int(np.clip(round(math.exp(rng.uniform(math.log(2), math.log(max(3, h_tot))))), 2, h_tot))
            jm = self._walk(anc, j3, max(0, h_tot - hm))

            f_s = int(m["frame"][ci])
            dt1[bi] = float(np.clip(int(m["frame"][j1]) - f_s, 4, 800))
            dt2[bi] = float(np.clip(int(m["frame"][j2]) - f_s, dt1[bi] + 4, 800))
            dt3[bi] = float(np.clip(int(m["frame"][j3]) - f_s, dt2[bi] + 4, 900))
            dt_m[bi] = float(np.clip(int(m["frame"][jm]) - f_s, 4, 900))

            slots[bi] = (mi, ci, j1, j2, j3, jm)
            idx_by_m.setdefault(mi, []).append(bi)

        sch = self.sch
        def _empty():
            return dict(
                gi=np.zeros((B, sch.n_gi), np.int32), gf=np.zeros((B, sch.n_gf), np.float32),
                oi=np.zeros((B, sch.max_obj, sch.n_oi), np.int32), of=np.zeros((B, sch.max_obj, sch.n_of), np.float32),
                om=np.zeros((B, sch.max_obj), bool),
            )
        keys = ("s", "p1", "p2", "p3", "pm")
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
        out["dt1"] = torch.from_numpy(dt1); out["dt2"] = torch.from_numpy(dt2)
        out["dt3"] = torch.from_numpy(dt3); out["dtm"] = torch.from_numpy(dt_m)
        out["is_tas"] = torch.from_numpy(is_tas)
        return out


def _asymmetric_min_time_loss(pred: torch.Tensor, target: torch.Tensor, is_tas: torch.Tensor) -> torch.Tensor:
    """Exact minimum-frame-time regression in REAL FRAME UNITS (relative-scaled so 20f and 400f are equally crisp!):
      - On TAS pairs: symmetric Smooth-L1 (`|pred - target| / scale`) anchors exact `1.00x` optimal frame count!
      - On Exploratory pairs: Lower-Expectile (`0.85` weight when `pred > target`, `0.15` when `pred < target`),
        enforcing `d*(s, g) <= dt` without letting suboptimal wanderings inflate `d*`!"""
    scale = target.clamp_min(20.0)
    err = (pred - target) / scale
    huber = Fn.smooth_l1_loss(pred / scale, target / scale, beta=0.15, reduction="none")
    w_exp = torch.where(err > 0.0, torch.full_like(err, 0.85), torch.full_like(err, 0.15))
    w = torch.where(is_tas, torch.ones_like(err), w_exp)
    return (w * huber).mean()


def compute_v5_loss(model: TiedWorldCRL, bt: dict, phys_asym: float = 0.0):
    B = bt["dtm"].shape[0]
    dev = bt["dtm"].device
    is_tas = bt["is_tas"]

    # 50% pure full-state tied goals (`phi === psi`!), 50% partial/masked goals (pos+flags, pure pos, zero-coord flags!)
    mp, mk, mf, mg, mo = _sample_goal_masks(B, dev)
    full_half = torch.rand(B, device=dev) < 0.50
    mp = mp | full_half; mk = mk | full_half; mf = mf | full_half; mg = mg | full_half; mo = mo | full_half

    keys = ("s", "p1", "p2", "p3", "pm")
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
    psi_m = _enc_g("pm")

    # Wrong-flag hard negative (physically impossible / wrong progress state!)
    gi_wf = bt["pm"]["gi"].clone()
    gi_wf[:, model.c_stars] = (gi_wf[:, model.c_stars] + torch.randint(1, 5, (B,), device=dev)) % 121
    gi_wf[:, model.c_rcoins] = (gi_wf[:, model.c_rcoins] + torch.randint(1, 5, (B,), device=dev)) % 9
    gi_wf[:, model.c_save] = gi_wf[:, model.c_save] ^ (1 << torch.randint(0, 12, (B,), device=dev))
    psi_wf = _enc_g("pm", gi_ov=gi_wf)

    d_mat = model.iqe_distance(phi_s[:, None, :, :], psi_m[None, :, :, :])  # [B, B] in REAL FRAMES!
    d_pos = torch.diagonal(d_mat)
    d1 = model.iqe_distance(phi_s, psi_1)
    d2 = model.iqe_distance(phi_s, psi_2)
    d3 = model.iqe_distance(phi_s, psi_3)
    d_wf = model.iqe_distance(phi_s, psi_wf)

    # 1) Forward-Only Same-Zone InfoNCE with DECOUPLED temperature `tau_nce` (NO compression of `d_pos`!)
    #    Notice: we subtract `dt_m` from `d_pos` ONLY inside InfoNCE? Better: divide raw `d` by `tau_nce` (learned ~35f)
    #    and keep `loss_cal` strong (`2.0x`) so `d` stays anchored at `1.00x` exact frames while InfoNCE separates negatives!
    tau_nce = torch.exp(model.log_tau_nce.clamp(math.log(8.0), math.log(150.0)))
    e_mat = -d_mat / tau_nce
    e_wf = torch.where(mf, -d_wf / tau_nce, torch.full_like(d_wf, -1e4))
    logits = torch.cat([e_mat, (e_wf + math.log(2.0))[:, None]], dim=1)
    targets = torch.arange(B, device=dev)
    loss_nce = Fn.cross_entropy(logits, targets)

    # 2) Strong Exact Minimum-Frame-Time Calibration across ALL 4 horizons (prevents InfoNCE compression!)
    loss_cal = (
        _asymmetric_min_time_loss(d1, bt["dt1"], is_tas)
        + _asymmetric_min_time_loss(d2, bt["dt2"], is_tas)
        + _asymmetric_min_time_loss(d3, bt["dt3"], is_tas)
        + _asymmetric_min_time_loss(d_pos, bt["dtm"], is_tas)
    ) / 4.0

    # 3) Direct Frame-Scale 3-Horizon Monotonicity (`d1 < d2 < d3` by real frame gap fraction!)
    gap12 = (bt["dt2"] - bt["dt1"]).clamp_min(6.0) * 0.35
    gap23 = (bt["dt3"] - bt["dt2"]).clamp_min(6.0) * 0.35
    loss_mono = (
        (Fn.relu(d1 - d2 + gap12) / bt["dt2"].clamp_min(20.0)).mean()
        + (Fn.relu(d2 - d3 + gap23) / bt["dt3"].clamp_min(20.0)).mean()
    )

    # 4) Online Semi-Hard Same-Zone Negative Margin (NO blanket reverse-time bias -> pure physical unidirectionality!)
    eye_m = torch.eye(B, dtype=torch.bool, device=dev)
    semi_m = (~eye_m) & (d_mat > 0.85 * d_pos[:, None])
    d_semi = torch.where(semi_m, d_mat, torch.full_like(d_mat, 1e6)).min(dim=1).values
    has_semi = semi_m.any(dim=1).float()
    loss_semi = (Fn.relu((d_pos - d_semi) / bt["dtm"].clamp_min(25.0) + 0.30) * has_semi).sum() / has_semi.sum().clamp_min(1.0)

    loss_wf = (Fn.relu((d_pos - d_wf) / bt["dtm"].clamp_min(25.0) + 0.50) * mf.float()).sum() / mf.float().sum().clamp_min(1.0)

    # Optional Physics-Gated Unidirectionality: ONLY enforce `d(s->g) < d(g->s)` on TRUE one-way physics!
    #   (a) Big gravity drops (`dy < -180u`), OR (b) Irreversible progress (`stars`, `keys`, `save_flags`, `red_coins` gained!)
    # Never penalizes dropping down a climb! Keeps 100.0% exact triangle inequality (`phi === psi`)!
    loss_pasym = torch.zeros((), device=dev)
    if phys_asym > 0.0:
        pm_d = bt["pm"]
        phi_m = model.encode_state(pm_d["gi"], pm_d["gf"], pm_d["oi"], pm_d["of"], pm_d["om"], g_zone_override=gz["pm"])
        d_rev_m = model.iqe_distance(phi_m, phi_s)  # exact reverse distance `pm -> s`!
        dy_m = pm_d["gf"][:, model.c_py].float() - s["gf"][:, model.c_py].float()
        irrev = (
            (dy_m < -180.0)
            | (pm_d["gi"][:, model.c_stars] > s["gi"][:, model.c_stars])
            | (pm_d["gi"][:, model.c_keys] > s["gi"][:, model.c_keys])
            | (pm_d["gi"][:, model.c_rcoins] > s["gi"][:, model.c_rcoins])
            | ((pm_d["gi"][:, model.c_save] & ~s["gi"][:, model.c_save]) != 0)
        )
        if irrev.any():
            # Require climbing back up / reversing irreversible flags to cost >= 1.65x forward frames!
            loss_pasym = (Fn.relu((1.65 * d_pos - d_rev_m) / bt["dtm"].clamp_min(25.0)) * irrev.float()).sum() / irrev.float().sum().clamp_min(1.0)

    loss = 1.0 * loss_nce + 2.5 * loss_cal + 0.8 * loss_mono + 0.4 * loss_semi + 0.5 * loss_wf + phys_asym * loss_pasym

    with torch.no_grad():
        top1 = float((logits.argmax(dim=1) == targets).float().mean())
        top5 = float((logits.topk(5, dim=1).indices == targets[:, None]).any(dim=1).float().mean())
        mono_acc = float(((d1 < d2) & (d2 < d3)).float().mean())
        flag_acc = float(((d_pos < d_wf).float() * mf.float()).sum() / mf.float().sum().clamp_min(1.0))
        ratio_med = float(torch.median(d_pos / bt["dtm"].clamp_min(8.0)).item())
        rel_err = float(((d_pos - bt["dtm"]).abs() / bt["dtm"].clamp_min(10.0)).mean())
        all_dt = torch.cat([bt["dt1"], bt["dt2"], bt["dt3"], bt["dtm"]]).cpu().numpy()
        all_dp = torch.cat([d1, d2, d3, d_pos]).float().cpu().numpy()
        rho = float(spearmanr(all_dt, all_dp).statistic)
        sh_m = all_dt <= 100.0
        rho_sh = float(spearmanr(all_dt[sh_m], all_dp[sh_m]).statistic) if sh_m.sum() > 10 else 0.0

    return loss, dict(loss=float(loss.detach()), nce=float(loss_nce.detach()), top1=top1, top5=top5,
                      mono=mono_acc, flag=flag_acc, ratio=ratio_med, iqe=rel_err, rho=rho, rho_sh=rho_sh)


@torch.no_grad()
def eval_v5(model: TiedWorldCRL, va_corpus: TASTaggedSameZoneCorpus, dev: torch.device, n_batches: int = 12, B: int = 96):
    model.eval()
    rng = np.random.default_rng(12345)
    agg = {}
    for _ in range(n_batches):
        bt = _to_dev(va_corpus.sample_batch(B, rng, same_zone_prob=0.85), dev)
        with torch.autocast("cuda", torch.bfloat16):
            _, m = compute_v5_loss(model, bt)
        for k, v in m.items():
            agg[k] = agg.get(k, 0.0) + v / n_batches
    return agg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=3200)
    ap.add_argument("--batch", type=int, default=128)
    ap.add_argument("--d", type=int, default=384)
    ap.add_argument("--layers", type=int, default=6)
    ap.add_argument("--lr", type=float, default=2.2e-4)
    ap.add_argument("--phys_asym", type=float, default=0.0)
    ap.add_argument("--init", default=os.path.join(E.CKPT_DIR, "world_crl_v4_samezone_tf.pt"))
    ap.add_argument("--out", default=os.path.join(E.CKPT_DIR, "world_crl_v5_true_qmet.pt"))
    args = ap.parse_args()

    dev = torch.device("cuda")
    torch.backends.cuda.matmul.allow_tf32 = True
    sch = Schema()
    data_root = os.path.join(BACKBONE_DIR, "data")

    print("=== Loading WorldCRL-V5 Tied Min-Frame-Time Corpus (ZERO held-70star!) ===", flush=True)
    obrrt2_dirs = sorted(glob.glob(os.path.join(data_root, "v10_obrrt2", "b2-*")))
    tr_corpus = TASTaggedSameZoneCorpus([
        ("tas120", [os.path.join(data_root, "tas120")], 0.20),
        ("tas_2012", [os.path.join(data_root, "v8/tas_2012")], 0.17),
        ("tas_rikku", [os.path.join(data_root, "v8/tas_rikku")], 0.17),
        ("obrrt2_trees", obrrt2_dirs, 0.20),
        ("her_selfplay", [os.path.join(data_root, "v9/her_selfplay")], 0.07),
        ("rl_winners", [os.path.join(data_root, "v10/rl_winners"), os.path.join(data_root, "v13/rl_winners")], 0.07),
        ("wall_escapes", [os.path.join(data_root, "v12/wall_escapes")], 0.06),
        ("acrobatics", [os.path.join(data_root, "v15/acrobatics")], 0.06),
    ], sch)
    va_corpus = TASTaggedSameZoneCorpus([("held_70star", [os.path.join(data_root, "v8/held_70star")], 1.0)], sch)

    model = TiedWorldCRL(sch, d=args.d, n_layers=args.layers, n_heads=8).to(dev)
    if args.init and os.path.isfile(args.init):
        ck = torch.load(args.init, map_location="cpu", weights_only=False)
        missing, unexp = model.load_state_dict(ck["model"], strict=False)
        print(f"[WorldCRL-V5] Warm-started from {args.init} (missing={missing})", flush=True)
    n_p = sum(p.numel() for p in model.parameters()) / 1e6
    print(f"[WorldCRL-V5-TiedQMet] Params={n_p:.2f}M | d={args.d} | layers={args.layers} | B={args.batch}", flush=True)

    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    def lr_fn(st):
        if st < 100:
            return float(st + 1) / 100.0
        p = float(st - 100) / max(1, args.steps - 100)
        return 0.05 + 0.95 * 0.5 * (1.0 + math.cos(math.pi * p))
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lr_fn)
    rng = np.random.default_rng(2028)

    t0 = time.time()
    best_sc = -1e9
    with mlf.start_run("taswm-world-crl", f"world_crl_v5_tied_qmet_s{args.steps}", vars(args)):
        for st in range(1, args.steps + 1):
            model.train()
            bt = _to_dev(tr_corpus.sample_batch(args.batch, rng, same_zone_prob=0.85), dev)
            with torch.autocast("cuda", torch.bfloat16):
                loss, m = compute_v5_loss(model, bt, phys_asym=args.phys_asym)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.5)
            opt.step()
            sched.step()

            if st % 250 == 0 or st == 1:
                print(
                    f"  [step {st:4d}/{args.steps} | {time.time()-t0:5.1f}s] loss={m['loss']:.3f} rho={m['rho']:.3f} "
                    f"rhoSh={m['rho_sh']:.3f} mono={100*m['mono']:4.1f}% ratio={m['ratio']:.2f}x iqe={m['iqe']:.2f} "
                    f"top1={100*m['top1']:4.1f}% flag={100*m['flag']:4.1f}%",
                    flush=True,
                )
                mlf.log_metrics({f"tr_{k}": v for k, v in m.items()}, step=st)

            if st % 500 == 0 or st == args.steps:
                mv = eval_v5(model, va_corpus, dev, n_batches=12, B=96)
                print(
                    f"    [HELD-70star @ {st:4d}] rho={mv['rho']:.3f} rhoSh={mv['rho_sh']:.3f} mono={100*mv['mono']:4.1f}% "
                    f"ratio={mv['ratio']:.2f}x iqe={mv['iqe']:.2f} | top1={100*mv['top1']:4.1f}% top5={100*mv['top5']:4.1f}% flag={100*mv['flag']:4.1f}%",
                    flush=True,
                )
                mlf.log_metrics({f"va_{k}": v for k, v in mv.items()}, step=st)
                sc = 1.5 * mv["rho"] + 1.5 * mv["rho_sh"] + mv["mono"] + 0.5 * mv["top1"] - 1.2 * mv["iqe"] - 0.5 * abs(mv["ratio"] - 1.0)
                if sc > best_sc:
                    best_sc = sc
                    torch.save(dict(
                        arch="TiedWorldCRL",
                        cfg=dict(d=args.d, n_layers=args.layers, n_heads=8, n_geo_tok=model.n_geo_tok,
                                 n_obj_tok=model.n_obj_tok, iqe_k=model.iqe_k, iqe_l=model.iqe_l),
                        model=model.state_dict(), metrics=mv, step=st,
                    ), args.out)
    print(f"[WorldCRL-V5-TiedQMet DONE in {time.time()-t0:.1f}s] Saved -> {args.out}!", flush=True)


if __name__ == "__main__":
    main()
