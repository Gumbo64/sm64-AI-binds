#!/usr/bin/env python3
"""Solve Milestone-1 Closer V027 BBH:100c+S2 (30* -> 32* @ L26A1, cs_bbh=0x6f) directly from
runs/pass2_compile/fast_30star_v026.m64 (37,188f) via our 100% legit 53/68c rel=1405 seed
(_seed_rel1405_c53_ef215_r4528.m64, len=39,295)!
Step 1 (0.5s): 30f walk_south (+2c = 55c) -> 1F East Boo (+5c = 60c) -> save _v027_60c.m64!
Step 2 (2m, 1T nice-10): atlas_search from 60c -> >=75c (fresh MGR, mgr_act==0)!
Step 3 (0.5s): Steer fastest >=75c cell into MGR room (East Shaft + East MGR Door OR Shed Shaft + West MGR Door)!
Step 4 (0.5s verbatim 7310M MGR OR 2.5m atlas_search MGR): 100c + Big Boo S2 -> 32* @ L26A1!
Step 5: Full continuous Frame-0 JP WASM verification!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/v027_m1")
SEED_53C = os.path.join(OUT_DIR, "_seed_rel1405_c53_ef215_r4528.m64")
FAST30_M64 = os.path.join(BASE, "runs/pass2_compile/fast_30star_v026.m64")
ATLAS_SEARCH = os.path.join(BASE, "target/release/atlas_search")


def steer_pad(sj, tx, tz, btn=0, mag=80):
    mx, _, mz = sj.pos
    dx, dz = tx - mx, tz - mz
    target_yaw = math.atan2(dx, dz)
    cam_rad = sj.lakitu_yaw * (math.pi / 32768.0)
    diff = target_yaw - cam_rad
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))


def run_wps(g, sj, out, wps, max_f=700):
    wp_i = 0
    for step in range(max_f):
        if wp_i >= len(wps):
            break
        tx, tz, tol, desc, jump_mode = wps[wp_i]
        d = math.hypot(tx - sj.pos[0], tz - sj.pos[2])
        if d < tol:
            wp_i += 1
            if wp_i >= len(wps):
                break
            tx, tz, tol, desc, jump_mode = wps[wp_i]
        btn = 0
        if jump_mode == "jump" and sj.action == 0x04000440 and (step % 18 == 0):
            btn = 0x8000
        p = steer_pad(sj, tx, tz, btn)
        g.step_game(p)
        out.append(p)
    return wp_i == len(wps)


def try_steer_into_mgr(jp_gen, pads_in):
    """Try BOTH fast East Shaft -> East MGR Door AND Shed Shaft -> West MGR Door!"""
    g = jp_gen.create_game()
    for p in pads_in:
        g.step_game(p)
    sj = C.FastState(g, C.JP)
    sn0 = C.dump_mutable(jp_gen, g)
    best = None

    # Route 0: Fast 1F East Room Shaft -> East MGR Door (1587, -2457, 205) -> inside MGR!
    if sj.pos[0] > 1800 and sj.pos[1] > -100:
        C.restore_mutable(jp_gen, g, sn0)
        sj.refresh_base()
        out = list(pads_in)
        # First get to 1F East Room (2750, 2150) if needed
        ok_east = True
        for k in range(260):
            if sj.pos[1] > -100:
                if sj.pos[2] < 1600:
                    p = steer_pad(sj, 2800.0, 2150.0, 0)
                else:
                    btn = 0x8000 if (sj.action == 0x04000440 and sj.pos[2] < 2100) else 0
                    p = steer_pad(sj, 2750.0, 1800.0, btn)
            elif sj.pos[1] > -2200:
                p = steer_pad(sj, 1750.0, 350.0, 0)
            else:
                p = steer_pad(sj, 1587.0, 205.0, 0)
            g.step_game(p)
            out.append(p)
            if sj.action in (0x00001320, 0x00001321) and sj.pos[1] < -2000:
                break
        if sj.action in (0x00001320, 0x00001321) and sj.pos[1] < -2000:
            while sj.action in (0x00001320, 0x00001321):
                g.step_game(GamePad())
                out.append(GamePad())
            if sj.pos[1] < -2000 and sj.coins >= 75 and sj.stars == 30:
                best = ("east_mgr", out, sj.coins, tuple(round(v, 1) for v in sj.pos))

    # Routes 1-3: Mansion -> Shed Shaft -> West MGR Door -> inside MGR!
    routes = [
        ("north_shed", [
            (-1561.0, -1586.0, 110.0, "NorthDoor", "run"),
            (-2800.0, -2100.0, 300.0, "NW_Yard", "run"),
            (-3100.0, 1000.0, 400.0, "West_Yard", "run"),
            (-2200.0, 4500.0, 300.0, "Shed_Approach", "run"),
            (-2250.0, 5200.0, 220.0, "Shed_OpenSide", "run"),
            (-3150.0, 4950.0, 180.0, "Shed_ShaftDrop", "run"),
        ]),
        ("front_shed", [
            (1000.0, 2150.0, 260.0, "Hall_Front", "run"),
            (1000.0, 2450.0, 140.0, "FrontDoor", "run"),
            (1000.0, 3400.0, 300.0, "FrontYard", "run"),
            (-1200.0, 4400.0, 350.0, "SW_Yard", "run"),
            (-2250.0, 5200.0, 220.0, "Shed_OpenSide", "run"),
            (-3150.0, 4950.0, 180.0, "Shed_ShaftDrop", "run"),
        ]),
        ("direct_shed", [
            (-2250.0, 5200.0, 220.0, "Shed_OpenSide", "run"),
            (-3150.0, 4950.0, 180.0, "Shed_ShaftDrop", "run"),
        ]),
    ]
    wps_base = [
        (-30.0, 4800.0, 200.0, "Base_Door1_App", "run"),
        (0.0, 4659.0, 110.0, "Base_Door1", "run"),
        (0.0, 2099.0, 110.0, "Base_Door2", "run"),
        (-520.0, 1623.0, 180.0, "Corridor_South", "run"),
        (-1600.0, 1586.0, 220.0, "Jump_Slope_1586", "jump"),
        (-2050.0, 1100.0, 220.0, "Corridor_SW_Turn", "run"),
        (-2150.0, 220.0, 180.0, "WestDoor_App", "run"),
        (-1996.0, 205.0, 110.0, "WestMGRDoor", "run"),
        (-1450.0, 280.0, 220.0, "INSIDE_MGR_ROOM", "run"),
    ]
    for rname, wps1 in routes:
        C.restore_mutable(jp_gen, g, sn0)
        sj.refresh_base()
        out = list(pads_in)
        if not run_wps(g, sj, out, wps1, max_f=650):
            continue
        fell = False
        for _ in range(220):
            p = steer_pad(sj, -3150.0, 4950.0, 0) if sj.pos[1] > -500 else steer_pad(sj, -1500.0, 4800.0, 0)
            g.step_game(p)
            out.append(p)
            if sj.pos[1] < -2400:
                fell = True
                break
        if not fell:
            continue
        if not run_wps(g, sj, out, wps_base, max_f=650):
            continue
        if sj.pos[1] < -2000 and sj.coins >= 75 and sj.stars == 30:
            if best is None or len(out) < len(best[1]):
                best = (rname, out, sj.coins, tuple(round(v, 1) for v in sj.pos))
    return best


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


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, _ = C.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, fast30_pads = C.load_m64(FAST30_M64)
    _, pads_53 = C.load_m64(SEED_53C)
    _, us_all = C.load_m64(C.US_M64)

    # ===== STEP 1: Use verified _seed_v027_67c.m64 (len=40,482, 67c, 1F floor, mgr=0!) =====
    seed_60_path = os.path.join(OUT_DIR, "_seed_v027_67c.m64")
    _, pads_60 = C.load_m64(seed_60_path)
    g = jp_gen.create_game()
    for p in pads_60:
        g.step_game(p)
    sj = C.FastState(g, C.JP)
    start_f = len(pads_60)
    print(f"Loaded _seed_v027_67c.m64: f={start_f} pos={tuple(round(v,1) for v in sj.pos)} c={sj.coins} st={sj.stars}", flush=True)

    # ===== STEP 2: 3.0m 1T nice-10 explore 60c -> >=75c (fresh MGR!) =====
    atlas_a_path = os.path.join(OUT_DIR, "_atlas_60c_to_78c.json")
    atlas_a = {
        "name": "V027M1_60c_to_78c",
        "version": "jp",
        "config": {
            "tech": "all,-moatwarp",
            "tech_explore": "all,-movement,hyperwalk,blj,safeland,-moatwarp,-fastexit",
            "exclude_directives": [
                "Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait",
                "Star::Collect", "Mission::ReachStar", "Mission::ReachRedCoinStar",
                "BigBoo::Hit", "BlueCoinSwitch::Press", "BlueCoinSwitch::Run",
                "BlueCoinSwitch::Chain", "HiddenBlueCoin::Collect",
                "MerryGoRound::Enter", "Npc::Talk"
            ],
            "directive_weights": {
                "Boo::HitFromBehind": 98.0,
                "Boo::*": 95.0,
                "MrI::Circle": 85.0,
                "RedCoin::Next": 80.0,
                "RedCoin::Chain2": 65.0,
                "Coins::ClusterTour": 80.0,
                "Coin::Collect": 70.0,
                "Coins::Milestone": 55.0,
                "Coins::Reach100": 60.0,
                "TwoStar::CoinRun": 55.0,
                "Enemy::Defeat": 45.0,
                "Door::Enter": 20.0
            }
        },
        "atlas": {
            "kind": "Root",
            "name": "V027M1_60Root",
            "params": {
                "grid_log2": 10,
                "key_red_coins": False,
                "key_holding": False,
                "key_ddd_sub": True,
                "key_save_mask": 520094478,
                "key_course_stars": True
            },
            "children": [
                {"kind": "Busy", "name": "Busy", "params": {}},
                {"kind": "DialogOption", "name": "Dialog", "params": {}},
                {"kind": "SaveMenuOption", "name": "SaveMenu", "params": {}},
                {"kind": "ActSelectOption", "name": "ActSelect", "params": {}},
                {
                    "kind": "Stage",
                    "name": "Course_BBH",
                    "params": {
                        "level": 4,
                        "min_stars": 30,
                        "max_stars": 30,
                        "grid_log2": 8,
                        "y_grid_log2": 8,
                        "key_coins": True,
                        "coin_step": 1,
                        "key_coin_pareto": True,
                        "key_red_coins": True,
                        "stage_bonus": 100,
                        "directive_rules": [
                            {
                                "has_100c": False,
                                "max_coins": 66,
                                "weights": {
                                    "Boo::HitFromBehind": 0.0,
                                    "Boo::*": 0.0,
                                    "MrI::Circle": 0.0,
                                    "RedCoin::Next": 0.0,
                                    "RedCoin::Chain2": 0.0,
                                    "Coins::ClusterTour": 0.0,
                                    "Coin::Collect": 0.0,
                                    "Coins::Milestone": 0.0,
                                    "Coins::Reach100": 0.0,
                                    "TwoStar::CoinRun": 0.0,
                                    "Enemy::Defeat": 0.0,
                                    "Door::Enter": 0.0
                                }
                            },
                            {
                                "has_100c": False,
                                "min_coins": 67,
                                "max_coins": 85,
                                "weights": {
                                    "Boo::HitFromBehind": 98.0,
                                    "Boo::*": 95.0,
                                    "MrI::Circle": 90.0,
                                    "RedCoin::Next": 92.0,
                                    "RedCoin::Chain2": 75.0,
                                    "Coins::ClusterTour": 85.0,
                                    "Coin::Collect": 80.0,
                                    "Coins::Milestone": 65.0,
                                    "Coins::Reach100": 70.0,
                                    "Door::Enter": 25.0
                                }
                            }
                        ]
                    },
                    "children": [
                        {"kind": "ObjectCount", "name": "BBHBoos", "params": {"bhv": ["bhvBoo"], "max_count": 10}},
                        {"kind": "MrICircle", "name": "BBHMrI", "params": {}}
                    ]
                }
            ]
        }
    }
    json.dump(atlas_a, open(atlas_a_path, "w"), indent=2)

    run_a = os.path.join(OUT_DIR, "_work_67c_to_75c")
    shutil.rmtree(run_a, ignore_errors=True)
    os.makedirs(run_a, exist_ok=True)
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "384"
    env["OSS_MAX_SAVE_MB"] = "384"
    env["OSS_ROM"] = C.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_TRIAL_FROM"] = str(start_f)

    print(f"=== STEP 2: 2.5m 1T nice-10 explore from {start_f}f ({sj.coins}c) -> >=75c (fresh MGR) ===", flush=True)
    r_a = subprocess.run(
        ["nice", "-n", "10", ATLAS_SEARCH, atlas_a_path, "2.50", "1", "--seed", seed_60_path, "--out", run_a],
        cwd=BASE, env=env, capture_output=True, text=True, timeout=260
    )
    print(f"Step 2 done in {time.time()-t0:.1f}s rc={r_a.returncode}", flush=True)

    cells = [json.loads(l) for l in open(os.path.join(run_a, "cells.jsonl"))]
    cands_75 = []
    max_cb = 0
    for c in cells:
        k = {(g_, d_): v for g_, d_, v in c["key"]}
        if k.get((0, 0)) == 1025 and k.get((0, 2)) == 30 and c["frames"] >= start_f:
            cb = k.get((5, 9), 0)
            if cb > max_cb:
                max_cb = cb
            if cb >= 75:
                cands_75.append((c["frames"], -cb, cb, c["node"]))
    cands_75.sort()
    print(f"Step 2 max_cb={max_cb}, found {len(cands_75)} cells >=75c! Top 10: {[(f, cb) for f, _, cb, _ in cands_75[:10]]}", flush=True)
    if not cands_75:
        return

    # ===== STEP 3: Steer fastest fresh-MGR >=75c cell into MGR room! =====
    tree_a = os.path.join(run_a, "tree.bin")
    in_mgr_m64 = os.path.join(OUT_DIR, "_v027_m1_in_mgr.m64")
    best_mgr = None
    tested_nodes = 0
    for fr, _, cb, nd in cands_75:
        if tested_nodes >= 25:
            break
        pads_cand = decode_tree_node(tree_a, nd)
        g_t = jp_gen.create_game()
        for p in pads_cand:
            g_t.step_game(p)
        s_t = C.FastState(g_t, C.JP)
        mgr = [o for o in C.scan_jp_objects(s_t) if o["bhv"] == 8352416]
        m_act = mgr[0]["action"] if mgr else -1
        if s_t.coins < 75 or m_act != 0:
            continue
        tested_nodes += 1
        res_b = try_steer_into_mgr(jp_gen, pads_cand)
        if res_b is not None:
            rname, out_b, c_b, pos_b = res_b
            print(f"  Step 3 HIT ({rname}) from node={nd} ({len(pads_cand)}f, {s_t.coins}c) -> MGR at {len(out_b)}f ({c_b}c, pos={pos_b})!", flush=True)
            if best_mgr is None or len(out_b) < len(best_mgr[1]):
                best_mgr = (rname, out_b, c_b, pos_b)
            if rname == "east_mgr" or tested_nodes >= 6:
                break

    if best_mgr is None:
        print("Step 3 failed to steer any >=75c cell into MGR!")
        return

    C.save_m64(in_mgr_m64, hdr_jp, best_mgr[1])
    print(f"=== STEP 3 SAVED {in_mgr_m64} (len={len(best_mgr[1])}, c={best_mgr[2]}, route={best_mgr[0]}) ===", flush=True)

    # ===== STEP 4A: If east_mgr, try instant verbatim 7310M MGR Lockstep first (0.5s)! =====
    best_final_pads = None
    if best_mgr[0] == "east_mgr":
        gu3 = us_gen.create_game()
        for i in range(36739):
            gu3.step_game(us_all[i])
        us_c3 = C.dump_mutable(us_gen, gu3)
        gj3 = jp_gen.create_game()
        for p in best_mgr[1]:
            gj3.step_game(p)
        jp_c3 = C.dump_mutable(jp_gen, gj3)
        g_t_jp = jp_gen.create_game()
        g_t_us = us_gen.create_game()
        for w in range(25):
            C.restore_mutable(jp_gen, g_t_jp, jp_c3)
            C.restore_mutable(us_gen, g_t_us, us_c3)
            out_w = list(best_mgr[1])
            for _ in range(w):
                g_t_jp.step_game(GamePad())
                out_w.append(GamePad())
            s2 = C.LockstepSession(g_t_us, 36739, g_t_jp, us_all, jp_pads_out=out_w, prev_jp_btn=out_w[-1].button, jp_gen=jp_gen)
            while s2.u_idx < 37559 and len(s2.jp_pads) < len(best_mgr[1]) + 1400:
                s2.step_once()
            if s2.sj.stars == 32 and s2.sj.level == 26 and s2.sj.area == 1 and s2.sj.course_stars[4] == 0x6F:
                print(f"*** STEP 4A INSTANT VERBATIM 7310M MGR PASS at w={w}f! len={len(s2.jp_pads)}!! ***", flush=True)
                best_final_pads = list(s2.jp_pads)
                break

    # ===== STEP 4B: Otherwise run 2.5m 1T nice-10 MGR -> 32* @ L26A1! =====
    if best_final_pads is None:
        atlas_c_path = os.path.join(OUT_DIR, "_atlas_c_mgr_to_32.json")
        d_c = json.load(open(os.path.join(BASE, "tools/old_star_opt/scout-3/atlas_v027_mgr_active_to_32.json")))
        for ch in d_c["atlas"]["children"]:
            if ch.get("name") == "Course_BBH":
                ch["params"]["progress"] = {"kind": "thresholds", "steps": [{"max_y": -2000.0, "bonus": 110}]}
        json.dump(d_c, open(atlas_c_path, "w"), indent=2)
        run_c = os.path.join(OUT_DIR, "_work_stage_c_from53")
        shutil.rmtree(run_c, ignore_errors=True)
        os.makedirs(run_c, exist_ok=True)
        best_c_m64 = os.path.join(run_c, "best.m64")
        env_c = dict(env)
        env_c["OSS_TRIAL_GOAL"] = "stars:32@26.1"
        env_c["OSS_TRIAL_FROM"] = str(len(best_mgr[1]))
        print(f"=== STEP 4B: 2.5m 1T nice-10 MGR -> 32* @ L26A1 from {len(best_mgr[1])}f ===", flush=True)
        r_c = subprocess.run(
            ["nice", "-n", "10", ATLAS_SEARCH, atlas_c_path, "2.50", "1",
             "--seed", in_mgr_m64, "--out", run_c, "--export-m64", best_c_m64],
            cwd=BASE, env=env_c, capture_output=True, text=True, timeout=240
        )
        print(f"Step 4B done in {time.time()-t0:.1f}s rc={r_c.returncode} exists={os.path.exists(best_c_m64)}", flush=True)
        for ln in r_c.stdout.splitlines()[-10:]:
            print("  ", ln, flush=True)
        if os.path.exists(best_c_m64):
            _, best_final_pads = C.load_m64(best_c_m64)

    if best_final_pads is None:
        print("Step 4 failed!")
        return

    # ===== STEP 5: Full Continuous Frame-0 JP WASM verification! =====
    out_final = os.path.join(OUT_DIR, "v027_fast30_32star.m64")
    C.save_m64(out_final, hdr_jp, best_final_pads)
    hdr_out, pads_out = C.load_m64(out_final)
    crc = struct.unpack("<I", hdr_out[0xE4:0xE8])[0]
    cc = struct.unpack("<H", hdr_out[0xE8:0xEA])[0]
    pref_ok = (pads_out[:len(fast30_pads)] == fast30_pads)
    g2 = jp_gen.create_game()
    s2 = C.FastState(g2, C.JP)
    for p in pads_out:
        g2.step_game(p)
    cs_bbh = s2.course_stars[4]
    dur = len(pads_out) - len(fast30_pads)
    print(f"\n=== STEP 5 FRAME-0 CONTINUOUS JP VERIFY ===", flush=True)
    print(f"  len={len(pads_out)} (V027_dur={dur}f vs US 2874f: {dur-2874:+d}f, vs chain 7187f: {dur-7187:+d}f)", flush=True)
    print(f"  crc=0x{crc:08x} cc=0x{cc:04x} fast30_prefix={pref_ok} end=L{s2.level}A{s2.area} stars={s2.stars} cs_bbh=0x{cs_bbh:02x} rng=0x{s2.rng:04x}", flush=True)
    ok = (crc == 0x4EAA3D0E and cc == 0x004A and pref_ok and s2.stars == 32 and s2.level == 26 and s2.area == 1 and cs_bbh == 0x6F)
    print(f">>> FINAL V027 M1 VERIFY: ok={ok} ({out_final}) <<<", flush=True)


if __name__ == "__main__":
    main()
