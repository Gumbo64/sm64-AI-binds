"""Phase-3 Long-Horizon Rollout Polish (K=12 -> 16 -> 20) for HyperMarioWM-M!

Directly addresses the long-horizon drift gap between k1 and k16/k32 by fine-tuning `ckpt/hyper_wm_m.pt`
with balanced 50/50 plain+hybrid autoregressive feedback (K=12 -> 16 -> 20), equal plain+hybrid loss
weights, and cosine LR (8e-5 -> 1e-5), logged directly to MLflow `taswm-hyper-wm`.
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
from train_hyper_wm import RolloutDataset, evaluate, state_loss


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--init", default=os.path.join(E.CKPT_DIR, "hyper_wm_m.pt"))
    ap.add_argument("--out", default=os.path.join(E.CKPT_DIR, "hyper_wm_m_lh.pt"))
    ap.add_argument("--steps", type=int, default=2000)
    ap.add_argument("--batch", type=int, default=192)
    ap.add_argument("--lr", type=float, default=8e-5)
    ap.add_argument("--blj-weight", type=float, default=1.0, help="Oversampling factor for backward BLJ (fv < -20) & tech&1 rollouts")
    ap.add_argument("--seed", type=int, default=2027)
    args = ap.parse_args()

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    torch.backends.cuda.matmul.allow_tf32 = True
    dev = torch.device("cuda")

    zt = E.zone_tris()
    geo = GP.FastGeo(zt, dev, zones=set(zt))
    phys = GP.FastPhys(geo)

    wm, vocab, _, ck = HWM.load_hyper_wm(args.init, dev, geo=geo, phys=phys)
    wm.requires_grad_(True)
    train_dirs = [
        (os.path.join(E.DATA_DIR, "tech_train"), None),
        (os.path.join(E.ARCHIVE_DATA, "tas_train"), 22000),
        (os.path.join(E.ARCHIVE_DATA, "train"), 22000),
    ]
    train_dirs = [(d, cap) for d, cap in train_dirs if os.path.isdir(d) and glob.glob(os.path.join(d, "*.npz"))]
    ds_tr = RolloutDataset(train_dirs, vocab=vocab)
    if args.blj_weight > 1.0:
        # Preserve valid mask & existing tech weights while boosting backward-speed BLJ windows (fv < -20)!
        has_back = (ds_tr.S[:, :, 6].min(axis=1) < -20.0)
        w = ds_tr.probs.copy()
        w[has_back] *= args.blj_weight
        ds_tr.probs = w / max(w.sum(), 1e-12)
        print(f"[polish_lh] BLJ oversampling active: has_back={has_back.sum()}, weight={args.blj_weight}", flush=True)

    held_dirs = []
    for name, d in [
        ("tech_held", os.path.join(E.DATA_DIR, "tech_held")),
        ("tas_held", os.path.join(E.ARCHIVE_DATA, "tas_held")),
        ("tree_held", os.path.join(E.ARCHIVE_DATA, "held")),
    ]:
        if os.path.isdir(d) and glob.glob(os.path.join(d, "*.npz")):
            held_dirs.append((name, RolloutDataset([(d, 1024)], vocab=vocab)))

    loss_w = HWM.LOSS_W.to(dev)
    nom_scale = HWM.NOM_SCALE.to(dev)
    ev_bits = (1 << torch.arange(HWM.N_EV, device=dev, dtype=torch.long))[None, :]
    opt = torch.optim.AdamW(wm.parameters(), lr=args.lr, weight_decay=1e-4, betas=(0.9, 0.95))
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.steps, eta_min=8e-6)
    rng = np.random.default_rng(args.seed)

    t0 = time.time()
    print(f"[polish_lh] Fine-tuning {args.init} -> {args.out} ({args.steps} steps, K=12->16->20)", flush=True)
    with mlf.start_run("taswm-hyper-wm", f"hyper_wm_m_lh_polish_{args.steps}", dict(vars(args), **ck["cfg"])):
        for step in range(1, args.steps + 1):
            wm.train()
            K = 12 if step <= args.steps * 0.4 else (16 if step <= args.steps * 0.8 else 20)
            S, act, pact, ast, zone, th, mg, btn, pbtn, ev = ds_tr.sample_batch(args.batch, K, rng, dev)
            s = S[:, 0]
            ap = Fn.one_hot(act[:, 0], wm.n_actions).float()
            pap = Fn.one_hot(pact[:, 0], wm.n_actions).float()
            sp = Fn.one_hot(ast[:, 0], HWM.N_AST).float()
            pb = pbtn
            tot_loss = 0.0
            use_plain_fb = (step % 2 == 0)
            with torch.autocast("cuda", torch.bfloat16):
                for k in range(K):
                    g = geo.query_with_probes(s[:, :3], s[:, 11], s[:, 12], zone)
                    a = HWM.make_action_vec(th[:, k], mg[:, k], btn[:, k], pb, s)
                    nxt_h, nxt_p, la, ls, le = wm(s, ap, pap, sp, a, g, zone, use_hybrid=True, return_both=True)
                    nxt_h = HWM.fix_state(nxt_h)
                    nxt_p = HWM.fix_state(nxt_p)
                    l_sh = state_loss(nxt_h, S[:, k + 1], nom_scale, loss_w)
                    l_sp = state_loss(nxt_p, S[:, k + 1], nom_scale, loss_w)
                    l_a = Fn.cross_entropy(la, act[:, k + 1])
                    l_ast = Fn.cross_entropy(ls, ast[:, k + 1])
                    ev_t = ((ev[:, k:k + 1] & ev_bits) != 0).float()
                    l_ev = Fn.binary_cross_entropy_with_logits(le, ev_t)
                    tot_loss = tot_loss + l_sh + 1.0 * l_sp + 0.6 * l_a + 0.2 * l_ast + 0.15 * l_ev
                    pap = ap
                    ap = HWM.st_onehot(la)
                    sp = HWM.st_onehot(ls)
                    s = nxt_p if use_plain_fb else nxt_h
                    pb = btn[:, k]
                tot_loss = tot_loss / K

            opt.zero_grad(set_to_none=True)
            tot_loss.backward()
            torch.nn.utils.clip_grad_norm_(wm.parameters(), 2.0)
            opt.step()
            sched.step()

            if step % 500 == 0 or step == args.steps:
                rp = evaluate(wm, geo, held_dirs[1][1], dev, use_hybrid=False, max_eval=512)
                rh = evaluate(wm, geo, held_dirs[1][1], dev, use_hybrid=True, max_eval=512)
                print(
                    f"[P3 step {step:4d}/{args.steps}] K={K} loss={tot_loss.item():.4f} lr={sched.get_last_lr()[0]:.1e} {time.time()-t0:.0f}s "
                    f"| tas_plain k1={rp['k1_med']} k8={rp['k8_med']} k16={rp['k16_med']} blj16={rp.get('blj_fast_k16_med','-')} "
                    f"| tas_hyb k1={rh['k1_med']} k8={rh['k8_med']} k16={rh['k16_med']} blj16={rh.get('blj_fast_k16_med','-')}",
                    flush=True,
                )
                mlf.log_metrics({
                    "p3_loss": tot_loss.item(),
                    "p3_tas_plain_k1": rp["k1_med"], "p3_tas_plain_k8": rp["k8_med"], "p3_tas_plain_k16": rp["k16_med"],
                    "p3_tas_hyb_k1": rh["k1_med"], "p3_tas_hyb_k8": rh["k8_med"], "p3_tas_hyb_k16": rh["k16_med"],
                }, step=step)

        metrics = {}
        for name, ds_h in held_dirs:
            metrics[f"{name}_plain"] = evaluate(wm, geo, ds_h, dev, use_hybrid=False, max_eval=1024)
            metrics[f"{name}_hybrid"] = evaluate(wm, geo, ds_h, dev, use_hybrid=True, max_eval=1024)
        out_ck = dict(model=wm.state_dict(), vocab=vocab, cfg=ck["cfg"], phase=3, step=args.steps, metrics=metrics)
        torch.save(out_ck, args.out)
        flat_m = {f"{split}_{k}": v for split, md in metrics.items() for k, v in md.items() if isinstance(v, (int, float))}
        mlf.log_metrics(flat_m, step=args.steps)
        print(f"\n[polish_lh] SAVED {args.out} in {time.time()-t0:.1f}s", flush=True)
        print(json.dumps(metrics, indent=2), flush=True)


if __name__ == "__main__":
    main()
