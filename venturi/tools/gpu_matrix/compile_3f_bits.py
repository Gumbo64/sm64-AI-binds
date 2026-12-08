#!/usr/bin/env python3
"""Continuous Frame-0 3F + BitS Compiler (`V093..V107`, ALL 17 late-game stars -> Bowser 3 `L34A1`!).

Splices ALL 15 3F stars (`Toad 1 + RR 7/7 + TTC 7/7 + WMotR 1`) + `BitS 8 Reds` -> `L34A1` Bowser 3
continuously from Frame 0 on `baserom.jp.z64` with automatic:
  - Exact Act-Select cursor adjustment (`sLoadedActNum -> target_act` via LEFT/RIGHT taps)
  - Exact 3F Clock-Hand wait (`gTTCSpeedSetting == target_spd` for `slow0` / `fast1` / `stopped3`)
  - Exact `L6A2` hub alignment (`ctrl_sync` / `align_+/-f`)
  - Independent continuous Frame-0 JP WASM verification + JP `0x400` header (`0x4eaa3d0e/0x004a`).
"""
from __future__ import annotations

import json
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.pass2_compiler import (
    OUT_DIR,
    ROOT,
    read_save_stars_bytes,
    star_mask_superset,
)
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from gpu_matrix.state_hash import load_snapshot, save_snapshot

ACT_OFF = jp_core.JP["gCurrActNum"]
TTC_OFF = jp_core.JP["gTTCSpeedSetting"]
AS_TMR_OFF = jp_core.JP["sActSelectorMenuTimer"]
AS_INIT_OFF = jp_core.JP["sInitSelectedActNum"]


def split_visit_segments(gen_jp, m64_path: str, prefix_len: int, snap_cache: Optional[Dict[int, bytes]] = None) -> Dict[str, Any]:
    """Replay `m64_path` from `prefix_len` to extract `(hub_to_as, in_course, target_lv, target_act, target_ttc_spd, delta_mask, exit_lv, exit_ar)`."""
    _, pads = jp_core.load_m64(m64_path)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    if snap_cache is not None and prefix_len in snap_cache:
        load_snapshot(g, snap_cache[prefix_len])
    else:
        for p in pads[:prefix_len]:
            g.step_game(p)
    m0 = read_save_stars_bytes(sj)
    start_lv = int(sj.level)
    start_act = int(sj.action)
    start_at = int(sj.action_timer)
    sl = list(pads[prefix_len:])
    as_idx = None
    ce_idx = None
    target_lv = None
    target_act = None
    target_ttc_spd = None
    ctrl_idx = None
    idle_idx = None
    saw_dlg = False
    for i, p in enumerate(sl):
        if sj.action == 0x1327:
            saw_dlg = True
        if idle_idx is None and sj.level == start_lv and sj.action == jp_core.ACT_IDLE and ((start_act not in (0x1926, 0x192b, 0x192d)) or saw_dlg or i > 100):
            idle_idx = i
        if ctrl_idx is None and sj.level == start_lv and i > 20 and not sj.busy() and sj.action not in (0x1926, 0x192b, 0x1928, 0x192c, 0x192d, 0x1327):
            if (start_act not in (0x1926, 0x192b, 0x192d)) or saw_dlg or i > 100:
                ctrl_idx = i
        if as_idx is None and ce_idx is None and sj.level != start_lv and sj.level != 6 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 10:
            as_idx = i
            target_lv = int(sj.level)
        if ce_idx is None and sj.level != 6 and sj.action == 0x1924:
            ce_idx = i
            target_lv = int(sj.level)
            target_act = int(jp_core.read_i16(sj.base, ACT_OFF))
            target_ttc_spd = int(jp_core.read_i16(sj.base, TTC_OFF))
        g.step_game(p)
    m1 = read_save_stars_bytes(sj)
    delta_mask = bytes(m1[k] & (~m0[k] & 0xFF) for k in range(len(m1)))
    return {
        "slice": sl,
        "start_act": start_act,
        "start_at": start_at,
        "ctrl_idx": ctrl_idx,
        "idle_idx": idle_idx,
        "as_idx": as_idx,
        "ce_idx": ce_idx,
        "target_lv": target_lv,
        "target_act": target_act,
        "target_ttc_spd": target_ttc_spd,
        "delta_mask": delta_mask,
        "exit_lv": int(sj.level),
        "exit_ar": int(sj.area),
        "exit_act": int(sj.action),
        "exit_pos": tuple(float(x) for x in sj.pos),
    }


def select_act_and_enter(g, sj, target_lv: int, target_act: int) -> Tuple[bool, List[jp_core.GamePad]]:
    """From `sActSelectorMenuTimer >= 10` on Act Select screen, move cursor from `sInitSelectedActNum`
    to `target_act` using exact LEFT/RIGHT taps and press A until `L{target_lv}A1 act=0x1924`!"""
    out: List[jp_core.GamePad] = []
    # Wait until timer >= 11 so stick/A registers cleanly in JP
    for _ in range(15):
        if jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
            break
        g.step_game(jp_core.NEUTRAL_PAD)
        out.append(jp_core.NEUTRAL_PAD)

    init_act = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
    if init_act < 1 or init_act > 6:
        init_act = 1
    diff = target_act - init_act
    if diff != 0:
        sx = 127 if diff > 0 else -127
        for _ in range(abs(diff)):
            p_dir = jp_core.GamePad(0, sx, 0)
            g.step_game(p_dir); out.append(p_dir)
            for _ in range(4):
                g.step_game(jp_core.NEUTRAL_PAD); out.append(jp_core.NEUTRAL_PAD)

    # Press A to confirm Act and wait until course loads (`sj.level == target_lv and sj.action == 0x1924`)
    for k in range(80):
        if sj.level == target_lv and sj.action == 0x1924:
            return True, out
        p = jp_core.GamePad(jp_core.A_BTN if (k % 2 == 0) else 0, 0, 0)
        g.step_game(p); out.append(p)
    return (sj.level == target_lv and sj.action == 0x1924), out


def splice_3f_visit(
    g,
    sj,
    snap_start: bytes,
    info: Dict[str, Any],
    hub_walk_override: Optional[List[jp_core.GamePad]] = None,
    hub_ctrl_override: Optional[int] = None,
    match_ttc_speed: bool = False,
    wait_step: int = 1,
    max_wait: int = 380,
    trim_to_landing: bool = True,
    max_gp_override: Optional[int] = None,
) -> Tuple[bool, str, List[jp_core.GamePad], Dict[str, Any]]:
    """Splice one 3F/BitS visit cleanly onto live `snap_start`:
      1. Try direct slice + exact `ctrl_sync` (+/- 1..60f) first (fast!).
      2. If course has Act Select (`ce_idx` + `target_act`), replay hub walk (with optional `w` wait frames for TTC clock speed!),
         select exact `target_act`, and replay `in_course = slice[ce_idx:]` verbatim!
      3. Optionally trim trailing hub idle frames right to `L6A2` star-exit landing (`act in (0x1926, 0x192b)`) so next visit chains identically!"""
    sl = info["slice"]
    delta_mask = info["delta_mask"]
    exit_lv = info["exit_lv"]
    exit_ar = info["exit_ar"]

    def check_and_finish(pads_try: List[jp_core.GamePad]) -> Tuple[bool, List[jp_core.GamePad]]:
        load_snapshot(g, snap_start)
        out: List[jp_core.GamePad] = []
        land_idx: Optional[int] = None
        for p in pads_try:
            g.step_game(p)
            out.append(p)
            if trim_to_landing and land_idx is None and exit_lv == 6 and sj.level == 6 and sj.area == exit_ar:
                if sj.action in (0x1926, 0x192b) and star_mask_superset(read_save_stars_bytes(sj), delta_mask):
                    # Wait 1 extra frame so actionTimer matches standard chain exit (at=2)
                    land_idx = len(out)
        if trim_to_landing and land_idx is not None and land_idx < len(out):
            # Re-verify up to land_idx + 1 (at=2)
            cut = min(len(out), land_idx + 1)
            load_snapshot(g, snap_start)
            for p in out[:cut]:
                g.step_game(p)
            if sj.level == exit_lv and sj.area == exit_ar and star_mask_superset(read_save_stars_bytes(sj), delta_mask):
                return True, out[:cut]
        if sj.level == exit_lv and sj.area == exit_ar and star_mask_superset(read_save_stars_bytes(sj), delta_mask):
            return True, out
        # Allow up to +140 neutral frames if star was grabbed right at end
        if star_mask_superset(read_save_stars_bytes(sj), delta_mask):
            for _ in range(140):
                g.step_game(jp_core.NEUTRAL_PAD); out.append(jp_core.NEUTRAL_PAD)
                if sj.level == exit_lv and sj.area == exit_ar:
                    if trim_to_landing and exit_lv == 6 and sj.action in (0x1926, 0x192b):
                        g.step_game(jp_core.NEUTRAL_PAD); out.append(jp_core.NEUTRAL_PAD)
                    return True, out
        return False, []

    # Compute exact action_timer offset (`cd = ref_at - live_at`) when both start in the same landing cutscene!
    load_snapshot(g, snap_start)
    live_act = int(sj.action)
    live_at = int(sj.action_timer)
    ctrl_ref = hub_ctrl_override if hub_ctrl_override is not None else info["ctrl_idx"]
    if hub_walk_override is None and live_act == info["start_act"]:
        cd = int(info["start_at"]) - live_at
    else:
        cd = 0

    # 1. If no hub walk override and not matching TTC speed, try direct + sync first!
    if hub_walk_override is None and not match_ttc_speed:
        cands_off = [0, cd, cd + 1, cd - 1, cd + 2, cd - 2, 1, -1, 2, -2, 3, -3]
        seen = set()
        for off in cands_off:
            if off in seen or abs(off) > 120:
                continue
            seen.add(off)
            if off == 0:
                pt = sl
            elif off > 0:
                pt = [jp_core.NEUTRAL_PAD] * off + sl
            elif len(sl) > (-off) + 20:
                pt = sl[-off:]
            else:
                continue
            ok, out_p = check_and_finish(pt)
            if ok:
                return True, ("direct" if off == 0 else f"sync_{off:+d}f"), out_p, {
                    "stars": int(sj.stars), "lv": int(sj.level), "ar": int(sj.area),
                    "act": f"0x{sj.action:x}", "rng": f"0x{sj.rng:04x}", "gt": int(sj.gt),
                }

    # 1b. Clean live Save&Continue dismiss -> bit-for-bit ACT_IDLE -> sl[idle_idx:] (works for WMotR & BitS too!)
    if hub_walk_override is None and not match_ttc_speed and info["idle_idx"] is not None and live_act in (0x1926, 0x192b, 0x192d):
        load_snapshot(g, snap_start)
        pre_d: List[jp_core.GamePad] = []
        saw_d = False
        for kf in range(240):
            if sj.action == 0x1327:
                saw_d = True
            if sj.action == jp_core.ACT_IDLE and (saw_d or kf > 100):
                break
            pm = jp_core.GamePad(jp_core.A_BTN if (kf % 2 == 0) else 0, 0, 0)
            g.step_game(pm); pre_d.append(pm)
        ok, out_p = check_and_finish(pre_d + sl[info["idle_idx"]:])
        if ok:
            return True, "idle_sync", out_p, {
                "stars": int(sj.stars), "lv": int(sj.level), "ar": int(sj.area),
                "act": f"0x{sj.action:x}", "rng": f"0x{sj.rng:04x}", "gt": int(sj.gt),
            }

    # 2. Exact Hub Walk -> Act Select (with optional TTC clock-hand wait!) -> Verbatim In-Course Replay!
    if info["ce_idx"] is None or info["target_act"] is None:
        return False, "", [], {}
    hub_base = hub_walk_override if hub_walk_override is not None else sl[: info["as_idx"] + 2]
    in_course = sl[info["ce_idx"] :]
    target_lv = info["target_lv"]
    target_act = info["target_act"]
    target_spd = info["target_ttc_spd"]

    if cd > 0:
        hub_synced = [jp_core.NEUTRAL_PAD] * cd + hub_base
        c_ref = info["idle_idx"] if (hub_walk_override is None and info["idle_idx"] is not None) else ctrl_ref
        c_ins = (c_ref + cd) if c_ref is not None else 161
    elif cd < 0 and len(hub_base) > (-cd) + 10:
        hub_synced = hub_base[-cd:]
        c_ref = info["idle_idx"] if (hub_walk_override is None and info["idle_idx"] is not None) else ctrl_ref
        c_ins = max(0, (c_ref + cd)) if c_ref is not None else 161
    else:
        hub_synced = hub_base
        c_ref = info["idle_idx"] if (hub_walk_override is None and info["idle_idx"] is not None) else ctrl_ref
        c_ins = c_ref if c_ref is not None else 161

    def do_gp_pads(n_gp: int, base_snap: bytes) -> Tuple[List[jp_core.GamePad], bytes]:
        load_snapshot(g, base_snap)
        gp_out: List[jp_core.GamePad] = []
        for _ in range(n_gp):
            for k in range(56):
                p = jp_core.GamePad(jp_core.A_BTN, 0, 0) if k < 4 else (jp_core.GamePad(0x2000, 0, 0) if k in (7, 8) else jp_core.NEUTRAL_PAD)
                g.step_game(p); gp_out.append(p)
                if k >= 22 and sj.action == jp_core.ACT_IDLE:
                    break
        return gp_out, save_snapshot(g)

    # Pre-step once to `ACT_IDLE` (`vel==0`, exact bit-for-bit `(pos, yaw, lYaw)` after Save&Continue!)
    load_snapshot(g, snap_start)
    pre_idle: List[jp_core.GamePad] = []
    if hub_walk_override is None and info["start_act"] in (0x1926, 0x192b, 0x192d) and live_act in (0x1926, 0x192b, 0x192d):
        # Cleanly dismiss Save & Continue (`0x1327`) live until exact `ACT_IDLE`!
        saw_d = False
        for kf in range(240):
            if sj.action == 0x1327:
                saw_d = True
            if sj.action == jp_core.ACT_IDLE and (saw_d or kf > 100):
                break
            p_m = jp_core.GamePad(jp_core.A_BTN if (kf % 2 == 0) else 0, 0, 0)
            g.step_game(p_m); pre_idle.append(p_m)
        hub_tail = hub_base[info["idle_idx"]:] if info["idle_idx"] is not None else hub_synced[c_ins:]
    elif hub_walk_override is not None and live_act in (0x1926, 0x192b, 0x192d) and hub_ctrl_override is not None:
        # Also cleanly dismiss Save & Continue live when using a donor hub walk from the same exit spot!
        saw_d = False
        for kf in range(240):
            if sj.action == 0x1327:
                saw_d = True
            if sj.action == jp_core.ACT_IDLE and (saw_d or kf > 100):
                break
            p_m = jp_core.GamePad(jp_core.A_BTN if (kf % 2 == 0) else 0, 0, 0)
            g.step_game(p_m); pre_idle.append(p_m)
        hub_tail = hub_base[hub_ctrl_override:]
    else:
        for p in hub_synced[:c_ins]:
            g.step_game(p); pre_idle.append(p)
        hub_tail = hub_synced[c_ins:]
    snap_idle = save_snapshot(g)

    def steer_to_live(tx: float, tz: float, btn: int = 0) -> jp_core.GamePad:
        import math as _m
        yaw = _m.atan2(tx - sj.pos[0], tz - sj.pos[2])
        cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * _m.pi
        rel = yaw - (cam_rad + _m.pi)
        return jp_core.GamePad(
            btn,
            int(max(-127, min(127, round(-127.0 * _m.sin(rel))))),
            int(max(-127, min(127, round(127.0 * _m.cos(rel))))),
        )

    def walk_into_course(use_ttc_backflip: bool) -> Tuple[bool, List[jp_core.GamePad]]:
        tail_u: List[jp_core.GamePad] = []
        if use_ttc_backflip:
            # Universal camera-invariant Backflip straight into TTC clock from (-205, 2253, 6700)!
            for _ in range(45):
                if sj.pos[2] >= 6930.0:
                    break
                p = steer_to_live(-205.0, 7200.0, 0); g.step_game(p); tail_u.append(p)
            for _ in range(6):
                p = steer_to_live(-205.0, 6400.0, 0); g.step_game(p); tail_u.append(p)
            for _ in range(8):
                if sj.action == jp_core.ACT_IDLE:
                    break
                g.step_game(jp_core.NEUTRAL_PAD); tail_u.append(jp_core.NEUTRAL_PAD)
            for _ in range(5):
                p = jp_core.GamePad(0x2000, 0, 0); g.step_game(p); tail_u.append(p)
            for k in range(160):
                if sj.level == target_lv and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 10:
                    return True, tail_u
                btn = (0x2000 | jp_core.A_BTN) if k < 4 else (jp_core.A_BTN if (sj.pos[1] >= 2700.0 and k % 12 < 3) else 0)
                p = steer_to_live(-205.0, 7500.0, btn) if sj.level == 6 else jp_core.NEUTRAL_PAD
                g.step_game(p); tail_u.append(p)
            return (sj.level == target_lv and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 10), tail_u
        for p in hub_tail:
            g.step_game(p); tail_u.append(p)
            if sj.level == target_lv and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 10:
                return True, tail_u
        for _ in range(25):
            g.step_game(jp_core.NEUTRAL_PAD); tail_u.append(jp_core.NEUTRAL_PAD)
            if sj.level == target_lv and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 10:
                return True, tail_u
        return False, tail_u

    # Use universal TTC clock backflip whenever starting at TTC exit (`(-205, 2253, 6700)`)!
    use_bf = (match_ttc_speed and target_lv == 14 and abs(sj.pos[0] + 205.0) < 250.0 and abs(sj.pos[2] - 6700.0) < 350.0)

    max_gp = max_gp_override if max_gp_override is not None else (48 if match_ttc_speed else 0)
    for ngp in range(0, max_gp + 1):
        if ngp == 0:
            gp_pads, snap_after_gp = [], snap_idle
        else:
            gp_pads, snap_after_gp = do_gp_pads(ngp, snap_idle)

        waits = list(range(0, max_wait + 1, wait_step)) if match_ttc_speed else ([0, 1] if ngp > 0 else [0, 1, 2, 4, 8, 12, 16, 24])
        tested_course = False
        for w in waits:
            load_snapshot(g, snap_after_gp)
            wait_pads = [jp_core.NEUTRAL_PAD] * w
            for p in wait_pads:
                g.step_game(p)
            entered_as, tail_used = walk_into_course(use_bf)
            if not entered_as:
                continue
            if match_ttc_speed:
                cur_spd = int(jp_core.read_i16(sj.base, TTC_OFF))
                if cur_spd != target_spd:
                    continue
            ok_act, act_pads = select_act_and_enter(g, sj, target_lv, target_act)
            if not ok_act:
                continue
            if match_ttc_speed and int(jp_core.read_i16(sj.base, TTC_OFF)) != target_spd:
                continue
            # Fast live in-course check directly on `g` (zero redundant prefix replay!)
            entry_r = f"0x{sj.rng:04x}"
            for p in in_course:
                g.step_game(p)
            if sj.level == exit_lv and sj.area == exit_ar and star_mask_superset(read_save_stars_bytes(sj), delta_mask):
                pre_all = pre_idle + gp_pads + wait_pads + tail_used
                ok_full, out_p = check_and_finish(pre_all + act_pads + in_course)
                if ok_full:
                    lbl = f"ttc_s{target_spd}_gp{ngp}_w{w}" if match_ttc_speed else (f"act{target_act}_gp{ngp}_w{w}" if ngp > 0 else f"act{target_act}_w{w}f")
                    return True, lbl, out_p, {
                        "stars": int(sj.stars), "lv": int(sj.level), "ar": int(sj.area),
                        "act": f"0x{sj.action:x}", "rng": f"0x{sj.rng:04x}", "gt": int(sj.gt),
                    }
            elif match_ttc_speed and ngp % 4 == 0:
                print(f"    [scan] ngp={ngp:2d} w={w:3d} entry_rng={entry_r} -> L{sj.level}A{sj.area} stars={sj.stars} coins={sj.coins}", flush=True)
            if match_ttc_speed:
                tested_course = True
                break
        if match_ttc_speed and not tested_course and wait_step > 1:
            for w in range(0, max_wait + 1, 3):
                load_snapshot(g, snap_after_gp)
                wait_pads = [jp_core.NEUTRAL_PAD] * w
                for p in wait_pads:
                    g.step_game(p)
                entered_as, tail_used = walk_into_course(use_bf)
                if not entered_as or int(jp_core.read_i16(sj.base, TTC_OFF)) != target_spd:
                    continue
                ok_act, act_pads = select_act_and_enter(g, sj, target_lv, target_act)
                if not ok_act or int(jp_core.read_i16(sj.base, TTC_OFF)) != target_spd:
                    continue
                for p in in_course:
                    g.step_game(p)
                if sj.level == exit_lv and sj.area == exit_ar and star_mask_superset(read_save_stars_bytes(sj), delta_mask):
                    ok_full, out_p = check_and_finish(pre_idle + gp_pads + wait_pads + tail_used + act_pads + in_course)
                    if ok_full:
                        return True, f"ttc_s{target_spd}_gp{ngp}_w{w}", out_p, {
                            "stars": int(sj.stars), "lv": int(sj.level), "ar": int(sj.area),
                            "act": f"0x{sj.action:x}", "rng": f"0x{sj.rng:04x}", "gt": int(sj.gt),
                        }
                break
    return False, "", [], {}


def main():
    t0 = time.time()
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)

    # Boot from v094_0x88bd_polished.m64 (which ALREADY includes chain/v092 + V093 Toad + V094 RR 100c+S6!)
    # Trim cleanly to L15->L6A2 star-exit landing (`act=0x192b, at=2`)!
    v094_path = os.path.join(ROOT, "runs/old_star_opt/coin100-runner/v094_0x88bd_polished.m64")
    hdr, v094_pads = jp_core.load_m64(v094_path)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)

    # Find exact L15->L6A2 landing frame (at=2) after 92nd star!
    cut_v094 = len(v094_pads)
    for i, p in enumerate(v094_pads):
        g.step_game(p)
        if i > 143500 and sj.level == 6 and sj.area == 2 and sj.stars >= 92 and sj.action == 0x192b and sj.action_timer >= 2:
            cut_v094 = i + 1
            break
    compiled: List[jp_core.GamePad] = list(v094_pads[:cut_v094])
    print(f"Booted V000..V094 ({cut_v094}f, stars={sj.stars}, L{sj.level}A{sj.area}, act=0x{sj.action:x}, at={sj.action_timer}, rng=0x{sj.rng:04x})", flush=True)

    # Extract visit segments from verified .m64s!
    specs_src = [
        ("V095_RR_S1",   os.path.join(ROOT, "tools/jp_port/chain/v095.m64"), 142001, False, True),
        ("V096_RR_S2",   os.path.join(ROOT, "runs/old_star_opt/scout-4/v096_opt.m64"), 142786, False, False),
        ("V097_RR_S3",   os.path.join(ROOT, "tools/jp_port/chain/v097.m64"), 142786, False, False),
        ("V098_RR_S4",   os.path.join(ROOT, "tools/jp_port/chain/v098.m64"), 143647, False, False),
        ("V099_RR_S5",   os.path.join(ROOT, "tools/jp_port/chain/v099.m64"), 144639, False, False),
        ("V100_TTC_S3",  os.path.join(ROOT, "tools/jp_port/chain/v100.m64"), 145317, True,  False),
        ("V103_TTC_S1",  os.path.join(ROOT, "runs/TTC_rng_free_rocket_JP.m64"), 145950, True, False),
        ("V104_TTC_S2",  os.path.join(ROOT, "runs/old_star_opt/scout-3/v104_ttc_s2_fast1_rocket_opt.m64"), 145950, True, False),
        ("V105_TTC_S5",  os.path.join(ROOT, "runs/old_star_opt/scout-3/v105_ttc_s5_fast1_rocket_opt.m64"), 145950, True, False),
        ("V102_TTC_S4",  os.path.join(ROOT, "runs/old_star_opt/scout-3/v102_ttc_s4_fast1_rocket_opt.m64"), 145950, True, False),
        ("V101_TTC_100c",os.path.join(ROOT, "runs/old_star_opt/tas120-explorer/ttc_exact/v101_100c_s6_slow0_opt.m64"), 145950, True, False),
        ("V106_WMotR",   os.path.join(ROOT, "tools/jp_port/chain/v106.m64"), 145950, False, False),
        ("V107_BitS",    os.path.join(ROOT, "runs/old_star_opt/coin100-runner/v107_reconv.m64"), 147446, False, False),
    ]

    # Replay chain/v106 ONCE to snapshot every prefix boundary in 1 fast pass!
    _, full106 = jp_core.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v106.m64"))
    need_plens = sorted(set(plen for _, _, plen, _, _ in specs_src))
    snap_cache: Dict[int, bytes] = {}
    gc = gen_jp.create_game()
    for fi, pad in enumerate(full106):
        if fi in need_plens:
            snap_cache[fi] = save_snapshot(gc)
        gc.step_game(pad)
    if len(full106) in need_plens:
        snap_cache[len(full106)] = save_snapshot(gc)

    infos: Dict[str, Dict[str, Any]] = {}
    for name, mp, plen, _, _ in specs_src:
        infos[name] = split_visit_segments(gen_jp, mp, plen, snap_cache=snap_cache)
        dm = [f"c{k}=0x{infos[name]['delta_mask'][k]:02x}" for k in range(len(infos[name]["delta_mask"])) if infos[name]["delta_mask"][k]]
        print(f"  Loaded {name:14s}: len={len(infos[name]['slice']):5d}f act={infos[name]['target_act']} ttc={infos[name]['target_ttc_spd']} delta={dm}", flush=True)

    # Use V097's clean L6A2->L15A2 RR re-entry walk for V095 (since chain/v095 began inside L15A2!)
    rr_hub_walk = infos["V097_RR_S3"]["slice"][: infos["V097_RR_S3"]["as_idx"] + 2]
    rr_hub_ctrl = infos["V097_RR_S3"]["ctrl_idx"]

    logs = []
    for name, mp, plen, is_ttc, needs_rr_hub in specs_src:
        snap = save_snapshot(g)
        info = infos[name]
        trim_land = (name != "V107_BitS")
        ok, mode, out_p, meta = splice_3f_visit(
            g, sj, snap, info,
            hub_walk_override=(rr_hub_walk if needs_rr_hub else None),
            hub_ctrl_override=(rr_hub_ctrl if needs_rr_hub else None),
            match_ttc_speed=is_ttc,
            wait_step=(15 if is_ttc else 1),
            max_wait=380,
            trim_to_landing=trim_land,
        )
        if not ok:
            raise RuntimeError(f"FAILED splicing {name} at cum={len(compiled)}f stars={sj.stars} L{sj.level}A{sj.area} rng=0x{sj.rng:04x}")
        load_snapshot(g, snap)
        for p in out_p:
            g.step_game(p)
        compiled.extend(out_p)
        rm = read_save_stars_bytes(sj)
        logs.append({
            "visit": name,
            "mode": mode,
            "dur_f": len(out_p),
            "cum_frames": len(compiled),
            "stars": int(sj.stars),
            "rr_mask": f"0x{rm[15]:02x}",
            "ttc_mask": f"0x{rm[14]:02x}",
            "wmotr_mask": f"0x{rm[23]:02x}",
            "bits_mask": f"0x{rm[18]:02x}",
            "exit": f"L{sj.level}A{sj.area}",
            "rng": f"0x{sj.rng:04x}",
        })
        print(f"  [OK] {name:14s} ({mode:14s}) dur={len(out_p):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} rr=0x{rm[15]:02x} ttc=0x{rm[14]:02x} -> L{sj.level}A{sj.area} rng=0x{sj.rng:04x}", flush=True)

    # Append V108 Bowser 3 fight (`L34A1` -> `ACT_JUMBO_STAR_CUTSCENE 0x1909`) via live LockstepSession against US 7310M!
    gen_us = jp_core.SM64GameGenerator.from_file(jp_core.US_ROM)
    _, us_pads = jp_core.load_m64(jp_core.US_M64)
    rt = json.load(open(jp_core.ROUTE_JSON))
    g_us = gen_us.create_game()
    su = jp_core.FastState(g_us, jp_core.US)
    u_en = rt["visits"][107]["exit_frame"] - 100
    for i in range(u_en):
        g_us.step_game(us_pads[i])
    u_i = u_en
    while u_i < len(us_pads) and not (su.level == 34 and su.area == 1 and su.action == 0x1924):
        g_us.step_game(us_pads[u_i]); u_i += 1
    sess = jp_core.LockstepSession(g_us, u_i, g, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=gen_jp)
    for _ in range(1500):
        sess.step_once()
        if sj.action == 0x00001909:
            break
    if sj.action != 0x00001909:
        raise RuntimeError(f"FAILED V108 Bowser 3 Grand Star! end L{sj.level}A{sj.area} act=0x{sj.action:x}")
    v108_pads = list(sess.jp_pads)
    compiled.extend(v108_pads)
    rm = read_save_stars_bytes(sj)
    logs.append({
        "visit": "V108_Bowser3",
        "mode": "lockstep_7310m",
        "dur_f": len(v108_pads),
        "cum_frames": len(compiled),
        "stars": int(sj.stars),
        "rr_mask": f"0x{rm[15]:02x}",
        "ttc_mask": f"0x{rm[14]:02x}",
        "wmotr_mask": f"0x{rm[23]:02x}",
        "bits_mask": f"0x{rm[18]:02x}",
        "exit": f"L{sj.level}A{sj.area}",
        "rng": f"0x{sj.rng:04x}",
    })
    print(f"  [OK] V108_Bowser3   (lockstep_7310m) dur={len(v108_pads):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} GRAND STAR (0x{sj.action:x})!", flush=True)

    out_m64 = os.path.join(OUT_DIR, "fast_3f_bits_bowser3_grandstar_jp.m64")
    jp_core.save_m64(out_m64, hdr, compiled)
    fix_jp_m64_header(out_m64)

    # Independent continuous Frame-0 JP WASM verification!
    print(f"\nRunning independent Frame-0 JP WASM replay on {out_m64} ({len(compiled)}f)...", flush=True)
    gv = gen_jp.create_game()
    sv = jp_core.FastState(gv, jp_core.JP)
    for p in compiled:
        gv.step_game(p)
    rm = read_save_stars_bytes(sv)
    passed = (
        int(sv.stars) == 106
        and rm[15] == 0x7F
        and rm[14] == 0x7F
        and (rm[23] & 0x01) == 0x01
        and (rm[18] & 0x01) == 0x01
        and int(sv.level) == 34
        and int(sv.area) == 1
        and int(sv.action) == 0x00001909
    )
    rep = {
        "out_m64": out_m64,
        "passed_frame0": passed,
        "total_frames": len(compiled),
        "segment_v093_v108_frames": len(compiled) - 141243,
        "stars": int(sv.stars),
        "stars_added_3f_bits": int(sv.stars) - 89,
        "rr_mask": f"0x{rm[15]:02x}",
        "ttc_mask": f"0x{rm[14]:02x}",
        "wmotr_mask": f"0x{rm[23]:02x}",
        "bits_mask": f"0x{rm[18]:02x}",
        "grand_star_cutscene": (int(sv.action) == 0x00001909),
        "end_state": {"lv": int(sv.level), "ar": int(sv.area), "act": f"0x{sv.action:x}", "rng": f"0x{sv.rng:04x}"},
        "elapsed_s": round(time.time() - t0, 1),
        "visits": logs,
    }
    rep_path = os.path.join(OUT_DIR, "fast_3f_bits_bowser3_grandstar_jp_report.json")
    with open(rep_path, "w") as f:
        json.dump(rep, f, indent=2)
    print(f"\n=== 3F + BitS + BOWSER 3 GRAND STAR RESULT ===")
    print(f"  Frame-0 Verified: {passed} | stars={sv.stars} (+17★ over chain/v092 89★, +10★ over chain/v106 96★!)")
    print(f"  Course Masks    : RR=0x{rm[15]:02x} (7/7!) TTC=0x{rm[14]:02x} (7/7!) WMotR=0x{rm[23]:02x} BitS=0x{rm[18]:02x} -> L{sv.level}A{sv.area} act=0x{sv.action:x} (GRAND STAR!)")
    print(f"  Total Frames    : {len(compiled):,}f (V093..V108 = {len(compiled)-141243:,}f)")
    print(f"  Outputs         : {out_m64} | {rep_path}")


if __name__ == "__main__":
    main()
