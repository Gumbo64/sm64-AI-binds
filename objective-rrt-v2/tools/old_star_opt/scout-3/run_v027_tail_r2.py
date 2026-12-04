#!/usr/bin/env python3
"""Run 1T nice-10 --mode explore on V027 BBH:100c+S2 from 52,000f (43c) with Door::Enter=0.4 (fixing the 49% door trap!)."""
import json
import os
import shutil
import subprocess
import time

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
SRC_ATLAS = os.path.join(OBRRT, "oss2/atlases/coin100_bbh.json")
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_tail_r2")
SEED = os.path.join(OUT_TOOL, "v027_prefix_w0_c43_rel1445.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_tail_r2.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

d = json.load(open(SRC_ATLAS))
d["version"] = "jp"
dw = d["config"]["directive_weights"]
dw["Door::Enter"] = 0.4
dw["Boo::*"] = 42.0
dw["Coins::ClusterTour"] = 38.0
dw["Coins::Reach100"] = 38.0
dw["TwoStar::CoinRun"] = 38.0
dw["Coins::Milestone"] = 26.0
dw["Coins::Spawn100NearStar"] = 42.0
dw["MerryGoRound::Enter"] = 30.0
dw["Coin::Collect"] = 12.0
dw["CoinFormation::Sweep"] = 18.0
dw["RedCoin::Next"] = 18.0
dw["RedCoin::Chain2"] = 18.0
dw["Enemy::Defeat"] = 24.0

for ch in d["atlas"]["children"]:
    if ch.get("name") == "Course_BBH":
        ch["params"].pop("min_keys", None)
        ch["params"].pop("max_keys", None)
        ch["params"]["min_stars"] = 30
        ch["params"]["max_stars"] = 32
        ch["params"]["stage_bonus"] = 60
        for r in ch["params"].get("directive_rules", []):
            if "Door::Enter" in r.get("weights", {}):
                r["weights"]["Door::Enter"] = 0.4
            if r.get("has_100c") is False and r.get("max_coins") == 99:
                r["weights"]["Boo::*"] = 42.0
                r["weights"]["MerryGoRound::Enter"] = 30.0
with open(ATLAS, "w") as f:
    json.dump(d, f, indent=2)

shutil.rmtree(OUT_RUN, ignore_errors=True)
os.makedirs(OUT_RUN, exist_ok=True)
best_m64 = os.path.join(OUT_RUN, "best.m64")
n_seed = (os.path.getsize(SEED) - 1024) // 4

env = dict(os.environ)
env["RAYON_NUM_THREADS"] = "1"
env["OSS_SAVE_BUDGET_MB"] = "384"
env["OSS_MAX_SAVE_MB"] = "384"
env["OSS_ROM"] = JP_ROM
env["OSS_TRIAL_FROM"] = str(n_seed)
env["OSS_TRIAL_GOAL"] = "stars:32@26.1"
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "3.00", "1",
    "--mode", "explore",
    "--seed", SEED,
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print(f"Launching V027 tail_r2 (1T nice-10 explore from {n_seed}f, 43c, Door::Enter=0.4, 3.0m)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=260)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
if os.path.exists(os.path.join(OUT_RUN, "stats.json")):
    st = json.load(open(os.path.join(OUT_RUN, "stats.json")))
    print("cells:", st.get("cells"), "frames:", st.get("frames"))
    print("groups:", [(g["name"], g["cells"], g["best_frames"]) for g in st.get("groups", [])])
    ga = st.get("ga", {})
    print("ga:", {k: ga.get(k) for k in ("expansions", "added", "improved", "succ", "met")})
    for k, v in sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))[:14]:
        print(f"  {k:26s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} add={v.get('added',0):4d} f={v.get('frames',0):8d}")
    # Also report max coins / stars after seed
    cells = [json.loads(l) for l in open(os.path.join(OUT_RUN, "cells.jsonl"))]
    after = [c for c in cells if c["frames"] >= n_seed]
    cp = {}
    max_st = 0
    for c in after:
        for oid, fid, val in c["key"]:
            if oid == 0 and fid == 2 and val > max_st: max_st = val
            if oid == 5 and fid == 9: cp[val] = cp.get(val, 0) + 1
    print(f"after_seed={len(after)}, max_stars={max_st}, max_coin_pareto={max(cp.keys()) if cp else 0}, top_coins={sorted(cp.items())[-8:]}")
if os.path.exists(best_m64):
    n_out = (os.path.getsize(best_m64) - 1024) // 4
    print(f"best.m64: {n_out}f (visit_len={n_out - 50113}f vs cur 7191f, delta={(n_out - 50113) - 2874:+d}f)")
