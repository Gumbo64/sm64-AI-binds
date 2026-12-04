#!/usr/bin/env python3
"""Deep Round-2 focused 1T route-GA speedup passes on top of our verified v088_opt.m64, v070_opt.m64, and v069_opt.m64!"""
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

def run_round2(jp_gen, tag, prev_m64, chain_m64, opt_m64, us_dur, exp_stars, hub_area, cs_idx, req_bits, keep_stages, speed_from, speed_to, explore_share, mins):
    hdr, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain", prev_m64))
    _, jp_chain = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain", chain_m64))
    _, jp_cur = jc.load_m64(opt_m64)
    n_prev = len(jp_prev)
    chain_dur = len(jp_chain) - n_prev
    cur_dur = len(jp_cur) - n_prev

    d = json.load(open(STAR120))
    d["config"]["tech"] = "all"
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect"} | keep_stages
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] in keep_stages:
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
    atlas_p = os.path.join(WORK, f"atlas_{tag}_r2.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    run_dir = os.path.join(OUT_DIR, f"work_{tag}_r2")
    shutil.rmtree(run_dir, ignore_errors=True)
    os.makedirs(run_dir, exist_ok=True)
    best_m64 = os.path.join(run_dir, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_prev)
    env["OSS_SPEED_FROM"] = str(speed_from)
    if speed_to > 0:
        env["OSS_SPEED_TO"] = str(speed_to)
    env["OSS_TRIAL_GOAL"] = f"stars:{exp_stars}@6.{hub_area}"
    env["OSS_AUTO_SPEED"] = "0"
    env["OSS_SPEED_EXPLORE"] = f"{explore_share:.2f}"
    env["OSS_GA_TARGET"] = "hybrid" if explore_share > 0 else "route"
    env["OSS_CORRIDOR"] = "2400" if explore_share > 0 else "1200"

    cmd = ["nice", "-n", "10", ATLAS_BIN, atlas_p, f"{mins:.2f}", "1", "--mode", "speedup", "--load-m64", opt_m64, "--out", run_dir, "--export-m64", best_m64]
    print(f"\n=== [R2 {tag.upper()}] cur_dur={cur_dur}f (+{cur_dur-us_dur}f, chain +{chain_dur-us_dur}f) window=[{speed_from}..{speed_to or 'end'}] ({mins*60:.0f}s, 1T) ===", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    print(f"  Done {time.time()-t0:.1f}s rc={proc.returncode}")
    open(os.path.join(run_dir, "stdout.log"), "w").write(proc.stdout + "\n---STDERR---\n" + proc.stderr)

    if not os.path.exists(best_m64):
        print("  No best.m64 exported")
        return
    _, raw_out = jc.load_m64(best_m64)
    prefix_same = all(raw_out[i] == jp_prev[i] for i in range(min(n_prev, len(raw_out))))
    if not prefix_same:
        print("  WARNING: prefix mismatch!")
        return
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    trim_len = None
    for i, p in enumerate(raw_out):
        g.step_game(p)
        if i >= n_prev and s.level == 6 and s.area == hub_area and s.stars == exp_stars:
            trim_len = i + 1; break
    if not trim_len:
        print("  Did not exit cleanly with expected stars!")
        return
    s.refresh_base()
    mask = jc.read_u16(s.base, jc.JP["gSaveBuffer"] + 0x0C + cs_idx) & 0xFF
    has_all = all((mask >> b) & 1 for b in req_bits)
    new_dur = trim_len - n_prev
    print(f"  Candidate: frames={trim_len} cur_dur={cur_dur}f -> new_dur={new_dur}f (delta={new_dur-us_dur:+d}f, R2_saved={cur_dur-new_dur:+d}f, TOTAL_saved={chain_dur-new_dur}f) has_all={has_all}")
    if new_dur < cur_dur and has_all:
        jc.save_m64(opt_m64, hdr, raw_out[:trim_len])
        vhdr, vpads = jc.load_m64(opt_m64)
        crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
        cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
        g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
        for p in vpads: g2.step_game(p)
        s2.refresh_base()
        mask2 = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + cs_idx) & 0xFF
        assert crc == 0x4EAA3D0E and cc == 0x004A
        assert s2.stars == exp_stars and s2.level == 6 and s2.area == hub_area and all((mask2 >> b) & 1 for b in req_bits)
        print(f"  [UPGRADED & VERIFIED {tag.upper()}] {opt_m64}: +{chain_dur-us_dur}f -> {new_dur-us_dur:+d}f (SAVED {chain_dur-new_dur}f!) end=L{s2.level}A{s2.area} st={s2.stars} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} rng={hex(s2.rng)}")

if __name__ == "__main__":
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    # 1. V088 Round 2: focus 100% on SL->WDW Upstairs sprint (137907..138490)
    run_round2(jp_gen, "v088", "v087.m64", "v088.m64", os.path.join(OUT_DIR, "v088_opt.m64"), 754, 86, 2, 10, [0], {"Upstairs_74to118", "Course_WDW"}, 137907, 138490, 0.35, 1.50)
    # 2. V069 Round 2: pure route-GA on Ukiki climb & cage (123736..125065)
    run_round2(jp_gen, "v069", "v068.m64", "v069.m64", os.path.join(OUT_DIR, "v069_opt.m64"), 1181, 71, 2, 11, [1], {"Upstairs_74to118", "Course_TTM"}, 123736, 0, 0.0, 1.25)
    # 3. V070 Round 2: pure route-GA on post-100c S3 dive (127850..128134)
    run_round2(jp_gen, "v070", "v069.m64", "v070.m64", os.path.join(OUT_DIR, "v070_opt.m64"), 2794, 73, 2, 11, [2, 6], {"Upstairs_74to118", "Course_TTM"}, 127850, 0, 0.0, 1.00)
