#!/usr/bin/env python3
"""Eliminate LockstepSession's +126f DIALOG_013 bug on V070, grab S3 (-3250,-2500,-3700) cleanly, exit to L6A2 0x1926, verify Frame-0!"""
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

A_BTN, B_BTN = 0x8000, 0x4000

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

    # Step Lockstep ONLY up to JP grabbing 100c (stars == 72, course_rel=2316)!
    sess = jc.LockstepSession(ug, 87566, jg, us_pads, jp_gen=jp_gen)
    while sj.stars < 72:
        sess.step_once()
    c_pads = list(sess.jp_pads)
    print(f"JP grabbed 100c at course_rel={len(c_pads)} act={hex(sj.action)} ts={hex(sj.time_stop)} pos={tuple(round(v,1) for v in sj.pos)}")

    # Now step JP directly with fast alternating A/B mash until controllable (ACT_IDLE & ts==0)!
    toggle = 0
    for _ in range(250):
        if sj.action in (0x0C400201, 0x04000440) and sj.time_stop == 0:
            break
        btn = A_BTN if (toggle % 2 == 0) else B_BTN
        toggle += 1
        p = GamePad(btn, 0, 0)
        jg.step_game(p)
        c_pads.append(p)
    print(f"JP controllable post-100c at course_rel={len(c_pads)} (total_so_far={len(used_h)+len(c_pads)}f) act={hex(sj.action)} ts={hex(sj.time_stop)} pos={tuple(round(v,1) for v in sj.pos)}")

    # First try replaying our already-found 176f S3 tail from work_v070_s3tail/best.m64!
    seed_pads = list(jp_prev) + used_h + c_pads
    n_seed = len(seed_pads)
    seed_m64 = os.path.join(WORK, "seed_v070_fast_post100c.m64")
    jc.save_m64(seed_m64, hdr, seed_pads)

    # Run a fast 25s 1T atlas_search from this 120f-earlier seed to find the fastest S3 dive!
    atlas_p = os.path.join(WORK, "atlas_v070_s3tail.json")
    run_dir = os.path.join(OUT_DIR, "work_v070_s3tail_fast")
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
        ATLAS_BIN, atlas_p, "0.42", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", run_dir,
        "--export-m64", best_m64,
    ]
    print(f"Running 25s 1T atlas_search for S3 dive from f={n_seed}...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)
    print(f"Done in {time.time()-t0:.1f}s rc={proc.returncode}")

    assert os.path.exists(best_m64), "best.m64 not found!"
    _, raw_out = jc.load_m64(best_m64)

    # Trim to exact first L6 A2 frame (0x1926, matching chain/v070.m64 convention!) and verify continuously from Frame 0!
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    trim_len = None
    for i, p in enumerate(raw_out):
        g.step_game(p)
        if i >= n_seed and s.level == 6 and s.area == 2 and s.stars == 73:
            trim_len = i + 1
            break
    assert trim_len is not None, "Never exited to L6A2 with 73 stars!"
    final_pads = raw_out[:trim_len]
    final_m64 = os.path.join(OUT_DIR, "v070_opt.m64")
    jc.save_m64(final_m64, hdr, final_pads)

    # Continuous Frame-0 WASM verification of saved file!
    vhdr, vpads = jc.load_m64(final_m64)
    crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
    cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
    g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
    for p in vpads: g2.step_game(p)
    s2.refresh_base()
    ttm_mask = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
    ttm_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (ttm_mask >> i) & 1]
    old_dur = len(jp_v70) - len(jp_prev)
    new_dur = len(vpads) - len(jp_prev)
    us_dur = 90117 - 87323
    print(f"\n[VERIFIED #9 V070] {final_m64}")
    print(f"  frames={len(vpads)} crc={hex(crc)} cc={hex(cc)}")
    print(f"  old_dur={old_dur}f (+{old_dur-us_dur}f) -> new_dur={new_dur}f ({new_dur-us_dur:+d}f) | SAVED={old_dur-new_dur}f!")
    print(f"  end: L{s2.level}A{s2.area} stars={s2.stars} ttm_stars={ttm_stars} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} rng={hex(s2.rng)}")
    assert crc == 0x4EAA3D0E and cc == 0x004A
    assert s2.stars == 73 and s2.level == 6 and s2.area == 2 and "S3" in ttm_stars and "100c" in ttm_stars

if __name__ == "__main__":
    main()
