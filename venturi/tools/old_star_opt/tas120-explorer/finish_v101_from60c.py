#!/usr/bin/env python3
"""Finish V101 TTC:100c+S6 (95* -> 97* @ L6A2, cs_ttc=0x04 -> 0x64) from our 100% legit
FAST=1 Pendulum Rocket + 7-Blue-Coin seed (_v101_60c_post_bluesw.m64, len=147915, 60c @ y=-19)!
- HOP 1 (2.2m): Sweep mid-tower static coins & boxes (Coin300W, Box300E/S, Coin-1130, Coin-2250, Box-2200, Box-3720) -> >=76..86c with bottom 8 Red Coins + Box-4920 intact (potential >= 102c)!
- HOP 2 (4.0m): Sweep bottom 8 Red Coins (+16c) + Box-4920 (+10c) -> 100c (96*) + S6 (97*) -> L6A2!
- HOP 3: Full Frame-0 continuous JP WASM verify + 20-trial RNG & RNG+GT invariance!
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
SEED_60C = os.path.join(OUT_DIR, "_v101_60c_post_bluesw.m64")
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


def bottom_potential(s):
    """Count remaining red coins (2c each) + Box-4920 (10c) + Box-3720 (3c) at bottom."""
    pool = jc.JP["gObjectPool"]
    rem_red = 0
    box4920 = 0
    box3720 = 0
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value:
            continue
        bhv = ctypes.c_uint32.from_address(a + 0x20C).value
        if bhv == 0x007F8A90:
            rem_red += 1
        elif bhv == 0x007F6E20:
            y = ctypes.c_float.from_address(a + 0xA4).value
            oact = ctypes.c_int32.from_address(a + 0x14C).value
            if oact < 3:
                if abs(y + 4920.0) < 80.0:
                    box4920 = 10
                elif abs(y + 3720.0) < 80.0:
                    box3720 = 3
    return rem_red, box4920, box3720


def pick_best_hop1_cell(jp_gen, snap_f1, work_dir, min_f, max_eval=120):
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
        rem_red, b4920, b3720 = bottom_potential(s)
        pot = s.coins + 2 * rem_red + b4920 + b3720
        # Prefer cells with potential >= 102 AND highest coins!
        feasible = 1 if pot >= 102 else 0
        # Prioritize feasible, then highest coins (capped at 86 so we don't waste time over-collecting), then highest pot, then shortest frames
        score = (feasible, min(s.coins, 86), pot, s.coins, -len(pads))
        if best is None or score > best[0]:
            best = (score, s.stars, s.coins, pot, rem_red, b4920, pads, tuple(round(v, 1) for v in s.pos))
    return best


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    snap_f1 = pickle.load(open(os.path.join(OUT_DIR, "_snap_fast1.pkl"), "rb"))
    hdr_jp, p60 = jc.load_m64(SEED_60C)
    f60 = len(p60)

    # ===== HOP 1: 2.2m Sweep mid-tower coins/boxes (from 60c @ y=-19 -> 76..86c with potential >= 102c!) =====
    cfg1, ch1, ttc1 = make_base_ttc_atlas()
    p1 = ttc1["params"]
    p1["min_stars"] = 95; p1["max_stars"] = 95
    p1["key_ttc_speed"] = True
    p1["key_red_coins"] = False; p1["key_red_coin_mask"] = False
    p1["key_coins"] = True; p1["coin_step"] = 1; p1["key_coin_pareto"] = True; p1["key_supply_sig"] = True
    p1["grid_log2"] = 8; p1["y_grid_log2"] = 8; p1["stage_bonus"] = 90
    p1["progress"] = {"kind": "thresholds", "steps": [
        {"min_y": -2600.0, "max_y": 450.0, "bonus": 150},
    ]}
    p1["directive_weights"] = {
        "CoinFormation::Sweep": 99.0,
        "Coin::Collect": 95.0,
        "Object::Break": 95.0,
        "Coins::ClusterTour": 92.0,
        "Coins::Reach100": 90.0,
        "Star::Collect": 0.0, "Mission::ReachStar": 0.0, "Mission::ReachRedCoinStar": 0.0,
        "RedCoin::Next": 0.0, "RedCoin::Chain2": 0.0,
        "Tech::Blj": 0.0, "Tech::BljAny": 0.0, "Rng::Toggle": 0.0,
    }
    p1["directive_rules"] = [
        {"has_100c": False, "max_coins": 59, "weights": {
            "CoinFormation::Sweep": 0.0, "Coin::Collect": 0.0, "Object::Break": 0.0,
            "Coins::ClusterTour": 0.0, "Coins::Reach100": 0.0
        }}
    ]
    ttc1["children"] = [
        {"kind": "Lens", "name": "MidCoin1130", "params": {"center": [-1450.0, -1130.0, -1050.0], "radius": 1100.0, "grid_log2": 7, "y_grid_log2": 7, "stage_bonus": 150}, "children": []},
        {"kind": "Lens", "name": "MidCoin2250", "params": {"center": [-1300.0, -2250.0, -1300.0], "radius": 1100.0, "grid_log2": 7, "y_grid_log2": 7, "stage_bonus": 160}, "children": []},
        {"kind": "Lens", "name": "MidBox2200",  "params": {"center": [  840.0, -2200.0,   860.0], "radius": 900.0,  "grid_log2": 7, "y_grid_log2": 7, "stage_bonus": 150}, "children": []},
    ]
    ch1.append(ttc1)
    cfg1["atlas"]["children"] = ch1
    at1 = os.path.join(OUT_DIR, "_atlas_v101_60c_h1.json")
    json.dump(cfg1, open(at1, "w"), indent=2)
    w1 = os.path.join(OUT_DIR, "_work_v101_60c_h1")
    print(f"\n=== HOP 1: 2.2m Mid-tower sweep from 60c @ {f60}f ===", flush=True)
    run_atlas(at1, w1, 2.2, SEED_60C, trial_from=f60)

    b1 = pick_best_hop1_cell(jp_gen, snap_f1, w1, f60)
    assert b1 is not None
    _, st1, c1, pot1, rred1, b4920_1, pads1, pos1 = b1
    h1_m64 = os.path.join(OUT_DIR, "_v101_60c_h1_out.m64")
    jc.save_m64(h1_m64, hdr_jp, pads1)
    print(f">>> HOP 1 PICKED: len={len(pads1)} (+{len(pads1)-f60}f) st={st1} coins={c1} pot={pot1} (rem_red={rred1}, b4920={b4920_1}) pos={pos1} <<<", flush=True)

    # ===== HOP 2: 4.5m Bottom 8 Red Coins + Box-4920 -> 100c (96*) + S6 (97*) -> L6A2! =====
    cfg2, ch2, ttc2 = make_base_ttc_atlas()
    p2 = ttc2["params"]
    p2["min_stars"] = 95; p2["max_stars"] = 97
    p2["key_ttc_speed"] = True
    p2["key_red_coins"] = True; p2["key_red_coin_mask"] = True; p2["red_coin_star"] = 5
    p2["key_coins"] = True; p2["coin_step"] = 2; p2["key_coin_pareto"] = True; p2["key_supply_sig"] = True
    p2["require_100c_first"] = True
    p2["grid_log2"] = 8; p2["y_grid_log2"] = 8; p2["stage_bonus"] = 90
    p2.pop("progress", None)
    p2["directive_weights"] = {
        "RedCoin::Next": 92.0,
        "RedCoin::Chain2": 75.0,
        "Object::Break": 98.0,
        "Coin::Collect": 92.0,
        "CoinFormation::Sweep": 90.0,
        "Coins::ClusterTour": 90.0,
        "Coins::Reach100": 95.0,
        "Coins::Spawn100NearStar": 90.0,
        "Star::Collect": 99.0,
        "Mission::ReachRedCoinStar": 98.0,
        "Mission::ReachStar": 0.0,
        "Tech::Blj": 0.0, "Tech::BljAny": 0.0, "Rng::Toggle": 0.0,
    }
    p2["directive_rules"] = [
        {"has_100c": False, "max_coins": max(0, c1 - 1), "weights": {
            "RedCoin::Next": 0.0, "RedCoin::Chain2": 0.0, "Coin::Collect": 0.0, "Star::Collect": 0.0,
            "Mission::ReachRedCoinStar": 0.0, "Coins::Reach100": 0.0, "Object::Break": 0.0, "CoinFormation::Sweep": 0.0
        }},
        {"has_100c": False, "min_coins": c1, "max_coins": 99, "weights": {
            "RedCoin::Next": 92.0, "RedCoin::Chain2": 75.0, "Object::Break": 98.0,
            "Coin::Collect": 92.0, "CoinFormation::Sweep": 90.0, "Coins::Reach100": 95.0,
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
    ttc2["children"] = [
        {"kind": "Lens", "name": "Box4920Lens", "params": {"center": [280.0, -4920.0, 1660.0], "radius": 900.0, "grid_log2": 7, "y_grid_log2": 7, "stage_bonus": 130}, "children": []},
    ]
    ch2.append(ttc2)
    ch2.append({
        "kind": "Stage",
        "name": "Hub_Exit_62",
        "params": {"level": 6, "area": 2, "min_stars": 97, "max_stars": 120, "grid_log2": 9, "stage_bonus": 240},
        "children": [],
    })
    cfg2["atlas"]["children"] = ch2
    at2 = os.path.join(OUT_DIR, "_atlas_v101_60c_h2.json")
    json.dump(cfg2, open(at2, "w"), indent=2)
    w2 = os.path.join(OUT_DIR, "_work_v101_60c_h2")
    best2 = os.path.join(w2, "best.m64")
    print(f"\n=== HOP 2: 4.5m Bottom Red Coins + Box-4920 -> 100c + S6 -> 97* @ L6A2 (from {c1}c @ {len(pads1)}f) ===", flush=True)
    run_atlas(at2, w2, 4.5, h1_m64, export_m64=best2, trial_from=len(pads1), trial_goal="stars:97@6.2")

    # Log best in-course progress even if not finished
    b2_top = pick_best_hop1_cell(jp_gen, snap_f1, w2, len(pads1), max_eval=60)
    if b2_top:
        print(f"  HOP 2 top in-course cell: st={b2_top[1]} coins={b2_top[2]} pot={b2_top[3]} rem_red={b2_top[4]} b4920={b2_top[5]} len={len(b2_top[6])} pos={b2_top[7]}", flush=True)

    if not os.path.exists(best2):
        print("Hop 2 did not export best.m64!")
        return

    # ===== HOP 3: Full Continuous Frame-0 JP WASM verify + 20-trial RNG & RNG+GT invariance! =====
    hdr_out, pads_out = jc.load_m64(best2)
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
    print(f"\n=== HOP 3 FRAME-0 CONTINUOUS JP WASM VERIFY ===", flush=True)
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
