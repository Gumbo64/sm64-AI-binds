#!/usr/bin/env python3
"""Round 2 Drop-2 --mode speedup --guide-m64 (US 7310M [29316..31158]) on v023_bbh_s1_opt1.m64 [42375..45811]!"""
import json
import os
import shutil
import subprocess
import time

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v023_guided_r2")
LOAD_M64 = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v023_bbh_s1_opt1.m64")
GUIDE_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"
US_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64"
if not os.path.exists(US_ROM):
    US_ROM = "/workspaces/sm64-combined/baserom.us.z64"
ATLAS = os.path.join(OUT_TOOL, "atlas_v023_guided_r2.json")

d = json.load(open(os.path.join(OUT_TOOL, "atlas_v023_guided.json")))
d["config"]["directive_weights"].update({
    "Boo::GhostHunt": 80.0,
    "Boo::HitFromBehind": 65.0,
    "Boo::*": 55.0,
    "BigBoo::*": 20.0,
    "BigBoo::Hit": 22.0,
    "Star::Collect": 25.0,
    "Mission::ReachStar": 15.0,
    "Door::Enter": 3.0,
})
for ch in d["atlas"]["children"]:
    if ch.get("name") == "Course_BBH":
        ch["params"]["directive_rules"] = [
            {"weights": {
                "Boo::GhostHunt": 80.0,
                "Boo::HitFromBehind": 65.0,
                "Boo::*": 55.0,
                "BigBoo::*": 20.0,
                "BigBoo::Hit": 22.0,
                "Star::Collect": 25.0,
                "Mission::ReachStar": 15.0,
                "Door::Enter": 3.0,
                "MerryGoRound::Enter": 0.0
            }}
        ]
with open(ATLAS, "w") as f:
    json.dump(d, f, indent=2)

shutil.rmtree(OUT_RUN, ignore_errors=True)
os.makedirs(OUT_RUN, exist_ok=True)
best_m64 = os.path.join(OUT_RUN, "best.m64")

env = dict(os.environ)
env["RAYON_NUM_THREADS"] = "1"
env["OSS_SAVE_BUDGET_MB"] = "384"
env["OSS_MAX_SAVE_MB"] = "384"
env["OSS_SPEED_FROM"] = "42375"
env["OSS_SPEED_TO"] = "45811"
env["OSS_SELECT"] = "route"
env["OSS_SPEED_EXPLORE"] = "0.20"
env["OSS_PROP"] = "0.50"
env["OSS_GA_TARGET"] = "hybrid"
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "3.50", "2",
    "--mode", "speedup",
    "--rom", JP_ROM,
    "--load-m64", LOAD_M64,
    "--guide-m64", GUIDE_M64,
    "--guide-rom", US_ROM,
    "--guide-from", "29316",
    "--guide-to", "31158",
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print("Launching v023_guided_r2 (3.5m 1T nice-10 Drop-2, US 7310M [29316..31158] -> v023_opt1 [42375..45811])...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=280)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
if proc.returncode != 0:
    print("STDERR:", proc.stderr[-1200:])
for ln in (proc.stdout + "\n" + proc.stderr).splitlines():
    if any(k in ln for k in ("human_path", "auto_graft", "guide-m64", "export", "replayed")):
        print("  LOG:", ln)
if os.path.exists(os.path.join(OUT_RUN, "stats.json")):
    st = json.load(open(os.path.join(OUT_RUN, "stats.json")))
    print("cells:", st.get("cells"), "frames:", st.get("frames"))
    print("groups:", [(g["name"], g["cells"], g["best_frames"]) for g in st.get("groups", [])])
    print("human_path_adherence:", st.get("speed", {}).get("human_path_adherence"))
    ga = st.get("ga", {})
    print("ga:", {k: ga.get(k) for k in ("expansions", "added", "improved", "succ", "met")})
    for k, v in sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))[:10]:
        print(f"  {k:26s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} add={v.get('added',0):4d} f={v.get('frames',0):8d}")
if os.path.exists(best_m64):
    n_out = (os.path.getsize(best_m64) - 1024) // 4
    saved = 46562 - n_out
    print(f"best.m64: {n_out}f (vs chain/v023 46562f: SAVED={saved:+d}f, new_delta={2345 - saved:+d}f)")
