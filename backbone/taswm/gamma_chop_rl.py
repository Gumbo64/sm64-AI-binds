"""Online Exponential-Gamma Regret Prefix-Chop Policy Optimizer (`gamma_chop_rl.py` -> `BackboneV16-GammaChop`).

Directly trains the backbone's OWN 16f CVAE + 1f precision policy heads (NO separate RL head!) using
the EXACT `objective-rrt-v2/search/src/ga.rs::regret_best` exponential-gamma prefix-chop fitness:
  - Rolls out K=24 parallel 192f candidates in real SM64 (`sm64env.Pool`) across 12 strictly training-movie
    tasks (`full-120star-2026-U.m64`, ZERO leakage from held-out `full-70star-U.m64`!).
  - Evaluates EVERY arm with multi-gamma (`0.98, 0.99, 0.995`) discounted ETA decrease + 24f regret lookahead:
      F_g(t) = sum_{i<=t} g^i * (eta_{i-1} - eta_i) - max_{j in (t, t+24]} g^j * max(0, eta_j - eta_t)
      t*_g   = argmax_t F_g(t)
  - CHOPS every top-advantage arm strictly at `t*_g` (throwing away cautious wall-hugging / overshooting /
    falling tails after `t*_g`!), rewarding fast high-momentum bursts (`|fwd_vel| >= 28 u/f`, long jumps,
    dives, triple jumps, wall kicks) meant to be chopped and re-branched!
  - Updates the backbone via Advantage-Weighted Maximum Likelihood (AWR) on the chopped prefixes +
    strict KL anchoring to the frozen reference backbone + interleaved clean WR supervision so ZERO forgetting!
"""
import argparse
import copy
import math
import os
import sys
import time
import numpy as np
import torch
import torch.nn.functional as Fn

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)

from sm64bb.schema import Schema
import backbone_v8 as BV8
import env as E
import mlf
from evo_live_server import _eval_gamma_chop, GA_GAMMAS
from rl_multicourse_v9 import mine_10_train_tasks
from warpweave import CI_ACTION, CI_CAM, CI_CTRL, CI_LEVEL, CI_PMODE, CI_SAVE, CI_STARS, CF_FWD, CF_PX, CF_PY, CF_PZ

ANG2RAD = 2.0 * math.pi / 65536.0
ACT_GROUND_POUND = 0x008008A9
ACT_PUSHING_WALL = 0x04000471
ACT_LEDGE_GRAB   = 0x0800034B
ACT_LONG_JUMP    = 0x03000888
ACT_DIVE         = 0x0188088A
ACT_TRIPLE_JUMP  = 0x01000882
ACT_WALL_KICK    = 0x03000886


def _encode_chunk_targets(pads_16: np.ndarray, cam_rad_16: np.ndarray, yaw_0: float):
    """Convert 16 packed N64 pads into world-frame `(th, mag, btn3)` targets for 16f CVAE / 1f prec AWR."""
    btn, sx, sy = E.unpack_pads(pads_16)
    xp = np.where(sx >= 8, sx - 6.0, np.where(sx <= -8, sx + 6.0, 0.0)).astype(np.float32)
    yp = np.where(sy >= 8, sy - 6.0, np.where(sy <= -8, sy + 6.0, 0.0)).astype(np.float32)
    r = np.hypot(xp, yp)
    mag = np.clip((r / 64.0) ** 2, 0.0, 1.0)
    th_w = cam_rad_16 + np.arctan2(xp, -yp)
    rel = (th_w - yaw_0) % (2.0 * math.pi)
    dir_cls = np.floor(rel / (2.0 * math.pi) * BV8.N_DIR + 0.5).astype(np.int64) % BV8.N_DIR
    mag_cls = np.digitize(mag, [0.12, 0.52, 0.86]).astype(np.int64)
    mag_cls = np.clip(mag_cls, 0, BV8.N_MAG - 1)
    btn_cls = (
        ((btn & E.A_BTN) != 0).astype(np.int64) * 1
        + ((btn & E.B_BTN) != 0).astype(np.int64) * 2
        + ((btn & E.Z_BTN) != 0).astype(np.int64) * 4
    )
    return btn_cls, dir_cls, mag_cls, mag


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--init", default=os.path.join(E.CKPT_DIR, "backbone_v13_wholegeo.pt"))
    ap.add_argument("--out", default=os.path.join(E.CKPT_DIR, "backbone_v16_gammachop.pt"))
    ap.add_argument("--rounds", type=int, default=14)
    ap.add_argument("--K", type=int, default=24)
    ap.add_argument("--H", type=int, default=192)
    ap.add_argument("--lr", type=float, default=5.0e-5)
    ap.add_argument("--kl-coef", type=float, default=0.10)
    ap.add_argument("--wr-mix", type=float, default=0.35, help="Clean WR anchor weight to prevent forgetting")
    ap.add_argument("--waves", type=int, default=2, help="Chained chop-and-branch waves per task (1=root only, 2=root + re-branch from t*!)")
    ap.add_argument("--speed-bonus", type=float, default=0.0, help="Optional extra speed bonus (0.0 = PURE ga.rs exponential-gamma!)")
    ap.add_argument("--wall-pen", type=float, default=2.5, help="Mild anti-wall-hug penalty inside chopped prefix")
    args = ap.parse_args()

    dev = torch.device("cuda")
    torch.backends.cuda.matmul.allow_tf32 = True
    sch = Schema()
    G, Fc = sch.gi, sch.gf

    model, _, ck_init = BV8.load_backbone_v8(args.init, dev)
    ref_model = copy.deepcopy(model).eval()
    for p in ref_model.parameters():
        p.requires_grad_(False)

    # Freeze encoder, world-model, and CVAE posterior `q_head`/`enc_*`;
    # Directly adapt the EXACT test-time CVAE PRIOR (`cvae_ctx`, `p_head`) + DECODER (`z_proj`, `dec_*`, `time_*`, `out_*`)
    # + 1f precision + subgoal + goal fusion heads!
    for p in model.parameters():
        p.requires_grad_(False)
    policy_prefixes = ("cvae_", "p_head", "z_proj", "dec_", "time_", "out_", "prec", "p1f_", "sub_", "g_fuse", "g_far_", "g_wp_")
    trainable = []
    for n, p in model.named_parameters():
        if any(n.startswith(pref) for pref in policy_prefixes):
            p.requires_grad_(True)
            trainable.append(p)
    print(f"[GammaChopRL-PriorSelfDistill] Init={os.path.basename(args.init)} | Trainable policy params={sum(p.numel() for p in trainable)/1e6:.2f}M / {sum(p.numel() for p in model.parameters())/1e6:.2f}M", flush=True)

    opt = torch.optim.AdamW(trainable, lr=args.lr, weight_decay=1e-4)

    # Load clean WR anchor corpus (`tas120`, `tas_2012`, `tas_rikku`) + held-out `held_70star` for honest validation!
    data_root = os.path.join(BACKBONE_DIR, "data")
    wr_corpus = BV8.V8Corpus([
        (os.path.join(data_root, "tas120"), 0.34),
        (os.path.join(data_root, "v8/tas_2012"), 0.33),
        (os.path.join(data_root, "v8/tas_rikku"), 0.33),
    ], sch, include_hist=model.use_temporal)
    va_corpus = BV8.V8Corpus([(os.path.join(data_root, "v8/held_70star"), 1.0)], sch, include_hist=model.use_temporal)
    rng_np = np.random.default_rng(777)

    pool = E.make_pool(args.K + 4, threads=14)
    tasks, _ = mine_10_train_tasks(pool, ref_model, dev)

    K = args.K
    H = (args.H // 16) * 16
    n_chunks = H // 16
    slots = list(range(K))
    zero_wp = torch.zeros(K, 24, dtype=torch.float32, device=dev)
    zero_zg = torch.zeros(K, model.d, dtype=torch.float32, device=dev)
    no_star = torch.full((K,), BV8.NO_STAR_ID, dtype=torch.long, device=dev)

    t0 = time.time()
    best_metric = -1e9
    with mlf.start_run("taswm-gamma-chop-rl", f"gammachop_{os.path.basename(args.init).replace('.pt','')}", vars(args)):
        for rd in range(args.rounds):
            rd_gfit, rd_spd, rd_slow, rd_fast32, rd_chop_len, rd_closed = [], [], [], [], [], []
            awr_loss_sum = 0.0
            n_updates = 0

            for ti, tk in enumerate(tasks):
                gxyz = tk["goal_xyz"]
                goal_t = torch.tensor(gxyz, dtype=torch.float32, device=dev)[None, :].expand(K, -1)
                lv0 = tk["lv0"]
                # Wave 0 starts from task root; Wave 1+ branches K arms directly from Wave 0's TOP-4 chopped `t*` savestates!
                wave_hs = [tk["h0"]] * K
                wave_I0 = np.repeat(tk["I0"][None, :], K, 0)
                wave_F0 = np.repeat(tk["F0"][None, :], K, 0)
                wave_d0 = np.full(K, tk["init_dist"], dtype=np.float64)
                tmp_handles = []

                for wv in range(args.waves):
                    model.eval()
                    pool.load(slots, wave_hs)

                    hbuf = BV8.HistoryRingBuffer(K, len(tk["I0"]), len(tk["F0"])) if model.use_temporal else None
                    if hbuf is not None:
                        hbuf.push_step(wave_I0, wave_F0, np.zeros(K, np.int64))

                    # Record exact chunk-start states + actions so AWR trains directly on chopped prefixes!
                    chunk_states = []
                    Is_all = np.zeros((K, H, len(tk["I0"])), dtype=tk["I0"].dtype)
                    Fs_all = np.zeros((K, H, len(tk["F0"])), dtype=tk["F0"].dtype)
                    pads_all = np.zeros((K, H), dtype=np.uint32)

                    # Coherent flicker-free latent diversity ladder (`k=0` is exact MAP prior mean `z_scale=0.0`!)
                    z_scales_roll = torch.linspace(0.0, 1.45, K, device=dev)[:, None]
                    for ci in range(n_chunks):
                        s_np = pool.read(slots)
                        if hbuf is not None:
                            s_np = hbuf.attach(s_np)
                        s_keys = [k for k in BV8.STATE_KEYS + BV8.TEMP_STATE_KEYS if k in s_np]
                        s_t = {k: torch.from_numpy(np.ascontiguousarray(s_np[k])).to(dev, non_blocking=True) for k in s_keys}
                        pos_a = torch.stack([s_t["gf"][:, Fc["pos_x"]], s_t["gf"][:, Fc["pos_y"]], s_t["gf"][:, Fc["pos_z"]]], -1)
                        yaw_a = s_t["gi"][:, G["yaw"]]
                        pp = s_t["pad_prev"]
                        pbtn = torch.stack([((pp >> 16) & E.A_BTN != 0).float(), ((pp >> 16) & E.B_BTN != 0).float(), ((pp >> 16) & E.Z_BTN != 0).float()], -1)
                        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
                            za, ha, _ = model.encode_state(s_t)
                            dist_now = (goal_t - pos_a).norm(dim=-1)
                            m_id = torch.where(dist_now > 1200.0, 2, 1)
                            far_f = BV8.mario_goal_vec(pos_a, yaw_a, goal_t)
                            g_ctx = model.build_goal_ctx(m_id, zero_wp, far_f, zero_zg, no_star,
                                                         torch.zeros(K, device=dev), torch.ones(K, device=dev), torch.zeros(K, device=dev))
                            # Coherent flicker-free decoding from CVAE prior `p(z|ctx)` — SAVE exact `z_act` for prior AWR!
                            ctx_r = model.cvae_ctx(torch.cat([za, ha[:, 1], g_ctx, pbtn], -1))
                            pm_r, plv_r = model.p_head(ctx_r).chunk(2, -1)
                            pstd_r = torch.exp(0.5 * plv_r.clamp(-6.0, 2.0))
                            z_act_r = pm_r + pstd_r * z_scales_roll * torch.randn_like(pm_r)
                            lb_r, ld_r, lm_r, dr_r = model.decode_chunk(ctx_r, z_act_r)
                            b_cls_r = lb_r.argmax(-1)
                            d_bin_r = ld_r.argmax(-1)
                            m_bin_r = lm_r.argmax(-1)
                            th_t = (yaw_a.float() * ANG2RAD)[:, None] + d_bin_r.float() * (2.0 * math.pi / BV8.N_DIR) + dr_r
                            mg_t = BV8.MAG_VALS.to(dev)[m_bin_r]
                            btn_t = torch.stack([((b_cls_r & 1) != 0).float(), ((b_cls_r & 2) != 0).float(), ((b_cls_r & 4) != 0).float()], dim=-1)
                        chunk_states.append(dict(
                            za=za.detach(), h1=ha[:, 1].detach(), m_id=m_id.detach(), far_f=far_f.detach(),
                            pbtn=pbtn.detach(), z_act=z_act_r.detach(),
                            b_cls=b_cls_r.detach(), d_bin=d_bin_r.detach(), m_bin=m_bin_r.detach(),
                            yaw_rad=(yaw_a.float().cpu().numpy() * ANG2RAD),
                        ))
                        th_np, mg_np, btn_np = th_t.float().cpu().numpy(), mg_t.float().cpu().numpy(), btn_t.float().cpu().numpy()
                        btn_bits = (
                            (btn_np[:, :, 0] > 0.5).astype(np.uint32) * E.A_BTN
                            + (btn_np[:, :, 1] > 0.5).astype(np.uint32) * E.B_BTN
                            + (btn_np[:, :, 2] > 0.5).astype(np.uint32) * E.Z_BTN
                        )
                        I_cur = s_np["gi"]
                        t_b = ci * 16
                        for s0, s1 in ((0, 8), (8, 16)):
                            cam_rad = I_cur[:, CI_CAM].astype(np.float32)[:, None] * ANG2RAD
                            pad_sub = E.world_to_pad(th_np[:, s0:s1], mg_np[:, s0:s1], btn_bits[:, s0:s1], cam_rad)
                            I_sub, F_sub, _ = pool.wm_rollout(slots, pad_sub)
                            pads_all[:, t_b + s0:t_b + s1] = pad_sub
                            Is_all[:, t_b + s0:t_b + s1] = I_sub
                            Fs_all[:, t_b + s0:t_b + s1] = F_sub
                            if hbuf is not None:
                                hbuf.push_chunk(I_sub, F_sub, pad_sub)
                            I_cur = I_sub[:, -1]

                    # Score EVERY arm with the EXACT old-GA multi-gamma (`0.98, 0.99, 0.995`) regret prefix-chop!
                    pos = np.stack([Fs_all[:, :, CF_PX], Fs_all[:, :, CF_PY], Fs_all[:, :, CF_PZ]], -1)
                    same_lv = (Is_all[:, :, CI_LEVEL] == lv0)
                    dists_kt = np.where(same_lv, np.linalg.norm(pos - gxyz[None, None, :], axis=-1), 1e9)
                    gfits, tstars = _eval_gamma_chop(dists_kt, same_lv, wave_d0, gammas=GA_GAMMAS, regret_n=24)

                    # PURE `ga.rs` exponential-gamma regret prefix-chop + mild anti-wall-hug shaping!
                    # (No flat horizontal-speed distortion -> preserves vertical climbs, triple jumps & wall kicks!)
                    comb_fit = np.zeros(K, dtype=np.float64)
                    chop_t = np.zeros(K, dtype=np.int32)
                    for k in range(K):
                        g_pick = 0 if gfits[0, k] >= 0.85 * gfits[1, k] else 1
                        ts = int(max(15, tstars[g_pick, k]))
                        chop_t[k] = ts
                        fv_pre = np.abs(Fs_all[k, :ts + 1, CF_FWD])
                        act_pre = Is_all[k, :ts + 1, CI_ACTION]
                        fast38_frac = float((fv_pre >= 38.0).mean())
                        fast32_frac = float((fv_pre >= 32.0).mean())
                        wall_hug_frac = float((
                            (fv_pre < 10.0) | (act_pre == ACT_GROUND_POUND)
                            | (act_pre == ACT_PUSHING_WALL) | (act_pre == ACT_LEDGE_GRAB)
                        ).mean())
                        ms_bonus = 0.0
                        if tk["kind"] == "star" and (Is_all[k, :, CI_STARS] > tk["stars0"]).any():
                            ms_bonus = 40.0
                        elif tk["kind"] == "switch" and ((Is_all[k, :, CI_SAVE] & tk["req_save_bit"]) != 0).any():
                            ms_bonus = 40.0
                        comb_fit[k] = (
                            0.70 * gfits[0, k] + 0.30 * gfits[1, k]
                            + args.speed_bonus * (0.7 * fast38_frac + 0.3 * fast32_frac)
                            - args.wall_pen * wall_hug_frac + ms_bonus
                        )

                    # Log rollout telemetry
                    top_idx = np.argsort(-comb_fit)[:6]
                    best_k = int(top_idx[0])
                    ts_b = int(chop_t[best_k])
                    rd_gfit.append(float(0.70 * gfits[0, best_k] + 0.30 * gfits[1, best_k]))
                    fv_b = np.abs(Fs_all[best_k, :ts_b + 1, CF_FWD])
                    rd_spd.append(float(fv_b.mean()))
                    rd_slow.append(float((fv_b < 12.0).mean()))
                    rd_fast32.append(float((fv_b >= 32.0).mean()))
                    rd_chop_len.append(float(ts_b + 1))
                    rd_closed.append(float(np.clip(100.0 * (1.0 - dists_kt[:, :H].min() / max(1.0, tk["init_dist"])), 0.0, 100.0)))

                    # Prepare next wave's chopped-prefix branch states from TOP-4 arms BEFORE freeing/updating!
                    if wv + 1 < args.waves and comb_fit[best_k] > 0.5:
                        br_ks = [int(k) for k in top_idx[:4] if comb_fit[k] > 0.2 and same_lv[k, chop_t[k]]]
                        if br_ks:
                            next_hs, next_I, next_F, next_d = [], [], [], []
                            for bk in br_ks:
                                tb = int(chop_t[bk])
                                pool.load([0], [wave_hs[bk]])
                                pool.wm_rollout([0], pads_all[bk:bk + 1, :tb + 1])
                                hb = pool.save([0])[0]
                                tmp_handles.append(hb)
                                next_hs.append(hb)
                                next_I.append(Is_all[bk, tb])
                                next_F.append(Fs_all[bk, tb])
                                next_d.append(float(dists_kt[bk, tb]))
                            wave_hs = [next_hs[k % len(next_hs)] for k in range(K)]
                            wave_I0 = np.stack([next_I[k % len(next_I)] for k in range(K)], 0)
                            wave_F0 = np.stack([next_F[k % len(next_F)] for k in range(K)], 0)
                            wave_d0 = np.array([next_d[k % len(next_d)] for k in range(K)], dtype=np.float64)

                    # Skip update if none of the K=24 arms made positive gamma-chop progress
                    if comb_fit[best_k] <= 1.0:
                        continue

                    # Build Advantage-Weighted Prior+Decoder Self-Distillation strictly over TOP-4 CHOPPED PREFIXES
                    # that STRICTLY BEAT the MAP baseline arm (`k=0`, `z_scale=0.0`) on pure `ga.rs` exponential-gamma!
                    map_baseline = float(comb_fit[0])
                    winners = [int(k) for k in top_idx[:4] if comb_fit[k] > max(1.0, map_baseline + 0.25)]
                    if not winners:
                        continue
                    adv = np.array([comb_fit[k] - map_baseline for k in winners], dtype=np.float64)
                    adv_std = float(comb_fit.std()) + 1e-4
                    weights = np.exp(np.clip(adv / (0.75 * adv_std), 0.0, 2.5))
                    weights = weights / (weights.mean() + 1e-6)

                    b_za, b_h1, b_mid, b_far, b_pbtn, b_zact, b_w = [], [], [], [], [], [], []
                    b_tb, b_td, b_tm = [], [], []
                    for wi, k in enumerate(winners):
                        n_c_keep = max(1, (int(chop_t[k]) + 1) // 16)
                        for ci in range(min(n_c_keep, n_chunks)):
                            cs = chunk_states[ci]
                            b_za.append(cs["za"][k]); b_h1.append(cs["h1"][k])
                            b_mid.append(cs["m_id"][k]); b_far.append(cs["far_f"][k]); b_pbtn.append(cs["pbtn"][k])
                            b_zact.append(cs["z_act"][k])
                            # Exact clean decoded tokens (ZERO re-quantization angle error!)
                            b_tb.append(cs["b_cls"][k]); b_td.append(cs["d_bin"][k]); b_tm.append(cs["m_bin"][k])
                            b_w.append(float(weights[wi]) * (0.985 ** (ci * 16)))

                    if len(b_za) < 4:
                        continue

                    model.train()
                    B_a = len(b_za)
                    za_t = torch.stack(b_za, 0)
                    h1_t = torch.stack(b_h1, 0)
                    mid_t = torch.stack(b_mid, 0)
                    far_t = torch.stack(b_far, 0)
                    pbtn_t = torch.stack(b_pbtn, 0)
                    zact_t = torch.stack(b_zact, 0)
                    w_t = torch.tensor(b_w, dtype=torch.float32, device=dev)
                    w_t = w_t / (w_t.mean() + 1e-6)
                    tb_t = torch.stack(b_tb, 0).long()  # [B_a, 16]
                    td_t = torch.stack(b_td, 0).long()
                    tm_t = torch.stack(b_tm, 0).long()

                    z_wp0 = torch.zeros(B_a, 24, dtype=torch.float32, device=dev)
                    z_zg0 = torch.zeros(B_a, model.d, dtype=torch.float32, device=dev)
                    ns0 = torch.full((B_a,), BV8.NO_STAR_ID, dtype=torch.long, device=dev)
                    z0 = torch.zeros(B_a, device=dev)
                    o1 = torch.ones(B_a, device=dev)

                    with torch.autocast("cuda", torch.bfloat16):
                        g_ctx = model.build_goal_ctx(mid_t, z_wp0, far_t, z_zg0, ns0, z0, o1, z0)
                        ctx_a = model.cvae_ctx(torch.cat([za_t, h1_t, g_ctx, pbtn_t], -1))
                        pm_a, plv_a = model.p_head(ctx_a).chunk(2, -1)
                        plv_a = plv_a.clamp(-6.0, 2.0)

                        # Reference prior & decoder & 1f logits (strict KL anchor -> ZERO speed or WR degradation!)
                        with torch.no_grad():
                            g_ref = ref_model.build_goal_ctx(mid_t, z_wp0, far_t, z_zg0, ns0, z0, o1, z0)
                            ctx_ref = ref_model.cvae_ctx(torch.cat([za_t, h1_t, g_ref, pbtn_t], -1))
                            pm_ref, plv_ref = ref_model.p_head(ctx_ref).chunk(2, -1)
                            plv_ref = plv_ref.clamp(-6.0, 2.0)
                            rlb16, rld16, rlm16, _ = ref_model.decode_chunk(ctx_ref, pm_ref)
                            rlb1, rld1, rlm1, _ = ref_model.forward_prec1f(za_t, h1_t, g_ref, pbtn_t)

                        # 1) Direct Prior AWR: pull `p(z | ctx)` directly onto the winning chopped-prefix latent `z_act`!
                        var_a = plv_a.float().exp().clamp_min(1e-4)
                        nll_prior = 0.5 * (plv_a.float() + (zact_t.float() - pm_a.float()).pow(2) / var_a).mean(-1)
                        loss_prior = (nll_prior * w_t).mean()
                        # Analytic KL(p_new || p_ref)
                        kl_prior = 0.5 * (
                            plv_ref.float() - plv_a.float()
                            + (var_a + (pm_a.float() - pm_ref.float()).pow(2)) / plv_ref.float().exp().clamp_min(1e-4)
                            - 1.0
                        ).mean()

                        # 2) Decoder AWR on `decode_chunk(ctx, pm_a)` (distills winning bursts straight into MAP mode!)
                        #    PLUS explicit KL anchor on 16f decoder logits to `ref_model`!
                        lb16, ld16, lm16, _ = model.decode_chunk(ctx_a, pm_a)
                        loss_16 = (
                            Fn.cross_entropy(lb16.reshape(-1, BV8.N_BTN), tb_t.reshape(-1), reduction="none").view(B_a, 16).mean(1)
                            + Fn.cross_entropy(ld16.reshape(-1, BV8.N_DIR), td_t.reshape(-1), reduction="none").view(B_a, 16).mean(1)
                            + 0.5 * Fn.cross_entropy(lm16.reshape(-1, BV8.N_MAG), tm_t.reshape(-1), reduction="none").view(B_a, 16).mean(1)
                        )
                        loss_16 = (loss_16 * w_t).mean()
                        kl_16 = (
                            Fn.kl_div(Fn.log_softmax(lb16.float().reshape(-1, BV8.N_BTN), -1), Fn.softmax(rlb16.float().reshape(-1, BV8.N_BTN), -1), reduction="batchmean")
                            + Fn.kl_div(Fn.log_softmax(ld16.float().reshape(-1, BV8.N_DIR), -1), Fn.softmax(rld16.float().reshape(-1, BV8.N_DIR), -1), reduction="batchmean")
                            + Fn.kl_div(Fn.log_softmax(lm16.float().reshape(-1, BV8.N_MAG), -1), Fn.softmax(rlm16.float().reshape(-1, BV8.N_MAG), -1), reduction="batchmean")
                        )

                        # 3) 1f precision head AWR on chunk frame 0 + KL anchor!
                        lb1, ld1, lm1, _ = model.forward_prec1f(za_t, h1_t, g_ctx, pbtn_t)
                        loss_1f = (
                            Fn.cross_entropy(lb1, tb_t[:, 0], reduction="none")
                            + Fn.cross_entropy(ld1, td_t[:, 0], reduction="none")
                            + 0.5 * Fn.cross_entropy(lm1, tm_t[:, 0], reduction="none")
                        )
                        loss_1f = (loss_1f * w_t).mean()
                        kl_1f = (
                            Fn.kl_div(Fn.log_softmax(lb1.float(), -1), Fn.softmax(rlb1.float(), -1), reduction="batchmean")
                            + Fn.kl_div(Fn.log_softmax(ld1.float(), -1), Fn.softmax(rld1.float(), -1), reduction="batchmean")
                            + Fn.kl_div(Fn.log_softmax(lm1.float(), -1), Fn.softmax(rlm1.float(), -1), reduction="batchmean")
                        )

                        loss_rl = (
                            0.6 * loss_prior + 0.5 * loss_16 + 0.4 * loss_1f
                            + args.kl_coef * (kl_prior + kl_16 + kl_1f)
                        )

                        # 3) Interleaved clean WR anchor step (35% weight) so ZERO forgetting on held-out!
                        if args.wr_mix > 0 and ((ti + wv) % 2 == 0):
                            bt_wr = BV8.to_dev(wr_corpus.sample_batch(32, rng_np), dev)
                            loss_wr, _, _ = BV8.compute_all_heads(model, sch, bt_wr, mask_rate=0.0, beta_kl=0.04, train=True)
                            loss_tot = loss_rl + args.wr_mix * loss_wr
                        else:
                            loss_tot = loss_rl

                    opt.zero_grad(set_to_none=True)
                    loss_tot.backward()
                    torch.nn.utils.clip_grad_norm_(trainable, 1.5)
                    opt.step()
                    awr_loss_sum += float(loss_rl.detach())
                    n_updates += 1

                if tmp_handles:
                    pool.free(tmp_handles)

            mg = float(np.mean(rd_gfit))
            ms = float(np.mean(rd_spd))
            mslow = float(np.mean(rd_slow))
            mfast = float(np.mean(rd_fast32))
            mchop = float(np.mean(rd_chop_len))
            mc = float(np.mean(rd_closed))
            print(
                f"  [rd {rd:2d}/{args.rounds} | {time.time()-t0:5.1f}s] bestGammaFit={mg:5.2f} | "
                f"mean|fv|={ms:4.1f} u/f | fast>=32={100*mfast:4.1f}% | slow<12={100*mslow:4.1f}% | avgChop={mchop:4.0f}f | "
                f"closed={mc:5.1f}% | awrLoss={awr_loss_sum/max(1,n_updates):.2f}",
                flush=True,
            )
            mlf.log_metrics(dict(
                best_gamma_fit=mg, mean_fwd_vel=ms, fast32_frac=mfast, slow_frac=mslow,
                avg_chop_frames=mchop, mean_closed_pct=mc,
            ), step=rd)

            if (rd + 1) % 3 == 0 or rd == args.rounds - 1:
                mv = BV8.eval_held_out(model, sch, va_corpus, dev, n_batches=6, B=48)
                print(
                    f"    [HELD-70star @ rd {rd}] dense32={100*mv['bo12_dir_dense32']:.1f}% FAR600={100*mv['bo12_dir_far600']:.1f}% "
                    f"p1f={100*mv['prec1f_btn']:.1f}%/edge={100*mv['prec1f_edge']:.1f}% iqe={mv['iqe_rel_err']:.2f}",
                    flush=True,
                )
                mlf.log_metrics({f"held_{k}": v for k, v in mv.items()}, step=rd)
                # Save best checkpoint balancing PURE ga.rs gamma fitness + task closure + held-out integrity!
                score = mg + 0.15 * mc + 30.0 * mv["bo12_dir_far600"]
                if score > best_metric:
                    best_metric = score
                    torch.save(dict(cfg=ck_init["cfg"], model=model.state_dict(), metrics=mv, step=rd + 1), args.out)

        print(f"[GammaChopRL DONE in {time.time()-t0:.1f}s] Saved -> {args.out}", flush=True)


if __name__ == "__main__":
    main()
