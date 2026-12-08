#!/usr/bin/env python3
"""Run 3.5m 1T nice-10 --mode speedup on v027_75c_to_32/best.m64 [54276..58327] to crush the 2,000f walk + MGR fight!"""
import json
import os
import shutil
import subprocess
import time

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_75c_speedup")
SEED = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_75c_to_32/best.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_75c_speedup.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

d = json.load(open(os.path.join(OUT_TOOL, "atlas_v027_75c_to_32.json")))
d["config"]["directive_weights"]["Door::Enter"] = 0.5
for ch in d["atlas"]["children"]:
    if ch.get("name") == "Course_BBH":
        for r in ch["params"].get("directive_rules", []):
            if "Door::Enter" in r.get("weights", {}):
                r["weights"]["Door::Enter"] = 0.5
        # Add soft-stitch anchors at Shed Elevator, MGR entrance, and MGR center!
        ch["children"].extend([
            {
                "kind": "RngLens",
                "name": "BBHShedStitch",
                "params": {
                    "level": 4, "area": 1,
                    "center": [-2985.0, -205.0, 5400.0],
                    "radius": 1200.0,
                    "grid_log2": 0, "rng_buckets": 8, "gt_mod": 0,
                    "min_coins": 75, "max_coins": 100,
                    "stitch": {"bridge_frames": 30, "rng_match": "any"}
                }
            },
            {
                "kind": "RngLens",
                "name": "BBHMgrEntryStitch",
                "params": {
                    "level": 4, "area": 1,
                    "center": [-79.0, -2457.0, 2202.0],
                    "radius": 1200.0,
                    "grid_log2": 0, "rng_buckets": 8, "gt_mod": 0,
                    "min_coins": 75, "max_coins": 100,
                    "stitch": {"bridge_frames": 30, "rng_match": "any"}
                }
            },
            {
                "kind": "RngLens",
                "name": "BBHMgrCenterStitch",
                "params": {
                    "level": 4, "area": 1,
                    "center": [-205.0, -2560.0, 205.0],
                    "radius": 1600.0,
                    "grid_log2": 0, "rng_buckets": 8, "gt_mod": 0,
                    "min_coins": 75, "max_coins": 100,
                    "stitch": {"bridge_frames": 30, "rng_match": "any"}
                }
            },
        ])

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
env["OSS_SPEED_FROM"] = "54276"
env["OSS_SPEED_TO"] = "58330"
env["OSS_CORRIDOR"] = "off"
env["OSS_SPEED_EXPLORE"] = "0.20"
env["OSS_PROP"] = "0.40"
env["OSS_GA_TARGET"] = "hybrid"
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "3.50", "1",
    "--mode", "speedup",
    "--load-m64", SEED,
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print("Launching v027_75c_speedup (1T nice-10, 3.5m on [54276..58330], Door::Enter=0.5, CORRIDOR=off)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=280)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
if os.path.exists(os.path.join(OUT_RUN, "stats.json")):
    st = json.load(open(os.path.join(OUT_RUN, "stats.json")))
    print("cells:", st.get("cells"), "frames:", st.get("frames"))
    print("groups:", [(g["name"], g["cells"], g["best_frames"]) for g in st.get("groups", [])])
    print("speed:", json.dumps(st.get("speed", {}))[:600])
    ga = st.get("ga", {})
    print("ga:", {k: ga.get(k) for k in ("expansions", "added", "improved", "succ", "met")})
    for k, v in sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))[:10]:
        print(f"  {k:26s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} add={v.get('added',0):4d} f={v.get('frames',0):8d}")
if os.path.exists(best_m64):
    n_out = (os.path.getsize(best_m64) - 1024) // 4
    saved = 57304 - n_out
    print(f"best.m64: {n_out}f (vs chain/v027 57304f: SAVED={saved:+d}f, new_delta={4317 - saved:+d}f)")
