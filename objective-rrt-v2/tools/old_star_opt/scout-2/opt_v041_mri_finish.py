#!/usr/bin/env python3
"""Save clean Mr.I platform landing (f=77732, 166u from bhvMrI, c=93, rc=7) and run laser-focused 1T atlas_search
with ALL off-room HMC directives zeroed out so 100% of rollouts do:
  MrI::Circle (+5c -> 98c) -> RedCoin::Next (+2c -> 100c + S2 spawn) -> 100c (45*) -> S2 (46*) -> L6A3!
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
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2/v041_human")
ATLAS_BIN = os.path.join(ROOT, "target/release/atlas_search")
STAR120 = os.path.join(ROOT, "oss2/atlases/star120_jp.json")
os.makedirs(OUT_DIR, exist_ok=True)
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def stick_dir_exact(sj, ux, uz, mag=127, btn=0):
    ang = math.atan2(ux, uz)
    cam = sj.lakitu_yaw * (2.0 * math.pi / 65536.0)
    rel = ang - cam
    sx = int(round(mag * math.sin(rel)))
    sy = int(round(-mag * math.cos(rel)))
    return GamePad(btn, max(-128, min(127, sx)), max(-128, min(127, sy)))

def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v040.m64"))
    hdr, base_pads = jc.load_m64(os.path.join(WORK, "v041_human_rel2135.m64"))
    assert all(base_pads[i] == jp_prev[i] for i in range(len(jp_prev)))

    # Replay base_pads + clean jump_dive onto Mr.I platform (aim=(6780,6940), b=6, r=16, stop 4f before touchdown so atlas_search can land/brake/rollout cleanly!)
    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in base_pads: jg.step_game(p)
    MX, MY, MZ = 6700.0, 1020.0, 6820.0
    aim_x, aim_z = 6780.0, 6940.0
    extra = []
    for t in range(64): # stop 4f before touchdown (~y=1200 right over the Mr.I platform!)
        x, y, z = sj.pos
        dx, dz = aim_x - x, aim_z - z
        d = math.hypot(dx, dz) + 1e-9
        if t < 6:
            p = stick_dir_exact(sj, 0.0, -1.0, 127, 0)
        elif t < 22:
            p = stick_dir_exact(sj, dx/d, dz/d, 127, 0)
        else:
            dt = t - 22
            btn = 0x8000 if dt in (0, 1) else (0x4000 if dt == 4 else 0)
            p = stick_dir_exact(sj, dx/d, dz/d, 127, btn)
        jg.step_game(p); extra.append(p)
    seed_pads = list(base_pads) + extra
    seed_p = os.path.join(WORK, "v041_human_mri_approach.m64")
    jc.save_m64(seed_p, hdr, seed_pads)
    n_seed = len(seed_pads)
    print(f"Saved Mr.I approach seed {seed_p} ({n_seed}f): pos={tuple(round(v,1) for v in sj.pos)} c={sj.coins} rc={sj.red_coins} act={hex(sj.action)}", flush=True)

    # Build laser-focused atlas: ZERO ALL distracting HMC directives!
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
        "Coin::Collect": 0.0, "MrI::Circle": 0.0,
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
                {"has_100c": False, "max_coins": 97, "weights": mk_w(**{
                    "MrI::Circle": 200.0,
                    "Coin::Collect": 40.0,
                })},
                {"has_100c": False, "min_coins": 98, "max_coins": 99, "weights": mk_w(**{
                    "RedCoin::Next": 200.0,
                    "Coin::Collect": 80.0,
                    "Coins::Reach100": 80.0,
                    "Coins::Spawn100NearStar": 80.0,
                })},
                {"has_100c": False, "min_coins": 100, "weights": mk_w(**{
                    "Star::Collect": 200.0,
                })},
                {"has_100c": True, "weights": mk_w(**{
                    "Star::Collect": 200.0,
                    "RedCoin::Next": 150.0,
                    "Mission::ReachRedCoinStar": 120.0,
                })},
            ]
            # Keep only MrICircle + HMCStar facets!
            c["children"] = [
                {"kind": "MrICircle", "name": "HMCMrI", "params": {}},
                {"kind": "StarCollect", "name": "HMCStar", "params": {"step": 500, "max_dist": 1200, "emit_pos": False}},
            ]
        elif c["name"] == "Basement_33to74":
            c["params"]["min_stars"] = 46
            c["params"]["max_stars"] = 46
            c["params"]["stage_bonus"] = 300

    atlas_p = os.path.join(WORK, "atlas_v041_mri_laser.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    run_dir = os.path.join(OUT_DIR, "work_mri_laser")
    shutil.rmtree(run_dir, ignore_errors=True)
    os.makedirs(run_dir, exist_ok=True)
    best_m64 = os.path.join(run_dir, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OSS_TRIAL_GOAL"] = "stars:46@6.3"

    cmd = ["nice", "-n", "10", ATLAS_BIN, atlas_p, "1.25", "1", "--mode", "explore", "--seed", seed_p, "--out", run_dir, "--export-m64", best_m64]
    print(f"Running 75s 1T laser atlas_search from f={n_seed} -> stars:46@6.3...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=150)
    print(f"Done in {time.time()-t0:.1f}s rc={proc.returncode}", flush=True)
    open(os.path.join(run_dir, "stdout.log"), "w").write(proc.stdout + "\n---STDERR---\n" + proc.stderr)
    for ln in proc.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported", "best=")):
            print(" ", ln.strip(), flush=True)

    # Print stats summary
    sp = os.path.join(run_dir, "stats.json")
    if os.path.exists(sp):
        st = json.load(open(sp))
        print("GA kinds:", {k: (v["tried"], v["succ"], v["met"], v["added"]) for k, v in st["ga"]["kinds"].items()}, flush=True)

    if not os.path.exists(best_m64):
        print("No best.m64 exported!")
        return
    _, raw_out = jc.load_m64(best_m64)
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    trim_len = None
    for i, p in enumerate(raw_out):
        g.step_game(p)
        if i >= n_seed and s.level == 6 and s.area == 3 and s.stars == 46:
            trim_len = i + 1; break
    if not trim_len:
        print(f"Did not reach 46*@6.3! end: L{s.level}A{s.area} st={s.stars} c={s.coins} rc={s.red_coins} len={len(raw_out)}")
        return

    s.refresh_base()
    hmc_mask = jc.read_u16(s.base, jc.JP["gSaveBuffer"] + 0x0C + 5) & 0xFF
    hmc_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (hmc_mask >> i) & 1]
    assert (hmc_mask & 0x42) == 0x42, f"Wrong HMC stars: {hmc_stars}"
    assert all(raw_out[i] == jp_prev[i] for i in range(len(jp_prev))), "Prefix mismatch!"

    final_p = os.path.join(OUT_DIR, "v041_opt.m64")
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
    print(f"\n[VERIFIED #3 V041 HUMAN PATH!!] {final_p}")
    print(f"  frames={len(vpads)} | chain +9030f -> {new_dur-us_dur:+d}f (SAVED {chain_dur-new_dur}f vs chain! {81780-len(vpads):+d}f faster than scout-5!)")
    print(f"  end=L{s2.level}A{s2.area} st={s2.stars} hmc_mask={hex(m2)} {st2} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} rng={hex(s2.rng)}")

if __name__ == "__main__":
    main()
