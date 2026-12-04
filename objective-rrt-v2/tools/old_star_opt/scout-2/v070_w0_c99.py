#!/usr/bin/env python3
"""Test w=0f (even gt, c=99 at s=2210, ONLY 1 cutscene!) + 0f hub RNG toggles for s=2214 clone OR 30s 1T atlas_search from s=2312 (c=99, rc=8) -> 100c -> S3!"""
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
    hub_pads = list(jp_v70[len(jp_prev):125399])  # w=0f (293f)
    for p in hub_pads:
        jg.step_game(p)
    sj.refresh_base()

    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:87566]: ug.step_game(p)
    su.refresh_base()

    # Step Lockstep on w=0f until s=2312 (when S3 spawn cutscene finishes and Mario is controllable at c=99, rc=8!)
    sess = jc.LockstepSession(ug, 87566, jg, us_pads, jp_gen=jp_gen)
    for step in range(2335):
        sess.step_once()
        if step >= 2220 and sj.time_stop == 0 and sj.action in (0x442, 0x0C400201, 0x04000440, 0x8000234):
            break
    print(f"w=0f post-S3-cutscene: step={step} jp_course={len(sess.jp_pads)}f total_so_far={len(hub_pads)+len(sess.jp_pads)}f st={sj.stars} c={sj.coins} rc={sj.red_coins} act={hex(sj.action)} pos={tuple(round(v,1) for v in sj.pos)}")

    # Save seed at s=2312 (total_so_far ~ 2605f, 247f EARLIER than w=1f's 2852f!!)
    seed_pads = list(jp_prev) + hub_pads + list(sess.jp_pads)
    n_seed = len(seed_pads)
    seed_m64 = os.path.join(WORK, "seed_v070_w0_c99.m64")
    jc.save_m64(seed_m64, hdr, seed_pads)

    # Run 35s 1T atlas_search from c=99, rc=8 -> grab 1 coin (or Bob-omb coin!) -> 100c (72*) -> S3 (73*) -> L6A2!
    d = json.load(open(STAR120))
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_TTM", "Upstairs_74to118"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] == "Course_TTM":
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
            c["params"]["require_100c_first"] = True
            c["params"]["key_coins"] = True
            c["params"]["coin_step"] = 1
            c["params"]["directive_weights"] = {}
            c["params"]["directive_rules"] = [
                {"has_100c": False, "max_coins": 99, "weights": {
                    "Coin::Collect": 60.0, "Coins::Reach100": 60.0, "Coins::Spawn100NearStar": 60.0,
                    "Bobomb::Throw": 50.0, "Enemy::Defeat": 40.0, "Star::Collect": 0.0, "Mission::ReachRedCoinStar": 0.0
                }},
                {"has_100c": False, "min_coins": 100, "weights": {
                    "Star::Collect": 80.0, "Mission::ReachRedCoinStar": 0.0
                }},
                {"has_100c": True, "weights": {
                    "Star::Collect": 80.0, "Mission::ReachRedCoinStar": 40.0
                }},
            ]
        elif c["name"] == "Upstairs_74to118":
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
            c["params"]["stage_bonus"] = 200
    atlas_p = os.path.join(WORK, "atlas_v070_w0_c99.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    run_dir = os.path.join(OUT_DIR, "work_v070_w0_c99")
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
    cmd = ["nice", "-n", "10", ATLAS_BIN, atlas_p, "0.60", "1", "--mode", "explore", "--seed", seed_m64, "--out", run_dir, "--export-m64", best_m64]
    print(f"Running 36s 1T atlas_search from w=0 c=99 seed f={n_seed}...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=100)
    print(f"Done in {time.time()-t0:.1f}s rc={proc.returncode}")
    for ln in proc.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported")):
            print(" ", ln.strip())

    if os.path.exists(best_m64) and (os.path.getsize(best_m64) - 1024) // 4 > n_seed:
        _, raw_out = jc.load_m64(best_m64)
        g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
        trim_len = None
        for i, p in enumerate(raw_out):
            g.step_game(p)
            if i >= n_seed and s.level == 6 and s.area == 2 and s.stars == 73:
                trim_len = i + 1; break
        if trim_len:
            new_dur = trim_len - len(jp_prev)
            old_dur = len(jp_v70) - len(jp_prev)
            us_dur = 90117 - 87323
            print(f"[w=0 c=99 RESULT] frames={trim_len} dur={new_dur}f (delta={new_dur-us_dur:+d}f, saved={old_dur-new_dur}f vs chain!)")
            cur_best_p = os.path.join(OUT_DIR, "v070_opt.m64")
            cur_len = (os.path.getsize(cur_best_p) - 1024) // 4 if os.path.exists(cur_best_p) else 999999999
            if trim_len < cur_len:
                jc.save_m64(cur_best_p, hdr, raw_out[:trim_len])
                # Verify continuously from Frame 0!
                vhdr, vpads = jc.load_m64(cur_best_p)
                g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
                for p in vpads: g2.step_game(p)
                s2.refresh_base()
                ttm_mask = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
                ttm_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (ttm_mask >> i) & 1]
                print(f"[UPGRADED & VERIFIED #9 V070] {cur_best_p}: frames={len(vpads)} dur={new_dur}f ({new_dur-us_dur:+d}f, SAVED {old_dur-new_dur}f!) ttm_stars={ttm_stars} end=L{s2.level}A{s2.area} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} rng={hex(s2.rng)}")
                assert s2.stars == 73 and s2.level == 6 and s2.area == 2 and "S3" in ttm_stars and "100c" in ttm_stars

if __name__ == "__main__":
    main()
