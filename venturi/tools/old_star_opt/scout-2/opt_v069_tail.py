#!/usr/bin/env python3
"""Optimize #15 V069 TTM:S2 (+189f -> NEGATIVE ~-30f, saving ~220f!) from s=755 (-38f ahead of US, holding Ukiki right at the cage!)."""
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
    hdr, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v068.m64"))
    _, jp_v69 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    us_start, us_end = 86142, 87323
    us_dur = us_end - us_start
    old_dur = len(jp_v69) - len(jp_prev)

    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in jp_prev: jg.step_game(p)
    sj.refresh_base()
    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:us_start]: ug.step_game(p)
    su.refresh_base()

    # Step Lockstep cleanly to s=755 (-38f AHEAD of US, holding Ukiki right at (2684, 1536, 436)!)
    sess = jc.LockstepSession(ug, us_start, jg, us_pads, jp_gen=jp_gen)
    for _ in range(755):
        sess.step_once()
    seed_pads = list(jp_prev) + list(sess.jp_pads)
    n_seed = len(seed_pads)
    seed_m64 = os.path.join(WORK, "seed_v069_s755_ukiki.m64")
    jc.save_m64(seed_m64, hdr, seed_pads)
    print(f"Saved {seed_m64} ({n_seed}f, dur_so_far={len(sess.jp_pads)}f vs US {sess.u_idx-us_start}f = {len(sess.jp_pads)-(sess.u_idx-us_start):+d}f!) pos={tuple(round(v,1) for v in sj.pos)} act={hex(sj.action)}")

    # Build focused V069 cage + death-exit atlas (using Course_TTM + Upstairs_74to118!)
    d = json.load(open(STAR120))
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_TTM", "Upstairs_74to118"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] == "Course_TTM":
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
            c["params"]["key_holding"] = True
            c["params"]["directive_rules"] = []
            c["params"]["directive_weights"] = {
                "Star::Collect": 80.0,
                "Mission::ReachStar": 35.0,
                "Tech::FastExit": 50.0,
                "Npc::Talk": 40.0,
                "Object::Grab": 20.0,
                "RedCoin::Next": 0.0,
                "Coins::ClusterTour": 0.0,
                "Coins::Reach100": 0.0,
            }
        elif c["name"] == "Upstairs_74to118":
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
            c["params"]["stage_bonus"] = 250
    atlas_p = os.path.join(WORK, "atlas_v069_cage.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    run_dir = os.path.join(OUT_DIR, "work_v069_cage")
    shutil.rmtree(run_dir, ignore_errors=True)
    os.makedirs(run_dir, exist_ok=True)
    best_m64 = os.path.join(run_dir, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OSS_TRIAL_GOAL"] = "stars:71@6.2"
    cmd = ["nice", "-n", "10", ATLAS_BIN, atlas_p, "0.65", "1", "--mode", "explore", "--seed", seed_m64, "--out", run_dir, "--export-m64", best_m64]
    print(f"Running 39s 1T atlas_search for V069 Ukiki cage + death-exit from f={n_seed}...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=110)
    print(f"Done in {time.time()-t0:.1f}s rc={proc.returncode}")
    for ln in proc.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported")):
            print(" ", ln.strip())

    assert os.path.exists(best_m64), "best.m64 not created!"
    _, raw_out = jc.load_m64(best_m64)

    # Trim to exact first L6 A2 frame (0x1926 or 0x1928) with 71 stars!
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    trim_len = None
    for i, p in enumerate(raw_out):
        g.step_game(p)
        if i >= n_seed and s.level == 6 and s.area == 2 and s.stars == 71:
            trim_len = i + 1
            break
    assert trim_len is not None, "Did not exit to L6A2 with 71 stars!"
    final_m64 = os.path.join(OUT_DIR, "v069_opt.m64")
    jc.save_m64(final_m64, hdr, raw_out[:trim_len])

    # Continuous Frame-0 verification!
    vhdr, vpads = jc.load_m64(final_m64)
    crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
    cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
    g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
    for p in vpads: g2.step_game(p)
    s2.refresh_base()
    ttm_mask = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
    ttm_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (ttm_mask >> i) & 1]
    new_dur = len(vpads) - len(jp_prev)
    print(f"\n[VERIFIED #15 V069] {final_m64}")
    print(f"  frames={len(vpads)} crc={hex(crc)} cc={hex(cc)}")
    print(f"  old_dur={old_dur}f (+{old_dur-us_dur}f) -> new_dur={new_dur}f ({new_dur-us_dur:+d}f) | SAVED={old_dur-new_dur}f!")
    print(f"  end: L{s2.level}A{s2.area} stars={s2.stars} ttm_stars={ttm_stars} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} rng={hex(s2.rng)}")
    assert crc == 0x4EAA3D0E and cc == 0x004A
    assert s2.stars == 71 and s2.level == 6 and s2.area == 2 and "S2" in ttm_stars

if __name__ == "__main__":
    main()
