"""ComboProposer: Fast Causal Autoregressive Button-Combo & Stick Transformer for SM64 TAS tricks.

Instead of random brute-force buttons (legacy scattershot), ComboProposer learns the conditional
distribution p(btn_t, stick_t | s_0, local_geo_0, goal_rel, mode, past_actions) directly from
fast 120-star / 16-star / 0-star / IL TASes + campaign trajectories!

Generates 256+ coherent H-frame discrete button combos (BLJ Z+A mashes, steep-slope superjumps,
frame-exact wall kicks, dive-rollouts, long-jump chains, triple-jumps, slide kicks) in <4 ms on GPU,
ready to be screened by HyperMarioWM and verified in sm64env!
"""
import math
import torch
import torch.nn as nn
import torch.nn.functional as Fn
import numpy as np
import hyper_wm as HWM

N_BTN_CLS = 8     # 3-bit joint (A=1, B=2, Z=4)
N_DIR_BINS = 16   # relative to goal direction (bin 0 = toward goal, bin 8 = backward / BLJ!)
N_MAG_BINS = 4    # [0.0, 0.35, 0.75, 1.0]
MAG_VALS = torch.tensor([0.0, 0.35, 0.75, 1.0], dtype=torch.float32)
N_MODES = 5       # 0=any_fast, 1=blj/back_speed, 2=steep_slope/superjump, 3=wall_kick/vert, 4=flat_tech(lj/dive/tj)


def quantize_actions(th: torch.Tensor, mg: torch.Tensor, btn: torch.Tensor, goal_yaw: torch.Tensor):
    """Quantize continuous world-frame actions (th, mg, btn [B, H]) relative to goal_yaw [B] -> discrete targets."""
    b_cls = (btn[..., 0] > 0.5).long() + 2 * (btn[..., 1] > 0.5).long() + 4 * (btn[..., 2] > 0.5).long()
    rel = (th - goal_yaw[:, None] + math.pi) % (2 * math.pi) - math.pi  # [-pi, pi]
    # bin 0 centered at 0 rad
    d_bin = torch.round(rel / (2 * math.pi / N_DIR_BINS)).long() % N_DIR_BINS
    # nearest mag bin
    m_vals = MAG_VALS.to(mg.device)
    m_bin = (mg[..., None] - m_vals[None, None, :]).abs().argmin(dim=-1)
    return b_cls, d_bin, m_bin


def dequantize_actions(b_cls: torch.Tensor, d_bin: torch.Tensor, m_bin: torch.Tensor, goal_yaw: torch.Tensor, jitter_ang: torch.Tensor = None):
    """Discrete (b_cls, d_bin, m_bin [B, H]) -> world-frame (th, mg, btn3 [B, H, 3])."""
    rel = d_bin.float() * (2 * math.pi / N_DIR_BINS)
    if jitter_ang is not None:
        rel = rel + jitter_ang
    th = goal_yaw[:, None] + rel
    mg = MAG_VALS.to(b_cls.device)[m_bin]
    btn = torch.stack([
        ((b_cls & 1) != 0).float(),
        ((b_cls & 2) != 0).float(),
        ((b_cls & 4) != 0).float(),
    ], dim=-1)
    return th, mg, btn


def goal_features_mario_frame(s0: torch.Tensor, goal_xyz: torch.Tensor):
    """Relative goal vector in Mario's heading frame + world goal_yaw."""
    dp = goal_xyz - s0[:, :3]  # [B, 3]
    dist_h = torch.sqrt(dp[:, 0] ** 2 + dp[:, 2] ** 2 + 1e-6)
    goal_yaw = torch.atan2(dp[:, 0], dp[:, 2])
    sin_y, cos_y = s0[:, 11], s0[:, 12]
    # Project dp onto Mario forward (sin_y, cos_y) and right (cos_y, -sin_y)
    fwd = dp[:, 0] * sin_y + dp[:, 2] * cos_y
    right = dp[:, 0] * cos_y - dp[:, 2] * sin_y
    dy = dp[:, 1]
    feats = torch.stack([
        HWM.symlog(fwd, 100.0),
        HWM.symlog(right, 100.0),
        HWM.symlog(dy, 100.0),
        HWM.symlog(dist_h, 200.0),
        dp[:, 0] / dist_h,
        dp[:, 2] / dist_h,
    ], dim=-1)  # [B, 6]
    return feats, goal_yaw


class ComboProposer(nn.Module):
    """Causal Transformer predicting H-step discrete button combos & coarse stick headings."""

    def __init__(self, n_actions: int, H: int = 24, d: int = 192, layers: int = 4, heads: int = 4):
        super().__init__()
        self.n_actions = n_actions
        self.H = H
        self.d = d

        # Context encoder: state_enc(39) + act_emb(32) + geo(32) + goal(6) + mode_emb(16) + prev_btn(3)
        self.aemb = nn.Embedding(n_actions, 32)
        self.memb = nn.Embedding(N_MODES, 16)
        ctx_in = (HWM.S_DIM - 3 + 6) + 32 + HWM.GEO_DIM + 6 + 16 + 3
        self.ctx_proj = nn.Sequential(nn.Linear(ctx_in, d), nn.SiLU(), nn.Linear(d, d))

        # Autoregressive step token embeddings (shifted by 1; token 0 = BOS)
        self.btn_emb = nn.Embedding(N_BTN_CLS + 1, d)
        self.dir_emb = nn.Embedding(N_DIR_BINS + 1, d)
        self.mag_emb = nn.Embedding(N_MAG_BINS + 1, d)
        self.pos_emb = nn.Parameter(torch.randn(1, H, d) * 0.02)

        enc_layer = nn.TransformerEncoderLayer(
            d_model=d, nhead=heads, dim_feedforward=d * 4,
            dropout=0.05, activation="gelu", batch_first=True, norm_first=True,
        )
        self.tr = nn.TransformerEncoder(enc_layer, num_layers=layers)
        self.norm = nn.LayerNorm(d)
        self.head_btn = nn.Linear(d, N_BTN_CLS)
        self.head_dir = nn.Linear(d, N_DIR_BINS)
        self.head_mag = nn.Linear(d, N_MAG_BINS)

    def encode_ctx(self, wm: HWM.HyperMarioWM, s0, act0, g0, goal_xyz, mode, prev_btn):
        se = wm.encode_state(s0)
        gf = wm.geo_feats(g0)
        grel, goal_yaw = goal_features_mario_frame(s0, goal_xyz)
        ae = self.aemb(act0.clamp(0, self.n_actions - 1))
        me = self.memb(mode.clamp(0, N_MODES - 1))
        ctx = self.ctx_proj(torch.cat([se, ae, gf, grel, me, prev_btn], dim=-1))
        return ctx, goal_yaw

    def forward(self, ctx, b_in, d_in, m_in):
        """Teacher-forced forward pass. b_in, d_in, m_in: [B, H] shifted right with BOS at t=0."""
        B, H = b_in.shape
        x = (
            ctx[:, None, :]
            + self.btn_emb(b_in)
            + self.dir_emb(d_in)
            + self.mag_emb(m_in)
            + self.pos_emb[:, :H, :]
        )
        mask = torch.triu(torch.full((H, H), float("-inf"), device=x.device), diagonal=1)
        h = self.norm(self.tr(x, mask=mask))
        return self.head_btn(h), self.head_dir(h), self.head_mag(h)

    @torch.no_grad()
    def sample(
        self, wm: HWM.HyperMarioWM, s0, act0, g0, goal_xyz, mode, prev_btn,
        H: int = None, temp_btn: float = 1.0, temp_dir: float = 0.85,
        top_p: float = 0.92, jitter_std: float = 0.12,
    ):
        """Autoregressively sample B coherent discrete button-combo & stick trajectories in <4 ms!"""
        H = H or self.H
        B = s0.shape[0]
        dev = s0.device
        ctx, goal_yaw = self.encode_ctx(wm, s0, act0, g0, goal_xyz, mode, prev_btn)

        b_in = torch.full((B, H), N_BTN_CLS, dtype=torch.long, device=dev)
        d_in = torch.full((B, H), N_DIR_BINS, dtype=torch.long, device=dev)
        m_in = torch.full((B, H), N_MAG_BINS, dtype=torch.long, device=dev)

        b_out = torch.zeros((B, H), dtype=torch.long, device=dev)
        d_out = torch.zeros((B, H), dtype=torch.long, device=dev)
        m_out = torch.zeros((B, H), dtype=torch.long, device=dev)

        def sample_logits(logits, temp):
            p = Fn.softmax(logits / max(temp, 1e-3), dim=-1)
            if top_p < 0.999:
                sp, si = p.sort(dim=-1, descending=True)
                cs = sp.cumsum(dim=-1)
                drop = cs - sp > top_p
                sp = sp.masked_fill(drop, 0.0)
                sp = sp / sp.sum(dim=-1, keepdim=True).clamp(min=1e-8)
                pick = torch.multinomial(sp, 1).squeeze(-1)
                return si.gather(-1, pick[:, None]).squeeze(-1)
            return torch.multinomial(p, 1).squeeze(-1)

        for t in range(H):
            lb, ld, lm = self.forward(ctx, b_in[:, :t + 1], d_in[:, :t + 1], m_in[:, :t + 1])
            bt = sample_logits(lb[:, -1], temp_btn)
            dt = sample_logits(ld[:, -1], temp_dir)
            mt = sample_logits(lm[:, -1], temp_dir)
            b_out[:, t] = bt
            d_out[:, t] = dt
            m_out[:, t] = mt
            if t + 1 < H:
                b_in[:, t + 1] = bt
                d_in[:, t + 1] = dt
                m_in[:, t + 1] = mt

        jit = torch.randn(B, H, device=dev) * jitter_std if jitter_std > 0 else None
        th, mg, btn = dequantize_actions(b_out, d_out, m_out, goal_yaw, jit)
        return th, mg, btn, b_out


def load_combo_proposer(ckpt_path: str, device):
    ck = torch.load(ckpt_path, map_location=device, weights_only=False)
    cfg = ck["cfg"]
    cp = ComboProposer(cfg["n_actions"], H=cfg["H"], d=cfg["d"], layers=cfg["layers"], heads=cfg["heads"]).to(device)
    cp.load_state_dict(ck["model"])
    cp.eval()
    for p in cp.parameters():
        p.requires_grad_(False)
    return cp, ck
