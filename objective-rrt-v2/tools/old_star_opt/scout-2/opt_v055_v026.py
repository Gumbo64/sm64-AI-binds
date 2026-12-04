#!/usr/bin/env python3
"""1. Test pure Lockstep on V055 SSL:S5 (Trivial A2=0, +38f -> ~0f!).
2. Optimize V026 BBH:S6 (+24f, exits to Castle Grounds L16 A1!)."""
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

def try_v055_lockstep(us_gen, jp_gen, us_pads):
    hdr, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v054.m64"))
    _, jp_curr = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v055.m64"))
    n_prev = len(jp_prev)
    old_dur = len(jp_curr) - n_prev  # 1293
    us_start, us_end = 69044, 70299
    us_dur = us_end - us_start  # 1255

    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in jp_prev: jg.step_game(p)
    sj.refresh_base(); jsnap = jc.dump_mutable(jp_gen, jg)
    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:us_start]: ug.step_game(p)
    su.refresh_base(); usnap = jc.dump_mutable(us_gen, ug)

    best = None
    for pd in (None, (0.10, 0.0, 40), (0.20, 0.05, 60), (0.35, 0.10, 80)):
        jc.restore_mutable(jp_gen, jg, jsnap); sj.refresh_base()
        jc.restore_mutable(us_gen, ug, usnap); su.refresh_base()
        sess = jc.LockstepSession(ug, us_start, jg, us_pads, jp_gen=jp_gen, pd_gain=pd)
        exit_len = None
        for _ in range(us_dur + 120):
            if sj.stars >= 60 and sj.level == 6 and sj.area == 3:
                exit_len = len(sess.jp_pads); break
            if sess.u_idx >= us_end:
                if sj.stars >= 60:
                    sess._step_jp(GamePad(0, 0, 0)); continue
                break
            sess.step_once()
        ssl_mask = jc.read_u16(sj.base, jc.JP["gSaveBuffer"] + 0x0C + 7) & 0xFF
        has_s5 = bool((ssl_mask >> 4) & 1)
        print(f"  [V055 Lockstep pd={pd}] exit={exit_len} (delta={(exit_len-us_dur) if exit_len else 'FAIL'}) st={sj.stars} L{sj.level}A{sj.area} has_s5={has_s5}")
        if exit_len and sj.stars == 60 and has_s5:
            if best is None or exit_len < best[0]:
                best = (exit_len, list(sess.jp_pads[:exit_len]))

    if best:
        cur_p = os.path.join(OUT_DIR, "v055_opt.m64")
        cur_len = (os.path.getsize(cur_p) - 1024) // 4 if os.path.exists(cur_p) else 999999999
        full_pads = list(jp_prev) + best[1]
        if len(full_pads) < cur_len:
            jc.save_m64(cur_p, hdr, full_pads)
            vhdr, vpads = jc.load_m64(cur_p)
            g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
            for p in vpads: g2.step_game(p)
            s2.refresh_base()
            mask2 = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 7) & 0xFF
            new_dur = len(vpads) - n_prev
            print(f"  [VERIFIED V055 LOCKSTEP!] {cur_p}: +{old_dur-us_dur}f -> {new_dur-us_dur:+d}f (SAVED {old_dur-new_dur}f!) end=L{s2.level}A{s2.area} st={s2.stars} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} rng={hex(s2.rng)}")
            assert s2.stars == 60 and s2.level == 6 and s2.area == 3 and ((mask2 >> 4) & 1)

def opt_v026(jp_gen):
    hdr, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v025.m64"))
    _, jp_curr = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v026.m64"))
    n_prev = len(jp_prev)
    old_dur = len(jp_curr) - n_prev  # 1313
    us_dur = 34685 - 33396  # 1289

    # Check exact exit level/area of chain/v026.m64!
    g0 = jp_gen.create_game(); s0 = jc.FastState(g0, jc.JP)
    for p in jp_curr: g0.step_game(p)
    exit_lv, exit_ar = s0.level, s0.area
    print(f"\n=== [V026] chain/v026 exits at L{exit_lv}A{exit_ar} st={s0.stars} act={hex(s0.action)} pos={tuple(round(v,1) for v in s0.pos)} ===")

    d = json.load(open(STAR120))
    d["config"]["tech"] = "all"
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Lobby_0to33", "CastleGrounds_0to33", "Course_BBH"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] in ("Lobby_0to33", "CastleGrounds_0to33", "Course_BBH"):
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
    atlas_p = os.path.join(WORK, "atlas_v026_speedup.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    run_dir = os.path.join(OUT_DIR, "work_v026_speedup2")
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
    env["OSS_TRIAL_GOAL"] = f"stars:30@{exit_lv}.{exit_ar}"
    env["OSS_AUTO_SPEED"] = "0"
    env["OSS_SPEED_EXPLORE"] = "0.0"
    env["OSS_GA_TARGET"] = "route"
    env["OSS_CORRIDOR"] = "800"
    cmd = ["nice", "-n", "10", ATLAS_BIN, atlas_p, "0.75", "1", "--mode", "speedup", "--load-m64", os.path.join(ROOT, "tools/jp_port/chain/v026.m64"), "--out", run_dir, "--export-m64", best_m64]
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=140)
    print(f"  Done {time.time()-t0:.1f}s rc={proc.returncode}")
    if os.path.exists(best_m64):
        _, raw_out = jc.load_m64(best_m64)
        prefix_same = all(raw_out[i] == jp_prev[i] for i in range(min(n_prev, len(raw_out))))
        g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
        trim_len = None
        for i, p in enumerate(raw_out):
            g.step_game(p)
            if i >= n_prev and s.level == exit_lv and s.area == exit_ar and s.stars == 30:
                trim_len = i + 1; break
        if trim_len and prefix_same:
            s.refresh_base()
            bbh_mask = jc.read_u16(s.base, jc.JP["gSaveBuffer"] + 0x0C + 4) & 0xFF
            has_s6 = bool((bbh_mask >> 5) & 1)
            new_dur = trim_len - n_prev
            saved = old_dur - new_dur
            print(f"  V026 Candidate: frames={trim_len} +{old_dur-us_dur}f -> {new_dur-us_dur:+d}f (SAVED {saved}f) has_s6={has_s6}")
            if saved > 0 and has_s6:
                final_m64 = os.path.join(OUT_DIR, "v026_opt.m64")
                jc.save_m64(final_m64, hdr, raw_out[:trim_len])
                g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
                for p in raw_out[:trim_len]: g2.step_game(p)
                s2.refresh_base()
                mask2 = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 4) & 0xFF
                assert s2.stars == 30 and s2.level == exit_lv and s2.area == exit_ar and ((mask2 >> 5) & 1)
                print(f"  [VERIFIED V026] {final_m64} | +{old_dur-us_dur}f -> {new_dur-us_dur:+d}f (SAVED {saved}f!) end=L{s2.level}A{s2.area} st={s2.stars} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} rng={hex(s2.rng)}")

if __name__ == "__main__":
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    try_v055_lockstep(us_gen, jp_gen, us_pads)
    opt_v026(jp_gen)
