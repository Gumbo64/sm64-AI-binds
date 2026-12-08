#!/usr/bin/env python3
"""Solve #226 Target 1: V014 WF:100c+S4 (+354f chain / +241f scout-5 -> target <= +30f!)
1. Grafts chain/v014's exact rel=1075..exit tail onto our 304f (+8f vs US, -31f vs chain!) k=72 (0xa7e0) hub.
2. Runs atlas_search --mode speedup --load-m64 (1T nice -n 10) from rel=1075 (f=19875) -> stars:17@6.1!
3. Continuous Frame-0 JP WASM verification!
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


def trim_to_17_lobby(jp_gen, pads, min_f=19875):
    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    for i, p in enumerate(pads):
        g.step_game(p)
        if i >= min_f and s.stars >= 17 and s.level == 6 and s.area == 1:
            return i + 1, s
    return None, s


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, v14_ch = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v014.m64"))
    _, seed1075 = jc.load_m64(os.path.join(WORK, "seed_v014_rel1075.m64"))

    us_dur = 1835
    old_dur = len(v14_ch) - len(v13)
    n_from = len(seed1075)  # 19875f (v13=18496 + hub=304 + 1075)

    # 1) Graft chain/v014's exact rel=1075..exit onto our 304f k=72 hub!
    # Wait: earlier graft had 37u offset at rel=1075 because chain/v014 diverged slightly before 1075? Check where chain/v014 matched 0.00u!
    # Actually let's check both grafting at rel=0 (chain/v014[18831:] -> exact 0.00u from rel=0!) and rel=1075!
    graft0 = list(seed1075[:len(v13) + 304]) + list(v14_ch[18831:])
    tr0, s0 = trim_to_17_lobby(jp_gen, graft0, min_f=len(v13) + 304)
    print(f"Graft@rel=0 on 304f hub: trim={tr0} (dur={tr0-len(v13) if tr0 else None}f, vs US {us_dur}f = {(tr0-len(v13))-us_dur if tr0 else None}f!)", flush=True)

    graft1075 = list(seed1075) + list(v14_ch[18831 + 1075:])
    tr1, s1 = trim_to_17_lobby(jp_gen, graft1075, min_f=n_from)
    print(f"Graft@rel=1075 on 304f hub: trim={tr1} (dur={tr1-len(v13) if tr1 else None}f, vs US {us_dur}f = {(tr1-len(v13))-us_dur if tr1 else None}f!)", flush=True)

    if tr0 is not None and (tr1 is None or tr0 <= tr1):
        base_pads = graft0[:tr0]
        speed_from = len(v13) + 304 + 1075
    elif tr1 is not None:
        base_pads = graft1075[:tr1]
        speed_from = n_from
    else:
        # Fallback to existing v014_wf_100c_s4_opt.m64
        _, base_pads = jc.load_m64(os.path.join(OUT_DIR, "v014_wf_100c_s4_opt.m64"))
        speed_from = n_from

    base_m64 = os.path.join(WORK, "seed_v014_graft304.m64")
    jc.save_m64(base_m64, hdr, base_pads)
    print(f"Saved speedup seed: {base_m64} ({len(base_pads)}f, dur={len(base_pads)-len(v13)}f = {(len(base_pads)-len(v13))-us_dur:+d}f vs US, speed_from={speed_from})", flush=True)

    # 2) Build clean WF speedup atlas
    d = json.load(open(STAR120))
    d["config"]["tech"] = "all"
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Course_WF", "Lobby_0to18"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] == "Course_WF":
            c["params"]["min_stars"] = 15
            c["params"]["max_stars"] = 17
            c["params"]["require_100c_first"] = True
            c["params"]["key_coins"] = True
            c["params"]["coin_step"] = 1
            c["params"]["directive_weights"] = {}
            c["params"]["directive_rules"] = [
                {"has_100c": False, "max_coins": 99, "weights": {
                    "Coin::Collect": 80.0, "Coins::Reach100": 100.0, "RedCoin::Next": 90.0, "Star::Collect": 0.0
                }},
                {"has_100c": False, "min_coins": 100, "weights": {
                    "Star::Collect": 120.0, "RedCoin::Next": 70.0
                }},
                {"has_100c": True, "weights": {
                    "RedCoin::Next": 90.0, "Mission::ReachRedCoinStar": 120.0, "Star::Collect": 120.0
                }},
            ]
        elif c["name"] == "Lobby_0to18":
            c["params"]["min_stars"] = 17
            c["params"]["max_stars"] = 17
            c["params"]["stage_bonus"] = 300
    atlas_p = os.path.join(WORK, "atlas_v014_speedup.json")
    json.dump(d, open(atlas_p, "w"), indent=2)

    # Round 1: --mode speedup (1.8m 1T) from rel=1075 -> stars:17@6.1!
    run1 = os.path.join(OUT_DIR, "work_v014_sp1")
    shutil.rmtree(run1, ignore_errors=True); os.makedirs(run1, exist_ok=True)
    best1 = os.path.join(run1, "best.m64")

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(speed_from)
    env["OSS_SPEED_FROM"] = str(speed_from)
    env["OSS_TRIAL_GOAL"] = "stars:17@6.1"
    env["OSS_AUTO_SPEED"] = "0"
    env["OSS_SPEED_EXPLORE"] = "0.25"
    env["OSS_SELECT"] = "route"
    env["OSS_CORRIDOR"] = "0"

    cmd = [
        "nice", "-n", "10", ATLAS_BIN, atlas_p, "1.8", "1",
        "--mode", "speedup",
        "--rom", jc.JP_ROM,
        "--load-m64", base_m64,
        "--out", run1,
        "--export-m64", best1,
    ]
    print(f"Running 1.8m 1T --mode speedup from f={speed_from} -> stars:17@6.1...", flush=True)
    p = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=200)
    print(f"Round 1 rc={p.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in p.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported", "speed", "best")):
            print(" ", ln.strip(), flush=True)
    if p.returncode != 0:
        print("STDERR:", p.stderr[-500:], flush=True)

    cand_pads = base_pads
    if os.path.exists(best1):
        _, p1 = jc.load_m64(best1)
        tr_b1, _ = trim_to_17_lobby(jp_gen, p1, min_f=speed_from)
        if tr_b1 is not None and tr_b1 < len(cand_pads):
            cand_pads = p1[:tr_b1]
            print(f"Round 1 IMPROVED to {len(cand_pads)}f (dur={len(cand_pads)-len(v13)}f = {(len(cand_pads)-len(v13))-us_dur:+d}f vs US!!)", flush=True)

    # Save & Continuous Frame-0 JP WASM verification!
    out_m64 = os.path.join(OUT_DIR, "v014_wf_100c_s4_opt.m64")
    jc.save_m64(out_m64, hdr, cand_pads)
    vhdr, vpads = jc.load_m64(out_m64)
    crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
    cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
    assert vpads[:len(v13)] == list(v13)
    g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
    for pad in vpads: g2.step_game(pad)
    s2.refresh_base()
    wf_mask = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 1) & 0xFF
    wf_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (wf_mask >> i) & 1]
    assert crc == 0x4EAA3D0E and cc == 0x004A
    assert s2.stars == 17 and s2.level == 6 and s2.area == 1 and "100c" in wf_stars and "S4" in wf_stars

    new_dur = len(vpads) - len(v13)
    print(f"\n[VERIFIED V014 SPEEDUP!] {out_m64} in {time.time()-t0:.1f}s")
    print(f"  frames={len(vpads)} crc={hex(crc)} cc={hex(cc)} prefix=chain/v013.m64 ({len(v13)}/{len(v13)})")
    print(f"  US={us_dur}f | chain={old_dur}f (+{old_dur-us_dur}f) | scout-5=+241f -> NEW={new_dur}f ({new_dur-us_dur:+d}f!!) | SAVED={old_dur-new_dur}f vs chain!!")
    print(f"  end: L{s2.level}A{s2.area} st={s2.stars} wf_mask={hex(wf_mask)} wf_stars={wf_stars} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} exit_rng={hex(s2.rng)}")


if __name__ == "__main__":
    main()
