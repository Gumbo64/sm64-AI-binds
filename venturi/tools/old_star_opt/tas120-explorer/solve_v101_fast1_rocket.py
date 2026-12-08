#!/usr/bin/env python3
"""Solve V101 TTC:100c+S6 (95* -> 97* @ L6A2, cs_ttc=0x04 -> 0x64) TOP-DOWN from our
100% legit, 5/5 RNG-free FAST=1 Pendulum Rocket top-deck seed (_fast1_top6200_seed.m64, y=5883, len=146819)!
Stage 1 (3.0m, 1T nice-10): Top deck (y >= 2500) coin boxes & coins -> >=38c!
Stage 2 (3.0m, 1T nice-10): Drop to Blue Coin Switch (0, -19, -1400) (+35c!) -> >=75c!
Stage 3 (3.5m, 1T nice-10): Drop to Bottom 8 Red Coins (+16c) + 10c Box -> 100c (96*) + S6 (97*) -> L6A2!
Stage 4: Full continuous Frame-0 JP WASM verify + 20/20 RNG & RNG+GT invariance!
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
TOP_SEED = os.path.join(OUT_DIR, "_fast1_top6200_seed.m64")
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


def pick_best_coin_cell(jp_gen, work_dir, min_f, min_coins, want_y_max=None):
    cells = [json.loads(l) for l in open(os.path.join(work_dir, "cells.jsonl"))]
    after = [c for c in cells if c.get("frames", 0) >= min_f]
    # Auto-detect the Course_TTC coin dimension (g>=3, d>=1, max value in [2..150], ignoring d==0 pos hash and d==7 ttc_speed)!
    dim_max = {}
    for c in after:
        for g, d, v in c["key"]:
            if g >= 3 and d >= 1 and 0 <= v <= 150 and d != 7:
                if (g, d) not in dim_max or v > dim_max[(g, d)]:
                    dim_max[(g, d)] = v
    # Pick the (g, d) with highest max value in [2..150] (that's the coin bucket!)
    coin_dim = max(dim_max.items(), key=lambda kv: kv[1])[0] if dim_max else (4, 9)
    print(f"  pick_best_coin_cell ({os.path.basename(work_dir)}): auto coin_dim={coin_dim} dim_max={dim_max}", flush=True)
    cands = []
    max_cb = 0
    for c in after:
        k = {(g, d): v for g, d, v in c["key"]}
        if k.get((0, 0)) != 3585 or k.get((0, 2)) != 95:
            continue
        cb = k.get(coin_dim, 0)
        if cb > max_cb:
            max_cb = cb
        if cb >= min_coins:
            cands.append((-cb, c["frames"], cb, c["node"]))
    if not cands:
        for c in after:
            k = {(g, d): v for g, d, v in c["key"]}
            if k.get((0, 0)) == 3585 and k.get((0, 2)) == 95:
                cb = k.get(coin_dim, 0)
                if cb >= max(1, max_cb - 4):
                    cands.append((-cb, c["frames"], cb, c["node"]))
    cands.sort(key=lambda t: (t[1], t[0]))
    print(f"  pick_best_coin_cell: max_cb={max_cb}, >=min({min_coins}) count={len(cands)}", flush=True)
    tree_path = os.path.join(work_dir, "tree.bin")
    best = None
    for _, fr, cb, nd in cands[:20]:
        pads = decode_tree_node(tree_path, nd)
        g = jp_gen.create_game()
        s = jc.FastState(g, jc.JP)
        for p in pads:
            g.step_game(p)
        if s.level != 14 or s.stars != 95:
            continue
        if want_y_max is not None and s.pos[1] > want_y_max:
            continue
        if best is None or (s.coins >= min_coins and (best[0] < min_coins or len(pads) < len(best[1]))) or (best[0] < min_coins and s.coins > best[0]):
            best = (s.coins, pads, tuple(round(v, 1) for v in s.pos))
            if s.coins >= min_coins + 4:
                break
    return best


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, top_pads = jc.load_m64(TOP_SEED)
    f_top = len(top_pads)
    print(f"Loaded TOP_SEED: len={f_top}", flush=True)

    # ===== STAGE 1: Sweep top deck coins & 10c boxes (y >= 2500 -> >=36c)! =====
    cfg1, ch1, ttc1 = make_base_ttc_atlas()
    p1 = ttc1["params"]
    p1["min_stars"] = 95; p1["max_stars"] = 95
    p1["key_ttc_speed"] = True
    p1["key_red_coins"] = False; p1["key_red_coin_mask"] = False
    p1["key_coins"] = True; p1["coin_step"] = 2; p1["key_coin_pareto"] = True; p1["key_supply_sig"] = True
    p1["grid_log2"] = 8; p1["y_grid_log2"] = 8; p1["stage_bonus"] = 90
    p1["progress"] = {"kind": "thresholds", "steps": [{"min_y": 2500.0, "bonus": 120}]}
    p1["directive_weights"] = {
        "Object::Break": 98.0,
        "Coin::Collect": 95.0,
        "CoinFormation::Sweep": 92.0,
        "Coins::ClusterTour": 88.0,
        "Coins::Reach100": 85.0,
        "Coins::Milestone": 70.0,
        "Platform::Board": 20.0,
        "Platform::Ride": 20.0,
        "WallKick::Climb": 15.0,
        "Star::Collect": 0.0,
        "Mission::ReachStar": 0.0,
        "Mission::ReachRedCoinStar": 0.0,
        "RedCoin::Next": 0.0,
        "BlueCoinSwitch::Press": 0.0,
        "BlueCoinSwitch::Pound": 0.0,
        "BlueCoinSwitch::Run": 0.0,
        "Tech::Blj": 0.0, "Tech::BljAny": 0.0, "Rng::Toggle": 0.0,
    }
    p1["directive_rules"] = []
    ch1.append(ttc1)
    cfg1["atlas"]["children"] = ch1
    at1 = os.path.join(OUT_DIR, "_atlas_v101_s1_top.json")
    json.dump(cfg1, open(at1, "w"), indent=2)
    w1 = os.path.join(OUT_DIR, "_work_v101_s1_top")
    print("\n=== STAGE 1: 3.0m Top-Deck Coins (y>=2500 -> >=36c) ===", flush=True)
    run_atlas(at1, w1, 3.0, TOP_SEED, trial_from=f_top)
    b1 = pick_best_coin_cell(jp_gen, w1, f_top, min_coins=36)
    if b1 is None:
        print("Stage 1 produced no valid coin cell!")
        return
    c1, pads1, pos1 = b1
    s1_m64 = os.path.join(OUT_DIR, "_v101_fast1_stage1.m64")
    jc.save_m64(s1_m64, hdr_jp, pads1)
    print(f">>> STAGE 1 RESULT: len={len(pads1)} (+{len(pads1)-f_top}f) coins={c1} pos={pos1} <<<", flush=True)

    # ===== STAGE 2: Drop to Blue Coin Switch (0, -19, -1400) (+35c!) -> >=75c! =====
    cfg2, ch2, ttc2 = make_base_ttc_atlas()
    p2 = ttc2["params"]
    p2["min_stars"] = 95; p2["max_stars"] = 95
    p2["key_ttc_speed"] = True
    p2["key_red_coins"] = False; p2["key_red_coin_mask"] = False
    p2["key_coins"] = True; p2["coin_step"] = 2; p2["key_coin_pareto"] = True; p2["key_supply_sig"] = True
    p2["grid_log2"] = 8; p2["y_grid_log2"] = 8; p2["stage_bonus"] = 90
    p2.pop("progress", None)
    p2["directive_weights"] = {
        "BlueCoinSwitch::Pound": 99.0,
        "BlueCoinSwitch::Press": 99.0,
        "BlueCoinSwitch::Run": 99.0,
        "HiddenBlueCoin::Collect": 99.0,
        "Coin::Collect": 70.0,
        "CoinFormation::Sweep": 70.0,
        "Coins::ClusterTour": 70.0,
        "Coins::Reach100": 75.0,
        "Object::Break": 65.0,
        "Star::Collect": 0.0,
        "Mission::ReachStar": 0.0,
        "Mission::ReachRedCoinStar": 0.0,
        "RedCoin::Next": 0.0,
        "Tech::Blj": 0.0, "Tech::BljAny": 0.0, "Rng::Toggle": 0.0,
    }
    p2["directive_rules"] = [
        {"has_100c": False, "max_coins": max(0, c1 - 1), "weights": {"BlueCoinSwitch::Pound": 0.0, "BlueCoinSwitch::Press": 0.0, "BlueCoinSwitch::Run": 0.0, "HiddenBlueCoin::Collect": 0.0, "Coin::Collect": 0.0, "Coins::ClusterTour": 0.0, "Coins::Reach100": 0.0}}
    ]
    ttc2["children"] = [
        {
            "kind": "Lens",
            "name": "TTCBlueSwitchLens",
            "params": {"center": [0.0, -19.0, -1600.0], "radius": 2200.0, "grid_log2": 7, "y_grid_log2": 7, "stage_bonus": 130},
            "children": [],
        }
    ]
    ch2.append(ttc2)
    cfg2["atlas"]["children"] = ch2
    at2 = os.path.join(OUT_DIR, "_atlas_v101_s2_blue.json")
    json.dump(cfg2, open(at2, "w"), indent=2)
    w2 = os.path.join(OUT_DIR, "_work_v101_s2_blue")
    print(f"\n=== STAGE 2: 3.0m Drop to Blue Coin Switch ({c1}c -> >=75c) ===", flush=True)
    run_atlas(at2, w2, 3.0, s1_m64, trial_from=len(pads1))
    b2 = pick_best_coin_cell(jp_gen, w2, len(pads1), min_coins=75, want_y_max=1000.0)
    if b2 is None:
        b2 = pick_best_coin_cell(jp_gen, w2, len(pads1), min_coins=70)
    if b2 is None:
        print("Stage 2 produced no valid coin cell!")
        return
    c2, pads2, pos2 = b2
    s2_m64 = os.path.join(OUT_DIR, "_v101_fast1_stage2.m64")
    jc.save_m64(s2_m64, hdr_jp, pads2)
    print(f">>> STAGE 2 RESULT: len={len(pads2)} (+{len(pads2)-len(pads1)}f) coins={c2} pos={pos2} <<<", flush=True)

    # ===== STAGE 3: Drop to Bottom 8 Red Coins (+16c) + 10c Box -> 100c (96*) + S6 (97*) -> L6A2! =====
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
        "RedCoin::Chain2": 70.0,
        "Object::Break": 80.0,
        "Coin::Collect": 80.0,
        "CoinFormation::Sweep": 75.0,
        "Coins::ClusterTour": 75.0,
        "Coins::Reach100": 85.0,
        "Coins::Spawn100NearStar": 80.0,
        "Star::Collect": 98.0,
        "Mission::ReachRedCoinStar": 95.0,
        "Mission::ReachStar": 0.0,
        "Tech::Blj": 0.0, "Tech::BljAny": 0.0, "Rng::Toggle": 0.0,
    }
    p3["directive_rules"] = [
        {
            "has_100c": False,
            "max_coins": max(0, c2 - 1),
            "weights": {"RedCoin::Next": 0.0, "Coin::Collect": 0.0, "Star::Collect": 0.0, "Mission::ReachRedCoinStar": 0.0, "Coins::Reach100": 0.0}
        },
        {
            "has_100c": False,
            "min_coins": c2,
            "max_coins": 99,
            "weights": {"RedCoin::Next": 92.0, "RedCoin::Chain2": 70.0, "Object::Break": 80.0, "Coin::Collect": 85.0, "Coins::Reach100": 88.0, "Star::Collect": 0.0, "Mission::ReachRedCoinStar": 0.0, "Mission::ReachStar": 0.0}
        },
        {
            "has_100c": False,
            "min_coins": 100,
            "weights": {"Star::Collect": 99.0, "RedCoin::Next": 0.0, "Coin::Collect": 0.0, "Mission::ReachRedCoinStar": 0.0, "Mission::ReachStar": 0.0}
        },
        {
            "has_100c": True,
            "weights": {"RedCoin::Next": 98.0, "RedCoin::Chain2": 80.0, "Mission::ReachRedCoinStar": 99.0, "Star::Collect": 99.0, "Coin::Collect": 0.0, "Coins::Reach100": 0.0, "Mission::ReachStar": 0.0}
        }
    ]
    ch3.append(ttc3)
    ch3.append({
        "kind": "Stage",
        "name": "Hub_Exit_62",
        "params": {"level": 6, "area": 2, "min_stars": 97, "max_stars": 120, "grid_log2": 9, "stage_bonus": 220},
        "children": [],
    })
    cfg3["atlas"]["children"] = ch3
    at3 = os.path.join(OUT_DIR, "_atlas_v101_s3_finish.json")
    json.dump(cfg3, open(at3, "w"), indent=2)
    w3 = os.path.join(OUT_DIR, "_work_v101_s3_finish")
    best3 = os.path.join(w3, "best.m64")
    print(f"\n=== STAGE 3: 3.5m Bottom 8 Red Coins + 100c + S6 -> 97* @ L6A2 (from {c2}c @ {len(pads2)}f) ===", flush=True)
    run_atlas(at3, w3, 3.5, s2_m64, export_m64=best3, trial_from=len(pads2), trial_goal="stars:97@6.2")

    if not os.path.exists(best3):
        print("Stage 3 did not export best.m64!")
        return

    # ===== STAGE 4: Full Continuous Frame-0 JP WASM verify + 20/20 RNG+GT invariance! =====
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
    # Trim cleanly to ex_f + 5 settle frames if reached L6A2!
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
    print(f"\n=== STAGE 4 FRAME-0 CONTINUOUS JP WASM VERIFY ===", flush=True)
    print(f"  len={len(clean_pads)} (visit={dur}f vs SLOW=0 8687f: {dur-8687:+d}f!, l14={ex_f-ttc_en if ex_f and ttc_en else None}f)", flush=True)
    print(f"  crc=0x{crc:08x} cc=0x{cc:04x} v100_prefix={pref_ok} spd={spd} end=L{s2.level}A{s2.area} st={s2.stars} cs_ttc=0x{cs_end:02x} rng=0x{s2.rng:04x}", flush=True)
    if crc == 0x4EAA3D0E and cc == 0x004A and pref_ok and s2.stars == 97 and s2.level == 6 and s2.area == 2 and cs_end == 0x64:
        jc.save_m64(DELIVER, hdr_jp, clean_pads)
        # 20/20 RNG & RNG+GT invariance test at L14A1 entry!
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
        print(f"  20-TRIAL INVARIANCE: RNG={rng_ok}/20, RNG+GT={rng_gt_ok}/20!", flush=True)
        print(f">>> BOOOOOOM!! DELIVERED {DELIVER} (visit={dur}f, SAVED {8687-dur:+d}f vs SLOW=0!!) <<<", flush=True)


if __name__ == "__main__":
    main()
