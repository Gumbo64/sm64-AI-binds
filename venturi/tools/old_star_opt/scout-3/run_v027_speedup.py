#!/usr/bin/env python3
"""Run 1T nice-10 --mode speedup on chain/v027.m64 (50598..57304) with OSS_CORRIDOR=off and Door::Enter=0.4!"""
import json
import os
import shutil
import subprocess
import time

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
SRC_ATLAS = os.path.join(OBRRT, "oss2/atlases/coin100_bbh.json")
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_speedup_r1")
SEED = os.path.join(OBRRT, "tools/jp_port/chain/v027.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_speedup_jp.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

d = json.load(open(SRC_ATLAS))
d["version"] = "jp"
d["config"]["directive_weights"]["Door::Enter"] = 0.4
d["config"]["directive_weights"]["Boo::*"] = 36.0
d["config"]["directive_weights"]["MerryGoRound::Enter"] = 28.0
for ch in d["atlas"]["children"]:
    if ch.get("name") == "Course_BBH":
        ch["params"].pop("min_keys", None)
        ch["params"].pop("max_keys", None)
        ch["params"]["min_stars"] = 30
        ch["params"]["max_stars"] = 32
        ch["params"]["stage_bonus"] = 60
        for r in ch["params"].get("directive_rules", []):
            if "Door::Enter" in r.get("weights", {}):
                r["weights"]["Door::Enter"] = 0.5
        # Add RngLens + StitchAnchor on MerryGoRound & 2F Blue Switch so speedup can bridge early!
        ch["children"].append({
            "kind": "RngLens",
            "name": "BBHMerryGoRoundStitch",
            "params": {
                "level": 4, "area": 1,
                "center": [-205.0, -2560.0, 205.0],
                "radius": 1800.0,
                "grid_log2": 0,
                "rng_buckets": 8,
                "gt_mod": 0,
                "min_coins": 65,
                "max_coins": 100,
                "stitch": {"bridge_frames": 24, "rng_match": "any"}
            }
        })
with open(ATLAS, "w") as f:
    json.dump(d, f, indent=2)

shutil.rmtree(OUT_RUN, ignore_errors=True)
os.makedirs(OUT_RUN, exist_ok=True)
best_m64 = os.path.join(OUT_RUN, "best.m64")

env = dict(os.environ)
env["RAYON_NUM_THREADS"] = "1"
env["OSS_SAVE_BUDGET_MB"] = "384"
env["OSS_MAX_SAVE_MB"] = "384"
env["OSS_ROM"] = JP_ROM
env["OSS_SPEED_FROM"] = "50598"
env["OSS_SPEED_TO"] = "57304"
env["OSS_CORRIDOR"] = "off"
env["OSS_SPEED_EXPLORE"] = "0.45"
env["OSS_TRIAL_FROM"] = "50598"
env["OSS_TRIAL_GOAL"] = "stars:32@26.1"
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "3.00", "1",
    "--mode", "speedup",
    "--load-m64", SEED,
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print("Launching V027 1T nice-10 --mode speedup on chain/v027.m64 [50598..57304] (3.0m)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=260)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
if os.path.exists(os.path.join(OUT_RUN, "stats.json")):
    st = json.load(open(os.path.join(OUT_RUN, "stats.json")))
    print("cells:", st.get("cells"), "frames:", st.get("frames"))
    print("groups:", [(g["name"], g["cells"], g["best_frames"]) for g in st.get("groups", [])])
    print("speed:", json.dumps(st.get("speed", {}))[:500])
    ga = st.get("ga", {})
    print("ga:", {k: ga.get(k) for k in ("expansions", "added", "improved", "succ", "met")})
    for k, v in sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))[:14]:
        print(f"  {k:26s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} add={v.get('added',0):4d} f={v.get('frames',0):8d}")
if os.path.exists(best_m64):
    n_out = (os.path.getsize(best_m64) - 1024) // 4
    saved = 57304 - n_out
    print(f"best.m64: {n_out}f (old=57304f, SAVED={saved:+d}f, new_visit={n_out - 50113}f vs 7191f, new_delta={4317 - saved:+d}f)")
else:
    print("No best.m64! stderr:", proc.stderr[-600:])
