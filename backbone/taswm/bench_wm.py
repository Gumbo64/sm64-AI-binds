"""Head-to-head benchmark: HyperMarioWM (plain & hybrid) vs legacy wm_tas_nohard.pt
on strictly held-out splits (tech_held = 70-star TAS + q15-s3, tas_held, tree_held)."""
import argparse
import json
import os
import sys
import time
import numpy as np
import torch

import env as E
import geo_phys as GP
import hyper_wm as HWM
import mlf
from train_hyper_wm import RolloutDataset, evaluate


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wm", default=os.path.join(E.CKPT_DIR, "hyper_wm.pt"))
    ap.add_argument("--out", default=os.path.join(E.RUNS_DIR, "hyper_wm_benchmark.json"))
    args = ap.parse_args()

    dev = torch.device("cuda")
    torch.backends.cuda.matmul.allow_tf32 = True
    zt = E.zone_tris()
    geo = GP.FastGeo(zt, dev, zones=set(zt))
    phys = GP.FastPhys(geo)

    wm_path = args.wm
    wm, vocab, _, ck = HWM.load_hyper_wm(wm_path, dev, geo=geo, phys=phys)

    out = {"hyper_wm": {}, "throughput_batch2048": {}}
    for name, d in [
        ("tech_held", os.path.join(E.DATA_DIR, "tech_held")),
        ("tas_held", os.path.join(E.ARCHIVE_DATA, "tas_held")),
        ("tree_held", os.path.join(E.ARCHIVE_DATA, "held")),
    ]:
        if not os.path.isdir(d):
            continue
        ds = RolloutDataset([(d, 1024)], vocab=vocab)
        out["hyper_wm"][f"{name}_plain"] = evaluate(wm, geo, ds, dev, use_hybrid=False, max_eval=1024)
        out["hyper_wm"][f"{name}_hybrid"] = evaluate(wm, geo, ds, dev, use_hybrid=True, max_eval=1024)

    # Throughput benchmark at batch B=2048, H=24 (typical WarpWeave / RiftRRT screening batch!)
    B, H = 2048, 24
    s0 = torch.zeros(B, HWM.S_DIM, device=dev)
    s0[:, 12] = 1.0
    s0[:, 14] = 1.0
    s0[:, 17] = 1.0
    act0 = torch.zeros(B, dtype=torch.long, device=dev)
    pact0 = torch.zeros(B, dtype=torch.long, device=dev)
    ast0 = torch.zeros(B, dtype=torch.long, device=dev)
    zone = torch.full((B,), 9 * 16 + 1, dtype=torch.long, device=dev)
    pbtn = torch.zeros(B, 3, device=dev)
    th = torch.zeros(B, H, device=dev)
    mg = torch.ones(B, H, device=dev)
    btn = torch.zeros(B, H, 3, device=dev)

    for mode_name, hyb in (("plain_bf16", False), ("hybrid_bf16", True)):
        # Warmup
        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            wm.rollout_actions(geo, s0[:256], act0[:256], pact0[:256], ast0[:256], zone[:256], pbtn[:256], th[:256], mg[:256], btn[:256], use_hybrid=hyb)
        torch.cuda.synchronize()
        t0 = time.time()
        with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
            wm.rollout_actions(geo, s0, act0, pact0, ast0, zone, pbtn, th, mg, btn, use_hybrid=hyb)
        torch.cuda.synchronize()
        dt = time.time() - t0
        out["throughput_batch2048"][mode_name] = dict(
            batch=B, H=H, ms=round(dt * 1000.0, 2), steps_per_sec=round((B * H) / dt),
        )

    # Also verify BPTT gradients are 100% NaN-free on BLJ speed (-3000 u/f) & zero slide vel!
    s_blj = s0[:8].clone()
    s_blj[:, 6] = -3000.0
    s_blj[:, 3] = -2500.0
    th_g = torch.zeros(8, 12, device=dev, requires_grad=True)
    mg_g = torch.full((8, 12), 0.9, device=dev, requires_grad=True)
    btn_g = torch.zeros(8, 12, 3, device=dev, requires_grad=True)
    outs = wm.rollout_actions(geo, s_blj, act0[:8], pact0[:8], ast0[:8], zone[:8], pbtn[:8], th_g, mg_g, btn_g, use_hybrid=True)
    loss = outs[-1][0][:, :3].pow(2).sum()
    loss.backward()
    out["bptt_blj_nan_free"] = bool(
        torch.isfinite(th_g.grad).all() and torch.isfinite(mg_g.grad).all() and torch.isfinite(btn_g.grad).all()
    )

    out_path = args.out
    json.dump(out, open(out_path, "w"), indent=2)
    run_name = f"bench_{os.path.splitext(os.path.basename(wm_path))[0]}_d{ck['cfg']['d']}_L{ck['cfg']['layers']}"
    with mlf.start_run("taswm-benchmarks", run_name, dict(ck["cfg"], wm_path=wm_path)):
        flat = {}
        for split, md in out["hyper_wm"].items():
            for k, v in md.items():
                if isinstance(v, (int, float)):
                    flat[f"{split}_{k}"] = v
        for mname, md in out["throughput_batch2048"].items():
            flat[f"tput_{mname}_sps"] = md["steps_per_sec"]
            flat[f"tput_{mname}_ms"] = md["ms"]
        flat["bptt_blj_nan_free"] = float(out["bptt_blj_nan_free"])
        mlf.log_metrics(flat)
        mlf.log_artifact(out_path)
    print(json.dumps(out, indent=2), flush=True)


if __name__ == "__main__":
    main()
