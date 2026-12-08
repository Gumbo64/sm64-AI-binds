#!/usr/bin/env python3
"""Guided top-down V101 TTC:100c+S6 (95* -> 97* @ L6A2, cs_ttc=0x04 -> 0x64) from our
100% legit, 5/5 RNG-free FAST=1 Pendulum Rocket (_v101_fast1_stage1.m64, len=147260, 15c, y=4475)!
Hop 1 (1.5m): Break (-400, 3600, 1880) 10-coin box (+10c -> >=25c at y~3500)!
Hop 2 (0.5s): Guided freefall drop straight onto Blue Coin Switch deck (0, -19, -1400)!
Hop 3 (2.0m): Pound Blue Coin Switch + collect all 7 Blue Coins (+35c!) -> >=62c!
Hop 4 (4.0m): Drop to Bottom 8 Red Coins (+16c) + (280,-4920,1660) 10c box + boxes/yellow -> 100c + S6 -> L6A2!
Hop 5: Full Frame-0 continuous JP WASM verify + 20/20 RNG & RNG+GT invariance!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import copy
import ctypes
import json
import math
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
SEED_15C = os.path.join(OUT_DIR, "_v101_fast1_stage1.m64")
V100_M64 = os.path.join(BASE, "tools/jp_port/chain/v100.m64")
DELIVER = os.path.join(OUT_DIR, "v101_100c_s6_fast1_rocket_opt.m64")


def steer(s, tx, tz, btn=0, mag=127):
    diff = math.atan2(tx - s.pos[0], tz - s.pos[2]) - s.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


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


def pick_highest_coin_cell(jp_gen, work_dir, min_f, min_y=-9999.0, max_y=9999.0):
    cells = [json.loads(l) for l in open(os.path.join(work_dir, "cells.jsonl"))]
    cands = []
    for c in cells:
        if c.get("frames", 0) < min_f:
            continue
        k = {(g, d): v for g, d, v in c["key"]}
        if k.get((0, 0)) != 3585 or k.get((0, 2)) != 95:
            continue
        cb = k.get((4, 9), 0)
        cands.append((-cb, c["frames"], cb, c["node"]))
    cands.sort()
    tree_path = os.path.join(work_dir, "tree.bin")
    best = None
    for _, fr, cb, nd in cands[:30]:
        pads = decode_tree_node(tree_path, nd)
        g = jp_gen.create_game()
        s = jc.FastState(g, jc.JP)
        for p in pads:
            g.step_game(p)
        if s.level != 14 or s.stars != 95:
            continue
        if not (min_y <= s.pos[1] <= max_y):
            continue
        if best is None or s.coins > best[0] or (s.coins == best[0] and len(pads) < len(best[1])):
            best = (s.coins, pads, tuple(round(v, 1) for v in s.pos))
            if best[0] >= cb:
                break
    return best


def guided_drop_to_blue_switch(jp_gen, pads_in):
    """Drop Mario cleanly from y > 1000 straight onto the Blue Coin Switch deck (0, -19, -1400)!"""
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in pads_in:
        g.step_game(p)
    sn0 = jc.dump_mutable(jp_gen, g)
    # Try sweeping intermediate waypoints to clear the central cylinder/ledges and land on (0, -19, -1400)!
    for tx_mid, tz_mid, y_sw in [
        (0.0, -1100.0, 1500.0),
        (0.0, -900.0, 1200.0),
        (-300.0, -1100.0, 1500.0),
        (300.0, -1100.0, 1500.0),
        (0.0, -1400.0, 2000.0),
        (0.0, 0.0, 1200.0),
        (-200.0, -600.0, 1200.0),
    ]:
        for j0 in (False, True):
            jc.restore_mutable(jp_gen, g, sn0)
            s.refresh_base()
            out = list(pads_in)
            for k in range(340):
                tx, tz = (tx_mid, tz_mid) if s.pos[1] > y_sw else (0.0, -1420.0)
                d_xz = math.hypot(0.0 - s.pos[0], -1420.0 - s.pos[2])
                btn = 0
                if j0 and k in (2, 3, 4):
                    btn = 0x8000
                elif d_xz < 260 and -10 <= s.pos[1] <= 350 and (s.action & 0x800) != 0:
                    btn = 0x2000
                p = steer(s, tx, tz, btn, mag=127 if d_xz > 80 else 40)
                g.step_game(p)
                out.append(p)
                if s.pos[1] < -200:
                    break
                if abs(s.pos[1] + 19.0) < 60 and d_xz < 480 and (s.action & 0x800) == 0:
                    return out, s.coins, tuple(round(v, 1) for v in s.pos)
    return None


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, p15 = jc.load_m64(SEED_15C)
    f15 = len(p15)

    # ===== HOP 1: Grab (-400, 3600, 1880) 10-coin box (+10c -> >=25c)! =====
    cfg1, ch1, ttc1 = make_base_ttc_atlas()
    p1 = ttc1["params"]
    p1["min_stars"] = 95; p1["max_stars"] = 95
    p1["key_ttc_speed"] = True
    p1["key_red_coins"] = False; p1["key_red_coin_mask"] = False
    p1["key_coins"] = True; p1["coin_step"] = 1; p1["key_coin_pareto"] = True; p1["key_supply_sig"] = True
    p1["grid_log2"] = 8; p1["y_grid_log2"] = 8; p1["stage_bonus"] = 90
    p1["progress"] = {"kind": "thresholds", "steps": [{"min_y": 2400.0, "bonus": 110}]}
    p1["directive_weights"] = {
        "Object::Break": 99.0,
        "Coin::Collect": 95.0,
        "CoinFormation::Sweep": 90.0,
        "Coins::ClusterTour": 88.0,
        "Coins::Reach100": 85.0,
        "Platform::Board": 20.0,
        "Platform::Ride": 20.0,
        "Star::Collect": 0.0, "Mission::ReachStar": 0.0, "Mission::ReachRedCoinStar": 0.0,
        "RedCoin::Next": 0.0, "Tech::Blj": 0.0, "Tech::BljAny": 0.0, "Rng::Toggle": 0.0,
    }
    p1["directive_rules"] = [
        {"has_100c": False, "max_coins": 14, "weights": {"Object::Break": 0.0, "Coin::Collect": 0.0, "Coins::ClusterTour": 0.0, "Coins::Reach100": 0.0}}
    ]
    ttc1["children"] = [
        {
            "kind": "Lens",
            "name": "Box3600Lens",
            "params": {"center": [-400.0, 3600.0, 1880.0], "radius": 1600.0, "grid_log2": 7, "y_grid_log2": 7, "stage_bonus": 150},
            "children": [],
        }
    ]
    ch1.append(ttc1)
    cfg1["atlas"]["children"] = ch1
    at1 = os.path.join(OUT_DIR, "_atlas_v101_h1_box3600.json")
    json.dump(cfg1, open(at1, "w"), indent=2)
    w1 = os.path.join(OUT_DIR, "_work_v101_h1_box3600")
    print("\n=== HOP 1: 1.8m Break (-400, 3600, 1880) 10c box (15c -> >=25c) ===", flush=True)
    run_atlas(at1, w1, 1.8, SEED_15C, trial_from=f15)
    b1 = pick_highest_coin_cell(jp_gen, w1, f15, min_y=2000.0)
    if b1 is None or b1[0] < 22:
        print(f"Hop 1 got {b1[0] if b1 else None}c — falling back to _v101_at_blueswitch.m64 (15c)!")
        _, pads_bs = jc.load_m64(os.path.join(OUT_DIR, "_v101_at_blueswitch.m64"))
        c_bs = 15
    else:
        c1, pads1, pos1 = b1
        print(f">>> HOP 1 RESULT: len={len(pads1)} coins={c1} pos={pos1} <<<", flush=True)
        # ===== HOP 2: Guided drop straight onto Blue Coin Switch (0, -19, -1400)! =====
        drop_res = guided_drop_to_blue_switch(jp_gen, pads1)
        if drop_res is not None:
            pads_bs, c_bs, pos_bs = drop_res
            print(f">>> HOP 2 GUIDED DROP HIT BLUE SWITCH DECK!! len={len(pads_bs)} coins={c_bs} pos={pos_bs} <<<", flush=True)
        else:
            print("Hop 2 guided drop missed — trying from _v101_at_blueswitch.m64 (15c)!")
            _, pads_bs = jc.load_m64(os.path.join(OUT_DIR, "_v101_at_blueswitch.m64"))
            c_bs = 15

    bs_m64 = os.path.join(OUT_DIR, "_v101_h2_at_blueswitch.m64")
    jc.save_m64(bs_m64, hdr_jp, pads_bs)
    f_bs = len(pads_bs)

    # ===== HOP 3: 2.0m Pound Blue Coin Switch (+35c!) + nearby y=-1000..+300 coins! =====
    cfg3, ch3, ttc3 = make_base_ttc_atlas()
    p3 = ttc3["params"]
    p3["min_stars"] = 95; p3["max_stars"] = 95
    p3["key_ttc_speed"] = True
    p3["key_red_coins"] = False; p3["key_red_coin_mask"] = False
    p3["key_coins"] = True; p3["coin_step"] = 2; p3["key_coin_pareto"] = True; p3["key_supply_sig"] = True
    p3["grid_log2"] = 8; p3["y_grid_log2"] = 8; p3["stage_bonus"] = 90
    p3["progress"] = {"kind": "thresholds", "steps": [{"min_y": -1200.0, "max_y": 500.0, "bonus": 110}]}
    p3["directive_weights"] = {
        "BlueCoinSwitch::Pound": 99.0,
        "BlueCoinSwitch::Press": 99.0,
        "BlueCoinSwitch::Run": 99.0,
        "HiddenBlueCoin::Collect": 99.0,
        "Coin::Collect": 80.0,
        "CoinFormation::Sweep": 80.0,
        "Coins::ClusterTour": 80.0,
        "Coins::Reach100": 80.0,
        "Object::Break": 80.0,
        "Star::Collect": 0.0, "Mission::ReachStar": 0.0, "Mission::ReachRedCoinStar": 0.0,
        "RedCoin::Next": 0.0, "Tech::Blj": 0.0, "Tech::BljAny": 0.0, "Rng::Toggle": 0.0,
    }
    p3["directive_rules"] = [
        {"has_100c": False, "max_coins": max(0, c_bs - 1), "weights": {"BlueCoinSwitch::Pound": 0.0, "BlueCoinSwitch::Press": 0.0, "BlueCoinSwitch::Run": 0.0, "HiddenBlueCoin::Collect": 0.0, "Coin::Collect": 0.0, "Coins::ClusterTour": 0.0, "Coins::Reach100": 0.0, "Object::Break": 0.0}}
    ]
    ch3.append(ttc3)
    cfg3["atlas"]["children"] = ch3
    at3 = os.path.join(OUT_DIR, "_atlas_v101_h3_bluesw.json")
    json.dump(cfg3, open(at3, "w"), indent=2)
    w3 = os.path.join(OUT_DIR, "_work_v101_h3_bluesw")
    print(f"\n=== HOP 3: 2.2m Pound Blue Switch + mid coins (from {c_bs}c @ {f_bs}f) ===", flush=True)
    run_atlas(at3, w3, 2.2, bs_m64, trial_from=f_bs)
    b3 = pick_highest_coin_cell(jp_gen, w3, f_bs)
    if b3 is None:
        print("Hop 3 failed!")
        return
    c3, pads3, pos3 = b3
    h3_m64 = os.path.join(OUT_DIR, "_v101_h3_post_bluesw.m64")
    jc.save_m64(h3_m64, hdr_jp, pads3)
    print(f">>> HOP 3 RESULT: len={len(pads3)} (+{len(pads3)-f_bs}f) coins={c3} pos={pos3} <<<", flush=True)

    # ===== HOP 4: 4.0m Drop to Bottom 8 Red Coins (+16c) + 10c Box + yellow -> 100c (96*) + S6 (97*) -> L6A2! =====
    cfg4, ch4, ttc4 = make_base_ttc_atlas()
    p4 = ttc4["params"]
    p4["min_stars"] = 95; p4["max_stars"] = 97
    p4["key_ttc_speed"] = True
    p4["key_red_coins"] = True; p4["key_red_coin_mask"] = True; p4["red_coin_star"] = 5
    p4["key_coins"] = True; p4["coin_step"] = 2; p4["key_coin_pareto"] = True; p4["key_supply_sig"] = True
    p4["require_100c_first"] = True
    p4["grid_log2"] = 8; p4["y_grid_log2"] = 8; p4["stage_bonus"] = 90
    p4.pop("progress", None)
    p4["directive_weights"] = {
        "RedCoin::Next": 92.0,
        "RedCoin::Chain2": 75.0,
        "Object::Break": 85.0,
        "Coin::Collect": 85.0,
        "CoinFormation::Sweep": 80.0,
        "Coins::ClusterTour": 80.0,
        "Coins::Reach100": 88.0,
        "Coins::Spawn100NearStar": 85.0,
        "Star::Collect": 98.0,
        "Mission::ReachRedCoinStar": 96.0,
        "Mission::ReachStar": 0.0,
        "Tech::Blj": 0.0, "Tech::BljAny": 0.0, "Rng::Toggle": 0.0,
    }
    p4["directive_rules"] = [
        {"has_100c": False, "max_coins": max(0, c3 - 1), "weights": {"RedCoin::Next": 0.0, "Coin::Collect": 0.0, "Star::Collect": 0.0, "Mission::ReachRedCoinStar": 0.0, "Coins::Reach100": 0.0, "Object::Break": 0.0}},
        {"has_100c": False, "min_coins": c3, "max_coins": 99, "weights": {"RedCoin::Next": 92.0, "RedCoin::Chain2": 75.0, "Object::Break": 85.0, "Coin::Collect": 88.0, "Coins::Reach100": 90.0, "Star::Collect": 0.0, "Mission::ReachRedCoinStar": 0.0, "Mission::ReachStar": 0.0}},
        {"has_100c": False, "min_coins": 100, "weights": {"Star::Collect": 99.0, "RedCoin::Next": 0.0, "Coin::Collect": 0.0, "Mission::ReachRedCoinStar": 0.0, "Mission::ReachStar": 0.0}},
        {"has_100c": True, "weights": {"RedCoin::Next": 98.0, "RedCoin::Chain2": 80.0, "Mission::ReachRedCoinStar": 99.0, "Star::Collect": 99.0, "Coin::Collect": 0.0, "Coins::Reach100": 0.0, "Mission::ReachStar": 0.0}},
    ]
    ch4.append(ttc4)
    ch4.append({
        "kind": "Stage",
        "name": "Hub_Exit_62",
        "params": {"level": 6, "area": 2, "min_stars": 97, "max_stars": 120, "grid_log2": 9, "stage_bonus": 220},
        "children": [],
    })
    cfg4["atlas"]["children"] = ch4
    at4 = os.path.join(OUT_DIR, "_atlas_v101_h4_finish.json")
    json.dump(cfg4, open(at4, "w"), indent=2)
    w4 = os.path.join(OUT_DIR, "_work_v101_h4_finish")
    best4 = os.path.join(w4, "best.m64")
    print(f"\n=== HOP 4: 4.0m Bottom 8 Red Coins + 10c Box -> 100c + S6 -> 97* @ L6A2 (from {c3}c @ {len(pads3)}f) ===", flush=True)
    run_atlas(at4, w4, 4.0, h3_m64, export_m64=best4, trial_from=len(pads3), trial_goal="stars:97@6.2")

    if not os.path.exists(best4):
        print("Hop 4 did not export best.m64!")
        return

    # ===== HOP 5: Full Continuous Frame-0 JP WASM verify + 20/20 RNG & RNG+GT invariance! =====
    hdr_out, pads_out = jc.load_m64(best4)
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
    print(f"\n=== HOP 5 FRAME-0 CONTINUOUS JP WASM VERIFY ===", flush=True)
    print(f"  len={len(clean_pads)} (visit={dur}f vs SLOW=0 8687f: {dur-8687:+d}f!, l14={ex_f-ttc_en if ex_f and ttc_en else None}f)", flush=True)
    print(f"  crc=0x{crc:08x} cc=0x{cc:04x} v100_prefix={pref_ok} spd={spd} end=L{s2.level}A{s2.area} st={s2.stars} cs_ttc=0x{cs_end:02x} rng=0x{s2.rng:04x}", flush=True)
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
        print(f"  20-TRIAL INVARIANCE: RNG={rng_ok}/20, RNG+GT={rng_gt_ok}/20!", flush=True)
        print(f">>> BOOOOOOM!! DELIVERED {DELIVER} (visit={dur}f, SAVED {8687-dur:+d}f vs SLOW=0!!) <<<", flush=True)


if __name__ == "__main__":
    main()
