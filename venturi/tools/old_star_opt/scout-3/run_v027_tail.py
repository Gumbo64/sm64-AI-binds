#!/usr/bin/env python3
"""Run 1T nice-10 atlas_search on V027 BBH:100c+S2 from continuous 43c rel=1445 prefix (52,000f)."""
import json
import os
import shutil
import subprocess
import time

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
SRC_ATLAS = os.path.join(OBRRT, "oss2/atlases/coin100_bbh.json")
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_tail_r1")
SEED = os.path.join(OUT_TOOL, "v027_prefix_w0_c43_rel1445.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_jp.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

d = json.load(open(SRC_ATLAS))
d["version"] = "jp"
for ch in d["atlas"]["children"]:
    if ch.get("name") == "Course_BBH":
        ch["params"].pop("min_keys", None)
        ch["params"].pop("max_keys", None)
        ch["params"]["min_stars"] = 30
        ch["params"]["max_stars"] = 32
        ch["params"]["stage_bonus"] = 60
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
    ATLAS, "2.50", "1",
    "--mode", "explore",
    "--seed", SEED,
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print(f"Launching V027 1T nice-10 search from {n_seed}f (goal=stars:32@26.1, 2.5m)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=240)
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
if os.path.exists(best_m64):
    n_out = (os.path.getsize(best_m64) - 1024) // 4
    print(f"best.m64: {n_out}f (visit_len={n_out - 50113}f vs cur 7191f, delta={(n_out - 50113) - 2874:+d}f)")
else:
    print("No best.m64 written! stderr:", proc.stderr[-500:])
