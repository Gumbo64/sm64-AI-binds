#!/usr/bin/env python3
"""Solve & speed-polish V101..V105 TTC Pareto portfolio (100% RNG-free STOPPED/SLOW/FAST + RANDOM=2)
starting from tools/jp_port/chain/v100.m64 (145,950f). Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import copy
import ctypes
import json
import os
import subprocess
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

ATLAS_SRC = os.path.join(BASE, "oss2/atlases/star120_jp.json")
ATLAS_SEARCH = os.path.join(BASE, "target/release/atlas_search")
ATLAS_AUDIT = os.path.join(BASE, "target/release/atlas_audit")
CHAIN_DIR = os.path.join(BASE, "tools/jp_port/chain")
OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_exact")
START_F = 145950

US_REF = {
    "v101": {"name": "V101 TTC:100c+S6", "bit": 0x60, "req_st": 2, "us_tot": 1738, "us_l14": 1426},
    "v102": {"name": "V102 TTC:S4",      "bit": 0x08, "req_st": 1, "us_tot": 713,  "us_l14": 401},
    "v103": {"name": "V103 TTC:S1",      "bit": 0x01, "req_st": 1, "us_tot": 589,  "us_l14": 277},
    "v104": {"name": "V104 TTC:S2",      "bit": 0x02, "req_st": 1, "us_tot": 602,  "us_l14": 290},
    "v105": {"name": "V105 TTC:S5",      "bit": 0x10, "req_st": 1, "us_tot": 631,  "us_l14": 319},
}


def make_ttc_atlas(out_path, mode="climb", min_stars=95, max_stars=96):
    cfg = json.load(open(ATLAS_SRC))
    # Keep only Busy, Dialog, SaveMenu, Course_TTC, and Hub_Exit_62!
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
    p["min_stars"] = min_stars
    p["max_stars"] = max_stars
    p["key_ttc_speed"] = True
    p["stage_bonus"] = 80
    p["grid_log2"] = 8
    p["y_grid_log2"] = 8

    # Remove RNG lenses when solving deterministic speeds (keep TTCBLJLens, TTCBlueSwitch, TTCStar)
    ttc_node["children"] = [
        c for c in ttc_node.get("children", [])
        if c["name"] in ("TTCBLJLens", "TTCBlueSwitch", "TTCStar", "TTCThwompNear", "TTCPoleNear")
    ]

    if mode == "climb":
        p["key_red_coins"] = False
        p["key_red_coin_mask"] = False
        p["key_coins"] = False
        p["key_coin_pareto"] = False
        p["key_supply_sig"] = False
        p["directive_weights"] = {
            "Mission::ReachStar": 24.0,
            "Star::Collect": 6.0,
            "Platform::Board": 20.0,
            "Platform::Ride": 20.0,
            "Pole::Climb": 20.0,
            "WallKick::Climb": 16.0,
            "TripleJumpWallKick::Climb": 14.0,
            "Tech::BljAny": 12.0,
            "RedCoin::Next": 0.0,
            "RedCoin::Chain2": 0.0,
            "Mission::ReachRedCoinStar": 0.0,
            "Coins::ClusterTour": 0.0,
            "Coins::Reach100": 0.0,
            "Coins::Milestone": 0.0,
            "TwoStar::CoinRun": 0.0,
            "BlueCoinSwitch::Press": 0.0,
            "BlueCoinSwitch::Pound": 0.0,
        }
        p["progress"] = {"kind": "axis", "axis": "y", "offset": 5000.0, "step": 350.0, "weight": 4}
    elif mode == "100c_s6":
        p["key_red_coins"] = True
        p["key_red_coin_mask"] = True
        p["red_coin_star"] = 5
        p["key_coins"] = True
        p["coin_step"] = 2
        p["key_coin_pareto"] = True
        p["key_supply_sig"] = True
        p["directive_weights"] = {
            "Coins::Reach100": 32.0,
            "Coins::Milestone": 26.0,
            "Coins::ClusterTour": 24.0,
            "TwoStar::CoinRun": 26.0,
            "BlueCoinSwitch::Press": 20.0,
            "BlueCoinSwitch::Pound": 20.0,
            "BlueCoinSwitch::Run": 20.0,
            "HiddenBlueCoin::Collect": 24.0,
            "CoinFormation::Sweep": 26.0,
            "Coin::Collect": 20.0,
            "RedCoin::Next": 36.0,
            "RedCoin::Chain2": 24.0,
            "Mission::ReachRedCoinStar": 45.0,
            "Star::Collect": 45.0,
            "Platform::Board": 8.0,
            "Platform::Ride": 8.0,
            "Pole::Climb": 8.0,
            "WallKick::Climb": 8.0,
            "Mission::ReachStar": 0.0,
        }
        # Disable upward Y bias when dropping from 79c (y=5284) to bottom Red Coins!
        p.pop("progress", None)
    elif mode == "s2_local":
        p["key_red_coins"] = False
        p["key_red_coin_mask"] = False
        p["key_coins"] = False
        p["key_coin_pareto"] = False
        p["key_supply_sig"] = False
        p["directive_weights"] = {
            "Mission::ReachStar": 65.0,
            "Star::Collect": 65.0,
            "Platform::Board": 22.0,
            "Platform::Ride": 22.0,
            "Pole::Climb": 18.0,
            "WallKick::Climb": 20.0,
            "TripleJumpWallKick::Climb": 18.0,
            "HiddenBlueCoin::Collect": 0.0,
            "BlueCoinSwitch::Press": 0.0,
            "BlueCoinSwitch::Pound": 0.0,
            "BlueCoinSwitch::Run": 0.0,
            "Object::Break": 0.0,
            "Coin::Collect": 0.0,
            "CoinFormation::Sweep": 0.0,
            "RedCoin::Next": 0.0,
            "RedCoin::Chain2": 0.0,
            "Mission::ReachRedCoinStar": 0.0,
            "Coins::ClusterTour": 0.0,
            "Coins::Reach100": 0.0,
            "Coins::Milestone": 0.0,
            "TwoStar::CoinRun": 0.0,
        }
        p.pop("progress", None)
    elif mode == "v101_top86":
        p["key_red_coins"] = False
        p["key_red_coin_mask"] = False
        p["key_coins"] = True
        p["coin_step"] = 1
        p["key_coin_pareto"] = True
        p["key_supply_sig"] = True
        p["directive_weights"] = {
            "Coins::Reach100": 55.0,
            "Coins::Milestone": 45.0,
            "Coins::ClusterTour": 45.0,
            "CoinFormation::Sweep": 50.0,
            "Coin::Collect": 50.0,
            "Object::Break": 45.0,
            "HiddenBlueCoin::Collect": 45.0,
            "BlueCoinSwitch::Press": 40.0,
            "BlueCoinSwitch::Pound": 40.0,
            "Platform::Board": 15.0,
            "Platform::Ride": 15.0,
            "WallKick::Climb": 12.0,
            "RedCoin::Next": 0.0,
            "RedCoin::Chain2": 0.0,
            "Mission::ReachRedCoinStar": 0.0,
            "Star::Collect": 0.0,
            "Mission::ReachStar": 0.0,
        }
        p.pop("progress", None)
    elif mode == "v101_drop_rc":
        p["key_red_coins"] = True
        p["key_red_coin_mask"] = True
        p["red_coin_star"] = 5
        p["key_coins"] = True
        p["coin_step"] = 2
        p["key_coin_pareto"] = True
        p["key_supply_sig"] = True
        p["directive_weights"] = {
            "RedCoin::Next": 55.0,
            "RedCoin::Chain2": 35.0,
            "Coins::Reach100": 35.0,
            "Coin::Collect": 25.0,
            "CoinFormation::Sweep": 25.0,
            "Mission::ReachRedCoinStar": 0.0,
            "Star::Collect": 0.0,
            "Mission::ReachStar": 0.0,
            "HiddenBlueCoin::Collect": 0.0,
        }
        p["directive_rules"] = [
            {
                "has_100c": True,
                "weights": {
                    "Star::Collect": 95.0,
                    "Mission::ReachRedCoinStar": 95.0,
                    "RedCoin::Next": 85.0,
                    "Coins::Reach100": 0.0,
                    "Coin::Collect": 0.0,
                    "Mission::ReachStar": 0.0,
                },
            }
        ]
        p.pop("progress", None)
    elif mode == "v101_finish95":
        p["key_red_coins"] = True
        p["key_red_coin_mask"] = True
        p["red_coin_star"] = 5
        p["key_coins"] = True
        p["coin_step"] = 1
        p["key_coin_pareto"] = True
        p["key_supply_sig"] = True
        p["directive_weights"] = {
            "Coins::Reach100": 55.0,
            "Coins::Milestone": 40.0,
            "Coins::ClusterTour": 40.0,
            "TwoStar::CoinRun": 45.0,
            "CoinFormation::Sweep": 45.0,
            "Coin::Collect": 45.0,
            "Object::Break": 35.0,
            "Platform::Board": 12.0,
            "Platform::Ride": 12.0,
            "WallKick::Climb": 12.0,
            "Star::Collect": 0.0,
            "Mission::ReachRedCoinStar": 0.0,
            "Mission::ReachStar": 0.0,
        }
        p["directive_rules"] = [
            {
                "has_100c": True,
                "weights": {
                    "Star::Collect": 95.0,
                    "Mission::ReachRedCoinStar": 95.0,
                    "Coins::Reach100": 0.0,
                    "Coin::Collect": 0.0,
                    "CoinFormation::Sweep": 0.0,
                    "Coins::ClusterTour": 0.0,
                    "Mission::ReachStar": 0.0,
                },
            }
        ]
        p.pop("progress", None)
    elif mode == "speedup":
        p["key_red_coins"] = (max_stars >= 97)
        p["key_red_coin_mask"] = (max_stars >= 97)
        p["key_coins"] = (max_stars >= 97)
        p["coin_step"] = 10
        p["key_coin_pareto"] = (max_stars >= 97)
        p["key_supply_sig"] = (max_stars >= 97)

    new_children.append(ttc_node)
    new_children.append({
        "kind": "Stage",
        "name": "Hub_Exit_62",
        "params": {
            "level": 6,
            "area": 2,
            "min_stars": max_stars,
            "max_stars": 120,
            "grid_log2": 9,
            "stage_bonus": 180,
        },
        "children": [],
    })
    # Also allow Hub_Entry_62 only when speeding up from v100!
    if mode == "speedup":
        new_children.insert(3, {
            "kind": "Stage",
            "name": "Hub_Entry_62",
            "params": {
                "level": 6,
                "area": 2,
                "min_stars": min_stars,
                "max_stars": min_stars,
                "grid_log2": 9,
                "stage_bonus": 20,
            },
            "children": [],
        })
    root["children"] = new_children
    json.dump(cfg, open(out_path, "w"), indent=2)


def run_atlas(atlas_path, out_dir, seconds, seed=None, load_m64=None, mode="explore", target_stars=96, trial_from=None):
    os.makedirs(out_dir, exist_ok=True)
    mins = max(0.25, seconds / 60.0)
    best_m64 = os.path.join(out_dir, "best.m64")
    cmd = [
        "nice", "-n", "10", ATLAS_SEARCH,
        atlas_path, f"{mins:.2f}", "1",
        "--mode", mode,
        "--out", out_dir,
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
        env["OSS_TRIAL_GOAL"] = f"stars:{target_stars}@6.2"
    t0 = time.time()
    r = subprocess.run(cmd, cwd=BASE, env=env, capture_output=True, text=True)
    dt = time.time() - t0
    print(f"  atlas_search ({mode}, {seconds}s) rc={r.returncode} dt={dt:.1f}s -> {os.path.basename(out_dir)}", flush=True)
    if r.returncode != 0:
        print("  STDERR:", (r.stderr or r.stdout)[-400:], flush=True)
    return r.returncode == 0


def harvest_stars_from_dir(jp_gen, hdr_jp, run_dir, tag_prefix):
    cells_path = os.path.join(run_dir, "cells.jsonl")
    if not os.path.exists(cells_path):
        return {}
    best_by_mask = {}
    with open(cells_path) as f:
        for line in f:
            try:
                c = json.loads(line)
            except Exception:
                continue
            kv = {(x[0], x[1]): x[2] for x in c.get("key", [])}
            st = kv.get((0, 2), 0)
            if st < 96:
                continue
            lv = kv.get((0, 0), 0) >> 8
            cs_h = kv.get((0, 8), 0)
            fr = c.get("frames", 9999999)
            if fr <= START_F:
                continue
            cid = c["id"]
            k = (st, lv == 6, cs_h)
            if k not in best_by_mask or fr < best_by_mask[k][0]:
                best_by_mask[k] = (fr, cid, st, lv)

    # Export top unique candidates (including best.m64!) and verify exact cs_ttc + clean L6A2 exit!
    env_a = dict(os.environ, OSS_ROM=jc.JP_ROM, RAYON_NUM_THREADS="1")
    cand_files = []
    best_direct = os.path.join(run_dir, "best.m64")
    if os.path.exists(best_direct):
        cand_files.append((96, best_direct))
    for fr, cid, st, lvl in sorted(best_by_mask.values())[:24]:
        tmp_m64 = os.path.join(run_dir, f"_exp_{cid}.m64")
        subprocess.run(
            ["nice", "-n", "10", ATLAS_AUDIT, "run", "--dir", run_dir, "--cell", str(cid), "--export-m64", tmp_m64],
            cwd=BASE, env=env_a, capture_output=True, text=True,
        )
        if os.path.exists(tmp_m64):
            cand_files.append((st, tmp_m64))

    found = {}  # visit_key -> (tot, m64_path, info)
    for st_hint, tmp_m64 in cand_files:
        _, pads = jc.load_m64(tmp_m64)
        g = jp_gen.create_game()
        sj = jc.FastState(g, jc.JP)
        # Replay from frame 0 to verify + finish clean L6A2 exit!
        l14_enter = None; l14_spd = None; exit_f = None; max_st = 95
        for i, p in enumerate(pads):
            prev_l, prev_a, prev_as = sj.level, sj.area, sj.act_select
            g.step_game(p)
            if sj.stars > max_st:
                max_st = sj.stars
            if i >= START_F and sj.level == 14 and sj.area == 1 and not sj.act_select and (prev_l != 14 or prev_a != 1 or prev_as):
                l14_enter = i + 1
                l14_spd = int(ctypes.c_int16.from_address(sj.base + jc.JP["gTTCSpeedSetting"]).value)
            if i >= START_F and exit_f is None and sj.level == 6 and sj.area == 2 and sj.stars >= max(96, st_hint) and not sj.in_save_menu():
                exit_f = i + 1
                break
        out_pads = list(pads[:exit_f]) if exit_f else list(pads)
        if exit_f is None and max_st >= 96:
            for _ in range(240):
                p = jc.save_menu_mash_pad(sj, out_pads[-1].button) if sj.in_save_menu() else GamePad(0, 0, 0)
                g.step_game(p)
                out_pads.append(p)
                if sj.level == 6 and sj.area == 2 and sj.stars >= max_st and not sj.in_save_menu():
                    exit_f = len(out_pads)
                    break
        if exit_f is None:
            continue
        sj.refresh_base()
        cs_ttc = sj.course_stars[13]
        gained = cs_ttc ^ 0x04
        tot = exit_f - START_F
        l14_dur = (exit_f - l14_enter) if l14_enter else None
        for vk, ref in US_REF.items():
            if gained == ref["bit"] and sj.stars == 95 + ref["req_st"]:
                if vk not in found or tot < found[vk][0]:
                    out_m64 = os.path.join(OUT_DIR, f"{vk}_{tag_prefix}.m64")
                    jc.save_m64(out_m64, hdr_jp, out_pads[:exit_f])
                    found[vk] = (tot, out_m64, {
                        "tot": tot, "delta_tot": tot - ref["us_tot"],
                        "l14_dur": l14_dur, "delta_l14": (l14_dur - ref["us_l14"]) if l14_dur else None,
                        "spd": l14_spd, "stars": sj.stars, "cs_ttc": hex(cs_ttc),
                        "exit_rng": hex(sj.rng),
                    })
                    print(f"    >>> HARVESTED {vk} ({tag_prefix}): tot={tot}f ({tot-ref['us_tot']:+d}f) l14={l14_dur}f spd={l14_spd} cs={hex(cs_ttc)} rng={hex(sj.rng)}", flush=True)
    return found


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else "singles"
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, _ = jc.load_m64(os.path.join(CHAIN_DIR, "v056.m64"))

    if action == "singles":
        # Explore FAST=1 (+22f hub!) and SLOW=0 (+99f hub!) and STOPPED=3 (+94f hub!) for S2 (and S1/S5/S4!)
        for tag, seed_fn, secs in [
            ("fast1", "_seed_fast1_act1.m64", 90),
            ("slow0", "_seed_slow0_act1.m64", 90),
            ("stopped3", "_seed_stopped3_act1.m64", 75),
        ]:
            wdir = os.path.join(OUT_DIR, f"_work_climb_{tag}")
            os.makedirs(wdir, exist_ok=True)
            ap = os.path.join(wdir, "atlas.json")
            make_ttc_atlas(ap, mode="climb", min_stars=95, max_stars=96)
            print(f"\n=== Explore climb ({tag}, {secs}s) ===", flush=True)
            run_atlas(ap, wdir, secs, seed=os.path.join(OUT_DIR, seed_fn), mode="explore")
            harvest_stars_from_dir(jp_gen, hdr_jp, wdir, tag)

    elif action == "solve_v101_from_94c":
        _, p94 = jc.load_m64(os.path.join(OUT_DIR, "_seed_v101_bestc_slow0.m64"))
        s_y6011 = os.path.join(OUT_DIR, "_seed_v101_y6011_86c_slow0.m64")
        jc.save_m64(s_y6011, hdr_jp, p94[:152700])
        for tag, spath, tfrom, secs in [
            ("v101_from_94c_y0", os.path.join(OUT_DIR, "_seed_v101_bestc_slow0.m64"), len(p94), 120),
            ("v101_from_86c_y6011", s_y6011, 152700, 120),
        ]:
            wdir = os.path.join(OUT_DIR, f"_work_{tag}")
            os.makedirs(wdir, exist_ok=True)
            ap = os.path.join(wdir, "atlas.json")
            make_ttc_atlas(ap, mode="v101_finish95", min_stars=95, max_stars=97)
            print(f"\n=== Explore {tag} ({secs}s, trial_from={tfrom}) ===", flush=True)
            run_atlas(ap, wdir, secs, seed=spath, mode="explore", target_stars=97, trial_from=tfrom)
            found = harvest_stars_from_dir(jp_gen, hdr_jp, wdir, "slow0_raw")
            if "v101" in found:
                print(">>> SOLVED V101 100c+S6 (95* -> 97*, cs_ttc=0x64)!! <<<", flush=True)
                break

    elif action == "s2_and_v101_clean":
        # 1. Solve V104 S2 from grounded (-1096, -19, -347) SLOW=0 (NO blue-coin distraction!)
        s2_seed = os.path.join(OUT_DIR, "_seed_v104_s2_grounded_slow0.m64")
        wdir_s2 = os.path.join(OUT_DIR, "_work_s2_clean_slow0")
        os.makedirs(wdir_s2, exist_ok=True)
        ap_s2 = os.path.join(wdir_s2, "atlas.json")
        make_ttc_atlas(ap_s2, mode="s2_local", min_stars=95, max_stars=96)
        print("\n=== [1/3] Explore V104 S2 from grounded y=-19 SLOW=0 (75s, NO blue coins!) ===", flush=True)
        run_atlas(ap_s2, wdir_s2, 75, seed=s2_seed, mode="explore", target_stars=96, trial_from=149887)
        harvest_stars_from_dir(jp_gen, hdr_jp, wdir_s2, "slow0_raw")

        # 2. Stage A for V101 100c+S6: grab 6+ more coins near top from 79c (79 -> 85+ coins, 0/8 rc!)
        c79_seed = os.path.join(OUT_DIR, "_seed_v101_82c_slow0.m64")
        wdir_a = os.path.join(OUT_DIR, "_work_v101_top86_slow0")
        os.makedirs(wdir_a, exist_ok=True)
        ap_a = os.path.join(wdir_a, "atlas.json")
        make_ttc_atlas(ap_a, mode="v101_top86", min_stars=95, max_stars=97)
        print("\n=== [2/3] V101 Stage A: 79c -> 85+c at top SLOW=0 (60s) ===", flush=True)
        run_atlas(ap_a, wdir_a, 60, seed=c79_seed, mode="explore", target_stars=97, trial_from=152378)
        # Find highest-coin cell in wdir_a with frames >= 152378!
        best_c = (0, None, None)
        with open(os.path.join(wdir_a, "cells.jsonl")) as f:
            for line in f:
                c = json.loads(line)
                if c["frames"] < 152378:
                    continue
                km = {(x[0], x[1]): x[2] for x in c["key"]}
                co = km.get((4, 9), 0)
                if co > best_c[0]:
                    best_c = (co, c["frames"], c["id"])
        print(f"  Stage A max coins cell: coins={best_c[0]} f={best_c[1]} cid={best_c[2]}", flush=True)
        if best_c[2] is not None and best_c[0] >= 84:
            seed_86 = os.path.join(OUT_DIR, "_seed_v101_86c_slow0.m64")
            env_a = dict(os.environ, OSS_ROM=jc.JP_ROM, RAYON_NUM_THREADS="1")
            subprocess.run(
                ["nice", "-n", "10", ATLAS_AUDIT, "run", "--dir", wdir_a, "--cell", str(best_c[2]), "--export-m64", seed_86],
                cwd=BASE, env=env_a, capture_output=True, text=True,
            )
            # 3. Stage B: drop down from 85+c and collect 8/8 Red Coins (+16c -> 100c star + S6!)
            wdir_b = os.path.join(OUT_DIR, "_work_v101_drop_rc_slow0")
            os.makedirs(wdir_b, exist_ok=True)
            ap_b = os.path.join(wdir_b, "atlas.json")
            make_ttc_atlas(ap_b, mode="v101_drop_rc", min_stars=95, max_stars=97)
            print(f"\n=== [3/3] V101 Stage B: {best_c[0]}c -> 8/8 RC -> 100c+S6 SLOW=0 (120s) ===", flush=True)
            run_atlas(ap_b, wdir_b, 120, seed=seed_86, mode="explore", target_stars=97, trial_from=best_c[1])
            harvest_stars_from_dir(jp_gen, hdr_jp, wdir_b, "slow0_raw")

    elif action == "finish_s2_v101":
        # 1. Solve V104 S2 from grounded (-1096, -19, -347) SLOW=0 (882u from S2!)
        s2_seed = os.path.join(OUT_DIR, "_seed_v104_s2_grounded_slow0.m64")
        wdir_s2 = os.path.join(OUT_DIR, "_work_s2_grounded_slow0")
        os.makedirs(wdir_s2, exist_ok=True)
        ap_s2 = os.path.join(wdir_s2, "atlas.json")
        make_ttc_atlas(ap_s2, mode="s2_local", min_stars=95, max_stars=96)
        print("\n=== Explore V104 S2 from grounded y=-19 SLOW=0 (75s) ===", flush=True)
        run_atlas(ap_s2, wdir_s2, 75, seed=s2_seed, mode="explore", target_stars=96, trial_from=149887)
        harvest_stars_from_dir(jp_gen, hdr_jp, wdir_s2, "slow0_raw")

        # 2. Finish V101 100c+S6 (95 -> 97*, cs_ttc=0x64) from grounded 95c + 8rc SLOW=0!
        v101_seed = os.path.join(OUT_DIR, "_seed_v101_grounded_slow0.m64")
        wdir_101 = os.path.join(OUT_DIR, "_work_v101_finish95_slow0")
        os.makedirs(wdir_101, exist_ok=True)
        ap_101 = os.path.join(wdir_101, "atlas.json")
        make_ttc_atlas(ap_101, mode="v101_finish95", min_stars=95, max_stars=97)
        print("\n=== Explore V101 100c+S6 from grounded 95c+8rc SLOW=0 (120s) ===", flush=True)
        run_atlas(ap_101, wdir_101, 120, seed=v101_seed, mode="explore", target_stars=97, trial_from=153693)
        harvest_stars_from_dir(jp_gen, hdr_jp, wdir_101, "slow0_raw")

    elif action == "s2_and_100c":
        # 1. Extract y=189 near-S2 seed from v102_s4_slow0_raw.m64 and solve V104 S2!
        _, s4_pads = jc.load_m64(os.path.join(OUT_DIR, "v102_s4_slow0_raw.m64"))
        s2_seed = os.path.join(OUT_DIR, "_seed_v104_s2_y189_slow0.m64")
        jc.save_m64(s2_seed, hdr_jp, s4_pads[:149850])
        wdir_s2 = os.path.join(OUT_DIR, "_work_s2_slow0")
        os.makedirs(wdir_s2, exist_ok=True)
        ap_s2 = os.path.join(wdir_s2, "atlas.json")
        make_ttc_atlas(ap_s2, mode="climb", min_stars=95, max_stars=96)
        print("\n=== Explore V104 S2 from y=189 SLOW=0 (75s) ===", flush=True)
        run_atlas(ap_s2, wdir_s2, 75, seed=s2_seed, mode="explore", target_stars=96, trial_from=149850)
        harvest_stars_from_dir(jp_gen, hdr_jp, wdir_s2, "slow0_raw")

        # 2. Solve V101 100c+S6 (95 -> 97*, cs_ttc=0x64) from 79-coin SLOW=0 seed!
        c79_seed = os.path.join(OUT_DIR, "_seed_v101_82c_slow0.m64")
        wdir_100 = os.path.join(OUT_DIR, "_work_100c_s6_slow0")
        os.makedirs(wdir_100, exist_ok=True)
        ap_100 = os.path.join(wdir_100, "atlas.json")
        make_ttc_atlas(ap_100, mode="100c_s6", min_stars=95, max_stars=97)
        print("\n=== Explore V101 100c+S6 from 79c SLOW=0 (180s) ===", flush=True)
        run_atlas(ap_100, wdir_100, 180, seed=c79_seed, mode="explore", target_stars=97, trial_from=152378)
        harvest_stars_from_dir(jp_gen, hdr_jp, wdir_100, "slow0_raw")

    elif action == "v101_100c":
        # Solve V101 100c+S6 (95 -> 97*, cs_ttc=0x64) on STOPPED=3 and SLOW=0!
        for tag, seed_fn, secs in [
            ("stopped3_100c", "_seed_stopped3_act1.m64", 180),
            ("slow0_100c", "_seed_slow0_act1.m64", 180),
        ]:
            wdir = os.path.join(OUT_DIR, f"_work_{tag}")
            os.makedirs(wdir, exist_ok=True)
            ap = os.path.join(wdir, "atlas.json")
            make_ttc_atlas(ap, mode="100c_s6", min_stars=95, max_stars=97)
            print(f"\n=== Explore 100c+S6 ({tag}, {secs}s) ===", flush=True)
            run_atlas(ap, wdir, secs, seed=os.path.join(OUT_DIR, seed_fn), mode="explore")
            harvest_stars_from_dir(jp_gen, hdr_jp, wdir, tag)

    elif action == "speedup":
        # Speed-polish target m64 files passed as argv[2:]
        targets = sys.argv[2:]
        for item in targets:
            vk, m64_path, secs_s = item.split(":")
            secs = int(secs_s)
            ref = US_REF[vk]
            wdir = os.path.join(OUT_DIR, f"_work_sp_{os.path.basename(m64_path).replace('.m64','')}")
            os.makedirs(wdir, exist_ok=True)
            ap = os.path.join(wdir, "atlas.json")
            make_ttc_atlas(ap, mode="speedup", min_stars=95, max_stars=95 + ref["req_st"])
            print(f"\n=== Speedup {os.path.basename(m64_path)} ({secs}s) ===", flush=True)
            run_atlas(ap, wdir, secs, load_m64=m64_path, mode="speedup")
            harvest_stars_from_dir(jp_gen, hdr_jp, wdir, os.path.basename(m64_path).replace(".m64", "") + "_sp")


if __name__ == "__main__":
    main()
