#!/usr/bin/env python3
"""Solve & speedup-polish V102..V105 (and V101) TTC visits from tools/jp_port/chain/v100.m64
targeting <= +30f exact reconvergence (#198) + multi-solution Pareto portfolio (#211) across
RANDOM(2), FAST(1) [100% RNG-free], and STOPPED(3) [100% RNG-free]!
Strictly RAYON_NUM_THREADS=1, nice -n 10, JP 0x400 headers, Frame-0 JP WASM verified.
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

ATLAS_BIN = os.path.join(BASE, "target/release/atlas_search")
AUDIT_BIN = os.path.join(BASE, "target/release/atlas_audit")
STAR120_JP = os.path.join(BASE, "oss2/atlases/star120_jp.json")
CHAIN_DIR = os.path.join(BASE, "tools/jp_port/chain")
OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_exact")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}

# Exact US 7310M reference windows (verified from tasvideos-7310M-120star.m64):
# (v_idx, label, star_bits_added, req_stars_gain, u_prev_exit, u_spawn, u_exit)
# Note: chain/v100.m64 has stars=95, cs_ttc=0x04 (S3 done)
VISITS = {
    103: dict(name="v103_ttc_s1",      label="V103 TTC:S1",      add_mask=0x01, gain=1, u_prev=122489, u_spawn=122801, u_exit=123078, is_100c=False),
    104: dict(name="v104_ttc_s2",      label="V104 TTC:S2",      add_mask=0x02, gain=1, u_prev=123078, u_spawn=123390, u_exit=123680, is_100c=False),
    105: dict(name="v105_ttc_s5",      label="V105 TTC:S5",      add_mask=0x10, gain=1, u_prev=123680, u_spawn=123992, u_exit=124311, is_100c=False),
    102: dict(name="v102_ttc_s4",      label="V102 TTC:S4",      add_mask=0x08, gain=1, u_prev=121776, u_spawn=122088, u_exit=122489, is_100c=False),
    101: dict(name="v101_ttc_100c_s6", label="V101 TTC:100c+S6", add_mask=0x60, gain=2, u_prev=120038, u_spawn=120350, u_exit=121776, is_100c=True),
}
SPD_MAP = {"random2": 2, "fast1": 1, "stopped3": 3}


def make_ttc_atlas(out_path, start_stars, target_stars, is_100c=False):
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == "Course_TTC":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = start_stars
            c["params"]["max_stars"] = target_stars
            c["params"]["stage_bonus"] = 200
            if not is_100c:
                # Single-star visits: disable all coin/red-coin/blue-switch distractions!
                c["params"]["key_coins"] = False
                c["params"]["key_coin_pareto"] = False
                c["params"]["key_red_coins"] = False
                c["params"]["key_red_coin_mask"] = False
                c["params"]["key_supply_sig"] = False
                c["params"]["directive_rules"] = [
                    {
                        "weights": {
                            "Star::Collect": 95.0,
                            "Mission::ReachStar": 95.0,
                            "Tech::Blj": 45.0,
                            "Tech::BljAny": 45.0,
                            "Platform::Board": 35.0,
                            "Platform::Ride": 35.0,
                            "Platform::ApexJump": 35.0,
                            "WallKick::Climb": 35.0,
                            "Pole::Climb": 30.0,
                            "Coins::ClusterTour": 0.0,
                            "Coins::Reach100": 0.0,
                            "Coins::Spawn100NearStar": 0.0,
                            "RedCoin::Next": 0.0,
                            "RedCoin::Chain2": 0.0,
                            "BlueCoinSwitch::Press": 0.0,
                            "BlueCoinSwitch::Pound": 0.0,
                            "BlueCoinSwitch::Run": 0.0,
                            "Mission::ReachRedCoinStar": 0.0,
                        }
                    }
                ]
            else:
                # V101 100c+S6: keep full coin + red-coin + blue-switch directives, zero out non-red stars!
                c["params"]["directive_rules"] = [
                    {
                        "has_100c": False,
                        "min_coins": 100,
                        "weights": {"Star::Collect": 95.0, "Mission::ReachStar": 0.0, "Mission::ReachRedCoinStar": 0.0},
                    },
                    {
                        "has_100c": False,
                        "max_coins": 99,
                        "weights": {
                            "Star::Collect": 0.0,
                            "Mission::ReachStar": 0.0,
                            "Mission::ReachRedCoinStar": 0.0,
                            "Coins::ClusterTour": 45.0,
                            "Coins::Reach100": 45.0,
                            "Coins::Spawn100NearStar": 55.0,
                            "BlueCoinSwitch::Press": 40.0,
                            "BlueCoinSwitch::Pound": 40.0,
                            "BlueCoinSwitch::Run": 45.0,
                            "BlueCoinSwitch::Chain": 45.0,
                            "RedCoin::Next": 45.0,
                            "RedCoin::Chain2": 30.0,
                            "Tech::Blj": 25.0,
                            "Platform::ApexJump": 30.0,
                        },
                    },
                    {
                        "has_100c": True,
                        "weights": {
                            "Star::Collect": 95.0,
                            "Mission::ReachRedCoinStar": 95.0,
                            "RedCoin::Next": 85.0,
                            "Mission::ReachStar": 0.0,
                        },
                    },
                ]
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    if not is_100c:
        dw["Coins::ClusterTour"] = 0.0
        dw["Coins::Reach100"] = 0.0
        dw["RedCoin::Next"] = 0.0
        dw["Mission::ReachRedCoinStar"] = 0.0
        dw["Star::Collect"] = 95.0
        dw["Mission::ReachStar"] = 95.0
    else:
        dw["Mission::ReachStar"] = 0.0
        dw["Mission::ReachRedCoinStar"] = 95.0
    with open(out_path, "w") as f:
        json.dump(d, f, indent=2)


def build_warm_seed(us_gen, jp_gen, us_pads, entry_pads, u_spawn, u_exit):
    """Replay LockstepSession from u_spawn until first >8u divergence, stepping back 6f for clean warm-start!"""
    g_us = us_gen.create_game()
    su = jc.FastState(g_us, jc.US)
    for f in range(u_spawn):
        g_us.step_game(us_pads[f])
    g_jp = jp_gen.create_game()
    sj = jc.FastState(g_jp, jc.JP)
    for p in entry_pads:
        g_jp.step_game(p)
    s = jc.LockstepSession(g_us, u_spawn, g_jp, us_pads, jp_pads_out=list(entry_pads), prev_jp_btn=0, jp_gen=jp_gen)
    sync_rel = 0
    while s.u_idx < min(u_exit, u_spawn + 160):
        s.step_once()
        rel = s.u_idx - u_spawn
        if sj.level == 14 and su.level == 14:
            if su.pos_dist(sj) > 8.0:
                break
            sync_rel = rel
        else:
            break
    cut_rel = max(0, sync_rel - 6)
    return list(s.jp_pads[: len(entry_pads) + cut_rel]), cut_rel


def trim_and_verify(jp_gen, v100_pads, hdr_jp, raw_m64, out_m64, v_cfg, expected_spd):
    if not os.path.exists(raw_m64):
        return False, {"reason": "missing_m64"}
    _, bp = jc.load_m64(raw_m64)
    pre_len = len(v100_pads)
    target_stars = 95 + v_cfg["gain"]
    target_mask = 0x04 | v_cfg["add_mask"]

    g = jp_gen.create_game()
    sj = jc.FastState(g, jc.JP)
    out = []
    cut = None
    l14_first_f = None
    spd_seen = None
    max_c = 0
    for f, p in enumerate(bp):
        g.step_game(p)
        out.append(p)
        if f >= pre_len:
            if l14_first_f is None and sj.level == 14 and sj.area == 1 and not sj.act_select:
                l14_first_f = f + 1
                spd_seen = int(ctypes.c_int16.from_address(sj.base + jc.JP["gTTCSpeedSetting"]).value)
            if sj.level == 14 and sj.coins > max_c:
                max_c = sj.coins
            if (
                sj.stars == target_stars
                and sj.course_stars[13] == target_mask
                and sj.level == 6
                and sj.area == 2
                and not sj.in_save_menu()
            ):
                cut = f + 1
                break
    if cut is None and sj.stars == target_stars and sj.course_stars[13] == target_mask:
        for _ in range(180):
            if sj.level == 6 and sj.area == 2 and not sj.in_save_menu():
                cut = len(out)
                break
            p = jc.save_menu_mash_pad(sj, out[-1].button)
            g.step_game(p)
            out.append(p)
    if cut is None:
        return False, {
            "reason": "wrong_star_or_incomplete",
            "end_stars": sj.stars,
            "cs_ttc": f"0x{sj.course_stars[13]:02x}",
            "expected_mask": f"0x{target_mask:02x}",
            "end_zone": f"{sj.level}.{sj.area}",
            "max_c": max_c,
        }

    trimmed = out[:cut]
    jc.save_m64(out_m64, hdr_jp, trimmed)
    # Continuous Frame-0 verification!
    h2, p2 = jc.load_m64(out_m64)
    crc, cty = struct.unpack_from("<IH", h2, 0xE4)
    pref_ok = len(p2) >= pre_len and all(
        (a.button, a.stick_x, a.stick_y) == (b.button, b.stick_x, b.stick_y)
        for a, b in zip(p2[:pre_len], v100_pads)
    )
    gv = jp_gen.create_game()
    sv = jc.FastState(gv, jc.JP)
    v_l14 = None
    v_spd = None
    v_max_c = 0
    for f, p in enumerate(p2):
        gv.step_game(p)
        if f >= pre_len:
            if v_l14 is None and sv.level == 14 and sv.area == 1 and not sv.act_select:
                v_l14 = f + 1
                v_spd = int(ctypes.c_int16.from_address(sv.base + jc.JP["gTTCSpeedSetting"]).value)
            if sv.level == 14 and sv.coins > v_max_c:
                v_max_c = sv.coins
    us_total = v_cfg["u_exit"] - v_cfg["u_prev"]
    us_l14 = v_cfg["u_exit"] - v_cfg["u_spawn"]
    jp_total = len(p2) - pre_len
    jp_l14 = (len(p2) - v_l14) if v_l14 else None
    ok = (
        pref_ok
        and crc == 0x4EAA3D0E
        and cty == 0x004A
        and sv.stars == target_stars
        and sv.course_stars[13] == target_mask
        and v_spd == expected_spd
        and sv.level == 6
        and sv.area == 2
        and not sv.in_save_menu()
        and (not v_cfg["is_100c"] or v_max_c >= 100)
    )
    return ok, {
        "ok": ok,
        "pref_ok": pref_ok,
        "crc": f"0x{crc:08x}",
        "country": f"0x{cty:04x}",
        "total_frames": len(p2),
        "visit_frames": jp_total,
        "us_total_frames": us_total,
        "delta_total_f": jp_total - us_total,
        "l14a1_frames": jp_l14,
        "us_l14a1_frames": us_l14,
        "delta_l14a1_f": (jp_l14 - us_l14) if jp_l14 is not None else None,
        "ttc_speed": v_spd,
        "stars": sv.stars,
        "cs_ttc": f"0x{sv.course_stars[13]:02x}",
        "max_c": v_max_c,
        "exit_zone": f"{sv.level}.{sv.area}",
        "exit_pos": [round(float(x), 1) for x in sv.pos],
        "exit_act": f"0x{sv.action:x}",
        "exit_rng": f"0x{sv.rng:04x}",
    }


def extract_target_star_from_dir(run_dir, target_stars, target_mask, out_m64):
    """Fallback: if best.m64 grabbed a different TTC star, pick the shortest cell in cells.jsonl
    matching target_stars & target_mask (preferring L6A2, else L14A1) and export via atlas_audit!
    """
    cpath = os.path.join(run_dir, "cells.jsonl")
    if not os.path.exists(cpath):
        return False
    best_l6 = None
    best_l14 = None
    with open(cpath) as f:
        for line in f:
            try:
                c = json.loads(line)
            except Exception:
                continue
            if c.get("stars") != target_stars:
                continue
            # Check course_stars mask if present, or key string
            cs = c.get("course_stars")
            if isinstance(cs, list) and len(cs) > 13 and cs[13] != target_mask:
                continue
            cid = c.get("id")
            fr = c.get("frames", 99999999)
            lv = c.get("level")
            ar = c.get("area")
            if lv == 6 and ar == 2:
                if best_l6 is None or fr < best_l6[0]:
                    best_l6 = (fr, cid)
            elif lv == 14 and ar == 1:
                if best_l14 is None or fr < best_l14[0]:
                    best_l14 = (fr, cid)
    pick = best_l6 or best_l14
    if pick is None:
        return False
    subprocess.run(
        ["nice", "-n", "10", AUDIT_BIN, "run", "--dir", run_dir, "--cell", str(pick[1]), "--export-m64", out_m64],
        cwd=BASE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    return os.path.exists(out_m64)


def solve_visit_speed(us_gen, jp_gen, us_pads, v100_pads, hdr_jp, v_idx, spd_name, p1_min=0.90, p2_min=0.80):
    v_cfg = VISITS[v_idx]
    expected_spd = SPD_MAP[spd_name]
    entry_m64 = os.path.join(OUT_DIR, f"_seed_{spd_name}_act1.m64")
    _, entry_pads = jc.load_m64(entry_m64)
    target_stars = 95 + v_cfg["gain"]
    target_mask = 0x04 | v_cfg["add_mask"]
    tag = f"{v_cfg['name']}_{spd_name}"
    final_m64 = os.path.join(OUT_DIR, f"{tag}.m64")

    warm_pads, cut_rel = build_warm_seed(us_gen, jp_gen, us_pads, entry_pads, v_cfg["u_spawn"], v_cfg["u_exit"])
    print(f"\n================ [{tag}] (warm_rel={cut_rel}f, seed_f={len(warm_pads)}f, spd={expected_spd}) ================", flush=True)

    work = os.path.join(OUT_DIR, f"_work_{tag}")
    if os.path.exists(work):
        shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    seed_m64 = os.path.join(work, "warm_seed.m64")
    atlas_path = os.path.join(work, "atlas.json")
    jc.save_m64(seed_m64, hdr_jp, warm_pads)
    make_ttc_atlas(atlas_path, 95, target_stars, is_100c=v_cfg["is_100c"])

    # Phase 1: Drop-1 --guide-m64 7310M Explore!
    dir1 = os.path.join(work, "p1")
    os.makedirs(dir1, exist_ok=True)
    best1 = os.path.join(dir1, "best.m64")
    env1 = dict(os.environ)
    env1["RAYON_NUM_THREADS"] = "1"
    env1["OSS_MAX_SAVE_MB"] = "512"
    env1["OSS_SAVE_BUDGET_MB"] = "512"
    env1["OSS_ROM"] = jc.JP_ROM
    env1["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env1["OSS_TRIAL_FROM"] = str(len(warm_pads))
    env1["OSS_TRIAL_GOAL"] = f"stars:{target_stars}@6.2"

    t0 = time.time()
    p1 = subprocess.run(
        [
            "nice", "-n", "10",
            ATLAS_BIN, atlas_path, f"{p1_min:.2f}", "1",
            "--mode", "explore",
            "--seed", seed_m64,
            "--guide-m64", jc.US_M64,
            "--guide-rom", jc.US_ROM,
            "--guide-from", str(max(v_cfg["u_spawn"], v_cfg["u_spawn"] + cut_rel - 4)),
            "--guide-to", str(v_cfg["u_exit"]),
            "--out", dir1,
            "--export-m64", best1,
        ],
        cwd=BASE, env=env1, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    cand1 = best1
    tmp1 = os.path.join(work, "p1_trim.m64")
    ok1, info1 = trim_and_verify(jp_gen, v100_pads, hdr_jp, cand1, tmp1, v_cfg, expected_spd)
    if not ok1:
        alt1 = os.path.join(dir1, "alt_cell.m64")
        if extract_target_star_from_dir(dir1, target_stars, target_mask, alt1):
            ok1, info1 = trim_and_verify(jp_gen, v100_pads, hdr_jp, alt1, tmp1, v_cfg, expected_spd)
            if ok1:
                cand1 = alt1
    if not ok1:
        print(f"  [{tag}] P1 MISS ({time.time()-t0:.1f}s): {info1}\n" + "\n".join(p1.stdout.splitlines()[-5:]), flush=True)
        shutil.rmtree(work, ignore_errors=True)
        return None
    print(f"  [{tag}] P1 VERIFIED: total_d={info1['delta_total_f']:+d}f (L14A1_d={info1['delta_l14a1_f']:+d}f) dur={info1['visit_frames']}f in {time.time()-t0:.1f}s", flush=True)
    shutil.copy2(tmp1, final_m64)
    best_info = info1

    # Phase 2: --mode speedup --load-m64 --guide-m64 7310M strictly over [len(entry_pads)..len(cand1)]!
    _, raw1 = jc.load_m64(cand1)
    dir2 = os.path.join(work, "p2")
    os.makedirs(dir2, exist_ok=True)
    best2 = os.path.join(dir2, "best.m64")
    env2 = dict(os.environ)
    env2["RAYON_NUM_THREADS"] = "1"
    env2["OSS_MAX_SAVE_MB"] = "512"
    env2["OSS_SAVE_BUDGET_MB"] = "512"
    env2["OSS_ROM"] = jc.JP_ROM
    env2["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env2["OSS_SPEED_FROM"] = str(len(entry_pads))
    env2["OSS_SPEED_TO"] = str(len(raw1))
    env2["OSS_TRIAL_GOAL"] = f"stars:{target_stars}@6.2"

    t1 = time.time()
    subprocess.run(
        [
            "nice", "-n", "10",
            ATLAS_BIN, atlas_path, f"{p2_min:.2f}", "1",
            "--mode", "speedup",
            "--load-m64", cand1,
            "--guide-m64", jc.US_M64,
            "--guide-rom", jc.US_ROM,
            "--guide-from", str(v_cfg["u_spawn"]),
            "--guide-to", str(v_cfg["u_exit"]),
            "--out", dir2,
            "--export-m64", best2,
        ],
        cwd=BASE, env=env2, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    tmp2 = os.path.join(work, "p2_trim.m64")
    ok2, info2 = trim_and_verify(jp_gen, v100_pads, hdr_jp, best2, tmp2, v_cfg, expected_spd)
    if ok2 and info2["total_frames"] < best_info["total_frames"]:
        saved = best_info["total_frames"] - info2["total_frames"]
        shutil.copy2(tmp2, final_m64)
        best_info = info2
        print(f"  [{tag}] P2 SPEEDUP: saved {saved}f! -> total_d={info2['delta_total_f']:+d}f (L14A1_d={info2['delta_l14a1_f']:+d}f) dur={info2['visit_frames']}f rng={info2['exit_rng']} in {time.time()-t1:.1f}s", flush=True)
    else:
        print(f"  [{tag}] P2 kept P1 (total_d={best_info['delta_total_f']:+d}f, L14A1_d={best_info['delta_l14a1_f']:+d}f) in {time.time()-t1:.1f}s", flush=True)

    shutil.rmtree(work, ignore_errors=True)
    return {
        "variant_id": tag,
        "visit_idx": v_idx,
        "visit_label": v_cfg["label"],
        "speed_mode": spd_name,
        "rng_free": (spd_name != "random2"),
        "m64": f"runs/old_star_opt/tas120-explorer/ttc_exact/{tag}.m64",
        **best_info,
    }


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "singles_random2"
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, v100_pads = jc.load_m64(os.path.join(CHAIN_DIR, "v100.m64"))
    hdr_jp, _ = jc.load_m64(os.path.join(CHAIN_DIR, "v056.m64"))

    port_json = os.path.join(OUT_DIR, "ttc_portfolio.json")
    existing = {}
    if os.path.exists(port_json):
        for r in json.load(open(port_json)).get("variants", []):
            existing[r["variant_id"]] = r

    if mode == "singles_random2":
        jobs = [(103, "random2", 0.85, 0.75), (104, "random2", 0.90, 0.75), (105, "random2", 0.90, 0.75), (102, "random2", 1.10, 0.85)]
    elif mode == "singles_fast1":
        jobs = [(103, "fast1", 0.85, 0.75), (104, "fast1", 0.90, 0.75), (105, "fast1", 0.90, 0.75), (102, "fast1", 1.10, 0.85)]
    elif mode == "v101":
        jobs = [(101, "random2", 2.00, 1.50), (101, "fast1", 2.00, 1.50), (101, "stopped3", 2.00, 1.50)]
    else:
        v_s, sp_s = mode.split(":")
        jobs = [(int(v_s), sp_s, 1.20, 0.90)]

    for v_idx, spd_name, p1m, p2m in jobs:
        rec = solve_visit_speed(us_gen, jp_gen, us_pads, v100_pads, hdr_jp, v_idx, spd_name, p1_min=p1m, p2_min=p2m)
        if rec is not None:
            existing[rec["variant_id"]] = rec
            with open(port_json, "w") as f:
                json.dump({"variants": list(existing.values())}, f, indent=2)

    print(f"\nPortfolio now has {len(existing)} verified TTC variants in {port_json}", flush=True)


if __name__ == "__main__":
    main()
