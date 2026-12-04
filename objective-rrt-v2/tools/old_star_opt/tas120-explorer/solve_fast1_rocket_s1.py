#!/usr/bin/env python3
"""Solve & Frame-0 + 5/5 RNG-free verify runs/TTC_rng_free_rocket_JP.m64 (V103 TTC:S1)
from our 100% legit, 100% RNG-free FAST=1 pendulum rocket launch (_fast1_rocket_launch.m64).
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
from sm64_binds import SM64GameGenerator

ATLAS_SRC = os.path.join(BASE, "oss2/atlases/star120_jp.json")
ATLAS_SEARCH = os.path.join(BASE, "target/release/atlas_search")
OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket")
LAUNCH_M64 = os.path.join(OUT_DIR, "_fast1_rocket_launch.m64")
V100_M64 = os.path.join(BASE, "tools/jp_port/chain/v100.m64")
DELIVER_TOP = os.path.join(BASE, "runs/TTC_rng_free_rocket_JP.m64")
DELIVER_LOCAL = os.path.join(OUT_DIR, "TTC_rng_free_rocket_JP.m64")
LAUNCH_LOCK_F = 146499  # Locks exact f=146498 ACT_IDLE fv=+377.51 AND f=146499 ACT_JUMP vy=+132.38 u/f!


def make_s1_atlas(path):
    cfg = json.load(open(ATLAS_SRC))
    root = cfg["atlas"]
    new_children = []
    ttc_node = None
    for ch in root["children"]:
        if ch["name"] in ("Busy", "Dialog", "SaveMenu"):
            new_children.append(copy.deepcopy(ch))
        elif ch["name"] == "Course_TTC":
            ttc_node = copy.deepcopy(ch)
    assert ttc_node is not None
    p = ttc_node["params"]
    p["min_stars"] = 95
    p["max_stars"] = 96
    p["key_ttc_speed"] = True
    p["key_red_coins"] = False
    p["key_red_coin_mask"] = False
    p["key_coins"] = False
    p["key_coin_pareto"] = False
    p["key_supply_sig"] = False
    p["grid_log2"] = 8
    p["y_grid_log2"] = 8
    p["stage_bonus"] = 80
    p["directive_weights"] = {
        "Mission::ReachStar": 65.0,
        "Star::Collect": 75.0,
        "Platform::Board": 22.0,
        "Platform::Ride": 22.0,
        "Pole::Climb": 18.0,
        "WallKick::Climb": 28.0,
        "TripleJumpWallKick::Climb": 20.0,
        "Tech::Blj": 0.0,
        "Tech::BljAny": 0.0,
        "RedCoin::Next": 0.0,
        "RedCoin::Chain2": 0.0,
        "Mission::ReachRedCoinStar": 0.0,
        "Coins::ClusterTour": 0.0,
        "Coins::Reach100": 0.0,
        "Coins::Milestone": 0.0,
        "TwoStar::CoinRun": 0.0,
        "BlueCoinSwitch::Press": 0.0,
        "BlueCoinSwitch::Pound": 0.0,
        "BlueCoinSwitch::Run": 0.0,
        "HiddenBlueCoin::Collect": 0.0,
        "Coin::Collect": 0.0,
        "CoinFormation::Sweep": 0.0,
        "Object::Break": 0.0,
    }
    p["directive_rules"] = []
    p["progress"] = {"kind": "axis", "axis": "y", "offset": 4500.0, "step": 250.0, "weight": 5}
    ttc_node["children"] = [
        {
            "kind": "Lens",
            "name": "TTCS1CageLens",
            "params": {
                "center": [-1533.0, -1338.0, -1058.0],
                "radius": 2000.0,
                "grid_log2": 7,
                "y_grid_log2": 7,
                "stage_bonus": 120,
            },
            "children": [],
        }
    ]
    new_children.append(ttc_node)
    new_children.append({
        "kind": "Stage",
        "name": "Hub_Exit_62",
        "params": {
            "level": 6,
            "area": 2,
            "min_stars": 96,
            "max_stars": 120,
            "grid_log2": 9,
            "stage_bonus": 200,
        },
        "children": [],
    })
    root["children"] = new_children
    json.dump(cfg, open(path, "w"), indent=2)


def run_atlas(atlas_path, work_dir, seconds, seed=None, load_m64=None, mode="explore", trial_from=LAUNCH_LOCK_F):
    os.makedirs(work_dir, exist_ok=True)
    mins = max(0.25, seconds / 60.0)
    best_m64 = os.path.join(work_dir, "best.m64")
    cmd = [
        "nice", "-n", "10", ATLAS_SEARCH,
        atlas_path, f"{mins:.2f}", "1",
        "--mode", mode,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    if seed:
        cmd += ["--seed", seed]
    if load_m64:
        cmd += ["--load-m64", load_m64]
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    if trial_from is not None:
        env["OSS_TRIAL_FROM"] = str(trial_from)
    env["OSS_TRIAL_GOAL"] = "stars:96@6.2"
    t0 = time.time()
    r = subprocess.run(cmd, cwd=BASE, env=env, capture_output=True, text=True)
    dt = time.time() - t0
    print(f"atlas_search ({mode}, {seconds}s) rc={r.returncode} dt={dt:.1f}s exists={os.path.exists(best_m64)}", flush=True)
    for ln in r.stdout.splitlines()[-15:]:
        print("  ", ln, flush=True)
    if r.returncode != 0:
        for ln in r.stderr.splitlines()[-10:]:
            print("  ERR:", ln, flush=True)
    return best_m64 if os.path.exists(best_m64) else None


def verify_full(m64_path):
    hdr, pads = jc.load_m64(m64_path)
    _, v100_pads = jc.load_m64(V100_M64)
    _, launch_pads = jc.load_m64(LAUNCH_M64)
    crc = struct.unpack("<I", hdr[0xE4:0xE8])[0]
    cc = struct.unpack("<H", hdr[0xE8:0xEA])[0]
    v100_ok = (pads[:len(v100_pads)] == v100_pads)
    launch_ok = (pads[:LAUNCH_LOCK_F] == launch_pads[:LAUNCH_LOCK_F])
    print(f"Header: crc=0x{crc:08x} country=0x{cc:04x} len={len(pads)} v100_prefix={v100_ok} launch_prefix={launch_ok}", flush=True)

    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    max_y = -9999.0
    max_vy = -9999.0
    star_f = None
    exit_f = None
    ttc_entry_f = None
    cs_before = None
    cs_after = None
    # SaveFile 0 TTC course index = 13 (course 14 -> offset 0x0C + 13 = 0x19 in SaveFile)
    cs_ttc_addr = jc.JP["gSaveBuffer"] + 0x0C + 13
    for i, p in enumerate(pads):
        g.step_game(p)
        if ttc_entry_f is None and i >= 145950 and s.level == 14 and s.area == 1:
            ttc_entry_f = i + 1
            cs_before = ctypes.c_uint8.from_address(s.base + cs_ttc_addr).value
        if i >= 146497 and s.level == 14:
            if s.pos[1] > max_y:
                max_y = s.pos[1]
            if s.vel[1] > max_vy:
                max_vy = s.vel[1]
        if star_f is None and s.stars >= 96:
            star_f = i + 1
            cs_after = ctypes.c_uint8.from_address(s.base + cs_ttc_addr).value
        if star_f is not None and exit_f is None and s.level == 6 and s.area == 2:
            exit_f = i + 1
    end_lvl, end_area, end_stars, end_act = s.level, s.area, s.stars, s.action
    spd = ctypes.c_int16.from_address(s.base + jc.JP["gTTCSpeedSetting"]).value
    cs_b_s = f"0x{cs_before:02x}" if cs_before is not None else "None"
    cs_a_s = f"0x{cs_after:02x}" if cs_after is not None else "None"
    print(f"Frame-0 JP verify: ttc_entry={ttc_entry_f} spd={spd} star_f={star_f} exit_f={exit_f} "
          f"end=L{end_lvl}A{end_area} stars={end_stars} act={hex(end_act)} "
          f"cs_ttc={cs_b_s}->{cs_a_s} max_vy={max_vy:.2f} peak_y={max_y:.1f}", flush=True)

    # 5/5 RNG-free invariance test!
    import pickle
    snap_f1 = pickle.load(open(os.path.join(OUT_DIR, "_snap_fast1.pkl"), "rb"))
    rng_addr = jc.JP["gRandomSeed16"]
    rng_pass = 0
    for seed in (0x0001, 0x1337, 0xBEEF, 0xCAFE, 0xFFFF):
        jc.restore_mutable(jp_gen, g, snap_f1)
        s.refresh_base()
        ctypes.c_uint16.from_address(s.base + rng_addr).value = seed
        st_f = None
        ex_f = None
        for j, p in enumerate(pads[146284:]):
            g.step_game(p)
            if st_f is None and s.stars >= 96:
                st_f = 146284 + j + 1
            if st_f is not None and ex_f is None and s.level == 6 and s.area == 2:
                ex_f = 146284 + j + 1
        cs_end = ctypes.c_uint8.from_address(s.base + cs_ttc_addr).value
        ok = (s.stars == 96 and s.level == 6 and s.area == 2 and (cs_end & 0x01) != 0 and st_f == star_f)
        rng_pass += int(ok)
        print(f"  RNG 0x{seed:04x}: star_f={st_f} exit_f={ex_f} end=L{s.level}A{s.area} stars={s.stars} cs_ttc=0x{cs_end:02x} ok={ok}", flush=True)

    ok_all = (
        crc == 0x4EAA3D0E and cc == 0x004A
        and v100_ok and launch_ok
        and end_stars == 96 and end_lvl == 6 and end_area == 2
        and cs_after is not None and (cs_after & 0x01) != 0
        and rng_pass == 5
    )
    print(f"FINAL VERIFY: ok={ok_all} (rng_free={rng_pass}/5, visit_frames={len(pads) - 145950}f, l14_frames={exit_f - ttc_entry_f if exit_f and ttc_entry_f else None}f)", flush=True)
    return ok_all, {
        "len": len(pads),
        "visit_frames": len(pads) - 145950,
        "ttc_entry_f": ttc_entry_f,
        "launch_f": 146499,
        "star_f": star_f,
        "exit_f": exit_f,
        "max_vy": round(max_vy, 2),
        "peak_y": round(max_y, 1),
        "cs_before": cs_before,
        "cs_after": cs_after,
        "rng_pass": rng_pass,
    }


def main():
    atlas_path = os.path.join(OUT_DIR, "_atlas_fast1_s1.json")
    make_s1_atlas(atlas_path)
    # Trim _fast1_rocket_launch.m64 to f=146524 (right at top of rocket jump y=-2693.0!) so --seed starts at y=-2693!
    hdr, pads = jc.load_m64(LAUNCH_M64)
    seed_2693 = os.path.join(OUT_DIR, "_fast1_rocket_seed_2693.m64")
    jc.save_m64(seed_2693, hdr, pads[:146524])
    seed_146499 = os.path.join(OUT_DIR, "_fast1_rocket_seed_146499.m64")
    jc.save_m64(seed_146499, hdr, pads[:146499])

    exp_dir = os.path.join(OUT_DIR, "_work_s1_exp2")
    best1 = run_atlas(atlas_path, exp_dir, seconds=120, seed=seed_2693, mode="explore", trial_from=146524)
    if not best1:
        print("Explore did not produce best.m64!")
        return
    ok1, info1 = verify_full(best1)
    best_final = best1
    if ok1:
        # Save immediately so deliverable is safe, then run 90s speedup from LAUNCH_LOCK_F=146499!
        shutil.copy2(best_final, DELIVER_TOP)
        shutil.copy2(best_final, DELIVER_LOCAL)
        spd_dir = os.path.join(OUT_DIR, "_work_s1_spd2")
        best2 = run_atlas(atlas_path, spd_dir, seconds=90, seed=seed_146499, load_m64=best1, mode="speedup", trial_from=LAUNCH_LOCK_F)
        if best2:
            ok2, info2 = verify_full(best2)
            if ok2 and info2["len"] < info1["len"]:
                best_final = best2
                info1 = info2
                shutil.copy2(best_final, DELIVER_TOP)
                shutil.copy2(best_final, DELIVER_LOCAL)
                print(f"Speedup improved len -> {info2['len']} (visit={info2['visit_frames']}f)!", flush=True)
        print(f"DELIVERED TO:\n  {DELIVER_TOP}\n  {DELIVER_LOCAL}", flush=True)
        print("SUMMARY:", json.dumps(info1, indent=2), flush=True)


if __name__ == "__main__":
    main()
