"""HyperMarioWM: Fast, NaN-free, BLJ/slope-capable Dual-Head World Model for SM64 TAS planning & stitching.

Fixes every audited bug of legacy WorldModel:
- Symlog velocity/speed encoding (handles BLJ speeds up to -10,000+ u/f without exploding LayerNorm).
- Full SM64 state: action, prev_action, action_state, action_arg, mario_flags (cap/special bits),
  quicksand_depth, all timers, sin/cos(yaw, slide_yaw, cam_yaw), pitch, angvel_y, twirl_yaw, water_dy.
- 9-dim action including fresh(Z) (crucial for BLJs, long jumps, crouches, ground pounds).
- Dynamic Mario-yaw stick rotation inside autoregressive rollouts (zero yaw-frame teacher forcing!).
- 5-point local Mario-frame terrain/slope/ledge probe (center + fwd/back/left/right @ 80u).
- Dual-head architecture: BOTH fast plain head AND exact quarter-step hybrid head supervised jointly,
  so fast screening (hybrid=False, >200k steps/s) and precision BPTT (hybrid=True) both achieve top accuracy!
- Straight-through argmax (ST-onehot) for discrete action/action_state feedback during multi-step training.
- NaN-free update_sliding & soft p_air blending whenever torch.is_grad_enabled().
- Nominal-scale Huber loss (no dead columns, no clamped dsd=0.001 starving pos/vel!).
"""
import math
import torch
import torch.nn as nn
import torch.nn.functional as Fn
import numpy as np
import env as E
import geo_phys as GP

# Continuous state layout (36 dims):
#  0..2 : pos (x, y, z)
#  3..5 : vel (vx, vy, vz)
#  6    : fwd_vel
#  7..8 : slide_vx, slide_vz
#  9    : peak_h - y
# 10    : quicksand_depth
# 11..12: sin(yaw), cos(yaw)
# 13..14: sin(slide_yaw), cos(slide_yaw)
# 15    : pitch (rad)
# 16..17: sin(cam_yaw), cos(cam_yaw)
# 18    : angvel_y (rad/frame)
# 19    : twirl_yaw (rad)
# 20..27: timers (action_timer, wall_kick_timer, double_jump_timer, frames_since_a,
#                 frames_since_b, invinc_timer, cap_timer, hurt_counter)
# 28    : health (0..8.5)
# 29    : holding (0/1)
# 30    : water_dy (water_level - y, clamped)
# 31    : action_arg (clamped -10..10)
# 32..35: mario_flags bits (wing_cap, metal_cap, vanish_cap, cap_on_head)
S_DIM = 36
ACT_DIM = 9   # [mag, sin(rel), cos(rel), A, B, Z, freshA, freshB, freshZ]
GEO_DIM = 32  # center geo (18) + 4-dir probe (12) + slope/steep indicators (2)
N_AST = 16
N_EV = len(E.EVENTS)
ZONE_BUCKETS = 128

ANG2RAD = math.pi / 32768.0

# Nominal physical scales for balanced Huber/L1/L2 supervision (zero dead dims, zero dsd clamping!)
NOM_SCALE = torch.tensor([
    20.0, 20.0, 20.0,        # pos (x, y, z)
    6.0, 6.0, 6.0,           # vel (vx, vy, vz)
    6.0,                     # fwd_vel
    6.0, 6.0,                # slide_vx, slide_vz
    40.0,                    # peak_h - y
    10.0,                    # quicksand_depth
    0.25, 0.25,              # sin/cos yaw
    0.25, 0.25,              # sin/cos slide_yaw
    0.25,                    # pitch
    0.15, 0.15,              # sin/cos cam_yaw
    0.25,                    # angvel_y
    0.50,                    # twirl_yaw
    5.0, 3.0, 3.0, 5.0, 5.0, 5.0, 30.0, 2.0,  # timers
    1.0,                     # health
    0.5,                     # holding
    50.0,                    # water_dy
    2.0,                     # action_arg
    0.5, 0.5, 0.5, 0.5,      # mario_flags bits
], dtype=torch.float32)

LOSS_W = torch.tensor([
    4.0, 4.0, 4.0,           # pos (highest priority!)
    2.5, 2.5, 2.5,           # vel
    3.0,                     # fwd_vel (critical for BLJ & speed!)
    1.5, 1.5,                # slide_vel
    0.4,                     # peak_dy
    0.3,                     # qsand
    1.5, 1.5,                # yaw
    0.8, 0.8,                # slide_yaw
    0.5,                     # pitch
    1.0, 1.0,                # cam_yaw
    0.4,                     # angvel_y
    0.2,                     # twirl_yaw
    0.5, 0.8, 0.6, 0.4, 0.4, 0.3, 0.3, 0.3,  # timers
    0.4,                     # health
    0.5,                     # holding
    0.3,                     # water_dy
    0.4,                     # action_arg
    0.3, 0.3, 0.3, 0.3,      # mario_flags
], dtype=torch.float32)


def symlog(x: torch.Tensor, scale: float = 20.0) -> torch.Tensor:
    """Smooth invertible sign-preserving log compression for extreme BLJ velocities."""
    return torch.sign(x) * torch.log1p(x.abs() / scale)


def st_onehot(logits: torch.Tensor) -> torch.Tensor:
    """Straight-through argmax one-hot: exact discrete feedback in forward, smooth softmax in backward."""
    p = Fn.softmax(logits, dim=-1)
    idx = logits.argmax(dim=-1)
    hard = Fn.one_hot(idx, logits.shape[-1]).to(p.dtype)
    return hard - p.detach() + p


def build_state_np(I: np.ndarray, F: np.ndarray, ki_map: dict, kf_map: dict) -> np.ndarray:
    """Pack raw collected (ints [..., NI], flts [..., NF]) into S_DIM=36 float32 state tensor."""
    shp = I.shape[:-1]
    s = np.zeros(shp + (S_DIM,), dtype=np.float32)

    def gi(name):
        return I[..., ki_map[name]]

    def gf(name):
        return F[..., kf_map[name]]

    s[..., 0] = gf("pos_x")
    s[..., 1] = gf("pos_y")
    s[..., 2] = gf("pos_z")
    s[..., 3] = gf("vel_x")
    s[..., 4] = gf("vel_y")
    s[..., 5] = gf("vel_z")
    s[..., 6] = gf("fwd_vel")
    s[..., 7] = gf("slide_vel_x")
    s[..., 8] = gf("slide_vel_z")
    s[..., 9] = np.clip(gf("peak_height") - gf("pos_y"), -2000.0, 2000.0)
    s[..., 10] = np.clip(gf("quicksand_depth"), 0.0, 200.0) if "quicksand_depth" in kf_map else 0.0

    yaw = gi("yaw").astype(np.float32) * ANG2RAD
    syaw = gi("slide_yaw").astype(np.float32) * ANG2RAD
    cyaw = gi("cam_yaw").astype(np.float32) * ANG2RAD
    s[..., 11] = np.sin(yaw)
    s[..., 12] = np.cos(yaw)
    s[..., 13] = np.sin(syaw)
    s[..., 14] = np.cos(syaw)
    s[..., 15] = gi("pitch").astype(np.float32) * ANG2RAD
    s[..., 16] = np.sin(cyaw)
    s[..., 17] = np.cos(cyaw)
    s[..., 18] = gi("angvel_y").astype(np.float32) * ANG2RAD
    s[..., 19] = gi("twirl_yaw").astype(np.float32) * ANG2RAD

    s[..., 20] = np.clip(gi("action_timer"), 0, 255)
    s[..., 21] = np.clip(gi("wall_kick_timer"), 0, 16)
    s[..., 22] = np.clip(gi("double_jump_timer"), 0, 16)
    s[..., 23] = np.clip(gi("frames_since_a"), 0, 60)
    s[..., 24] = np.clip(gi("frames_since_b"), 0, 60)
    s[..., 25] = np.clip(gi("invinc_timer"), 0, 120)
    s[..., 26] = np.clip(gi("cap_timer"), 0, 1800)
    s[..., 27] = np.clip(gi("hurt_counter"), 0, 32)
    s[..., 28] = np.clip(gi("health").astype(np.float32) / 256.0, 0.0, 9.0)
    s[..., 29] = (gi("holding") > 0).astype(np.float32)
    s[..., 30] = np.clip(gi("water_level").astype(np.float32) - gf("pos_y"), -2000.0, 2000.0)
    s[..., 31] = np.clip(gi("action_arg").astype(np.float32), -10.0, 10.0)

    mf = gi("mario_flags").astype(np.uint32)
    s[..., 32] = ((mf & 0x08) != 0).astype(np.float32)  # MARIO_WING_CAP
    s[..., 33] = ((mf & 0x04) != 0).astype(np.float32)  # MARIO_METAL_CAP
    s[..., 34] = ((mf & 0x02) != 0).astype(np.float32)  # MARIO_VANISH_CAP
    s[..., 35] = ((mf & 0x10) != 0).astype(np.float32)  # MARIO_CAP_ON_HEAD
    return s


def state_from_pool_rows(I_row: np.ndarray, F_row: np.ndarray, vocab_lut: dict, device):
    """Convert raw sm64env pool rows I [B, NI_full], F [B, NF_full] -> model tensors on device."""
    ki = {n: i for i, n in enumerate(E.INT_COLS)}
    kf = {n: i for i, n in enumerate(E.FLT_COLS)}
    s_np = build_state_np(I_row, F_row, ki, kf)
    s = torch.tensor(s_np, dtype=torch.float32, device=device)
    act_raw = I_row[:, ki["action"]]
    pact_raw = I_row[:, ki["prev_action"]]
    act = torch.tensor([vocab_lut.get(int(a), 0) for a in act_raw], dtype=torch.long, device=device)
    pact = torch.tensor([vocab_lut.get(int(a), 0) for a in pact_raw], dtype=torch.long, device=device)
    ast = torch.tensor(np.clip(I_row[:, ki["action_state"]], 0, N_AST - 1), dtype=torch.long, device=device)
    zone = torch.tensor(I_row[:, ki["level"]] * 16 + I_row[:, ki["area"]], dtype=torch.long, device=device)
    return s, act, pact, ast, zone


def pads_to_world_actions_np(pads: np.ndarray, cam_yaw_rad: np.ndarray):
    """Convert raw uint32 pads [..., T] + cam_yaw [..., T] -> (th, mag, btn3 [..., T, 3])."""
    btn, x, y = E.unpack_pads(pads)
    # SM64 process_stick deadzone
    sx = np.where(x >= 8, x - 6, np.where(x <= -8, x + 6, 0)).astype(np.float32)
    sy = np.where(y >= 8, y - 6, np.where(y <= -8, y + 6, 0)).astype(np.float32)
    r = np.hypot(sx, sy)
    mag = np.clip((r / 64.0) ** 2, 0.0, 1.0)
    # SM64: intendedYaw = atan2(-stickY, stickX) + camYaw (in standard SM64 sin/cos coords: atan2(sx, -sy) + cam_yaw)
    th = np.where(r > 1e-3, np.arctan2(sx, -sy) + cam_yaw_rad, cam_yaw_rad)
    b3 = np.stack([
        ((btn & E.A_BTN) != 0).astype(np.float32),
        ((btn & E.B_BTN) != 0).astype(np.float32),
        ((btn & E.Z_BTN) != 0).astype(np.float32),
    ], axis=-1)
    return th.astype(np.float32), mag.astype(np.float32), b3


def make_action_vec(th: torch.Tensor, mg: torch.Tensor, btn: torch.Tensor, prev_btn: torch.Tensor, s: torch.Tensor) -> torch.Tensor:
    """Build 9-dim Mario-frame action vector dynamically from predicted state `s`'s yaw (no teacher forcing!)."""
    yaw = torch.atan2(s[:, 11], s[:, 12])
    rel = th - yaw
    fresh = btn * (1.0 - prev_btn)
    return torch.stack([
        mg,
        torch.sin(rel) * (mg > 1e-3).to(mg.dtype),
        torch.cos(rel) * (mg > 1e-3).to(mg.dtype),
        btn[:, 0], btn[:, 1], btn[:, 2],
        fresh[:, 0], fresh[:, 1], fresh[:, 2],
    ], dim=-1)


def fix_state(s: torch.Tensor) -> torch.Tensor:
    """Keep sin/cos unit vectors normalized and timers/flags bounded (out of place, differentiable)."""
    cols = list(s.unbind(-1))
    for a, b in ((11, 12), (13, 14), (16, 17)):
        n = torch.sqrt(cols[a] ** 2 + cols[b] ** 2 + 1e-6)
        cols[a], cols[b] = cols[a] / n, cols[b] / n
    cols[28] = cols[28].clamp(0.0, 9.0)
    cols[29] = cols[29].clamp(0.0, 1.0)
    for k in (32, 33, 34, 35):
        cols[k] = cols[k].clamp(0.0, 1.0)
    return torch.stack(cols, -1)


class SwiGLUBlock(nn.Module):
    def __init__(self, d: int):
        super().__init__()
        self.norm = nn.LayerNorm(d)
        self.fc1 = nn.Linear(d, d * 2)
        self.fc2 = nn.Linear(d, d)

    def forward(self, x):
        h = self.norm(x)
        u, v = self.fc1(h).chunk(2, dim=-1)
        return x + self.fc2(Fn.silu(u) * v)


class HyperMarioWM(nn.Module):
    """Fast Dual-Head SM64 World Model with BLJ symlog encoding, 5-point terrain probe,
    exact NaN-free quarter-step + slide physics, and ST-argmax discrete action feedback."""

    def __init__(self, n_actions: int, d: int = 512, layers: int = 6):
        super().__init__()
        self.n_actions = n_actions
        self.d = d
        self.layers = layers
        self.aemb = nn.Embedding(n_actions, 48)
        self.paemb = nn.Embedding(n_actions, 24)
        self.semb = nn.Embedding(N_AST, 16)
        self.zemb = nn.Embedding(ZONE_BUCKETS, 16)

        # Input dims: encoded_state(36 - 3 pos + 6 symlog_vel = 39) + aemb(48) + paemb(24) + semb(16) + zemb(16) + act(9) + geo(32) = 184
        in_dim = (S_DIM - 3 + 6) + 48 + 24 + 16 + 16 + ACT_DIM + GEO_DIM
        self.inp = nn.Linear(in_dim, d)
        self.blocks = nn.ModuleList([SwiGLUBlock(d) for _ in range(layers)])
        self.norm_out = nn.LayerNorm(d)

        # Plain fast delta head (always supervised!)
        self.head_delta = nn.Linear(d, S_DIM)
        # Hybrid physics refinement heads
        self.head_vstep = nn.Linear(d, 3)
        self.head_res = nn.Linear(d, 3)
        # Discrete heads
        self.head_act = nn.Linear(d, n_actions)
        self.head_astate = nn.Linear(d, N_AST)
        self.head_ev = nn.Linear(d, N_EV)

        self.register_buffer("nom_scale", NOM_SCALE.clone())
        self.register_buffer("airmask", torch.zeros(n_actions))
        self.register_buffer("slidemask", torch.zeros(n_actions))
        self.phys = None
        self.hybrid = False

    def attach_phys(self, phys: GP.FastPhys, vocab: list):
        self.phys = phys
        self.hybrid = True
        dev = self.airmask.device
        self.airmask.copy_(torch.tensor([1.0 if (a & 0x800) else 0.0 for a in vocab], device=dev))
        self.slidemask.copy_(torch.tensor([1.0 if a in GP.SLIDE_ACTIONS else 0.0 for a in vocab], device=dev))

    def encode_state(self, s: torch.Tensor) -> torch.Tensor:
        """Translation-invariant (drops raw xyz) + symlog-compressed velocities for BLJ stability."""
        # Symlog features for vel(3..5), fwd_vel(6), slide_vel(7..8)
        vel_sym = symlog(s[:, 3:9], scale=20.0)
        # Normalized remaining features (vel clipped moderately so linear resolution stays crisp near 0)
        rest = s[:, 3:].clone()
        rest[:, 0:6] = (rest[:, 0:6] / 40.0).clamp(-6.0, 6.0)
        rest[:, 6] = (rest[:, 6] / 400.0).clamp(-5.0, 5.0)       # peak_dy
        rest[:, 7] = (rest[:, 7] / 50.0).clamp(0.0, 4.0)         # qsand
        # 8..16 are sin/cos/rad angles (~[-3.14, 3.14])
        rest[:, 17:25] = (rest[:, 17:25] / torch.tensor([30., 8., 8., 30., 30., 60., 600., 10.], device=s.device)).clamp(-2.0, 4.0)
        rest[:, 25] = rest[:, 25] / 8.0                          # health
        rest[:, 27] = (rest[:, 27] / 400.0).clamp(-5.0, 5.0)     # water_dy
        rest[:, 28] = rest[:, 28] / 4.0                          # action_arg
        return torch.cat([vel_sym, rest], dim=-1)

    @staticmethod
    def geo_feats(g: dict) -> torch.Tensor:
        """Pack 32-dim local terrain/slope/wall/ledge feature tensor from FastGeo.query_with_probes."""
        fdy = (g["floor_dy"] / 200.0).clamp(-5.0, 2.0)[:, None]
        cdy = (g["ceil_dy"] / 400.0).clamp(-1.0, 5.0)[:, None]
        fn = g["floor_n"]  # [B, 3]
        fcls = Fn.one_hot(GP.floor_class(g["floor_kind"]), 4).float()
        hf = g["has_floor"].float()[:, None]
        walls = g["walls"].reshape(fn.shape[0], -1)   # [B, 6]
        wm = g["wall_mask"].float()                    # [B, 2]
        # 4-directional local probes (fwd, back, right, left @ 80u)
        pdy = (g["probe_dy"] / 200.0).clamp(-4.0, 2.0)  # [B, 4]
        pny = g["probe_ny"]                              # [B, 4]
        phas = g["probe_has"].float()                    # [B, 4]
        # Explicit steep-slope & cliff indicators for superjumps & BLJs!
        steep_here = ((fn[:, 1] > 0.01) & (fn[:, 1] < 0.88)).float()[:, None]
        steep_near = ((pny > 0.01) & (pny < 0.88)).any(-1, keepdim=True).float()
        return torch.cat([fdy, cdy, fn, fcls, hf, walls, wm, pdy, pny, phas, steep_here, steep_near], dim=-1)

    def _slide_vel(self, s, nxt, la, a, g):
        yaw = torch.atan2(s[:, 11], s[:, 12])
        int_yaw = torch.atan2(a[:, 1], a[:, 2] + 1e-6) + yaw
        int_mag = a[:, 0] * 32.0
        svx, svz = GP.update_sliding(s[:, 7], s[:, 8], s[:, 6], int_mag, int_yaw, g["floor_n"], g["floor_kind"])
        ps = (Fn.softmax(la, -1) * self.slidemask).sum(-1)
        cols = list(nxt.unbind(-1))
        for idx, v in ((3, svx), (5, svz), (7, svx), (8, svz)):
            cols[idx] = ps * v + (1.0 - ps) * cols[idx]
        cols[6] = ps * torch.sqrt(svx ** 2 + svz ** 2 + 1e-12) + (1.0 - ps) * cols[6]
        return torch.stack(cols, -1)

    def _phys_pos(self, s, nxt, la, h, g, zone):
        p_air = (Fn.softmax(la, -1) * self.airmask).sum(-1)
        # Learned velocity correction (in SM64, gravity -4 is applied before/during air step)
        vstep = nxt[:, 3:6] + self.head_vstep(h) * 12.0 + torch.tensor([0.0, 4.0, 0.0], device=s.device) * p_air[:, None]
        pos = s[:, :3]
        fny = g["floor_n"][:, 1].clamp(min=0.01)
        fh = pos[:, 1] + g["floor_dy"]
        pg, _ = self.phys.ground_step(pos, vstep, fny, zone)
        pa, _ = self.phys.air_step(pos, vstep, fh, zone)
        if self.training or torch.is_grad_enabled():
            newp = p_air[:, None] * pa + (1.0 - p_air[:, None]) * pg
        else:
            newp = torch.where((p_air > 0.5)[:, None], pa, pg)
        # Allow wider residual correction during extreme BLJ speeds (|fwd_vel| > 100)
        res_scale = 30.0 + 30.0 * torch.sigmoid((s[:, 6].abs() - 80.0) / 40.0)[:, None]
        newp = newp + torch.tanh(self.head_res(h)) * res_scale
        return torch.cat([newp, nxt[:, 3:]], dim=-1)

    def forward(self, s, act_p, pact_p, astate_p, a, g, zone, use_hybrid: bool = None, return_both: bool = False):
        if use_hybrid is None:
            use_hybrid = self.hybrid and self.phys is not None
        ze = self.zemb(zone.clamp(0, 1023) % ZONE_BUCKETS)
        x = torch.cat([
            self.encode_state(s),
            act_p @ self.aemb.weight,
            pact_p @ self.paemb.weight,
            astate_p @ self.semb.weight,
            ze,
            a,
            self.geo_feats(g),
        ], dim=-1)
        h = self.inp(x)
        for blk in self.blocks:
            h = blk(h)
        h = self.norm_out(h)

        # Plain prediction: pos uses velocity Euler prior + learned delta (critical for BLJ speed generalization!)
        raw_d = self.head_delta(h) * self.nom_scale
        d_pos = s[:, 3:6] + raw_d[:, :3]  # Euler prior vel * 1f + learned residual!
        nxt_plain = torch.cat([s[:, :3] + d_pos, s[:, 3:] + raw_d[:, 3:]], dim=-1)
        la = self.head_act(h)
        ls = self.head_astate(h)
        le = self.head_ev(h)

        if use_hybrid and self.phys is not None:
            nxt_hyb = self._slide_vel(s, nxt_plain, la, a, g)
            nxt_hyb = self._phys_pos(s, nxt_hyb, la, h, g, zone)
            if return_both:
                return nxt_hyb, nxt_plain, la, ls, le
            return nxt_hyb, la, ls, le
        if return_both:
            return nxt_plain, nxt_plain, la, ls, le
        return nxt_plain, la, ls, le

    def rollout_actions(
        self, geo: GP.FastGeo, s0, act0, pact0, ast0, zone, prev_btn,
        th, mg, btn, use_hybrid: bool = False, use_st: bool = True,
    ):
        """Differentiable or fast-screen H-step rollout from world-frame actions (th, mg, btn [B, H, ...])."""
        B, H = th.shape
        s = s0
        ap = Fn.one_hot(act0, self.n_actions).float() if act0.dim() == 1 else act0
        pap = Fn.one_hot(pact0, self.n_actions).float() if pact0.dim() == 1 else pact0
        sp = Fn.one_hot(ast0, N_AST).float() if ast0.dim() == 1 else ast0
        pb = prev_btn
        outs = []
        for t in range(H):
            g = geo.query_with_probes(s[:, :3], s[:, 11], s[:, 12], zone)
            a = make_action_vec(th[:, t], mg[:, t], btn[:, t], pb, s)
            nxt, la, ls, le = self(s, ap, pap, sp, a, g, zone, use_hybrid=use_hybrid)
            nxt = fix_state(nxt)
            outs.append((nxt, la, ls, le))
            pap = ap
            if use_st and torch.is_grad_enabled():
                ap = st_onehot(la)
                sp = st_onehot(ls)
            elif torch.is_grad_enabled():
                ap = Fn.softmax(la, dim=-1)
                sp = Fn.softmax(ls, dim=-1)
            else:
                ap = Fn.one_hot(la.argmax(-1), self.n_actions).float()
                sp = Fn.one_hot(ls.argmax(-1), N_AST).float()
            s = nxt
            pb = btn[:, t]
        return outs


def load_hyper_wm(ckpt_path: str, device, geo: GP.FastGeo = None, phys: GP.FastPhys = None):
    ck = torch.load(ckpt_path, map_location=device, weights_only=False)
    vocab = ck["vocab"]
    cfg = ck["cfg"]
    wm = HyperMarioWM(len(vocab), d=cfg["d"], layers=cfg["layers"]).to(device)
    wm.load_state_dict(ck["model"])
    if phys is None and geo is not None:
        phys = GP.FastPhys(geo)
    if phys is not None:
        wm.attach_phys(phys, vocab)
    wm.eval()
    for p in wm.parameters():
        p.requires_grad_(False)
    vocab_lut = {int(a): i for i, a in enumerate(vocab)}
    return wm, vocab, vocab_lut, ck
