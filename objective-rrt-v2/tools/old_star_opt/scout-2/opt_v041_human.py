#!/usr/bin/env python3
"""Solve #3 V041 HMC:100c+S2 on the HUMAN 7310M PATH (0 Toxic Maze detour!):
1. Find minimal-overhead legal Basement L6A3 dust RNG shift hitting >=95c on nudge1294 (k=20/14/100/etc.).
2. Branch at rel=2135 (c>=93, rc=7, pos=(6418,2048,5229) right above bhvMrI (6700,1020,6820)).
3. Run 1T atlas_search (nice -n 10) with MrICircle + MrI::Circle:
   drop -> kill bhvMrI (+5c -> 98c) -> RC#8 (+2c -> 100c + S2 spawn) -> 100c (45*) -> S2 (46*) -> L6A3!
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

def sm64_rng_next(v):
    if v == 0x560A: v = 0
    s0 = ((v & 0xFF) << 8) ^ v
    v = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ v
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0:
        v = 0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
    else:
        v = s1 ^ 0x8180
    return v & 0xFFFF

def stick_toward(sj, tx, tz, mag=127, btn=0):
    dx = tx - sj.pos[0]; dz = tz - sj.pos[2]
    n = math.hypot(dx, dz) + 1e-9
    ux, uz = dx / n, dz / n
    cam = sj.lakitu_yaw * (2.0 * math.pi / 65536.0)
    s, c = math.sin(cam), math.cos(cam)
    sx = int(round(mag * (-ux * c - uz * s)))
    sy = int(round(mag * (-ux * s + uz * c)))
    return GamePad(btn, max(-128, min(127, sx)), max(-128, min(127, sy)))

def find_best_basement_seed(jp_gen):
    hdr, seed_pads = jc.load_m64(os.path.join(ROOT, "tools/old_star_opt/scout-5/v041_93c_8rc_seed.m64"))
    _, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v040.m64"))
    assert all(seed_pads[i] == jp_prev[i] for i in range(len(jp_prev)))

    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in seed_pads[:75368]: jg.step_game(p)
    snap_b = jc.dump_mutable(jp_gen, jg)
    r0 = sj.rng
    rng_to_k = {r0: 0}
    cur = r0
    for k in range(1, 3001):
        cur = sm64_rng_next(cur)
        if cur not in rng_to_k: rng_to_k[cur] = k

    # Harvest legally reachable k values using FIXED GamePad(btn, sx, sy)!
    reached_k = {}
    for tz_off in [-300, -150, 0, 150, 300]:
        for tx_off in [-100, -40, 0, 40]:
            for det_f in range(1, 32):
                for mode in ("walk", "dive", "crouch", "skid"):
                    if mode == "dive" and det_f < 5: continue
                    if mode == "crouch" and det_f < 5: continue
                    if mode == "skid" and det_f < 8: continue
                    jc.restore_mutable(jp_gen, jg, snap_b)
                    pads_try = []
                    for t in range(det_f):
                        if mode == "dive" and t == 3:
                            p = stick_toward(sj, 3143.0 + tx_off, -2662.0 + tz_off, 127, 0x4000)
                        elif mode == "crouch" and t >= 3:
                            p = stick_toward(sj, 3143.0 + tx_off, -2662.0 + tz_off, 127, 0x2000)
                        elif mode == "skid" and t >= det_f // 2:
                            p = stick_toward(sj, 3143.0 - tx_off, -2662.0 - tz_off, 127, 0)
                        else:
                            p = stick_toward(sj, 3143.0 + tx_off, -2662.0 + tz_off, 110, 0)
                        jg.step_game(p); pads_try.append(p)
                    entered = False
                    for t in range(42):
                        on_g = (sj.action & 0x800) == 0 and sj.action != 0x1300
                        btn = 0x8000 if (on_g and sj.pos[0] < 3125 and (t % 3 == 0)) else 0
                        p = stick_toward(sj, 2670.0, -2662.0, 127, btn)
                        jg.step_game(p); pads_try.append(p)
                        if sj.action == 0x1300:
                            entered = True; break
                    if entered:
                        k = rng_to_k.get(sj.rng, -1)
                        ovh = len(pads_try) - 24
                        if k >= 0 and (k not in reached_k or ovh < reached_k[k][0]):
                            reached_k[k] = (ovh, sj.rng, list(pads_try))

    print(f"Legally reachable Basement k values (fixed GamePad!): {len(reached_k)} distinct! sample={sorted([(k, v[0]) for k, v in reached_k.items()])[:25]}", flush=True)

    # Known good k values from our exhaustive scan + test ALL reached_k!
    warp_act_pads = seed_pads[75392:75513]
    tail_pads = seed_pads[75513:]
    hits = []
    for k, (ovh, r_exp, b_pads) in sorted(reached_k.items()):
        jc.restore_mutable(jp_gen, jg, snap_b)
        for p in b_pads: jg.step_game(p)
        wa_pads = []
        for p in warp_act_pads:
            jg.step_game(p); wa_pads.append(p)
            if sj.level == 7 and sj.area == 1: break
        if not (sj.level == 7 and sj.area == 1):
            for t in range(40):
                p = GamePad(0x8000 if (t % 2 == 0) else 0, 0, 0)
                jg.step_game(p); wa_pads.append(p)
                if sj.level == 7 and sj.area == 1: break
        if not (sj.level == 7 and sj.area == 1): continue
        for p in tail_pads: jg.step_game(p)
        if sj.coins >= 95 and sj.red_coins == 8:
            print(f"  [HIT] k={k:3d} ovh={ovh:+3d}f rng={hex(r_exp)} -> c={sj.coins} rc={sj.red_coins} pos={tuple(round(v,1) for v in sj.pos)}", flush=True)
            hits.append((sj.coins, -ovh, k, r_exp, b_pads, wa_pads))

    assert hits, "No legal >=95c Basement hit found!"
    # Pick best (highest coins, then smallest overhead; prefer >=95c with min overhead)
    hits.sort(key=lambda x: (x[0], x[1]), reverse=True)
    # Also check fastest >=95c vs highest coins!
    fastest_95 = max(hits, key=lambda x: (1 if x[0] >= 95 else 0, x[1], x[0]))
    top = hits[0] if (hits[0][0] >= 97 or (-hits[0][1] - (-fastest_95[1])) <= 15) else fastest_95
    c_end, neg_ovh, k_best, r_best, b_pads, wa_pads = top
    print(f"SELECTED SEED: k={k_best} ovh={-neg_ovh:+d}f rng={hex(r_best)} -> end_c={c_end} rc=8!", flush=True)

    # Build seed truncated at rel=2135 (right on upper ledge above bhvMrI, c>=93, rc=7!)
    seed_2135 = list(seed_pads[:75368]) + b_pads + wa_pads + list(tail_pads[:2135])
    seed_p = os.path.join(WORK, "v041_human_rel2135.m64")
    jc.save_m64(seed_p, hdr, seed_2135)

    # Verify seed_p continuously from Frame 0!
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in seed_2135: g.step_game(p)
    print(f"Verified seed {seed_p}: {len(seed_2135)}f | L{s.level}A{s.area} st={s.stars} c={s.coins} rc={s.red_coins} pos={tuple(round(v,1) for v in s.pos)} act={hex(s.action)}", flush=True)
    assert s.level == 7 and s.area == 1 and s.coins >= 93 and s.red_coins == 7
    return hdr, jp_prev, seed_p, len(seed_2135)

def run_search(jp_gen, hdr, jp_prev, seed_p, n_seed):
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
            c["params"]["directive_weights"] = {}
            c["params"]["directive_rules"] = [
                {"has_100c": False, "max_coins": 97, "weights": {
                    "MrI::Circle": 140.0,
                    "Coin::Collect": 60.0,
                    "Coins::Reach100": 40.0,
                    "RedCoin::Next": 15.0,
                    "Star::Collect": 0.0,
                    "Mission::ReachStar": 0.0,
                    "Mission::ReachRedCoinStar": 0.0,
                }},
                {"has_100c": False, "min_coins": 98, "max_coins": 99, "weights": {
                    "RedCoin::Next": 120.0,
                    "Coin::Collect": 90.0,
                    "Coins::Reach100": 90.0,
                    "Coins::Spawn100NearStar": 90.0,
                    "Star::Collect": 0.0,
                    "Mission::ReachStar": 0.0,
                    "Mission::ReachRedCoinStar": 0.0,
                }},
                {"has_100c": False, "min_coins": 100, "weights": {
                    "Star::Collect": 120.0,
                    "Mission::ReachStar": 0.0,
                    "Mission::ReachRedCoinStar": 0.0,
                }},
                {"has_100c": True, "weights": {
                    "Star::Collect": 120.0,
                    "RedCoin::Next": 100.0,
                    "Mission::ReachRedCoinStar": 80.0,
                    "Mission::ReachStar": 0.0,
                }},
            ]
            # Ensure MrICircle facet is present!
            if not any(ch.get("kind") == "MrICircle" for ch in c.get("children", [])):
                c.setdefault("children", []).append({"kind": "MrICircle", "name": "HMCMrI", "params": {}})
        elif c["name"] == "Basement_33to74":
            c["params"]["min_stars"] = 46
            c["params"]["max_stars"] = 46
            c["params"]["stage_bonus"] = 250

    atlas_p = os.path.join(WORK, "atlas_v041_human.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    run_dir = os.path.join(OUT_DIR, "work_explore")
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

    cmd = ["nice", "-n", "10", ATLAS_BIN, atlas_p, "1.50", "1", "--mode", "explore", "--seed", seed_p, "--out", run_dir, "--export-m64", best_m64]
    print(f"\nRunning 90s 1T atlas_search from {seed_p} (f={n_seed}, goal=stars:46@6.3)...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    print(f"Done in {time.time()-t0:.1f}s rc={proc.returncode}", flush=True)
    open(os.path.join(run_dir, "stdout.log"), "w").write(proc.stdout + "\n---STDERR---\n" + proc.stderr)
    for ln in proc.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported", "best=")):
            print(" ", ln.strip(), flush=True)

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
    assert "S2" in hmc_stars and "100c" in hmc_stars, f"Wrong HMC stars: {hmc_stars}"
    assert all(raw_out[i] == jp_prev[i] for i in range(len(jp_prev))), "Prefix mismatch!"

    final_p = os.path.join(OUT_DIR, "v041_opt.m64")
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
    print(f"\n[VERIFIED #3 V041 HUMAN PATH!!] {final_p}")
    print(f"  frames={len(vpads)} | chain +9030f -> {new_dur-us_dur:+d}f (SAVED {chain_dur-new_dur}f vs chain! {81780-len(vpads):+d}f faster than scout-5!)")
    print(f"  end=L{s2.level}A{s2.area} st={s2.stars} hmc_mask={hex(m2)} {st2} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} rng={hex(s2.rng)}")

if __name__ == "__main__":
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, jp_prev, seed_p, n_seed = find_best_basement_seed(jp_gen)
    run_search(jp_gen, hdr, jp_prev, seed_p, n_seed)
