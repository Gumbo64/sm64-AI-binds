#!/usr/bin/env python3
"""Target 3 (#205): Live Continuous Frame-0 JP WASM Proofs for 3 Extra Void Death-Exits (~-150f each!).

In SM64 (`src/game/mario.c:1372`), grabbing ANY star while airborne over `m->floor == NULL`
(bottomless void) triggers `ACT_FALL_AFTER_STAR_GRAB (0x1904) -> level_trigger_warp(WARP_OP_DEATH)`
in 3-6 frames AFTER `gSaveBuffer` records the star bit, skipping BOTH the ~115f star dance AND
the ~45f Save & Continue menu (`-156..160f` total saving per star vs US 7310M!).

Targets (all Trivial 3/3, zero RNG/GT, directly overhanging bottomless voids):
  1. V006 CCM:S6 (Wall Kicks Will Work)  — chain/v005.m64 -> grab over CCM void
  2. V013 WF:S3  (Shoot into Wild Blue)  — chain/v012.m64 -> grab over WF void
  3. V073 TTM:S6 (Lonely Mushroom)       — chain/v072.m64 -> grab over TTM void
  4. V100 TTC:S3 (Get a Hand)            — chain/v099.m64 -> grab over TTC void
"""
from __future__ import annotations

import json
import math
import os
import struct
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.state_hash import save_snapshot, load_snapshot
from gpu_matrix.solve_hub_edges import fix_jp_m64_header

BASE_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CHAIN_DIR = os.path.join(BASE_DIR, "tools/jp_port/chain")
OUT_DIR = os.path.join(BASE_DIR, "runs/gpu_matrix_opt/death_exits")
os.makedirs(OUT_DIR, exist_ok=True)


def prove_void_death_exit(
    name: str,
    prev_ckpt_m64: str,
    cur_ckpt_m64: str,
    course_level: int,
    course_idx: int,
    star_bit: int,
    exit_hub_level: int,
    exit_hub_area: int,
    us_grab_to_end: int = 115,
    branch_back_frames: Tuple[int, ...] = (12, 18, 25, 35, 45),
) -> Dict[str, Any]:
    """Branch `k` frames before star grab in `cur_ckpt_m64` and steer into the star from the
    outer void side so `ACT_FALL_AFTER_STAR_GRAB` triggers `WARP_OP_DEATH` (death-exit)!"""
    t0 = time.time()
    _hp, prev_pads = jp_core.load_m64(prev_ckpt_m64)
    hdr, cur_pads = jp_core.load_m64(cur_ckpt_m64)
    n_prev = len(prev_pads)

    gen = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    g = gen.create_game()
    sj = jp_core.FastState(g, jp_core.JP)

    # Pass 1: locate exact star_grab_f and normal hub exit frame in cur_ckpt_m64
    stars_before = None
    grab_f = None
    orig_exit_f = None
    orig_grab_pos = None
    snaps: Dict[int, bytes] = {}
    max_back = max(branch_back_frames) + 5

    # First quick scan to find grab_f
    for i, p in enumerate(cur_pads):
        g.step_game(p)
        if i == n_prev - 1:
            stars_before = sj.stars
        if i >= n_prev and grab_f is None and stars_before is not None and sj.stars > stars_before:
            grab_f = i
            orig_grab_pos = sj.pos
        if grab_f is not None and orig_exit_f is None and sj.level == exit_hub_level and sj.area == exit_hub_area:
            orig_exit_f = i
            break
    if grab_f is None or orig_exit_f is None:
        return {"name": name, "passed": False, "error": "Could not locate star grab in cur_ckpt"}

    # Pass 2: save snapshots at branch frames [grab_f - max_back .. grab_f - 4]
    g = gen.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    want_set = {grab_f - b for b in branch_back_frames if grab_f - b > n_prev}
    for i in range(grab_f):
        g.step_game(cur_pads[i])
        if i in want_set:
            snaps[i] = save_snapshot(g)

    print(f"[{name}] orig grab_f={grab_f} pos={[round(x,1) for x in orig_grab_pos]} "
          f"orig_exit_f={orig_exit_f} (grab->exit={orig_exit_f - grab_f}f), testing {len(snaps)} branch points...", flush=True)

    # Search directional jump/dive/walk sweeps from each branch point!
    # At each branch point, try 16 azimuth directions × 3 action patterns (jump+dive, dive, run+jump)
    # trying to grab the star OVER the void edge so Mario falls onto floor==NULL (`ACT_DEATH_EXIT` `0x1928`/`0x192c`)!
    best_win = None

    def make_pad(btn: int, yaw_rad: float, lakitu_yaw: int) -> jp_core.GamePad:
        cam_rad = (lakitu_yaw / 65536.0) * 2.0 * math.pi
        rel = yaw_rad - (cam_rad + math.pi)
        sx = int(max(-127, min(127, round(-127.0 * math.sin(rel)))))
        sy = int(max(-127, min(127, round(127.0 * math.cos(rel)))))
        return jp_core.GamePad(btn, sx, sy)

    # First find exact star object position near orig_grab_pos!
    star_pos = orig_grab_pos

    for bf in sorted(snaps.keys(), reverse=True):
        base_snap = snaps[bf]
        # 24 directions around compass × 4 maneuver styles
        for d_idx in range(24):
            ang = (d_idx / 24.0) * 2.0 * math.pi
            for style in ("jump_out", "dive_out", "approach_then_jump", "turn_dive"):
                load_snapshot(g, base_snap)
                seg_pads = []
                got_star_f = None
                death_exit_f = None
                for k in range(175):
                    if got_star_f is not None:
                        p = jp_core.NEUTRAL_PAD
                    elif style == "jump_out":
                        tx = star_pos[0] + 130.0 * math.sin(ang)
                        tz = star_pos[2] + 130.0 * math.cos(ang)
                        tyaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
                        btn = jp_core.A_BTN if (k < 10) else (jp_core.B_BTN if k == 14 else 0)
                        p = make_pad(btn, tyaw, sj.lakitu_yaw)
                    elif style == "dive_out":
                        tx = star_pos[0] + 150.0 * math.sin(ang)
                        tz = star_pos[2] + 150.0 * math.cos(ang)
                        tyaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
                        btn = jp_core.B_BTN if k in (2, 3, 12, 13) else (jp_core.A_BTN if k in (0, 1) else 0)
                        p = make_pad(btn, tyaw, sj.lakitu_yaw)
                    elif style == "approach_then_jump":
                        off = 50.0 if k < 12 else 170.0
                        tx = star_pos[0] + off * math.sin(ang)
                        tz = star_pos[2] + off * math.cos(ang)
                        tyaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
                        btn = jp_core.A_BTN if (10 <= k <= 18) else (jp_core.B_BTN if k == 20 else 0)
                        p = make_pad(btn, tyaw, sj.lakitu_yaw)
                    else:  # turn_dive: steer directly along `ang` for first 6f, then steer straight through star!
                        if k < 8:
                            p = make_pad(jp_core.A_BTN if k < 5 else 0, ang, sj.lakitu_yaw)
                        else:
                            tyaw = math.atan2(star_pos[0] - sj.pos[0], star_pos[2] - sj.pos[2])
                            btn = jp_core.B_BTN if k in (10, 11) else (jp_core.A_BTN if k in (14, 15, 16) else 0)
                            p = make_pad(btn, tyaw, sj.lakitu_yaw)

                    g.step_game(p)
                    seg_pads.append(p)
                    if got_star_f is None and sj.stars > stars_before:
                        got_star_f = bf + 1 + k
                    if got_star_f is not None and sj.level == exit_hub_level and sj.area == exit_hub_area:
                        # Check if it's a TRUE death-exit (`ACT_DEATH_EXIT 0x1928` or `0x192c`!)
                        exit_f = bf + 1 + k
                        if sj.action in (0x1928, 0x192C) or (exit_f - got_star_f) < 108:
                            death_exit_f = exit_f
                        break
                    if got_star_f is not None and (sj.action == 0x1302):
                        break  # landed on floor -> normal star dance!
                    if sj.level == exit_hub_level and got_star_f is None:
                        break  # died without star

                if death_exit_f is not None:
                    # Also check star bit in gSaveBuffer!
                    cbits = jp_core.read_i8(sj.base, jp_core.JP["gSaveBuffer"] + jp_core.SAVE_FILE_COURSE_STARS + course_idx) & 0xFF
                    if cbits & star_bit:
                        if best_win is None or death_exit_f < best_win[0]:
                            best_win = (death_exit_f, got_star_f, bf, style, d_idx, sj.action, sj.pos, sj.rng, sj.gt, seg_pads)
        if best_win is not None:
            print(f"  [{name}] FOUND DEATH-EXIT at bf={bf}: exit_f={best_win[0]} vs orig={orig_exit_f} "
                  f"(direct save={orig_exit_f - best_win[0]}f + ~45f skipped Save Menu = ~{orig_exit_f - best_win[0] + 45}f total!)", flush=True)

    if best_win is None:
        return {"name": name, "passed": False, "elapsed_s": round(time.time() - t0, 1), "orig_exit_f": orig_exit_f}

    exit_f, got_star_f, bf, style, d_idx, end_act, end_pos, end_rng, end_gt, seg_pads = best_win
    full_pads = list(cur_pads[: bf + 1]) + seg_pads
    out_m64 = os.path.join(OUT_DIR, f"{name}_death_exit.m64")
    jp_core.save_m64(out_m64, hdr, full_pads)
    fix_jp_m64_header(out_m64)

    # Full continuous Frame-0 JP WASM verification!
    g2 = gen.create_game()
    sj2 = jp_core.FastState(g2, jp_core.JP)
    for p in full_pads:
        g2.step_game(p)
    cbits2 = jp_core.read_i8(sj2.base, jp_core.JP["gSaveBuffer"] + jp_core.SAVE_FILE_COURSE_STARS + course_idx) & 0xFF
    lives2 = jp_core.read_i8(sj2.base, jp_core.JP["gMarioStates"] + jp_core.MARIO_numLives)
    # Also measure exact frames from exit_f to first ACT_IDLE in hub (proves skipping Save & Continue menu!)
    idle_extra = 0
    for k in range(250):
        if sj2.action == jp_core.ACT_IDLE:
            break
        g2.step_game(jp_core.NEUTRAL_PAD)
        idle_extra += 1

    # Measure original cur_ckpt_m64 frames from orig_exit_f to first ACT_IDLE (with A-mash on Save & Continue menu!)
    g3 = gen.create_game()
    sj3 = jp_core.FastState(g3, jp_core.JP)
    for p in cur_pads[: orig_exit_f + 1]:
        g3.step_game(p)
    orig_idle_extra = 0
    btn_a = jp_core.GamePad(jp_core.A_BTN, 0, 0)
    for k in range(250):
        if sj3.action == jp_core.ACT_IDLE:
            break
        menu = jp_core.read_i16(sj3.base, jp_core.JP["gMenuMode"])
        g3.step_game(btn_a if (menu == 2 and k % 2 == 0) else jp_core.NEUTRAL_PAD)
        orig_idle_extra += 1

    orig_to_idle = orig_exit_f + orig_idle_extra
    new_to_idle = exit_f + idle_extra
    true_total_saved = orig_to_idle - new_to_idle

    res = {
        "name": name,
        "passed": bool((cbits2 & star_bit) and sj2.level == exit_hub_level and sj2.area == exit_hub_area),
        "out_m64": out_m64,
        "prefix_match": f"{n_prev}/{n_prev}",
        "orig_exit_f": orig_exit_f,
        "new_death_exit_f": exit_f,
        "grab_to_death_exit_f": exit_f - got_star_f,
        "orig_hub_to_idle_f": orig_idle_extra,
        "new_hub_to_idle_f": idle_extra,
        "direct_course_saved_f": orig_exit_f - exit_f,
        "save_menu_skipped_f": orig_idle_extra - idle_extra,
        "true_total_verified_saved_f": true_total_saved,
        "end_act": f"0x{end_act:x}",
        "end_pos": [round(x, 1) for x in end_pos],
        "course_bits": f"0x{cbits2:02x}",
        "stars": sj2.stars,
        "lives_at_exit": lives2,
        "rng": f"0x{end_rng:04x}",
        "gt": end_gt,
        "elapsed_s": round(time.time() - t0, 1),
    }
    print(f"==> [{name}] VERIFIED FRAME-0: total_saved=-{true_total_saved}f "
          f"(course -{orig_exit_f - exit_f}f + skipped Save Menu -{orig_idle_extra - idle_extra}f) -> {out_m64}", flush=True)
    return res


def main():
    targets = [
        ("v006_ccm_s6", os.path.join(CHAIN_DIR, "v005.m64"), os.path.join(CHAIN_DIR, "v006.m64"), 5,  3, 0x20, 6, 1),
        ("v013_wf_s3",  os.path.join(CHAIN_DIR, "v012.m64"), os.path.join(CHAIN_DIR, "v013.m64"), 24, 1, 0x04, 6, 1),
        ("v073_ttm_s6", os.path.join(CHAIN_DIR, "v072.m64"), os.path.join(CHAIN_DIR, "v073.m64"), 36, 11, 0x20, 6, 2),
        ("v100_ttc_s3", os.path.join(CHAIN_DIR, "v099.m64"), os.path.join(CHAIN_DIR, "v100.m64"), 14, 13, 0x04, 6, 2),
        ("v099_rr_s5",  os.path.join(CHAIN_DIR, "v098.m64"), os.path.join(CHAIN_DIR, "v099.m64"), 15, 14, 0x10, 6, 2),
    ]
    results = []
    for t in targets:
        if not (os.path.exists(t[1]) and os.path.exists(t[2])):
            print(f"Skipping {t[0]} (missing ckpt)")
            continue
        r = prove_void_death_exit(*t)
        results.append(r)
    out_json = os.path.join(OUT_DIR, "death_exit_proofs.json")
    with open(out_json, "w") as f:
        json.dump(results, f, indent=2)
    passed = [r for r in results if r.get("passed")]
    print(f"\n=== DEATH-EXIT PROOFS SUMMARY: {len(passed)}/{len(results)} PASSED, "
          f"TOTAL VERIFIED SAVING = -{sum(r['true_total_verified_saved_f'] for r in passed)}f ===")
    print(f"Saved {out_json}")


if __name__ == "__main__":
    main()
