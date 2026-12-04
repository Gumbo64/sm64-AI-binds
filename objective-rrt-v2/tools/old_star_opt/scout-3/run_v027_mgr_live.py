#!/usr/bin/env python3
"""Walk 45f from 54,895f toward bhvMerryGoRoundBooManager (-1100,-2560,1100) to trigger mgr_act=1 + live Boo spawn,
   then run a focused 2.0m 1T atlas_search straight to 100c + S2 + Courtyard exit!"""
import json
import math
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
OUT_RUN = os.path.join(OBRRT, "runs/old_star_opt/scout-3/v027_mgr_live")
IN_SEED = os.path.join(OUT_TOOL, "v027_mgr_81c_54895.m64")
ACT_SEED = os.path.join(OUT_TOOL, "v027_mgr_81c_active.m64")
ATLAS = os.path.join(OUT_TOOL, "atlas_v027_mgr_live.json")
JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr, pads = C.load_m64(IN_SEED)
g = jp_gen.create_game()
sj = C.FastState(g, C.JP)
for p in pads:
    g.step_game(p)

# Walk toward (-1100, -2560, 1100) using camera yaw until mgr_act==1 and a Merry-Go-Round Boo spawns!
out = list(pads)
for k in range(180):
    tx, tz = -1100.0, 1100.0
    dx, dz = tx - sj.pos[0], tz - sj.pos[2]
    cam_yaw = C.read_i16(sj.base, C.JP["gCamera"] + 0x76) if "gCamera" in C.JP else 0
    # Compute camera-relative stick toward (tx, tz)
    # In SM64, target world yaw = atan2(dx, dz); camera yaw = cam_yaw (s16)
    want_ang = math.atan2(dx, dz)
    cam_ang = cam_yaw * (2.0 * math.pi / 65536.0)
    rel = want_ang - cam_ang
    # stick_x = -sin(rel)*127? Let's verify sign: in SM64 yaw=0 is +z, cam_yaw=0 looks toward -z (camera behind Mario at +z)
    # Wait: let's just steer using Mario's own yaw / simple proportional or check cam_yaw!
    sx = int(max(-127, min(127, round(-math.sin(rel) * 127))))
    sy = int(max(-127, min(127, round(-math.cos(rel) * 127))))
    p = GamePad(0, sx, sy)
    g.step_game(p)
    out.append(p)
    objs = C.scan_jp_objects(sj)
    boos = [o for o in objs if o["bhv"] == 0x007f7410 and o["action"] != 3]
    mgr = [o for o in objs if o["bhv"] == 0x007f72a0]
    if k % 20 == 0 or boos:
        print(f"  +{k:3d}f: pos=({sj.pos[0]:6.0f},{sj.pos[1]:6.0f},{sj.pos[2]:6.0f}) c={sj.coins} mgr_act={mgr[0]['action'] if mgr else -1} live_boos={len(boos)}")
    if boos:
        print(f"  >>> LIVE MERRY-GO-ROUND BOO SPAWNED AT f={len(out)}! pos={boos[0]['pos']} act={boos[0]['action']}")
        break

C.save_m64(ACT_SEED, hdr, out)

# Build focused Merry-Go-Round atlas (restrict Boos facet to bhvMerryGoRoundBoo + add BigBoo + coins!)
d = json.load(open(os.path.join(OUT_TOOL, "atlas_v027_mgr.json")))
for ch in d["atlas"]["children"]:
    if ch.get("name") == "Course_BBH":
        ch["params"]["grid_log2"] = 8
        ch["params"]["y_grid_log2"] = 8
        # Replace children with clean Merry-Go-Round facets
        ch["children"] = [
            {
                "kind": "ObjectCount",
                "name": "MGRBoos",
                "params": {"bhv": ["bhvMerryGoRoundBoo"], "max_count": 6}
            },
            {
                "kind": "BigBooHit",
                "name": "BBHBigBoo",
                "params": {"max_dist": 2000}
            },
            {
                "kind": "StarCollect",
                "name": "BBHStar",
                "params": {"step": 400, "max_dist": 1600, "emit_pos": False}
            },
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
env["OSS_ROM"] = JP_ROM
env["OSS_TRIAL_FROM"] = str(len(out))
env["OSS_TRIAL_GOAL"] = "stars:32@26.1"
env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

cmd = [
    "nice", "-n", "10",
    os.path.join(OBRRT, "target/release/atlas_search"),
    ATLAS, "2.50", "1",
    "--mode", "explore",
    "--seed", ACT_SEED,
    "--out", OUT_RUN,
    "--export-m64", best_m64,
]
print(f"Launching v027_mgr_live (1T nice-10, 2.5m from {len(out)}f with live MGR Boo)...", flush=True)
t0 = time.time()
proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=220)
dt = time.time() - t0
print(f"Done in {dt:.1f}s rc={proc.returncode}")
if os.path.exists(os.path.join(OUT_RUN, "stats.json")):
    st = json.load(open(os.path.join(OUT_RUN, "stats.json")))
    print("cells:", st.get("cells"), "frames:", st.get("frames"))
    print("groups:", [(g["name"], g["cells"], g["best_frames"]) for g in st.get("groups", [])])
    ga = st.get("ga", {})
    print("ga:", {k: ga.get(k) for k in ("expansions", "added", "improved", "succ", "met")})
    for k, v in sorted(ga.get("kinds", {}).items(), key=lambda kv: -kv[1].get("frames", 0))[:10]:
        print(f"  {k:26s}: tried={v.get('tried',0):4d} succ={v.get('succ',0):3d} met={v.get('met',0):3d} add={v.get('added',0):4d} f={v.get('frames',0):8d}")
    cells = [json.loads(l) for l in open(os.path.join(OUT_RUN, "cells.jsonl"))]
    after = [c for c in cells if c["frames"] >= len(out)]
    cp = {}; st_h = {}
    for c in after:
        for oid, fid, val in c["key"]:
            if oid == 0 and fid == 2: st_h[val] = st_h.get(val, 0) + 1
            if oid == 5 and fid == 9: cp[val] = cp.get(val, 0) + 1
    print(f"after={len(after)}, stars={sorted(st_h.items())}, coins={sorted(cp.items())}")
if os.path.exists(best_m64):
    n_out = (os.path.getsize(best_m64) - 1024) // 4
    saved = 57304 - n_out
    print(f"best.m64: {n_out}f (old=57304f, SAVED={saved:+d}f, new_delta={4317 - saved:+d}f)")
