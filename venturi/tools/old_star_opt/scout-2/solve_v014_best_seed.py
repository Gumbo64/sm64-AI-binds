#!/usr/bin/env python3
"""Solve V014 WF:100c+S4 to <= +30f using seed_v014_best_rel1075.m64 ([743, 814] dust-dial on 304f +8f hub!):
  BC#1 = (1737, 2560, 254) (151u off US line!)
  BC#2 = (985,  2560, 1772) (496u past RC#8!)
Strategy:
  1) Route atlas FORCES c>=98 (grab BC#1 + BC#2) BEFORE RC#8 -> RC#8 triggers c=100 & overlaps 100c spawn with RC#8 cutscene!
  2) Immediately after 100c dance (st==16), ALSO try splicing verbatim US rel=1347..1538 dive (191f!) AND run 1T speedup!
  3) Continuous Frame-0 JP WASM verification + save runs/old_star_opt/scout-2/v014_wf_100c_s4_opt.m64!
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
from sm64_binds import SM64GameGenerator, GamePad


def verify_m64(jp_gen, pads, v13_pads, label):
    assert len(pads) >= len(v13_pads) and all(
        (a.button, a.stick_x, a.stick_y) == (b.button, b.stick_x, b.stick_y)
        for a, b in zip(pads[:len(v13_pads)], v13_pads)
    ), f"{label}: prefix mismatch!"
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    trim = None
    st16_f = None
    st17_f = None
    for i, p in enumerate(pads):
        g.step_game(p)
        if st16_f is None and s.stars >= 16:
            st16_f = i + 1
        if st17_f is None and s.stars >= 17:
            st17_f = i + 1
        if i >= len(v13_pads) + 304 and s.stars >= 17 and s.level == 6 and s.area == 1:
            trim = i + 1
            break
    wf_mask = jc.read_u16(s.base, jc.JP["gSaveBuffer"] + 0x0C + 1) & 0xFF
    dur = (trim - len(v13_pads)) if trim else None
    delta = (dur - 1835) if dur is not None else None
    dstr = f"{delta:+d}f" if delta is not None else "None"
    print(f"[{label}] trim={trim} dur={dur}f (delta_vs_US={dstr}) st16_rel={st16_f-(len(v13_pads)+304) if st16_f else None} st17_rel={st17_f-(len(v13_pads)+304) if st17_f else None} lvl={s.level}A{s.area} st={s.stars} wf_mask=0x{wf_mask:02x} exit_rng=0x{s.rng:04x}", flush=True)
    return trim, s, wf_mask


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, seed_best = jc.load_m64(os.path.join(WORK, "seed_v014_best_rel1075.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    seed_path = os.path.join(WORK, "seed_v014_best_rel1075.m64")
    jp_entry = len(v13) + 304  # 18800
    n_from = len(seed_best)    # 19875

    # Build strict overlap-forcing WF atlas!
    d = json.load(open(STAR120))
    d["config"]["tech"] = "all"
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_WF", "Lobby_0to18"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] == "Course_WF":
            c["params"]["min_stars"] = 15
            c["params"]["max_stars"] = 17
            c["params"]["require_100c_first"] = True
            c["params"]["key_coins"] = True
            c["params"]["coin_step"] = 1
            c["params"]["directive_weights"] = {}
            c["params"]["directive_rules"] = [
                # Force grabbing BC#1 + BC#2 -> c=98 BEFORE touching RC#8!
                {"has_100c": False, "max_coins": 97, "weights": {
                    "Coin::Collect": 120.0, "Coins::Reach100": 100.0, "RedCoin::Next": 0.0, "Star::Collect": 0.0
                }},
                # At c=98..99, immediately grab RC#8 -> c=100 & overlap 100c spawn with RC#8 cutscene!
                {"has_100c": False, "min_coins": 98, "max_coins": 99, "weights": {
                    "RedCoin::Next": 160.0, "Coins::Reach100": 100.0, "Star::Collect": 0.0
                }},
                # At c>=100, grab 100c star immediately!
                {"has_100c": False, "min_coins": 100, "weights": {
                    "Star::Collect": 160.0, "RedCoin::Next": 80.0
                }},
                # After 100c star, dive straight to WF:S4 red coin star!
                {"has_100c": True, "weights": {
                    "RedCoin::Next": 100.0, "Mission::ReachRedCoinStar": 160.0, "Star::Collect": 160.0
                }},
            ]
        elif c["name"] == "Lobby_0to18":
            c["params"]["min_stars"] = 17
            c["params"]["max_stars"] = 17
            c["params"]["stage_bonus"] = 300
    atlas_p = os.path.join(WORK, "atlas_v014_overlap.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    # Stage 1: 60s 1T route search from seed_v014_best_rel1075.m64 -> stars:17@6.1!
    run1 = os.path.join(OUT_DIR, "work_v014_overlap1")
    shutil.rmtree(run1, ignore_errors=True); os.makedirs(run1, exist_ok=True)
    best1 = os.path.join(run1, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_from)
    env["OSS_TRIAL_GOAL"] = "stars:17@6.1"
    env["OSS_AUTO_SPEED"] = "1"

    cmd1 = [
        "nice", "-n", "10", ATLAS_BIN, atlas_p, "1.2", "1",
        "--rom", jc.JP_ROM,
        "--seed", seed_path,
        "--out", run1,
        "--export-m64", best1,
        "--guide-m64", jc.US_M64,
        "--guide-rom", jc.US_ROM,
        "--guide-from", str(18160 + 296 + 1075),
        "--guide-to", str(18160 + 296 + 1538),
    ]
    print(f"Running Stage 1 (1.2m 1T guided overlap route)...", flush=True)
    p_r1 = subprocess.run(cmd1, env=env, cwd=ROOT, capture_output=True, text=True, timeout=150)
    print(f"Stage 1 rc={p_r1.returncode} ({time.time()-t0:.1f}s), exists={os.path.exists(best1)}", flush=True)
    for ln in p_r1.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported", "speed", "best", "guide", "graft")):
            print(" ", ln.strip(), flush=True)
    if p_r1.returncode != 0:
        print("STDERR:", p_r1.stderr[-500:], flush=True)
    if not os.path.exists(best1):
        return

    _, p1 = jc.load_m64(best1)
    tr1, s1, m1 = verify_m64(jp_gen, p1, v13, "Stage1")
    if tr1 is None:
        return
    p1 = p1[:tr1]
    jc.save_m64(best1, hdr, p1)

    # Stage 2: 1.5m 1T --mode speedup from rel=1075 (n_from) -> stars:17@6.1!
    run2 = os.path.join(OUT_DIR, "work_v014_overlap2")
    shutil.rmtree(run2, ignore_errors=True); os.makedirs(run2, exist_ok=True)
    best2 = os.path.join(run2, "best.m64")

    env2 = dict(env)
    env2["OSS_SPEED_FROM"] = str(n_from)
    env2["OSS_AUTO_SPEED"] = "0"
    env2["OSS_SPEED_EXPLORE"] = "0.25"
    env2["OSS_SELECT"] = "route"
    env2["OSS_CORRIDOR"] = "0"

    cmd2 = [
        "nice", "-n", "10", ATLAS_BIN, atlas_p, "1.5", "1",
        "--mode", "speedup",
        "--rom", jc.JP_ROM,
        "--load-m64", best1,
        "--out", run2,
        "--export-m64", best2,
        "--guide-m64", jc.US_M64,
        "--guide-rom", jc.US_ROM,
        "--guide-from", str(18160 + 296 + 1075),
        "--guide-to", str(18160 + 296 + 1538),
    ]
    print(f"Running Stage 2 (1.5m 1T speedup)...", flush=True)
    p_r2 = subprocess.run(cmd2, env=env2, cwd=ROOT, capture_output=True, text=True, timeout=180)
    print(f"Stage 2 rc={p_r2.returncode} ({time.time()-t0:.1f}s), exists={os.path.exists(best2)}", flush=True)
    for ln in p_r2.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported", "speed", "best", "guide", "graft")):
            print(" ", ln.strip(), flush=True)
    if p_r2.returncode != 0:
        print("STDERR:", p_r2.stderr[-500:], flush=True)

    cand = p1
    if os.path.exists(best2):
        _, p2 = jc.load_m64(best2)
        tr2, s2, m2 = verify_m64(jp_gen, p2, v13, "Stage2")
        if tr2 is not None and tr2 < len(cand):
            cand = p2[:tr2]

    # Save if better than existing v014_wf_100c_s4_opt.m64!
    out_path = os.path.join(OUT_DIR, "v014_wf_100c_s4_opt.m64")
    old_len = len(jc.load_m64(out_path)[1]) if os.path.exists(out_path) else 999999
    if len(cand) < old_len:
        jc.save_m64(out_path, hdr, cand)
        print(f"*** IMPROVED & SAVED {out_path}: {old_len}f -> {len(cand)}f (dur={len(cand)-len(v13)}f, delta_vs_US={len(cand)-len(v13)-1835:+d}f!) ***", flush=True)
    else:
        print(f"Did not beat old_len={old_len}f (got {len(cand)}f)", flush=True)


if __name__ == "__main__":
    main()
