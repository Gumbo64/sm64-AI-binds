#!/usr/bin/env python3
"""Finish #3 V041 HMC:100c+S2 HUMAN PATH from v041_human_on_1024.m64 (f=78301, pos=(6564,1024,3176), c=98, rc=7):
1. Climb up ledge (A) onto y=1024 catwalk (~6620, 1024, 3200) — right on top of US u=57145!
2. Stage 1 (75s 1T Drop-1+2 --mode speedup --guide-m64 US u=57142..57708): graft/break box RC#8 -> 100c (45*) -> S2 (46*) -> L6A3!
3. Stage 2 (90s 1T --mode speedup OSS_SPEED_FROM=77664): shave Mr.I + run + wallkick + RC#8 + S2!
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
US_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
US_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64"
os.makedirs(OUT_DIR, exist_ok=True)
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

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
    hdr, pads1024 = jc.load_m64(os.path.join(WORK, "v041_human_on_1024.m64"))

    # Step 1: climb up ledge cleanly (release A 1f, press A -> ACT_LEDGE_CLIMB_FAST -> ACT_IDLE on y=1024!)
    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in pads1024: jg.step_game(p)
    extra = []
    for t in range(25):
        p = GamePad(0x8000 if t == 1 else 0, 0, 0)
        jg.step_game(p); extra.append(p)
        if sj.action == 0xC400201:
            break
    seed_pads = list(pads1024) + extra
    seed_p = os.path.join(WORK, "v041_human_1024_idle.m64")
    jc.save_m64(seed_p, hdr, seed_pads)
    n_seed = len(seed_pads)
    print(f"Saved standing y=1024 catwalk seed {seed_p} ({n_seed}f): pos={tuple(round(v,1) for v in sj.pos)} act={hex(sj.action)} c={sj.coins} rc={sj.red_coins}", flush=True)

    BLOCK_OFFROOM = {
        "Hmc::MetalSwitch": 0.0, "Door::Enter": 0.0, "BlueCoinSwitch::Press": 0.0,
        "BlueCoinSwitch::Run": 0.0, "BlueCoinSwitch::Chain": 0.0, "HiddenBlueCoin::Collect": 0.0,
        "Coins::ClusterTour": 0.0, "Coins::Milestone": 0.0, "TwoStar::CoinRun": 0.0,
        "TwoStar::WingRing": 0.0, "Npc::Talk": 0.0, "WarpFloor::Enter": 0.0,
        "Rng::Toggle": 0.0, "Tech::FastExit": 0.0, "MrI::Circle": 0.0,
        "Mission::ReachStar": 0.0, "Star::Collect": 0.0, "Mission::ReachRedCoinStar": 0.0,
    }
    def mk_w(**kw):
        w = dict(BLOCK_OFFROOM); w.update(kw); return w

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
            c["params"]["directive_weights"] = BLOCK_OFFROOM
            c["params"]["directive_rules"] = [
                {"has_100c": False, "max_coins": 99, "weights": mk_w(**{
                    "Object::Break": 200.0,
                    "RedCoin::Next": 200.0,
                    "Coins::Reach100": 80.0,
                    "Coins::Spawn100NearStar": 80.0,
                    "Coin::Collect": 30.0,
                })},
                {"has_100c": False, "min_coins": 100, "weights": mk_w(**{
                    "Star::Collect": 200.0,
                })},
                {"has_100c": True, "weights": mk_w(**{
                    "Star::Collect": 200.0,
                    "RedCoin::Next": 160.0,
                    "Mission::ReachRedCoinStar": 200.0,
                    "Object::Break": 120.0,
                })},
            ]
        elif c["name"] == "Basement_33to74":
            c["params"]["min_stars"] = 46
            c["params"]["max_stars"] = 46
            c["params"]["stage_bonus"] = 300

    atlas_p = os.path.join(WORK, "atlas_v041_from1024.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    run1 = os.path.join(OUT_DIR, "work_from1024")
    shutil.rmtree(run1, ignore_errors=True); os.makedirs(run1, exist_ok=True)
    best1 = os.path.join(run1, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OSS_SPEED_FROM"] = str(n_seed)
    env["OSS_TRIAL_GOAL"] = "stars:46@6.3"
    env["OSS_AUTO_SPEED"] = "0"
    env["OSS_SPEED_EXPLORE"] = "0.40"
    env["OSS_SELECT"] = "route"
    env["OSS_CORRIDOR"] = "0"

    cmd = [
        "nice", "-n", "10", ATLAS_BIN, atlas_p, "1.25", "1",
        "--mode", "speedup",
        "--rom", jc.JP_ROM,
        "--load-m64", seed_p,
        "--guide-m64", US_M64,
        "--guide-rom", US_ROM,
        "--guide-from", "57142",
        "--guide-to", "57708",
        "--out", run1,
        "--export-m64", best1,
    ]
    print(f"Stage 1 (75s 1T Drop-1+2 --mode speedup --guide-m64 US u=57142..57708) from f={n_seed} -> stars:46@6.3...", flush=True)
    t0 = time.time()
    p1 = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=160)
    print(f"Stage 1 done in {time.time()-t0:.1f}s rc={p1.returncode}", flush=True)
    open(os.path.join(run1, "stdout.log"), "w").write(p1.stdout + "\n---STDERR---\n" + p1.stderr)
    for ln in p1.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported", "human_path", "graft", "guide")):
            print(" ", ln.strip(), flush=True)

    final_p = os.path.join(OUT_DIR, "v041_opt.m64")
    if not os.path.exists(best1):
        print("No best.m64 exported!")
        return
    _, raw1 = jc.load_m64(best1)
    len1 = verify_and_save(jp_gen, hdr, jp_prev, raw1, n_seed, final_p)
    if not len1:
        return

    # --- STAGE 2: 90s 1T speedup from f=77664 (rel=2135 before Mr.I) to crush total delta! ---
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
