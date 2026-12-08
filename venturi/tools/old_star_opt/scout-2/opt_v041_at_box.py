#!/usr/bin/env python3
"""Save exact midair approach right in front of BreakableBox RC#8 (f=78405, pos~(6430,1530,4450), c=98, rc=7),
run 45s 1T atlas_search -> smash box -> RC#8 (100c, 45*) + S2 spawn (4000,300,5000) -> S2 (46*) -> L6A3!
Then immediately run 90s 1T pure route-GA speedup from f=77664..end to crush the total delta!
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
    hdr, pads = jc.load_m64(os.path.join(WORK, "v041_human_1024_idle.m64"))

    # Replay exact nf=26, j1_z=2900, dive=3 up to t=103 (right on roof of BreakableBox at (6320, 1224, 4972))
    # Save BOTH t=78 (start of Triple Jump, BEFORE diving so atlas_search can choose exact dive/kick/GP!) AND t=103!
    # Actually stopping at t=76 (right at Triple Jump launch on z=3550!) gives atlas_search full freedom to steer/GP/punch box!
    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in pads: jg.step_game(p)
    extra = []
    st = 0; j1_t = 0; j2_t = 0; j3_t = 0
    for t in range(104):
        x, y, z = sj.pos
        if t < 26:
            dx, dz = 6720.0 - x, 2750.0 - z; d = math.hypot(dx, dz) + 1e-9
            p = stick_dir_exact(sj, dx/d, dz/d, 127, 0)
        else:
            tx, tz = (6600.0, 3620.0) if (st < 3 and z < 3500) else (6260.0, 4960.0)
            dx, dz = tx - x, tz - z; d = math.hypot(dx, dz) + 1e-9
            on_g = (sj.action & 0x800) == 0 and y <= 1025
            btn = 0
            if st == 0 and z >= 2900 and on_g and sj.fvel >= 14: btn = 0x8000; st = 1; j1_t = t
            elif st == 1 and on_g and t > j1_t + 4: btn = 0x8000; st = 2; j2_t = t
            elif st == 2 and on_g and t > j2_t + 4: btn = 0x8000; st = 3; j3_t = t
            elif st == 3:
                dt = t - j3_t
                if dt < 3: btn = 0x8000
                elif dt == 3: btn = 0x4000
            p = stick_dir_exact(sj, dx/d, dz/d, 127, btn)
        jg.step_game(p); extra.append(p)
    seed_p = os.path.join(WORK, "v041_human_at_box.m64")
    jc.save_m64(seed_p, hdr, list(pads) + extra)
    # Set OSS_TRIAL_FROM to j3_t - 2 so atlas_search can explore BOTH mid-flight before the box AND right on top of the box!
    n_from = len(pads) + j3_t - 2
    print(f"Saved at-box seed {seed_p} ({len(pads)+len(extra)}f, j3_t={j3_t}, trial_from={n_from}): end_pos={tuple(round(v,1) for v in sj.pos)} c={sj.coins} rc={sj.red_coins}", flush=True)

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
                    "Object::Break": 250.0,
                    "RedCoin::Next": 200.0,
                    "Coins::Reach100": 80.0,
                    "Coins::Spawn100NearStar": 80.0,
                })},
                {"has_100c": False, "min_coins": 100, "weights": mk_w(**{
                    "Star::Collect": 250.0,
                })},
                {"has_100c": True, "weights": mk_w(**{
                    "Star::Collect": 250.0,
                    "Mission::ReachRedCoinStar": 200.0,
                    "RedCoin::Next": 200.0,
                    "Object::Break": 150.0,
                })},
            ]
            c["children"] = [
                {"kind": "StarCollect", "name": "HMCStar", "params": {"step": 500, "max_dist": 1200, "emit_pos": False}},
            ]
        elif c["name"] == "Basement_33to74":
            c["params"]["min_stars"] = 46
            c["params"]["max_stars"] = 46
            c["params"]["stage_bonus"] = 300

    atlas_p = os.path.join(WORK, "atlas_v041_atbox.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    run1 = os.path.join(OUT_DIR, "work_atbox")
    shutil.rmtree(run1, ignore_errors=True); os.makedirs(run1, exist_ok=True)
    best1 = os.path.join(run1, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_from)
    env["OSS_TRIAL_GOAL"] = "stars:46@6.3"

    cmd1 = ["nice", "-n", "10", ATLAS_BIN, atlas_p, "1.00", "1", "--mode", "explore", "--seed", seed_p, "--out", run1, "--export-m64", best1]
    print(f"Stage 1 (60s 1T explore): f={n_from} -> smash box RC#8 -> 100c (45*) -> S2 (46*) -> L6A3...", flush=True)
    t0 = time.time()
    p1 = subprocess.run(cmd1, cwd=ROOT, env=env, capture_output=True, text=True, timeout=140)
    print(f"Stage 1 done in {time.time()-t0:.1f}s rc={p1.returncode}", flush=True)
    open(os.path.join(run1, "stdout.log"), "w").write(p1.stdout + "\n---STDERR---\n" + p1.stderr)
    for ln in p1.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported")):
            print(" ", ln.strip(), flush=True)
    sp1 = os.path.join(run1, "stats.json")
    if os.path.exists(sp1):
        st1 = json.load(open(sp1))
        print("Stage 1 GA kinds:", {k: (v["tried"], v["succ"], v["met"], v["added"]) for k, v in st1["ga"]["kinds"].items()}, flush=True)

    final_p = os.path.join(OUT_DIR, "v041_opt.m64")
    if not os.path.exists(best1):
        print("Stage 1 did not export best.m64!")
        return
    _, raw1 = jc.load_m64(best1)
    len1 = verify_and_save(jp_gen, hdr, jp_prev, raw1, n_from, final_p)
    if not len1:
        return

    # --- STAGE 2: 90s 1T pure route-GA speedup from f=77664..len1! ---
    run2 = os.path.join(OUT_DIR, "work_speedup_r1")
    shutil.rmtree(run2, ignore_errors=True); os.makedirs(run2, exist_ok=True)
    best2 = os.path.join(run2, "best.m64")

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
    print(f"\nStage 2 (90s 1T pure route-GA speedup): f=77664..{len1}...", flush=True)
    t1 = time.time()
    p2 = subprocess.run(cmd2, cwd=ROOT, env=env2, capture_output=True, text=True, timeout=180)
    print(f"Stage 2 done in {time.time()-t1:.1f}s rc={p2.returncode}", flush=True)
    if os.path.exists(best2):
        _, raw2 = jc.load_m64(best2)
        verify_and_save(jp_gen, hdr, jp_prev, raw2, len(jp_prev), final_p)

if __name__ == "__main__":
    main()
