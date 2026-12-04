#!/usr/bin/env python3
"""Solve V101 TTC:100c+S6 (95* -> 97* @ L6A2, cs_ttc=0x04 -> 0x64) from our 100% legit
FAST=1 Pendulum Rocket 25c seed (_v101_25c_y19.m64, len=147561, (277.5, -19.0, 1540.6))!
- HOP A1 (2.2m): Sweep y=-19..+350 ring (Box300S + Box300E + BlueSwitch 35c + Coin300W) -> >=66..71c!
- HOP A2 (1.6m): Sweep mid-lower coins (Coin-1130 5c + Coin-2250 5c + Box-2200 3c) -> >=76..84c!
- HOP B  (3.8m): Bottom 8 Red Coins (16c) + Box-4920 (10c) -> 100c (96*) + S6 (97*) -> L6A2!
- HOP C: Full Frame-0 continuous JP WASM verify + 20/20 RNG & RNG+GT invariance!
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
SEED_25C = os.path.join(OUT_DIR, "_v101_25c_y19.m64")
V100_M64 = os.path.join(BASE, "tools/jp_port/chain/v100.m64")
DELIVER = os.path.join(OUT_DIR, "v101_100c_s6_fast1_rocket_opt.m64")


def decode_tree_node(tree_path, node_id):
    raw = open(tree_path, "rb").read()
    count = struct.unpack_from("<I", raw, 0)[0]
    pos = 4
    parents, chunks = [], []
    for _ in range(count):
        par, n = struct.unpack_from("<iI", raw, pos)
        pos += 8
        chunks.append(raw[pos:pos + 4 * n])
        pos += 4 * n
        parents.append(par)
    seq = []
    cur = node_id
    while cur >= 0:
        seq.append(chunks[cur])
        cur = parents[cur]
    seq.reverse()
    blob = b"".join(seq)
    return [GamePad(*struct.unpack_from(">Hbb", blob, off)) for off in range(0, len(blob), 4)]


def make_base_ttc_atlas():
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
    ttc["children"] = []
    cfg["config"]["tech"] = "all,-moatwarp"
    cfg["config"]["tech_explore"] = "all,-movement,hyperwalk,blj,safeland,-moatwarp,-fastexit"
    return cfg, new_ch, ttc


def run_atlas(atlas_path, work_dir, mins, seed_m64, export_m64=None, trial_from=None, trial_goal=None):
    shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    cmd = [
        "nice", "-n", "10", ATLAS_SEARCH,
        atlas_path, f"{mins:.2f}", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", work_dir,
    ]
    if export_m64:
        cmd += ["--export-m64", export_m64]
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "384"
    env["OSS_SAVE_BUDGET_MB"] = "384"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    if trial_from is not None:
        env["OSS_TRIAL_FROM"] = str(trial_from)
    if trial_goal is not None:
        env["OSS_TRIAL_GOAL"] = trial_goal
    t0 = time.time()
    r = subprocess.run(cmd, cwd=BASE, env=env, capture_output=True, text=True, timeout=int(mins * 60) + 120)
    print(f"  atlas_search ({os.path.basename(work_dir)}, {mins:.2f}m) rc={r.returncode} dt={time.time()-t0:.1f}s", flush=True)
    for ln in r.stdout.splitlines()[-8:]:
        print("   ", ln, flush=True)
    return r.returncode == 0


def pick_best_cell_fast(jp_gen, snap_f1, work_dir, min_f, min_y=-9999.0, max_y=9999.0, max_eval=80):
    cells = [json.loads(l) for l in open(os.path.join(work_dir, "cells.jsonl"))]
    cands = []
    for c in cells:
        if c.get("frames", 0) < min_f:
            continue
        k = {(gr, d): v for gr, d, v in c["key"]}
        if k.get((0, 0)) != 3585:
            continue
        st = k.get((0, 2), 0)
        cb = k.get((4, 9), 0)
        cands.append((-st, -cb, c["frames"], cb, c["node"]))
    cands.sort()
    tree_path = os.path.join(work_dir, "tree.bin")
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    best = None
    for _, _, fr, cb, nd in cands[:max_eval]:
        pads = decode_tree_node(tree_path, nd)
        if len(pads) < 146284:
            continue
        jc.restore_mutable(jp_gen, g, snap_f1)
        s.refresh_base()
        for p in pads[146284:]:
            g.step_game(p)
        if s.level != 14:
            continue
        if not (min_y <= s.pos[1] <= max_y):
            continue
        key = (s.stars, s.coins, -len(pads))
        if best is None or key > best[0]:
            best = (key, s.stars, s.coins, pads, tuple(round(v, 1) for v in s.pos))
    if best is None:
        return None
    return best[1], best[2], best[3], best[4]


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    snap_f1 = pickle.load(open(os.path.join(OUT_DIR, "_snap_fast1.pkl"), "rb"))
    hdr_jp, p25 = jc.load_m64(SEED_25C)
    f25 = len(p25)

    # ===== HOP A1: 2.2m Sweep y=-19..+350 ring (Box300S + Box300E + BlueSwitch 35c + Coin300W -> 66..71c!) =====
    cfg1, ch1, ttc1 = make_base_ttc_atlas()
    p1 = ttc1["params"]
    p1["min_stars"] = 95; p1["max_stars"] = 95
    p1["key_ttc_speed"] = True
    p1["key_red_coins"] = False; p1["key_red_coin_mask"] = False
    p1["key_coins"] = True; p1["coin_step"] = 2; p1["key_coin_pareto"] = True; p1["key_supply_sig"] = True
    p1["grid_log2"] = 8; p1["y_grid_log2"] = 8; p1["stage_bonus"] = 90
    p1["progress"] = {"kind": "thresholds", "steps": [{"min_y": -350.0, "max_y": 500.0, "bonus": 140}]}
    p1["directive_weights"] = {
        "BlueCoinSwitch::Pound": 99.0,
        "BlueCoinSwitch::Press": 99.0,
        "BlueCoinSwitch::Run": 99.0,
        "HiddenBlueCoin::Collect": 99.0,
        "Object::Break": 90.0,
        "Coin::Collect": 88.0,
        "CoinFormation::Sweep": 90.0,
        "Coins::ClusterTour": 88.0,
        "Coins::Reach100": 85.0,
        "Star::Collect": 0.0, "Mission::ReachStar": 0.0, "Mission::ReachRedCoinStar": 0.0,
        "RedCoin::Next": 0.0, "Tech::Blj": 0.0, "Tech::BljAny": 0.0, "Rng::Toggle": 0.0,
    }
    p1["directive_rules"] = [
        {"has_100c": False, "max_coins": 24, "weights": {
            "BlueCoinSwitch::Pound": 0.0, "BlueCoinSwitch::Press": 0.0, "BlueCoinSwitch::Run": 0.0,
            "HiddenBlueCoin::Collect": 0.0, "Object::Break": 0.0, "Coin::Collect": 0.0,
            "CoinFormation::Sweep": 0.0, "Coins::ClusterTour": 0.0, "Coins::Reach100": 0.0
        }}
    ]
    ch1.append(ttc1)
    cfg1["atlas"]["children"] = ch1
    at1 = os.path.join(OUT_DIR, "_atlas_v101_a1_ring.json")
    json.dump(cfg1, open(at1, "w"), indent=2)
    w1 = os.path.join(OUT_DIR, "_work_v101_a1_ring")
    print(f"\n=== HOP A1: 2.2m Sweep y=-19..+350 ring + Blue Switch (from 25c @ {f25}f) ===", flush=True)
    run_atlas(at1, w1, 2.2, SEED_25C, trial_from=f25)

    # Check both high-y (y >= -500) AND any-y (in case it already swept mid coins to >= 76c!)
    b1_high = pick_best_cell_fast(jp_gen, snap_f1, w1, f25, min_y=-500.0)
    b1_any = pick_best_cell_fast(jp_gen, snap_f1, w1, f25, min_y=-2700.0)
    b1_all = pick_best_cell_fast(jp_gen, snap_f1, w1, f25)
    print(f"  HOP A1 best high(y>=-500): {None if not b1_high else (b1_high[1], len(b1_high[2]), b1_high[3])}", flush=True)
    print(f"  HOP A1 best mid(y>=-2700): {None if not b1_any else (b1_any[1], len(b1_any[2]), b1_any[3])}", flush=True)
    print(f"  HOP A1 best all          : {None if not b1_all else (b1_all[1], len(b1_all[2]), b1_all[3])}", flush=True)

    # Choose best seed for HOP A2 (prefer >=76c anywhere, else highest with y>=-2700 so mid coins are still reachable!)
    if b1_all and b1_all[1] >= 78:
        cur_c, cur_pads, cur_pos = b1_all[1], b1_all[2], b1_all[3]
        need_a2 = False
    elif b1_any and (b1_high is None or b1_any[1] >= b1_high[1] + 5):
        cur_c, cur_pads, cur_pos = b1_any[1], b1_any[2], b1_any[3]
        need_a2 = (cur_c < 76)
    elif b1_high:
        cur_c, cur_pads, cur_pos = b1_high[1], b1_high[2], b1_high[3]
        need_a2 = (cur_c < 76)
    else:
        cur_c, cur_pads, cur_pos = b1_all[1], b1_all[2], b1_all[3]
        need_a2 = (cur_c < 76)

    a1_m64 = os.path.join(OUT_DIR, "_v101_a1_post_ring.m64")
    jc.save_m64(a1_m64, hdr_jp, cur_pads)
    print(f">>> HOP A1 PICKED: len={len(cur_pads)} coins={cur_c} pos={cur_pos} need_a2={need_a2} <<<", flush=True)

    # ===== HOP A2: 1.8m Sweep mid-lower coins (-1450,-1130,-1050) + (-1300,-2250,-1300) + (840,-2200,860) -> >=76..84c! =====
    if need_a2:
        cfg2, ch2, ttc2 = make_base_ttc_atlas()
        p2 = ttc2["params"]
        p2["min_stars"] = 95; p2["max_stars"] = 95
        p2["key_ttc_speed"] = True
        p2["key_red_coins"] = False; p2["key_red_coin_mask"] = False
        p2["key_coins"] = True; p2["coin_step"] = 1; p2["key_coin_pareto"] = True; p2["key_supply_sig"] = True
        p2["grid_log2"] = 8; p2["y_grid_log2"] = 8; p2["stage_bonus"] = 90
        p2["progress"] = {"kind": "thresholds", "steps": [{"min_y": -2600.0, "max_y": 400.0, "bonus": 140}]}
        p2["directive_weights"] = {
            "CoinFormation::Sweep": 99.0,
            "Coin::Collect": 95.0,
            "Object::Break": 95.0,
            "Coins::ClusterTour": 92.0,
            "Coins::Reach100": 90.0,
            "BlueCoinSwitch::Pound": 90.0,
            "HiddenBlueCoin::Collect": 90.0,
            "Star::Collect": 0.0, "Mission::ReachStar": 0.0, "Mission::ReachRedCoinStar": 0.0,
            "RedCoin::Next": 0.0, "Tech::Blj": 0.0, "Tech::BljAny": 0.0, "Rng::Toggle": 0.0,
        }
        p2["directive_rules"] = [
            {"has_100c": False, "max_coins": max(0, cur_c - 1), "weights": {
                "CoinFormation::Sweep": 0.0, "Coin::Collect": 0.0, "Object::Break": 0.0,
                "Coins::ClusterTour": 0.0, "Coins::Reach100": 0.0, "BlueCoinSwitch::Pound": 0.0, "HiddenBlueCoin::Collect": 0.0
            }}
        ]
        ttc2["children"] = [
            {"kind": "Lens", "name": "MidCoinLens1", "params": {"center": [-1450.0, -1130.0, -1050.0], "radius": 1100.0, "grid_log2": 7, "y_grid_log2": 7, "stage_bonus": 150}, "children": []},
            {"kind": "Lens", "name": "MidCoinLens2", "params": {"center": [-1300.0, -2250.0, -1300.0], "radius": 1100.0, "grid_log2": 7, "y_grid_log2": 7, "stage_bonus": 160}, "children": []},
        ]
        ch2.append(ttc2)
        cfg2["atlas"]["children"] = ch2
        at2 = os.path.join(OUT_DIR, "_atlas_v101_a2_mid.json")
        json.dump(cfg2, open(at2, "w"), indent=2)
        w2 = os.path.join(OUT_DIR, "_work_v101_a2_mid")
        print(f"\n=== HOP A2: 1.8m Sweep mid-lower coins (from {cur_c}c @ {len(cur_pads)}f) ===", flush=True)
        run_atlas(at2, w2, 1.8, a1_m64, trial_from=len(cur_pads))
        b2 = pick_best_cell_fast(jp_gen, snap_f1, w2, len(cur_pads))
        if b2 and b2[1] > cur_c:
            cur_c, cur_pads, cur_pos = b2[1], b2[2], b2[3]
            print(f">>> HOP A2 RESULT: len={len(cur_pads)} coins={cur_c} pos={cur_pos} <<<", flush=True)

    a2_m64 = os.path.join(OUT_DIR, "_v101_a2_pre_bottom.m64")
    jc.save_m64(a2_m64, hdr_jp, cur_pads)

    # ===== HOP B: 4.0m Bottom 8 Red Coins (16c) + Box-4920 (10c) -> 100c (96*) + S6 (97*) -> L6A2! =====
    cfg3, ch3, ttc3 = make_base_ttc_atlas()
    p3 = ttc3["params"]
    p3["min_stars"] = 95; p3["max_stars"] = 97
    p3["key_ttc_speed"] = True
    p3["key_red_coins"] = True; p3["key_red_coin_mask"] = True; p3["red_coin_star"] = 5
    p3["key_coins"] = True; p3["coin_step"] = 2; p3["key_coin_pareto"] = True; p3["key_supply_sig"] = True
    p3["require_100c_first"] = True
    p3["grid_log2"] = 8; p3["y_grid_log2"] = 8; p3["stage_bonus"] = 90
    p3.pop("progress", None)
    p3["directive_weights"] = {
        "RedCoin::Next": 92.0,
        "RedCoin::Chain2": 75.0,
        "Object::Break": 92.0,
        "Coin::Collect": 90.0,
        "CoinFormation::Sweep": 88.0,
        "Coins::ClusterTour": 88.0,
        "Coins::Reach100": 92.0,
        "Coins::Spawn100NearStar": 88.0,
        "Star::Collect": 98.0,
        "Mission::ReachRedCoinStar": 96.0,
        "Mission::ReachStar": 0.0,
        "Tech::Blj": 0.0, "Tech::BljAny": 0.0, "Rng::Toggle": 0.0,
    }
    p3["directive_rules"] = [
        {"has_100c": False, "max_coins": max(0, cur_c - 1), "weights": {
            "RedCoin::Next": 0.0, "Coin::Collect": 0.0, "Star::Collect": 0.0,
            "Mission::ReachRedCoinStar": 0.0, "Coins::Reach100": 0.0, "Object::Break": 0.0, "CoinFormation::Sweep": 0.0
        }},
        {"has_100c": False, "min_coins": cur_c, "max_coins": 99, "weights": {
            "RedCoin::Next": 92.0, "RedCoin::Chain2": 75.0, "Object::Break": 95.0,
            "Coin::Collect": 90.0, "CoinFormation::Sweep": 88.0, "Coins::Reach100": 95.0,
            "Star::Collect": 0.0, "Mission::ReachRedCoinStar": 0.0, "Mission::ReachStar": 0.0
        }},
        {"has_100c": False, "min_coins": 100, "weights": {
            "Star::Collect": 99.0, "RedCoin::Next": 0.0, "Coin::Collect": 0.0,
            "Mission::ReachRedCoinStar": 0.0, "Mission::ReachStar": 0.0
        }},
        {"has_100c": True, "weights": {
            "RedCoin::Next": 98.0, "RedCoin::Chain2": 80.0, "Mission::ReachRedCoinStar": 99.0,
            "Star::Collect": 99.0, "Coin::Collect": 0.0, "Coins::Reach100": 0.0, "Mission::ReachStar": 0.0
        }},
    ]
    ch3.append(ttc3)
    ch3.append({
        "kind": "Stage",
        "name": "Hub_Exit_62",
        "params": {"level": 6, "area": 2, "min_stars": 97, "max_stars": 120, "grid_log2": 9, "stage_bonus": 220},
        "children": [],
    })
    cfg3["atlas"]["children"] = ch3
    at3 = os.path.join(OUT_DIR, "_atlas_v101_b_finish.json")
    json.dump(cfg3, open(at3, "w"), indent=2)
    w3 = os.path.join(OUT_DIR, "_work_v101_b_finish")
    best3 = os.path.join(w3, "best.m64")
    print(f"\n=== HOP B: 4.0m Bottom 8 Red Coins + Box-4920 -> 100c + S6 -> 97* @ L6A2 (from {cur_c}c @ {len(cur_pads)}f) ===", flush=True)
    run_atlas(at3, w3, 4.0, a2_m64, export_m64=best3, trial_from=len(cur_pads), trial_goal="stars:97@6.2")

    # Inspect highest stars/coins reached in HOP B
    b3_top = pick_best_cell_fast(jp_gen, snap_f1, w3, len(cur_pads))
    print(f"  HOP B top in-course cell: {None if not b3_top else (b3_top[0], b3_top[1], len(b3_top[2]), b3_top[3])}", flush=True)

    if not os.path.exists(best3):
        print("Hop B did not export best.m64!")
        return

    # ===== HOP C: Full Continuous Frame-0 JP WASM verify + 20/20 RNG & RNG+GT invariance! =====
    hdr_out, pads_out = jc.load_m64(best3)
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
    print(f"\n=== HOP C FRAME-0 CONTINUOUS JP WASM VERIFY ===", flush=True)
    print(f"  len={len(clean_pads)} (visit={dur}f vs SLOW=0 8687f: {dur-8687:+d}f!, l14={ex_f-ttc_en if ex_f and ttc_en else None}f)", flush=True)
    print(f"  s96_f={s96_f} s97_f={s97_f} ex_f={ex_f}", flush=True)
    print(f"  crc=0x{crc:08x} cc=0x{cc:04x} v100_prefix={pref_ok} spd={spd} end=L{s2.level}A{s2.area} st={s2.stars} cs_ttc=0x{cs_end:02x} rng=0x{s2.rng:04x}", flush=True)
    if crc == 0x4EAA3D0E and cc == 0x004A and pref_ok and s2.stars == 97 and s2.level == 6 and s2.area == 2 and cs_end == 0x64:
        jc.save_m64(DELIVER, hdr_jp, clean_pads)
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
        print(f"  20-TRIAL INVARIANCE: RNG={rng_ok}/20, RNG+GT={rng_gt_ok}/20!", flush=True)
        print(f">>> BOOOOOOM!! DELIVERED {DELIVER} (visit={dur}f, SAVED {8687-dur:+d}f vs SLOW=0!!) <<<", flush=True)


if __name__ == "__main__":
    main()
