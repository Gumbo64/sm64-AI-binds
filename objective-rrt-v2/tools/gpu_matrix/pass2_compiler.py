#!/usr/bin/env python3
"""Continuous Frame-0 Pass-2 Chain Compiler (`#233`).

Wires together:
  1. `MultiSolutionPortfolioDP` (`tools/gpu_matrix/visit_portfolio.json`, `#211`/`#212`)
  2. Exact `tools/jp_port/chain/` reference boundary & star-mask oracle
  3. Live continuous JP WASM (`baserom.jp.z64`) splicing engine:
       - Attempt A: Direct verified scout `.m64` slice replay
       - Attempt B: Micro hub-wait / dust shift (`1..12f`) to land inside a wide-basin variant's passing RNG!
       - Attempt C: Automatic `#211` Pareto portfolio fallback (e.g. `opt3 -> opt2 -> opt1 -> rng_free`)
       - Attempt D: Live `jp_core.LockstepSession` re-lock against US `7310M`
       - Attempt E (optional `--guide-m64`): Drop-1 `atlas_search --mode speedup --guide-m64` bridge
  4. Independent continuous Frame-0 JP WASM verification + JP `0x400` header (`0x4eaa3d0e`/`0x004a`).

Usage:
  python tools/gpu_matrix/pass2_compiler.py --milestone 1
"""
from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.dp_stitcher import MultiSolutionPortfolioDP
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from gpu_matrix.state_hash import save_snapshot, load_snapshot

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CHAIN = os.path.join(ROOT, "tools/jp_port/chain")
PORTFOLIO_PATH = os.path.join(ROOT, "tools/gpu_matrix/visit_portfolio.json")
OUT_DIR = os.path.join(ROOT, "runs/pass2_compile")
os.makedirs(OUT_DIR, exist_ok=True)


def read_save_stars_bytes(sj) -> bytes:
    """Read the 25-byte course+castle star bitmask block from gSaveBuffer.
    Masks course star bytes [1..15] with 0x7F so bit 7 (cannon-opened flag) never causes false rejections!"""
    base_addr = sj.base + jp_core.JP["gSaveBuffer"] + jp_core.SAVE_FILE_COURSE_STARS - 1
    raw = bytearray(ctypes.string_at(base_addr, 25))
    for i in range(1, 16):
        raw[i] &= 0x7F
    return bytes(raw)


def star_mask_superset(cur: bytes, req: bytes) -> bool:
    return all((cur[i] & req[i]) == req[i] for i in range(len(req)))


def extract_chain_specs(gen_jp, v_start: int, v_end: int) -> Dict[int, Dict[str, Any]]:
    """Extract exact boundary frames, star masks, and exit states from `chain/v{i}.m64` in one fast pass."""
    specs: Dict[int, Dict[str, Any]] = {}
    rt = json.load(open(jp_core.ROUTE_JSON))

    # Replay the single longest chain file `chain/v{v_end}.m64` ONCE to capture EVERY intermediate boundary!
    end_m64 = os.path.join(CHAIN, f"v{v_end:03d}.m64")
    hdr, full_pads = jp_core.load_m64(end_m64)

    ckpt_lens: Dict[int, int] = {}
    for i in range(v_start, v_end + 1):
        p = os.path.join(CHAIN, f"v{i:03d}.m64")
        if os.path.exists(p):
            ckpt_lens[i] = (os.path.getsize(p) - 1024) // 4

    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)

    # Map frame_idx -> list of visits ending at that frame
    by_len: Dict[int, List[int]] = {}
    for i, ln in ckpt_lens.items():
        by_len.setdefault(ln, []).append(i)

    prev_len = 0
    if v_start > 0:
        prev_m64 = os.path.join(CHAIN, f"v{v_start - 1:03d}.m64")
        if os.path.exists(prev_m64):
            prev_len = (os.path.getsize(prev_m64) - 1024) // 4
            for f0 in range(prev_len):
                g.step_game(full_pads[f0])
    prev_mask = read_save_stars_bytes(sj)
    prev_stars = int(sj.stars)
    cur_ctrl_ref: Optional[int] = None
    seg_start_lv = int(sj.level)

    max_len = len(full_pads)
    for f in range(prev_len, max_len):
        rel_f = f - prev_len
        if cur_ctrl_ref is None and rel_f > 5 and sj.level == seg_start_lv and not sj.busy() and sj.action not in (0x1926, 0x192b, 0x1928, 0x192c, 0x1327):
            cur_ctrl_ref = rel_f
        g.step_game(full_pads[f])
        cur_f = f + 1
        if cur_f in by_len:
            cur_mask = read_save_stars_bytes(sj)
            cur_stars = int(sj.stars)
            for vi in sorted(by_len[cur_f]):
                v_rt = rt["visits"][vi]
                us_prev = rt["visits"][vi - 1]["exit_frame"] if vi > 0 else 0
                us_dur = v_rt["exit_frame"] - us_prev
                specs[vi] = {
                    "v": vi,
                    "vid": f"V{vi:03d}",
                    "chain_prev_len": prev_len,
                    "chain_end_len": cur_f,
                    "chain_dur": cur_f - prev_len,
                    "ctrl_ref": cur_ctrl_ref,
                    "us_entry": v_rt["entry_frame"],
                    "us_exit": v_rt["exit_frame"],
                    "us_dur": us_dur,
                    "req_mask": cur_mask,
                    "delta_mask": bytes(cur_mask[k] & (~prev_mask[k] & 0xFF) for k in range(len(cur_mask))),
                    "target_stars": cur_stars,
                    "stars_added": cur_stars - prev_stars,
                    "exit_lv": int(sj.level),
                    "exit_area": int(sj.area),
                    "exit_pos": tuple(float(x) for x in sj.pos),
                    "exit_act": int(sj.action),
                    "exit_rng": int(sj.rng),
                    "chain_slice": list(full_pads[prev_len:cur_f]),
                }
                prev_len = cur_f
                prev_mask = cur_mask
                prev_stars = cur_stars
                cur_ctrl_ref = None
                seg_start_lv = int(sj.level)

    return specs, hdr


def verify_slice_on_state(
    g,
    sj,
    snap_start: bytes,
    pads_slice: List[jp_core.GamePad],
    spec: Dict[str, Any],
    pre_pads: Optional[List[jp_core.GamePad]] = None,
) -> Tuple[bool, List[jp_core.GamePad], Dict[str, Any]]:
    """Replay `pre_pads + pads_slice` from `snap_start` and verify exact star mask + hub exit!"""
    load_snapshot(g, snap_start)
    out: List[jp_core.GamePad] = []
    try:
        if pre_pads:
            for p in pre_pads:
                g.step_game(p)
                out.append(p)
        for p in pads_slice:
            g.step_game(p)
            out.append(p)
    except Exception as e:
        return False, [], {"error": str(e)}

    # Allow up to +12 neutral frames if exit warp lands slightly later
    def is_ok() -> bool:
        if sj.level != spec["exit_lv"] or sj.area != spec["exit_area"]:
            return False
        cur_m = read_save_stars_bytes(sj)
        if not star_mask_superset(cur_m, spec["delta_mask"]):
            return False
        dx = sj.pos[0] - spec["exit_pos"][0]
        dz = sj.pos[2] - spec["exit_pos"][2]
        if (dx * dx + dz * dz) ** 0.5 > 650.0 and spec["v"] != 0:
            return False
        return True

    if not is_ok():
        # If star mask is already collected (e.g. atlas_search stopped at star grab!), finish the ~120f star dance cleanly!
        max_pad = 140 if star_mask_superset(read_save_stars_bytes(sj), spec["delta_mask"]) else 16
        for _ in range(max_pad):
            g.step_game(jp_core.NEUTRAL_PAD)
            out.append(jp_core.NEUTRAL_PAD)
            if is_ok():
                break

    if not is_ok():
        return False, [], {
            "lv": sj.level,
            "ar": sj.area,
            "stars": sj.stars,
            "pos": [round(x, 1) for x in sj.pos],
            "act": hex(sj.action),
        }

    return True, out, {
        "dur_f": len(out),
        "stars": int(sj.stars),
        "lv": int(sj.level),
        "ar": int(sj.area),
        "pos": [round(x, 1) for x in sj.pos],
        "act": f"0x{sj.action:x}",
        "rng": f"0x{sj.rng:04x}",
        "gt": int(sj.gt),
    }


def find_slice_landmarks(g, sj, snap_start: bytes, cpads: List[jp_core.GamePad]) -> Tuple[Optional[int], Optional[int], Optional[int]]:
    """Locate `(ctrl_idx, act_sel_idx, course_entry_idx)` inside `cpads` when played from `snap_start`.
    Works on ALL courses & TASes (catches first non-busy frame even when TAS skips ACT_IDLE straight to ACT_WALKING!)."""
    load_snapshot(g, snap_start)
    ctrl_idx = None
    act_sel_idx = None
    course_entry_idx = None
    start_lv = int(sj.level)
    for i, p in enumerate(cpads):
        if ctrl_idx is None and sj.level == start_lv and i > 20 and not sj.busy() and sj.action not in (0x1926, 0x192b, 0x1928, 0x192c, 0x1327):
            ctrl_idx = i
        if act_sel_idx is None and sj.level != start_lv:
            timer = jp_core.read_i16(sj.base, jp_core.JP["sActSelectorMenuTimer"])
            if timer >= 10:
                act_sel_idx = i
        if course_entry_idx is None and sj.level != start_lv and sj.action == 0x1924:
            course_entry_idx = i
            break
        g.step_game(p)
    return ctrl_idx, act_sel_idx, course_entry_idx


def try_shifted_slice(
    g,
    sj,
    snap_start: bytes,
    cpads: List[jp_core.GamePad],
    spec: Dict[str, Any],
    max_wait: int = 64,
) -> Tuple[bool, str, List[jp_core.GamePad], Dict[str, Any]]:
    """Attempt B:
    0. Align exact `actionTimer` at hub landing (`+/- 1..4f` neutral pad/trim at frame 0) -> fixes 1-frame opt exit diffs!
    1. Insert zero-displacement Ground Pound (+80 RNG) / Jump (+4..8 RNG) / micro-wait at first controllable hub frame (`ctrl_idx`)!
    2. Insert 1..max_wait neutral frames at Act-Select (`sActSelectorMenuTimer >= 16`) -> fixes ANY periodic GT-coupled visit!"""
    shifts: List[Tuple[str, List[jp_core.GamePad]]] = []

    # 0. Exact boundary actionTimer alignment (+/- 1..4f at frame 0 — zero RNG/GT cost, fixes 1f opt exit offsets like V027->V028!)
    for pad_n in (1, 2, 3, 4):
        shifts.append((f"align_+{pad_n}f", [jp_core.NEUTRAL_PAD] * pad_n + cpads))
    for trim_n in (1, 2, 3, 4):
        if len(cpads) > trim_n + 20:
            shifts.append((f"align_-{trim_n}f", cpads[trim_n:]))

    # Test boundary alignments FIRST (instant!)
    for lbl, mod_pads in shifts:
        ok, out_p, meta = verify_slice_on_state(g, sj, snap_start, mod_pads, spec)
        if ok:
            return True, lbl, out_p, meta

    # Fast cap proportional to slice length so long 100c visits (V019 15k f, V027 6.5k f) finish in <2s instead of 3m!
    load_snapshot(g, snap_start)
    start_lv = int(sj.level)
    is_long = len(cpads) > 3000
    w_ctrl_max = (12 if start_lv == 26 else 4) if is_long else (18 if start_lv == 26 else 12)
    w_as_max = 6 if is_long else min(max_wait, 32)
    bases = [("", cpads), ("a+1_", [jp_core.NEUTRAL_PAD] + cpads)] if is_long else [("", cpads), ("a+1_", [jp_core.NEUTRAL_PAD] + cpads)]

    for base_lbl, base_pads in bases:
        ctrl_idx, act_sel_idx, _ = find_slice_landmarks(g, sj, snap_start, base_pads)
        sub_shifts: List[Tuple[str, List[jp_core.GamePad]]] = []
        if ctrl_idx is not None:
            for w in range(1, w_ctrl_max + 1):
                sub_shifts.append((f"{base_lbl}ctrl_w{w}f", base_pads[:ctrl_idx] + [jp_core.NEUTRAL_PAD] * w + base_pads[ctrl_idx:]))
        if act_sel_idx is not None:
            for w in range(1, w_as_max + 1):
                sub_shifts.append((f"{base_lbl}as_w{w}f", base_pads[:act_sel_idx] + [jp_core.NEUTRAL_PAD] * w + base_pads[act_sel_idx:]))
        for lbl, mod_pads in sub_shifts:
            ok, out_p, meta = verify_slice_on_state(g, sj, snap_start, mod_pads, spec)
            if ok:
                return True, lbl, out_p, meta
    return False, "", [], {}


def try_hub_gp_reenter(
    g,
    sj,
    snap_start: bytes,
    cpads: List[jp_core.GamePad],
    spec: Dict[str, Any],
) -> Tuple[bool, str, List[jp_core.GamePad], Dict[str, Any]]:
    """Attempt B2: Execute clean Ground Pounds (+80 RNG ticks each) either:
      (a) at `ctrl_idx` for direct same-room paintings/warps (`dn <= 1600`, e.g. BoB, WF, CCM, Courtyard Boo Cage), OR
      (b) right before a multi-room warp door (`dn > 1600`, e.g. `L6A1 -> L26A1` Courtyard door on V023!)
          where the destination level resets `(pos, yaw, lakitu_yaw)` on frame 0!
    Then steer straight into the auto-detected painting/door until `(target_lv, target_ar)` loads
    and replay `cpads[as_start:]` verbatim from exact frame 0!"""
    load_snapshot(g, snap_start)
    start_lv = int(sj.level)
    ctrl_idx = None
    as_start = None
    target_lv = None
    target_ar = None
    last_hub_pos = None
    door_pos = None
    hub_traj: List[Tuple[int, float, float]] = []
    for i, p in enumerate(cpads):
        if ctrl_idx is None and sj.level == start_lv and i > 20 and not sj.busy() and sj.action not in (0x1926, 0x192b, 0x1928, 0x192c, 0x1327):
            ctrl_idx = i
        if sj.level == start_lv:
            door_pos = (float(sj.pos[0]), float(sj.pos[2]))
            if sj.action not in (0x1300, 0x1321, 0x1322):
                last_hub_pos = (float(sj.pos[0]), float(sj.pos[2]))
                hub_traj.append((i, float(sj.pos[0]), float(sj.pos[2])))
        if as_start is None and sj.level != start_lv:
            as_start = i
            target_lv = int(sj.level)
            target_ar = int(sj.area)
            break
        g.step_game(p)
    if ctrl_idx is None or as_start is None or last_hub_pos is None:
        return False, "", [], {}

    def steer_to(tx_: float, tz_: float, btn: int = 0) -> jp_core.GamePad:
        yaw = math.atan2(tx_ - sj.pos[0], tz_ - sj.pos[2])
        cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * math.pi
        rel = yaw - (cam_rad + math.pi)
        return jp_core.GamePad(
            btn,
            int(max(-127, min(127, round(-127.0 * math.sin(rel))))),
            int(max(-127, min(127, round(127.0 * math.cos(rel))))),
        )

    load_snapshot(g, snap_start)
    for p in cpads[:ctrl_idx]:
        g.step_game(p)
    cx, cz = float(sj.pos[0]), float(sj.pos[2])
    dx, dz = last_hub_pos[0] - cx, last_hub_pos[1] - cz
    dn = math.hypot(dx, dz) or 1.0

    # Multi-room warp-door mode (`dn > 1600`, e.g. L6A1 Lobby -> L26A1 Courtyard door):
    # Back up ~1450u before exact `door_pos` along the recorded trajectory, brake cleanly, GP, then walk straight through!
    if dn > 1600.0 and door_pos is not None:
        stop_idx = None
        brake_pos = None
        for idx_t, xt, zt in reversed(hub_traj):
            d_door = math.hypot(door_pos[0] - xt, door_pos[1] - zt)
            if d_door >= 1650.0:
                stop_idx = idx_t
                brake_pos = (xt, zt)
                break
        if stop_idx is None or brake_pos is None:
            return False, "", [], {}
        tx, tz = door_pos[0], door_pos[1]
        for ngp in range(0, 7):
            load_snapshot(g, snap_start)
            out: List[jp_core.GamePad] = []
            for p in cpads[:stop_idx]:
                g.step_game(p); out.append(p)
            # Brake gently back toward brake_pos so momentum never clips the door early!
            for _ in range(40):
                if sj.action == jp_core.ACT_IDLE or sj.level != start_lv:
                    break
                p = steer_to(brake_pos[0], brake_pos[1], 0)
                g.step_game(p); out.append(p)
            for _ in range(15):
                if sj.action == jp_core.ACT_IDLE or sj.level != start_lv:
                    break
                g.step_game(jp_core.NEUTRAL_PAD); out.append(jp_core.NEUTRAL_PAD)
            if sj.level != start_lv:
                continue
            for _ in range(ngp):
                for k in range(56):
                    p = jp_core.GamePad(jp_core.A_BTN, 0, 0) if k < 4 else (jp_core.GamePad(0x2000, 0, 0) if k in (7, 8) else jp_core.NEUTRAL_PAD)
                    g.step_game(p); out.append(p)
                    if k >= 22 and sj.action == jp_core.ACT_IDLE:
                        break
            for k in range(200):
                if sj.level == target_lv and sj.area == target_ar:
                    break
                # Align to hallway center before charging the door
                mid_x = tx
                mid_z = (brake_pos[1] + tz) * 0.5
                use_mid = (abs(sj.pos[0] - tx) > 150.0 and math.hypot(sj.pos[0] - tx, sj.pos[2] - tz) > 800.0)
                p = steer_to(mid_x if use_mid else tx, mid_z if use_mid else tz, 0)
                g.step_game(p); out.append(p)
            if not (sj.level == target_lv and sj.area == target_ar):
                continue
            for off in (as_start, max(0, as_start - 1)):
                ok, full_out, meta = verify_slice_on_state(g, sj, snap_start, out + cpads[off:], spec)
                if ok:
                    return True, f"door_gp{ngp}", full_out, meta
        return False, "", [], {}

    # Direct same-room painting/warp mode (`dn <= 1600`):
    tx, tz = last_hub_pos[0] + 400.0 * (dx / dn), last_hub_pos[1] + 400.0 * (dz / dn)
    need_jump = (start_lv == 6 and target_lv != 26)
    for ngp in range(1, 7):
        load_snapshot(g, snap_start)
        out = []
        for p in cpads[:ctrl_idx]:
            g.step_game(p); out.append(p)
        # Execute `ngp` clean Ground Pounds (z at k=7..8, returns cleanly to ACT_IDLE!)
        for _ in range(ngp):
            for k in range(56):
                p = jp_core.GamePad(jp_core.A_BTN, 0, 0) if k < 4 else (jp_core.GamePad(0x2000, 0, 0) if k in (7, 8) else jp_core.NEUTRAL_PAD)
                g.step_game(p); out.append(p)
                if k >= 22 and sj.action == jp_core.ACT_IDLE:
                    break
        # Walk & (if painting) jump straight into painting/warp until target_lv loads!
        for k in range(160):
            if sj.level == target_lv and sj.area == target_ar:
                break
            d_rem = math.hypot(last_hub_pos[0] - sj.pos[0], last_hub_pos[1] - sj.pos[2])
            btn = jp_core.A_BTN if (need_jump and d_rem < 350.0 and k % 16 < 5) else 0
            p = steer_to(tx, tz, btn)
            g.step_game(p); out.append(p)
        if not (sj.level == target_lv and sj.area == target_ar):
            continue
        # Replay cpads[as_start:] verbatim from exact target_lv load frame 0!
        for off in (as_start, max(0, as_start - 1)):
            ok, full_out, meta = verify_slice_on_state(g, sj, snap_start, out + cpads[off:], spec)
            if ok:
                return True, f"hub_gp{ngp}", full_out, meta
    return False, "", [], {}


def try_jp_pd_track(
    gen_jp,
    g_live,
    s_live,
    snap_live_start: bytes,
    ref_full_m64: str,
    ref_prev_len: int,
    spec: Dict[str, Any],
) -> Tuple[bool, str, List[jp_core.GamePad], Dict[str, Any]]:
    """Attempt C: JP-to-JP PD Trajectory Tracking against verified reference `.m64` on `baserom.jp.z64`!
    Pulls any small upstream (rng, gt) drift right back onto the reference 3D trajectory."""
    _, ref_pads = jp_core.load_m64(ref_full_m64)
    ref_slice = ref_pads[ref_prev_len:]
    g_ref = gen_jp.create_game()
    s_ref = jp_core.FastState(g_ref, jp_core.JP)
    for p in ref_pads[:ref_prev_len]:
        g_ref.step_game(p)
    snap_ref0 = save_snapshot(g_ref)

    start_lv = None
    load_snapshot(g_live, snap_live_start)
    start_lv = int(s_live.level)

    for kp in (0.30, 0.55, 0.90):
        load_snapshot(g_ref, snap_ref0)
        load_snapshot(g_live, snap_live_start)
        out: List[jp_core.GamePad] = []
        r_idx = 0
        n_ref = len(ref_slice)
        max_steps = n_ref + 90
        ok_found = False

        for step in range(max_steps):
            # Sync reference index gently when one side is in dialog/time_stop while the other isn't
            if r_idx < n_ref:
                p_ref = ref_slice[r_idx]
            else:
                p_ref = jp_core.GamePad(jp_core.A_BTN if (step % 2 == 0) else 0, 0, 0)

            in_course = (s_live.level != start_lv and s_live.area == 1)
            if in_course and not s_live.busy() and s_ref.level == s_live.level and s_ref.area == s_live.area:
                dx = s_ref.pos[0] - s_live.pos[0]
                dz = s_ref.pos[2] - s_live.pos[2]
                dist = math.hypot(dx, dz)
                if dist > 1.5 and dist < 1500.0:
                    cam_rad = (s_live.lakitu_yaw / 65536.0) * 2.0 * math.pi
                    yaw = math.atan2(dx, dz)
                    rel = yaw - (cam_rad + math.pi)
                    mag = min(127.0, dist * kp)
                    csx = -mag * math.sin(rel)
                    csy =  mag * math.cos(rel)
                    sx = int(max(-127, min(127, round(p_ref.stick_x + csx))))
                    sy = int(max(-127, min(127, round(p_ref.stick_y + csy))))
                    pl = jp_core.GamePad(p_ref.button, sx, sy)
                else:
                    pl = p_ref
            elif s_live.time_stop != 0 and s_live.dialog != -1:
                pl = jp_core.GamePad(jp_core.A_BTN if (step % 2 == 0) else jp_core.B_BTN, 0, 0)
            else:
                pl = p_ref

            try:
                g_live.step_game(pl)
            except Exception:
                break
            out.append(pl)

            # Advance reference unless live is currently paused in dialog while ref isn't
            live_in_dlg = (s_live.time_stop != 0 and s_live.dialog != -1)
            ref_in_dlg = (s_ref.time_stop != 0 and s_ref.dialog != -1)
            if r_idx < n_ref and not (live_in_dlg and not ref_in_dlg):
                g_ref.step_game(p_ref)
                r_idx += 1

            cur_m = read_save_stars_bytes(s_live)
            if (
                s_live.level == spec["exit_lv"]
                and s_live.area == spec["exit_area"]
                and star_mask_superset(cur_m, spec["delta_mask"])
                and len(out) > 100
            ):
                dx = s_live.pos[0] - spec["exit_pos"][0]
                dz = s_live.pos[2] - spec["exit_pos"][2]
                if (dx * dx + dz * dz) ** 0.5 <= 650.0:
                    ok_found = True
                    break

        if ok_found:
            return True, f"jp_pd_{kp:.2f}", out, {
                "dur_f": len(out),
                "stars": int(s_live.stars),
                "lv": int(s_live.level),
                "ar": int(s_live.area),
                "pos": [round(x, 1) for x in s_live.pos],
                "act": f"0x{s_live.action:x}",
                "rng": f"0x{s_live.rng:04x}",
                "gt": int(s_live.gt),
            }
    return False, "", [], {}


def try_guide_m64_bridge(
    gen_jp,
    g_live,
    s_live,
    snap_live_start: bytes,
    compiled_prefix_pads: List[jp_core.GamePad],
    hdr: bytes,
    guide_m64: str,
    spec: Dict[str, Any],
    budget_s: int = 45,
) -> Tuple[bool, str, List[jp_core.GamePad], Dict[str, Any]]:
    """Attempt E: Drop-1 `atlas_search --mode speedup --guide-m64` (`1T nice -n 10`) cross-run auto-grafter!"""
    work_dir = os.path.join(OUT_DIR, f"bridge_{spec['vid']}")
    os.makedirs(work_dir, exist_ok=True)

    # First replay deterministic hub walk from spec['chain_slice'] into course (post Act-Select, sTransitionTimer==0)
    _, _, ce_idx = find_slice_landmarks(g_live, s_live, snap_live_start, spec["chain_slice"])
    if ce_idx is None:
        return False, "", [], {}
    load_snapshot(g_live, snap_live_start)
    hub_pads = list(spec["chain_slice"][:ce_idx])
    for p in hub_pads:
        g_live.step_game(p)
    # Advance past transition timer so atlas_search starts on non-busy frame!
    for _ in range(45):
        if not s_live.busy():
            break
        g_live.step_game(jp_core.NEUTRAL_PAD)
        hub_pads.append(jp_core.NEUTRAL_PAD)

    course_lv = int(s_live.level)
    seed_m64 = os.path.join(work_dir, "seed.m64")
    seed_pads = list(compiled_prefix_pads) + hub_pads
    jp_core.save_m64(seed_m64, hdr, seed_pads)
    fix_jp_m64_header(seed_m64)

    req_stars_delta = spec["stars_added"]
    target_stars = int(s_live.stars) + req_stars_delta

    # Derive focused single-visit atlas directly from star120_jp.json (read-only) so schema is 100% valid!
    base_atlas_path = os.path.join(ROOT, "oss2/atlases/star120_jp.json")
    atlas = json.load(open(base_atlas_path))
    atlas["version"] = "jp"
    dw = atlas.setdefault("config", {}).setdefault("directive_weights", {})
    dw["Star::Collect"] = 100.0
    dw["Tuxie::*"] = 85.0
    dw["Tuxie::ReturnBaby"] = 85.0
    dw["Boss::*"] = 65.0
    dw["WhompKing::*"] = 65.0
    dw["Mission::*"] = 40.0
    # Filter children to keep global options + matching Stage(level == course_lv)
    keep_kinds = {"Busy", "DialogOption", "SaveMenuOption", "ActSelectOption"}
    new_children = []
    for ch in atlas["atlas"]["children"]:
        if ch.get("kind") in keep_kinds:
            new_children.append(ch)
        elif ch.get("kind") == "Stage" and ch.get("params", {}).get("level") == course_lv:
            ch_copy = json.loads(json.dumps(ch))
            if req_stars_delta == 1:
                ch_copy["params"].pop("directive_rules", None)
            new_children.append(ch_copy)
    atlas["atlas"]["children"] = new_children

    atlas_path = os.path.join(work_dir, "atlas.json")
    with open(atlas_path, "w") as f:
        json.dump(atlas, f, indent=2)

    out_dir = os.path.join(work_dir, "out")
    export_m64 = os.path.join(work_dir, "best_bridge.m64")
    if os.path.exists(export_m64):
        os.remove(export_m64)
    bin_path = os.path.join(ROOT, "target/release/atlas_search")
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    # CRITICAL: Never branch before `compiled_prefix_pads` so the locked prefix stays 100% intact!
    env["OSS_SPEED_FROM"] = str(max(len(compiled_prefix_pads), len(seed_pads) - 40))
    env["OSS_SPEED_EXPLORE"] = "0.50"
    mins = max(0.35, budget_s / 60.0)
    cmd = [
        "nice", "-n", "10", bin_path,
        atlas_path, f"{mins:.2f}", "42",
        "--mode", "speedup",
        "--rom", jp_core.JP_ROM,
        "--seed", seed_m64,
        "--guide-m64", guide_m64,
        "--guide-rom", jp_core.JP_ROM,
        "--out", out_dir,
        "--export-m64", export_m64,
    ]
    print(f"    [{spec['vid']}] Launching Drop-1 --guide-m64 bridge ({budget_s}s 1T) against {os.path.basename(guide_m64)}...", flush=True)
    res = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if res.returncode != 0:
        print(f"    [{spec['vid']}] atlas_search rc={res.returncode}: {(res.stderr or res.stdout)[-300:]}", flush=True)

    n_pref = len(compiled_prefix_pads)
    for p_out in (export_m64, os.path.join(out_dir, "fastest.m64"), os.path.join(out_dir, "best.m64")):
        if not os.path.exists(p_out):
            continue
        _, bpads = jp_core.load_m64(p_out)
        if len(bpads) <= n_pref:
            continue
        # Verify exact prefix match before accepting!
        if any(bpads[k] != compiled_prefix_pads[k] for k in range(n_pref)):
            continue
        seg = list(bpads[n_pref:])
        ok, out_p, meta = verify_slice_on_state(g_live, s_live, snap_live_start, seg, spec)
        if ok:
            return True, f"guide_m64({os.path.basename(p_out)})", out_p, meta
    return False, "", [], {}


def try_lockstep_us(
    gen_jp,
    gen_us,
    us_pads,
    g_jp,
    sj,
    snap_start: bytes,
    hub_prefix_src: List[jp_core.GamePad],
    spec: Dict[str, Any],
) -> Tuple[bool, List[jp_core.GamePad], Dict[str, Any]]:
    """Fallback D: Replay deterministic hub walk up to course entry (`action==0x1924`),
    then run live `jp_core.LockstepSession` against US `7310M`!"""
    _, _, ce_idx = find_slice_landmarks(g_jp, sj, snap_start, hub_prefix_src)
    if ce_idx is None:
        return False, [], {"error": "no_course_entry"}
    load_snapshot(g_jp, snap_start)
    hub_pads = list(hub_prefix_src[:ce_idx])
    for p in hub_pads:
        g_jp.step_game(p)
    target_lv = int(sj.level)

    g_us = gen_us.create_game()
    su = jp_core.FastState(g_us, jp_core.US)
    u_en, u_ex = spec["us_entry"], spec["us_exit"]
    for i in range(u_en):
        g_us.step_game(us_pads[i])
    u_i = u_en
    while u_i < u_ex and not (su.level == target_lv and su.area == 1 and su.action == 0x1924):
        g_us.step_game(us_pads[u_i])
        u_i += 1
    if not (su.level == target_lv and su.area == 1 and su.action == 0x1924):
        return False, [], {"error": "us_sync_not_found"}

    sess = jp_core.LockstepSession(g_us, u_i, g_jp, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=gen_jp)
    max_steps = (u_ex - u_i) + 180
    for _ in range(max_steps):
        sess.step_once()
        cur_m = read_save_stars_bytes(sj)
        if (
            sj.level == spec["exit_lv"]
            and sj.area == spec["exit_area"]
            and star_mask_superset(cur_m, spec["delta_mask"])
        ):
            tot = hub_pads + list(sess.jp_pads)
            return True, tot, {
                "dur_f": len(tot),
                "stars": int(sj.stars),
                "lv": int(sj.level),
                "ar": int(sj.area),
                "pos": [round(x, 1) for x in sj.pos],
                "act": f"0x{sj.action:x}",
                "rng": f"0x{sj.rng:04x}",
                "gt": int(sj.gt),
            }
    return False, [], {"error": "lockstep_timeout"}


def compile_milestone(v_start: int, v_end: int, target_frames: int, out_prefix: str, guide_s: int = 45) -> Dict[str, Any]:
    t0 = time.time()
    portfolio = json.load(open(PORTFOLIO_PATH))
    dp = MultiSolutionPortfolioDP(portfolio, max_bridge_frames=35, rng_ticks_per_frame=4)

    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    gen_us = jp_core.SM64GameGenerator.from_file(jp_core.US_ROM)
    _, us_pads = jp_core.load_m64(jp_core.US_M64)

    print(f"Extracting exact reference specs for V{v_start:03d}..V{v_end:03d} from chain/v{v_end:03d}.m64...", flush=True)
    specs, hdr = extract_chain_specs(gen_jp, v_start, v_end)

    # Run MultiSolutionPortfolioDP over portfolio-covered visits in this range to rank preferred variants!
    port_vids = [f"V{i:03d}" for i in range(v_start, v_end + 1) if f"V{i:03d}" in portfolio.get("visits", {})]
    dp_plan = dp.solve_chain(port_vids, init_rng=None, init_gt=0)
    dp_choice = {s["visit_id"]: s["variant_id"] for s in dp_plan.get("steps", [])}
    print(f"MultiSolutionPortfolioDP planned {len(port_vids)} portfolio visits: {dp_choice}", flush=True)

    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)

    compiled_pads: List[jp_core.GamePad] = []
    if v_start > 0:
        pref_m64 = os.path.join(CHAIN, f"v{v_start - 1:03d}.m64")
        _, pref_pads = jp_core.load_m64(pref_m64)
        for p in pref_pads:
            g.step_game(p)
        compiled_pads = list(pref_pads)
        print(f"Booted V{v_start - 1:03d} prefix ({len(compiled_pads)}f, stars={sj.stars}, L{sj.level}A{sj.area}, rng=0x{sj.rng:04x})", flush=True)

    # Multi-visit verified course blocks (collect full 7/7 course stars cleanly so downstream visits auto-skip!)
    MULTI_VISIT_BLOCKS: Dict[int, List[Tuple[str, str]]] = {
        42: [("hmc_v041_v046_all7_block", os.path.join(ROOT, "runs/pass2_compile/hmc_v041_v046_all7_block.m64"))],
        57: [("ssl_v057_v059_all7_block", os.path.join(ROOT, "runs/old_star_opt/scout-6/v059_ssl_s4_uncollected_65s.m64"))],
    }

    visit_logs: List[Dict[str, Any]] = []
    # Maintain snapshots before each visit so if an upstream opt breaks the next visit beyond budget,
    # we can cleanly roll back that 1 upstream visit to `chain_baseline` and keep compiling!
    history: Dict[int, Tuple[bytes, int, int, str]] = {}  # vi -> (snap_before, pad_len_before, log_len_before, variant_used)
    banned_variants: set[Tuple[int, str]] = set()

    visit_list = sorted(specs.keys())
    v_pos = 0
    while v_pos < len(visit_list):
        vi = visit_list[v_pos]
        spec = specs[vi]
        vid = spec["vid"]
        snap_before = save_snapshot(g)
        entry_rng = f"0x{sj.rng:04x}"
        entry_gt = int(sj.gt)
        history[vi] = (snap_before, len(compiled_pads), len(visit_logs), "")

        # Check if visit's stars were ALREADY collected by a multi-visit opt (e.g. V022 inside V019, V043..V046 inside HMC block, V058..V059 inside SSL block!)
        cur_mask = read_save_stars_bytes(sj)
        if spec["chain_dur"] == 0 or (spec["stars_added"] > 0 and star_mask_superset(cur_mask, spec["delta_mask"])):
            visit_logs.append({
                "visit": vid,
                "status": "skipped_already_collected",
                "variant": "merged_upstream",
                "dur_f": 0,
                "us_dur_f": spec["us_dur"],
                "chain_dur_f": spec["chain_dur"],
                "saved_vs_chain_f": spec["chain_dur"],
                "cum_frames": len(compiled_pads),
                "stars": int(sj.stars),
                "exit_rng": entry_rng,
            })
            print(f"  [{vid}] SKIP (already collected upstream!) cum={len(compiled_pads)}f stars={sj.stars}", flush=True)
            v_pos += 1
            continue

        # Build prioritized candidate list: multi-visit course blocks -> DP choice -> other verified #211 portfolio variants -> chain baseline!
        cands: List[Tuple[str, List[jp_core.GamePad], str, str]] = []
        for bname, bmp in MULTI_VISIT_BLOCKS.get(vi, []):
            if os.path.exists(bmp) and (vi, bname) not in banned_variants:
                _, bpads = jp_core.load_m64(bmp)
                n_prev = spec["chain_prev_len"]
                if len(bpads) > n_prev:
                    cands.append((bname, list(bpads[n_prev:]), "rng_free", bmp))
        v_port = portfolio.get("visits", {}).get(vid, {})
        raw_vars = [
            v for v in v_port.get("variants", [])
            if v.get("m64") and os.path.exists(os.path.join(ROOT, v["m64"])) and (vi, v["variant_id"]) not in banned_variants
        ]
        raw_vars.sort(key=lambda v: (0 if v["variant_id"] == dp_choice.get(vid) else 1, int(v.get("delta_f", 999999))))
        for vrec in raw_vars:
            mp = os.path.join(ROOT, vrec["m64"])
            _, opads = jp_core.load_m64(mp)
            n_prev = spec["chain_prev_len"]
            if len(opads) > n_prev:
                cands.append((vrec["variant_id"], list(opads[n_prev:]), vrec.get("rng_coverage", {}).get("mode", "unknown"), mp))
        ch_m64 = os.path.join(CHAIN, f"v{vi:03d}.m64")
        cands.append(("chain_baseline", spec["chain_slice"], "chain", ch_m64))

        chosen_ok = False
        chosen_name = ""
        chosen_mode = ""
        chosen_pads: List[jp_core.GamePad] = []
        chosen_meta: Dict[str, Any] = {}

        # Measure exact `ctrl_live` (frames of hub landing cutscene remaining from `snap_before`) ONCE per visit!
        load_snapshot(g, snap_before)
        start_lv_now = int(sj.level)
        ctrl_live: Optional[int] = None
        for kf in range(260):
            if kf > 5 and sj.level == start_lv_now and not sj.busy() and sj.action not in (0x1926, 0x192b, 0x1928, 0x192c, 0x1327):
                ctrl_live = kf
                break
            g.step_game(jp_core.NEUTRAL_PAD)
        ctrl_ref = spec.get("ctrl_ref")
        ctrl_delta = (ctrl_live - ctrl_ref) if (ctrl_live is not None and ctrl_ref is not None) else 0

        # Try each candidate: Attempt A (direct + exact ctrl_sync + +/-1..4f align), Attempt B1 (hub/door GP re-enter), Attempt B2 (ctrl/act-select waits), Attempt C (JP-to-JP PD)!
        for cname, cpads, cmode, cm64 in cands:
            ok, out_p, meta = verify_slice_on_state(g, sj, snap_before, cpads, spec)
            if ok:
                chosen_ok, chosen_name, chosen_mode, chosen_pads, chosen_meta = True, cname, "direct", out_p, meta
                break
            # Exact exit-cutscene sync (`ctrl_live - ctrl_ref`, fixes ANY +/-1..100f lockstep/scout exit diff in 1ms!)
            align_ok = False
            sync_offsets: List[int] = []
            for d_off in (ctrl_delta, ctrl_delta + 1, ctrl_delta - 1, ctrl_delta + 2, ctrl_delta - 2, 1, 2, 3, 4, -1, -2, -3, -4):
                if d_off != 0 and d_off not in sync_offsets and -120 <= d_off <= 120:
                    sync_offsets.append(d_off)
            synced_cpads = cpads
            if ctrl_delta > 0:
                synced_cpads = [jp_core.NEUTRAL_PAD] * ctrl_delta + cpads
            elif ctrl_delta < 0 and len(cpads) > (-ctrl_delta) + 20:
                synced_cpads = cpads[-ctrl_delta:]
            for d_off in sync_offsets:
                if d_off > 0:
                    mod_p = [jp_core.NEUTRAL_PAD] * d_off + cpads
                elif len(cpads) > (-d_off) + 20:
                    mod_p = cpads[-d_off:]
                else:
                    continue
                ok_a, out_a, meta_a = verify_slice_on_state(g, sj, snap_before, mod_p, spec)
                if ok_a:
                    lbl_a = f"sync_{d_off:+d}f" if abs(d_off) > 4 else f"align_{d_off:+d}f"
                    chosen_ok, chosen_name, chosen_mode, chosen_pads, chosen_meta = True, cname, lbl_a, out_a, meta_a
                    align_ok = True
                    break
            if align_ok:
                break
            ok_gp, gp_lbl, out_gp, meta_gp = try_hub_gp_reenter(g, sj, snap_before, synced_cpads, spec)
            if ok_gp:
                chosen_ok, chosen_name, chosen_mode, chosen_pads, chosen_meta = True, cname, gp_lbl, out_gp, meta_gp
                break
            ok_s, s_lbl, out_s, meta_s = try_shifted_slice(g, sj, snap_before, synced_cpads, spec, max_wait=32)
            if ok_s:
                chosen_ok, chosen_name, chosen_mode, chosen_pads, chosen_meta = True, cname, s_lbl, out_s, meta_s
                break
            if len(cpads) <= 3500:
                ok_pd, pd_lbl, out_pd, meta_pd = try_jp_pd_track(gen_jp, g, sj, snap_before, cm64, spec["chain_prev_len"], spec)
                if ok_pd:
                    chosen_ok, chosen_name, chosen_mode, chosen_pads, chosen_meta = True, cname, pd_lbl, out_pd, meta_pd
                    break

        # Attempt D: Live LockstepSession against US 7310M synced at exact course entry!
        if not chosen_ok:
            ch_sl = spec["chain_slice"]
            synced_ch = ([jp_core.NEUTRAL_PAD] * ctrl_delta + ch_sl) if ctrl_delta > 0 else (ch_sl[-ctrl_delta:] if ctrl_delta < 0 and len(ch_sl) > (-ctrl_delta) + 20 else ch_sl)
            ok_ls, out_ls, meta_ls = try_lockstep_us(gen_jp, gen_us, us_pads, g, sj, snap_before, synced_ch, spec)
            if ok_ls:
                chosen_ok, chosen_name, chosen_mode, chosen_pads, chosen_meta = True, "lockstep_7310m", "lockstep", out_ls, meta_ls

        # Attempt E: Drop-1 --guide-m64 cross-run auto-grafter (1T nice -n 10)!
        if not chosen_ok and guide_s > 0:
            guide_target = cands[0][3]
            ok_g, g_lbl, out_g, meta_g = try_guide_m64_bridge(gen_jp, g, sj, snap_before, compiled_pads, hdr, guide_target, spec, budget_s=guide_s)
            if ok_g:
                chosen_ok, chosen_name, chosen_mode, chosen_pads, chosen_meta = True, cands[0][0], g_lbl, out_g, meta_g

        if not chosen_ok:
            # Smart Pareto backtracking: ban the failed upstream variant and try its NEXT #211 Pareto variant
            # (e.g. V019 opt_7310m_speedup -> V019 opt_7310m_alt_rng -> V019 rng_free -> chain_baseline)!
            rb_v = None
            for prev_v in range(vi - 1, v_start - 1, -1):
                if prev_v in history and history[prev_v][3] not in ("", "chain_baseline", "merged_upstream") and (prev_v, history[prev_v][3]) not in banned_variants:
                    rb_v = prev_v
                    break
            if rb_v is not None:
                bad_var = history[rb_v][3]
                print(f"  [PARETO BACKTRACK] {vid} unbridged after V{rb_v:03d} ({bad_var}); trying next #211 Pareto variant for V{rb_v:03d}!", flush=True)
                banned_variants.add((rb_v, bad_var))
                rb_snap, rb_plen, rb_llen, _ = history[rb_v]
                load_snapshot(g, rb_snap)
                compiled_pads = compiled_pads[:rb_plen]
                visit_logs = visit_logs[:rb_llen]
                v_pos = visit_list.index(rb_v)
                continue
            raise RuntimeError(f"Compilation failed at {vid} (entry_rng={entry_rng}, gt={entry_gt})!")

        # Commit chosen pads cleanly onto live JP state `g`!
        history[vi] = (snap_before, len(compiled_pads), len(visit_logs), chosen_name)
        load_snapshot(g, snap_before)
        for p in chosen_pads:
            g.step_game(p)
        compiled_pads.extend(chosen_pads)

        dur_f = len(chosen_pads)
        saved_f = spec["chain_dur"] - dur_f
        delta_us = dur_f - spec["us_dur"]
        rec = {
            "visit": vid,
            "status": "ok",
            "variant": chosen_name,
            "splice_mode": chosen_mode,
            "dur_f": dur_f,
            "us_dur_f": spec["us_dur"],
            "delta_vs_us_f": delta_us,
            "chain_dur_f": spec["chain_dur"],
            "saved_vs_chain_f": saved_f,
            "cum_frames": len(compiled_pads),
            "stars": int(sj.stars),
            "entry_rng": entry_rng,
            "exit_rng": f"0x{sj.rng:04x}",
            "exit_lv": int(sj.level),
            "exit_area": int(sj.area),
        }
        visit_logs.append(rec)
        tag = f"SAVED {saved_f:+d}f!" if saved_f != 0 else "0f"
        print(f"  [{vid}] {chosen_name:24s} ({chosen_mode:11s}) dur={dur_f:5d}f (US={spec['us_dur']:4d}f d={delta_us:+5d}f) "
              f"cum={len(compiled_pads):5d}f stars={sj.stars:2d} rng={entry_rng}->{rec['exit_rng']} [{tag}]", flush=True)
        v_pos += 1

    # Save compiled .m64 with JP 0x400 header!
    out_m64 = os.path.join(OUT_DIR, f"{out_prefix}.m64")
    jp_core.save_m64(out_m64, hdr, compiled_pads)
    fix_jp_m64_header(out_m64)

    # Independent continuous Frame-0 JP WASM verification!
    print(f"\nRunning independent continuous Frame-0 JP WASM replay on {out_m64} ({len(compiled_pads)}f)...", flush=True)
    gv = gen_jp.create_game()
    sv = jp_core.FastState(gv, jp_core.JP)
    for p in compiled_pads:
        gv.step_game(p)
    end_spec = specs[v_end]
    end_mask = read_save_stars_bytes(sv)
    f0_passed = (
        int(sv.stars) >= end_spec["target_stars"]
        and star_mask_superset(end_mask, end_spec["req_mask"])
        and int(sv.level) == end_spec["exit_lv"]
        and int(sv.area) == end_spec["exit_area"]
    )

    chain_total = end_spec["chain_end_len"]
    us_total = end_spec["us_exit"]
    compiled_total = len(compiled_pads)
    report = {
        "milestone": out_prefix,
        "visit_range": f"V{v_start:03d}..V{v_end:03d}",
        "passed_frame0": f0_passed,
        "out_m64": out_m64,
        "compiled_frames": compiled_total,
        "chain_baseline_frames": chain_total,
        "saved_vs_chain_frames": chain_total - compiled_total,
        "us_7310m_frames": us_total,
        "milestone_target_frames": target_frames,
        "delta_vs_us_frames": compiled_total - us_total,
        "gap_to_milestone_target_frames": compiled_total - target_frames,
        "end_state": {
            "stars": int(sv.stars),
            "level": int(sv.level),
            "area": int(sv.area),
            "pos": [round(x, 1) for x in sv.pos],
            "act": f"0x{sv.action:x}",
            "rng": f"0x{sv.rng:04x}",
            "gt": int(sv.gt),
        },
        "top_remaining_gaps": sorted(
            [
                {"visit": r["visit"], "variant": r["variant"], "delta_vs_us_f": r.get("delta_vs_us_f", 0)}
                for r in visit_logs if r.get("delta_vs_us_f", 0) > 30
            ],
            key=lambda x: -x["delta_vs_us_f"],
        ),
        "elapsed_s": round(time.time() - t0, 1),
        "visits": visit_logs,
    }
    rep_path = os.path.join(OUT_DIR, f"{out_prefix}_report.json")
    with open(rep_path, "w") as f:
        json.dump(report, f, indent=2)

    print(f"\n=== PASS-2 COMPILER RESULT ({out_prefix}) ===")
    print(f"  Frame-0 Verified : {f0_passed} (stars={sv.stars}, L{sv.level}A{sv.area}, act=0x{sv.action:x}, rng=0x{sv.rng:04x})")
    print(f"  Compiled Length  : {compiled_total:,}f (vs chain {chain_total:,}f => SAVED {chain_total - compiled_total:,}f!)")
    print(f"  vs US 7310M      : {compiled_total - us_total:+,}f (US={us_total:,}f, Milestone Target={target_frames:,}f)")
    print(f"  Top remaining >30f gaps: {report['top_remaining_gaps']}")
    print(f"  Outputs: {out_m64} | {rep_path}")
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--milestone", type=int, default=1, help="1 = V000..V028 (33*), 2 = V029..V073 (Basement+JRB+TTM, 76*+)")
    ap.add_argument("--guide-s", type=int, default=45, help="Drop-1 --guide-m64 bridge budget per visit (0 to disable)")
    args = ap.parse_args()
    if args.milestone == 1:
        compile_milestone(0, 28, 38752, "milestone1_33star_jp", guide_s=args.guide_s)
    elif args.milestone == 2:
        compile_milestone(29, 73, 91923, "milestone2_v029_v073_jp", guide_s=args.guide_s)
    else:
        raise ValueError(f"Unsupported milestone {args.milestone}")


if __name__ == "__main__":
    main()
