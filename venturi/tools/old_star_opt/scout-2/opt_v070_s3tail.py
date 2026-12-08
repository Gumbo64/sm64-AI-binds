#!/usr/bin/env python3
"""Save w=1f post-100c seed (s=2428, 72*, S3 already spawned at (-3250,-2500,-3700)) and run 30s 1T atlas_search -> S3 + L6 A2 exit!"""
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
from sm64_binds import SM64GameGenerator, GamePad

def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    _, jp_v70 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v070.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in jp_prev: jg.step_game(p)
    hub_pads = list(jp_v70[len(jp_prev):125399])
    used_h = []
    for p in (hub_pads[:155] + [GamePad(0, 0, 0)] + hub_pads[155:]):
        jg.step_game(p); used_h.append(p)
        if sj.level == 36 and sj.area == 1: break
    sj.refresh_base()

    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:87566]: ug.step_game(p)
    su.refresh_base()

    sess = jc.LockstepSession(ug, 87566, jg, us_pads, jp_gen=jp_gen)
    for step in range(2440):
        sess.step_once()
        if sj.stars >= 72 and sj.action == 0x0C400201 and sj.time_stop == 0:
            break
    seed_pads = list(jp_prev) + used_h + list(sess.jp_pads)
    n_seed = len(seed_pads)
    seed_m64 = os.path.join(WORK, "seed_v070_post100c.m64")
    jc.save_m64(seed_m64, hdr, seed_pads)
    print(f"Saved {seed_m64} ({n_seed}f, dur_so_far={n_seed-len(jp_prev)}f) L{sj.level}A{sj.area} st={sj.stars} c={sj.coins} rc={sj.red_coins} pos={tuple(round(v,1) for v in sj.pos)}")

    # Build minimal fast atlas focused ONLY on grabbing S3 (-3250,-2500,-3700) -> L6 A2!
    d = json.load(open(STAR120))
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_TTM", "Upstairs_74to118"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] == "Course_TTM":
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
            c["params"]["directive_rules"] = []
            c["params"]["directive_weights"] = {
                "Star::Collect": 80.0,
                "Mission::ReachRedCoinStar": 40.0,
                "Mission::ReachStar": 0.0,
                "RedCoin::Next": 0.0,
                "Coins::ClusterTour": 0.0,
                "Coins::Reach100": 0.0,
            }
        elif c["name"] == "Upstairs_74to118":
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
            c["params"]["stage_bonus"] = 200
    atlas_p = os.path.join(WORK, "atlas_v070_s3tail.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    run_dir = os.path.join(OUT_DIR, "work_v070_s3tail")
    shutil.rmtree(run_dir, ignore_errors=True)
    os.makedirs(run_dir, exist_ok=True)
    best_m64 = os.path.join(run_dir, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OSS_TRIAL_GOAL"] = "stars:73@6.2"
    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_p, "0.50", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", run_dir,
        "--export-m64", best_m64,
    ]
    print(f"Running 30s 1T atlas_search for S3 tail from f={n_seed}...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)
    print(f"Done in {time.time()-t0:.1f}s rc={proc.returncode}")
    for ln in proc.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported", "best=")):
            print(" ", ln.strip())

    # Continuously verify best_m64 from Frame 0 on JP ROM!
    assert os.path.exists(best_m64), "best.m64 not created!"
    _, out_pads = jc.load_m64(best_m64)
    # Re-save with exact JP header (0x4EAA3D0E / 0x004A) from hdr!
    final_m64 = os.path.join(OUT_DIR, "v070_opt.m64")
    jc.save_m64(final_m64, hdr, out_pads)

    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in out_pads: g.step_game(p)
    s.refresh_base()
    ttm_mask = jc.read_u16(s.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
    ttm_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (ttm_mask >> i) & 1]
    old_dur = len(jp_v70) - len(jp_prev)
    new_dur = len(out_pads) - len(jp_prev)
    us_dur = 90117 - 87323
    print(f"\n[VERIFIED V070] {final_m64}")
    print(f"  frames={len(out_pads)} | old_dur={old_dur}f (+{old_dur-us_dur}f) -> new_dur={new_dur}f ({new_dur-us_dur:+d}f) | SAVED={old_dur-new_dur}f!")
    print(f"  end: L{s.level}A{s.area} stars={s.stars} ttm_stars={ttm_stars} pos={tuple(round(v,1) for v in s.pos)} act={hex(s.action)} rng={hex(s.rng)}")
    assert s.stars == 73 and s.level == 6 and s.area == 2 and "S3" in ttm_stars and "100c" in ttm_stars

if __name__ == "__main__":
    main()
