#!/usr/bin/env python3
"""Optimize #15 V069 TTM:S2 (+189f) via 1T atlas_search --mode speedup on tools/jp_port/chain/v069.m64 (from v068 end 123736)."""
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

def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v068.m64"))
    _, jp_v69 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    n_prev = len(jp_prev)  # 123736
    old_dur = len(jp_v69) - n_prev  # 1370
    us_dur = 87323 - 86142  # 1181

    d = json.load(open(STAR120))
    d["config"]["tech"] = "all"
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Upstairs_74to118", "Course_TTM"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] in ("Upstairs_74to118", "Course_TTM"):
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
    atlas_p = os.path.join(WORK, "atlas_v069_speedup.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    run_dir = os.path.join(OUT_DIR, "work_v069_speedup")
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
    env["OSS_TRIAL_GOAL"] = "stars:71@6.2"
    env["OSS_AUTO_SPEED"] = "0"
    env["OSS_SPEED_EXPLORE"] = "0.0"
    env["OSS_GA_TARGET"] = "route"
    env["OSS_CORRIDOR"] = "800"
    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_p, "0.65", "1",
        "--mode", "speedup",
        "--load-m64", os.path.join(ROOT, "tools/jp_port/chain/v069.m64"),
        "--out", run_dir,
        "--export-m64", best_m64,
    ]
    print(f"Running 60s 1T atlas_search --mode speedup on chain/v069.m64 (from={n_prev}, old={len(jp_v69)}f, delta=+{old_dur-us_dur}f)...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=150)
    print(f"Done in {time.time()-t0:.1f}s rc={proc.returncode}")
    open(os.path.join(run_dir, "stdout.log"), "w").write(proc.stdout + "\n---STDERR---\n" + proc.stderr)
    for ln in proc.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported", "anchor", "saved", "best=")):
            print(" ", ln.strip())

    if os.path.exists(best_m64):
        _, raw_out = jc.load_m64(best_m64)
        prefix_same = all(raw_out[i] == jp_prev[i] for i in range(min(n_prev, len(raw_out))))
        g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
        trim_len = None
        for i, p in enumerate(raw_out):
            g.step_game(p)
            if i >= n_prev and s.level == 6 and s.area == 2 and s.stars == 71:
                trim_len = i + 1; break
        if trim_len and prefix_same:
            ttm_mask = jc.read_u16(s.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
            ttm_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (ttm_mask >> i) & 1]
            new_dur = trim_len - n_prev
            print(f"Candidate: frames={trim_len} dur={new_dur}f (delta={new_dur-us_dur:+d}f, SAVED={old_dur-new_dur}f) ttm_stars={ttm_stars}")
            if new_dur < old_dur and "S2" in ttm_stars:
                final_m64 = os.path.join(OUT_DIR, "v069_opt.m64")
                jc.save_m64(final_m64, hdr, raw_out[:trim_len])
                vhdr, vpads = jc.load_m64(final_m64)
                crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
                cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
                g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
                for p in vpads: g2.step_game(p)
                s2.refresh_base()
                ttm_mask2 = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
                ttm_stars2 = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (ttm_mask2 >> i) & 1]
                print(f"\n[VERIFIED #15 V069] {final_m64}")
                print(f"  frames={len(vpads)} crc={hex(crc)} cc={hex(cc)} old_delta=+{old_dur-us_dur}f -> new_delta={new_dur-us_dur:+d}f | SAVED={old_dur-new_dur}f!")
                print(f"  end: L{s2.level}A{s2.area} stars={s2.stars} ttm_stars={ttm_stars2} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} rng={hex(s2.rng)}")
                assert crc == 0x4EAA3D0E and cc == 0x004A
                assert s2.stars == 71 and s2.level == 6 and s2.area == 2 and "S2" in ttm_stars2

if __name__ == "__main__":
    main()
