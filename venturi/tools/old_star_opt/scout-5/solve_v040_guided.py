#!/usr/bin/env python3
"""Run 1T nice -n 10 --mode speedup --guide-m64 (Drop 1 #174!) on #12 V040 CotMC:S1!
Loads our clockwise v040_clockwise_seed.m64 (75202f) and guides it onto US 7310M rel=319..702
(54390..54773) from post-DIALOG_011 (74700f) -> automatic cross-game segment grafting -> L6A3!"""
import json, os, shutil, subprocess, sys, time

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
ATLAS_BIN = os.path.join(OBRRT_ROOT, "target/release/atlas_search")

sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator


def main():
    atlas_json = os.path.join(OUT_TOOLS, "atlas_v040.json")
    load_m64 = os.path.join(OUT_TOOLS, "v040_clockwise_seed.m64")
    work_dir = os.path.join(OUT_RUNS, "v040_guided_speedup")
    shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    best_m64 = os.path.join(work_dir, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_SPEED_FROM"] = "74700"
    env["OSS_SPEED_TO"] = "75202"
    env["OSS_SPEED_EXPLORE"] = "0.40"
    env["OSS_TRIAL_FROM"] = "74700"
    env["OSS_TRIAL_GOAL"] = "stars:44@6.3"
    env["OBRRT_GEO"] = "1"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_json, "1.50", "1",
        "--mode", "speedup",
        "--rom", C.JP_ROM,
        "--load-m64", load_m64,
        "--guide-m64", C.US_M64,
        "--guide-rom", C.US_ROM,
        "--guide-from", "54385",
        "--guide-to", "54773",
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print("Running 1T nice -n 10 --mode speedup --guide-m64 on V040 (90s)...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=220)
    dt = time.time() - t0
    print(f"Done in {dt:.1f}s rc={proc.returncode}", flush=True)
    if proc.returncode != 0:
        print("STDERR:", proc.stderr[-800:], flush=True)
    for ln in (proc.stdout or "").splitlines()[-18:]:
        print("  ", ln, flush=True)

    if not os.path.exists(best_m64):
        print("No best.m64 exported!", flush=True)
        return

    # Full continuous Frame-0 JP WASM verification + exact first L6A3 frame trim!
    hdr39, pads39 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v039.m64"))
    _, pads = C.load_m64(best_m64)
    if pads[:len(pads39)] != pads39:
        print("ERROR: prefix mismatch vs v039!", flush=True)
        return

    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    first_l6a3 = None
    rc_frames = []
    star_frame = None
    prev_rc = 0
    prev_st = 0
    for i, p in enumerate(pads):
        g.step_game(p)
        if i >= len(pads39):
            if s.red_coins > prev_rc:
                prev_rc = s.red_coins
                rc_frames.append((i + 1 - len(pads39), prev_rc, tuple(round(v) for v in s.pos)))
            if s.stars > prev_st and prev_st == 43:
                star_frame = i + 1 - len(pads39)
            if s.stars >= 44 and s.level == 6 and s.area == 3 and first_l6a3 is None:
                first_l6a3 = i + 1
                break
        prev_st = s.stars

    if first_l6a3 is None:
        print(f"FAILED: end lvl={s.level}.{s.area} st={s.stars} rc={s.red_coins}", flush=True)
        return

    cotmc_bit = bool(s.course_stars[19] & 1)
    metal_ok = bool(s.save_flags & 0x04)
    new_visit = first_l6a3 - len(pads39)
    print(f"\nFRAME-0 VERIFIED: total={first_l6a3}f (visit={new_visit}f, star@{star_frame}f) lvl={s.level}.{s.area} st={s.stars} CotMC:S1={cotmc_bit} metal={metal_ok} sf=0x{s.save_flags:x} act=0x{s.action:x} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) rng=0x{s.rng:04x}", flush=True)
    print(f"RCs: {rc_frames}", flush=True)

    if s.stars == 44 and cotmc_bit and metal_ok and (s.level, s.area) == (6, 3):
        out_path = os.path.join(OUT_RUNS, "v040_cotmc_s1_verified.m64")
        C.save_m64(out_path, hdr39, pads[:first_l6a3])
        old_total = 75203
        us_dur = 702
        print(f"*** V040 GUIDED WIN SAVED: {out_path} | total={first_l6a3}f (old={old_total}f, SAVED {old_total - first_l6a3}f!) | visit={new_visit}f vs US {us_dur}f (delta={new_visit - us_dur:+d}f) ***", flush=True)


if __name__ == "__main__":
    main()
