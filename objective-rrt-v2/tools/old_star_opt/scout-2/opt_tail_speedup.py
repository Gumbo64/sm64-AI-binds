#!/usr/bin/env python3
"""Batch optimizer for remaining small-delta tail in scout-2's slice: V003 (+42f), V055 (+38f), V026 (+24f), V011 (+23f).
Uses 1T nice -n 10 --mode speedup (OSS_AUTO_SPEED=0, strict prefix >= n_prev, verified Frame-0 JP replay)."""
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2")
ATLAS_BIN = os.path.join(ROOT, "target/release/atlas_search")
STAR120 = os.path.join(ROOT, "oss2/atlases/star120_jp.json")
os.makedirs(OUT_DIR, exist_ok=True)
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator

TARGETS = [
    # (tag, prev_m64, curr_m64, us_start, us_end, exp_stars, hub_area, course_idx_0based, req_star_bit, keep_stages)
    ("v003", "v002.m64", "v003.m64", 6799, 7691, 5, 1, 3, 1, {"Lobby_0to33", "Course_CCM", "Course_CCM_Slide"}),
    ("v055", "v054.m64", "v055.m64", 69044, 70299, 60, 3, 7, 4, {"Basement_33to74", "Course_SSL", "Course_SSL_Pyramid"}),
    ("v026", "v025.m64", "v026.m64", 33396, 34685, 30, 1, 4, 5, {"Lobby_0to33", "CastleGrounds_0to33", "Course_BBH"}),
    ("v011", "v010.m64", "v011.m64", 15456, 16816, 13, 1, 1, 0, {"Lobby_0to33", "Course_WF"}),
]

def run_one(jp_gen, tag, prev_m64, curr_m64, us_start, us_end, exp_stars, hub_area, cs_idx, req_bit, keep_stages, mins=0.75):
    hdr, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain", prev_m64))
    _, jp_curr = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain", curr_m64))
    n_prev = len(jp_prev)
    old_dur = len(jp_curr) - n_prev
    us_dur = us_end - us_start

    d = json.load(open(STAR120))
    d["config"]["tech"] = "all"
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect"} | keep_stages
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] in keep_stages:
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
    atlas_p = os.path.join(WORK, f"atlas_{tag}_speedup.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    run_dir = os.path.join(OUT_DIR, f"work_{tag}_speedup")
    shutil.rmtree(run_dir, ignore_errors=True)
    os.makedirs(run_dir, exist_ok=True)
    best_m64 = os.path.join(run_dir, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_prev)
    env["OSS_SPEED_FROM"] = str(n_prev)
    env["OSS_TRIAL_GOAL"] = f"stars:{exp_stars}@6.{hub_area}"
    env["OSS_AUTO_SPEED"] = "0"
    env["OSS_SPEED_EXPLORE"] = "0.0"
    env["OSS_GA_TARGET"] = "route"
    env["OSS_CORRIDOR"] = "800"
    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_p, f"{mins:.2f}", "1",
        "--mode", "speedup",
        "--load-m64", os.path.join(ROOT, "tools/jp_port/chain", curr_m64),
        "--out", run_dir,
        "--export-m64", best_m64,
    ]
    print(f"\n=== [{tag.upper()}] from={n_prev} old_dur={old_dur}f (+{old_dur-us_dur}f) ({mins*60:.0f}s, 1T) ===", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=140)
    print(f"  Done {time.time()-t0:.1f}s rc={proc.returncode}")
    open(os.path.join(run_dir, "stdout.log"), "w").write(proc.stdout + "\n---STDERR---\n" + proc.stderr)

    if not os.path.exists(best_m64):
        print("  No best.m64 exported")
        return None
    _, raw_out = jc.load_m64(best_m64)
    prefix_same = all(raw_out[i] == jp_prev[i] for i in range(min(n_prev, len(raw_out))))
    if not prefix_same:
        print("  WARNING: prefix changed before n_prev, skipping!")
        return None

    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    trim_len = None
    for i, p in enumerate(raw_out):
        g.step_game(p)
        if i >= n_prev and s.level == 6 and s.area == hub_area and s.stars == exp_stars:
            trim_len = i + 1; break
    if not trim_len:
        print("  Did not exit to hub with expected stars!")
        return None
    s.refresh_base()
    mask = jc.read_u16(s.base, jc.JP["gSaveBuffer"] + 0x0C + cs_idx) & 0xFF
    has_req = bool((mask >> req_bit) & 1)
    new_dur = trim_len - n_prev
    saved = old_dur - new_dur
    print(f"  Candidate: frames={trim_len} old_dur={old_dur}f (+{old_dur-us_dur}f) -> new_dur={new_dur}f ({new_dur-us_dur:+d}f) | SAVED={saved}f | has_req_star={has_req}")
    if saved > 0 and has_req:
        final_m64 = os.path.join(OUT_DIR, f"{tag}_opt.m64")
        jc.save_m64(final_m64, hdr, raw_out[:trim_len])
        # Frame-0 continuous verify!
        vhdr, vpads = jc.load_m64(final_m64)
        crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
        cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
        g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
        for p in vpads: g2.step_game(p)
        s2.refresh_base()
        mask2 = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + cs_idx) & 0xFF
        assert crc == 0x4EAA3D0E and cc == 0x004A
        assert s2.stars == exp_stars and s2.level == 6 and s2.area == hub_area and ((mask2 >> req_bit) & 1)
        print(f"  [VERIFIED {tag.upper()}] {final_m64} | +{old_dur-us_dur}f -> {new_dur-us_dur:+d}f (SAVED {saved}f!) end=L{s2.level}A{s2.area} st={s2.stars} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} rng={hex(s2.rng)}")
        return (tag, old_dur - us_dur, new_dur - us_dur, saved, final_m64)
    return None

if __name__ == "__main__":
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    for t in TARGETS:
        run_one(jp_gen, *t)
