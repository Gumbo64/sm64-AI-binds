#!/usr/bin/env python3
"""Finish tight 4-box FAST=1 V101 seed -> 97* @ L6A2, then run guided --mode speedup
using US 7310M (tasvideos-7310M-120star.m64, guide-from 120349, guide-to 121776),
verify continuously from Frame 0 on baserom.jp.z64, and run #211 20-trial invariance!
Keeps v101_100c_s6_fast1_rocket_opt.m64 (6,125f) intact; writes v101_100c_s6_fast1_4box_opt.m64!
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
V100_M64 = os.path.join(BASE, "tools/jp_port/chain/v100.m64")
GUIDE_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
GUIDE_ROM = "/workspaces/sm64-combined/sm64-binds/baserom.us.z64"
RAW_OUT = os.path.join(OUT_DIR, "_v101_4box_tight_raw.m64")
FINAL_OUT = os.path.join(OUT_DIR, "v101_100c_s6_fast1_4box_opt.m64")


def make_finish_atlas(min_c=95):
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
        {"kind": "Lens", "name": "S6StarLens", "params": {"center": [1815.0, -3200.0, 800.0], "radius": 1400.0, "grid_log2": 7, "y_grid_log2": 7, "stage_bonus": 180}, "children": []},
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


def make_full_speedup_atlas():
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
        "Object::Break": 94.0,
        "Coin::Collect": 92.0,
        "Coins::ClusterTour": 90.0,
        "Coins::Reach100": 95.0,
        "Coins::Spawn100NearStar": 94.0,
        "BlueCoinSwitch::Press": 94.0,
        "BlueCoinSwitch::Pound": 94.0,
        "BlueCoinSwitch::Run": 94.0,
        "HiddenBlueCoin::Collect": 94.0,
        "RedCoin::Next": 96.0,
        "RedCoin::Chain2": 84.0,
        "Enemy::Kill": 88.0,
        "Star::Collect": 99.0,
        "Mission::ReachRedCoinStar": 99.0,
        "Mission::ReachStar": 0.0,
        "Tech::Blj": 0.0, "Tech::BljAny": 0.0, "Rng::Toggle": 0.0,
    }
    p["directive_rules"] = [
        {"has_100c": False, "max_coins": 99, "weights": {
            "Star::Collect": 0.0, "Mission::ReachStar": 0.0, "Mission::ReachRedCoinStar": 0.0,
            "Object::Break": 94.0, "Coin::Collect": 92.0, "Coins::Reach100": 95.0,
            "BlueCoinSwitch::Press": 94.0, "BlueCoinSwitch::Pound": 94.0, "BlueCoinSwitch::Run": 94.0,
            "HiddenBlueCoin::Collect": 94.0, "RedCoin::Next": 96.0, "RedCoin::Chain2": 84.0, "Enemy::Kill": 88.0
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
        {"kind": "Lens", "name": "S6Lens", "params": {"center": [1815.0, -3200.0, 800.0], "radius": 1400.0, "grid_log2": 7, "y_grid_log2": 7, "stage_bonus": 160}, "children": []},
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


def verify_frame0(m64_path):
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, pads = jc.load_m64(m64_path)
    _, v100_pads = jc.load_m64(V100_M64)
    crc = struct.unpack("<I", hdr[0xE4:0xE8])[0]
    cc = struct.unpack("<H", hdr[0xE8:0xEA])[0]
    pref_ok = (len(pads) >= len(v100_pads) and pads[:len(v100_pads)] == v100_pads)
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    cs_addr = jc.JP["gSaveBuffer"] + 0x0C + 13
    ttc_en = None; s96_f = None; s97_f = None; ex_f = None; max_vy = -999.0; peak_y = -9999.0
    for i, p in enumerate(pads):
        g.step_game(p)
        if i >= 145950:
            if ttc_en is None and s.level == 14 and s.area == 1: ttc_en = i + 1
            if s.level == 14:
                if s.vel[1] > max_vy: max_vy = s.vel[1]
                if s.pos[1] > peak_y: peak_y = s.pos[1]
            if s96_f is None and s.stars >= 96: s96_f = i + 1
            if s97_f is None and s.stars >= 97: s97_f = i + 1
            if s97_f is not None and ex_f is None and s.level == 6 and s.area == 2 and not s.in_save_menu():
                ex_f = i + 1
                break
    if ex_f is not None:
        clean_pads = list(pads[:ex_f])
        for _ in range(5):
            g.step_game(GamePad(0, 0, 0))
            clean_pads.append(GamePad(0, 0, 0))
    else:
        clean_pads = list(pads)
    cs_end = ctypes.c_uint8.from_address(s.base + cs_addr).value
    spd = ctypes.c_int16.from_address(s.base + jc.JP["gTTCSpeedSetting"]).value
    ok = (crc == 0x4EAA3D0E and cc == 0x004A and pref_ok and s.stars == 97 and s.level == 6 and s.area == 2 and cs_end == 0x64 and ex_f is not None)
    info = {
        "ok": ok, "len": len(clean_pads), "visit": len(clean_pads) - 145950, "ex_visit": (ex_f - 145950) if ex_f else None,
        "l14": (ex_f - ttc_en) if (ex_f and ttc_en) else None, "ttc_en": ttc_en, "s96_f": s96_f, "s97_f": s97_f, "ex_f": ex_f,
        "spd": spd, "max_vy": round(max_vy, 2), "peak_y": round(peak_y, 1),
        "end": f"L{s.level}A{s.area}", "stars": s.stars, "cs_ttc": f"0x{cs_end:02x}",
        "act": f"0x{s.action:x}", "pos": [round(v, 1) for v in s.pos], "rng": f"0x{s.rng:04x}",
        "crc": f"0x{crc:08x}", "cc": f"0x{cc:04x}", "v100_prefix": pref_ok,
    }
    return ok, hdr, clean_pads, info


def run_invariance(final_pads, rocket_end_f=146808):
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in final_pads[:146284]:
        g.step_game(p)
    snap_f1 = jc.dump_mutable(jp_gen, g)
    cs_addr = jc.JP["gSaveBuffer"] + 0x0C + 13
    rng_addr = jc.JP["gRandomSeed16"]
    gt_addr = jc.JP["gGlobalTimer"]
    gt_ok = 0; rng_ok = 0; rng_gt_ok = 0; rocket_ok = 0
    seeds = [0x0001 + i * 3137 for i in range(20)]
    for si, sd in enumerate(seeds):
        # 1) GT-only
        jc.restore_mutable(jp_gen, g, snap_f1); s.refresh_base()
        cur_gt = ctypes.c_uint32.from_address(s.base + gt_addr).value
        ctypes.c_uint32.from_address(s.base + gt_addr).value = cur_gt + 17 * (si + 1)
        for p in final_pads[146284:]: g.step_game(p)
        cs_v = ctypes.c_uint8.from_address(s.base + cs_addr).value
        gt_ok += int(s.stars == 97 and s.level == 6 and s.area == 2 and cs_v == 0x64)

        # 2) RNG-only
        jc.restore_mutable(jp_gen, g, snap_f1); s.refresh_base()
        ctypes.c_uint16.from_address(s.base + rng_addr).value = sd & 0xFFFF
        for p in final_pads[146284:rocket_end_f]: g.step_game(p)
        rocket_ok += int(s.level == 14 and s.pos[1] >= 5950.0)
        for p in final_pads[rocket_end_f:]: g.step_game(p)
        cs_v = ctypes.c_uint8.from_address(s.base + cs_addr).value
        rng_ok += int(s.stars == 97 and s.level == 6 and s.area == 2 and cs_v == 0x64)

        # 3) RNG+GT
        jc.restore_mutable(jp_gen, g, snap_f1); s.refresh_base()
        ctypes.c_uint16.from_address(s.base + rng_addr).value = sd & 0xFFFF
        cur_gt = ctypes.c_uint32.from_address(s.base + gt_addr).value
        ctypes.c_uint32.from_address(s.base + gt_addr).value = cur_gt + 17 * (si + 1)
        for p in final_pads[146284:]: g.step_game(p)
        cs_v = ctypes.c_uint8.from_address(s.base + cs_addr).value
        rng_gt_ok += int(s.stars == 97 and s.level == 6 and s.area == 2 and cs_v == 0x64)

    return {
        "rocket_climb_to_box6316_rng": f"{rocket_ok}/20",
        "full_v101_gt_only": f"{gt_ok}/20",
        "full_v101_rng_only": f"{rng_ok}/20",
        "full_v101_rng_and_gt": f"{rng_gt_ok}/20",
    }


def main():
    seed_m64 = sys.argv[1] if len(sys.argv) > 1 else os.path.join(OUT_DIR, "_v101_tight_98c_pre_rc8.m64")
    speedup_mins = sys.argv[2] if len(sys.argv) > 2 else "4.50"
    trial_from_speedup = int(sys.argv[3]) if len(sys.argv) > 3 else 146808
    skip_finish = ("--skip-finish" in sys.argv)

    if not skip_finish:
        hdr_jp, pseed = jc.load_m64(seed_m64)
        fseed = len(pseed)
        jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
        g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
        for p in pseed: g.step_game(p)
        c_seed = s.coins
        print(f"=== STEP 1: FINISH {os.path.basename(seed_m64)} (len={fseed}, visit={fseed-145950}f, c={c_seed}, st={s.stars}) -> 97* @ L6A2 ===", flush=True)
        at_fin = os.path.join(OUT_DIR, "_atlas_v101_4box_tight_fin.json")
        json.dump(make_finish_atlas(min_c=max(90, c_seed - 2)), open(at_fin, "w"), indent=2)
        wdir = os.path.join(OUT_DIR, "_work_v101_4box_tight_fin")
        best_fin = os.path.join(wdir, "best.m64")
        shutil.rmtree(wdir, ignore_errors=True); os.makedirs(wdir, exist_ok=True)
        cmd = [
            "nice", "-n", "10", ATLAS_SEARCH,
            at_fin, "2.50", "1",
            "--mode", "explore",
            "--seed", seed_m64,
            "--out", wdir,
            "--export-m64", best_fin,
        ]
        env = dict(os.environ)
        env["RAYON_NUM_THREADS"] = "1"
        env["OSS_MAX_SAVE_MB"] = "384"
        env["OSS_SAVE_BUDGET_MB"] = "384"
        env["OSS_ROM"] = jc.JP_ROM
        env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
        env["OSS_TRIAL_FROM"] = str(fseed)
        env["OSS_TRIAL_GOAL"] = "stars:97@6.2"
        t0 = time.time()
        r = subprocess.run(cmd, cwd=BASE, env=env, capture_output=True, text=True, timeout=260)
        print(f"  explore rc={r.returncode} dt={time.time()-t0:.1f}s", flush=True)
        for ln in r.stdout.splitlines()[-8:]:
            print("   ", ln, flush=True)
        assert os.path.exists(best_fin), "No best.m64 from explore!"
        ok_r, hdr_r, pads_r, info_r = verify_frame0(best_fin)
        print(f"  RAW 4-BOX VERIFIED: ok={ok_r} len={info_r['len']} visit={info_r['visit']}f ex_visit={info_r['ex_visit']}f l14={info_r['l14']}f", flush=True)
        assert ok_r, f"Raw 4-box verify failed: {info_r}"
        jc.save_m64(RAW_OUT, hdr_r, pads_r)
        cur_best_m64 = RAW_OUT
        cur_best_info = info_r
        cur_best_pads = pads_r
        cur_best_hdr = hdr_r
    else:
        ok_r, cur_best_hdr, cur_best_pads, cur_best_info = verify_frame0(seed_m64)
        assert ok_r, f"Seed verify failed: {cur_best_info}"
        cur_best_m64 = seed_m64
        print(f"=== LOADED VERIFIED SEED: len={cur_best_info['len']} visit={cur_best_info['visit']}f ===", flush=True)

    # STEP 2: Guided --mode speedup using US 7310M!
    print(f"\n=== STEP 2: {speedup_mins}m GUIDED --mode speedup (OSS_TRIAL_FROM={trial_from_speedup}, guide=7310M 120349..121776) ===", flush=True)
    at_sp = os.path.join(OUT_DIR, "_atlas_v101_4box_speedup.json")
    json.dump(make_full_speedup_atlas(), open(at_sp, "w"), indent=2)
    wdir2 = os.path.join(OUT_DIR, "_work_v101_4box_speedup")
    best_sp = os.path.join(wdir2, "best.m64")
    shutil.rmtree(wdir2, ignore_errors=True); os.makedirs(wdir2, exist_ok=True)
    cmd2 = [
        "nice", "-n", "10", ATLAS_SEARCH,
        at_sp, speedup_mins, "1",
        "--mode", "speedup",
        "--load-m64", cur_best_m64,
        "--guide-m64", GUIDE_M64,
        "--guide-rom", GUIDE_ROM,
        "--guide-from", "120349",
        "--guide-to", "121776",
        "--out", wdir2,
        "--export-m64", best_sp,
    ]
    env2 = dict(os.environ)
    env2["RAYON_NUM_THREADS"] = "1"
    env2["OSS_MAX_SAVE_MB"] = "384"
    env2["OSS_SAVE_BUDGET_MB"] = "384"
    env2["OSS_ROM"] = jc.JP_ROM
    env2["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env2["OSS_TRIAL_FROM"] = str(trial_from_speedup)
    env2["OSS_TRIAL_GOAL"] = "stars:97@6.2"
    t1 = time.time()
    r2 = subprocess.run(cmd2, cwd=BASE, env=env2, capture_output=True, text=True, timeout=600)
    print(f"  speedup rc={r2.returncode} dt={time.time()-t1:.1f}s", flush=True)
    for ln in r2.stdout.splitlines()[-10:]:
        print("   ", ln, flush=True)

    if os.path.exists(best_sp):
        ok_s, hdr_s, pads_s, info_s = verify_frame0(best_sp)
        print(f"  SPEEDUP VERIFIED: ok={ok_s} len={info_s['len']} visit={info_s['visit']}f (delta={info_s['len']-cur_best_info['len']:+d}f)", flush=True)
        if ok_s and info_s["len"] < cur_best_info["len"]:
            cur_best_info = info_s
            cur_best_pads = pads_s
            cur_best_hdr = hdr_s

    jc.save_m64(FINAL_OUT, cur_best_hdr, cur_best_pads)
    cur_best_info["invariance_20"] = run_invariance(cur_best_pads, rocket_end_f=trial_from_speedup)
    print(f"\n>>> FINAL SAVED: {FINAL_OUT} <<<", flush=True)
    print(json.dumps(cur_best_info, indent=2), flush=True)
    json.dump(cur_best_info, open(os.path.join(OUT_DIR, "_v101_4box_verify.json"), "w"), indent=2)


if __name__ == "__main__":
    main()
