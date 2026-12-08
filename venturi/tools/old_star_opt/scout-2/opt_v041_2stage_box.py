#!/usr/bin/env python3
"""2-Stage + Speedup finisher for #3 V041 HMC:100c+S2 HUMAN PATH from v041_human_at_box.m64 (f=78423, trial_from=78388):
Stage A (45s 1T): Object::Break (250) + RedCoin::Next (200) + Star::Collect (50) -> OSS_TRIAL_GOAL=stars:45@7.1 (100c + 8/8 RC!)
  (Coins::Reach100=0 so floor coins can't hijack; Star::Collect=50 so a midair 100c cell can't starve Object::Break!)
Stage B (30s 1T): from Stage A's 45* (100c+8rc, S2 spawned at (4000,300,5000)) -> S2 (46*) -> L6A3!
Stage C (90s 1T): --mode speedup OSS_SPEED_FROM=77664 on verified v041_opt.m64!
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
from sm64_binds import SM64GameGenerator, GamePad

ZERO_ALL = {
    "Hmc::MetalSwitch": 0.0, "Hmc::DriveCoin": 0.0, "Door::Enter": 0.0,
    "Coins::ClusterTour": 0.0, "Coins::Milestone": 0.0, "TwoStar::CoinRun": 0.0,
    "TwoStar::WingRing": 0.0, "BlueCoinSwitch::Press": 0.0,
    "BlueCoinSwitch::Run": 0.0, "BlueCoinSwitch::Chain": 0.0, "HiddenBlueCoin::Collect": 0.0,
    "Pole::Climb": 0.0, "Tech::FastExit": 0.0, "Rng::Toggle": 0.0,
    "WarpFloor::Enter": 0.0, "Npc::Talk": 0.0, "Switch::Press": 0.0,
    "Enemy::Defeat": 0.0, "CoinFormation::Sweep": 0.0, "RedCoin::Chain2": 0.0,
    "MrI::Circle": 0.0, "Platform::Ride": 0.0, "Platform::ApexJump": 0.0,
    "Mission::ReachStar": 0.0, "Star::Collect": 0.0, "Mission::ReachRedCoinStar": 0.0,
    "Coins::Reach100": 0.0, "Coins::Spawn100NearStar": 0.0, "RedCoin::Next": 0.0,
    "Coin::Collect": 0.0, "Object::Break": 0.0,
}
def mk_w(**kw):
    w = dict(ZERO_ALL); w.update(kw); return w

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
    seed_p = os.path.join(WORK, "v041_human_at_box.m64")
    hdr, _ = jc.load_m64(seed_p)
    n_from = 78388

    # --- STAGE A: Reach 45* (100c!) cleanly via Object::Break + RedCoin::Next ---
    d = json.load(open(STAR120))
    d["config"]["tech"] = "all"
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_HMC"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] == "Course_HMC":
            c["params"]["min_stars"] = 44
            c["params"]["max_stars"] = 45
            c["params"]["require_100c_first"] = True
            c["params"]["key_coins"] = True
            c["params"]["coin_step"] = 1
            c["params"]["key_red_coins"] = True
            c["params"]["key_red_coin_mask"] = True
            c["params"]["directive_weights"] = ZERO_ALL
            c["params"]["directive_rules"] = [
                {"has_100c": False, "max_coins": 99, "weights": mk_w(**{
                    "Object::Break": 250.0,
                    "RedCoin::Next": 200.0,
                    "Coins::Spawn100NearStar": 60.0,
                })},
                {"has_100c": False, "min_coins": 100, "weights": mk_w(**{
                    "Star::Collect": 80.0,
                })},
            ]
            c["children"] = [
                {"kind": "StarCollect", "name": "HMCStar", "params": {"step": 500, "max_dist": 1200, "emit_pos": False}},
            ]
    atlas_a = os.path.join(WORK, "atlas_v041_stageA_45s.json")
    json.dump(d, open(atlas_a, "w"), indent=2)

    run_a = os.path.join(OUT_DIR, "work_stageA_45s")
    shutil.rmtree(run_a, ignore_errors=True); os.makedirs(run_a, exist_ok=True)
    best_a = os.path.join(run_a, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_from)
    env["OSS_TRIAL_GOAL"] = "stars:45@7.1"

    cmd_a = ["nice", "-n", "10", ATLAS_BIN, atlas_a, "0.85", "1", "--mode", "explore", "--seed", seed_p, "--out", run_a, "--export-m64", best_a]
    print(f"Stage A (51s 1T explore): f={n_from} -> smash box RC#8 -> 100c (45*@7.1)...", flush=True)
    t0 = time.time()
    pa = subprocess.run(cmd_a, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    print(f"Stage A done in {time.time()-t0:.1f}s rc={pa.returncode}", flush=True)
    for ln in pa.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported")):
            print(" ", ln.strip(), flush=True)
    spa = os.path.join(run_a, "stats.json")
    if os.path.exists(spa):
        sta = json.load(open(spa))
        print("Stage A GA kinds:", {k: (v["tried"], v["succ"], v["met"], v["added"]) for k, v in sta["ga"]["kinds"].items()}, flush=True)

    assert os.path.exists(best_a), "Stage A did not export best.m64!"
    _, pads_a = jc.load_m64(best_a)
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    ctrl_45 = None
    for i, p in enumerate(pads_a):
        g.step_game(p)
        if i >= n_from and s.stars == 45 and s.action == 0xC400201 and s.time_stop == 0:
            ctrl_45 = i + 1; break
    s.refresh_base()
    mask_a = jc.read_u16(s.base, jc.JP["gSaveBuffer"] + 0x0C + 5) & 0xFF
    print(f"Stage A end: len={len(pads_a)} ctrl_45={ctrl_45} L{s.level}A{s.area} st={s.stars} c={s.coins} rc={s.red_coins} hmc_mask={hex(mask_a)} pos={tuple(round(v,1) for v in s.pos)} act={hex(s.action)}", flush=True)
    if s.stars != 45 or (mask_a & 0x40) == 0:
        print("Stage A did not collect 100c (45*)!")
        return

    seed_b_pads = list(pads_a[:ctrl_45]) if ctrl_45 else list(pads_a)
    if not ctrl_45:
        for k in range(200):
            p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
            g.step_game(p); seed_b_pads.append(p)
            if s.action == 0xC400201 and s.time_stop == 0: break
    seed_b = os.path.join(WORK, "v041_human_post100c.m64")
    jc.save_m64(seed_b, hdr, seed_b_pads)
    n_seed_b = len(seed_b_pads)
    print(f"Saved Stage B seed {seed_b} ({n_seed_b}f): st={s.stars} c={s.coins} rc={s.red_coins} pos={tuple(round(v,1) for v in s.pos)}", flush=True)

    # --- STAGE B (35s 1T): Grab S2 (4000,300,5000) -> 46*@6.3! ---
    d2 = json.load(open(STAR120))
    d2["config"]["tech"] = "all"
    keep2 = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_HMC", "Basement_33to74"}
    d2["atlas"]["children"] = [c for c in d2["atlas"]["children"] if c["name"] in keep2]
    for c in d2["atlas"]["children"]:
        if c["name"] == "Course_HMC":
            c["params"]["min_stars"] = 45
            c["params"]["max_stars"] = 46
            c["params"]["directive_weights"] = ZERO_ALL
            c["params"]["directive_rules"] = [
                {"has_100c": True, "weights": mk_w(**{
                    "Star::Collect": 250.0,
                    "Mission::ReachRedCoinStar": 200.0,
                    "RedCoin::Next": 150.0,
                    "Object::Break": 120.0,
                })},
            ]
            c["children"] = [
                {"kind": "StarCollect", "name": "HMCStar", "params": {"step": 500, "max_dist": 1200, "emit_pos": False}},
            ]
        elif c["name"] == "Basement_33to74":
            c["params"]["min_stars"] = 46
            c["params"]["max_stars"] = 46
            c["params"]["stage_bonus"] = 300
    atlas_b = os.path.join(WORK, "atlas_v041_stageB_46s.json")
    json.dump(d2, open(atlas_b, "w"), indent=2)

    run_b = os.path.join(OUT_DIR, "work_stageB_46s")
    shutil.rmtree(run_b, ignore_errors=True); os.makedirs(run_b, exist_ok=True)
    best_b = os.path.join(run_b, "best.m64")

    env["OSS_TRIAL_FROM"] = str(n_seed_b)
    env["OSS_TRIAL_GOAL"] = "stars:46@6.3"
    cmd_b = ["nice", "-n", "10", ATLAS_BIN, atlas_b, "0.60", "1", "--mode", "explore", "--seed", seed_b, "--out", run_b, "--export-m64", best_b]
    print(f"Stage B (36s 1T explore): f={n_seed_b} -> S2 (46*@6.3)...", flush=True)
    t1 = time.time()
    pb = subprocess.run(cmd_b, cwd=ROOT, env=env, capture_output=True, text=True, timeout=100)
    print(f"Stage B done in {time.time()-t1:.1f}s rc={pb.returncode}", flush=True)
    for ln in pb.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported")):
            print(" ", ln.strip(), flush=True)

    final_p = os.path.join(OUT_DIR, "v041_opt.m64")
    if not os.path.exists(best_b):
        print("Stage B did not export best.m64!")
        return
    _, raw_b = jc.load_m64(best_b)
    len_b = verify_and_save(jp_gen, hdr, jp_prev, raw_b, n_seed_b, final_p)
    if not len_b:
        return

    # --- STAGE C (90s 1T): Pure route-GA speedup from f=77664..len_b! ---
    run_c = os.path.join(OUT_DIR, "work_speedup_r1")
    shutil.rmtree(run_c, ignore_errors=True); os.makedirs(run_c, exist_ok=True)
    best_c = os.path.join(run_c, "best.m64")

    d3 = json.load(open(STAR120))
    d3["config"]["tech"] = "all"
    d3["atlas"]["children"] = [c for c in d3["atlas"]["children"] if c["name"] in keep2]
    for c in d3["atlas"]["children"]:
        if c["name"] in ("Course_HMC", "Basement_33to74"):
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
    atlas_c = os.path.join(WORK, "atlas_v041_speedup.json")
    json.dump(d3, open(atlas_c, "w"), indent=2)

    env3 = dict(os.environ)
    env3["RAYON_NUM_THREADS"] = "1"
    env3["OSS_SAVE_BUDGET_MB"] = "256"
    env3["OSS_MAX_SAVE_MB"] = "256"
    env3["OSS_ROM"] = jc.JP_ROM
    env3["OSS_TRIAL_FROM"] = str(len(jp_prev))
    env3["OSS_SPEED_FROM"] = "77664"
    env3["OSS_TRIAL_GOAL"] = "stars:46@6.3"
    env3["OSS_AUTO_SPEED"] = "0"
    env3["OSS_SPEED_EXPLORE"] = "0.00"
    env3["OSS_GA_TARGET"] = "route"
    env3["OSS_CORRIDOR"] = "1200"

    cmd_c = ["nice", "-n", "10", ATLAS_BIN, atlas_c, "1.50", "1", "--mode", "speedup", "--load-m64", final_p, "--out", run_c, "--export-m64", best_c]
    print(f"\nStage C (90s 1T route-GA speedup): f=77664..{len_b}...", flush=True)
    t2 = time.time()
    pc = subprocess.run(cmd_c, cwd=ROOT, env=env3, capture_output=True, text=True, timeout=180)
    print(f"Stage C done in {time.time()-t2:.1f}s rc={pc.returncode}", flush=True)
    if os.path.exists(best_c):
        _, raw_c = jc.load_m64(best_c)
        verify_and_save(jp_gen, hdr, jp_prev, raw_c, len(jp_prev), final_p)

if __name__ == "__main__":
    main()
