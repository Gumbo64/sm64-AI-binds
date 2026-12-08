#!/usr/bin/env python3
"""Solve #3 V041 HMC:100c+S2 cleanly from v041_k20_95c_8rc.m64 (f=77,883, c=95, rc=8, HMC:S2 ALREADY SPAWNED!):
1. Walk/slope-kick cleanly through floor coin (6574,0,3614) [c=96] -> NE door (5911,-204,870) -> 9-coin room (~f=78,350).
2. Stage A (45s 1T explore): defeat Scuttlebug(s) / smash box -> 100c (45*@7.1)!
3. Stage B (75s 1T explore): walk west -> elevator/wall-kick up to y=205 -> door (3817,205,870) -> HMC:S2 (4000,300,5000) -> 46*@6.3!
4. Stage C (90s 1T speedup): pure route-GA polish on f=77,880..end!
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


def pad_toward(s, tx, tz, btn=0, mag=127):
    dx = tx - s.pos[0]
    dz = tz - s.pos[2]
    if dx * dx + dz * dz < 1.0:
        return GamePad(btn, 0, 0)
    ang = math.atan2(dx, dz)
    cam = s.lakitu_yaw * (2.0 * math.pi / 65536.0)
    rel = ang - cam
    sx = int(round(mag * math.sin(rel)))
    sy = int(round(-mag * math.cos(rel)))
    return GamePad(btn, max(-128, min(127, sx)), max(-128, min(127, sy)))


def verify_and_save(jp_gen, hdr, jp_prev, raw_out, n_from, final_p):
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    trim_len = None
    for i, p in enumerate(raw_out):
        g.step_game(p)
        if i >= n_from and s.level == 6 and s.area == 3 and s.stars == 46:
            trim_len = i + 1
            break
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
    g2 = jp_gen.create_game()
    s2 = jc.FastState(g2, jc.JP)
    for p in vpads:
        g2.step_game(p)
    s2.refresh_base()
    m2 = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 5) & 0xFF
    st2 = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (m2 >> i) & 1]
    assert crc == 0x4EAA3D0E and cc == 0x004A
    assert s2.stars == 46 and s2.level == 6 and s2.area == 3 and (m2 & 0x42) == 0x42

    us_dur = 57708 - 54773  # 2935f
    chain_dur = 87168 - 75203  # 11965f (+9030f)
    new_dur = len(vpads) - len(jp_prev)
    print(f"\n[VERIFIED #3 V041 HUMAN PATH!!] {final_p}", flush=True)
    print(
        f"  frames={len(vpads)} | chain +9030f -> {new_dur-us_dur:+d}f "
        f"(SAVED {chain_dur-new_dur}f vs chain! {81780-len(vpads):+d}f faster than scout-5!)",
        flush=True,
    )
    print(
        f"  end=L{s2.level}A{s2.area} st={s2.stars} hmc_mask={hex(m2)} {st2} "
        f"pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} rng={hex(s2.rng)}",
        flush=True,
    )
    return len(vpads)


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v040.m64"))
    hdr, pads = jc.load_m64(os.path.join(WORK, "v041_k20_95c_8rc.m64"))

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in pads:
        g.step_game(p)

    extra = []
    # Phase 1: Grab floor coin (6574, 3614) -> c=96, then line up at (6174, 2535)!
    for _ in range(130):
        if s.coins >= 96:
            break
        p = pad_toward(s, 6574, 3614)
        g.step_game(p)
        extra.append(p)
    for _ in range(90):
        if math.hypot(6174 - s.pos[0], 2535 - s.pos[2]) < 55:
            break
        p = pad_toward(s, 6174, 2535)
        g.step_game(p)
        extra.append(p)

    # Phase 2: Slope-kick up z=2430..1550 -> drop to (5980,-204,1080) -> door (5911,-204,870)!
    land_cnt = 0
    for _ in range(240):
        if s.pos[2] < 500:
            break
        if s.pos[2] > 1530:
            if s.action in (0x4000470, 0x4000471):
                land_cnt += 1
                btn = 0xC000 if (land_cnt == 4) else 0x8000
            else:
                land_cnt = 0
                if s.pos[2] < 2430 and s.action in (0x4000440, 0x8C0453):
                    btn = 0x8000
                elif s.action in (0x3000885, 0x3000880, 0x18008AC):
                    btn = 0x8000
                else:
                    btn = 0
            p = pad_toward(s, 6075, 1480, btn=btn)
        elif s.pos[2] > 1180:
            p = pad_toward(s, 6000, 1080, btn=0)
        else:
            p = pad_toward(s, 5911, 450, btn=0)
        g.step_game(p)
        extra.append(p)

    # Phase 3: Walk down ramp to (4700, -1000, -1100) right next to the 2 Scuttlebugs & Exclamation Box!
    wps3 = [(5860, 255, 100), (4550, 255, 150), (4550, -900, 150)]
    wi3 = 0
    for _ in range(200):
        tx, tz, rad = wps3[wi3]
        if math.hypot(tx - s.pos[0], tz - s.pos[2]) < rad:
            wi3 += 1
            if wi3 >= len(wps3):
                break
            tx, tz, rad = wps3[wi3]
        p = pad_toward(s, tx, tz)
        g.step_game(p)
        extra.append(p)

    seed_9c = os.path.join(WORK, "v041_k20_in_9coin_room.m64")
    pads_9c = list(pads) + extra
    jc.save_m64(seed_9c, hdr, pads_9c)
    n_9c = len(pads_9c)
    print(f"Saved 9-coin-room seed {seed_9c} ({n_9c}f): pos={tuple(round(v,1) for v in s.pos)} c={s.coins} rc={s.red_coins} act={hex(s.action)}", flush=True)
    assert s.coins == 96 and s.red_coins == 8 and s.pos[2] < -700

    # --- STAGE A (45s 1T explore): Right next to 9 coins -> 4 coins -> 100c (45*@7.1)! ---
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
            c["params"]["directive_weights"] = {}
            c["params"]["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_coins": 99,
                    "weights": {
                        "Enemy::Defeat": 220.0,
                        "Object::Break": 220.0,
                        "Coin::Collect": 220.0,
                        "Coins::Reach100": 180.0,
                        "Coins::ClusterTour": 120.0,
                        "Door::Enter": 0.0,
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "Hmc::MetalSwitch": 0.0,
                        "Hmc::DriveCoin": 0.0,
                        "BlueCoinSwitch::Press": 0.0,
                        "BlueCoinSwitch::Run": 0.0,
                        "BlueCoinSwitch::Chain": 0.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": 100,
                    "weights": {
                        "Star::Collect": 250.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                    },
                },
            ]
    atlas_a = os.path.join(WORK, "atlas_v041_9c_stageA.json")
    json.dump(d, open(atlas_a, "w"), indent=2)

    run_a = os.path.join(OUT_DIR, "work_9c_stageA")
    shutil.rmtree(run_a, ignore_errors=True)
    os.makedirs(run_a, exist_ok=True)
    best_a = os.path.join(run_a, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_9c)
    env["OSS_TRIAL_GOAL"] = "stars:45@7.1"

    cmd_a = ["nice", "-n", "10", ATLAS_BIN, atlas_a, "0.75", "1", "--mode", "explore", "--seed", seed_9c, "--out", run_a, "--export-m64", best_a]
    print(f"Stage A (45s 1T explore): f={n_9c} (96c, 8/8 RC, S2 spawned!) -> 100c (45*@7.1)...", flush=True)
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
    ga = jp_gen.create_game()
    sa = jc.FastState(ga, jc.JP)
    ctrl_45 = None
    for i, p in enumerate(pads_a):
        ga.step_game(p)
        if i >= n_9c and sa.stars == 45 and sa.action == 0xC400201 and sa.time_stop == 0:
            ctrl_45 = i + 1
            break
    sa.refresh_base()
    mask_a = jc.read_u16(sa.base, jc.JP["gSaveBuffer"] + 0x0C + 5) & 0xFF
    print(f"Stage A end: len={len(pads_a)} ctrl_45={ctrl_45} L{sa.level}A{sa.area} st={sa.stars} c={sa.coins} rc={sa.red_coins} mask={hex(mask_a)} pos={tuple(round(v,1) for v in sa.pos)} act={hex(sa.action)}", flush=True)
    if sa.stars != 45 or (mask_a & 0x40) == 0:
        print("Stage A did not collect 100c (45*)!")
        return

    seed_b_pads = list(pads_a[:ctrl_45]) if ctrl_45 else list(pads_a)
    if not ctrl_45:
        for k in range(200):
            p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
            ga.step_game(p)
            seed_b_pads.append(p)
            if sa.action == 0xC400201 and sa.time_stop == 0:
                break
    seed_b = os.path.join(WORK, "v041_9c_post100c.m64")
    jc.save_m64(seed_b, hdr, seed_b_pads)
    n_seed_b = len(seed_b_pads)
    print(f"Saved Stage B seed {seed_b} ({n_seed_b}f): st={sa.stars} c={sa.coins} rc={sa.red_coins} pos={tuple(round(v,1) for v in sa.pos)}", flush=True)

    # --- STAGE B (75s 1T explore): Walk west -> elevator/wall-kick to y=205 -> door (3817,205,870) -> S2 (4000,300,5000) -> 46*@6.3! ---
    d2 = json.load(open(STAR120))
    d2["config"]["tech"] = "all"
    keep2 = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_HMC", "Basement_33to74"}
    d2["atlas"]["children"] = [c for c in d2["atlas"]["children"] if c["name"] in keep2]
    for c in d2["atlas"]["children"]:
        if c["name"] == "Course_HMC":
            c["params"]["min_stars"] = 45
            c["params"]["max_stars"] = 46
            c["params"]["directive_weights"] = {}
            c["params"]["directive_rules"] = [
                {
                    "has_100c": True,
                    "weights": {
                        "Star::Collect": 250.0,
                        "Mission::ReachRedCoinStar": 250.0,
                        "Door::Enter": 200.0,
                        "Platform::Ride": 160.0,
                        "Platform::ApexJump": 120.0,
                        "Pole::Climb": 120.0,
                        "Mission::ReachStar": 0.0,
                        "Hmc::MetalSwitch": 0.0,
                        "Hmc::DriveCoin": 0.0,
                        "BlueCoinSwitch::Press": 0.0,
                        "BlueCoinSwitch::Run": 0.0,
                        "BlueCoinSwitch::Chain": 0.0,
                    },
                }
            ]
        elif c["name"] == "Basement_33to74":
            c["params"]["min_stars"] = 46
            c["params"]["max_stars"] = 46
            c["params"]["stage_bonus"] = 300
    atlas_b = os.path.join(WORK, "atlas_v041_9c_stageB.json")
    json.dump(d2, open(atlas_b, "w"), indent=2)

    run_b = os.path.join(OUT_DIR, "work_9c_stageB")
    shutil.rmtree(run_b, ignore_errors=True)
    os.makedirs(run_b, exist_ok=True)
    best_b = os.path.join(run_b, "best.m64")

    env["OSS_TRIAL_FROM"] = str(n_seed_b)
    env["OSS_TRIAL_GOAL"] = "stars:46@6.3"
    cmd_b = ["nice", "-n", "10", ATLAS_BIN, atlas_b, "1.25", "1", "--mode", "explore", "--seed", seed_b, "--out", run_b, "--export-m64", best_b]
    print(f"Stage B (75s 1T explore): f={n_seed_b} -> y=205 -> door (3817,205,870) -> S2 (4000,300,5000) -> 46*@6.3...", flush=True)
    t1 = time.time()
    pb = subprocess.run(cmd_b, cwd=ROOT, env=env, capture_output=True, text=True, timeout=160)
    print(f"Stage B done in {time.time()-t1:.1f}s rc={pb.returncode}", flush=True)
    for ln in pb.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported")):
            print(" ", ln.strip(), flush=True)
    spb = os.path.join(run_b, "stats.json")
    if os.path.exists(spb):
        stb = json.load(open(spb))
        print("Stage B GA kinds:", {k: (v["tried"], v["succ"], v["met"], v["added"]) for k, v in stb["ga"]["kinds"].items()}, flush=True)

    final_p = os.path.join(OUT_DIR, "v041_opt.m64")
    if not os.path.exists(best_b):
        print("Stage B did not export best.m64!")
        return
    _, raw_b = jc.load_m64(best_b)
    len_b = verify_and_save(jp_gen, hdr, jp_prev, raw_b, n_seed_b, final_p)
    if not len_b:
        return

    # --- STAGE C (90s 1T speedup): Polish f=77,880..len_b! ---
    run_c = os.path.join(OUT_DIR, "work_9c_speedup")
    shutil.rmtree(run_c, ignore_errors=True)
    os.makedirs(run_c, exist_ok=True)
    best_c = os.path.join(run_c, "best.m64")

    d3 = json.load(open(STAR120))
    d3["config"]["tech"] = "all"
    d3["atlas"]["children"] = [c for c in d3["atlas"]["children"] if c["name"] in keep2]
    for c in d3["atlas"]["children"]:
        if c["name"] in ("Course_HMC", "Basement_33to74"):
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
    atlas_c = os.path.join(WORK, "atlas_v041_9c_speedup.json")
    json.dump(d3, open(atlas_c, "w"), indent=2)

    env3 = dict(os.environ)
    env3["RAYON_NUM_THREADS"] = "1"
    env3["OSS_SAVE_BUDGET_MB"] = "256"
    env3["OSS_MAX_SAVE_MB"] = "256"
    env3["OSS_ROM"] = jc.JP_ROM
    env3["OSS_TRIAL_FROM"] = str(len(jp_prev))
    env3["OSS_SPEED_FROM"] = str(len(pads) - 10)
    env3["OSS_TRIAL_GOAL"] = "stars:46@6.3"
    env3["OSS_AUTO_SPEED"] = "0"
    env3["OSS_SPEED_EXPLORE"] = "0.00"
    env3["OSS_GA_TARGET"] = "route"
    env3["OSS_CORRIDOR"] = "1200"

    cmd_c = ["nice", "-n", "10", ATLAS_BIN, atlas_c, "1.50", "1", "--mode", "speedup", "--load-m64", final_p, "--out", run_c, "--export-m64", best_c]
    print(f"\nStage C (90s 1T route-GA speedup): f={len(pads)-10}..{len_b}...", flush=True)
    t2 = time.time()
    pc = subprocess.run(cmd_c, cwd=ROOT, env=env3, capture_output=True, text=True, timeout=180)
    print(f"Stage C done in {time.time()-t2:.1f}s rc={pc.returncode}", flush=True)
    if os.path.exists(best_c):
        _, raw_c = jc.load_m64(best_c)
        verify_and_save(jp_gen, hdr, jp_prev, raw_c, len(jp_prev), final_p)


if __name__ == "__main__":
    main()
