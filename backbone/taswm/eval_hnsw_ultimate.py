"""Apples-to-Apples Live Benchmark of the Upgraded Two-Tier 65k `HNSW-CRL` Across ALL 4 Search Paradigms!
Directly exercises `evo_live_server.py` (port 8092) on strictly held-out `full-70star-U.m64` starts:
  1. `obrrt`        (WF Fortress Top & BoB Summit): `pink` vs `techforge` vs `crl_v5` vs **`hnsw_crl` (Obj-RRT + Two-Tier 65k HNSW)**
  2. `osrrtv2`      (WF & BoB Pure Zero-Goal Exploration): `pink` vs `techforge` vs **`hnsw_crl` (OSRRTV2 + 65k HNSW Novelty)**
  3. `informed_rrt` (WF Fortress Top): `pink` vs `crl_v5` vs **`hnsw_crl` (HNSW-QD-RRT* + Dense Harvesting + HNSW-REWIRE)**
  4. `rrtstar`      (WF Pure Zero-Goal RRT*): `pink` vs `crl_v5` vs **`hnsw_crl` (HNSW-QD-RRT* + Dense Harvesting)**
Logs all results to MLflow (`taswm-world-crl`).
"""
import json
import os
import time
import urllib.request

BACKBONE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_JSON = os.path.join(BACKBONE_DIR, "taswm", "runs", "eval_hnsw_ultimate.json")


def req(path, payload=None):
    url = "http://127.0.0.1:8092" + path
    if payload is None:
        with urllib.request.urlopen(url, timeout=60) as r:
            return json.loads(r.read())
    data = json.dumps(payload).encode()
    r = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=180) as resp:
        return json.loads(resp.read())


def run_suite(name, lv, ar, start_id, goal, algo, models, waves=20, K=24, H=112):
    print(f"\n=== {name} ({algo}, {waves} waves) ===", flush=True)
    res = {}
    for mid in models:
        t0 = time.time()
        r0 = req("/api/evo/search/start", dict(
            level=lv, area=ar, start_id=start_id, goal=goal,
            models=[mid], algo=algo, K=K, step_horizon=H,
        ))
        sid = r0["session_id"]
        wave_secs = []
        last_m = None
        for _ in range(waves):
            rw = req("/api/evo/search/step", dict(session_id=sid, K=K, step_horizon=H))
            last_m = rw["models"][mid]
            wave_secs.append(float(last_m.get("secs", 0.0)))
        req("/api/evo/search/stop", dict(session_id=sid))
        tot_s = time.time() - t0
        rec = dict(
            tot_secs=round(tot_s, 2),
            mean_wave_secs=round(sum(wave_secs) / max(1, len(wave_secs)), 3),
            solved=bool(last_m.get("solved", False)),
            best_hit_frames=last_m.get("best_hit_frames"),
            closed=float(last_m.get("closed", 0.0)),
            min_dist=float(last_m.get("min_dist", 0.0)),
            max_spread=float(last_m.get("max_spread", 0.0)),
            max_dy=float(last_m.get("max_dy", 0.0)),
            buckets=int(last_m.get("buckets", 0)),
            nodes=int(last_m.get("frontier_count", 0)),
            rewires=int(last_m.get("rewires", 0)),
            rewire_saved_f=int(last_m.get("rewire_saved_f", 0)),
            mode=last_m.get("mode", ""),
        )
        res[mid] = rec
        if algo in ("osrrtv2", "rrtstar"):
            print(
                f"  [{mid:10s}] buckets={rec['buckets']:4d} | nodes={rec['nodes']:3d} | max_dy={rec['max_dy']:+6.0f}u "
                f"| spread={rec['max_spread']:5.0f}u | rewires={rec['rewires']:2d} (-{rec['rewire_saved_f']}f) "
                f"| {rec['mean_wave_secs']:.2f}s/w ({rec['tot_secs']:.1f}s) | {rec['mode']}",
                flush=True,
            )
        else:
            hit_s = f"SOLVED@{rec['best_hit_frames']}f" if rec["solved"] else f"d={rec['min_dist']:.0f}u"
            print(
                f"  [{mid:10s}] closed={rec['closed']:5.1f}% | {hit_s:14s} | max_dy={rec['max_dy']:+6.0f}u "
                f"| buckets={rec['buckets']:4d} | nodes={rec['nodes']:3d} | rewires={rec['rewires']:2d} (-{rec['rewire_saved_f']}f) "
                f"| {rec['mean_wave_secs']:.2f}s/w ({rec['tot_secs']:.1f}s) | {rec['mode']}",
                flush=True,
            )
    return res


def main():
    for _ in range(40):
        try:
            if req("/api/evo/zones").get("ok"):
                break
        except Exception:
            time.sleep(0.5)
    s_wf = req("/api/evo/starts?level=24&area=1")["starts"][0]["id"]
    s_bob = req("/api/evo/starts?level=9&area=1")["starts"][0]["id"]
    print(f"Live server ready! WF start={s_wf}, BoB start={s_bob}", flush=True)

    out = dict(source_movie="full-70star-U.m64 (strictly held-out)", suites={})
    wf_goal = [1500.0, 3200.0, 400.0]
    bob_goal = [2650.0, 4291.0, -4650.0]

    out["suites"]["obrrt_wf"] = run_suite(
        "Obj-RRT: WF -> Fortress Top", 24, 1, s_wf, wf_goal, "obrrt",
        ["pink", "techforge", "crl_v5", "hnsw_crl"], waves=20,
    )
    out["suites"]["obrrt_bob"] = run_suite(
        "Obj-RRT: BoB -> Mountain Summit", 9, 1, s_bob, bob_goal, "obrrt",
        ["pink", "techforge", "crl_v5", "hnsw_crl"], waves=20,
    )
    out["suites"]["osrrtv2_wf"] = run_suite(
        "OSRRTV2 (Pure Zero-Goal): WF Exploration", 24, 1, s_wf, wf_goal, "osrrtv2",
        ["pink", "techforge", "hnsw_crl"], waves=20,
    )
    out["suites"]["osrrtv2_bob"] = run_suite(
        "OSRRTV2 (Pure Zero-Goal): BoB Exploration", 9, 1, s_bob, bob_goal, "osrrtv2",
        ["pink", "techforge", "hnsw_crl"], waves=20,
    )
    out["suites"]["informed_rrt_wf"] = run_suite(
        "Informed RRT* (HNSW-QD-RRT*): WF -> Fortress Top", 24, 1, s_wf, wf_goal, "informed_rrt",
        ["pink", "crl_v5", "hnsw_crl"], waves=20,
    )
    out["suites"]["rrtstar_wf"] = run_suite(
        "Pure Zero-Goal RRT* (HNSW-QD-RRT*): WF Exploration", 24, 1, s_wf, wf_goal, "rrtstar",
        ["pink", "crl_v5", "hnsw_crl"], waves=20,
    )

    with open(OUT_JSON, "w") as f:
        json.dump(out, f, indent=2)
    print(f"\nSaved results to {OUT_JSON}", flush=True)

    try:
        import mlflow
        mlflow.set_tracking_uri(f"sqlite:///{os.path.join(BACKBONE_DIR, 'mlflow.db')}")
        mlflow.set_experiment("taswm-world-crl")
        with mlflow.start_run(run_name="eval_hnsw65k_ultimate_all_modes"):
            mlflow.log_param("source_movie", "full-70star-U.m64")
            for sname, sres in out["suites"].items():
                for mid, rec in sres.items():
                    mlflow.log_metric(f"{sname}_{mid}_closed", rec["closed"])
                    mlflow.log_metric(f"{sname}_{mid}_buckets", rec["buckets"])
                    mlflow.log_metric(f"{sname}_{mid}_max_dy", rec["max_dy"])
                    mlflow.log_metric(f"{sname}_{mid}_wave_secs", rec["mean_wave_secs"])
                    if rec["best_hit_frames"] is not None:
                        mlflow.log_metric(f"{sname}_{mid}_hit_f", rec["best_hit_frames"])
        print("Logged cleanly to MLflow (taswm-world-crl)!", flush=True)
    except Exception as ex:
        print(f"MLflow warning: {ex}", flush=True)


if __name__ == "__main__":
    main()
