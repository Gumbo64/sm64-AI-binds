"""Head-to-Head Apples-to-Apples Benchmark: `Pink (Euclid)` vs `RefGraph (24D SoRB)` vs `CRL-V5 (Pure Pink-GA)` vs `HNSW-CRL (Cell-Deduped 1.92M + Camera-Aligned 64f GA Input-Seeding)`!

Uses the EXACT `RrtStarLiveSession` code path running live in `http://localhost:5180/sm64-viewer/?evo=`, evaluated on
strictly held-out `full-70star-U.m64` starts (ZERO `held_70star` states in any training set, RefGraph, or HNSW index!):
  1. `wf_fortress`  (`Informed RRT*`, 25 waves = 50 RRT* iters): WF Spawn -> Fortress Top (`5,680u`, `dy=+2,944u`)
  2. `bob_summit`   (`Informed RRT*`, 25 waves = 50 RRT* iters): BoB Spawn -> Mountain Summit (`14,987u`, `dy=+4,291u`)
  3. `wf_explore`   (Pure Zero-Goal `RRT*`, 25 waves = 50 RRT* iters): WF Spawn with NO objective (cells, `max_dy`, spread, rewires)

Logs all metrics cleanly to MLflow (`taswm-world-crl`).
"""
import argparse
import json
import os
import sys
import time
import numpy as np
import torch

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKBONE_DIR not in sys.path:
    sys.path.insert(0, BACKBONE_DIR)
TASWM_DIR = os.path.dirname(os.path.abspath(__file__))
if TASWM_DIR not in sys.path:
    sys.path.insert(0, TASWM_DIR)

import env as E
from evo_rrt_star_session import SharedMetricHub, RrtStarLiveSession
from warpweave import CI_CTRL, CI_LEVEL, CI_PMODE, CF_PX, CF_PY, CF_PZ


class _BenchServer:
    def __init__(self, pool, metric_hub):
        self.pool = pool
        self.metric_hub = metric_hub


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--waves", type=int, default=25, help="RRT* waves per task (2 iters/wave)")
    ap.add_argument("--K", type=int, default=24)
    ap.add_argument("--H", type=int, default=112)
    ap.add_argument("--models", type=str, default="pink,ref_graph,crl_v5,hnsw_crl")
    ap.add_argument("--out_json", type=str, default=os.path.join(E.RUNS_DIR, "eval_hnsw_crl.json"))
    args = ap.parse_args()

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    dev = torch.device("cuda")
    pool = E.make_pool(28, threads=14)
    hub = SharedMetricHub(dev)
    srv = _BenchServer(pool, hub)

    # Strictly held-out `full-70star-U.m64`
    tas_p = os.path.join(E.V2, "ref/tas/full-70star-U.m64")
    tas = E.read_movie(tas_p)
    pool.reset([0])
    I_all, F_all, _ = pool.wm_rollout([0], tas[None, :15_000].astype(np.uint32))
    I_all, F_all = I_all[0], F_all[0]

    def first_ctrl_in(lv, min_f=0):
        idx = np.nonzero(
            (I_all[:, CI_LEVEL] == lv) & (I_all[:, CI_CTRL] == 1) & (I_all[:, CI_PMODE] == 0) & (np.arange(len(I_all)) >= min_f)
        )[0]
        return int(idx[0])

    f_wf = first_ctrl_in(24, 2000)
    f_bob = first_ctrl_in(9, 500)
    p_wf = np.array([F_all[f_wf, CF_PX], F_all[f_wf, CF_PY], F_all[f_wf, CF_PZ]], np.float32)
    p_bob = np.array([F_all[f_bob, CF_PX], F_all[f_bob, CF_PY], F_all[f_bob, CF_PZ]], np.float32)

    tasks = [
        dict(id="wf_fortress", name="WF -> Fortress Top (Informed RRT*)", algo="informed_rrt",
             lv=24, ar=1, f0=f_wf, start=p_wf, goal=np.array([1500.0, 3200.0, 400.0], np.float32)),
        dict(id="bob_summit", name="BoB -> Mountain Summit (Informed RRT*)", algo="informed_rrt",
             lv=9, ar=1, f0=f_bob, start=p_bob, goal=np.array([2650.0, 4291.0, -4650.0], np.float32)),
        dict(id="wf_explore", name="WF Pure Zero-Goal Exploration (RRT*)", algo="rrtstar",
             lv=24, ar=1, f0=f_wf, start=p_wf, goal=None),
    ]

    # Warm up caches ONCE before timing search waves so per-wave runtime is apples-to-apples!
    print("[Bench] Warming up SharedMetricHub caches (WF lv=24 & BoB lv=9)...", flush=True)
    for lv in (24, 9):
        if "ref_graph" in models:
            hub.get_zone_graph(lv, 1)
        if "crl_v5" in models or "hnsw_crl" in models:
            hub.get_crl("crl_v5")
            hub.get_zone_manifold_bank("crl_v5", lv, 1)
        if "hnsw_crl" in models:
            hub.get_zone_hnsw(lv, 1)
        hub.get_zone_manifold_bank("pink", lv, 1)

    results = dict(
        source_movie="full-70star-U.m64 (strictly held-out)",
        waves=args.waves,
        iters_per_task=args.waves * 2,
        K=args.K,
        H=args.H,
        models=models,
        tasks={},
    )

    for td in tasks:
        print(f"\n=== TASK: {td['name']} ({args.waves} waves = {args.waves * 2} RRT* iters) ===", flush=True)
        pref = tas[:td["f0"] + 1].astype(np.uint32)
        t_res = {}
        # Run each model in an isolated session (identical start, identical pool slots)
        for mid in models:
            t0 = time.time()
            sess = RrtStarLiveSession(
                f"bench_{td['id']}_{mid}", srv, td["lv"], td["ar"], f"held70_{td['id']}",
                pref, I_all[td["f0"]], F_all[td["f0"]], td["start"], td["goal"], [mid], algo=td["algo"],
            )
            init_s = time.time() - t0
            ts0 = time.time()
            wave_secs = []
            last_m = None
            for w in range(args.waves):
                out = sess.step_wave(K=args.K, step_horizon=args.H)
                last_m = out["models"][mid]
                wave_secs.append(last_m["secs"])
            search_s = time.time() - ts0
            sess.free()

            rec = dict(
                init_secs=round(init_s, 3),
                search_secs=round(search_s, 2),
                mean_wave_secs=round(float(np.mean(wave_secs)), 3),
                solved=bool(last_m["solved"]),
                best_hit_frames=last_m["best_hit_frames"],
                closed=float(last_m["closed"]),
                min_dist=float(last_m["min_dist"]),
                max_spread=float(last_m["max_spread"]),
                max_dy=float(last_m["max_dy"]),
                buckets=int(last_m["buckets"]),
                nodes=int(last_m["frontier_count"]),
                rewires=int(last_m["rewires"]),
                rewire_saved_f=int(last_m["rewire_saved_f"]),
                total_frames_sim=int(last_m["total_frames_sim"]),
                fps=round(last_m["total_frames_sim"] / max(search_s, 1e-3), 0),
                m64=last_m["m64"],
            )
            t_res[mid] = rec
            if td["algo"] == "rrtstar":
                print(
                    f"  [{mid:10s}] buckets={rec['buckets']:3d} | nodes={rec['nodes']:3d} | max_dy={rec['max_dy']:+6.0f}u "
                    f"| spread={rec['max_spread']:5.0f}u | rewires={rec['rewires']:2d} (-{rec['rewire_saved_f']}f) "
                    f"| {rec['search_secs']:5.1f}s ({rec['mean_wave_secs']:.2f}s/w, {rec['fps']:.0f} FPS)",
                    flush=True,
                )
            else:
                hit_str = f"SOLVED@{rec['best_hit_frames']}f" if rec["solved"] else f"d={rec['min_dist']:.0f}u"
                print(
                    f"  [{mid:10s}] closed={rec['closed']:5.1f}% | {hit_str:14s} | max_dy={rec['max_dy']:+6.0f}u "
                    f"| buckets={rec['buckets']:3d} | nodes={rec['nodes']:3d} | rewires={rec['rewires']:2d} (-{rec['rewire_saved_f']}f) "
                    f"| {rec['search_secs']:5.1f}s ({rec['mean_wave_secs']:.2f}s/w, {rec['fps']:.0f} FPS)",
                    flush=True,
                )
        results["tasks"][td["id"]] = t_res

    with open(args.out_json, "w") as f:
        json.dump(results, f, indent=2)
    print(f"\n[Bench] Saved full results to {args.out_json}", flush=True)

    # Log to MLflow (`taswm-world-crl`)
    try:
        import mlflow
        mlflow.set_tracking_uri(f"sqlite:///{os.path.join(BACKBONE_DIR, 'mlflow.db')}")
        mlflow.set_experiment("taswm-world-crl")
        with mlflow.start_run(run_name="eval_hnsw_crl_vs_baselines"):
            mlflow.log_params(dict(
                source_movie="full-70star-U.m64",
                waves=args.waves, K=args.K, H=args.H, models=",".join(models),
            ))
            for tid, tres in results["tasks"].items():
                for mid, rec in tres.items():
                    mlflow.log_metric(f"{tid}_{mid}_closed", rec["closed"])
                    mlflow.log_metric(f"{tid}_{mid}_max_dy", rec["max_dy"])
                    mlflow.log_metric(f"{tid}_{mid}_buckets", rec["buckets"])
                    mlflow.log_metric(f"{tid}_{mid}_nodes", rec["nodes"])
                    mlflow.log_metric(f"{tid}_{mid}_wave_secs", rec["mean_wave_secs"])
                    if rec["best_hit_frames"] is not None:
                        mlflow.log_metric(f"{tid}_{mid}_hit_frames", rec["best_hit_frames"])
        print("[Bench] Logged cleanly to MLflow (taswm-world-crl)!", flush=True)
    except Exception as ex:
        print(f"[Bench] MLflow logging warning: {ex}", flush=True)


if __name__ == "__main__":
    main()
