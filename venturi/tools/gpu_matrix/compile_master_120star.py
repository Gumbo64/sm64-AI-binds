#!/usr/bin/env python3
"""Continuous Frame-0 120/120★ Pass-2 Master Compiler (`V000..V108 -> Bowser 3 Grand Star 0x1909`).

Assembles the full 120-star JP `.m64` continuously from Frame 0 (ZERO RAM edits, JP 0x400 header):
  1. Boots the fastest Frame-0 verified `103/103★` `V000..V092` (1F + Basement + JRB + 2F ALL 13/13 courses 7/7!) base:
       auto-selects `fast_2f_all4_onpace_v2.m64` if present, else `#361` `fast_2f_all4_onpace.m64` (`122,130f`, `103★`).
  2. Runs `#344` `apply_v093_and_v094(g, sj, variant="auto")` (`3F Toad` + `V094 RR:100c+S6`, `0xf620 +12f` or `0x88bd +212f` -> `106★`, `RR=0x60`).
     - If `V094` exits at `0x0680`, splices `#341` `fast_3f_ALL5_TTC_r2_grandstar_v2.m64[144414:]` (`14,203f`) 100% verbatim -> `120/120★`!
     - Else runs `V095` (`sf=0`) -> optimal `2-of-4` RR pair (incl. `V097` setting `sf:0->4`) -> `V100` -> `V106 WMotR` ->
       `WMotR->TTC` exact `0x7316` dial -> `#338` unbroken `ALL-5 TTC RANDOM=2` (`4,029f`, `V101 +23f` + `V102..V105 +0f`, `TTC=0x7f`) ->
       `TTC->RR` climb -> remaining 2 RR stars (`V096_onpace -35f` + `V099`, `RR=0x7f`) ->
       `RR->70★Door->BitS` (`V107`, `120/120★`!) -> `V108 Bowser 3` (`+0f` -> `L34A1 act=0x1909` Grand Star!).
  3. Independently verifies from Frame 0 on `baserom.jp.z64`: `stars == 120`, ALL 15/15 main courses `== 0x7f`, `WMotR/BitS` collected, `L34A1 act == 0x1909`.
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
from typing import Any, Dict, List, Tuple

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.compile_3f_bits import AS_TMR_OFF, splice_3f_visit, split_visit_segments
from gpu_matrix.compile_master_pass2 import TTC_SPD_OFF, steer_3f
from gpu_matrix.compile_unified_v073 import dismiss_to_idle, rng_dist
from gpu_matrix.pass2_compiler import CHAIN, OUT_DIR, ROOT, read_save_stars_bytes, star_mask_superset
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from gpu_matrix.state_hash import load_snapshot, save_snapshot

A_BTN, B_BTN, Z_BTN = jp_core.A_BTN, jp_core.B_BTN, 0x2000
NEUT = jp_core.NEUTRAL_PAD
AS_INIT_OFF = jp_core.JP["sInitSelectedActNum"]


def dial_wmotr_to_l14a2_0x7316(g, sj, snap_v106_exit: bytes, max_rem: int = 3500) -> Tuple[bool, List[jp_core.GamePad], Dict[str, Any]]:
    """From `V106_WMotR` exit (`L6A2`), walk off WMotR alcove onto `y=2253` floor -> dust-dial to `rem==4t` ->
    `0`-dust slow-walk + `4t` Backflip into EXACT `L14A2 rng=0x7316, spd=2`!"""
    load_snapshot(g, snap_v106_exit)
    out: List[jp_core.GamePad] = dismiss_to_idle(g, sj)
    for _ in range(300):
        if sj.pos[1] < 2300.0 and sj.pos[0] < 300.0:
            break
        if sj.pos[0] > 1400.0:
            btn = A_BTN if (1750.0 < sj.pos[0] < 2200.0 and sj.action == 0x04000440) else 0
            p = steer_3f(sj, -205.0, 5886.0, btn, 127.0)
        else:
            p = steer_3f(sj, -205.0, 6700.0, 0, 127.0)
        g.step_game(p); out.append(p)
    rem_floor = int(rng_dist(sj.rng, 0x7316))
    if rem_floor % 4 != 0 or rem_floor > max_rem:
        return False, [], {"err": f"rem_floor={rem_floor} (m4={rem_floor%4})"}

    k_sk = 0
    while rng_dist(sj.rng, 0x7316) > 24 and k_sk < 2000:
        ang = k_sk * 0.45
        p = steer_3f(sj, -205.0 + 300.0 * math.cos(ang), 6650.0 + 200.0 * math.sin(ang), 0, 127.0)
        g.step_game(p); out.append(p); k_sk += 1
    for _ in range(25):
        if sj.action == jp_core.ACT_IDLE:
            break
        g.step_game(NEUT); out.append(NEUT)
    guard = 0
    while rng_dist(sj.rng, 0x7316) > 4 and rng_dist(sj.rng, 0x7316) < 1000 and guard < 160:
        g.step_game(jp_core.GamePad(0, 127, 0)); out.append(jp_core.GamePad(0, 127, 0)); guard += 1
        if rng_dist(sj.rng, 0x7316) == 4:
            break
    for _ in range(25):
        if sj.action == jp_core.ACT_IDLE:
            break
        g.step_game(NEUT); out.append(NEUT)
    if rng_dist(sj.rng, 0x7316) != 4:
        return False, [], {"err": f"post_dust_rem={int(rng_dist(sj.rng, 0x7316))}"}

    # 0-dust slow-walk to (-205, 6960) -> stop -> slow-turn north -> stop
    for _ in range(320):
        if abs(sj.pos[0] + 205.0) < 15.0 and sj.pos[2] >= 6960.0:
            break
        p = steer_3f(sj, -205.0, 6975.0, 0, 35.0)
        g.step_game(p); out.append(p)
    for _ in range(25):
        if sj.action == jp_core.ACT_IDLE:
            break
        g.step_game(NEUT); out.append(NEUT)
    for _ in range(10):
        p = steer_3f(sj, -205.0, 6000.0, 0, 20.0)
        g.step_game(p); out.append(p)
    for _ in range(20):
        if sj.action == jp_core.ACT_IDLE:
            break
        g.step_game(NEUT); out.append(NEUT)
    if rng_dist(sj.rng, 0x7316) != 4:
        return False, [], {"err": f"slow_walk_leaked rem={int(rng_dist(sj.rng, 0x7316))}"}

    sn_bf = save_snapshot(g)
    for w in range(0, 380, 10):
        load_snapshot(g, sn_bf)
        t_bf: List[jp_core.GamePad] = [NEUT] * w
        for p in t_bf:
            g.step_game(p)
        for _ in range(3):
            p = jp_core.GamePad(Z_BTN, 0, 0); g.step_game(p); t_bf.append(p)
        prev_a = False
        for k in range(160):
            if sj.level == 14 and sj.area == 2:
                if sj.rng == 0x7316 and jp_core.read_i16(sj.base, TTC_SPD_OFF) == 2:
                    out.extend(t_bf)
                    return True, out, {"rem_floor": rem_floor, "w": w, "dial_f": len(out)}
                break
            if k < 4:
                p = steer_3f(sj, -205.0, 7500.0, Z_BTN | A_BTN, 127.0)
            elif sj.action == 0x01000883:
                p = steer_3f(sj, -205.0, 7500.0, A_BTN if sj.vel[1] > 0 else 0, 127.0)
            elif sj.pos[1] >= 2690.0:
                if sj.action == 0x03000880:
                    p = steer_3f(sj, -205.0, 7500.0, A_BTN if sj.vel[1] > 0 else 0, 127.0)
                elif sj.action in (0x04000440, 0x0C400201) and sj.pos[2] > 7120.0 and not prev_a:
                    p = steer_3f(sj, -205.0, 7500.0, A_BTN, 35.0)
                else:
                    p = steer_3f(sj, -205.0, 7500.0, 0, 35.0)
            else:
                p = steer_3f(sj, -205.0, 7500.0, 0, 35.0)
            prev_a = bool(p.button & A_BTN)
            g.step_game(p); t_bf.append(p)
    return False, [], {"err": "failed_backflip_0x7316"}


def climb_ttc_to_rr_act_select(g, sj) -> Tuple[bool, List[jp_core.GamePad]]:
    """From `L6A2` TTC exit (`V105`), climb to `L15A2` RR Act Select (`AS_TMR >= 10`), matching `#338` `build_all5_r2_grandstar.py`."""
    out = dismiss_to_idle(g, sj)
    stage = 0
    prev_a = False
    for _ in range(420):
        if sj.level == 15 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 10:
            return True, out
        if sj.level == 15:
            g.step_game(NEUT); out.append(NEUT); continue
        x, y, z = sj.pos; act = sj.action
        btn = 0
        if stage == 0:
            tx, tz = (-1180.0, 6800.0)
            if x < -1050.0:
                stage = 1
        if stage == 1:
            if act in (0x000008A7, 0x03000886):
                tx, tz = (-3000.0, 6800.0); btn = A_BTN; stage = 2
            else:
                tx, tz = (-1518.0, 7250.0)
                if act == 0x04000440 and sj.fvel > 12.0 and x < -1340.0:
                    btn = Z_BTN
                elif act == 0x04808459:
                    btn = Z_BTN | A_BTN
        elif stage == 2:
            if y >= 2755.0 and act in (0x04000440, 0x04000470, 0x04000471, 0x0C000232, 0x0C400201):
                stage = 3
            elif y < 2300.0 and act in (0x04000440, 0x04000470, 0x04000471):
                stage = 0
            tx, tz = (-3000.0, 6800.0)
            if act in (0x00800345, 0x00880456):
                btn = A_BTN if not prev_a else 0
            elif act == 0x03000886 and sj.vel[1] > 0:
                btn = A_BTN
        if stage == 3:
            if x < -2480.0 and y >= 2950.0:
                stage = 4
            else:
                tx, tz = (-2550.0, 5950.0)
                if act in (0x00800345, 0x00880456):
                    btn = A_BTN if not prev_a else 0
                elif x <= -2165.0:
                    if act == 0x04000440 and sj.fvel >= 26.0:
                        btn = Z_BTN
                    elif act == 0x04808459:
                        btn = Z_BTN | A_BTN
                    elif act == 0x03000888 and sj.vel[1] > 0:
                        btn = A_BTN
                if y < 2350.0 and act in (0x04000440, 0x04000470):
                    stage = 0
        if stage == 4:
            tx, tz = (-3431.0, 5834.0)
            if -3000.0 < x < -2800.0 and act == 0x04000440:
                btn = B_BTN
            elif act == 0x00880456:
                btn = A_BTN if not prev_a else 0
            elif x <= -3150.0 and act == 0x04000440 and not prev_a:
                btn = A_BTN
        prev_a = (btn == A_BTN)
        p = steer_3f(sj, tx, tz, btn, 127.0)
        g.step_game(p); out.append(p)
    return False, out


def walk_rr_to_bits_and_run_v107(g, sj, v107_sl: List[jp_core.GamePad]) -> Tuple[bool, List[jp_core.GamePad]]:
    """From `L6A2` RR exit -> 70★ Door -> Endless Stairs -> `L21A1` -> `V107_BitS` -> `L34A1`!"""
    out = dismiss_to_idle(g, sj)
    saw_door = False
    for _ in range(320):
        if sj.action == 0x00001331:
            saw_door = True; g.step_game(NEUT); out.append(NEUT); continue
        if saw_door and sj.action != 0x00001331:
            break
        x, y, z = sj.pos; act = sj.action
        if z > 5420.0:
            btn = Z_BTN if (act == 0x04000440 and sj.fvel > 16.0 and x > -2650.0) else (Z_BTN | A_BTN if act == 0x04808459 else 0)
            p = steer_3f(sj, -1250.0, 4750.0, btn)
        elif x < -1350.0:
            btn = A_BTN if (y < 2750.0 and act in (0x04000440, 0x04000470, 0x04000471)) else (A_BTN if (act in (0x03000880, 0x03000881) and sj.vel[1] > 0) else 0)
            p = steer_3f(sj, -1250.0, 4750.0, btn)
        elif y < 3120.0:
            btn = A_BTN if act in (0x04000440, 0x04000470, 0x04000471) else (A_BTN if (act in (0x03000880, 0x03000881, 0x01000882) and sj.vel[1] > 0) else 0)
            p = steer_3f(sj, -550.0, 4050.0, btn)
        else:
            p = steer_3f(sj, -205.0, 3600.0, 0)
        g.step_game(p); out.append(p)
    if not saw_door:
        return False, out
    for k in range(550):
        if sj.level == 21 and sj.area == 1 and sj.action == 0x1932:
            break
        if sj.level == 21:
            g.step_game(NEUT); out.append(NEUT); continue
        tx, tz = (-255.0, -3402.0) if sj.pos[2] < -2900.0 else (-205.0, sj.pos[2] - 350.0)
        btn = A_BTN if (-3150.0 < sj.pos[2] < -3050.0 and sj.action == 0x04000440 and k % 12 == 0) else 0
        p = steer_3f(sj, tx, tz, btn)
        g.step_game(p); out.append(p)
    if not (sj.level == 21 and sj.area == 1 and sj.action == 0x1932):
        return False, out

    sn_l21 = save_snapshot(g)
    for off in (0, -1, 1, -2, 2):
        load_snapshot(g, sn_l21)
        tail107: List[jp_core.GamePad] = ([NEUT] * off) if off > 0 else []
        for p in tail107:
            g.step_game(p)
        for p in v107_sl[423 + (0 if off >= 0 else -off):]:
            g.step_game(p); tail107.append(p)
        if sj.level == 34 and sj.area == 1 and (read_save_stars_bytes(sj)[18] & 0x01) == 0x01:
            out.extend(tail107)
            return True, out
    return False, out


def main():
    t0 = time.time()
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    gen_us = jp_core.SM64GameGenerator.from_file(jp_core.US_ROM)
    _, us_pads = jp_core.load_m64(jp_core.US_M64)
    rt = json.load(open(jp_core.ROUTE_JSON))["visits"]

    # 1. Boot fastest verified 103★ (V000..V092, ALL 13 courses through 2F 7/7!) base (auto-selects highest vN)
    f2_dir = os.path.join(ROOT, "runs/old_star_opt/scout-6/2f_onpace")
    cands = [os.path.join(f2_dir, f"fast_2f_all4_onpace_v{k}.m64") for k in range(9, 1, -1)] + [os.path.join(f2_dir, "fast_2f_all4_onpace.m64")]
    base_path = next(p for p in cands if os.path.exists(p))
    hdr, base_pads = jp_core.load_m64(base_path)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in base_pads:
        g.step_game(p)
    compiled: List[jp_core.GamePad] = list(base_pads)
    logs: List[Dict[str, Any]] = [{
        "segment": f"BASE_{os.path.basename(base_path)}",
        "dur_f": len(base_pads),
        "cum_frames": len(compiled),
        "stars": int(sj.stars),
        "rng": f"0x{sj.rng:04x}",
    }]
    print(f"[BOOT] {os.path.basename(base_path)}: {len(compiled):,}f stars={sj.stars} L{sj.level}A{sj.area} act=0x{sj.action:x} rng=0x{sj.rng:04x}", flush=True)

    # 2. Run `#344` `apply_v093_and_v094(g, sj, variant="auto")` (`3F Toad` + `V094 RR:100c+S6`, `106★`, `RR=0x60`)
    v94_dir = os.path.join(ROOT, "runs/old_star_opt/scout-1/v094_exact_and_subzero")
    if v94_dir not in sys.path:
        sys.path.insert(0, v94_dir)
    import apply_v094_exact as V94_MOD
    p93_94, info94 = V94_MOD.apply_v093_and_v094(g, sj, variant="auto")
    compiled.extend(p93_94)
    sb = read_save_stars_bytes(sj)
    assert (sb[15] & 0x60) == 0x60 and sj.stars == 106, f"V094 failed! st={sj.stars} rr=0x{sb[15]:02x}"
    logs.append({"segment": "V093+V094_RR_100c", "mode": f"exact_{info94['variant']}", "dur_f": len(p93_94), "cum_frames": len(compiled), "stars": int(sj.stars), "rr": f"0x{sb[15]:02x}", "rng": f"0x{sj.rng:04x}", "meta": info94})
    print(f"  [OK] {'V093+V094_RR_100c':18s} (exact_{info94['variant']:8s}) dur={len(p93_94):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} rr=0x{sb[15]:02x} rng=0x{sj.rng:04x}", flush=True)

    # Fast-path 1: `#374` `apply_3f_v4` (`13,878f` Pure Ordering A, +0f dial, -379f vs v3!), else `#367` `apply_3f_v3`
    used_v2_verbatim = False
    v3_dir = os.path.join(ROOT, "runs/old_star_opt/scout-3/3f_v3_polish")
    if sj.rng in (0x16C3, 0x0680) and os.path.exists(v3_dir):
        if v3_dir not in sys.path:
            sys.path.insert(0, v3_dir)
        for vtag, mod_name, fn_name in (("v4", "apply_3f_v4", "apply_3f_v4"), ("v3", "apply_3f_v3", "apply_3f_v3")):
            if not os.path.exists(os.path.join(v3_dir, f"{mod_name}.py")):
                continue
            sn94 = save_snapshot(g)
            fn = getattr(__import__(mod_name, fromlist=[fn_name]), fn_name)
            p3f_vx, meta_vx = fn(g, sj, is_120_star=True)
            sb_e = read_save_stars_bytes(sj)
            if sj.stars == 120 and sj.level == 34 and sj.area == 1 and sj.action == 0x00001909 and sb_e[14] == 0x7F and sb_e[15] == 0x7F and (sb_e[18] & 0x01) == 0x01:
                compiled.extend(p3f_vx)
                used_v2_verbatim = True
                logs.append({"segment": f"3F_V095..V108_{vtag}", "mode": f"scout3_{vtag}_{meta_vx.get('anchor','auto')}", "dur_f": len(p3f_vx), "cum_frames": len(compiled), "stars": int(sj.stars), "act": f"0x{sj.action:x}", "meta": meta_vx})
                print(f"  [OK] {'3F_V095..V108_'+vtag:18s} (scout3_3f_{vtag}  ) dur={len(p3f_vx):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} GRAND STAR (0x{sj.action:x})!", flush=True)
                break
            load_snapshot(g, sn94)

    # Fast-path 2: if exit_rng == 0x0680 and v3 unavailable, splice `#341` `fast_3f_ALL5_TTC_r2_grandstar_v2.m64[144414:]`
    v2_3f_path = os.path.join(ROOT, "runs/old_star_opt/scout-1/ttc_random2/fast_3f_ALL5_TTC_r2_grandstar_v2.m64")
    if not used_v2_verbatim and sj.rng == 0x0680 and os.path.exists(v2_3f_path):
        sn94 = save_snapshot(g)
        _, v2_pads = jp_core.load_m64(v2_3f_path)
        tail_v2 = list(v2_pads[144414:])
        for pk in tail_v2:
            g.step_game(pk)
        sb_e = read_save_stars_bytes(sj)
        if sj.stars == 120 and sj.level == 34 and sj.area == 1 and sj.action == 0x00001909 and sb_e[14] == 0x7F and sb_e[15] == 0x7F:
            compiled.extend(tail_v2)
            used_v2_verbatim = True
            logs.append({"segment": "3F_V095..V108_v2", "mode": "verbatim_14203f", "dur_f": len(tail_v2), "cum_frames": len(compiled), "stars": int(sj.stars), "act": f"0x{sj.action:x}"})
            print(f"  [OK] {'3F_V095..V108_v2':18s} (verbatim      ) dur={len(tail_v2):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} GRAND STAR (0x{sj.action:x})!", flush=True)
        else:
            load_snapshot(g, sn94)

    if not used_v2_verbatim:
        # Cache chain/v106 snapshots for V095..V106
        _, ch106 = jp_core.load_m64(os.path.join(CHAIN, "v106.m64"))
        need = {142001, 142786, 143647, 144639, 145317, 145950}
        sc: Dict[int, bytes] = {}
        gc = gen_jp.create_game()
        for fi, pad in enumerate(ch106):
            if fi in need:
                sc[fi] = save_snapshot(gc)
            gc.step_game(pad)

        v96_mp = os.path.join(ROOT, "runs/old_star_opt/scout-4/v096_rr_s4_onpace.m64")
        i95 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v095.m64"), 142001, snap_cache=sc)
        i96 = split_visit_segments(gen_jp, v96_mp, 142786, snap_cache=sc)
        i97 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v097.m64"), 142786, snap_cache=sc)
        i98 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v098.m64"), 143647, snap_cache=sc)
        i99 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v099.m64"), 144639, snap_cache=sc)
        i100 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v100.m64"), 145317, snap_cache=sc)
        i106 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v106.m64"), 145950, snap_cache=sc)
        rr_hub_walk = i97["slice"][: i97["as_idx"] + 2]
        rr_hub_ctrl = i97["ctrl_idx"]

        def run_seg(name: str, inf: Dict[str, Any], is_ttc: bool = False, hub_ov=None, hub_ctrl=None):
            sn = save_snapshot(g)
            ok, mode, out_p, _ = splice_3f_visit(
                g, sj, sn, inf,
                hub_walk_override=hub_ov, hub_ctrl_override=hub_ctrl,
                match_ttc_speed=is_ttc, wait_step=(15 if is_ttc else 1),
                max_wait=380, trim_to_landing=True,
            )
            if not ok:
                raise RuntimeError(f"FAILED {name} at st={sj.stars} L{sj.level}A{sj.area} rng=0x{sj.rng:04x}")
            load_snapshot(g, sn)
            for pk in out_p:
                g.step_game(pk)
            compiled.extend(out_p)
            sbn = read_save_stars_bytes(sj)
            logs.append({"segment": name, "mode": mode, "dur_f": len(out_p), "cum_frames": len(compiled), "stars": int(sj.stars), "rr": f"0x{sbn[15]:02x}", "ttc": f"0x{sbn[14]:02x}", "rng": f"0x{sj.rng:04x}"})
            print(f"  [OK] {name:18s} ({mode:14s}) dur={len(out_p):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} rr=0x{sbn[15]:02x} ttc=0x{sbn[14]:02x} rng=0x{sj.rng:04x}", flush=True)

        # 3. V095_RR_S2 (sf=0 -> zero sf flips!)
        run_seg("V095_RR_S2", i95, hub_ov=rr_hub_walk, hub_ctrl=rr_hub_ctrl)
        sn_after_95 = save_snapshot(g)
        len_after_95 = len(compiled)
        logs_after_95 = len(logs)

        # 4. Choose best 2-of-4 RR pair (incl. V097 setting sf:0->4!) -> V100 -> V106 -> WMotR->TTC 0x7316!
        rr_infs = {96: ("V096_RR_S4", i96), 97: ("V097_RR_S5", i97), 98: ("V098_RR_S3", i98), 99: ("V099_RR_S6", i99)}
        all5_pkg = json.load(open(os.path.join(ROOT, "runs/old_star_opt/scout-1/ttc_random2/all5_ttc_random2_package.json")))
        all5_pads = [jp_core.GamePad(*x) for x in all5_pkg["v101_l14a2_to_l6a2_pads"]] + [jp_core.GamePad(*x) for x in all5_pkg["v102_to_v105_pads"]]

        chosen_rem_rr = None
        for pair in [(98, 97), (97, 98), (96, 97), (97, 96), (99, 97), (97, 99)]:
            load_snapshot(g, sn_after_95)
            del compiled[len_after_95:]
            del logs[logs_after_95:]
            for rvi in pair:
                rnm, rinf = rr_infs[rvi]
                run_seg(rnm, rinf)
            run_seg("V100_TTC_S3", i100, is_ttc=True)
            run_seg("V106_WMotR", i106)
            sn_106 = save_snapshot(g)
            ok_d, dial_p, meta_d = dial_wmotr_to_l14a2_0x7316(g, sj, sn_106, max_rem=3500)
            if ok_d:
                compiled.extend(dial_p)
                logs.append({"segment": "WMotR->TTC_0x7316", "mode": f"pair{pair}_w{meta_d['w']}", "dur_f": len(dial_p), "cum_frames": len(compiled), "stars": int(sj.stars), "meta": meta_d})
                print(f"  [OK] {'WMotR->TTC_0x7316':18s} (rem={meta_d['rem_floor']:4d}t w={meta_d['w']:3d}) dur={len(dial_p):5d}f cum={len(compiled):6d}f L{sj.level}A{sj.area} spd={jp_core.read_i16(sj.base, TTC_SPD_OFF)} rng=0x{sj.rng:04x}", flush=True)
                chosen_rem_rr = [v for v in (96, 98, 99) if v not in pair]
                break
            else:
                print(f"  [TRY pair={pair}] WMotR->TTC skipped ({meta_d.get('err')})", flush=True)
        if chosen_rem_rr is None:
            raise RuntimeError("No 2-of-4 RR pair hit L14A2 0x7316!")

        # 5. Replay `#338` unbroken ALL-5 TTC RANDOM=2 (`4,029f`, `V101 +23f` + `V102..V105 +0f` -> `TTC=0x7f 7/7`!)
        for pk in all5_pads:
            g.step_game(pk)
        compiled.extend(all5_pads)
        sb = read_save_stars_bytes(sj)
        assert sj.level == 6 and sj.area == 2 and sb[14] == 0x7F, f"ALL5 TTC failed! ttc=0x{sb[14]:02x}"
        logs.append({"segment": "ALL5_TTC_R2", "mode": "unbroken_4029f", "dur_f": len(all5_pads), "cum_frames": len(compiled), "stars": int(sj.stars), "ttc": f"0x{sb[14]:02x}", "rng": f"0x{sj.rng:04x}"})
        print(f"  [OK] {'ALL5_TTC_R2':18s} (unbroken_4029f) dur={len(all5_pads):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} ttc=0x{sb[14]:02x} rng=0x{sj.rng:04x}", flush=True)

        # 6. If remaining RR stars are [96, 99] and exit matches `#338` `fast_3f_ALL5_TTC_r2_grandstar.m64@154264`
        #    (`L6A2 act=0x1926 at=1 rr=0x67 ttc=0x7f sf=4 rng=0x2ce6`), splice its exact `4,116f` tail through
        #    `TTC->RR + V096 (-35f) + V099 (RR=0x7f) + RR->70★Door->BitS + V107 (120★)` straight into `L34A1 act=0x1924`,
        #    then run `120★` Bowser 3 (`V108`) via LockstepSession (Bowser 3 dialog differs at 120★ vs <120★!).
        v1_3f_path = os.path.join(ROOT, "runs/old_star_opt/scout-1/ttc_random2/fast_3f_ALL5_TTC_r2_grandstar.m64")
        used_v1_tail = False
        if chosen_rem_rr == [96, 99] and sj.rng == 0x2CE6 and os.path.exists(v1_3f_path):
            sn_105 = save_snapshot(g)
            _, v1_pads = jp_core.load_m64(v1_3f_path)
            tail_to_b3 = list(v1_pads[154264:158380])
            for pk in tail_to_b3:
                g.step_game(pk)
            sb_e = read_save_stars_bytes(sj)
            if sj.stars == 120 and sj.level == 34 and sj.area == 1 and sj.action == 0x1924 and sb_e[15] == 0x7F and sb_e[14] == 0x7F and (sb_e[18] & 0x01) == 0x01:
                compiled.extend(tail_to_b3)
                used_v1_tail = True
                logs.append({"segment": "V096+V099+V107_BitS", "mode": "s1_v1_verbatim_4116f", "dur_f": len(tail_to_b3), "cum_frames": len(compiled), "stars": int(sj.stars), "rr": f"0x{sb_e[15]:02x}", "ttc": f"0x{sb_e[14]:02x}", "bits": f"0x{sb_e[18]:02x}", "rng": f"0x{sj.rng:04x}"})
                print(f"  [OK] {'V096+V099+V107_BitS':18s} (s1_v1_verbatim) dur={len(tail_to_b3):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} rr=0x{sb_e[15]:02x} ttc=0x{sb_e[14]:02x} bits=0x{sb_e[18]:02x} -> L34A1!", flush=True)
            else:
                load_snapshot(g, sn_105)

        if not used_v1_tail:
            # General fallback: climb TTC -> RR, finish remaining 2 RR stars, walk RR -> BitS
            ok_cl, cl_pads = climb_ttc_to_rr_act_select(g, sj)
            if not ok_cl:
                raise RuntimeError(f"FAILED TTC->RR climb! L{sj.level}A{sj.area} pos={[round(v,1) for v in sj.pos]}")
            first_rr = chosen_rem_rr[0]
            rnm1, rinf1 = rr_infs[first_rr]
            cur_rr = g.read_memory(AS_INIT_OFF, 1)[0]
            target_act1 = rinf1["target_act"] or 1
            diff_a = target_act1 - cur_rr
            for _ in range(abs(diff_a)):
                sx = 127 if diff_a > 0 else -127
                for _ in range(2): g.step_game(jp_core.GamePad(0, sx, 0)); cl_pads.append(jp_core.GamePad(0, sx, 0))
                for _ in range(2): g.step_game(NEUT); cl_pads.append(NEUT)
            for kf in range(60):
                if sj.level == 15 and sj.area == 1 and sj.action == 0x1924:
                    break
                pk = jp_core.GamePad(A_BTN, 0, 0) if kf == 2 else NEUT
                g.step_game(pk); cl_pads.append(pk)
            ce1 = rinf1["ce_idx"] or 316
            for pk in rinf1["slice"][ce1:]:
                g.step_game(pk); cl_pads.append(pk)
                if sj.level == 6 and sj.area == 2 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and star_mask_superset(read_save_stars_bytes(sj), rinf1["delta_mask"]):
                    break
            sb = read_save_stars_bytes(sj)
            assert sj.level == 6 and sj.area == 2 and star_mask_superset(sb, rinf1["delta_mask"]), f"FAILED {rnm1} after TTC->RR climb! rr=0x{sb[15]:02x}"
            compiled.extend(cl_pads)
            logs.append({"segment": f"TTC->RR+{rnm1}", "mode": "climb_direct", "dur_f": len(cl_pads), "cum_frames": len(compiled), "stars": int(sj.stars), "rr": f"0x{sb[15]:02x}", "rng": f"0x{sj.rng:04x}"})
            print(f"  [OK] {'TTC->RR+'+rnm1:18s} (climb_direct  ) dur={len(cl_pads):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} rr=0x{sb[15]:02x} rng=0x{sj.rng:04x}", flush=True)

            for rem_vi in chosen_rem_rr[1:]:
                rnm_r, rinf_r = rr_infs[rem_vi]
                run_seg(rnm_r, rinf_r)
            assert read_save_stars_bytes(sj)[15] == 0x7F and sj.stars == 119, f"Expected 119★ RR=0x7f, got st={sj.stars} rr=0x{read_save_stars_bytes(sj)[15]:02x}"

            _, p107_full = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/coin100-runner/v107_reconv.m64"))
            v107_sl = list(p107_full[147446:])
            ok_107, p107_out = walk_rr_to_bits_and_run_v107(g, sj, v107_sl)
            if not ok_107:
                raise RuntimeError(f"FAILED RR->BitS V107! L{sj.level}A{sj.area} st={sj.stars}")
            compiled.extend(p107_out)
            sb = read_save_stars_bytes(sj)
            logs.append({"segment": "V107_BitS", "mode": "rr_to_bits", "dur_f": len(p107_out), "cum_frames": len(compiled), "stars": int(sj.stars), "bits": f"0x{sb[18]:02x}", "rng": f"0x{sj.rng:04x}"})
            print(f"  [OK] {'V107_BitS':18s} (rr_to_bits    ) dur={len(p107_out):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} bits=0x{sb[18]:02x} -> L{sj.level}A{sj.area}", flush=True)

        # 7. Run 120★ V108 Bowser 3 (`L34A1 act=0x1924 -> act=0x1909` Grand Star!) via 120★ US 7310M LockstepSession!
        g_us = gen_us.create_game()
        su = jp_core.FastState(g_us, jp_core.US)
        u_en = rt[107]["exit_frame"] - 100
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
            raise RuntimeError(f"FAILED V108 Bowser 3 Grand Star! L{sj.level}A{sj.area} act=0x{sj.action:x}")
        v108_pads = list(sess.jp_pads)
        compiled.extend(v108_pads)
        logs.append({"segment": "V108_Bowser3", "mode": "lockstep_7310m_120star", "dur_f": len(v108_pads), "cum_frames": len(compiled), "stars": int(sj.stars), "act": f"0x{sj.action:x}", "rng": f"0x{sj.rng:04x}"})
        print(f"  [OK] {'V108_Bowser3':18s} (lockstep_120★ ) dur={len(v108_pads):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} GRAND STAR (0x{sj.action:x})!", flush=True)

    # Save & Full Independent Continuous Frame-0 JP WASM Verification!
    out_m64 = os.path.join(OUT_DIR, "master_pass2_120star_jp.m64")
    jp_core.save_m64(out_m64, hdr, compiled)
    fix_jp_m64_header(out_m64)

    print(f"\nRunning independent continuous Frame-0 JP WASM replay on {out_m64} ({len(compiled):,}f)...", flush=True)
    gv = gen_jp.create_game()
    sv = jp_core.FastState(gv, jp_core.JP)
    for pk in compiled:
        gv.step_game(pk)
    mv = read_save_stars_bytes(sv)
    main15_all7 = all(mv[c] == 0x7F for c in range(1, 16))
    passed = (
        int(sv.stars) == 120
        and main15_all7
        and int(sv.level) == 34
        and int(sv.area) == 1
        and int(sv.action) == 0x00001909
    )
    course_names = [
        "castle", "bob", "wf", "jrb", "ccm", "bbh", "hmc", "lll",
        "ssl", "ddd", "sl", "wdw", "ttm", "thi", "ttc", "rr",
        "bitdw", "bitfs", "bits", "pss", "cotmc", "totwc", "vcutm", "wmotr", "sa",
    ]
    rep = {
        "out_m64": out_m64,
        "base_103star": os.path.basename(base_path),
        "passed_frame0": passed,
        "total_frames": len(compiled),
        "pass1_frames": 284582,
        "saved_vs_pass1_frames": 284582 - len(compiled),
        "us_7310m_frames": 128808,
        "delta_vs_us_7310m_frames": len(compiled) - 128808,
        "stars": int(sv.stars),
        "main15_all_7of7": main15_all7,
        "grand_star_cutscene": (int(sv.action) == 0x00001909),
        "save_masks": {course_names[i]: f"0x{mv[i]:02x}" for i in range(len(course_names))},
        "end_state": {"lv": int(sv.level), "ar": int(sv.area), "act": f"0x{sv.action:x}", "rng": f"0x{sv.rng:04x}"},
        "elapsed_s": round(time.time() - t0, 1),
        "segments": logs,
    }
    rep_path = os.path.join(OUT_DIR, "master_pass2_120star_jp_report.json")
    with open(rep_path, "w") as f:
        json.dump(rep, f, indent=2)
    print(f"\n=== MASTER PASS-2 CONTINUOUS FRAME-0 120/120* (`V000..V108` -> GRAND STAR 0x1909) ===")
    print(f"  Frame-0 Verified: {passed} | stars={sv.stars}/120 | main15_7of7={main15_all7} | L{sv.level}A{sv.area} act=0x{sv.action:x}")
    print(f"  TOTAL FRAMES    : {len(compiled):,}f ({len(compiled)/30:.1f}s) | SAVED {284582-len(compiled):,}f ({(284582-len(compiled))/30:.1f}s) vs Pass 1!")
    print(f"  vs US 7310M     : {len(compiled)-128808:+,d}f (US=128,808f)")
    if not passed:
        raise RuntimeError(f"Frame-0 120-star verification FAILED! stars={sv.stars} main15={main15_all7} act=0x{sv.action:x}")


if __name__ == "__main__":
    main()
