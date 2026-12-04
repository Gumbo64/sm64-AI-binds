#!/usr/bin/env python3
"""Finish the final 2 hub-matrix edges (`1f_jrb_to_2f_ttm` and `2f_sl_to_3f_stairs`),
polish both with `atlas_search --mode speedup` (1T nice -n 10), verify Frame-0 JP WASM,
and update `runs/hub_matrix/scout-3/edges.json` to 14/14!"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import time
from typing import List, Tuple

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/tas120_explore/scouts/scout-3")
import jp_core
from sm64_binds.Sm64Game import GamePad
import solve_hub_matrix_scout3 as shms
import seed_done_edges as sde

BASE_DIR = shms.BASE_DIR
ATLAS_BIN = shms.ATLAS_BIN
JP_ROM = shms.JP_ROM
OUT_ROOT = shms.OUT_ROOT
CHAIN_DIR = shms.CHAIN_DIR


def build_jrb_to_2f_ttm_seed(out_m64: str) -> Tuple[bool, str]:
    """Walk from v066 JRB exit -> LEFT Key 2 door (-1100,512,-1074) -> identical L6A2 spawn
    (-1100,512,3321) as v068.m64 -> splice v068's exact 2F climb into TTM (36.1)!"""
    seed_m64 = os.path.join(CHAIN_DIR, "v066.m64")
    v068_m64 = os.path.join(CHAIN_DIR, "v068.m64")
    _, seed_pads = jp_core.load_m64(seed_m64)
    _, v068_pads = jp_core.load_m64(v068_m64)

    gen = jp_core.SM64GameGenerator.from_file(JP_ROM)
    # First locate exact first L6A2 frame in v068 and exact TTM 36.1 arrival
    g68 = gen.create_game()
    sj68 = jp_core.FastState(g68, jp_core.JP)
    v68_a2 = None
    v68_ttm = None
    for i, p in enumerate(v068_pads):
        g68.step_game(p)
        if i >= 122641 and v68_a2 is None and sj68.level == 6 and sj68.area == 2:
            v68_a2 = i
        if v68_a2 is not None and sj68.level == 36 and sj68.area == 1:
            v68_ttm = i
            break
    print(f"  v068 L6A2={v68_a2}, TTM 36.1={v68_ttm} (delta={v68_ttm - v68_a2}f)", flush=True)

    # Walk v066 -> LEFT Key 2 door (-1100, 512, -1074)!
    g = gen.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in seed_pads:
        g.step_game(p)

    wps = [
        (2800.0, -229.0, 200.0, "walk"),
        (1310.0, -229.0, 80.0, "door"),
        (720.0, -229.0, 140.0, "door"),
        (-1023.0, 850.0, 70.0, "door"),     # dead center bottom of stairs
        (-1023.0, -650.0, 70.0, "door"),    # dead center top of stairs (y=512)
        (-1140.0, -840.0, 50.0, "door"),    # shift left to LEFT Key 2 door (-1100,512,-1074)!
        (-1140.0, -1350.0, 120.0, "door"),  # through LEFT Key 2 door -> (-1100,512,3321)!
    ]
    wp_idx = 0
    extra: List[GamePad] = []
    reached_a2 = False
    for t in range(1200):
        if sj.level == 6 and sj.area == 2:
            print(f"  jrb->L6A2 at dt={t} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:08x} yaw={sj.lakitu_yaw}", flush=True)
            reached_a2 = True
            break
        if sj.action == 0x00001327 or sj.dialog != -1:
            p = GamePad(sde.BTN_A if (t % 2 == 0) else 0, 0, 0)
            g.step_game(p)
            extra.append(p)
            continue
        while wp_idx < len(wps) - 1:
            tx, tz, tol, _ = wps[wp_idx]
            if math.hypot(sj.pos[0] - tx, sj.pos[2] - tz) <= tol:
                wp_idx += 1
            else:
                break
        tx, tz, _, mode = wps[wp_idx]
        btn = 0
        if mode == "walk":
            if t % 35 == 10:
                btn = sde.BTN_Z
            elif t % 35 == 11:
                btn = sde.BTN_Z | sde.BTN_A
        p = sde.steer_pad(sj, tx, tz, btn=btn, mag=80.0)
        g.step_game(p)
        extra.append(p)

    if not reached_a2:
        return False, f"did not reach L6A2 (pos={sj.pos})"

    # Splice v068's L6A2 -> TTM (36.1) tail directly!
    tail_pads = v068_pads[v68_a2 + 1 : v68_ttm + 15]
    for p in tail_pads:
        g.step_game(p)
        extra.append(p)
        if sj.level == 36 and sj.area == 1:
            for _ in range(2):
                p0 = GamePad(0, 0, 0)
                g.step_game(p0)
                extra.append(p0)
            sde.write_m64_from_seed(seed_m64, extra, out_m64)
            return True, f"reached 36.1 in {len(extra)-2}f"
    return False, f"spliced v068 tail ended at L{sj.level}A{sj.area} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})"


def build_sl_to_3f_stairs_seed(out_m64: str) -> Tuple[bool, str]:
    """Walk v086 SL -> 50* Star Door -> 3F Clock Room -> (-1493, 2253, 7224) -> climb onto 3F RR ledge!
    Uses the exact 3F wall-kick/climb from v094 or short focused explore from (-1493, 2253, 7224)."""
    seed_m64 = os.path.join(CHAIN_DIR, "v086.m64")
    v094_m64 = os.path.join(CHAIN_DIR, "v094.m64")
    _, seed_pads = jp_core.load_m64(seed_m64)
    _, v094_pads = jp_core.load_m64(v094_m64)

    gen = jp_core.SM64GameGenerator.from_file(JP_ROM)
    # First check if v094 enters 3F via 50* door cleanly — find exact 50* door post-exit frame in v094!
    g94 = gen.create_game()
    sj94 = jp_core.FastState(g94, jp_core.JP)
    v94_door = None
    v94_rr = None
    for i, p in enumerate(v094_pads):
        g94.step_game(p)
        if i >= 141243 and v94_door is None and sj94.level == 6 and sj94.area == 2 and sj94.pos[1] >= 2240 and sj94.pos[2] >= 5000:
            v94_door = (i, [round(x, 1) for x in sj94.pos], sj94.action, sj94.lakitu_yaw)
        if i >= 141243 and sj94.level == 15 and sj94.area == 1:
            v94_rr = i
            break
    print(f"  v094 3F_entry={v94_door}, RR 15.1={v94_rr}", flush=True)

    # Walk v086 SL -> 50* Star Door -> 3F platform -> (-1485, 2253, 7200) -> stop & test v094 climb OR climb!
    g = gen.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in seed_pads:
        g.step_game(p)

    # First walk cleanly into 3F Clock Room and up the east/center ramp OR straight to (-1493, 2253, 7224)!
    # Note: in SM64 3F Clock Room, walking to (-1480, 2253, 7210) puts Mario right at the v094 launch spot!
    wps = [
        (2700.0, 1200.0, 220.0, "walk"),
        (1950.0, 1828.0, 120.0, "door"),
        (1300.0, 1828.0, 160.0, "door"),
        (400.0, 1450.0, 180.0, "door"),
        (-204.0, 1700.0, 140.0, "door"),
        (-204.0, 4200.0, 180.0, "door"),
        (-204.0, 4550.0, 100.0, "door"),
        (-204.0, 5150.0, 160.0, "door"),
        (-1025.0, 7200.0, 180.0, "door"),
        (-1480.0, 7200.0, 60.0, "door"),
    ]
    wp_idx = 0
    extra: List[GamePad] = []
    reached_launch = False
    for t in range(1500):
        if wp_idx == len(wps) - 1 and math.hypot(sj.pos[0] - (-1480.0), sj.pos[2] - 7200.0) <= 65.0 and sj.pos[1] >= 2240.0:
            reached_launch = True
            print(f"  sl->3F launch at dt={t} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:08x} yaw={sj.lakitu_yaw}", flush=True)
            break
        if sj.action == 0x00001327 or sj.dialog != -1:
            p = GamePad(sde.BTN_A if (t % 2 == 0) else 0, 0, 0)
            g.step_game(p)
            extra.append(p)
            continue
        while wp_idx < len(wps) - 1:
            tx, tz, tol, _ = wps[wp_idx]
            if math.hypot(sj.pos[0] - tx, sj.pos[2] - tz) <= tol:
                wp_idx += 1
            else:
                break
        tx, tz, _, mode = wps[wp_idx]
        btn = 0
        if mode == "walk":
            if t % 35 == 10:
                btn = sde.BTN_Z
            elif t % 35 == 11:
                btn = sde.BTN_Z | sde.BTN_A
        p = sde.steer_pad(sj, tx, tz, btn=btn, mag=80.0)
        g.step_game(p)
        extra.append(p)

    if not reached_launch:
        return False, f"did not reach 3F launch (wp={wp_idx} pos={sj.pos})"

    # Record v094's per-frame lakitu_yaw from 141848..end_idx so our world-angle match is EXACT!
    end_idx = (v94_rr + 15) if v94_rr is not None else min(len(v094_pads), 142150)
    g94b = gen.create_game()
    sj94b = jp_core.FastState(g94b, jp_core.JP)
    v94_yaws: List[int] = []
    for i in range(end_idx):
        if i >= 141849:
            v94_yaws.append(sj94b.lakitu_yaw)
        g94b.step_game(v094_pads[i])
    print(f"  v094@141849 yaw={v94_yaws[0]} len={len(v94_yaws)}", flush=True)

    # Walk precisely onto (-1476, 2253, 7207) and settle to idle for 10f
    for _ in range(15):
        if math.hypot(sj.pos[0] - (-1476.0), sj.pos[2] - 7207.0) > 15.0:
            p0 = sde.steer_pad(sj, -1476.0, 7207.0, btn=0, mag=40.0)
        else:
            p0 = GamePad(0, 0, 0)
        g.step_game(p0)
        extra.append(p0)
    for _ in range(12):
        p0 = GamePad(0, 0, 0)
        g.step_game(p0)
        extra.append(p0)

    for k, p in enumerate(v094_pads[141849:end_idx]):
        if sj.level == 15 and sj.area == 2:
            rp = GamePad(sde.BTN_A if (k % 2 == 0) else 0, 0, 0)
        elif sj.level == 6 and sj.area == 2 and (p.stick_x != 0 or p.stick_y != 0):
            mag = math.hypot(p.stick_x, p.stick_y)
            theta_world = math.atan2(float(p.stick_x), float(-p.stick_y)) + v94_yaws[k] * (math.pi / 32768.0)
            theta_local = theta_world - sj.lakitu_yaw * (math.pi / 32768.0)
            nx = int(round(mag * math.sin(theta_local)))
            ny = int(round(-mag * math.cos(theta_local)))
            rp = GamePad(p.button, max(-127, min(127, nx)), max(-127, min(127, ny)))
        else:
            rp = p
        g.step_game(rp)
        extra.append(rp)
        if sj.level == 15 and sj.area == 1:
            for _ in range(2):
                p0 = GamePad(0, 0, 0)
                g.step_game(p0)
                extra.append(p0)
            sde.write_m64_from_seed(seed_m64, extra, out_m64)
            return True, f"reached 15.1 in {len(extra)-2}f"
    # If we hit Act Select L15A2 right at the end of v094 slice, mash A for 100 more frames!
    for k in range(100):
        rp = GamePad(sde.BTN_A if (k % 2 == 0) else 0, 0, 0)
        g.step_game(rp)
        extra.append(rp)
        if sj.level == 15 and sj.area == 1:
            for _ in range(2):
                p0 = GamePad(0, 0, 0)
                g.step_game(p0)
                extra.append(p0)
            sde.write_m64_from_seed(seed_m64, extra, out_m64)
            return True, f"reached 15.1 in {len(extra)-2}f"

    # Even if rotated replay slightly missed RR, write the 3F launch seed so we can inspect where it got!
    sde.write_m64_from_seed(seed_m64, extra, out_m64)
    return False, f"v094 rotated tail ended at L{sj.level}A{sj.area} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})"


def run_speedup_and_save(edge_name: str, seed_reach_m64: str, speedup_min: float = 0.65) -> None:
    spec = {s["name"]: s for s in shms.ALL_SPECS}[edge_name]
    out_dir = os.path.join(OUT_ROOT, edge_name)
    os.makedirs(out_dir, exist_ok=True)
    atlas_path = os.path.join(out_dir, "atlas.json")
    speed_dir = os.path.join(out_dir, "speedup_run")
    if os.path.exists(speed_dir):
        shutil.rmtree(speed_dir)
    best_m64 = os.path.join(out_dir, "best.m64")
    flat_m64 = os.path.join(OUT_ROOT, f"{edge_name}.m64")

    dst_lv = spec["dst_level"]
    dst_ar = spec.get("dst_area", 1)
    v_raw = shms.verify_edge_frame0(seed_reach_m64, spec["seed_m64"], dst_lv, dst_ar)
    print(f"  [raw verify] {edge_name}: passed={v_raw['passed']} dur={v_raw['dst_state']['edge_frames_to_course'] if v_raw['dst_state'] else None}f", flush=True)
    if not v_raw["passed"]:
        return

    atlas = shms.make_hub_edge_atlas(spec)
    with open(atlas_path, "w") as f:
        json.dump(atlas, f, indent=2)

    n_seed = v_raw["seed_frames"]
    hit_f = v_raw["dst_state"]["frame"]
    env_sp = os.environ.copy()
    env_sp["RAYON_NUM_THREADS"] = "1"
    env_sp["OSS_SAVE_BUDGET_MB"] = "256"
    env_sp["OSS_TRIAL_GOAL"] = f"zone:{dst_lv}.{dst_ar}"
    env_sp["OSS_TRIAL_FROM"] = str(n_seed)
    env_sp["OSS_SPEED_FROM"] = str(n_seed)
    env_sp["OSS_SPEED_TO"] = str(hit_f + 5)
    env_sp["OSS_CORRIDOR"] = "0"
    env_sp["OSS_SPEED_EXPLORE"] = "0.35"
    env_sp["OBRRT_PAINTING_FAST"] = "1"
    env_sp["OBRRT_FAST_MODAL"] = "1"

    t1 = time.time()
    subprocess.run([
        "nice", "-n", "10", ATLAS_BIN,
        atlas_path, str(speedup_min), "101",
        "--mode", "speedup",
        "--rom", JP_ROM,
        "--load-m64", seed_reach_m64,
        "--out", speed_dir,
        "--export-m64", best_m64,
    ], env=env_sp, capture_output=True, text=True)
    sp_sec = round(time.time() - t1, 1)

    chosen_src = seed_reach_m64
    v_best = v_raw
    if os.path.exists(best_m64):
        shms.fix_jp_m64_header(best_m64)
        v_sp = shms.verify_edge_frame0(best_m64, spec["seed_m64"], dst_lv, dst_ar)
        if v_sp["reached"] and v_sp["dst_state"]["frame"] < v_raw["dst_state"]["frame"]:
            chosen_src = best_m64
            v_best = v_sp

    final_frames = v_best["dst_state"]["frame"] + 2
    tmp_trim = os.path.join(out_dir, "_trimmed.m64")
    if not v_best["pref_ok"]:
        shms.trim_m64(chosen_src, tmp_trim, final_frames, exact_seed_path=spec["seed_m64"])
        v_ex = shms.verify_edge_frame0(tmp_trim, spec["seed_m64"], dst_lv, dst_ar)
        if v_ex["passed"]:
            shms.trim_m64(tmp_trim, best_m64, v_ex["dst_state"]["frame"] + 2)
            os.remove(tmp_trim)
        else:
            shms.trim_m64(seed_reach_m64, best_m64, v_raw["dst_state"]["frame"] + 2)
            os.remove(tmp_trim)
    else:
        shms.trim_m64(chosen_src, tmp_trim, final_frames)
        shutil.move(tmp_trim, best_m64)
    shutil.copy2(best_m64, flat_m64)

    v_final = shms.verify_edge_frame0(flat_m64, spec["seed_m64"], dst_lv, dst_ar)
    ds = v_final["dst_state"]
    meta = {
        "edge_name": edge_name,
        "batch": spec["batch"],
        "from_checkpoint_m64": os.path.relpath(spec["seed_m64"], BASE_DIR),
        "best_m64": os.path.relpath(flat_m64, BASE_DIR),
        "best_m64_subdir": os.path.relpath(best_m64, BASE_DIR),
        "target_zone": f"{dst_lv}.{dst_ar}",
        "verified": v_final["passed"],
        "pref_ok": v_final["pref_ok"],
        "prefix_match": v_final["prefix_match"],
        "crc": v_final["crc"],
        "country": v_final["country"],
        "start_f": n_seed,
        "end_f": ds["frame"] if ds else None,
        "dur_f": ds["edge_frames_to_course"] if ds else None,
        "explore_frames_to_course": v_raw["dst_state"]["edge_frames_to_course"],
        "best_frames_to_course": ds["edge_frames_to_course"] if ds else None,
        "best_frames_to_act_select": ds["edge_frames_to_act_select"] if ds else None,
        "speedup_saved_f": v_raw["dst_state"]["edge_frames_to_course"] - ds["edge_frames_to_course"] if ds else 0,
        "start_stars": v_final["start_stars"],
        "start_pos": v_final["start_pos"],
        "end_pos": ds["pos"] if ds else None,
        "end_act": f"0x{ds['act']:x}" if ds else None,
        "rng": ds["rng"] if ds else None,
        "gt": ds["gt"] if ds else None,
        "ttc_speed": ds["ttc_speed"] if ds else None,
        "speedup_sec": sp_sec,
        "method": "waypoint+tail_splice+speedup",
    }
    with open(os.path.join(out_dir, "meta.json"), "w") as f:
        json.dump(meta, f, indent=2)
    by_name = shms.load_existing_edges()
    by_name[edge_name] = meta
    shms.save_edges(by_name)
    print(
        f"[DONE] {edge_name}: verified={meta['verified']} raw={meta['explore_frames_to_course']}f -> best={meta['best_frames_to_course']}f "
        f"(act_sel={meta['best_frames_to_act_select']}f, saved={meta['speedup_saved_f']}f, pref={meta['prefix_match']}, rng={meta['rng']})",
        flush=True,
    )


if __name__ == "__main__":
    seed_only = "--seed-only" in sys.argv
    for nm, fn in [
        ("1f_jrb_to_2f_ttm", build_jrb_to_2f_ttm_seed),
        ("2f_sl_to_3f_stairs", build_sl_to_3f_stairs_seed),
    ]:
        out_dir = os.path.join(OUT_ROOT, nm)
        os.makedirs(out_dir, exist_ok=True)
        sm64 = os.path.join(out_dir, "spliced_seed.m64")
        print(f"=== Building {nm} ===", flush=True)
        ok, msg = fn(sm64)
        print(f"  => ok={ok} ({msg})", flush=True)
        if ok and not seed_only:
            run_speedup_and_save(nm, sm64, speedup_min=0.65)
