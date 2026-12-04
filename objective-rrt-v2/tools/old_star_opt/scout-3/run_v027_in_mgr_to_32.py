#!/usr/bin/env python3
"""Run 2.5m 1T nice-10 Drop-2 atlas_search from v027_75c_in_mgr_room.m64 (55,479f, INSIDE MGR ROOM, 75c, +691f ahead!) -> 32* @ 26.1!"""
import json
import os
import shutil
import subprocess
import time

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_in_mgr_to_32")
SEED = os.path.join(OUT_TOOL, "v027_75c_in_mgr_room.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_in_mgr_to_32.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

# Use exact same clean atlas as v027_mgr_active_to_32 (Door::Enter excluded so Mario stays INSIDE the MGR room!)
d = json.load(open(os.path.join(OUT_TOOL, "atlas_v027_mgr_active_to_32.json")))
for ch in d["atlas"]["children"]:
    if ch.get("name") == "Course_BBH":
        # Give huge bonus for being inside MGR room (y < -2000) so 54,276f (y=0) cells NEVER starve MGR!
        ch["params"]["progress"] = {
            "kind": "thresholds",
            "steps": [
                {"max_y": -2000.0, "bonus": 110}
            ]
        }
with open(ATLAS, "w") as f:
    json.dump(d, f, indent=2)

shutil.rmtree(OUT_RUN, ignore_errors=True)
os.makedirs(OUT_RUN, exist_ok=True)
best_m64 = os.path.join(OUT_RUN, "best.m64")

env = dict(os.environ)
env["RAYON_NUM_THREADS"] = "1"
env["OSS_SAVE_BUDGET_MB"] = "256"
env["OSS_MAX_SAVE_MB"] = "256"
env["OSS_ROM"] = JP_ROM
env["OSS_TRIAL_GOAL"] = "stars:32@26.1"
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "2.50", "1",
    "--seed", SEED,
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print("Launching v027_in_mgr_to_32 (2.5m 1T nice-10 Drop-2 from 55,479f INSIDE MGR ROOM -> stars:32@26.1)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=220)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
st = json.load(open(os.path.join(OUT_RUN, "stats.json")))
print("cells:", st.get("cells"), "frames:", st.get("frames"))
print("groups:", [(g["name"], g["cells"], g["best_frames"]) for g in st.get("groups", [])])
ga = st.get("ga", {})
print("ga:", {k: ga.get(k) for k in ("expansions", "added", "improved", "succ", "met")})
for k, v in sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))[:10]:
    print(f"  {k:26s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} add={v.get('added',0):4d} f={v.get('frames',0):8d}")
if os.path.exists(best_m64):
    n_out = (os.path.getsize(best_m64) - 1024) // 4
    saved = 57304 - n_out
    print(f"best.m64: {n_out}f (vs chain/v027 57304f: SAVED={saved:+d}f, new_delta={4317 - saved:+d}f)")
