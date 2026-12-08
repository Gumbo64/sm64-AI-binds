#!/usr/bin/env python3
"""Run 60s 1T nice -n 10 atlas_search --mode speedup on v023_opt_v2.m64 from f=43963 (Big Boo Hit #3 + 2F climb -> stars:27@26.1)!"""
import json, os, subprocess, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as C
from sm64_binds import SM64GameGenerator

def main():
    work_dir = f"{BASE}/runs/old_star_opt/scout-2/v023_speedup_work"
    os.makedirs(work_dir, exist_ok=True)
    atlas_json = os.path.join(work_dir, "atlas.json")
    best_m64 = os.path.join(work_dir, "best.m64")
    seed_m64 = f"{BASE}/runs/old_star_opt/scout-1/v023_opt_v2.m64"

    # Build lightweight copy of star120_jp.json focused on BBH S1
    with open(f"{BASE}/oss2/atlases/star120_jp.json") as f:
        d = json.load(f)
    with open(atlas_json, "w") as f:
        json.dump(d, f)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = C.JP_ROM
    env["OSS_SPEED_FROM"] = "43963"
    env["OSS_TRIAL_FROM"] = "43963"
    env["OSS_CORRIDOR"] = "0"
    env["OSS_PROP"] = "0.35"
    env["OSS_SPEED_EXPLORE"] = "0.45"
    env["OSS_TRIAL_GOAL"] = "stars:27@26.1"
    env["OBRRT_GEO"] = "1"

    cmd = [
        "nice", "-n", "10",
        f"{BASE}/target/release/atlas_search",
        atlas_json, "1.00", "1",
        "--mode", "speedup",
        "--load-m64", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print("Running 60s 1T nice -n 10 --mode speedup on v023_opt_v2 (43963..44353 -> stars:27@26.1)...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=BASE, env=env, capture_output=True, text=True, timeout=130)
    print(f"Done in {time.time()-t0:.1f}s rc={proc.returncode}", flush=True)
    if proc.returncode != 0:
        print("STDERR:", proc.stderr[-800:], flush=True)
    for ln in (proc.stdout or "").splitlines()[-15:]:
        print("  ", ln, flush=True)

    if os.path.exists(best_m64):
        hdr, bpads = C.load_m64(best_m64)
        _, p2 = C.load_m64(seed_m64)
        gen = SM64GameGenerator.from_file(C.JP_ROM)
        g = gen.create_game(); s = C.FastState(g, C.JP)
        first_hit = None
        for i, p in enumerate(bpads):
            g.step_game(p)
            if first_hit is None and s.stars >= 27 and s.level == 26 and s.area == 1:
                first_hit = i + 1
        # Also check exact first_hit on v023_opt_v2 for apples-to-apples comparison!
        g2 = gen.create_game(); s2 = C.FastState(g2, C.JP)
        v2_hit = None
        for i, p in enumerate(p2):
            g2.step_game(p)
            if v2_hit is None and s2.stars >= 27 and s2.level == 26 and s2.area == 1:
                v2_hit = i + 1
        pref_ok = (bpads[:42373] == p2[:42373])
        print(f"VERIFY: best len={len(bpads)} first_hit={first_hit} (dur={first_hit-42373 if first_hit else None}f) vs v023_opt_v2 first_hit={v2_hit} (dur={v2_hit-42373}f) pref_ok={pref_ok} st={s.stars} bbh=0x{s.course_stars[4]:02x} exit_rng=0x{s.rng:04x}", flush=True)
        if pref_ok and first_hit is not None and first_hit < v2_hit:
            out_p = f"{BASE}/runs/old_star_opt/scout-2/v023_bbh_s1_fast.m64"
            C.save_m64(out_p, hdr, bpads[:first_hit])
            print(f"*** V023 SPEEDUP WIN!! SAVED {out_p} dur={first_hit-42373}f (SAVED {v2_hit-first_hit}f vs v023_opt_v2!) ***", flush=True)

if __name__ == "__main__":
    main()
