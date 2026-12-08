#!/usr/bin/env python3
"""Complete & speedup V014 WF:100c+S4 using the RC#8 + 100c cutscene overlap!
1) On seed_v014_best_rel1075.m64 ([743, 814], 304f +8f hub):
   - Fast BC#1 -> bypass RC#8 -> BC#2 -> RC#8 (grounded if possible, so 100c spawns low & cutscene is skipped!).
   - Immediately grab 100c star on frame 1 after RC#8 cutscene (backflip / double-jump!).
   - Mash JP 100c dance (-10f vs US!), then Lockstep/re-align onto US's rel=1360..1538 fv=85 slope-launch into WF:S4 -> 17* L6A1!
2) Run 2.0m 1T --mode speedup --load-m64 from OSS_SPEED_FROM=19875 (rel=1075) -> stars:17@6.1!
3) Continuous Frame-0 JP WASM verification + save runs/old_star_opt/scout-2/v014_wf_100c_s4_opt.m64!
"""
import json
import math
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


def steer(s_cur, tx, tz, mag=127.0):
    dx = tx - s_cur.pos[0]
    dz = tz - s_cur.pos[2]
    if dx * dx + dz * dz < 1e-9:
        return 0, 0
    rel = math.atan2(dx, dz) - s_cur.lakitu_yaw * (2.0 * math.pi / 65536.0)
    sx = math.sin(rel); sy = -math.cos(rel)
    m = max(abs(sx), abs(sy), 1e-9)
    return max(-128, min(127, int(round(sx / m * mag)))), max(-128, min(127, int(round(sy / m * mag))))


def trim_to_17_lobby(jp_gen, pads, min_f=19875):
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    for i, p in enumerate(pads):
        g.step_game(p)
        if i >= min_f and s.stars >= 17 and s.level == 6 and s.area == 1:
            return i + 1, s
    return None, s


def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, seed_best = jc.load_m64(os.path.join(WORK, "seed_v014_best_rel1075.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    us_entry = 18160 + 296
    jp_entry = len(v13) + 304  # 18800
    n_from = len(seed_best)    # 19875
    us_dur = 1835

    # 1) Load our already-verified overlap post-100c seed (seed_v014_overlap_post16.m64, rel=1665, st=16, rc=8!)
    _, post16_pads = jc.load_m64(os.path.join(WORK, "seed_v014_overlap_post16.m64"))
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in post16_pads: g.step_game(p)
    snap_p16 = jc.dump_mutable(jp_gen, g)
    st16_end = len(post16_pads) - jp_entry
    print(f"Loaded post-100c overlap seed: len={len(post16_pads)}f rel={st16_end} st={s.stars} rc={s.red_coins} pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:x}", flush=True)

    # 2) Finish WF:S4 from seed_v014_overlap_post16.m64 via 0.55m 1T --mode explore (atlas_v014_stageB.json)!
    post16_path = os.path.join(WORK, "seed_v014_overlap_post16.m64")
    atlas_b = os.path.join(WORK, "atlas_v014_stageB.json")
    run_b = os.path.join(OUT_DIR, "work_v014_ov_stageB")
    shutil.rmtree(run_b, ignore_errors=True); os.makedirs(run_b, exist_ok=True)
    best_b = os.path.join(run_b, "best.m64")
    env_b = dict(os.environ)
    env_b["RAYON_NUM_THREADS"] = "1"
    env_b["OSS_SAVE_BUDGET_MB"] = "256"
    env_b["OSS_MAX_SAVE_MB"] = "256"
    env_b["OSS_ROM"] = jc.JP_ROM
    env_b["OSS_TRIAL_FROM"] = str(len(post16_pads))
    env_b["OSS_TRIAL_GOAL"] = "stars:17@6.1"
    cmd_b = [
        "nice", "-n", "10", ATLAS_BIN, atlas_b, "0.55", "1",
        "--mode", "explore", "--rom", jc.JP_ROM,
        "--seed", post16_path, "--out", run_b, "--export-m64", best_b,
    ]
    print(f"Running 0.55m 1T explore from f={len(post16_pads)} -> stars:17@6.1...", flush=True)
    pb = subprocess.run(cmd_b, cwd=ROOT, env=env_b, capture_output=True, text=True, timeout=90)
    print(f"Stage B explore rc={pb.returncode} in {time.time()-t0:.1f}s, exists={os.path.exists(best_b)}", flush=True)
    for ln in pb.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported", "best")):
            print(" ", ln.strip(), flush=True)
    assert os.path.exists(best_b), "Stage B explore failed!"
    _, full_seed = jc.load_m64(best_b)
    seed_full_p = os.path.join(WORK, "seed_v014_overlap_full.m64")
    tr0, _ = trim_to_17_lobby(jp_gen, full_seed, min_f=n_from)
    assert tr0 is not None, "Stage B did not reach 17* L6A1!"
    full_seed = full_seed[:tr0]
    jc.save_m64(seed_full_p, hdr, full_seed)
    print(f"\nSaved COMPLETE OVERLAP SEED {seed_full_p}: dur={len(full_seed)-len(v13)}f ({len(full_seed)-len(v13)-us_dur:+d}f vs US!)", flush=True)

    # Save immediately if it beats current v014_wf_100c_s4_opt.m64!
    out_m64 = os.path.join(OUT_DIR, "v014_wf_100c_s4_opt.m64")
    old_len = len(jc.load_m64(out_m64)[1]) if os.path.exists(out_m64) else 999999
    if len(full_seed) < old_len:
        jc.save_m64(out_m64, hdr, full_seed)
        print(f"Updated {out_m64} immediately: {old_len}f -> {len(full_seed)}f!", flush=True)

    # 3) Now run 2.2m 1T --mode speedup --load-m64 from OSS_SPEED_FROM=19875 (rel=1075)!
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
                {"has_100c": False, "max_coins": 97, "weights": {
                    "Coin::Collect": 120.0, "Coins::Reach100": 100.0, "RedCoin::Next": 0.0, "Star::Collect": 0.0
                }},
                {"has_100c": False, "min_coins": 98, "max_coins": 99, "weights": {
                    "RedCoin::Next": 160.0, "Coins::Reach100": 100.0, "Star::Collect": 0.0
                }},
                {"has_100c": False, "min_coins": 100, "weights": {
                    "Star::Collect": 160.0, "RedCoin::Next": 80.0
                }},
                {"has_100c": True, "weights": {
                    "RedCoin::Next": 100.0, "Mission::ReachRedCoinStar": 160.0, "Star::Collect": 160.0
                }},
            ]
        elif c["name"] == "Lobby_0to18":
            c["params"]["min_stars"] = 17
            c["params"]["max_stars"] = 17
            c["params"]["stage_bonus"] = 300
    atlas_p = os.path.join(WORK, "atlas_v014_overlap_sp.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    run_sp = os.path.join(OUT_DIR, "work_v014_overlap_sp")
    shutil.rmtree(run_sp, ignore_errors=True); os.makedirs(run_sp, exist_ok=True)
    best_sp = os.path.join(run_sp, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_from)
    env["OSS_SPEED_FROM"] = str(n_from)
    env["OSS_TRIAL_GOAL"] = "stars:17@6.1"
    env["OSS_AUTO_SPEED"] = "0"
    env["OSS_SPEED_EXPLORE"] = "0.25"
    env["OSS_SELECT"] = "route"
    env["OSS_CORRIDOR"] = "0"

    cmd = [
        "nice", "-n", "10", ATLAS_BIN, atlas_p, "2.2", "1",
        "--mode", "speedup",
        "--rom", jc.JP_ROM,
        "--load-m64", seed_full_p,
        "--out", run_sp,
        "--export-m64", best_sp,
    ]
    print(f"\nRunning 2.2m 1T --mode speedup from f={n_from} (rel=1075) -> stars:17@6.1...", flush=True)
    p = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=220)
    print(f"Speedup rc={p.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in p.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported", "speed", "best")):
            print(" ", ln.strip(), flush=True)
    if p.returncode != 0:
        print("STDERR:", p.stderr[-500:], flush=True)

    cand = full_seed
    if os.path.exists(best_sp):
        _, psp = jc.load_m64(best_sp)
        tr_sp, _ = trim_to_17_lobby(jp_gen, psp, min_f=n_from)
        if tr_sp is not None and tr_sp < len(cand):
            cand = psp[:tr_sp]
            print(f"SPEEDUP IMPROVED to {len(cand)}f (dur={len(cand)-len(v13)}f = {len(cand)-len(v13)-us_dur:+d}f vs US!!)", flush=True)

    # Frame-0 verify and save!
    if len(cand) < len(jc.load_m64(out_m64)[1]):
        jc.save_m64(out_m64, hdr, cand)
    vhdr, vpads = jc.load_m64(out_m64)
    crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
    cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
    assert vpads[:len(v13)] == list(v13)
    g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
    for pad in vpads: g2.step_game(pad)
    wf_mask = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 1) & 0xFF
    assert crc == 0x4EAA3D0E and cc == 0x004A and s2.stars == 17 and s2.level == 6 and s2.area == 1
    dur = len(vpads) - len(v13)
    print(f"\n[VERIFIED V014 OVERLAP!] {out_m64}: frames={len(vpads)} dur={dur}f (delta_vs_US={dur-us_dur:+d}f!) wf_mask=0x{wf_mask:02x} exit_rng=0x{s2.rng:04x}", flush=True)


if __name__ == "__main__":
    main()
