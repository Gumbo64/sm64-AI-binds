#!/usr/bin/env python3
"""2-round 1T --mode speedup polish on runs/old_star_opt/scout-2/v041_human/v041_opt.m64!
Round 2 (90s 1T): OSS_SPEED_EXPLORE=0.25 OSS_CORRIDOR=0 (shortcut coin order & ramp climb!)
Round 3 (90s 1T): OSS_SPEED_EXPLORE=0.00 OSS_CORRIDOR=800 (tight route-GA squeeze!)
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
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator


def verify_and_save(jp_gen, hdr, jp_prev, raw_out, final_p):
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    trim_len = None
    for i, p in enumerate(raw_out):
        g.step_game(p)
        if i >= len(jp_prev) and s.level == 6 and s.area == 3 and s.stars == 46:
            trim_len = i + 1
            break
    if not trim_len:
        print(f"  Did not reach 46*@6.3! end: L{s.level}A{s.area} st={s.stars} c={s.coins} rc={s.red_coins} len={len(raw_out)}", flush=True)
        return None
    s.refresh_base()
    hmc_mask = jc.read_u16(s.base, jc.JP["gSaveBuffer"] + 0x0C + 5) & 0xFF
    if (hmc_mask & 0x42) != 0x42:
        print(f"  Wrong HMC mask: {hex(hmc_mask)}", flush=True)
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
    print(f"\n[IMPROVED & VERIFIED #3 V041 HUMAN PATH!!] {final_p}", flush=True)
    print(
        f"  frames={len(vpads)} (shaved {cur_len-len(vpads)}f!) | chain +9030f -> {new_dur-us_dur:+d}f "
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
    final_p = os.path.join(OUT_DIR, "v041_opt.m64")
    hdr, cur_pads = jc.load_m64(final_p)
    print(f"Starting polish from {final_p}: {len(cur_pads)}f", flush=True)

    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_HMC", "Basement_33to74"}
    d = json.load(open(STAR120))
    d["config"]["tech"] = "all"
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] in ("Course_HMC", "Basement_33to74"):
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
    atlas_p = os.path.join(WORK, "atlas_v041_polish.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    rounds = [
        ("r2_shortcut", "1.50", 77858, "0.25", "0"),
        ("r3_squeeze", "1.50", 77858, "0.00", "800"),
    ]
    for tag, mins, sfrom, explore, corr in rounds:
        run_d = os.path.join(OUT_DIR, f"work_{tag}")
        shutil.rmtree(run_d, ignore_errors=True)
        os.makedirs(run_d, exist_ok=True)
        best_p = os.path.join(run_d, "best.m64")

        env = dict(os.environ)
        env["RAYON_NUM_THREADS"] = "1"
        env["OSS_SAVE_BUDGET_MB"] = "256"
        env["OSS_MAX_SAVE_MB"] = "256"
        env["OSS_ROM"] = jc.JP_ROM
        env["OSS_TRIAL_FROM"] = str(len(jp_prev))
        env["OSS_SPEED_FROM"] = str(sfrom)
        env["OSS_TRIAL_GOAL"] = "stars:46@6.3"
        env["OSS_AUTO_SPEED"] = "0"
        env["OSS_SPEED_EXPLORE"] = explore
        env["OSS_GA_TARGET"] = "route"
        env["OSS_CORRIDOR"] = corr

        cmd = ["nice", "-n", "10", ATLAS_BIN, atlas_p, mins, "1", "--mode", "speedup", "--load-m64", final_p, "--out", run_d, "--export-m64", best_p]
        print(f"\n--- {tag} ({mins}m 1T speedup from={sfrom} explore={explore} corr={corr}) ---", flush=True)
        t0 = time.time()
        p = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
        print(f"{tag} done in {time.time()-t0:.1f}s rc={p.returncode}", flush=True)
        for ln in p.stdout.splitlines():
            if any(k in ln.lower() for k in ("trial", "exported", "speedup")):
                print(" ", ln.strip(), flush=True)
        if os.path.exists(best_p):
            _, raw = jc.load_m64(best_p)
            verify_and_save(jp_gen, hdr, jp_prev, raw, final_p)


if __name__ == "__main__":
    main()
