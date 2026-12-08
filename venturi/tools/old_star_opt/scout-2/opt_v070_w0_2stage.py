#!/usr/bin/env python3
"""2-Stage V070 w=0f (single cutscene!) solver:
Stage A (25s 1T): from seed_v070_w0_c99.m64 (f=127711, 71*, c=99, rc=8, S3 already spawned),
  reach 72* (100c collected, post-dance controllable in L36A1) as fast as possible!
Stage B (40s 1T): from Stage A's 72* seed, dive downhill to S3 (-3250,-2500,-3700) and exit to L6A2 (73*)!
"""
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
from sm64_binds import SM64GameGenerator

def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    _, jp_v70 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v070.m64"))
    seed_m64 = os.path.join(WORK, "seed_v070_w0_c99.m64")
    _, seed_pads = jc.load_m64(seed_m64)
    n_seed = len(seed_pads)
    print(f"Loaded w=0 c=99 seed: {n_seed}f (dur={n_seed-len(jp_prev)}f)")

    # --- STAGE A: Reach 72* (100c!) as fast as possible ---
    d = json.load(open(STAR120))
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_TTM"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] == "Course_TTM":
            c["params"]["min_stars"] = 71
            c["params"]["max_stars"] = 72
            c["params"]["require_100c_first"] = True
            c["params"]["key_coins"] = True
            c["params"]["coin_step"] = 1
            c["params"]["directive_weights"] = {}
            c["params"]["directive_rules"] = [
                {"has_100c": False, "max_coins": 99, "weights": {
                    "Coin::Collect": 60.0, "Coins::Reach100": 80.0, "Coins::Spawn100NearStar": 60.0,
                    "Bobomb::Throw": 40.0, "Enemy::Defeat": 40.0, "Star::Collect": 0.0, "Mission::ReachRedCoinStar": 0.0
                }},
                {"has_100c": False, "min_coins": 100, "weights": {
                    "Star::Collect": 100.0, "Mission::ReachRedCoinStar": 0.0
                }},
            ]
    atlas_a = os.path.join(WORK, "atlas_v070_w0_stageA.json")
    json.dump(d, open(atlas_a, "w"), indent=2)

    run_a = os.path.join(OUT_DIR, "work_v070_w0_stageA")
    shutil.rmtree(run_a, ignore_errors=True)
    os.makedirs(run_a, exist_ok=True)
    best_a = os.path.join(run_a, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OSS_TRIAL_GOAL"] = "stars:72@36.1"

    cmd_a = ["nice", "-n", "10", ATLAS_BIN, atlas_a, "0.40", "1", "--mode", "explore", "--seed", seed_m64, "--out", run_a, "--export-m64", best_a]
    print("Stage A (24s 1T): collecting 100c -> 72*@36.1 ...", flush=True)
    t0 = time.time()
    pa = subprocess.run(cmd_a, cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)
    print(f"Stage A done in {time.time()-t0:.1f}s rc={pa.returncode}")
    for ln in pa.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported")):
            print(" ", ln.strip())

    assert os.path.exists(best_a), "Stage A did not export best.m64!"
    _, pads_a = jc.load_m64(best_a)
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    first_72 = None
    ctrl_72 = None
    for i, p in enumerate(pads_a):
        g.step_game(p)
        if i >= n_seed and s.stars == 72:
            if first_72 is None:
                first_72 = i + 1
            if s.action == 0x0C400201 and s.time_stop == 0:
                ctrl_72 = i + 1
                break
    s.refresh_base()
    ttm_mask = jc.read_u16(s.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
    ttm_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (ttm_mask >> i) & 1]
    print(f"Stage A result: len={len(pads_a)} first_72={first_72} ctrl_72={ctrl_72} L{s.level}A{s.area} st={s.stars} c={s.coins} ttm_stars={ttm_stars} pos={tuple(round(v,1) for v in s.pos)} act={hex(s.action)}")
    assert "100c" in ttm_stars and "S3" not in ttm_stars, f"Unexpected ttm_stars: {ttm_stars}"

    # Advance through 100c dance with neutral/A mash if not yet controllable
    seed_b_pads = list(pads_a[:ctrl_72]) if ctrl_72 else list(pads_a)
    if not ctrl_72:
        from sm64_binds import GamePad
        for k in range(180):
            pad = GamePad(0, 0, 0x8000 if (k % 2 == 0) else 0)
            g.step_game(pad); seed_b_pads.append(pad)
            if s.action == 0x0C400201 and s.time_stop == 0:
                break
        print(f"After 100c dance mash: len={len(seed_b_pads)} act={hex(s.action)} pos={tuple(round(v,1) for v in s.pos)}")

    seed_b = os.path.join(WORK, "seed_v070_w0_post100c.m64")
    jc.save_m64(seed_b, hdr, seed_b_pads)
    n_seed_b = len(seed_b_pads)
    print(f"Saved Stage B seed: {seed_b} ({n_seed_b}f vs w=1f's 127958f => {127958 - n_seed_b:+d}f ahead!!)")

    # --- STAGE B: Dive downhill to S3 (-3250,-2500,-3700) -> L6A2 (73*)! ---
    d2 = json.load(open(STAR120))
    keep2 = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_TTM", "Upstairs_74to118"}
    d2["atlas"]["children"] = [c for c in d2["atlas"]["children"] if c["name"] in keep2]
    for c in d2["atlas"]["children"]:
        if c["name"] == "Course_TTM":
            c["params"]["min_stars"] = 72
            c["params"]["max_stars"] = 73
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
            c["params"]["min_stars"] = 73
            c["params"]["max_stars"] = 73
            c["params"]["stage_bonus"] = 200
    atlas_b = os.path.join(WORK, "atlas_v070_w0_stageB.json")
    json.dump(d2, open(atlas_b, "w"), indent=2)

    run_b = os.path.join(OUT_DIR, "work_v070_w0_stageB")
    shutil.rmtree(run_b, ignore_errors=True)
    os.makedirs(run_b, exist_ok=True)
    best_b = os.path.join(run_b, "best.m64")

    env["OSS_TRIAL_FROM"] = str(n_seed_b)
    env["OSS_TRIAL_GOAL"] = "stars:73@6.2"
    cmd_b = ["nice", "-n", "10", ATLAS_BIN, atlas_b, "0.75", "1", "--mode", "explore", "--seed", seed_b, "--out", run_b, "--export-m64", best_b]
    print("Stage B (45s 1T): diving to S3 -> L6A2 (73*) ...", flush=True)
    t1 = time.time()
    pb = subprocess.run(cmd_b, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    print(f"Stage B done in {time.time()-t1:.1f}s rc={pb.returncode}")
    for ln in pb.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported")):
            print(" ", ln.strip())

    assert os.path.exists(best_b), "Stage B did not export best.m64!"
    _, raw_out = jc.load_m64(best_b)
    g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
    trim_len = None
    for i, p in enumerate(raw_out):
        g2.step_game(p)
        if i >= n_seed_b and s2.level == 6 and s2.area == 2 and s2.stars == 73:
            trim_len = i + 1; break
    assert trim_len is not None, "Stage B did not reach 73*@6.2!"
    s2.refresh_base()
    m2 = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
    stars2 = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (m2 >> i) & 1]
    assert "S3" in stars2 and "100c" in stars2
    prefix_same = all(raw_out[i] == jp_prev[i] for i in range(len(jp_prev)))
    assert prefix_same, "Prefix mismatch!"

    us_dur = 90117 - 87323
    old_dur = len(jp_v70) - len(jp_prev)
    new_dur = trim_len - len(jp_prev)
    print(f"\n[STAGE B RESULT] frames={trim_len} dur={new_dur}f ({new_dur-us_dur:+d}f, SAVED {old_dur-new_dur}f vs chain!) ttm_stars={stars2}")

    cur_p = os.path.join(OUT_DIR, "v070_opt.m64")
    cur_len = (os.path.getsize(cur_p) - 1024) // 4 if os.path.exists(cur_p) else 999999999
    if trim_len < cur_len:
        jc.save_m64(cur_p, hdr, raw_out[:trim_len])
        vhdr, vpads = jc.load_m64(cur_p)
        crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
        cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
        g3 = jp_gen.create_game(); s3 = jc.FastState(g3, jc.JP)
        for p in vpads: g3.step_game(p)
        s3.refresh_base()
        m3 = jc.read_u16(s3.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
        stars3 = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (m3 >> i) & 1]
        assert crc == 0x4EAA3D0E and cc == 0x004A
        assert s3.stars == 73 and s3.level == 6 and s3.area == 2 and "S3" in stars3 and "100c" in stars3
        print(f"[UPGRADED & VERIFIED #9 V070!] {cur_p}: +{old_dur-us_dur}f -> {new_dur-us_dur:+d}f (SAVED {old_dur-new_dur}f!) end=L{s3.level}A{s3.area} st={s3.stars} ttm_stars={stars3} pos={tuple(round(v,1) for v in s3.pos)} act={hex(s3.action)} rng={hex(s3.rng)}")

if __name__ == "__main__":
    main()
