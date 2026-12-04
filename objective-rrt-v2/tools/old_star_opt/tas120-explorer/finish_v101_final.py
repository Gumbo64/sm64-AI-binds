#!/usr/bin/env python3
"""Final single-hop finish of V101 TTC:100c+S6 (95* -> 97* @ L6A2, cs_ttc=0x04 -> 0x64)
from our 100% legit FAST=1 Pendulum Rocket 77c seed (_v101_85c_red_ready.m64, len=148876,
77c with ALL 8 Red Coins (+16c) + BOX_-4920 (+10c) = 103c potential untouched right at the bottom!).
Runs 4.5m atlas_search (1T nice -n 10) -> Full Frame-0 continuous JP WASM verify -> 20-trial RNG/GT audit!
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
SEED_77C = os.path.join(OUT_DIR, "_v101_85c_red_ready.m64")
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
    p["min_stars"] = 95; p["max_stars"] = 97
    p["key_ttc_speed"] = True
    p["key_red_coins"] = True; p["key_red_coin_mask"] = True; p["red_coin_star"] = 5
    p["key_coins"] = True; p["coin_step"] = 2; p["key_coin_pareto"] = True; p["key_supply_sig"] = True
    p["require_100c_first"] = True
    p["grid_log2"] = 8; p["y_grid_log2"] = 8; p["stage_bonus"] = 90
    p.pop("progress", None)
    p["directive_weights"] = {
        "RedCoin::Next": 94.0,
        "RedCoin::Chain2": 78.0,
        "Object::Break": 98.0,
        "Coin::Collect": 95.0,
        "CoinFormation::Sweep": 90.0,
        "Coins::ClusterTour": 90.0,
        "Coins::Reach100": 96.0,
        "Coins::Spawn100NearStar": 92.0,
        "Star::Collect": 99.0,
        "Mission::ReachRedCoinStar": 98.0,
        "Mission::ReachStar": 0.0,
        "Tech::Blj": 0.0, "Tech::BljAny": 0.0, "Rng::Toggle": 0.0,
    }
    p["directive_rules"] = [
        {"has_100c": False, "max_coins": 76, "weights": {
            "RedCoin::Next": 0.0, "RedCoin::Chain2": 0.0, "Coin::Collect": 0.0, "Star::Collect": 0.0,
            "Mission::ReachRedCoinStar": 0.0, "Coins::Reach100": 0.0, "Object::Break": 0.0,
            "CoinFormation::Sweep": 0.0, "Coins::ClusterTour": 0.0, "Coins::Spawn100NearStar": 0.0
        }},
        {"has_100c": False, "min_coins": 77, "max_coins": 99, "weights": {
            "RedCoin::Next": 94.0, "RedCoin::Chain2": 78.0, "Object::Break": 98.0,
            "Coin::Collect": 95.0, "Coins::Reach100": 96.0, "Coins::Spawn100NearStar": 92.0,
            "Star::Collect": 0.0, "Mission::ReachRedCoinStar": 0.0, "Mission::ReachStar": 0.0
        }},
        {"has_100c": False, "min_coins": 100, "weights": {
            "Star::Collect": 99.0, "RedCoin::Next": 0.0, "Coin::Collect": 0.0,
            "Mission::ReachRedCoinStar": 0.0, "Mission::ReachStar": 0.0
        }},
        {"has_100c": True, "weights": {
            "RedCoin::Next": 99.0, "RedCoin::Chain2": 85.0, "Mission::ReachRedCoinStar": 99.0,
            "Star::Collect": 99.0, "Coin::Collect": 0.0, "Coins::Reach100": 0.0,
            "Object::Break": 0.0, "Mission::ReachStar": 0.0
        }},
    ]
    ttc["children"] = [
        {"kind": "Lens", "name": "Box4920Lens", "params": {"center": [280.0, -4920.0, 1660.0], "radius": 900.0, "grid_log2": 7, "y_grid_log2": 7, "stage_bonus": 130}, "children": []},
        {"kind": "Lens", "name": "RedStarLens", "params": {"center": [550.0, -4591.0, 1860.0], "radius": 1100.0, "grid_log2": 7, "y_grid_log2": 7, "stage_bonus": 140}, "children": []},
    ]
    new_ch.append(ttc)
    new_ch.append({
        "kind": "Stage",
        "name": "Hub_Exit_62",
        "params": {"level": 6, "area": 2, "min_stars": 97, "max_stars": 120, "grid_log2": 9, "stage_bonus": 250},
        "children": [],
    })
    cfg["atlas"]["children"] = new_ch
    cfg["config"]["tech"] = "all,-moatwarp"
    cfg["config"]["tech_explore"] = "all,-movement,hyperwalk,blj,safeland,-moatwarp,-fastexit"
    return cfg


def main():
    hdr_jp, p77 = jc.load_m64(SEED_77C)
    f77 = len(p77)
    at_path = os.path.join(OUT_DIR, "_atlas_v101_final.json")
    json.dump(make_atlas(), open(at_path, "w"), indent=2)
    work_dir = os.path.join(OUT_DIR, "_work_v101_final")
    best_out = os.path.join(work_dir, "best.m64")
    shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)

    cmd = [
        "nice", "-n", "10", ATLAS_SEARCH,
        at_path, "4.50", "1",
        "--mode", "explore",
        "--seed", SEED_77C,
        "--out", work_dir,
        "--export-m64", best_out,
    ]
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "384"
    env["OSS_SAVE_BUDGET_MB"] = "384"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_TRIAL_FROM"] = str(f77)
    env["OSS_TRIAL_GOAL"] = "stars:97@6.2"

    print(f"=== FINAL 4.5m V101 FINISH (from 77c @ {f77}f, pot=103c!) ===", flush=True)
    t0 = time.time()
    r = subprocess.run(cmd, cwd=BASE, env=env, capture_output=True, text=True, timeout=420)
    print(f"  atlas_search rc={r.returncode} dt={time.time()-t0:.1f}s", flush=True)
    for ln in r.stdout.splitlines()[-12:]:
        print("   ", ln, flush=True)

    if not os.path.exists(best_out):
        print("No best.m64 exported!")
        return

    # Full Continuous Frame-0 JP WASM verification!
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
