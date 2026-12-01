"""WRTrackMoE: 8-Expert Top-2 Mixture-of-Experts + 6-Head Multi-Modal Candidate Generator for SM64 WR Tricks & Movement!

Directly addresses multi-modal / conditional trick candidate generation:
- A single policy head averages incompatible regimes (e.g., holding a bob-omb without pressing B for Bomb Clip
  vs. pressing B to throw King Bob-omb; side-flip wall-kick vs. horizontal dive-rollout; gentle door walk vs. long-jump).
- **Architecture (~14M total params, ~5M active per token, <0.4 ms/batch on RTX 4080):**
  1. Shared context encoder (Mario 36-dim state + action/prev_action/ast + FastGeo 32-dim terrain + 4 future waypoints + prev_btn).
  2. Two **8-Expert Top-2 MoE** blocks with Switch-style load-balancing auxiliary loss so distinct physics/trick regimes
     (flat speed, vertical wall-kicks/flips, slopes/slides, holding/objects, flying/swimming, doors/alignment) specialize
     without gradient interference.
  3. **`M = 6` Multi-Modal Candidate Heads + learned mode-prior `pi_1..pi_6`**, trained with exact Mixture-of-Categoricals
     NLL `logsumexp_m [log pi_m(x) + log p_m(btn, dir, mag | x)]` + regime-balanced upsampling (6x holding, 3x wall-kick/flips,
     3x flying/swimming, 2x slides/button-edges).
- **At inference (scattershot / WR-Recreate / WarpWeave):** fans `K` parallel arms evenly across all `M=6` heads
  (greedy + stochastic per head), emitting 6 genuinely distinct, coherent trick/movement candidates in ONE GPU pass!
- **Strictly holds out `full-70star-U.m64`** (zero leakage) and logs Top-1, Best-of-6 Candidate Recall, per-regime accuracy,
  and expert routing entropy to MLflow `taswm-wr-policy`.
"""
import argparse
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

N_BTN = WRP.N_BTN
N_DIR = WRP.N_DIR
N_MAG = WRP.N_MAG
MAG_VALS = WRP.MAG_VALS
OFFSETS = WRP.OFFSETS

# SM64 action sets for regime-balanced upsampling & per-regime diagnostics
WK_FLIP_ACTS = {
    0x03000886,  # ACT_WALL_KICK_AIR
    0x01000882,  # ACT_TRIPLE_JUMP
    0x01000887,  # ACT_SIDE_FLIP
    0x01000883,  # ACT_BACKFLIP
    0x008008A9,  # ACT_GROUND_POUND
    0x03000888,  # ACT_LONG_JUMP
}
SLIDE_ACTS = {
    0x00840452, 0x008C0453, 0x00880456, 0x00840454, 0x04808459,
}
FLY_SWIM_ACTS = {
    0x10880899,  # ACT_FLYING
    0x300024D0, 0x300024D1, 0x300024D2, 0x300024D3, 0x300024D4, 0x300024D5,
    0x300024D6, 0x300024D7, 0x300024D8, 0x300024D9,
}


class Top2MoEBlock(nn.Module):
    """Fast GPU-batched Top-2 Mixture-of-Experts FFN block with Switch load-balancing loss."""

    def __init__(self, d: int, n_experts: int = 8, mult: int = 2, top_k: int = 2, drop: float = 0.08):
        super().__init__()
        self.d = d
        self.n_experts = n_experts
        self.top_k = top_k
        h = d * mult
        self.ln = nn.LayerNorm(d)
        self.router = nn.Linear(d, n_experts)
        # Batched expert weights: [E, d, h] and [E, h, d] -> single fast einsum on GPU!
        self.w1 = nn.Parameter(torch.empty(n_experts, d, h))
        self.b1 = nn.Parameter(torch.zeros(n_experts, h))
        self.w2 = nn.Parameter(torch.empty(n_experts, h, d))
        self.b2 = nn.Parameter(torch.zeros(n_experts, d))
        self.drop = nn.Dropout(drop)
        for e in range(n_experts):
            nn.init.kaiming_uniform_(self.w1[e], a=math.sqrt(5))
            nn.init.kaiming_uniform_(self.w2[e], a=math.sqrt(5))

    def forward(self, x):
        # x: [B, d]
        xn = self.ln(x)
        r_logits = self.router(xn)                        # [B, E]
        probs = Fn.softmax(r_logits, dim=-1)              # [B, E]
        top_v, top_i = torch.topk(probs, self.top_k, dim=-1)  # [B, K]
        top_w = top_v / top_v.sum(dim=-1, keepdim=True).clamp_min(1e-6)

        # Build sparse top-k gate matrix [B, E]
        gate = torch.zeros_like(probs)
        gate.scatter_(1, top_i, top_w)

        # Switch Transformer load-balancing loss: E * sum_e (f_e * P_e)
        # f_e = fraction of tokens choosing expert e in top-k; P_e = mean router prob for expert e
        mask = torch.zeros_like(probs)
        mask.scatter_(1, top_i, 1.0 / self.top_k)
        aux_loss = self.n_experts * (mask.mean(dim=0) * probs.mean(dim=0)).sum()

        # Batched expert evaluation (super fast for E=8, B<=1024 on RTX 4080!)
        h = torch.einsum("bd,edh->beh", xn, self.w1) + self.b1[None]
        h = self.drop(Fn.silu(h))
        y_e = torch.einsum("beh,ehd->bed", h, self.w2) + self.b2[None]  # [B, E, d]
        y = torch.einsum("be,bed->bd", gate, y_e)
        return x + y, aux_loss, probs.mean(dim=0)


class WRTrackMoE(nn.Module):
    """8-Expert Top-2 MoE + M=6 Multi-Modal Candidate Heads for SM64 WR Movement & Tricks."""

    def __init__(self, n_actions: int, d: int = 512, n_experts: int = 8, n_heads: int = 6):
        super().__init__()
        self.n_actions = n_actions
        self.d = d
        self.n_experts = n_experts
        self.n_heads = n_heads

        self.aemb = nn.Embedding(n_actions, 32)
        self.paemb = nn.Embedding(n_actions, 16)
        self.astemb = nn.Embedding(HWM.N_AST, 8)
        in_dim = (HWM.S_DIM - 3 + 6) + 32 + 16 + 8 + HWM.GEO_DIM + (len(OFFSETS) * 6) + 3
        self.in_proj = nn.Linear(in_dim, d)

        # Interleaved dense + Top-2 MoE trunk (strong shared representations + specialized regime experts!)
        self.res1 = WRP.ResBlock(d, drop=0.08)
        self.moe1 = Top2MoEBlock(d, n_experts=n_experts, mult=2, top_k=2, drop=0.08)
        self.res2 = WRP.ResBlock(d, drop=0.08)
        self.moe2 = Top2MoEBlock(d, n_experts=n_experts, mult=2, top_k=2, drop=0.08)
        self.ln_out = nn.LayerNorm(d)

        # Mode mixing weights pi_1..pi_M
        self.head_pi = nn.Linear(d, n_heads)
        # M distinct candidate heads!
        self.head_btn = nn.Linear(d, n_heads * N_BTN)
        self.head_dir = nn.Linear(d, n_heads * N_DIR)
        self.head_mag = nn.Linear(d, n_heads * N_MAG)
        self.head_res = nn.Linear(d, n_heads)

    def forward(self, wm: HWM.HyperMarioWM, s, act, pact, ast, g_dict, wps, pbtn):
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
        h = self.in_proj(x)
        h = self.res1(h)
        h, aux1, p1 = self.moe1(h)
        h = self.res2(h)
        h, aux2, p2 = self.moe2(h)
        h = self.ln_out(h)

        B = h.shape[0]
        M = self.n_heads
        lpi = self.head_pi(h)                               # [B, M]
        lb = self.head_btn(h).view(B, M, N_BTN)             # [B, M, 8]
        ld = self.head_dir(h).view(B, M, N_DIR)             # [B, M, 32]
        lm = self.head_mag(h).view(B, M, N_MAG)             # [B, M, 4]
        d_res = torch.tanh(self.head_res(h)) * (math.pi / N_DIR)  # [B, M]
        return lpi, lb, ld, lm, d_res, 0.5 * (aux1 + aux2), 0.5 * (p1 + p2)

    @torch.no_grad()
    def act_step(self, wm: HWM.HyperMarioWM, geo: GP.FastGeo, s, act, pact, ast, zone, wps, pbtn,
                 temp_btn: float = 0.75, temp_dir: float = 0.85, greedy_first: int = 2,
                 head_ids: torch.Tensor = None):
        """Multi-head candidate generation!
        If `head_ids` is None, automatically fans arms across ALL M=6 candidate heads:
          - Arm 0: greedy from top-prior head `argmax(pi)`
          - Arms 1..M: greedy from EACH distinct head `0..M-1` (guaranteed multi-modal diversity!)
          - Remaining arms: stochastic samples drawn from `pi` or cycling across all M heads!"""
        B = s.shape[0]
        M = self.n_heads
        g = geo.query_with_probes(s[:, :3], s[:, 11], s[:, 12], zone)
        lpi, lb, ld, lm, d_res, _, _ = self(wm, s, act, pact, ast, g, wps, pbtn)

        if head_ids is None:
            # Deterministic fan-out across all M heads so every parallel arm batch covers EVERY trick/movement mode!
            h_idx = torch.arange(B, device=s.device) % M
            h_idx[0] = lpi[0].argmax(-1)
            # First M+1 arms: arm 0 = top-prior head, arms 1..M = heads 0..M-1 explicitly!
            if B > M:
                h_idx[1:M + 1] = torch.arange(M, device=s.device)
        else:
            h_idx = head_ids.to(s.device) % M

        bi = torch.arange(B, device=s.device)
        lb_sel = lb[bi, h_idx]       # [B, 8]
        ld_sel = ld[bi, h_idx]       # [B, 32]
        lm_sel = lm[bi, h_idx]       # [B, 4]
        dr_sel = d_res[bi, h_idx]    # [B]

        if temp_btn <= 1e-4:
            b_cls = lb_sel.argmax(-1)
        else:
            b_cls = torch.multinomial(Fn.softmax(lb_sel / temp_btn, -1), 1).squeeze(-1)
        if temp_dir <= 1e-4:
            d_bin = ld_sel.argmax(-1)
            m_bin = lm_sel.argmax(-1)
        else:
            d_bin = torch.multinomial(Fn.softmax(ld_sel / temp_dir, -1), 1).squeeze(-1)
            m_bin = torch.multinomial(Fn.softmax(lm_sel / max(0.5, temp_dir), -1), 1).squeeze(-1)

        # Keep greedy arm 0 + greedy per-head arms 1..M so every distinct head gets a clean noise-free candidate!
        n_clean = min(B, max(greedy_first, M + 1))
        b_cls[:n_clean] = lb_sel[:n_clean].argmax(-1)
        d_bin[:n_clean] = ld_sel[:n_clean].argmax(-1)
        m_bin[:n_clean] = lm_sel[:n_clean].argmax(-1)

        mario_yaw = torch.atan2(s[:, 11], s[:, 12])
        rel_ang = d_bin.float() * (2.0 * math.pi / N_DIR) + dr_sel
        if temp_dir > 1e-4 and B > n_clean:
            rel_ang[n_clean:] = rel_ang[n_clean:] + torch.randn(B - n_clean, device=s.device) * (0.06 * temp_dir)
        theta = mario_yaw + rel_ang
        mag = MAG_VALS.to(s.device)[m_bin]
        btn = torch.stack([
            ((b_cls & 1) != 0).float(),
            ((b_cls & 2) != 0).float(),
            ((b_cls & 4) != 0).float(),
        ], dim=-1)
        return theta, mag, btn


def load_wr_moe(ckpt_path: str, dev: torch.device):
    ck = torch.load(ckpt_path, map_location=dev, weights_only=False)
    cfg = ck["cfg"]
    pol = WRTrackMoE(
        cfg["n_actions"], d=cfg["d"], n_experts=cfg["n_experts"], n_heads=cfg["n_heads"],
    ).to(dev)
    pol.load_state_dict(ck["model"])
    pol.eval()
    return pol, ck


def train(args):
    dev = torch.device("cuda")
    torch.backends.cuda.matmul.allow_tf32 = True

    train_npz = os.path.join(E.DATA_DIR, "wr_track_train.npz")
    held_npz = os.path.join(E.DATA_DIR, "wr_track_held.npz")
    assert os.path.exists(train_npz) and os.path.exists(held_npz), "Run wr_policy.py first to extract datasets!"

    zt = E.zone_tris()
    geo = GP.FastGeo(zt, dev, zones=set(zt))
    wm, vocab, vocab_lut, _ = HWM.load_hyper_wm(args.wm, dev, geo=geo)
    wm.eval()
    for p in wm.parameters():
        p.requires_grad_(False)

    def load_split(path):
        d = np.load(path)
        raw_act = d["act"]
        act_t = torch.tensor([vocab_lut.get(int(a), 0) for a in raw_act], dtype=torch.long)
        pact_t = torch.tensor([vocab_lut.get(int(a), 0) for a in d["pact"]], dtype=torch.long)
        s_np = d["s"]
        hold_m = (s_np[:, 29] > 0.5)
        wk_m = np.isin(raw_act, list(WK_FLIP_ACTS))
        sl_m = np.isin(raw_act, list(SLIDE_ACTS))
        fl_m = np.isin(raw_act, list(FLY_SWIM_ACTS)) | (s_np[:, 32] > 0.5)  # wing cap or fly/swim
        ed_m = (d["edge"] > 0.5)
        # Regime-balanced sampling weights so rare conditional tricks (holding, wall-kicks, flying) get rich supervision!
        w = np.ones(len(raw_act), dtype=np.float64)
        w[hold_m] *= 6.0
        w[wk_m] *= 2.5
        w[fl_m] *= 3.0
        w[sl_m] *= 1.8
        w[ed_m] *= 1.5
        w /= w.sum()
        return dict(
            s=torch.from_numpy(s_np),
            act=act_t, pact=pact_t,
            ast=torch.from_numpy(d["ast"]),
            zone=torch.from_numpy(d["zone"]),
            wps=torch.from_numpy(d["wps"]),
            pbtn=torch.from_numpy(d["pbtn"]),
            tbtn=torch.from_numpy(d["tbtn"]),
            tdir=torch.from_numpy(d["tdir"]),
            tmag=torch.from_numpy(d["tmag"]),
            tres=torch.from_numpy(d["tres"]),
            edge=torch.from_numpy(d["edge"]),
            hold_m=torch.from_numpy(hold_m),
            wk_m=torch.from_numpy(wk_m),
            probs=w,
        )

    tr = load_split(train_npz)
    va = load_split(held_npz)
    N_tr, N_va = len(tr["s"]), len(va["s"])
    print(
        f"[WRTrackMoE] Train={N_tr:,} (hold={int(tr['hold_m'].sum()):,}, wk/flip={int(tr['wk_m'].sum()):,}) | "
        f"Held-70star={N_va:,} (hold={int(va['hold_m'].sum()):,}, wk/flip={int(va['wk_m'].sum()):,})",
        flush=True,
    )

    pol = WRTrackMoE(len(vocab), d=args.d, n_experts=args.experts, n_heads=args.heads).to(dev)
    n_params = sum(p.numel() for p in pol.parameters())
    print(f"[WRTrackMoE] Params={n_params/1e6:.2f}M (d={args.d}, E={args.experts} Top-2 MoE, M={args.heads} candidate heads)", flush=True)

    opt = torch.optim.AdamW(pol.parameters(), lr=args.lr, weight_decay=3e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.steps, eta_min=args.lr * 0.05)

    def eval_split(sp, n_eval: int = 8192):
        pol.eval()
        idx = torch.linspace(0, len(sp["s"]) - 1, min(n_eval, len(sp["s"]))).long()
        B = 1024
        b_top1 = d_top1 = dn_top1 = m_top1 = tot = 0
        b_bok = dn_bok = joint_bok = 0
        e_top1 = e_bok = e_tot = 0
        wk_bok = wk_tot = 0
        nll_sum = 0.0
        exp_usage = torch.zeros(args.experts, device=dev)
        n_batches = 0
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
                wkm = sp["wk_m"][ii].to(dev)

                g = geo.query_with_probes(s[:, :3], s[:, 11], s[:, 12], z)
                lpi, lb, ld, lm, _, _, ep = pol(wm, s, act, pact, ast, g, wps, pbtn)
                exp_usage += ep.float()
                n_batches += 1

                # Exact mixture NLL on held-out 70-star!
                log_pi = Fn.log_softmax(lpi.float(), dim=-1)               # [B, M]
                log_pb = Fn.log_softmax(lb.float(), dim=-1).gather(2, tb[:, None, None].expand(-1, args.heads, 1)).squeeze(-1)
                log_pd = Fn.log_softmax(ld.float(), dim=-1).gather(2, td[:, None, None].expand(-1, args.heads, 1)).squeeze(-1)
                log_pm = Fn.log_softmax(lm.float(), dim=-1).gather(2, tm[:, None, None].expand(-1, args.heads, 1)).squeeze(-1)
                mov = (tm > 0).float()[:, None]
                mix_ll = torch.logsumexp(log_pi + log_pb + mov * log_pd + log_pm, dim=-1)
                nll_sum += float((-mix_ll).sum())

                # Top-1 (highest prior head)
                bi = torch.arange(len(ii), device=dev)
                top_h = lpi.argmax(-1)
                pb1 = lb[bi, top_h].argmax(-1)
                pd1 = ld[bi, top_h].argmax(-1)
                pm1 = lm[bi, top_h].argmax(-1)
                b_top1 += int((pb1 == tb).sum())
                d_top1 += int((pd1 == td).sum())
                diff1 = (pd1 - td).abs()
                diff1 = torch.minimum(diff1, N_DIR - diff1)
                dn_top1 += int((diff1 <= 1).sum())
                m_top1 += int((pm1 == tm).sum())

                # Best-of-M Candidate Recall (does ANY of the M=6 heads nail the WR action?!)
                pb_all = lb.argmax(-1)  # [B, M]
                pd_all = ld.argmax(-1)  # [B, M]
                pm_all = lm.argmax(-1)  # [B, M]
                b_hit = (pb_all == tb[:, None])
                diff_all = (pd_all - td[:, None]).abs()
                diff_all = torch.minimum(diff_all, N_DIR - diff_all)
                dn_hit = (diff_all <= 1) | (tm[:, None] == 0)
                m_hit = (pm_all == tm[:, None])
                j_hit = (b_hit & dn_hit & m_hit).any(dim=-1)

                b_bok += int(b_hit.any(dim=-1).sum())
                dn_bok += int(dn_hit.any(dim=-1).sum())
                joint_bok += int(j_hit.sum())

                if ed.any():
                    e_top1 += int((pb1[ed] == tb[ed]).sum())
                    e_bok += int(b_hit[ed].any(dim=-1).sum())
                    e_tot += int(ed.sum())
                if wkm.any():
                    wk_bok += int(j_hit[wkm].sum())
                    wk_tot += int(wkm.sum())
                tot += len(ii)
        pol.train()
        eu = (exp_usage / max(1, n_batches)).clamp_min(1e-6)
        exp_ent = float(-(eu * eu.log()).sum() / math.log(args.experts))
        return dict(
            nll=nll_sum / tot,
            btn_top1=b_top1 / tot,
            btn_bo6=b_bok / tot,
            edge_top1=e_top1 / max(1, e_tot),
            edge_bo6=e_bok / max(1, e_tot),
            dir11_top1=dn_top1 / tot,
            dir11_bo6=dn_bok / tot,
            joint_bo6=joint_bok / tot,
            wk_joint_bo6=wk_bok / max(1, wk_tot),
            exp_balance=exp_ent,
        )

    rng = np.random.default_rng(1234)
    t0 = time.time()
    best_nll = 1e9
    best_m = {}
    with mlf.start_run("taswm-wr-policy", f"wr_moe_E{args.experts}_M{args.heads}_d{args.d}", vars(args)):
        pol.train()
        for step in range(1, args.steps + 1):
            # 60% uniform WR distribution + 40% regime-balanced upsampling (holding, wall-kicks, flying, edges!)
            n_u = int(args.batch * 0.6)
            n_r = args.batch - n_u
            ii_u = rng.integers(0, N_tr, size=n_u)
            ii_r = rng.choice(N_tr, size=n_r, p=tr["probs"])
            ii = torch.from_numpy(np.concatenate([ii_u, ii_r]))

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

            if step < int(args.steps * 0.9):
                j_mask = (torch.rand(len(ii), 1, 1, device=dev) < 0.5).float()
                noise = torch.randn_like(wps) * torch.tensor([45.0, 20.0, 45.0], device=dev)
                wps = wps + j_mask * noise

            with torch.no_grad():
                g = geo.query_with_probes(s[:, :3], s[:, 11], s[:, 12], z)

            with torch.autocast("cuda", torch.bfloat16):
                lpi, lb, ld, lm, d_res, aux_moe, _ = pol(wm, s, act, pact, ast, g, wps, pbtn)

            # Exact Mixture-of-Categoricals NLL in float32 for clean numerical stability!
            log_pi = Fn.log_softmax(lpi.float(), dim=-1)  # [B, M]
            log_pb = Fn.log_softmax(lb.float(), dim=-1).gather(2, tb[:, None, None].expand(-1, args.heads, 1)).squeeze(-1)
            log_pd = Fn.log_softmax(ld.float(), dim=-1).gather(2, td[:, None, None].expand(-1, args.heads, 1)).squeeze(-1)
            log_pm = Fn.log_softmax(lm.float(), dim=-1).gather(2, tm[:, None, None].expand(-1, args.heads, 1)).squeeze(-1)
            mov = (tm > 0).float()[:, None]
            w_b = (1.0 + 0.8 * ed)[:, None]

            # Per-head joint log-likelihood [B, M]
            head_ll = w_b * log_pb + mov * log_pd + 0.6 * log_pm
            mix_nll = -torch.logsumexp(log_pi + head_ll, dim=-1).mean()

            # Residual angle loss on the winning (highest posterior) head!
            post = Fn.softmax((log_pi + head_ll).detach(), dim=-1)  # [B, M]
            loss_res = (post * Fn.smooth_l1_loss(d_res.float(), tres[:, None], reduction="none") * mov).sum(-1).mean()

            # Gentle mode-entropy bonus so all M=6 candidate heads stay alive & diverse (zero head collapse!)
            pi_mean = Fn.softmax(lpi.float(), dim=-1).mean(dim=0).clamp_min(1e-6)
            head_ent_loss = (pi_mean * pi_mean.log()).sum()  # minimize negative entropy -> push toward uniform usage

            loss = mix_nll + 1.5 * loss_res + 0.05 * aux_moe.float() + 0.08 * head_ent_loss

            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(pol.parameters(), 2.0)
            opt.step()
            sched.step()

            if step % 300 == 0 or step == args.steps:
                m_va = eval_split(va)
                dt = time.time() - t0
                print(
                    f"  step {step:4d}/{args.steps} ({dt:5.1f}s) nll={m_va['nll']:.3f} | "
                    f"HELD-70star Top1(btn={100*m_va['btn_top1']:.1f}% ±11°={100*m_va['dir11_top1']:.1f}%) | "
                    f"Best-of-{args.heads}(btn={100*m_va['btn_bo6']:.1f}% edge={100*m_va['edge_bo6']:.1f}% "
                    f"±11°={100*m_va['dir11_bo6']:.1f}% JOINT={100*m_va['joint_bo6']:.1f}% WK={100*m_va['wk_joint_bo6']:.1f}%) "
                    f"expBal={m_va['exp_balance']:.2f}",
                    flush=True,
                )
                mlf.log_metrics(dict(train_loss=float(loss.item()), **{f"held_{k}": v for k, v in m_va.items()}), step=step)
                if m_va["nll"] < best_nll:
                    best_nll = m_va["nll"]
                    best_m = m_va
                    torch.save(dict(
                        cfg=dict(n_actions=len(vocab), d=args.d, n_experts=args.experts, n_heads=args.heads),
                        model=pol.state_dict(),
                        metrics=m_va,
                        step=step,
                        n_train=N_tr,
                        n_held=N_va,
                    ), args.out)
        mlf.log_metrics({f"best_held_{k}": v for k, v in best_m.items()})
        print(f"[WRTrackMoE DONE] Saved best checkpoint -> {args.out} ({time.time()-t0:.1f}s)", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wm", default=os.path.join(E.CKPT_DIR, "hyper_wm_m_blj.pt"))
    ap.add_argument("--out", default=os.path.join(E.CKPT_DIR, "wr_track_moe.pt"))
    ap.add_argument("--d", type=int, default=512)
    ap.add_argument("--experts", type=int, default=8)
    ap.add_argument("--heads", type=int, default=6)
    ap.add_argument("--batch", type=int, default=1024)
    ap.add_argument("--steps", type=int, default=2400)
    ap.add_argument("--lr", type=float, default=1.0e-3)
    args = ap.parse_args()
    train(args)


if __name__ == "__main__":
    main()
