#!/usr/bin/env python3
"""Complete initial verified solutions for the 5 remaining #195 hub edges:
  1. bsmt_ssl_to_lll  (v058 -> hallway -> jump up to LLL painting [-1382,-1126,-3942] -> L22A1)
  2. bsmt_lll_to_hmc  (v052 -> jump up stairs to HMC door [1229,-1074,-2582] -> HMC pool -> L7A1)
  3. 3f_ttc_to_rr     (_seed_3f_ttc_to_rr -> Drop-1 --guide-m64 7310M [112800..112990] -> L15A1)
  4. 3f_rr_to_wmotr   (_seed_3f_rr_to_wmotr -> Drop-1 --guide-m64 chain/v106 [dt=195..272] -> L31A1)
  5. 3f_wmotr_to_rr   (_seed_3f_wmotr_to_rr -> Drop-1 --guide-m64 7310M [112800..112990] -> L15A1)
"""
import copy
import json
import math
import os
import shutil
import subprocess
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/tas120-explorer"))
import jp_core as jc
import solve_hub_matrix as hm
from sm64_binds import SM64GameGenerator, GamePad

ATLAS_BIN = hm.ATLAS_BIN
CHAIN_DIR = hm.CHAIN_DIR
OUT_ROOT = hm.OUT_ROOT


def w2s(cam_yaw, dx, dz, mag=127.0):
    cam_rad = (cam_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
    n = math.hypot(dx, dz)
    if n < 1e-6:
        return 0, 0
    ux, uz = dx / n, dz / n
    c, s = math.cos(cam_rad), math.sin(cam_rad)
    return (
        max(-127, min(127, int(round(mag * (ux * c - uz * s))))),
        max(-127, min(127, int(round(mag * (-ux * s - uz * c))))),
    )


def clear_save_menu(g, sj, pads):
    for _ in range(190):
        if sj.action == 0x0C400201 and not sj.in_save_menu():
            return
        p = jc.save_menu_mash_pad(sj, pads[-1].button if pads else 0) if sj.in_save_menu() else GamePad(0, 0, 0)
        g.step_game(p)
        pads.append(p)


def walk_wp(g, sj, pads, waypoints, target_L, target_A, jump_every=0, max_per_wp=150):
    for wi, (tx, tz, tol) in enumerate(waypoints):
        is_last = (wi == len(waypoints) - 1)
        for k in range(max_per_wp):
            if sj.level == target_L and sj.area == target_A:
                return True
            if sj.level == target_L and sj.act_select:
                p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
                g.step_game(p); pads.append(p)
                continue
            if sj.level == target_L or sj.action in (0x1300, 0x1320, 0x1321):
                p = GamePad(0, 0, 0)
                g.step_game(p); pads.append(p)
                continue
            dx, dz = tx - sj.pos[0], tz - sj.pos[2]
            d = math.hypot(dx, dz)
            if not is_last and d <= tol:
                break
            sx, sy = w2s(sj.lakitu_yaw, dx, dz, 127.0)
            btn = 0x8000 if (jump_every and sj.action == 0x04000440 and (k % jump_every == 0)) else 0
            p = GamePad(btn, sx, sy)
            g.step_game(p); pads.append(p)
    for k in range(160):
        if sj.level == target_L and sj.area == target_A:
            return True
        p = GamePad(0x8000 if (sj.level == target_L and sj.act_select and k % 2 == 0) else 0, 0, 0)
        g.step_game(p); pads.append(p)
    return sj.level == target_L and sj.area == target_A


def explore_guided(jp_gen, hdr_jp, edge, start_m64, seed_m64, hub_facet, course_facet, target_L, target_A, extra_w, guide_m64, guide_rom, g_from, g_to, mins=0.80):
    _, pre_pads = jc.load_m64(os.path.join(CHAIN_DIR, start_m64))
    _, seed_pads = jc.load_m64(seed_m64)
    start_f = len(pre_pads)
    seed_f = len(seed_pads)
    start_stars, _, _, _ = hm.get_checkpoint_state(jp_gen, pre_pads)

    work = os.path.join(OUT_ROOT, f"_work_g_{edge}")
    if os.path.exists(work):
        shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    atlas_path = os.path.join(work, "atlas.json")
    best_m64 = os.path.join(work, "best.m64")
    hm.make_edge_atlas(atlas_path, hub_facet, course_facet, start_stars, extra_w)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_TRIAL_FROM"] = str(seed_f)
    env["OSS_TRIAL_GOAL"] = f"zone:{target_L}.{target_A}"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_path, f"{mins:.2f}", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", work,
        "--export-m64", best_m64,
    ]
    if guide_m64:
        cmd += ["--guide-m64", guide_m64, "--guide-rom", guide_rom, "--guide-from", str(g_from), "--guide-to", str(g_to)]

    t0 = time.time()
    proc = subprocess.run(cmd, cwd=BASE, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if not os.path.exists(best_m64):
        print(f"  [{edge}] NO best.m64 ({time.time()-t0:.1f}s)\n" + "\n".join(proc.stdout.splitlines()[-8:]), flush=True)
        return False
    _, raw = jc.load_m64(best_m64)
    trimmed, end_f = hm.trim_to_target(jp_gen, raw, start_f, target_L, target_A)
    if trimmed is None:
        print(f"  [{edge}] MISS L{target_L}A{target_A} raw={len(raw)} ({time.time()-t0:.1f}s)\n" + "\n".join(proc.stdout.splitlines()[-6:]), flush=True)
        return False
    out_m64 = os.path.join(OUT_ROOT, f"{edge}.m64")
    jc.save_m64(out_m64, hdr_jp, trimmed)
    ok, info = hm.verify_edge_frame0(jp_gen, pre_pads, out_m64, target_L, target_A, is_ttc=(target_L == 14))
    shutil.rmtree(work, ignore_errors=True)
    print(f"  [{edge}] SOLVED & VERIFIED: ok={ok} dur={info['dur_f']}f zone={info['end_zone']} pos={info['end_pos']} ({time.time()-t0:.1f}s)", flush=True)
    return ok


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, _ = jc.load_m64(os.path.join(CHAIN_DIR, "v056.m64"))
    _, v105 = jc.load_m64(os.path.join(CHAIN_DIR, "v105.m64"))

    # 1. bsmt_ssl_to_lll: walk from v058 to [-1400, -1279, -3277] -> explore 0.40m into LLL (only 650u away!)
    _, v058 = jc.load_m64(os.path.join(CHAIN_DIR, "v058.m64"))
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    pads = list(v058)
    for p in pads: g.step_game(p)
    clear_save_menu(g, sj, pads)
    ok = walk_wp(g, sj, pads, [(-2850, -1950, 120), (-2650, -2780, 140), (-1450, -3100, 140), (-1382, -4020, 60)], 22, 1, jump_every=12, max_per_wp=130)
    if ok:
        out_m64 = os.path.join(OUT_ROOT, "bsmt_ssl_to_lll.m64")
        jc.save_m64(out_m64, hdr_jp, pads)
        vok, info = hm.verify_edge_frame0(jp_gen, v058, out_m64, 22, 1)
        print(f"[bsmt_ssl_to_lll] PURE PYTHON SOLVED: ok={vok} dur={info['dur_f']}f zone={info['end_zone']}", flush=True)
    else:
        s_path = os.path.join(OUT_ROOT, "_seed_bsmt_ssl_to_lll.m64")
        jc.save_m64(s_path, hdr_jp, pads[:len(v058) + 330])
        explore_guided(jp_gen, hdr_jp, "bsmt_ssl_to_lll", "v058.m64", s_path, "Basement_33to74", "Course_LLL", 22, 1, hm.W_BSMT_PAINT, None, None, 0, 0, mins=0.50)

    # 2. bsmt_lll_to_hmc: walk from v052 right up to HMC hallway [646, -1074, -2653], then explore 0.60m through HMC door -> L7A1!
    _, v052 = jc.load_m64(os.path.join(CHAIN_DIR, "v052.m64"))
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    pads = list(v052)
    for p in pads: g.step_game(p)
    clear_save_menu(g, sj, pads)
    walk_wp(g, sj, pads, [(-640, -3145, 160), (0, -2650, 150), (650, -2650, 140)], 7, 1, jump_every=14, max_per_wp=110)
    s_hmc = os.path.join(OUT_ROOT, "_seed_bsmt_lll_to_hmc.m64")
    jc.save_m64(s_hmc, hdr_jp, pads)
    print(f"[_seed_bsmt_lll_to_hmc] dt={len(pads)-len(v052)}f pos={[round(x,1) for x in sj.pos]}", flush=True)
    explore_guided(jp_gen, hdr_jp, "bsmt_lll_to_hmc", "v052.m64", s_hmc, "Basement_33to74", "Course_HMC", 7, 1, hm.W_BSMT_HMC, None, None, 0, 0, mins=0.75)

    # 3. 3f_ttc_to_rr: from _seed_3f_ttc_to_rr.m64 ([-1489, 2253, 7107]) + --guide-m64 7310M [112800..113030] -> L15A1!
    explore_guided(
        jp_gen, hdr_jp, "3f_ttc_to_rr", "v100.m64",
        os.path.join(OUT_ROOT, "_seed_3f_ttc_to_rr.m64"),
        "Upstairs_74to118", "Course_RR", 15, 1, hm.W_RR,
        jc.US_M64, jc.US_ROM, 112800, 113030, mins=0.80,
    )

    # 4. 3f_rr_to_wmotr: from _seed_3f_rr_to_wmotr.m64 ([1005, 2253, 6304]) + --guide-m64 chain/v106.m64 -> L31A1!
    explore_guided(
        jp_gen, hdr_jp, "3f_rr_to_wmotr", "v097.m64",
        os.path.join(OUT_ROOT, "_seed_3f_rr_to_wmotr.m64"),
        "Upstairs_74to118", "Course_WMotR", 31, 1, hm.W_WMOTR,
        os.path.join(CHAIN_DIR, "v106.m64"), jc.JP_ROM, len(v105) + 195, len(v105) + 275, mins=0.80,
    )

    # 5. 3f_wmotr_to_rr: from _seed_3f_wmotr_to_rr.m64 ([-1531, 2253, 6992]) + --guide-m64 7310M [112800..113030] -> L15A1!
    explore_guided(
        jp_gen, hdr_jp, "3f_wmotr_to_rr", "v106.m64",
        os.path.join(OUT_ROOT, "_seed_3f_wmotr_to_rr.m64"),
        "Upstairs_74to118", "Course_RR", 15, 1, hm.W_RR,
        jc.US_M64, jc.US_ROM, 112800, 113030, mins=0.80,
    )


if __name__ == "__main__":
    main()
