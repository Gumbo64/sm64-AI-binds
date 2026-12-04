#!/usr/bin/env python3
"""Run 1-thread nice -n 10 --mode speedup --load-m64 polish on all 5 verified TTC visits (V101..V105),
strictly preserving the 145,950f chain/v100.m64 prefix and exact cs_ttc star mask.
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
CHAIN_DIR = os.path.join(BASE, "tools/jp_port/chain")
OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_exact")
START_F = 145950


def make_speedup_atlas(out_path, target_stars, is_100c=False):
    cfg = json.load(open(ATLAS_SRC))
    root = cfg["atlas"]
    kept = []
    for ch in root["children"]:
        if ch["name"] in ("Busy", "Dialog", "SaveMenu", "ActSelect"):
            kept.append(copy.deepcopy(ch))
        elif ch["name"] == "Course_TTC":
            c = copy.deepcopy(ch)
            p = c["params"]
            p["min_stars"] = 95
            p["max_stars"] = target_stars
            p["key_ttc_speed"] = True
            p["key_red_coins"] = is_100c
            p["key_red_coin_mask"] = is_100c
            p["key_coins"] = is_100c
            p["coin_step"] = 5
            p["key_coin_pareto"] = is_100c
            p["key_supply_sig"] = is_100c
            p["grid_log2"] = 8
            p["y_grid_log2"] = 8
            c["children"] = [
                x for x in c.get("children", [])
                if x["name"] in ("TTCBLJLens", "TTCBlueSwitch", "TTCStar", "TTCThwompNear", "TTCPoleNear")
            ]
            kept.append(c)
    kept.append({
        "kind": "Stage",
        "name": "Hub_Entry_62",
        "params": {"level": 6, "area": 2, "min_stars": 95, "max_stars": 95, "grid_log2": 9, "stage_bonus": 20},
        "children": [],
    })
    kept.append({
        "kind": "Stage",
        "name": "Hub_Exit_62",
        "params": {"level": 6, "area": 2, "min_stars": target_stars, "max_stars": 120, "grid_log2": 9, "stage_bonus": 180},
        "children": [],
    })
    root["children"] = kept
    json.dump(cfg, open(out_path, "w"), indent=2)


def verify_and_trim(jp_gen, v100_pads, hdr_jp, cand_path, target_stars, target_mask, expected_spd):
    if not os.path.exists(cand_path):
        return None
    _, pads = jc.load_m64(cand_path)
    if len(pads) < START_F:
        return None
    # Verify bit-for-bit prefix match vs chain/v100.m64!
    for a, b in zip(pads[:START_F], v100_pads):
        if (a.button, a.stick_x, a.stick_y) != (b.button, b.stick_x, b.stick_y):
            return None
    g = jp_gen.create_game()
    sj = jc.FastState(g, jc.JP)
    l14_e = None; spd = None; exit_f = None; max_c = 0
    for i, p in enumerate(pads):
        pl, pa, pas = sj.level, sj.area, sj.act_select
        g.step_game(p)
        if i >= START_F:
            if sj.level == 14 and sj.area == 1 and not sj.act_select and (pl != 14 or pa != 1 or pas):
                l14_e = i + 1
                spd = int(ctypes.c_int16.from_address(sj.base + jc.JP["gTTCSpeedSetting"]).value)
            if sj.level == 14 and sj.coins > max_c:
                max_c = sj.coins
            if exit_f is None and sj.level == 6 and sj.area == 2 and sj.stars == target_stars and not sj.in_save_menu():
                exit_f = i + 1
                break
    out_pads = list(pads[:exit_f]) if exit_f else list(pads)
    if exit_f is None and sj.stars == target_stars:
        for _ in range(220):
            p = jc.save_menu_mash_pad(sj, out_pads[-1].button) if sj.in_save_menu() else GamePad(0, 0, 0)
            g.step_game(p)
            out_pads.append(p)
            if sj.level == 6 and sj.area == 2 and sj.stars == target_stars and not sj.in_save_menu():
                exit_f = len(out_pads)
                break
    if exit_f is None:
        return None
    sj.refresh_base()
    cs_ttc = sj.course_stars[13]
    if sj.stars != target_stars or cs_ttc != target_mask or spd != expected_spd:
        return None
    if target_stars == 97 and max_c < 100:
        return None
    return {
        "pads": out_pads[:exit_f],
        "tot": exit_f - START_F,
        "l14_e": l14_e,
        "l14_dur": (exit_f - l14_e) if l14_e else None,
        "spd": spd,
        "stars": sj.stars,
        "cs_ttc": hex(cs_ttc),
        "exit_rng": hex(sj.rng),
        "max_c": max_c,
    }


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, _ = jc.load_m64(os.path.join(CHAIN_DIR, "v056.m64"))
    _, v100 = jc.load_m64(os.path.join(CHAIN_DIR, "v100.m64"))

    JOBS = [
        ("v103_s1",      "v103_s1_stopped3_raw.m64",  "v103_s1_stopped3_opt.m64",  96, 0x05, 3, 589,  90),
        ("v104_s2",      "v104_s2_slow0_raw.m64",     "v104_s2_slow0_opt.m64",     96, 0x06, 0, 602,  120),
        ("v105_s5",      "v105_s5_slow0_raw.m64",     "v105_s5_slow0_opt.m64",     96, 0x14, 0, 631,  150),
        ("v102_s4",      "v102_s4_slow0_raw.m64",     "v102_s4_slow0_opt.m64",     96, 0x0c, 0, 713,  180),
        ("v101_100c_s6", "v101_slow0_raw.m64",        "v101_100c_s6_slow0_opt.m64", 97, 0x64, 0, 1738, 180),
    ]

    for tag, raw_fn, opt_fn, t_st, t_mask, spd, us_tot, secs in JOBS:
        raw_path = os.path.join(OUT_DIR, raw_fn)
        opt_path = os.path.join(OUT_DIR, opt_fn)
        base_info = verify_and_trim(jp_gen, v100, hdr_jp, raw_path, t_st, t_mask, spd)
        assert base_info is not None, f"Baseline failed verification: {raw_fn}"
        l14_e = base_info["l14_e"]
        print(f"\n=== [{tag}] BASE tot={base_info['tot']}f (l14={base_info['l14_dur']}f, vs US {us_tot}f: {base_info['tot']-us_tot:+d}f) -> speedup {secs}s ===", flush=True)

        wdir = os.path.join(OUT_DIR, f"_work_sp_{tag}")
        os.makedirs(wdir, exist_ok=True)
        ap = os.path.join(wdir, "atlas.json")
        make_speedup_atlas(ap, t_st, is_100c=(t_st == 97))
        exp_m64 = os.path.join(wdir, "fastest.m64")
        env = dict(os.environ)
        env["RAYON_NUM_THREADS"] = "1"
        env["OSS_MAX_SAVE_MB"] = "512"
        env["OSS_SAVE_BUDGET_MB"] = "512"
        env["OSS_ROM"] = jc.JP_ROM
        env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
        env["OSS_TRIAL_FROM"] = str(l14_e)
        env["OSS_TRIAL_GOAL"] = f"stars:{t_st}@6.2"

        t0 = time.time()
        r = subprocess.run(
            [
                "nice", "-n", "10", ATLAS_SEARCH,
                ap, f"{secs/60.0:.2f}", "1",
                "--mode", "speedup",
                "--load-m64", raw_path,
                "--out", wdir,
                "--export-m64", exp_m64,
            ],
            cwd=BASE, env=env, capture_output=True, text=True,
        )
        dt = time.time() - t0
        print(f"  speedup rc={r.returncode} dt={dt:.1f}s", flush=True)

        best_info = base_info
        for cf in [exp_m64, os.path.join(wdir, "best.m64"), os.path.join(wdir, "route.m64")]:
            ci = verify_and_trim(jp_gen, v100, hdr_jp, cf, t_st, t_mask, spd)
            if ci is not None and ci["tot"] < best_info["tot"]:
                best_info = ci

        jc.save_m64(opt_path, hdr_jp, best_info["pads"])
        saved = base_info["tot"] - best_info["tot"]
        print(
            f"  >>> RESULT [{tag}]: {base_info['tot']}f -> {best_info['tot']}f (SAVED {saved}f!! vs US {us_tot}f: {best_info['tot']-us_tot:+d}f) "
            f"l14={best_info['l14_dur']}f spd={best_info['spd']} cs={best_info['cs_ttc']} rng={best_info['exit_rng']}",
            flush=True,
        )


if __name__ == "__main__":
    main()
