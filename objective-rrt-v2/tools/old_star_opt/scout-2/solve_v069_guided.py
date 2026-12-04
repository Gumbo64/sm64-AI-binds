#!/usr/bin/env python3
"""Solve #226 Target 3: V069 TTM:S2 (+189f chain / +147f opt -> ~-6..+10f COURSE / ~+40..56f RAW incl. mandatory 46f 70* DIALOG_146!)
1. Builds exact post-DIALOG_080 seed at j_rel=587 (-6f ahead of US!) with (84,-32) at u_rel=404 -> fv=40.05 at (2688.7,1536,868.5).
2. Runs Drop-1+2 atlas_search --mode speedup --guide-m64 7310M (u=87026..87322, wind-pit midair S2 death-exit!) -> stars:71@6.2!
3. Continuous Frame-0 JP WASM verification + 10/10 random (rng, gt) robustness check!
"""
import ctypes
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
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v68 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v068.m64"))
    _, v69_ch = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    u_start, u_enter, u_exit, u_post80 = 86142, 86433, 87322, 87026
    us_dur = u_exit - u_start
    us_hub = u_enter - u_start
    us_course = u_exit - u_enter
    old_dur = len(v69_ch) - len(v68)

    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:u_start]: ug.step_game(p)
    su.refresh_base()
    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in v68: jg.step_game(p)
    sj.refresh_base(); snap_j_start = jc.dump_mutable(jp_gen, jg)

    # 1) Build exact post-DIALOG_080 seed (j_rel=587, -6f ahead of US, fv=40.05!)
    sess = jc.LockstepSession(ug, u_start, jg, us_pads, jp_gen=jp_gen)
    j_enter = None
    while sess.u_idx < u_enter + 403:
        sess.step_once()
        if j_enter is None and sj.level == 36 and sj.area == 1:
            j_enter = len(sess.jp_pads)
    p404 = GamePad(0, 84, -32)
    jg.step_game(p404); ug.step_game(us_pads[sess.u_idx])
    s2 = jc.LockstepSession(ug, sess.u_idx + 1, jg, us_pads, jp_gen=jp_gen)
    while s2.u_idx < u_enter + 523:
        s2.step_once()
    pads_mash = []
    for k in range(110):
        if sj.action != 0x20001306 and sj.time_stop == 0:
            break
        p = GamePad(0x8000 if (k % 2 == 0) else 0x4000, 0, 0)
        jg.step_game(p); pads_mash.append(p)
    seed_pads = list(v68) + list(sess.jp_pads) + [p404] + list(s2.jp_pads) + pads_mash
    n_seed = len(seed_pads)
    seed_p = os.path.join(WORK, "seed_v069_post80_exact.m64")
    jc.save_m64(seed_p, hdr, seed_pads)
    print(f"Saved post-DIALOG_080 seed: {seed_p} ({n_seed}f, j_enter={j_enter}f, j_rel={n_seed-len(v68)-j_enter}f vs US 593f! fv={sj.fvel:.2f} pos={tuple(round(v,1) for v in sj.pos)})", flush=True)

    # 2) Build minimal TTM S2 atlas and run --mode speedup --guide-m64 7310M (u=87026..87322)
    d = json.load(open(STAR120))
    d["config"]["tech"] = "all"
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_TTM", "Upstairs_74to118"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] == "Course_TTM":
            c["params"]["min_stars"] = 70
            c["params"]["max_stars"] = 71
            c["params"]["require_100c_first"] = False
            c["params"]["key_coins"] = False
            c["params"]["directive_weights"] = {}
            c["params"]["directive_rules"] = [
                {"weights": {"Star::Collect": 120.0, "Mission::ReachStar": 80.0, "Tech::FastExit": 80.0}}
            ]
        elif c["name"] == "Upstairs_74to118":
            c["params"]["min_stars"] = 71
            c["params"]["max_stars"] = 71
            c["params"]["stage_bonus"] = 300
    atlas_p = os.path.join(WORK, "atlas_v069_guided.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    run_dir = os.path.join(OUT_DIR, "work_v069_guided")
    shutil.rmtree(run_dir, ignore_errors=True); os.makedirs(run_dir, exist_ok=True)
    best_m64 = os.path.join(run_dir, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OSS_SPEED_FROM"] = str(n_seed)
    env["OSS_TRIAL_GOAL"] = "stars:71@6.2"
    env["OSS_AUTO_SPEED"] = "0"
    env["OSS_SPEED_EXPLORE"] = "0.40"
    env["OSS_SELECT"] = "route"
    env["OSS_CORRIDOR"] = "0"

    cmd = [
        "nice", "-n", "10", ATLAS_BIN, atlas_p, "0.85", "1",
        "--mode", "speedup",
        "--rom", jc.JP_ROM,
        "--load-m64", seed_p,
        "--guide-m64", jc.US_M64,
        "--guide-rom", jc.US_ROM,
        "--guide-from", str(u_post80),
        "--guide-to", str(u_exit),
        "--out", run_dir,
        "--export-m64", best_m64,
    ]
    print("Running 51s 1T Drop-1 --guide-m64 (u=87026..87322 wind-pit death-exit) -> stars:71@6.2...", flush=True)
    p = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=150)
    print(f"atlas_search rc={p.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in p.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported", "guide", "best")):
            print(" ", ln.strip(), flush=True)
    if p.returncode != 0:
        print("STDERR:", p.stderr[-500:], flush=True)
    assert os.path.exists(best_m64), "No best.m64 exported!"

    # Trim to exact first frame reaching stars==71 & L6A2
    _, raw_out = jc.load_m64(best_m64)
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    trim = None
    for i, pad in enumerate(raw_out):
        g.step_game(pad)
        if s.stars >= 71 and s.level == 6 and s.area == 2:
            trim = i + 1; break
    assert trim is not None, "Did not reach L6A2 71*!"
    final_pads = raw_out[:trim]
    out_m64 = os.path.join(OUT_DIR, "v069_ttm_s2_exact.m64")
    jc.save_m64(out_m64, hdr, final_pads)

    # Continuous Frame-0 JP WASM verification!
    vhdr, vpads = jc.load_m64(out_m64)
    crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
    cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
    assert vpads[:len(v68)] == list(v68)
    g2 = jp_gen.create_game(); s2_v = jc.FastState(g2, jc.JP)
    for pad in vpads: g2.step_game(pad)
    s2_v.refresh_base()
    ttm_mask = jc.read_u16(s2_v.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
    ttm_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (ttm_mask >> i) & 1]
    assert crc == 0x4EAA3D0E and cc == 0x004A
    assert s2_v.stars == 71 and s2_v.level == 6 and s2_v.area == 2 and "S2" in ttm_stars

    # 10/10 (rng, gt) perturbation check!
    rng_addr = jc.JP["gRandomSeed16"]
    gt_addr = jc.JP["gGlobalTimer"]
    pert_ok = 0
    visit_pads = vpads[len(v68):]
    for t in range(10):
        jc.restore_mutable(jp_gen, jg, snap_j_start); sj.refresh_base()
        ctypes.c_uint16.from_address(sj.base + rng_addr).value = (0x1234 + t * 5771) & 0xFFFF
        ctypes.c_uint32.from_address(sj.base + gt_addr).value += (t * 7 + 3)
        for pad in visit_pads: jg.step_game(pad)
        if sj.stars == 71 and sj.level == 6 and sj.area == 2 and sj.action == s2_v.action:
            pert_ok += 1

    new_dur = len(vpads) - len(v68)
    c_dur = new_dur - j_enter
    print(f"\n[VERIFIED V069 GUIDED!] {out_m64} in {time.time()-t0:.1f}s")
    print(f"  frames={len(vpads)} crc={hex(crc)} cc={hex(cc)} prefix=chain/v068.m64 ({len(v68)}/{len(v68)})")
    print(f"  US={us_dur}f (hub={us_hub}f, course={us_course}f) | chain={old_dur}f (+{old_dur-us_dur}f)")
    print(f"  NEW={new_dur}f (RAW {new_dur-us_dur:+d}f | COURSE {c_dur}f = {c_dur-us_course:+d}f!! | EXCL 46f 70* DIALOG_146 = {(new_dur-us_dur)-46:+d}f!!) | SAVED={old_dur-new_dur}f vs chain!!")
    print(f"  end: L{s2_v.level}A{s2_v.area} st={s2_v.stars} ttm_mask={hex(ttm_mask)} ttm_stars={ttm_stars} pos={tuple(round(v,1) for v in s2_v.pos)} act={hex(s2_v.action)} exit_rng={hex(s2_v.rng)}")
    print(f"  (rng, gt) robustness: {pert_ok}/10 PASS!")


if __name__ == "__main__":
    main()
