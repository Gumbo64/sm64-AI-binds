#!/usr/bin/env python3
"""Grab S6 Red Coin Star (1815, -3200, 800) from _v101_96s_rc8_spawned.m64 (len=151590, 96*, 103c, 8/8 Red Coins!)
-> 97* @ L6A2 (cs_ttc=0x64)! Then run full Frame-0 continuous JP WASM verify + #211 20-trial RNG & RNG+GT audit!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import copy
import ctypes
import json
import os
import pickle
import shutil
import struct
import subprocess
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

ATLAS_SRC = os.path.join(BASE, "oss2/atlases/star120_jp.json")
ATLAS_SEARCH = os.path.join(BASE, "target/release/atlas_search")
OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket")
SEED_96 = os.path.join(OUT_DIR, "_v101_96s_rc8_spawned.m64")
V100_M64 = os.path.join(BASE, "tools/jp_port/chain/v100.m64")
DELIVER = os.path.join(OUT_DIR, "v101_100c_s6_fast1_rocket_opt.m64")


def make_atlas():
    cfg = json.load(open(ATLAS_SRC))
    root = cfg["atlas"]
    new_ch = []
    ttc = None
    for ch in root["children"]:
        if ch["name"] in ("Busy", "Dialog", "SaveMenu"):
            new_ch.append(copy.deepcopy(ch))
        elif ch["name"] == "Course_TTC":
            ttc = copy.deepcopy(ch)
    assert ttc is not None
    p = ttc["params"]
    p["min_stars"] = 96; p["max_stars"] = 97
    p["key_ttc_speed"] = True
    p["key_red_coins"] = False; p["key_red_coin_mask"] = False
    p["key_coins"] = False; p["key_coin_pareto"] = False; p["key_supply_sig"] = False
    p["grid_log2"] = 7; p["y_grid_log2"] = 7; p["stage_bonus"] = 90
    p.pop("progress", None)
    p["directive_weights"] = {
        "Mission::ReachRedCoinStar": 99.0,
        "Star::Collect": 99.0,
        "Platform::Board": 60.0,
        "Platform::Ride": 60.0,
        "Mission::ReachStar": 0.0,
        "Coin::Collect": 0.0, "Coins::Reach100": 0.0, "Object::Break": 0.0,
        "RedCoin::Next": 0.0, "Tech::Blj": 0.0, "Tech::BljAny": 0.0, "Rng::Toggle": 0.0,
    }
    p["directive_rules"] = []
    ttc["children"] = [
        {"kind": "Lens", "name": "S6StarLens", "params": {"center": [1815.0, -3200.0, 800.0], "radius": 1300.0, "grid_log2": 7, "y_grid_log2": 7, "stage_bonus": 180}, "children": []},
    ]
    new_ch.append(ttc)
    new_ch.append({
        "kind": "Stage",
        "name": "Hub_Exit_62",
        "params": {"level": 6, "area": 2, "min_stars": 97, "max_stars": 120, "grid_log2": 9, "stage_bonus": 260},
        "children": [],
    })
    cfg["atlas"]["children"] = new_ch
    cfg["config"]["tech"] = "all,-moatwarp"
    cfg["config"]["tech_explore"] = "all,-movement,hyperwalk,blj,safeland,-moatwarp,-fastexit"
    return cfg


def main():
    hdr_jp, p96 = jc.load_m64(SEED_96)
    f96 = len(p96)
    at_path = os.path.join(OUT_DIR, "_atlas_v101_grab_s6.json")
    json.dump(make_atlas(), open(at_path, "w"), indent=2)
    work_dir = os.path.join(OUT_DIR, "_work_v101_grab_s6")
    best_out = os.path.join(work_dir, "best.m64")
    shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)

    cmd = [
        "nice", "-n", "10", ATLAS_SEARCH,
        at_path, "2.00", "1",
        "--mode", "explore",
        "--seed", SEED_96,
        "--out", work_dir,
        "--export-m64", best_out,
    ]
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "384"
    env["OSS_SAVE_BUDGET_MB"] = "384"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_TRIAL_FROM"] = str(f96)
    env["OSS_TRIAL_GOAL"] = "stars:97@6.2"

    print(f"=== GRAB S6 (1815,-3200,800) FROM 96* RC8 SEED ({f96}f) -> 97* @ L6A2 ===", flush=True)
    t0 = time.time()
    r = subprocess.run(cmd, cwd=BASE, env=env, capture_output=True, text=True, timeout=240)
    print(f"  atlas_search rc={r.returncode} dt={time.time()-t0:.1f}s", flush=True)
    for ln in r.stdout.splitlines()[-10:]:
        print("   ", ln, flush=True)

    if not os.path.exists(best_out):
        print("No best.m64 exported!")
        return

    # Full Continuous Frame-0 JP WASM verify!
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_out, pads_out = jc.load_m64(best_out)
    _, v100_pads = jc.load_m64(V100_M64)
    crc = struct.unpack("<I", hdr_out[0xE4:0xE8])[0]
    cc = struct.unpack("<H", hdr_out[0xE8:0xEA])[0]
    pref_ok = (pads_out[:len(v100_pads)] == v100_pads)

    g2 = jp_gen.create_game()
    s2 = jc.FastState(g2, jc.JP)
    ttc_en = None; ex_f = None; s96_f = None; s97_f = None
    cs_addr = jc.JP["gSaveBuffer"] + 0x0C + 13
    for i, p in enumerate(pads_out):
        g2.step_game(p)
        if ttc_en is None and i >= 145950 and s2.level == 14 and s2.area == 1:
            ttc_en = i + 1
        if s96_f is None and s2.stars >= 96:
            s96_f = i + 1
        if s97_f is None and s2.stars >= 97:
            s97_f = i + 1
        if s97_f is not None and ex_f is None and s2.level == 6 and s2.area == 2 and not s2.in_save_menu():
            ex_f = i + 1
            break
    if ex_f is not None:
        clean_pads = list(pads_out[:ex_f])
        for _ in range(5):
            g2.step_game(GamePad(0, 0, 0))
            clean_pads.append(GamePad(0, 0, 0))
    else:
        clean_pads = list(pads_out)
    cs_end = ctypes.c_uint8.from_address(s2.base + cs_addr).value
    spd = ctypes.c_int16.from_address(s2.base + jc.JP["gTTCSpeedSetting"]).value
    dur = len(clean_pads) - 145950
    print(f"\n=== FRAME-0 CONTINUOUS JP WASM VERIFY ===", flush=True)
    print(f"  len={len(clean_pads)} (visit={dur}f vs SLOW=0 8687f: {dur-8687:+d}f!, vs pass2 10388f: {dur-10388:+d}f!, l14={ex_f-ttc_en if ex_f and ttc_en else None}f)", flush=True)
    print(f"  s96_f={s96_f} s97_f={s97_f} ex_f={ex_f}", flush=True)
    print(f"  crc=0x{crc:08x} cc=0x{cc:04x} v100_prefix={pref_ok} spd={spd} end=L{s2.level}A{s2.area} st={s2.stars} cs_ttc=0x{cs_end:02x} act=0x{s2.action:x} pos={tuple(round(v,1) for v in s2.pos)} rng=0x{s2.rng:04x}", flush=True)

    if crc == 0x4EAA3D0E and cc == 0x004A and pref_ok and s2.stars == 97 and s2.level == 6 and s2.area == 2 and cs_end == 0x64:
        jc.save_m64(DELIVER, hdr_jp, clean_pads)
        snap_f1 = pickle.load(open(os.path.join(OUT_DIR, "_snap_fast1.pkl"), "rb"))
        rng_addr = jc.JP["gRandomSeed16"]
        gt_addr = jc.JP["gGlobalTimer"]
        rng_ok = 0; rng_gt_ok = 0
        seeds = [0x0001 + i * 3137 for i in range(20)]
        for si, sd in enumerate(seeds):
            for mode_gt in (False, True):
                jc.restore_mutable(jp_gen, g2, snap_f1)
                s2.refresh_base()
                ctypes.c_uint16.from_address(s2.base + rng_addr).value = sd & 0xFFFF
                if mode_gt:
                    cur_gt = ctypes.c_uint32.from_address(s2.base + gt_addr).value
                    ctypes.c_uint32.from_address(s2.base + gt_addr).value = cur_gt + 17 * (si + 1)
                for p in clean_pads[146284:]:
                    g2.step_game(p)
                cs_v = ctypes.c_uint8.from_address(s2.base + cs_addr).value
                passed = (s2.stars == 97 and s2.level == 6 and s2.area == 2 and cs_v == 0x64)
                if mode_gt:
                    rng_gt_ok += int(passed)
                else:
                    rng_ok += int(passed)
        print(f"  20-TRIAL INVARIANCE (#211): RNG={rng_ok}/20, RNG+GT={rng_gt_ok}/20", flush=True)
        print(f">>> BOOOOOOOOOOM!! DELIVERED {DELIVER} (visit={dur}f, SAVED {8687-dur:+d}f vs SLOW=0 / {10388-dur:+d}f vs pass2!!) <<<", flush=True)


if __name__ == "__main__":
    main()
