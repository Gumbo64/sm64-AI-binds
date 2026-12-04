#!/usr/bin/env python3
"""Run 60s 1T nice-10 --mode speedup on runs/old_star_opt/scout-3/v075_thi_s2_opt.m64 [130895..131496]
with StitchAnchors right on (-2841.37,-3157.77,5452.56) (Slope BLJ ACT_IDLE!) and (-4114,-3118,6188) peninsula
to crush the 81-frame Goomba wait from +80f down to <= +25f while keeping exact 130895/130895 chain/v074 prefix!"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3")
import jp_core
import solve_v087_wdw_s3 as sv87
import solve_v075_thi_s2 as sv75

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v075_speedup_r1")
SEED = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v075_thi_s2_opt.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v075_speedup.json")
JP_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.jp.z64"

atlas = {
    "name": "v075_thi_s2_speedup",
    "version": "jp",
    "config": {
        "tech": "all",
        "tech_explore": "all,-movement,hyperwalk,blj,safeland,fastexit,bljany",
        "exclude_directives": ["Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait", "Mario::GoToCastle"],
        "directive_weights": {"Star::Collect": 85.0, "Mission::ReachStar": 40.0, "Cannon::Enter": 0.0},
    },
    "atlas": {
        "kind": "Root",
        "name": "Root_v075",
        "params": {"grid_log2": 10},
        "children": [
            {
                "kind": "Stage",
                "name": "THI_ActSel",
                "params": {"level": 13, "area": 2, "min_stars": 77, "grid_log2": 10, "y_grid_log2": 10, "stage_bonus": 10},
                "children": [],
            },
            {
                "kind": "Stage",
                "name": "THI_S2_Course",
                "params": {
                    "level": 13,
                    "area": 1,
                    "min_stars": 77,
                    "max_stars": 78,
                    "grid_log2": 7,
                    "y_grid_log2": 7,
                    "stage_bonus": 40,
                },
                "children": [
                    {
                        "kind": "RngLens",
                        "name": "THI_RidgeStitch",
                        "params": {
                            "level": 13, "area": 1,
                            "center": [-5787.0, -2969.0, 6768.0],
                            "radius": 650.0,
                            "grid_log2": 6,
                            "rng_buckets": 1,
                            "gt_mod": 0,
                            "stitch": {"bridge_frames": 24, "rng_match": "any"},
                        },
                    },
                    {
                        "kind": "RngLens",
                        "name": "THI_PeninsulaStitch",
                        "params": {
                            "level": 13, "area": 1,
                            "center": [-4114.0, -3118.0, 6188.0],
                            "radius": 600.0,
                            "grid_log2": 6,
                            "rng_buckets": 1,
                            "gt_mod": 0,
                            "stitch": {"bridge_frames": 24, "rng_match": "any"},
                        },
                    },
                    {
                        "kind": "RngLens",
                        "name": "THI_BLJSpotStitch",
                        "params": {
                            "level": 13, "area": 1,
                            "center": [-2841.4, -3157.8, 5452.6],
                            "radius": 500.0,
                            "grid_log2": 5,
                            "rng_buckets": 1,
                            "gt_mod": 0,
                            "stitch": {"bridge_frames": 24, "rng_match": "any"},
                        },
                    },
                    {"kind": "StarCollect", "name": "THI_S2_Star", "params": {"max_dist": 1800}},
                ],
            },
            {
                "kind": "Stage",
                "name": "Hub_Exit_78",
                "params": {"level": 6, "area": 2, "min_stars": 78, "grid_log2": 9, "y_grid_log2": 9, "stage_bonus": 350},
                "children": [],
            },
        ],
    },
}

with open(ATLAS, "w") as f:
    json.dump(atlas, f, indent=2)

shutil.rmtree(OUT_RUN, ignore_errors=True)
os.makedirs(OUT_RUN, exist_ok=True)
best_m64 = os.path.join(OUT_RUN, "best.m64")

env = dict(os.environ)
env["RAYON_NUM_THREADS"] = "1"
env["OSS_SAVE_BUDGET_MB"] = "256"
env["OSS_MAX_SAVE_MB"] = "256"
env["OSS_ROM"] = JP_ROM
env["OSS_SPEED_FROM"] = "130938"
env["OSS_SPEED_TO"] = "131496"
env["OSS_CORRIDOR"] = "off"
env["OSS_SPEED_EXPLORE"] = "0.45"
env["OSS_TRIAL_FROM"] = "130938"
env["OSS_TRIAL_GOAL"] = "stars:78@6.2"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "1.00", "42",
    "--mode", "speedup",
    "--rom", JP_ROM,
    "--load-m64", SEED,
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print("Launching V075 1T nice-10 --mode speedup [130938..131496] (60s)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=140)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}", flush=True)
for line in proc.stdout.splitlines()[-20:]:
    print(" ", line, flush=True)

if os.path.exists(best_m64):
    n_out = (os.path.getsize(best_m64) - 1024) // 4
    saved = 131496 - n_out
    print(f"best.m64: {n_out}f (old=131496f, SAVED={saved:+d}f, new_dur={n_out-130895}f, new_delta={n_out-130895-521:+d}f)", flush=True)
    seed_v74 = f"{sv87.CHAIN}/v074.m64"
    v = sv75.verify_v075_frame0(best_m64, seed_v74)
    gen_jp = jp_core.SM64GameGenerator.from_file(JP_ROM)
    _, mp = jp_core.load_m64(best_m64)
    cov = sv75.eval_coverage(gen_jp, mp, v["first_a1"]) if v["passed"] else None
    print(f"VERIFY: {v} cov={cov}", flush=True)
    if v["passed"] and v["visit_dur"] < 601:
        shutil.copy2(best_m64, SEED)
        print(f"*** PROMOTED NEW BEST V075 TO {SEED} (dur={v['visit_dur']}f, delta={v['delta_vs_us_521']:+d}f, cov={cov}) ***", flush=True)
else:
    print("No best.m64! stderr:", proc.stderr[-500:], flush=True)
