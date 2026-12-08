#!/usr/bin/env python3
"""Finish #3 V041 HMC:100c+S2 HUMAN PATH from v041_human_98c_rc7.m64 (f=77973, c=98, rc=7, pos=(6662,1111,6847)):
Stage 1 (45s 1T explore): RC#8 (6260,1124,4960) -> 100c (45*) + S2 spawn (4000,300,5000) -> S2 (46*) -> L6A3!
Stage 2 (75s 1T speedup): OSS_SPEED_FROM=77664 (from rel=2135 right before Mr.I!) pure route-GA + hybrid speedup to shave the Mr.I kill + RC#8 + S2!
"""
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2/v041_human")
ATLAS_BIN = os.path.join(ROOT, "target/release/atlas_search")
STAR120 = os.path.join(ROOT, "oss2/atlases/star120_jp.json")
os.makedirs(OUT_DIR, exist_ok=True)
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator

def verify_and_save(jp_gen, hdr, jp_prev, raw_out, n_from, final_p):
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    trim_len = None
    for i, p in enumerate(raw_out):
        g.step_game(p)
        if i >= n_from and s.level == 6 and s.area == 3 and s.stars == 46:
            trim_len = i + 1; break
    if not trim_len:
        print(f"  Did not reach 46*@6.3! end: L{s.level}A{s.area} st={s.stars} c={s.coins} rc={s.red_coins} len={len(raw_out)}", flush=True)
        return None
    s.refresh_base()
    hmc_mask = jc.read_u16(s.base, jc.JP["gSaveBuffer"] + 0x0C + 5) & 0xFF
    hmc_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (hmc_mask >> i) & 1]
    if (hmc_mask & 0x42) != 0x42:
        print(f"  Wrong HMC stars: {hmc_stars} ({hex(hmc_mask)})", flush=True)
        return None
    assert all(raw_out[i] == jp_prev[i] for i in range(len(jp_prev))), "Prefix mismatch!"

    cur_len = (os.path.getsize(final_p) - 1024) // 4 if os.path.exists(final_p) else 999999999
    if trim_len >= cur_len:
        print(f"  Not faster than existing {cur_len}f (got {trim_len}f)", flush=True)
        return cur_len

    jc.save_m64(final_p, hdr, raw_out[:trim_len])
    # Full continuous Frame-0 verification!
    vhdr, vpads = jc.load_m64(final_p)
    crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
    cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
    g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
    for p in vpads: g2.step_game(p)
    s2.refresh_base()
    m2 = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 5) & 0xFF
    st2 = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (m2 >> i) & 1]
    assert crc == 0x4EAA3D0E and cc == 0x004A
    assert s2.stars == 46 and s2.level == 6 and s2.area == 3 and (m2 & 0x42) == 0x42

    us_dur = 57708 - 54773 # 2935f
    chain_dur = 87168 - 75203 # 11965f (+9030f)
    new_dur = len(vpads) - len(jp_prev)
    print(f"\n[VERIFIED #3 V041 HUMAN PATH!!] {final_p}", flush=True)
    print(f"  frames={len(vpads)} | chain +9030f -> {new_dur-us_dur:+d}f (SAVED {chain_dur-new_dur}f vs chain! {81780-len(vpads):+d}f faster than scout-5!)", flush=True)
    print(f"  end=L{s2.level}A{s2.area} st={s2.stars} hmc_mask={hex(m2)} {st2} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} rng={hex(s2.rng)}", flush=True)
    return len(vpads)

def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v040.m64"))
    seed_p = os.path.join(WORK, "v041_human_98c_rc7.m64")
    hdr, seed_pads = jc.load_m64(seed_p)
    n_seed = len(seed_pads)
    print(f"Loaded 98c rc=7 seed: {seed_p} ({n_seed}f)", flush=True)

    ZERO_ALL = {
        "Hmc::MetalSwitch": 0.0, "Hmc::DriveCoin": 0.0, "Door::Enter": 0.0,
        "Coins::ClusterTour": 0.0, "Coins::Milestone": 0.0, "TwoStar::CoinRun": 0.0,
        "TwoStar::WingRing": 0.0, "Object::Break": 0.0, "BlueCoinSwitch::Press": 0.0,
        "BlueCoinSwitch::Run": 0.0, "HiddenBlueCoin::Collect": 0.0,
        "Pole::Climb": 0.0, "Tech::FastExit": 0.0, "Rng::Toggle": 0.0,
        "WarpFloor::Enter": 0.0, "Npc::Talk": 0.0, "Switch::Press": 0.0,
        "Enemy::Defeat": 0.0, "CoinFormation::Sweep": 0.0, "RedCoin::Chain2": 0.0,
        "Mission::ReachStar": 0.0, "Star::Collect": 0.0, "Mission::ReachRedCoinStar": 0.0,
        "Coins::Reach100": 0.0, "Coins::Spawn100NearStar": 0.0, "RedCoin::Next": 0.0,
        "Coin::Collect": 0.0, "MrI::Circle": 0.0, "Platform::Ride": 0.0, "Platform::ApexJump": 0.0,
    }
    def mk_w(**kw):
        w = dict(ZERO_ALL); w.update(kw); return w

    d = json.load(open(STAR120))
    d["config"]["tech"] = "all"
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_HMC", "Basement_33to74"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] == "Course_HMC":
            c["params"]["min_stars"] = 44
            c["params"]["max_stars"] = 46
            c["params"]["require_100c_first"] = True
            c["params"]["key_coins"] = True
            c["params"]["coin_step"] = 1
            c["params"]["key_red_coins"] = True
            c["params"]["key_red_coin_mask"] = True
            c["params"]["directive_weights"] = ZERO_ALL
            c["params"]["directive_rules"] = [
                {"has_100c": False, "max_coins": 99, "weights": mk_w(**{
                    "RedCoin::Next": 200.0,
                    "Coins::Reach100": 80.0,
                    "Coins::Spawn100NearStar": 80.0,
                    "Coin::Collect": 40.0,
                })},
                {"has_100c": False, "min_coins": 100, "weights": mk_w(**{
                    "Star::Collect": 200.0,
                })},
                {"has_100c": True, "weights": mk_w(**{
                    "Star::Collect": 200.0,
                    "RedCoin::Next": 150.0,
                    "Mission::ReachRedCoinStar": 150.0,
                })},
            ]
            c["children"] = [
                {"kind": "StarCollect", "name": "HMCStar", "params": {"step": 500, "max_dist": 1200, "emit_pos": False}},
            ]
        elif c["name"] == "Basement_33to74":
            c["params"]["min_stars"] = 46
            c["params"]["max_stars"] = 46
            c["params"]["stage_bonus"] = 300

    atlas_p = os.path.join(WORK, "atlas_v041_finish98c.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    # --- STAGE 1: 60s 1T explore from 77973 -> 46*@6.3 ---
    run1 = os.path.join(OUT_DIR, "work_finish98c")
    shutil.rmtree(run1, ignore_errors=True); os.makedirs(run1, exist_ok=True)
    best1 = os.path.join(run1, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OSS_TRIAL_GOAL"] = "stars:46@6.3"

    cmd1 = ["nice", "-n", "10", ATLAS_BIN, atlas_p, "1.00", "1", "--mode", "explore", "--seed", seed_p, "--out", run1, "--export-m64", best1]
    print(f"Stage 1 (60s 1T explore): f={n_seed} (98c, rc=7) -> RC#8 -> 100c -> S2 -> L6A3...", flush=True)
    t0 = time.time()
    p1 = subprocess.run(cmd1, cwd=ROOT, env=env, capture_output=True, text=True, timeout=140)
    print(f"Stage 1 done in {time.time()-t0:.1f}s rc={p1.returncode}", flush=True)
    for ln in p1.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported")):
            print(" ", ln.strip(), flush=True)
    sp1 = os.path.join(run1, "stats.json")
    if os.path.exists(sp1):
        st = json.load(open(sp1))
        print("Stage 1 GA kinds:", {k: (v["tried"], v["succ"], v["met"], v["added"]) for k, v in st["ga"]["kinds"].items()}, flush=True)

    final_p = os.path.join(OUT_DIR, "v041_opt.m64")
    if not os.path.exists(best1):
        print("Stage 1 did not export best.m64!")
        return
    _, raw1 = jc.load_m64(best1)
    len1 = verify_and_save(jp_gen, hdr, jp_prev, raw1, n_seed, final_p)
    if not len1:
        return

    # --- STAGE 2: 90s 1T speedup from f=77664 (rel=2135 right before Mr.I!) ---
    run2 = os.path.join(OUT_DIR, "work_speedup_r1")
    shutil.rmtree(run2, ignore_errors=True); os.makedirs(run2, exist_ok=True)
    best2 = os.path.join(run2, "best.m64")

    # Re-enable MrICircle + standard HMC facets for speedup!
    d2 = json.load(open(STAR120))
    d2["config"]["tech"] = "all"
    d2["atlas"]["children"] = [c for c in d2["atlas"]["children"] if c["name"] in keep]
    for c in d2["atlas"]["children"]:
        if c["name"] in ("Course_HMC", "Basement_33to74"):
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
    atlas_s = os.path.join(WORK, "atlas_v041_speedup.json")
    json.dump(d2, open(atlas_s, "w"), indent=2)

    env2 = dict(os.environ)
    env2["RAYON_NUM_THREADS"] = "1"
    env2["OSS_SAVE_BUDGET_MB"] = "256"
    env2["OSS_MAX_SAVE_MB"] = "256"
    env2["OSS_ROM"] = jc.JP_ROM
    env2["OSS_TRIAL_FROM"] = str(len(jp_prev))
    env2["OSS_SPEED_FROM"] = "77664"
    env2["OSS_TRIAL_GOAL"] = "stars:46@6.3"
    env2["OSS_AUTO_SPEED"] = "0"
    env2["OSS_SPEED_EXPLORE"] = "0.00"
    env2["OSS_GA_TARGET"] = "route"
    env2["OSS_CORRIDOR"] = "1200"

    cmd2 = ["nice", "-n", "10", ATLAS_BIN, atlas_s, "1.50", "1", "--mode", "speedup", "--load-m64", final_p, "--out", run2, "--export-m64", best2]
    print(f"\nStage 2 (90s 1T route-GA speedup): f=77664..{len1} (shaving Mr.I + RC#8 + S2)...", flush=True)
    t1 = time.time()
    p2 = subprocess.run(cmd2, cwd=ROOT, env=env2, capture_output=True, text=True, timeout=180)
    print(f"Stage 2 done in {time.time()-t1:.1f}s rc={p2.returncode}", flush=True)
    if os.path.exists(best2):
        _, raw2 = jc.load_m64(best2)
        verify_and_save(jp_gen, hdr, jp_prev, raw2, len(jp_prev), final_p)

if __name__ == "__main__":
    main()
