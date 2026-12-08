#!/usr/bin/env python3
"""Polish Pass #2 on #12 V040 CotMC:S1 (75118f -> ~75085-75095f!) using 1T nice -n 10 --mode speedup --guide-m64."""
import json, os, shutil, struct, subprocess, sys, time

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
ATLAS_BIN = os.path.join(OBRRT_ROOT, "target/release/atlas_search")

sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator


def main():
    atlas_json = os.path.join(OUT_TOOLS, "atlas_v040.json")
    load_m64 = os.path.join(OUT_RUNS, "v040_cotmc_s1_verified.m64")
    work_dir = os.path.join(OUT_RUNS, "v040_polish2")
    shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    best_m64 = os.path.join(work_dir, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_SPEED_FROM"] = "74700"
    env["OSS_SPEED_TO"] = "75118"
    env["OSS_SPEED_EXPLORE"] = "0.45"
    env["OSS_SELECT"] = "route"
    env["OSS_TRIAL_FROM"] = "74700"
    env["OSS_TRIAL_GOAL"] = "stars:44@6.3"
    env["OBRRT_GEO"] = "1"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_json, "2.00", "2",
        "--mode", "speedup",
        "--rom", C.JP_ROM,
        "--load-m64", load_m64,
        "--guide-m64", C.US_M64,
        "--guide-rom", C.US_ROM,
        "--guide-from", "54390",
        "--guide-to", "54773",
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print("Running 1T nice -n 10 Polish Pass #2 on V040 (120s, OSS_SELECT=route)...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=240)
    dt = time.time() - t0
    print(f"Done in {dt:.1f}s rc={proc.returncode}", flush=True)
    if proc.returncode != 0:
        print("STDERR:", proc.stderr[-800:], flush=True)
    for ln in (proc.stdout or "").splitlines()[-14:]:
        print("  ", ln, flush=True)

    if not os.path.exists(best_m64):
        print("No best.m64 exported!", flush=True)
        return

    hdr39, pads39 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v039.m64"))
    _, cur_best = C.load_m64(load_m64)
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

    if s.stars == 44 and cotmc_bit and metal_ok and (s.level, s.area) == (6, 3) and first_l6a3 < len(cur_best):
        C.save_m64(load_m64, hdr39, pads[:first_l6a3])
        print(f"*** V040 POLISH #2 IMPROVED!! {len(cur_best)}f -> {first_l6a3}f (SAVED {75203 - first_l6a3}f total vs old 75203f! visit={new_visit}f vs US 702f = {new_visit - 702:+d}f) ***", flush=True)
    else:
        print(f"Kept existing {len(cur_best)}f (candidate={first_l6a3}f)", flush=True)


if __name__ == "__main__":
    main()
