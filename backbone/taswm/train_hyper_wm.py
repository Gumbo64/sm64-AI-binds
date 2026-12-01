"""Train & benchmark HyperMarioWM (dual-head fast-plain + exact-hybrid world model).

Features:
- Memory-disciplined dataset loader (<3.5 GB CPU RAM) combining tech_train + tas_train + tree train.
- Dynamic Mario-yaw action rotation during k-step autoregressive rollout (zero teacher forcing!).
- Straight-through argmax (ST-onehot) discrete action/action_state feedback.
- Joint dual-head supervision: BOTH plain head (for ultra-fast screening) AND exact hybrid head
  (for precision BPTT & planning) are trained and evaluated!
- Tech-weighted sampling (BLJ, steep slopes, wall kicks, advanced actions) + symlog velocity loss.
"""
import argparse
import glob
import json
import os
import time
import numpy as np
import torch
import torch.nn.functional as Fn

import env as E
import geo_phys as GP
import hyper_wm as HWM
import mlf


class RolloutDataset:
    """Compact CPU-resident dataset of rollouts with tech tags and real pad_prev."""

    def __init__(self, dirs_and_caps: list, vocab: list = None):
        ki_map = {n: i for i, n in enumerate(KEEP_I)}
        kf_map = {n: i for i, n in enumerate(KEEP_F)}
        S_list, act_list, pact_list, ast_list, zone_list = [], [], [], [], []
        th_list, mg_list, btn_list, pbtn_list, ev_list, tech_list, src_list = [], [], [], [], [], [], []

        raw_acts = []
        loaded_shards = []
        for d, max_rows in dirs_and_caps:
            files = sorted(glob.glob(os.path.join(d, "*.npz")))
            n_got = 0
            for fp in files:
                if max_rows is not None and n_got >= max_rows:
                    break
                z = np.load(fp)
                I = z["ints"]
                F = z["flts"]
                pads = z["pads"]
                ev = z["ev"]
                src = z["src"]
                pprev = z["pad_prev"] if "pad_prev" in z else np.zeros(len(I), dtype=np.uint32)
                tech = z["tech"] if "tech" in z else np.zeros(len(I), dtype=np.uint8)
                # Cap T to common length 48 so all datasets stack cleanly
                T_use = min(48, pads.shape[1])
                take = len(I) if max_rows is None else min(len(I), max_rows - n_got)
                I = I[:take, :T_use + 1]
                F = F[:take, :T_use + 1]
                pads = pads[:take, :T_use]
                ev = ev[:take, :T_use]
                src = src[:take]
                pprev = pprev[:take]
                tech = tech[:take]
                loaded_shards.append((I, F, pads, pprev, ev, src, tech))
                if vocab is None:
                    raw_acts.append(I[:, :, ki_map["action"]].ravel())
                n_got += take

        if vocab is None:
            all_a = np.concatenate(raw_acts)
            vals, cnts = np.unique(all_a, return_counts=True)
            order = np.argsort(-cnts)
            # Reserve 0 for UNK, keep top 160 actions
            vocab = [0] + [int(v) for v in vals[order[:160]] if int(v) != 0]
        self.vocab = vocab
        self.vocab_lut = {int(a): i for i, a in enumerate(vocab)}

        for I, F, pads, pprev, ev, src, tech in loaded_shards:
            s = HWM.build_state_np(I, F, ki_map, kf_map)  # [R, T+1, 36]
            cam = I[:, :-1, ki_map["cam_yaw"]].astype(np.float32) * HWM.ANG2RAD
            th, mg, btn = HWM.pads_to_world_actions_np(pads, cam)
            pb_bits = (pprev >> 16) & 0xFFFF
            pbtn = np.stack([
                ((pb_bits & E.A_BTN) != 0).astype(np.float32),
                ((pb_bits & E.B_BTN) != 0).astype(np.float32),
                ((pb_bits & E.Z_BTN) != 0).astype(np.float32),
            ], axis=-1)

            # Map actions via fast vectorized lookup
            a_raw = I[:, :, ki_map["action"]]
            pa_raw = I[:, :, ki_map["prev_action"]]
            act_idx = np.zeros_like(a_raw, dtype=np.int16)
            pact_idx = np.zeros_like(pa_raw, dtype=np.int16)
            for k_val, idx in self.vocab_lut.items():
                if idx == 0:
                    continue
                act_idx[a_raw == k_val] = idx
                pact_idx[pa_raw == k_val] = idx

            ast = np.clip(I[:, :, ki_map["action_state"]], 0, HWM.N_AST - 1).astype(np.uint8)
            zone = (I[:, :, ki_map["level"]] * 16 + I[:, :, ki_map["area"]]).astype(np.int16)

            # Auto-tag tech if shard didn't have tech labels
            if tech.max() == 0:
                fv = s[:, :, 6]
                fny = F[:, :, kf_map["floor_ny"]]
                hw = I[:, :, ki_map["has_wall"]]
                wk = I[:, :, ki_map["wall_kick_timer"]]
                t_auto = np.zeros(len(I), dtype=np.uint8)
                t_auto |= ((fv < -20.0).any(1) | (fv > 52.0).any(1)).astype(np.uint8) * 1
                t_auto |= (((fny > 0.01) & (fny < 0.88)).any(1)).astype(np.uint8) * 2
                t_auto |= ((wk > 0).any(1) | (hw > 0).any(1)).astype(np.uint8) * 4
                tech = t_auto

            S_list.append(s)
            act_list.append(act_idx)
            pact_list.append(pact_idx)
            ast_list.append(ast)
            zone_list.append(zone)
            th_list.append(th)
            mg_list.append(mg)
            btn_list.append(btn)
            pbtn_list.append(pbtn)
            ev_list.append(ev)
            tech_list.append(tech)
            src_list.append(src)

        self.S = np.concatenate(S_list, 0)
        self.act = np.concatenate(act_list, 0)
        self.pact = np.concatenate(pact_list, 0)
        self.ast = np.concatenate(ast_list, 0)
        self.zone = np.concatenate(zone_list, 0)
        self.th = np.concatenate(th_list, 0)
        self.mg = np.concatenate(mg_list, 0)
        self.btn = np.concatenate(btn_list, 0)
        self.pbtn = np.concatenate(pbtn_list, 0)
        self.ev = np.concatenate(ev_list, 0)
        self.tech = np.concatenate(tech_list, 0)
        self.src = np.concatenate(src_list, 0)
        self.N, self.T = self.th.shape
        # Precompute sampling weights (oversample BLJ/fast 4x, steep slope 2.5x, wall/tech 1.8x)
        w = np.ones(self.N, dtype=np.float64)
        w[(self.tech & 1) != 0] *= 4.0
        w[(self.tech & 2) != 0] *= 2.5
        w[(self.tech & 4) != 0] *= 1.8
        w[(self.tech & 8) != 0] *= 1.3
        # Filter out rollouts with NaN/inf or zone jumps
        valid = np.isfinite(self.S).all(axis=(1, 2)) & (self.zone[:, 0:1] == self.zone).all(axis=1)
        w[~valid] = 0.0
        self.probs = w / max(w.sum(), 1e-12)
        self.valid_idx = np.nonzero(valid)[0]

    def sample_batch(self, B: int, K: int, rng: np.random.Generator, dev, weighted: bool = True):
        if weighted:
            r = rng.choice(self.N, size=B, replace=True, p=self.probs)
        else:
            r = rng.choice(self.valid_idx, size=B, replace=True)
        t = rng.integers(0, self.T - K + 1, size=B)
        ar = np.arange(K + 1)[None, :]
        ar_k = np.arange(K)[None, :]
        S = torch.tensor(self.S[r[:, None], t[:, None] + ar], dtype=torch.float32, device=dev)
        act = torch.tensor(self.act[r[:, None], t[:, None] + ar], dtype=torch.long, device=dev)
        pact = torch.tensor(self.pact[r[:, None], t[:, None] + ar], dtype=torch.long, device=dev)
        ast = torch.tensor(self.ast[r[:, None], t[:, None] + ar], dtype=torch.long, device=dev)
        zone = torch.tensor(self.zone[r, t], dtype=torch.long, device=dev)
        th = torch.tensor(self.th[r[:, None], t[:, None] + ar_k], dtype=torch.float32, device=dev)
        mg = torch.tensor(self.mg[r[:, None], t[:, None] + ar_k], dtype=torch.float32, device=dev)
        btn = torch.tensor(self.btn[r[:, None], t[:, None] + ar_k], dtype=torch.float32, device=dev)
        # Real previous button: frame t-1 if t>0 else pad_prev!
        pbtn_np = np.where((t > 0)[:, None], self.btn[r, np.maximum(t - 1, 0)], self.pbtn[r])
        pbtn = torch.tensor(pbtn_np, dtype=torch.float32, device=dev)
        ev = torch.tensor(self.ev[r[:, None], t[:, None] + ar_k].astype(np.int64), dtype=torch.long, device=dev)
        return S, act, pact, ast, zone, th, mg, btn, pbtn, ev


KEEP_I = [
    "action", "prev_action", "action_state", "action_arg", "action_timer", "mario_flags",
    "health", "cap_timer", "invinc_timer", "hurt_counter", "wall_kick_timer", "double_jump_timer",
    "frames_since_a", "frames_since_b", "yaw", "pitch", "angvel_y", "twirl_yaw", "slide_yaw",
    "intended_yaw", "holding", "floor_type", "floor_is_obj", "has_wall", "water_level",
    "cam_yaw", "level", "area", "controllable", "collided_types", "global_timer", "play_mode",
]
KEEP_F = E.FLT_COLS[:22] + ["w0_y"]


def state_loss(pred: torch.Tensor, target: torch.Tensor, scale: torch.Tensor, w: torch.Tensor) -> torch.Tensor:
    """Balanced nominal-scale Huber loss + symlog velocity loss (handles BLJ speeds cleanly!)."""
    diff = (pred - target) / scale
    # Smooth L1 (Huber) with beta=2.0 so occasional teleports/clips don't destabilize gradients
    huber = Fn.smooth_l1_loss(diff, torch.zeros_like(diff), beta=2.0, reduction="none")
    base = (huber * w).mean()
    # Explicit symlog velocity supervision so -500..-5000 BLJ speed curves are sharp!
    sym_v = Fn.smooth_l1_loss(HWM.symlog(pred[:, 3:9], 20.0), HWM.symlog(target[:, 3:9], 20.0), beta=0.5)
    return base + 2.0 * sym_v


@torch.no_grad()
def evaluate(wm: HWM.HyperMarioWM, geo: GP.FastGeo, ds: RolloutDataset, dev, use_hybrid: bool, max_eval: int = 1024):
    """Evaluate open-loop multi-step rollout accuracy at k=1, 8, 16, 32 overall + BLJ/slope/wall slices."""
    wm.eval()
    idx = ds.valid_idx[:min(max_eval, len(ds.valid_idx))]
    K = min(32, ds.T)
    S = torch.tensor(ds.S[idx, :K + 1], dtype=torch.float32, device=dev)
    act = torch.tensor(ds.act[idx, :K + 1], dtype=torch.long, device=dev)
    pact = torch.tensor(ds.pact[idx, :K + 1], dtype=torch.long, device=dev)
    ast = torch.tensor(ds.ast[idx, :K + 1], dtype=torch.long, device=dev)
    zone = torch.tensor(ds.zone[idx, 0], dtype=torch.long, device=dev)
    th = torch.tensor(ds.th[idx, :K], dtype=torch.float32, device=dev)
    mg = torch.tensor(ds.mg[idx, :K], dtype=torch.float32, device=dev)
    btn = torch.tensor(ds.btn[idx, :K], dtype=torch.float32, device=dev)
    pbtn = torch.tensor(ds.pbtn[idx], dtype=torch.float32, device=dev)
    tech = ds.tech[idx]

    t0 = time.time()
    with torch.autocast("cuda", torch.bfloat16):
        outs = wm.rollout_actions(geo, S[:, 0], act[:, 0], pact[:, 0], ast[:, 0], zone, pbtn, th, mg, btn, use_hybrid=use_hybrid)
    torch.cuda.synchronize()
    dt = time.time() - t0
    sps = (len(idx) * K) / max(dt, 1e-6)

    preds = torch.stack([o[0].float() for o in outs], 1)     # [B, K, 36]
    pred_a = torch.stack([o[1].argmax(-1) for o in outs], 1)  # [B, K]
    pos_err = (preds[:, :, :3] - S[:, 1:, :3]).norm(dim=-1).cpu().numpy()  # [B, K]
    vel_err = (preds[:, :, 3:6] - S[:, 1:, 3:6]).norm(dim=-1).cpu().numpy()
    act_acc = (pred_a == act[:, 1:]).float().cpu().numpy()

    res = dict(steps_per_sec=round(sps), mode="hybrid" if use_hybrid else "plain")
    for k in (1, 8, 16, 32):
        if k <= K:
            e = pos_err[:, k - 1]
            res[f"k{k}_med"] = round(float(np.median(e)), 2)
            res[f"k{k}_p90"] = round(float(np.percentile(e, 90)), 2)
            res[f"k{k}_vel"] = round(float(np.median(vel_err[:, k - 1])), 2)
            res[f"k{k}_act"] = round(float(act_acc[:, k - 1].mean()), 3)
    # Tech subsets at k=16
    if K >= 16:
        for name, bit in (("blj_fast", 1), ("slope", 2), ("wall", 4)):
            m = (tech & bit) != 0
            if m.sum() >= 5:
                res[f"{name}_k16_med"] = round(float(np.median(pos_err[m, 15])), 2)
                res[f"{name}_n"] = int(m.sum())
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--d", type=int, default=512)
    ap.add_argument("--layers", type=int, default=6)
    ap.add_argument("--steps1", type=int, default=10000, help="Phase 1 plain+curriculum steps")
    ap.add_argument("--steps2", type=int, default=5000, help="Phase 2 dual-head hybrid+plain steps")
    ap.add_argument("--batch1", type=int, default=512)
    ap.add_argument("--batch2", type=int, default=256)
    ap.add_argument("--lr", type=float, default=1.2e-3)
    ap.add_argument("--out", default=os.path.join(E.CKPT_DIR, "hyper_wm.pt"))
    ap.add_argument("--save-every", type=int, default=2000, help="Periodic checkpoint interval (disconnect-safe for Colab/Drive)")
    ap.add_argument("--resume", action="store_true", help="Resume from existing --out checkpoint if present")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    torch.backends.cuda.matmul.allow_tf32 = True
    dev = torch.device("cuda")

    print("[train_hyper_wm] Loading geometry...", flush=True)
    zt = E.zone_tris()
    geo = GP.FastGeo(zt, dev, zones=set(zt))
    phys = GP.FastPhys(geo)

    print("[train_hyper_wm] Loading training datasets (memory-capped <3.5 GB)...", flush=True)
    train_dirs = [
        (os.path.join(E.DATA_DIR, "tech_train"), None),              # ~52k tech-rich rollouts (2.5M frames)
        (os.path.join(E.ARCHIVE_DATA, "tas_train"), 22000),          # ~1.05M TAS frames
        (os.path.join(E.ARCHIVE_DATA, "train"), 22000),              # ~1.05M tree/campaign frames
    ]
    train_dirs = [(d, cap) for d, cap in train_dirs if os.path.isdir(d) and glob.glob(os.path.join(d, "*.npz"))]
    ds_tr = RolloutDataset(train_dirs)
    print(
        f"  train: {ds_tr.N} rollouts ({ds_tr.N * ds_tr.T / 1e6:.2f}M frames), vocab={len(ds_tr.vocab)}, "
        f"blj={((ds_tr.tech & 1) != 0).sum()} slope={((ds_tr.tech & 2) != 0).sum()} wall={((ds_tr.tech & 4) != 0).sum()}",
        flush=True,
    )

    held_dirs = []
    for name, d in [
        ("tech_held", os.path.join(E.DATA_DIR, "tech_held")),
        ("tas_held", os.path.join(E.ARCHIVE_DATA, "tas_held")),
        ("tree_held", os.path.join(E.ARCHIVE_DATA, "held")),
    ]:
        if os.path.isdir(d) and glob.glob(os.path.join(d, "*.npz")):
            held_dirs.append((name, RolloutDataset([(d, 2000)], vocab=ds_tr.vocab)))
            print(f"  held[{name}]: {held_dirs[-1][1].N} rollouts", flush=True)

    wm = HWM.HyperMarioWM(len(ds_tr.vocab), d=args.d, layers=args.layers).to(dev)
    wm.attach_phys(phys, ds_tr.vocab)
    loss_w = HWM.LOSS_W.to(dev)
    nom_scale = HWM.NOM_SCALE.to(dev)
    ev_bits = (1 << torch.arange(HWM.N_EV, device=dev, dtype=torch.long))[None, :]

    n_params = sum(p.numel() for p in wm.parameters())
    print(f"[train_hyper_wm] HyperMarioWM params={n_params/1e6:.2f}M (d={args.d}, L={args.layers})", flush=True)

    start_phase, start_step = 1, 0
    if args.resume and os.path.exists(args.out):
        ck_prev = torch.load(args.out, map_location=dev, weights_only=False)
        wm.load_state_dict(ck_prev["model"])
        start_phase = int(ck_prev.get("phase", 1))
        start_step = int(ck_prev.get("step", 0))
        print(f"[train_hyper_wm] RESUMED {args.out} at phase={start_phase} step={start_step}", flush=True)

    def save_ckpt(phase_id: int, step_id: int, metrics_dict=None):
        ck = dict(
            model=wm.state_dict(),
            vocab=ds_tr.vocab,
            cfg=dict(d=args.d, layers=args.layers, n_actions=len(ds_tr.vocab)),
            phase=phase_id,
            step=step_id,
            metrics=metrics_dict or {},
            train_secs=round(time.time() - t0, 1),
        )
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        tmp_p = args.out + ".tmp"
        torch.save(ck, tmp_p)
        os.replace(tmp_p, args.out)

    rng = np.random.default_rng(args.seed)
    t0 = time.time()
    run_name = f"hyper_wm_d{args.d}_L{args.layers}"
    mlf_ctx = mlf.start_run("taswm-hyper-wm", run_name, dict(vars(args), n_params=n_params, train_rollouts=ds_tr.N, vocab=len(ds_tr.vocab)))
    mlf_ctx.__enter__()

    # Phase 1: Fast plain curriculum (K=1 -> 4 -> 8)
    opt = torch.optim.AdamW(wm.parameters(), lr=args.lr, weight_decay=1e-4, betas=(0.9, 0.95))
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.steps1, eta_min=1.5e-4)

    p1_start = (start_step + 1) if start_phase == 1 else (args.steps1 + 1)
    for _ in range(p1_start - 1):
        sched.step()
    for step in range(p1_start, args.steps1 + 1):
        wm.train()
        K = 1 if step <= args.steps1 * 0.25 else (4 if step <= args.steps1 * 0.60 else 8)
        S, act, pact, ast, zone, th, mg, btn, pbtn, ev = ds_tr.sample_batch(args.batch1, K, rng, dev)
        s = S[:, 0]
        ap = Fn.one_hot(act[:, 0], wm.n_actions).float()
        pap = Fn.one_hot(pact[:, 0], wm.n_actions).float()
        sp = Fn.one_hot(ast[:, 0], HWM.N_AST).float()
        pb = pbtn
        tot_loss = 0.0
        with torch.autocast("cuda", torch.bfloat16):
            for k in range(K):
                g = geo.query_with_probes(s[:, :3], s[:, 11], s[:, 12], zone)
                a = HWM.make_action_vec(th[:, k], mg[:, k], btn[:, k], pb, s)
                nxt, la, ls, le = wm(s, ap, pap, sp, a, g, zone, use_hybrid=False)
                nxt = HWM.fix_state(nxt)
                l_s = state_loss(nxt, S[:, k + 1], nom_scale, loss_w)
                l_a = Fn.cross_entropy(la, act[:, k + 1])
                l_ast = Fn.cross_entropy(ls, ast[:, k + 1])
                ev_t = ((ev[:, k:k + 1] & ev_bits) != 0).float()
                l_ev = Fn.binary_cross_entropy_with_logits(le, ev_t)
                tot_loss = tot_loss + l_s + 0.6 * l_a + 0.2 * l_ast + 0.15 * l_ev
                pap = ap
                ap = HWM.st_onehot(la)
                sp = HWM.st_onehot(ls)
                s = nxt
                pb = btn[:, k]
            tot_loss = tot_loss / K

        opt.zero_grad(set_to_none=True)
        tot_loss.backward()
        torch.nn.utils.clip_grad_norm_(wm.parameters(), 2.0)
        opt.step()
        sched.step()

        if step % 1000 == 0 or step == args.steps1:
            el = time.time() - t0
            ev_str = ""
            if held_dirs:
                r0 = evaluate(wm, geo, held_dirs[0][1], dev, use_hybrid=False, max_eval=512)
                ev_str = f" | held[{held_dirs[0][0]}] plain k1={r0['k1_med']} k8={r0['k8_med']} k16={r0['k16_med']} blj16={r0.get('blj_fast_k16_med','-')} slope16={r0.get('slope_k16_med','-')}"
                mlf.log_metrics({f"p1_{k}": v for k, v in r0.items() if isinstance(v, (int, float))}, step=step)
            mlf.log_metrics({"p1_loss": tot_loss.item(), "p1_lr": sched.get_last_lr()[0]}, step=step)
            print(f"[P1 step {step:5d}/{args.steps1}] K={K} loss={tot_loss.item():.4f} lr={sched.get_last_lr()[0]:.1e} {el:.0f}s{ev_str}", flush=True)
        if args.save_every > 0 and (step % args.save_every == 0 or step == args.steps1):
            save_ckpt(1, step)

    # Phase 2: Dual-head Hybrid + Plain joint training (K=4 -> 8 -> 12)
    opt2 = torch.optim.AdamW(wm.parameters(), lr=3.5e-4, weight_decay=1e-4, betas=(0.9, 0.95))
    sched2 = torch.optim.lr_scheduler.CosineAnnealingLR(opt2, T_max=args.steps2, eta_min=2e-5)

    p2_start = (start_step + 1) if start_phase == 2 else 1
    for _ in range(p2_start - 1):
        sched2.step()
    for step in range(p2_start, args.steps2 + 1):
        wm.train()
        K = 4 if step <= args.steps2 * 0.25 else (8 if step <= args.steps2 * 0.65 else 12)
        S, act, pact, ast, zone, th, mg, btn, pbtn, ev = ds_tr.sample_batch(args.batch2, K, rng, dev)
        s = S[:, 0]
        ap = Fn.one_hot(act[:, 0], wm.n_actions).float()
        pap = Fn.one_hot(pact[:, 0], wm.n_actions).float()
        sp = Fn.one_hot(ast[:, 0], HWM.N_AST).float()
        pb = pbtn
        tot_loss = 0.0
        with torch.autocast("cuda", torch.bfloat16):
            for k in range(K):
                g = geo.query_with_probes(s[:, :3], s[:, 11], s[:, 12], zone)
                a = HWM.make_action_vec(th[:, k], mg[:, k], btn[:, k], pb, s)
                nxt_h, nxt_p, la, ls, le = wm(s, ap, pap, sp, a, g, zone, use_hybrid=True, return_both=True)
                nxt_h = HWM.fix_state(nxt_h)
                nxt_p = HWM.fix_state(nxt_p)
                # Dual supervision: BOTH hybrid AND plain heads stay razor sharp!
                l_sh = state_loss(nxt_h, S[:, k + 1], nom_scale, loss_w)
                l_sp = state_loss(nxt_p, S[:, k + 1], nom_scale, loss_w)
                l_a = Fn.cross_entropy(la, act[:, k + 1])
                l_ast = Fn.cross_entropy(ls, ast[:, k + 1])
                ev_t = ((ev[:, k:k + 1] & ev_bits) != 0).float()
                l_ev = Fn.binary_cross_entropy_with_logits(le, ev_t)
                tot_loss = tot_loss + l_sh + 0.5 * l_sp + 0.6 * l_a + 0.2 * l_ast + 0.15 * l_ev
                pap = ap
                ap = HWM.st_onehot(la)
                sp = HWM.st_onehot(ls)
                # Mix feedback so both plain and hybrid trajectories remain stable
                s = nxt_h if (step % 3 != 0) else nxt_p
                pb = btn[:, k]
            tot_loss = tot_loss / K

        opt2.zero_grad(set_to_none=True)
        tot_loss.backward()
        torch.nn.utils.clip_grad_norm_(wm.parameters(), 2.0)
        opt2.step()
        sched2.step()

        if step % 1000 == 0 or step == args.steps2:
            el = time.time() - t0
            ev_str = ""
            if held_dirs:
                rp = evaluate(wm, geo, held_dirs[0][1], dev, use_hybrid=False, max_eval=512)
                rh = evaluate(wm, geo, held_dirs[0][1], dev, use_hybrid=True, max_eval=512)
                ev_str = (
                    f" | plain k1={rp['k1_med']} k8={rp['k8_med']} k16={rp['k16_med']} "
                    f"| hyb k1={rh['k1_med']} k8={rh['k8_med']} k16={rh['k16_med']}"
                )
                mlf.log_metrics({f"p2_plain_{k}": v for k, v in rp.items() if isinstance(v, (int, float))}, step=args.steps1 + step)
                mlf.log_metrics({f"p2_hyb_{k}": v for k, v in rh.items() if isinstance(v, (int, float))}, step=args.steps1 + step)
            mlf.log_metrics({"p2_loss": tot_loss.item(), "p2_lr": sched2.get_last_lr()[0]}, step=args.steps1 + step)
            print(f"[P2 step {step:5d}/{args.steps2}] K={K} loss={tot_loss.item():.4f} lr={sched2.get_last_lr()[0]:.1e} {el:.0f}s{ev_str}", flush=True)
        if args.save_every > 0 and step % args.save_every == 0:
            save_ckpt(2, step)

    # Final comprehensive benchmark across all held-out splits
    metrics = {}
    for name, ds_h in held_dirs:
        metrics[f"{name}_plain"] = evaluate(wm, geo, ds_h, dev, use_hybrid=False, max_eval=1024)
        metrics[f"{name}_hybrid"] = evaluate(wm, geo, ds_h, dev, use_hybrid=True, max_eval=1024)

    save_ckpt(2, args.steps2, metrics)
    m_path = args.out.replace(".pt", "_metrics.json")
    json.dump(metrics, open(m_path, "w"), indent=2)
    flat_m = {f"{split}_{k}": v for split, md in metrics.items() for k, v in md.items() if isinstance(v, (int, float))}
    mlf.log_metrics(flat_m, step=args.steps1 + args.steps2)
    mlf.log_artifact(m_path)
    mlf_ctx.__exit__(None, None, None)
    print(f"\n[train_hyper_wm] SAVED {args.out} in {time.time()-t0:.1f}s")
    print(json.dumps(metrics, indent=2), flush=True)


if __name__ == "__main__":
    main()
