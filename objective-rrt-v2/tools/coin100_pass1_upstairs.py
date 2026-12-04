#!/usr/bin/env python3
"""Pass-1 Upstairs Chain Runner (JP) from runs/coin100_ttc_jp_100star.m64 (coin100-runner).

Chains clean 6.2 ACT_IDLE -> 6.2 ACT_IDLE JP visits under runs/pass1_upstairs/:
  1. TTC:S6 (8 Red Coins, STOPPED=3)     -> 101*
  2. TTC:S1 / TTC:S5 (STOPPED=3)         -> 102*, 103*
  3. TTC:S4 (Thwomp, FAST=1)             -> 104* (all 7/7 TTC!)
  4. RR:S4 (Swingin' in the Breeze)      -> 105*
  5. BitS:S1 (8 Red Coins)               -> 106*

Uses RAYON_NUM_THREADS=4 + #149 rebuilt target/release/atlas_search + GPU sidecar.
"""
import argparse
import ctypes
import json
import math
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import time

ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "runs/pass1_upstairs"
ATLAS_BIN = ROOT / "target/release/atlas_search"
STAR120 = ROOT / "oss2/atlases/star120_jp.json"
WASM = "/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm"

sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

A_BTN, Z_TRIG = 0x8000, 0x2000


def verify_m64(path, prev_m64=None):
    """Full live Frame-0 power-on JP WASM verification of an .m64 file."""
    hdr, pads = jc.load_m64(str(path))
    crc = struct.unpack_from("<I", hdr, 0xE4)[0]
    cty = struct.unpack_from("<H", hdr, 0xE8)[0]
    pref = None
    if prev_m64:
        _, pp = jc.load_m64(str(prev_m64))
        same = 0
        for a, b in zip(pp, pads):
            if a == b:
                same += 1
            else:
                break
        pref = (same, len(pp))
    gen = SM64GameGenerator(open(WASM, "rb").read())
    g = gen.create_game()
    sj = jc.FastState(g, jc.JP)
    for p in pads:
        g.step_game(p)
    sj.refresh_base()
    base = sj.base
    save = jc.JP["gSaveBuffer"]
    u8 = lambda a: ctypes.c_uint8.from_address(base + a).value
    info = {
        "frames": len(pads),
        "crc": f"{crc:#010x}",
        "country": f"{cty:#06x}",
        "prefix": pref,
        "lvl": f"{sj.level}.{sj.area}",
        "stars": sj.stars,
        "coins": sj.coins,
        "pos": tuple(round(v, 1) for v in sj.pos),
        "act": f"{sj.action:#x}",
        "ttc_speed": sj.ttc_speed,
        "cs_ttc": u8(save + 0x0C + 13),
        "cs_rr": u8(save + 0x0C + 14),
        "cs_bits": u8(save + 0x0C + 17),
    }
    return info


def settle_to_idle_62(in_m64, out_m64):
    """Ensure a 6.2 exit .m64 finishes cleanly in ACT_IDLE (0x0c400201)."""
    hdr, pads = jc.load_m64(str(in_m64))
    gen = SM64GameGenerator(open(WASM, "rb").read())
    g = gen.create_game()
    sj = jc.FastState(g, jc.JP)
    for p in pads:
        g.step_game(p)
    sj.refresh_base()
    extra = []
    for f in range(400):
        if sj.level == 6 and sj.area == 2 and sj.action == 0x0C400201:
            break
        btn = A_BTN if (f % 15 == 0 and sj.action != 0x0C400201) else 0
        p = GamePad(btn, 0, 0)
        g.step_game(p)
        extra.append(p)
        sj.refresh_base()
    jc.save_m64(str(out_m64), hdr, pads + extra)
    return len(pads) + len(extra), sj.stars, sj.level, sj.area, sj.action


def enter_ttc_speed(seed_m64, target_speed, out_m64):
    """From a clean 6.2 ACT_IDLE checkpoint at (-205, 2253, 6700), enter TTC at exact target_speed (0/1/2/3)."""
    hdr, pads = jc.load_m64(str(seed_m64))
    gen = SM64GameGenerator(open(WASM, "rb").read())
    g = gen.create_game()
    sj = jc.FastState(g, jc.JP)
    for p in pads:
        g.step_game(p)
    sj.refresh_base()
    assert sj.level == 6 and sj.area == 2, f"Expected 6.2, got {sj.level}.{sj.area}"
    CAM = jc.JP["gCamera"]

    def stick_to(tx, tz, mag=70):
        mx, _, mz = sj.pos
        cy = jc.read_i16(sj.base, jc.read_u32(sj.base, CAM) + 2)
        rel = math.atan2(tx - mx, tz - mz) - cy * math.pi / 32768.0
        return max(-127, min(127, round(mag * math.sin(rel)))), max(-127, min(127, round(-mag * math.cos(rel))))

    # Walk cleanly to clock step (-320, 2253, 6974)
    walk = []
    for _ in range(90):
        mx, _, mz = sj.pos
        d = math.hypot(-320.0 - mx, 6974.0 - mz)
        if d < 35:
            break
        sx, sy = stick_to(-320.0, 6974.0, 65 if d > 90 else 35)
        p = GamePad(0, sx, sy)
        g.step_game(p)
        walk.append(p)
        sj.refresh_base()
    for _ in range(15):
        p = GamePad(0, 0, 0)
        g.step_game(p)
        walk.append(p)
        sj.refresh_base()
    # Face south (away from clock face at z=7282) so backflip enters the clock cleanly
    for _ in range(12):
        sx, sy = stick_to(-320.0, 6600.0, 45)
        p = GamePad(0, sx, sy)
        g.step_game(p)
        walk.append(p)
        sj.refresh_base()
    for _ in range(10):
        p = GamePad(0, 0, 0)
        g.step_game(p)
        walk.append(p)
        sj.refresh_base()

    snap = jc.dump_mutable(gen, g)
    for wait in range(0, 180, 4):
        jc.restore_mutable(gen, g, snap)
        sj.refresh_base()
        tail = []
        for _ in range(wait):
            p = GamePad(0, 0, 0)
            g.step_game(p)
            tail.append(p)
        # Crouch + backflip into clock face (z=7282)
        for _ in range(6):
            p = GamePad(Z_TRIG, 0, 0)
            g.step_game(p)
            tail.append(p)
        sj.refresh_base()
        for jf in range(18):
            sx, sy = stick_to(-350.0, 7350.0, 80)
            p = GamePad(Z_TRIG | A_BTN, sx, sy)
            g.step_game(p)
            tail.append(p)
            sj.refresh_base()
        entered = False
        for f in range(180):
            sj.refresh_base()
            if sj.level == 14 and sj.area == 1 and sj.action == 0x0C400201:
                entered = True
                break
            if sj.level == 14:
                btn = A_BTN if (f % 12 == 0 and sj.area == 2) else 0
                p = GamePad(btn, 0, 0)
            else:
                sx, sy = stick_to(-350.0, 7350.0, 60)
                p = GamePad(0, sx, sy)
            g.step_game(p)
            tail.append(p)
        sj.refresh_base()
        if entered and sj.ttc_speed == target_speed:
            full = pads + walk + tail
            jc.save_m64(str(out_m64), hdr, full)
            print(f"  [enter_ttc] target_speed={target_speed} HIT at wait={wait}f -> {out_m64.name} ({len(full)}f, pos={tuple(round(v,1) for v in sj.pos)})")
            return out_m64
    raise RuntimeError(f"Failed to enter TTC at target_speed={target_speed}")


def export_node(run_dir, node_id, hdr_seed_m64, out_m64):
    hdr, _ = jc.load_m64(str(hdr_seed_m64))
    data = (pathlib.Path(run_dir) / "tree.bin").read_bytes()
    (count,) = struct.unpack_from("<I", data, 0)
    pos, recs = 4, []
    for _ in range(count):
        parent, n = struct.unpack_from("<iI", data, pos)
        recs.append((parent, pos + 8, n))
        pos += 8 + 4 * n
    chain, i, seen = [], node_id, set()
    while i >= 0 and i not in seen:
        seen.add(i)
        chain.append(i)
        i = recs[i][0]
    b = b"".join(data[recs[j][1] : recs[j][1] + 4 * recs[j][2]] for j in reversed(chain))
    pads = [GamePad(*struct.unpack_from(">Hbb", b, off)) for off in range(0, len(b), 4)]
    jc.save_m64(str(out_m64), hdr, pads)
    return len(pads)


def find_goal_node(run_dir, target_stars, target_lvl_area=1538):
    """Find earliest cell in cells.jsonl matching (lvl*256+area == target_lvl_area, stars >= target_stars)."""
    best = None  # (frames, node_id)
    with open(pathlib.Path(run_dir) / "cells.jsonl") as f:
        for line in f:
            r = json.loads(line)
            kv = {(x[0], x[1]): x[2] for x in r["key"]}
            la = kv.get((0, 0), 0)
            st = kv.get((0, 2), 0)
            if la == target_lvl_area and st >= target_stars:
                cand = (r["frames"], r["node"])
                if best is None or cand[0] < best[0]:
                    best = cand
    return best


def run_atlas(atlas_path, seed_m64, run_dir, target_stars, mins=2.5, goal_zone="6.2", extra_env=None):
    shutil.rmtree(run_dir, ignore_errors=True)
    pathlib.Path(run_dir).mkdir(parents=True, exist_ok=True)
    n_seed = (os.path.getsize(seed_m64) - 1024) // 4
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "4"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(max(0, n_seed - 5))
    env["OSS_TRIAL_GOAL"] = f"stars:{target_stars}@{goal_zone}"
    if extra_env:
        env.update(extra_env)
    cmd = [
        str(ATLAS_BIN), str(atlas_path), f"{mins:.2f}", "1",
        "--mode", "explore",
        "--seed", str(seed_m64),
        "--out", str(run_dir),
    ]
    print(f"  [atlas_search] {pathlib.Path(run_dir).name} goal=stars:{target_stars}@{goal_zone} mins={mins} seed={pathlib.Path(seed_m64).name} ({n_seed}f)", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True)
    dt = time.time() - t0
    (pathlib.Path(run_dir) / "stdout.log").write_text(proc.stdout + "\n---STDERR---\n" + proc.stderr)
    print(f"  [atlas_search] finished in {dt:.1f}s rc={proc.returncode}")
    for line in proc.stdout.splitlines()[-8:]:
        print("   ", line)
    return proc.returncode


def build_scoped_atlas(course_name, target_stars, out_path, course_overrides=None, hub_overrides=None, strip_rng=True):
    d = json.loads(STAR120.read_text())
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Upstairs_74to118", course_name}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] == "Upstairs_74to118":
            c["params"]["min_stars"] = target_stars - 1
            c["params"]["max_stars"] = target_stars - 1
            c["params"]["stage_bonus"] = 50
            if strip_rng:
                c["children"] = [ch for ch in c.get("children", []) if ch.get("kind") != "RngLens"]
            if hub_overrides:
                c["params"].setdefault("directive_weights", {}).update(hub_overrides)
        elif c["name"] == course_name:
            c["params"]["min_stars"] = target_stars - 1
            c["params"]["max_stars"] = target_stars
            c["params"]["stage_bonus"] = 80
            if strip_rng:
                c["children"] = [ch for ch in c.get("children", []) if ch.get("kind") != "RngLens"]
            if course_overrides:
                for k, v in course_overrides.items():
                    c["params"][k] = v
    # Add clean Hub_Exit stage for target_stars @ 6.2
    d["atlas"]["children"].append({
        "kind": "Stage",
        "name": "Hub_Exit_62",
        "params": {
            "level": 6,
            "area": 2,
            "min_stars": target_stars,
            "max_stars": 120,
            "grid_log2": 9,
            "stage_bonus": 150,
        },
        "children": [],
    })
    out_path.write_text(json.dumps(d, indent=2))
    return out_path


def run_step(step_name):
    OUT.mkdir(parents=True, exist_ok=True)
    if step_name == "01_ttc_s6":
        seed_hub = ROOT / "runs/coin100_ttc_jp_100star.m64"
        entry = enter_ttc_speed(seed_hub, 3, OUT / "01_ttc_s6_entry_stopped3.m64")
        atlas = build_scoped_atlas(
            "Course_TTC", 101, OUT / "atlas_01_ttc_s6.json",
            course_overrides={
                "directive_rules": [],
                "key_coins": False,
                "directive_weights": {
                    "RedCoin::Next": 32.0,
                    "RedCoin::Chain2": 18.0,
                    "Mission::ReachRedCoinStar": 24.0,
                    "Star::Collect": 4.0,
                    "Mission::ReachStar": 0.0,
                    "Coins::ClusterTour": 0.0,
                    "Coins::Reach100": 0.0,
                    "Coins::Milestone": 0.0,
                    "TwoStar::CoinRun": 0.0,
                    "BlueCoinSwitch::Press": 0.0,
                    "BlueCoinSwitch::Pound": 0.0,
                    "BlueCoinSwitch::Run": 0.0,
                    "Platform::Board": 0.0,
                    "Platform::Ride": 0.0,
                    "Pole::Climb": 0.0,
                    "Tech::Blj": 0.0,
                    "Tech::BljAny": 0.0,
                },
            },
        )
        run_dir = OUT / "run_01_ttc_s6"
        run_atlas(atlas, entry, run_dir, 101, mins=2.0)
        hit = find_goal_node(run_dir, 101, 1538)
        if not hit:
            print("  [FAIL] 01_ttc_s6 did not reach 101* @ 6.2!")
            return False
        raw = OUT / "01_ttc_s6_raw.m64"
        export_node(run_dir, hit[1], seed_hub, raw)
        final = OUT / "01_ttc_s6.m64"
        settle_to_idle_62(raw, final)
        info = verify_m64(final, seed_hub)
        print("  [VERIFIED 01_ttc_s6]", info)
        return info["stars"] >= 101 and info["lvl"] == "6.2"

    elif step_name == "02_ttc_stopped_next":
        seed_hub = OUT / "01_ttc_s6.m64"
        entry = enter_ttc_speed(seed_hub, 3, OUT / "02_ttc_entry_stopped3.m64")
        atlas = build_scoped_atlas(
            "Course_TTC", 102, OUT / "atlas_02_ttc_stopped.json",
            course_overrides={
                "directive_rules": [],
                "key_red_coins": False,
                "key_coins": False,
                "directive_weights": {
                    "Platform::Board": 24.0,
                    "Platform::Ride": 24.0,
                    "Pole::Climb": 24.0,
                    "WallKick::Climb": 16.0,
                    "Mission::ReachStar": 16.0,
                    "Star::Collect": 6.0,
                    "RedCoin::Next": 0.0,
                    "Coins::ClusterTour": 0.0,
                    "Coins::Reach100": 0.0,
                    "Coins::Milestone": 0.0,
                    "TwoStar::CoinRun": 0.0,
                    "BlueCoinSwitch::Press": 0.0,
                },
            },
        )
        run_dir = OUT / "run_02_ttc_stopped"
        run_atlas(atlas, entry, run_dir, 102, mins=2.5)
        hit = find_goal_node(run_dir, 102, 1538)
        if not hit:
            print("  [FAIL] 02_ttc_stopped_next did not reach 102* @ 6.2!")
            return False
        raw = OUT / "02_ttc_raw.m64"
        export_node(run_dir, hit[1], seed_hub, raw)
        final = OUT / "02_ttc_102star.m64"
        settle_to_idle_62(raw, final)
        info = verify_m64(final, seed_hub)
        print("  [VERIFIED 02_ttc_102star]", info)
        return info["stars"] >= 102 and info["lvl"] == "6.2"

    elif step_name == "03_ttc_stopped_last":
        seed_hub = OUT / "02_ttc_102star.m64"
        entry = enter_ttc_speed(seed_hub, 3, OUT / "03_ttc_entry_stopped3.m64")
        atlas = build_scoped_atlas(
            "Course_TTC", 103, OUT / "atlas_03_ttc_stopped.json",
            course_overrides={
                "directive_rules": [],
                "key_red_coins": False,
                "key_coins": False,
                "directive_weights": {
                    "Platform::Board": 26.0,
                    "Platform::Ride": 26.0,
                    "Pole::Climb": 26.0,
                    "WallKick::Climb": 18.0,
                    "Mission::ReachStar": 16.0,
                    "Star::Collect": 6.0,
                    "RedCoin::Next": 0.0,
                    "Coins::ClusterTour": 0.0,
                    "Coins::Reach100": 0.0,
                    "Coins::Milestone": 0.0,
                    "TwoStar::CoinRun": 0.0,
                    "BlueCoinSwitch::Press": 0.0,
                },
            },
        )
        run_dir = OUT / "run_03_ttc_stopped"
        run_atlas(atlas, entry, run_dir, 103, mins=2.5)
        hit = find_goal_node(run_dir, 103, 1538)
        if not hit:
            print("  [FAIL] 03_ttc_stopped_last did not reach 103* @ 6.2!")
            return False
        raw = OUT / "03_ttc_raw.m64"
        export_node(run_dir, hit[1], seed_hub, raw)
        final = OUT / "03_ttc_103star.m64"
        settle_to_idle_62(raw, final)
        info = verify_m64(final, seed_hub)
        print("  [VERIFIED 03_ttc_103star]", info)
        return info["stars"] >= 103 and info["lvl"] == "6.2"

    elif step_name == "04_ttc_s4":
        seed_hub = OUT / "03_ttc_103star.m64"
        entry = enter_ttc_speed(seed_hub, 1, OUT / "04_ttc_s4_entry_fast1.m64")
        atlas = build_scoped_atlas(
            "Course_TTC", 104, OUT / "atlas_04_ttc_s4.json",
            course_overrides={
                "directive_rules": [],
                "key_red_coins": False,
                "key_coins": False,
                "directive_weights": {
                    "Platform::Board": 28.0,
                    "Platform::Ride": 28.0,
                    "Pole::Climb": 26.0,
                    "WallKick::Climb": 18.0,
                    "Mission::ReachStar": 14.0,
                    "Star::Collect": 6.0,
                    "RedCoin::Next": 0.0,
                    "Coins::ClusterTour": 0.0,
                    "Coins::Reach100": 0.0,
                    "Coins::Milestone": 0.0,
                    "TwoStar::CoinRun": 0.0,
                    "BlueCoinSwitch::Press": 0.0,
                },
            },
        )
        run_dir = OUT / "run_04_ttc_s4"
        run_atlas(atlas, entry, run_dir, 104, mins=3.0)
        hit = find_goal_node(run_dir, 104, 1538)
        if not hit:
            print("  [FAIL] 04_ttc_s4 did not reach 104* @ 6.2!")
            return False
        raw = OUT / "04_ttc_s4_raw.m64"
        export_node(run_dir, hit[1], seed_hub, raw)
        final = OUT / "04_ttc_s4.m64"
        settle_to_idle_62(raw, final)
        info = verify_m64(final, seed_hub)
        print("  [VERIFIED 04_ttc_s4]", info)
        return info["stars"] >= 104 and info["lvl"] == "6.2"

    elif step_name == "05_rr_s4":
        seed_hub = OUT / "04_ttc_s4.m64"
        atlas = build_scoped_atlas(
            "Course_RR", 105, OUT / "atlas_05_rr_s4.json",
            hub_overrides={
                "Painting::Enter": 85.0,
                "TtcClock::EnterAt": 0.0,
                "StarDoor::Enter": 0.0,
                "BowserStage::Enter": 0.0,
                "Npc::Talk": 0.0,
            },
            course_overrides={
                "directive_rules": [],
                "key_red_coins": False,
                "key_coins": False,
                "directive_weights": {
                    "RrSwing::Cross": 60.0,
                    "RrCarpet::Ride": 10.0,
                    "RrTriangles::Climb": 0.0,
                    "Star::Collect": 12.0,
                    "Mission::ReachStar": 10.0,
                    "Coins::ClusterTour": 0.0,
                    "Coins::Reach100": 0.0,
                    "TwoStar::CoinRun": 0.0,
                    "Npc::Talk": 0.0,
                    "Cannon::Enter": 0.0,
                    "Cannon::Fire": 0.0,
                },
            },
        )
        run_dir = OUT / "run_05_rr_s4"
        run_atlas(atlas, seed_hub, run_dir, 105, mins=3.0)
        hit = find_goal_node(run_dir, 105, 1538)
        if not hit:
            print("  [FAIL] 05_rr_s4 did not reach 105* @ 6.2!")
            return False
        raw = OUT / "05_rr_s4_raw.m64"
        export_node(run_dir, hit[1], seed_hub, raw)
        final = OUT / "05_rr_s4.m64"
        settle_to_idle_62(raw, final)
        info = verify_m64(final, seed_hub)
        print("  [VERIFIED 05_rr_s4]", info)
        return info["stars"] >= 105 and info["lvl"] == "6.2"

    elif step_name == "06_bits_s1":
        seed_hub = OUT / "05_rr_s4.m64"
        atlas = build_scoped_atlas(
            "Course_BitS", 106, OUT / "atlas_06_bits_s1.json",
            hub_overrides={
                "BowserStage::Enter": 85.0,
                "StarDoor::Enter": 60.0,
                "Painting::Enter": 0.0,
                "TtcClock::EnterAt": 0.0,
                "Npc::Talk": 0.0,
            },
            course_overrides={
                "directive_rules": [
                    {
                        "max_stars": 105,
                        "weights": {
                            "BowserStage::Enter": 0.0,
                            "Pipe::Enter": 0.0,
                            "RedCoin::Next": 40.0,
                            "RedCoin::Chain2": 24.0,
                            "Mission::ReachRedCoinStar": 36.0,
                            "Mission::BowserCourse": 22.0,
                            "PurpleSwitch::Press": 24.0,
                            "Star::Collect": 24.0,
                        },
                    }
                ],
            },
        )
        run_dir = OUT / "run_06_bits_s1"
        run_atlas(atlas, seed_hub, run_dir, 106, mins=3.5)
        hit = find_goal_node(run_dir, 106, 1538)
        if not hit:
            print("  [FAIL] 06_bits_s1 did not reach 106* @ 6.2!")
            return False
        raw = OUT / "06_bits_s1_raw.m64"
        export_node(run_dir, hit[1], seed_hub, raw)
        final = OUT / "06_bits_s1.m64"
        settle_to_idle_62(raw, final)
        info = verify_m64(final, seed_hub)
        print("  [VERIFIED 06_bits_s1]", info)
        return info["stars"] >= 106 and info["lvl"] == "6.2"

    raise ValueError(f"Unknown step: {step_name}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("step")
    args = ap.parse_args()
    ok = run_step(args.step)
    sys.exit(0 if ok else 1)
