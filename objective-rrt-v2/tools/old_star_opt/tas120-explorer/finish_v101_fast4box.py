#!/usr/bin/env python3
"""Finish our 4-box FAST=1 V101 TTC:100c+S6 seed (_v101_fast97c_bottom.m64, len=148635,
visit=2685f, 95c, 2 Red Coins + 2 Bob-ombs + 2 yellow + Box-3720 left!) -> 97* @ L6A2!
Target checkpoint: ~3,050..3,400f (halving our 6,120f record!), ready for speedup + rocket shave to <=1,900f!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import copy
import ctypes
import json
import os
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
SEED_95C = os.path.join(OUT_DIR, "_v101_fast97c_bottom.m64")
V100_M64 = os.path.join(BASE, "tools/jp_port/chain/v100.m64")
OUT_M64 = os.path.join(OUT_DIR, "v101_100c_s6_fast1_4box_v2.m64")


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
    p["key_coins"] = True; p["coin_step"] = 1; p["key_coin_pareto"] = True; p["key_supply_sig"] = True
    p["require_100c_first"] = True
    p["grid_log2"] = 8; p["y_grid_log2"] = 8; p["stage_bonus"] = 90
    p.pop("progress", None)
    p["directive_weights"] = {
        "RedCoin::Next": 96.0,
        "RedCoin::Chain2": 82.0,
        "Object::Break": 94.0,
        "Enemy::Kill": 95.0,
        "Coin::Collect": 96.0,
        "Coins::Reach100": 98.0,
        "Coins::Spawn100NearStar": 94.0,
        "Star::Collect": 99.0,
        "Mission::ReachRedCoinStar": 99.0,
        "Mission::ReachStar": 0.0,
        "Tech::Blj": 0.0, "Tech::BljAny": 0.0, "Rng::Toggle": 0.0,
    }
    p["directive_rules"] = [
        {"has_100c": False, "max_coins": 94, "weights": {
            "RedCoin::Next": 0.0, "RedCoin::Chain2": 0.0, "Coin::Collect": 0.0, "Star::Collect": 0.0,
            "Mission::ReachRedCoinStar": 0.0, "Coins::Reach100": 0.0, "Object::Break": 0.0, "Enemy::Kill": 0.0
        }},
        {"has_100c": False, "min_coins": 95, "max_coins": 99, "weights": {
            "RedCoin::Next": 96.0, "RedCoin::Chain2": 82.0, "Object::Break": 94.0, "Enemy::Kill": 95.0,
            "Coin::Collect": 96.0, "Coins::Reach100": 98.0, "Star::Collect": 0.0,
            "Mission::ReachRedCoinStar": 0.0, "Mission::ReachStar": 0.0
        }},
        {"has_100c": False, "min_coins": 100, "weights": {
            "Star::Collect": 99.0, "RedCoin::Next": 0.0, "Coin::Collect": 0.0,
            "Mission::ReachRedCoinStar": 0.0, "Mission::ReachStar": 0.0
        }},
        {"has_100c": True, "weights": {
            "RedCoin::Next": 99.0, "RedCoin::Chain2": 85.0, "Mission::ReachRedCoinStar": 99.0,
            "Star::Collect": 99.0, "Coin::Collect": 0.0, "Coins::Reach100": 0.0,
            "Object::Break": 0.0, "Enemy::Kill": 0.0, "Mission::ReachStar": 0.0
        }},
    ]
    ttc["children"] = [
        {"kind": "Lens", "name": "S6Lens", "params": {"center": [1815.0, -3200.0, 800.0], "radius": 1300.0, "grid_log2": 7, "y_grid_log2": 7, "stage_bonus": 160}, "children": []},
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
    hdr_jp, p95 = jc.load_m64(SEED_95C)
    f95 = len(p95)
    at_path = os.path.join(OUT_DIR, "_atlas_v101_4box_fin.json")
    json.dump(make_atlas(), open(at_path, "w"), indent=2)
    work_dir = os.path.join(OUT_DIR, "_work_v101_4box_fin")
    best_out = os.path.join(work_dir, "best.m64")
    shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)

    cmd = [
        "nice", "-n", "10", ATLAS_SEARCH,
        at_path, "3.00", "1",
        "--mode", "explore",
        "--seed", SEED_95C,
        "--out", work_dir,
        "--export-m64", best_out,
    ]
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "384"
    env["OSS_SAVE_BUDGET_MB"] = "384"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_TRIAL_FROM"] = str(f95)
    env["OSS_TRIAL_GOAL"] = "stars:97@6.2"

    print(f"=== 3.0m FINISH 4-BOX FAST=1 V101 (from 95c @ {f95}f, visit=2685f!) ===", flush=True)
    t0 = time.time()
    r = subprocess.run(cmd, cwd=BASE, env=env, capture_output=True, text=True, timeout=300)
    print(f"  atlas_search rc={r.returncode} dt={time.time()-t0:.1f}s", flush=True)
    for ln in r.stdout.splitlines()[-10:]:
        print("   ", ln, flush=True)

    if not os.path.exists(best_out):
        print("No best.m64 exported!")
        return

    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_out, pads_out = jc.load_m64(best_out)
    _, v100_pads = jc.load_m64(V100_M64)
    crc = struct.unpack("<I", hdr_out[0xE4:0xE8])[0]
    cc = struct.unpack("<H", hdr_out[0xE8:0xEA])[0]
    pref_ok = (pads_out[:len(v100_pads)] == v100_pads)
    g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
    cs_addr = jc.JP["gSaveBuffer"] + 0x0C + 13
    s96 = None; s97 = None; ex_f = None
    for i, p in enumerate(pads_out):
        g2.step_game(p)
        if s96 is None and s2.stars >= 96: s96 = i + 1
        if s97 is None and s2.stars >= 97: s97 = i + 1
        if s97 is not None and ex_f is None and s2.level == 6 and s2.area == 2 and not s2.in_save_menu():
            ex_f = i + 1; break
    if ex_f is not None:
        clean_pads = list(pads_out[:ex_f])
        for _ in range(5): g2.step_game(GamePad(0, 0, 0)); clean_pads.append(GamePad(0, 0, 0))
    else:
        clean_pads = list(pads_out)
    cs_end = ctypes.c_uint8.from_address(s2.base + cs_addr).value
    dur = len(clean_pads) - 145950
    print(f"\n=== VERIFY 4-BOX V2 ===", flush=True)
    print(f"  len={len(clean_pads)} visit={dur}f (ex_f={ex_f}, s96={s96}, s97={s97}) crc=0x{crc:08x} cc=0x{cc:04x} pref={pref_ok} end=L{s2.level}A{s2.area} st={s2.stars} cs=0x{cs_end:02x}", flush=True)
    if crc == 0x4EAA3D0E and cc == 0x004A and pref_ok and s2.stars == 97 and s2.level == 6 and s2.area == 2 and cs_end == 0x64:
        jc.save_m64(OUT_M64, hdr_jp, clean_pads)
        print(f">>> BOOOOOOM!! SAVED {OUT_M64} (visit={dur}f, SAVED {6125-dur:+d}f vs 6125f!!) <<<", flush=True)


if __name__ == "__main__":
    main()
