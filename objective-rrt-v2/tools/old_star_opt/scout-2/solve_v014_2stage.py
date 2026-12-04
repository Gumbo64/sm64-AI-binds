#!/usr/bin/env python3
"""Solve V014 WF:100c+S4 (+354f -> <= +25f!) using:
- 304f (+8f vs US, -31f vs chain!) k=72 (0xa7e0) hub
- 0.00u verbatim Lockstep through rel=1075 (c=88, rc=7)
- Stage A: atlas_search (1T nice -n 10) from rel=1075 -> stars:16@24.1 (slot 12 + RC#8 + slot 168 -> 100c!)
- Stage B: atlas_search (1T nice -n 10) from post-100c -> stars:17@6.1 (WF:S4 -> L6A1!)
- Stage C: --mode speedup (1T nice -n 10) on the full rel=1075..end tail!
- Continuous Frame-0 JP WASM verification!
"""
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


def run_atlas(atlas_p, mode, mins, seed_m64, run_dir, out_m64, trial_from, trial_goal, extra_args=None):
    shutil.rmtree(run_dir, ignore_errors=True)
    os.makedirs(run_dir, exist_ok=True)
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(trial_from)
    env["OSS_TRIAL_GOAL"] = trial_goal
    cmd = [
        "nice", "-n", "10", ATLAS_BIN, atlas_p, str(mins), "1",
        "--mode", mode, "--seed", seed_m64, "--out", run_dir, "--export-m64", out_m64
    ] + (extra_args or [])
    t0 = time.time()
    p = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
    print(f"  atlas_search ({mode}, {mins}m) rc={p.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in p.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported", "speedup", "best", "finish")):
            print("   ", ln.strip(), flush=True)
    if p.returncode != 0:
        print("  STDERR:", p.stderr[-500:], flush=True)
    return os.path.exists(out_m64)


def main():
    t_all = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, v14_old = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v014.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    u_v14_start, u_sync, u_end = 18160, 18456, 19995
    us_dur = u_end - u_v14_start
    old_dur = len(v14_old) - len(v13)
    print(f"V014: US={us_dur}f | chain={old_dur}f ({old_dur-us_dur:+d}f)", flush=True)

    # 1) Build exact 304f (+8f) k=72 hub + 1075f 0.00u Lockstep seed!
    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:u_v14_start]: ug.step_game(p)
    su.refresh_base(); snap_u_start = jc.dump_mutable(us_gen, ug)
    for p in us_pads[u_v14_start:u_sync]: ug.step_game(p)
    snap_u_sync = jc.dump_mutable(us_gen, ug)

    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in v13: jg.step_game(p)
    sj.refresh_base(); snap_j_start = jc.dump_mutable(jp_gen, jg)

    jc.restore_mutable(us_gen, ug, snap_u_start); su.refresh_base()
    sh = jc.LockstepSession(ug, u_v14_start, jg, us_pads, jp_gen=jp_gen)
    for _ in range(400):
        sh.step_once()
        if sj.level == 24 and sj.action == 0x1924: break
    fhub = list(sh.jp_pads)

    jc.restore_mutable(jp_gen, jg, snap_j_start); sj.refresh_base()
    hub_pads = list(fhub[:155])
    for p in hub_pads: jg.step_game(p)
    for _ in range(11):
        p = GamePad(0, -48, 120); jg.step_game(p); hub_pads.append(p)
    for _ in range(6):
        p = GamePad(0x2000, -48, 120); jg.step_game(p); hub_pads.append(p)
    for f in range(30):
        if sj.level == 24: break
        btn = 0x2000 if f == 2 else (0xa000 if f == 3 else (0x8000 if 4 <= f <= 12 else 0))
        p = GamePad(btn, -49, 120); jg.step_game(p); hub_pads.append(p)
    if sj.level != 24:
        for _ in range(85):
            p = GamePad(0, 0, 0); jg.step_game(p); hub_pads.append(p)
            if sj.level == 24: break
    for p in fhub[250:]:
        jg.step_game(p); hub_pads.append(p)
        if sj.level == 24 and sj.action == 0x1924: break

    jc.restore_mutable(us_gen, ug, snap_u_sync); su.refresh_base()
    sc = jc.LockstepSession(ug, u_sync, jg, us_pads, jp_gen=jp_gen)
    for _ in range(1075): sc.step_once()
    seed_pads = list(v13) + hub_pads + list(sc.jp_pads)
    n_seed = len(seed_pads)
    seed_m64 = os.path.join(WORK, "seed_v014_rel1075.m64")
    jc.save_m64(seed_m64, hdr, seed_pads)
    print(f"Saved rel=1075 seed: {seed_m64} ({n_seed}f, hub={len(hub_pads)}f, c={sj.coins}, rc={sj.red_coins}, pos={tuple(round(v,1) for v in sj.pos)})", flush=True)

    # 2) STAGE A: Collect slot 12 (+5c) + RC#8 (+2c, spawns WF:S4) + slot 168 (+5c -> 100c!) -> stars:16@24.1
    d = json.load(open(STAR120))
    keep_a = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_WF"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep_a]
    for c in d["atlas"]["children"]:
        if c["name"] == "Course_WF":
            c["params"]["min_stars"] = 15
            c["params"]["max_stars"] = 16
            c["params"]["require_100c_first"] = True
            c["params"]["key_coins"] = True
            c["params"]["coin_step"] = 1
            c["params"]["directive_weights"] = {}
            c["params"]["directive_rules"] = [
                {"has_100c": False, "max_coins": 99, "weights": {
                    "Coin::Collect": 80.0, "Coins::Reach100": 90.0, "RedCoin::Next": 80.0,
                    "Star::Collect": 0.0, "Mission::ReachRedCoinStar": 0.0
                }},
                {"has_100c": False, "min_coins": 100, "weights": {
                    "Star::Collect": 120.0, "RedCoin::Next": 40.0, "Mission::ReachRedCoinStar": 0.0
                }},
            ]
    atlas_a = os.path.join(WORK, "atlas_v014_stageA.json")
    json.dump(d, open(atlas_a, "w"), indent=2)
    run_a = os.path.join(OUT_DIR, "work_v014_stageA")
    best_a = os.path.join(run_a, "best.m64")
    print("\n=== STAGE A: rel=1075 -> stars:16@24.1 (100c + RC#8) ===", flush=True)
    ok_a = run_atlas(atlas_a, "explore", 0.55, seed_m64, run_a, best_a, n_seed, "stars:16@24.1")
    assert ok_a, "Stage A failed!"

    _, pads_a = jc.load_m64(best_a)
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    ctrl_16 = None; got_16 = None
    for i, p in enumerate(pads_a):
        g.step_game(p)
        if i >= n_seed and s.stars >= 16:
            if got_16 is None: got_16 = i + 1
            if s.action in (0x0C400201, 0x04000440) and s.time_stop == 0:
                ctrl_16 = i + 1; break
    s.refresh_base()
    wf_mask = jc.read_u16(s.base, jc.JP["gSaveBuffer"] + 0x0C + 1) & 0xFF
    wf_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (wf_mask >> i) & 1]
    print(f"Stage A result: len={len(pads_a)} got_16={got_16} ctrl_16={ctrl_16} c={s.coins} rc={s.red_coins} wf_stars={wf_stars} pos={tuple(round(v,1) for v in s.pos)} act={hex(s.action)}", flush=True)
    assert "100c" in wf_stars, f"Expected 100c, got {wf_stars}"

    # Advance through 100c dance cleanly if not yet controllable
    seed_b_pads = list(pads_a[:ctrl_16]) if ctrl_16 else list(pads_a)
    if not ctrl_16:
        for k in range(180):
            pad = GamePad(0x8000 if (k % 2 == 0) else 0x4000, 0, 0)
            g.step_game(pad); seed_b_pads.append(pad)
            if s.action in (0x0C400201, 0x04000440) and s.time_stop == 0:
                break
        print(f"Post-100c mash: len={len(seed_b_pads)} rel={len(seed_b_pads)-len(v13)-len(hub_pads)} rc={s.red_coins} pos={tuple(round(v,1) for v in s.pos)}", flush=True)
    seed_b = os.path.join(WORK, "seed_v014_post100c.m64")
    jc.save_m64(seed_b, hdr, seed_b_pads)
    n_seed_b = len(seed_b_pads)

    # 3) STAGE B: From post-100c -> collect RC#8 if needed + WF:S4 (4553,256,2457) -> stars:17@6.1!
    d2 = json.load(open(STAR120))
    keep_b = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_WF", "Lobby_0to18"}
    d2["atlas"]["children"] = [c for c in d2["atlas"]["children"] if c["name"] in keep_b]
    for c in d2["atlas"]["children"]:
        if c["name"] == "Course_WF":
            c["params"]["min_stars"] = 15
            c["params"]["max_stars"] = 17
            c["params"]["require_100c_first"] = False
            c["params"]["key_coins"] = False
            c["params"]["directive_weights"] = {}
            c["params"]["directive_rules"] = [
                {"weights": {"RedCoin::Next": 90.0, "Mission::ReachRedCoinStar": 120.0, "Star::Collect": 120.0}}
            ]
    atlas_b = os.path.join(WORK, "atlas_v014_stageB.json")
    json.dump(d2, open(atlas_b, "w"), indent=2)
    run_b = os.path.join(OUT_DIR, "work_v014_stageB")
    best_b = os.path.join(run_b, "best.m64")
    print("\n=== STAGE B: post-100c -> stars:17@6.1 ===", flush=True)
    ok_b = run_atlas(atlas_b, "explore", 0.55, seed_b, run_b, best_b, n_seed_b, "stars:17@6.1")
    assert ok_b, "Stage B failed!"

    _, pads_b = jc.load_m64(best_b)
    # Trim exact first frame reaching stars==17 & L6A1
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    trim_b = None
    for i, p in enumerate(pads_b):
        g.step_game(p)
        if s.stars >= 17 and s.level == 6 and s.area == 1:
            trim_b = i + 1; break
    assert trim_b is not None
    dur_b = trim_b - len(v13)
    print(f"Stage B result: tot={trim_b}f dur={dur_b}f (vs US {us_dur}f = {dur_b-us_dur:+d}f!! SAVED {old_dur-dur_b}f vs chain!)", flush=True)

    mid_m64 = os.path.join(WORK, "seed_v014_stageB_full.m64")
    jc.save_m64(mid_m64, hdr, pads_b[:trim_b])

    # 4) STAGE C: --mode speedup on the ENTIRE rel=1075..trim_b window!
    d3 = json.load(open(STAR120))
    d3["atlas"]["children"] = [c for c in d3["atlas"]["children"] if c["name"] in keep_b]
    for c in d3["atlas"]["children"]:
        if c["name"] == "Course_WF":
            c["params"]["min_stars"] = 15
            c["params"]["max_stars"] = 17
            c["params"]["require_100c_first"] = True
            c["params"]["key_coins"] = True
            c["params"]["coin_step"] = 1
            c["params"]["directive_weights"] = {}
            c["params"]["directive_rules"] = [
                {"has_100c": False, "max_coins": 99, "weights": {
                    "Coin::Collect": 80.0, "Coins::Reach100": 90.0, "RedCoin::Next": 80.0, "Star::Collect": 0.0
                }},
                {"has_100c": False, "min_coins": 100, "weights": {
                    "Star::Collect": 120.0, "RedCoin::Next": 60.0
                }},
                {"has_100c": True, "weights": {
                    "RedCoin::Next": 90.0, "Mission::ReachRedCoinStar": 120.0, "Star::Collect": 120.0
                }},
            ]
    atlas_c = os.path.join(WORK, "atlas_v014_speedup.json")
    json.dump(d3, open(atlas_c, "w"), indent=2)
    run_c = os.path.join(OUT_DIR, "work_v014_speedup")
    best_c = os.path.join(run_c, "best.m64")
    print("\n=== STAGE C: --mode speedup (1.2m 1T) on full rel=1075..exit ===", flush=True)
    ok_c = run_atlas(atlas_c, "speedup", 1.2, mid_m64, run_c, best_c, n_seed, "stars:17@6.1")

    final_src = best_c if ok_c else mid_m64
    _, pads_f = jc.load_m64(final_src)
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    trim_f = None
    for i, p in enumerate(pads_f):
        g.step_game(p)
        if s.stars >= 17 and s.level == 6 and s.area == 1:
            trim_f = i + 1; break
    assert trim_f is not None
    if trim_f > trim_b:
        pads_f = pads_b[:trim_b]; trim_f = trim_b
    else:
        pads_f = pads_f[:trim_f]

    out_m64 = os.path.join(OUT_DIR, "v014_wf_100c_s4_opt.m64")
    jc.save_m64(out_m64, hdr, pads_f)

    # Continuous Frame-0 JP WASM verification!
    vhdr, vpads = jc.load_m64(out_m64)
    crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
    cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
    assert vpads[:len(v13)] == list(v13)
    g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
    for p in vpads: g2.step_game(p)
    s2.refresh_base()
    wf_mask = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 1) & 0xFF
    wf_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (wf_mask >> i) & 1]
    new_dur = len(vpads) - len(v13)
    print(f"\n[VERIFIED V014!] {out_m64} in {time.time()-t_all:.1f}s")
    print(f"  frames={len(vpads)} crc={hex(crc)} cc={hex(cc)} prefix=chain/v013.m64 ({len(v13)}/{len(v13)})")
    print(f"  US={us_dur}f | chain={old_dur}f ({old_dur-us_dur:+d}f) -> NEW={new_dur}f ({new_dur-us_dur:+d}f!!) | SAVED={old_dur-new_dur}f!!")
    print(f"  end: L{s2.level}A{s2.area} st={s2.stars} wf_mask={hex(wf_mask)} wf_stars={wf_stars} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} exit_rng={hex(s2.rng)}")
    assert crc == 0x4EAA3D0E and cc == 0x004A
    assert s2.stars == 17 and s2.level == 6 and s2.area == 1 and "100c" in wf_stars and "S4" in wf_stars


if __name__ == "__main__":
    main()
