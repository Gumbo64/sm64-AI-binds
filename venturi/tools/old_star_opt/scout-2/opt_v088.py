#!/usr/bin/env python3
"""Optimize #11 V088 WDW:S1 (+388f): speed up L6 A2 hub walk from SL painting (v087.m64) -> WDW Act 1 + glue exact 460f (+0f) Lockstep!"""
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

def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v087.m64"))
    _, jp_v88 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v088.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    # Check exact US WDW entry state & water level at f=107472!
    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:107472]: ug.step_game(p)
    su.refresh_base()
    us_snap = jc.dump_mutable(us_gen, ug)
    us_wl = jc.read_f32(su.base, jc.US["gEnvironmentLevels"]) if "gEnvironmentLevels" in jc.US else None
    print(f"US V088 L11A1 entry (f=107472): act={su.act} pos={tuple(round(v,1) for v in su.pos)} wl={us_wl}")

    # Check chain/v088 entry & exit
    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in jp_prev: jg.step_game(p)
    sj.refresh_base()
    # Mash through 0x1926 exit & save dialog in L6A2 so atlas_search starts controllable!
    init_hub = []
    prev_b = 0
    for _ in range(200):
        if sj.action in (0x0C400201, 0x04000440) and sj.time_stop == 0:
            break
        if sj.in_save_menu():
            p = jc.save_menu_mash_pad(sj, prev_b)
        elif sj.in_blocking_dialog():
            p = jc.dialog_mash_pad(sj, prev_b)
        else:
            p = GamePad(0, 0, 0)
        jg.step_game(p); init_hub.append(p); prev_b = p.button
    print(f"JP v087 controllable in L6A2 after +{len(init_hub)}f: pos={tuple(round(v,1) for v in sj.pos)} act={hex(sj.action)}")

    seed_pads = list(jp_prev) + init_hub
    n_seed = len(seed_pads)
    seed_m64 = os.path.join(WORK, "seed_v088_hub_ctrl.m64")
    jc.save_m64(seed_m64, hdr, seed_pads)

    # Build fast hub-sprint atlas: L6 A2 (3538,1766,-400) -> WDW painting (-660,1612,-143) -> L11 A1!
    # Enable movement tech (long jumps!) so Mario sprints across Upstairs at 48u/f instead of walking!
    d = json.load(open(STAR120))
    d["config"]["tech_explore"] = "all"
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Upstairs_74to118", "Course_WDW"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] == "Upstairs_74to118":
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
            c["params"]["grid_log2"] = 7
            c["params"]["y_grid_log2"] = 7
            c["params"]["stage_bonus"] = 50
            # Progress purely toward -X (from x=+3538 toward WDW painting x=-660)!
            c["params"]["progress"] = {
                "kind": "thresholds",
                "steps": [
                    {"bonus": 90, "max_x": -200.0},
                    {"bonus": 75, "max_x": 400.0},
                    {"bonus": 60, "max_x": 1000.0},
                    {"bonus": 45, "max_x": 1600.0},
                    {"bonus": 30, "max_x": 2200.0},
                    {"bonus": 15, "max_x": 2800.0},
                ]
            }
            c["params"]["directive_weights"] = {
                "Painting::Enter": 95.0,
                "Tech::LongJump": 35.0,
                "Tech::DiveRoll": 30.0,
                "Tech::HyperWalk": 20.0,
                "Door::Enter": 0.0,
                "StarDoor::Enter": 0.0,
                "TtcClock::EnterAt": 0.0,
                "Npc::Talk": 0.0,
                "Star::Collect": 0.0,
            }
        elif c["name"] == "Course_WDW":
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
            c["params"]["stage_bonus"] = 500
    atlas_p = os.path.join(WORK, "atlas_v088_hub.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    run_dir = os.path.join(OUT_DIR, "work_v088_hub")
    shutil.rmtree(run_dir, ignore_errors=True)
    os.makedirs(run_dir, exist_ok=True)
    best_m64 = os.path.join(run_dir, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OSS_TRIAL_GOAL"] = "zone:11.1"
    cmd = ["nice", "-n", "10", ATLAS_BIN, atlas_p, "0.75", "1", "--mode", "explore", "--seed", seed_m64, "--out", run_dir, "--export-m64", best_m64]
    print(f"Running 45s 1T atlas_search for fast L6A2 -> WDW entry from f={n_seed}...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    print(f"Done in {time.time()-t0:.1f}s rc={proc.returncode}")
    for ln in proc.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported")):
            print(" ", ln.strip())

    assert os.path.exists(best_m64), "best.m64 not created!"
    _, hub_out = jc.load_m64(best_m64)

    # Trim to exact first L11 A1 frame, ensure Act 1, then run Lockstep for WDW:S1 (460f -> L6A2)!
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    enter_idx = None
    for i, p in enumerate(hub_out):
        g.step_game(p)
        if i >= n_seed and s.level == 11 and s.area == 1:
            enter_idx = i + 1
            break
    assert enter_idx is not None, "Did not enter L11 A1!"
    hub_dur = enter_idx - len(jp_prev)
    print(f"Entered L11A1 at f={enter_idx} (hub_dur={hub_dur}f vs chain 682f, saved {682-hub_dur:+d}f in hub!) act={s.act} pos={tuple(round(v,1) for v in s.pos)}")

    # Run Lockstep from L11A1 entry (us f=107472..107932)
    jc.restore_mutable(us_gen, ug, us_snap); su.refresh_base()
    sess = jc.LockstepSession(ug, 107472, g, us_pads, jp_gen=jp_gen)
    for _ in range(600):
        if sess.u_idx >= 107932:
            break
        sess.step_once()
    print(f"Lockstep WDW:S1 result: course_dur={len(sess.jp_pads)}f stars={s.stars} L{s.level}A{s.area} act={hex(s.action)} pos={tuple(round(v,1) for v in s.pos)} end_dist={s.pos_dist(su) if s.level==su.level else 99999:.2f}")

    if s.stars == 86 and s.level == 6 and s.area == 2:
        final_pads = hub_out[:enter_idx] + list(sess.jp_pads)
        final_m64 = os.path.join(OUT_DIR, "v088_opt.m64")
        jc.save_m64(final_m64, hdr, final_pads)
        # Verify continuously from Frame 0!
        vhdr, vpads = jc.load_m64(final_m64)
        g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
        for p in vpads: g2.step_game(p)
        s2.refresh_base()
        wdw_mask = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 10) & 0xFF
        wdw_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (wdw_mask >> i) & 1]
        old_dur = len(jp_v88) - len(jp_prev)
        new_dur = len(vpads) - len(jp_prev)
        us_dur = 107932 - 107178
        print(f"\n[VERIFIED #11 V088] {final_m64}")
        print(f"  frames={len(vpads)} | old_dur={old_dur}f (+{old_dur-us_dur}f) -> new_dur={new_dur}f ({new_dur-us_dur:+d}f) | SAVED={old_dur-new_dur}f!")
        print(f"  end: L{s2.level}A{s2.area} stars={s2.stars} wdw_stars={wdw_stars} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} rng={hex(s2.rng)}")
        assert s2.stars == 86 and s2.level == 6 and s2.area == 2 and "S1" in wdw_stars

if __name__ == "__main__":
    main()
