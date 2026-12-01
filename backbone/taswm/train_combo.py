"""Train ComboProposer: Fast Causal Button-Combo & Stick Transformer on TAS + campaign trajectories.

Learns coherent discrete button combos (BLJs, steep-slope superjumps, wall kicks, dive-rollouts,
long-jump chains, triple jumps, slide kicks) conditioned on (state, local 5-point geo, goal_rel, mode).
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
import combo_proposer as CP
import mlf
from train_hyper_wm import RolloutDataset


def infer_modes(ds: RolloutDataset) -> np.ndarray:
    """Assign primary trick mode per rollout:
    1=BLJ/fast, 2=steep_slope, 3=wall_kick/vert, 4=flat_tech, 0=general."""
    modes = np.zeros(ds.N, dtype=np.int64)
    modes[(ds.tech & 8) != 0] = 4
    modes[(ds.tech & 4) != 0] = 3
    modes[(ds.tech & 2) != 0] = 2
    modes[(ds.tech & 1) != 0] = 1
    return modes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wm", default=os.path.join(E.CKPT_DIR, "hyper_wm.pt"))
    ap.add_argument("--out", default=os.path.join(E.CKPT_DIR, "combo_proposer.pt"))
    ap.add_argument("--H", type=int, default=24)
    ap.add_argument("--d", type=int, default=192)
    ap.add_argument("--layers", type=int, default=4)
    ap.add_argument("--heads", type=int, default=4)
    ap.add_argument("--steps", type=int, default=4000)
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--lr", type=float, default=8e-4)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    torch.backends.cuda.matmul.allow_tf32 = True
    dev = torch.device("cuda")

    zt = E.zone_tris()
    geo = GP.FastGeo(zt, dev, zones=set(zt))
    wm, vocab, _, _ = HWM.load_hyper_wm(args.wm, dev, geo=geo)

    print("[train_combo] Loading exact-movie trajectories from tech_train + tas_train...", flush=True)
    dirs = [
        (os.path.join(E.DATA_DIR, "tech_train"), None),
        (os.path.join(E.ARCHIVE_DATA, "tas_train"), 25000),
    ]
    dirs = [(d, cap) for d, cap in dirs if os.path.isdir(d) and glob.glob(os.path.join(d, "*.npz"))]
    ds = RolloutDataset(dirs, vocab=vocab)
    # Train ComboProposer on exact expert/campaign movie trajectories (src == 0)
    # PLUS high-achievement online Dyna Ukikipedia tech rollouts (src == 4 with tech != 0 or high speed)!
    max_abs_fv = np.abs(ds.S[:, :, 6]).max(axis=1)
    dyna_good = (ds.src == 4) & ((ds.tech != 0) | (max_abs_fv > 46.0))
    keep = ((ds.src == 0) | dyna_good) & np.isfinite(ds.S).all(axis=(1, 2)) & (ds.zone[:, 0:1] == ds.zone).all(axis=1)
    idx_ok = np.nonzero(keep)[0]
    modes_all = infer_modes(ds)

    # Oversample advanced-tech modes so BLJ/slope/wall-kick combos are super crisp
    w = np.ones(len(idx_ok), dtype=np.float64)
    m_ok = modes_all[idx_ok]
    w[m_ok == 1] = 4.0
    w[m_ok == 2] = 2.5
    w[m_ok == 3] = 2.0
    w[m_ok == 4] = 1.5
    probs = w / w.sum()
    print(
        f"  expert movie windows={len(idx_ok)} "
        f"modes[0={(m_ok==0).sum()}, 1_blj={(m_ok==1).sum()}, 2_slope={(m_ok==2).sum()}, 3_wall={(m_ok==3).sum()}, 4_flat={(m_ok==4).sum()}]",
        flush=True,
    )

    cp = CP.ComboProposer(len(vocab), H=args.H, d=args.d, layers=args.layers, heads=args.heads).to(dev)
    opt = torch.optim.AdamW(cp.parameters(), lr=args.lr, weight_decay=1e-4, betas=(0.9, 0.95))
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.steps, eta_min=5e-5)

    rng = np.random.default_rng(args.seed)
    H = args.H
    t0 = time.time()
    mlf_ctx = mlf.start_run("taswm-combo-proposer", f"combo_H{args.H}_d{args.d}_L{args.layers}", dict(vars(args), expert_windows=len(idx_ok)))
    mlf_ctx.__enter__()

    for step in range(1, args.steps + 1):
        cp.train()
        pick = rng.choice(len(idx_ok), size=args.batch, replace=True, p=probs)
        r = idx_ok[pick]
        t = rng.integers(0, ds.T - H + 1, size=args.batch)
        # Goal = Mario's actual future position H..min(T, t+H+16) frames ahead!
        g_off = np.minimum(ds.T, t + rng.integers(H, H + 17, size=args.batch))
        ar_h = np.arange(H)[None, :]

        s0 = torch.tensor(ds.S[r, t], dtype=torch.float32, device=dev)
        act0 = torch.tensor(ds.act[r, t], dtype=torch.long, device=dev)
        zone = torch.tensor(ds.zone[r, t], dtype=torch.long, device=dev)
        goal_xyz = torch.tensor(ds.S[r, g_off, :3], dtype=torch.float32, device=dev)
        th = torch.tensor(ds.th[r[:, None], t[:, None] + ar_h], dtype=torch.float32, device=dev)
        mg = torch.tensor(ds.mg[r[:, None], t[:, None] + ar_h], dtype=torch.float32, device=dev)
        btn = torch.tensor(ds.btn[r[:, None], t[:, None] + ar_h], dtype=torch.float32, device=dev)
        pbtn_np = np.where((t > 0)[:, None], ds.btn[r, np.maximum(t - 1, 0)], ds.pbtn[r])
        pbtn = torch.tensor(pbtn_np, dtype=torch.float32, device=dev)

        # 25% mode dropout -> mode 0 (unconstrained general fast movement)
        mode_np = modes_all[r].copy()
        drop_m = rng.random(args.batch) < 0.25
        mode_np[drop_m] = 0
        mode = torch.tensor(mode_np, dtype=torch.long, device=dev)

        with torch.no_grad():
            g0 = geo.query_with_probes(s0[:, :3], s0[:, 11], s0[:, 12], zone)

        with torch.autocast("cuda", torch.bfloat16):
            ctx, goal_yaw = cp.encode_ctx(wm, s0, act0, g0, goal_xyz, mode, pbtn)
            b_tgt, d_tgt, m_tgt = CP.quantize_actions(th, mg, btn, goal_yaw)
            bos_b = torch.full((args.batch, 1), CP.N_BTN_CLS, dtype=torch.long, device=dev)
            bos_d = torch.full((args.batch, 1), CP.N_DIR_BINS, dtype=torch.long, device=dev)
            bos_m = torch.full((args.batch, 1), CP.N_MAG_BINS, dtype=torch.long, device=dev)
            b_in = torch.cat([bos_b, b_tgt[:, :-1]], dim=1)
            d_in = torch.cat([bos_d, d_tgt[:, :-1]], dim=1)
            m_in = torch.cat([bos_m, m_tgt[:, :-1]], dim=1)

            lb, ld, lm = cp(ctx, b_in, d_in, m_in)
            loss_b = Fn.cross_entropy(lb.reshape(-1, CP.N_BTN_CLS), b_tgt.reshape(-1))
            loss_d = Fn.cross_entropy(ld.reshape(-1, CP.N_DIR_BINS), d_tgt.reshape(-1))
            loss_m = Fn.cross_entropy(lm.reshape(-1, CP.N_MAG_BINS), m_tgt.reshape(-1))
            loss = 1.5 * loss_b + loss_d + 0.5 * loss_m

        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(cp.parameters(), 2.0)
        opt.step()
        sched.step()

        if step % 500 == 0 or step == args.steps:
            b_acc = (lb.argmax(-1) == b_tgt).float().mean().item()
            d_acc = (ld.argmax(-1) == d_tgt).float().mean().item()
            mlf.log_metrics(dict(loss=loss.item(), loss_btn=loss_b.item(), loss_dir=loss_d.item(), loss_mag=loss_m.item(), btn_acc=b_acc, dir_acc=d_acc), step=step)
            print(
                f"[combo step {step:4d}/{args.steps}] loss={loss.item():.4f} "
                f"(btn={loss_b.item():.3f} acc={b_acc:.3f}, dir={loss_d.item():.3f} acc={d_acc:.3f}, mag={loss_m.item():.3f}) "
                f"{time.time()-t0:.1f}s",
                flush=True,
            )

    # Benchmark batched generation latency (B=256, H=24)
    cp.eval()
    torch.cuda.synchronize()
    ts = time.time()
    with torch.autocast("cuda", torch.bfloat16):
        th_s, mg_s, btn_s, _ = cp.sample(wm, s0[:256], act0[:256], g0, goal_xyz[:256], mode[:256], pbtn[:256])
    torch.cuda.synchronize()
    gen_ms = (time.time() - ts) * 1000.0
    print(f"[train_combo] Sampled 256 x {H} combos in {gen_ms:.2f} ms!", flush=True)

    ckpt = dict(
        model=cp.state_dict(),
        cfg=dict(n_actions=len(vocab), H=args.H, d=args.d, layers=args.layers, heads=args.heads),
        gen_ms_256=round(gen_ms, 2),
        train_secs=round(time.time() - t0, 1),
    )
    torch.save(ckpt, args.out)
    mlf.log_metrics(dict(gen_ms_256=gen_ms, train_secs=time.time() - t0), step=args.steps)
    mlf_ctx.__exit__(None, None, None)
    print(f"[train_combo] SAVED {args.out}", flush=True)


if __name__ == "__main__":
    main()
