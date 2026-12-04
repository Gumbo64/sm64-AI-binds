#!/usr/bin/env python3
"""Live Master Pass-2 Continuous Frame-0 Prototype Compiler (`V000..V108` -> Bowser 3 Grand Star `L34A1 act=0x1909`!).

Chains our fastest independently Frame-0 verified checkpoints into ONE single continuous Frame-0 JP `.m64`:
  1. `V000..V073` (`78★`, `BBH/HMC/LLL/SSL/TTM ALL 7/7`):
       automatically boots `unified_v000_v073_78star_jp.m64` if present & verified, else `milestone2_v000_v073_78star_jp.m64` (`117,867f`, `-12,285f` vs `chain/v073`).
  2. `V074..V092` (2F: `THI` + `SL` + `WDW`, including `V075 +80f`, `V080 -21f`, `V087 +1f`, `V088 769f (+15f)` + `V081/V091` Pareto fallback).
  3. `V093..V108` (3F + BitS + Bowser 3 Grand Star `0x1909`!):
       `V093 Toad` + `V094..V099 RR (7/7!)` + `V100..V105 TTC (7/7!, Quadruple FAST=1 Pendulum Rocket)` + `V106 WMotR` + `V107 BitS (+8f 10/10)` + `V108 Bowser 3 (+0f Grand Star 0x1909!)`.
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
from gpu_matrix.compile_2f import try_wdw_high_water_lockstep
from gpu_matrix.compile_3f_bits import (
    AS_TMR_OFF,
    select_act_and_enter,
    splice_3f_visit,
    split_visit_segments,
)
from gpu_matrix.compile_unified_v073 import dismiss_to_idle, rng_dist
from gpu_matrix.pass2_compiler import (
    CHAIN,
    OUT_DIR,
    ROOT,
    extract_chain_specs,
    read_save_stars_bytes,
    star_mask_superset,
    try_hub_gp_reenter,
    try_shifted_slice,
)
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from gpu_matrix.state_hash import load_snapshot, save_snapshot

TTC_SPD_OFF = jp_core.JP["gTTCSpeedSetting"]


def steer_3f(sj: jp_core.FastState, tx: float, tz: float, btn: int = 0, mag: float = 127.0) -> jp_core.GamePad:
    yaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
    cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    return jp_core.GamePad(
        btn,
        int(max(-127, min(127, round(-mag * math.sin(rel))))),
        int(max(-127, min(127, round(mag * math.cos(rel))))),
    )


def run_wmotr_to_all5_ttc_and_bits(
    g, sj, snap_v106_exit: bytes, v107_sl: List[jp_core.GamePad], all5_pkg: Dict[str, Any]
) -> Tuple[bool, List[jp_core.GamePad], Dict[str, Any]]:
    """From `V106_WMotR` exit (`L6A2`), walk off WMotR alcove -> dust-dial to `rem_0x7316 == 4t` ->
    `0`-dust slow-walk + `4t` Backflip into EXACT `L14A2 rng=0x7316, spd=2` ->
    replay `#338` unbroken ALL-5 TTC `RANDOM=2` block (`4,029f`, `V101 +23f` + `V102..V105 +0f`) ->
    walk `TTC -> 70★ Door -> BitS L21A1` -> `V107_BitS` -> `L34A1`!"""
    load_snapshot(g, snap_v106_exit)
    out: List[jp_core.GamePad] = dismiss_to_idle(g, sj)
    # Walk off WMotR alcove onto y=2253 floor
    for _ in range(300):
        if sj.pos[1] < 2300.0 and sj.pos[0] < 300.0:
            break
        if sj.pos[0] > 1400.0:
            btn = jp_core.A_BTN if (1750.0 < sj.pos[0] < 2200.0 and sj.action == 0x04000440) else 0
            p = steer_3f(sj, -205.0, 5886.0, btn, 127.0)
        else:
            p = steer_3f(sj, -205.0, 6700.0, 0, 127.0)
        g.step_game(p); out.append(p)
    rem_floor = rng_dist(sj.rng, 0x7316)
    if rem_floor % 4 != 0 or rem_floor > 12000:
        return False, [], {"err": f"rem_floor={rem_floor} (m4={rem_floor%4})"}

    # Continuous open-floor dust circle near (-205, 6650) (`~2.46t/f`, zero wall hits!) until rem <= 24t!
    k_sk = 0
    while rng_dist(sj.rng, 0x7316) > 24 and k_sk < 3600:
        ang = k_sk * 0.45
        p = steer_3f(sj, -205.0 + 300.0 * math.cos(ang), 6650.0 + 200.0 * math.sin(ang), 0, 127.0)
        g.step_game(p); out.append(p); k_sk += 1
    for _ in range(25):
        if sj.action == jp_core.ACT_IDLE:
            break
        g.step_game(jp_core.NEUTRAL_PAD); out.append(jp_core.NEUTRAL_PAD)
    # Burn exact remaining 4t ticks to rem == 4t!
    guard = 0
    while rng_dist(sj.rng, 0x7316) > 4 and rng_dist(sj.rng, 0x7316) < 1000 and guard < 160:
        g.step_game(jp_core.GamePad(0, 127, 0)); out.append(jp_core.GamePad(0, 127, 0)); guard += 1
        if rng_dist(sj.rng, 0x7316) == 4:
            break
    for _ in range(25):
        if sj.action == jp_core.ACT_IDLE:
            break
        g.step_game(jp_core.NEUTRAL_PAD); out.append(jp_core.NEUTRAL_PAD)
    if rng_dist(sj.rng, 0x7316) != 4:
        return False, [], {"err": f"post_dust_rem={rng_dist(sj.rng, 0x7316)}"}

    # 0-dust slow-walk (mag=35) to (-205, 6960) -> stop -> slow-turn north (mag=20) -> stop!
    for _ in range(320):
        if abs(sj.pos[0] + 205.0) < 15.0 and sj.pos[2] >= 6960.0:
            break
        p = steer_3f(sj, -205.0, 6975.0, 0, 35.0)
        g.step_game(p); out.append(p)
    for _ in range(25):
        if sj.action == jp_core.ACT_IDLE:
            break
        g.step_game(jp_core.NEUTRAL_PAD); out.append(jp_core.NEUTRAL_PAD)
    for _ in range(10):
        p = steer_3f(sj, -205.0, 6000.0, 0, 20.0)
        g.step_game(p); out.append(p)
    for _ in range(20):
        if sj.action == jp_core.ACT_IDLE:
            break
        g.step_game(jp_core.NEUTRAL_PAD); out.append(jp_core.NEUTRAL_PAD)
    if rng_dist(sj.rng, 0x7316) != 4:
        return False, [], {"err": f"slow_walk_leaked rem={rng_dist(sj.rng, 0x7316)}"}

    # Wait w neutral frames (0t!) for spd==2 -> 4t Backflip into EXACT L14A2 rng=0x7316, spd=2!
    Z_BTN = 0x2000
    sn_bf = save_snapshot(g)
    ok_7316 = False
    w_hit = 0
    for w in range(0, 380, 10):
        load_snapshot(g, sn_bf)
        t_bf: List[jp_core.GamePad] = [jp_core.NEUTRAL_PAD] * w
        for p in t_bf:
            g.step_game(p)
        for _ in range(3):
            p = jp_core.GamePad(Z_BTN, 0, 0); g.step_game(p); t_bf.append(p)
        prev_a = False
        for k in range(160):
            if sj.level == 14 and sj.area == 2:
                spd = jp_core.read_i16(sj.base, TTC_SPD_OFF)
                if sj.rng == 0x7316 and spd == 2:
                    ok_7316 = True; w_hit = w; out.extend(t_bf); break
                break
            if k < 4:
                p = steer_3f(sj, -205.0, 7500.0, Z_BTN | jp_core.A_BTN, 127.0)
            elif sj.action == 0x01000883:
                p = steer_3f(sj, -205.0, 7500.0, jp_core.A_BTN if sj.vel[1] > 0 else 0, 127.0)
            elif sj.pos[1] >= 2690.0:
                if sj.action == 0x03000880:
                    p = steer_3f(sj, -205.0, 7500.0, jp_core.A_BTN if sj.vel[1] > 0 else 0, 127.0)
                elif sj.action in (0x04000440, 0x0C400201) and sj.pos[2] > 7120.0 and not prev_a:
                    p = steer_3f(sj, -205.0, 7500.0, jp_core.A_BTN, 35.0)
                else:
                    p = steer_3f(sj, -205.0, 7500.0, 0, 35.0)
            else:
                p = steer_3f(sj, -205.0, 7500.0, 0, 35.0)
            prev_a = bool(p.button & jp_core.A_BTN)
            g.step_game(p); t_bf.append(p)
        if ok_7316:
            break
    if not ok_7316:
        return False, [], {"err": "failed_0x7316_backflip"}
    dial_f = len(out)

    # Replay #338 unbroken ALL-5 TTC RANDOM=2 block (4,029f -> TTC=0x7f 7/7, L6A2 rng=0x2ce6!)
    all5_pads = [jp_core.GamePad(*x) for x in all5_pkg["v101_l14a2_to_l6a2_pads"]] + [jp_core.GamePad(*x) for x in all5_pkg["v102_to_v105_pads"]]
    for p in all5_pads:
        g.step_game(p); out.append(p)
    sb_ttc = read_save_stars_bytes(sj)
    if not (sj.level == 6 and sj.area == 2 and sb_ttc[14] == 0x7F):
        return False, [], {"err": f"all5_ttc_failed L{sj.level}A{sj.area} ttc=0x{sb_ttc[14]:02x}"}

    # Walk TTC exit (-205, 2253, 6600) -> west ledge (-1250, 4750) -> 70★ Door (-205, 3120, 3600) -> BitS L21A1!
    bits_pre = dismiss_to_idle(g, sj)
    out.extend(bits_pre)
    saw_door = False
    for _ in range(420):
        if sj.action == 0x00001331:
            saw_door = True; g.step_game(jp_core.NEUTRAL_PAD); out.append(jp_core.NEUTRAL_PAD); continue
        if saw_door and sj.action != 0x00001331:
            break
        x, y, z = sj.pos; act = sj.action
        if x > -1150.0 and z > 5200.0:
            p = steer_3f(sj, -1250.0, 5200.0, 0, 127.0)
        elif z > 4800.0 or (y < 2750.0 and x < -900.0):
            btn = jp_core.A_BTN if (y < 2750.0 and act in (0x04000440, 0x04000470, 0x04000471)) else (jp_core.A_BTN if (act in (0x03000880, 0x03000881) and sj.vel[1] > 0) else 0)
            p = steer_3f(sj, -1250.0, 4750.0, btn, 127.0)
        elif y < 3120.0:
            btn = jp_core.A_BTN if act in (0x04000440, 0x04000470, 0x04000471) else (jp_core.A_BTN if (act in (0x03000880, 0x03000881, 0x01000882) and sj.vel[1] > 0) else 0)
            p = steer_3f(sj, -550.0, 4050.0, btn, 127.0)
        else:
            p = steer_3f(sj, -205.0, 3600.0, 0, 127.0)
        g.step_game(p); out.append(p)
    if not saw_door:
        return False, [], {"err": f"missed_70star_door pos={[round(v,1) for v in sj.pos]}"}
    for k in range(550):
        if sj.level == 21 and sj.area == 1 and sj.action == 0x1932:
            break
        if sj.level == 21:
            g.step_game(jp_core.NEUTRAL_PAD); out.append(jp_core.NEUTRAL_PAD); continue
        tx, tz = (-255.0, -3402.0) if sj.pos[2] < -2900.0 else (-205.0, sj.pos[2] - 350.0)
        btn = jp_core.A_BTN if (-3150.0 < sj.pos[2] < -3050.0 and sj.action == 0x04000440 and k % 12 == 0) else 0
        p = steer_3f(sj, tx, tz, btn, 127.0)
        g.step_game(p); out.append(p)
    if not (sj.level == 21 and sj.area == 1 and sj.action == 0x1932):
        return False, [], {"err": f"missed_bits_l21 L{sj.level}A{sj.area} pos={[round(v,1) for v in sj.pos]}"}

    sn_l21 = save_snapshot(g)
    ok_107 = False
    for off in (0, -1, 1, -2, 2):
        load_snapshot(g, sn_l21)
        tail107: List[jp_core.GamePad] = ([jp_core.NEUTRAL_PAD] * off) if off > 0 else []
        for p in tail107:
            g.step_game(p)
        for p in v107_sl[423 + (0 if off >= 0 else -off):]:
            g.step_game(p); tail107.append(p)
        if sj.level == 34 and sj.area == 1 and (read_save_stars_bytes(sj)[18] & 0x01) == 0x01:
            ok_107 = True; out.extend(tail107); break
    if not ok_107:
        return False, [], {"err": f"v107_failed L{sj.level}A{sj.area} bits=0x{read_save_stars_bytes(sj)[18]:02x}"}
    return True, out, {"rem_floor": int(rem_floor), "dial_f": int(dial_f), "w_hit": int(w_hit), "all5_f": int(len(all5_pads)), "total_f": int(len(out))}


def main():
    t0 = time.time()
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    gen_us = jp_core.SM64GameGenerator.from_file(jp_core.US_ROM)
    _, us_pads = jp_core.load_m64(jp_core.US_M64)
    rt = json.load(open(jp_core.ROUTE_JSON))["visits"]

    # 1. Boot fastest verified V000..V065 / V000..V073 base!
    fb_v2 = os.path.join(ROOT, "runs/old_star_opt/scout-5/exact_rng_packages/fast_basement_jrb_onpace_v2.m64")
    fb_v1 = os.path.join(ROOT, "runs/old_star_opt/scout-5/exact_rng_packages/fast_basement_jrb_onpace.m64")
    m2_path = os.path.join(OUT_DIR, "milestone2_v000_v073_78star_jp.m64")
    if os.path.exists(fb_v2):
        base_path, base_at_v65 = fb_v2, True
    elif os.path.exists(fb_v1):
        base_path, base_at_v65 = fb_v1, True
    else:
        base_path, base_at_v65 = m2_path, False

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

    # Cache chain snapshots for V065..V106 once!
    _, ch106 = jp_core.load_m64(os.path.join(CHAIN, "v106.m64"))
    ch_lens = {}
    for vi in range(65, 107):
        cp = os.path.join(CHAIN, f"v{vi:03d}.m64")
        if os.path.exists(cp):
            _, pi = jp_core.load_m64(cp)
            ch_lens[vi] = len(pi)
    need_plens = sorted(set(ch_lens.values()))
    snap_cache: Dict[int, bytes] = {}
    gc = gen_jp.create_game()
    for fi, pad in enumerate(ch106):
        if fi in need_plens:
            snap_cache[fi] = save_snapshot(gc)
        gc.step_game(pad)
    if len(ch106) in need_plens:
        snap_cache[len(ch106)] = save_snapshot(gc)
    print(f"[{time.time()-t0:.1f}s] Cached {len(snap_cache)} chain snapshots (v065..v106)", flush=True)

    # 1b. If booted from `#354` `fast_basement_jrb_onpace` (`V000..V065`, `72★`), splice `V066..V073` (`JRB 7/7 + SA + TTM 7/7 -> 81★`!)
    if base_at_v65:
        v66_73_plan = [
            ("V066_JRB_S6",  66, os.path.join(CHAIN, "v066.m64")),
            ("V067_SA_2F",   67, os.path.join(CHAIN, "v067.m64")),
            ("V068_TTM_S1",  68, os.path.join(CHAIN, "v068.m64")),
            ("V069_TTM_S2",  69, os.path.join(CHAIN, "v069.m64")),
            ("V071_TTM_S4",  71, os.path.join(CHAIN, "v071.m64")),
            ("V070_TTM_100c",70, os.path.join(ROOT, "runs/old_star_opt/scout-2/v070_opt.m64")),
            ("V072_TTM_S5",  72, os.path.join(CHAIN, "v072.m64")),
            ("V073_TTM_S6",  73, os.path.join(CHAIN, "v073.m64")),
        ]
        # After V068, first try scout-2's combined `v069_v070_fast_chain.m64[112005:]` (`-327f`!) if RNG matches,
        # else run `V069 -> V071 -> V070 (v070_opt -213f, zero-GP sibling RNG unlock!) -> V072 -> V073`!
        skip_69_70 = False
        for name, vi, mp in v66_73_plan:
            if skip_69_70 and vi in (69, 70):
                continue
            if vi == 69:
                fc_path = os.path.join(ROOT, "runs/old_star_opt/scout-2/v069_v070_fast_chain.m64")
                if os.path.exists(fc_path):
                    _, fc_pads = jp_core.load_m64(fc_path)
                    fc_sl = fc_pads[112005:]
                    sn_68 = save_snapshot(g)
                    for off_fc in (0, 1, -1, 2, -2):
                        load_snapshot(g, sn_68)
                        cand_fc = ([jp_core.NEUTRAL_PAD] * off_fc + list(fc_sl)) if off_fc >= 0 else list(fc_sl[-off_fc:])
                        for pk in cand_fc:
                            g.step_game(pk)
                        sb = read_save_stars_bytes(sj)
                        if sj.level == 6 and sj.area == 2 and (sb[12] & 0x47) == 0x47:
                            compiled.extend(cand_fc)
                            logs.append({"segment": "V069+V070_fast", "mode": f"scout2_fc_{off_fc:+d}f", "dur_f": len(cand_fc), "cum_frames": len(compiled), "stars": int(sj.stars), "jrb": f"0x{sb[3]:02x}", "ttm": f"0x{sb[12]:02x}", "rng": f"0x{sj.rng:04x}"})
                            print(f"  [OK] {'V069+V070_fast':16s} (scout2_fc_{off_fc:+d}f ) dur={len(cand_fc):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} jrb=0x{sb[3]:02x} ttm=0x{sb[12]:02x} rng=0x{sj.rng:04x}", flush=True)
                            skip_69_70 = True
                            break
                    if not skip_69_70:
                        load_snapshot(g, sn_68)
                    else:
                        continue
            if not os.path.exists(mp):
                mp = os.path.join(CHAIN, f"v{vi:03d}.m64")
            info = split_visit_segments(gen_jp, mp, ch_lens[vi - 1], snap_cache=snap_cache)
            snap = save_snapshot(g)
            trim_l = (info["exit_act"] in (0x1926, 0x192b))
            ok, mode, out_p, _ = splice_3f_visit(
                g, sj, snap, info,
                match_ttc_speed=False, wait_step=1, max_wait=64,
                trim_to_landing=trim_l, max_gp_override=24,
            )
            if not ok and vi == 70:
                # Direct idle-aligned replay of `v070_opt` (preserves exact lakitu_yaw==25128!)
                for wi70 in range(0, 12):
                    load_snapshot(g, snap)
                    p70 = dismiss_to_idle(g, sj) + [jp_core.NEUTRAL_PAD] * wi70
                    for _ in range(wi70):
                        g.step_game(jp_core.NEUTRAL_PAD)
                    for pk in info["slice"][info["idle_idx"]:]:
                        g.step_game(pk); p70.append(pk)
                    sb70 = read_save_stars_bytes(sj)
                    if sj.level == 6 and sj.area == 2 and (sb70[12] & 0x44) == 0x44:
                        ok, mode, out_p = True, f"v70_idle_w{wi70}", p70
                        break
            if not ok and mp != os.path.join(CHAIN, f"v{vi:03d}.m64"):
                ch_inf = split_visit_segments(gen_jp, os.path.join(CHAIN, f"v{vi:03d}.m64"), ch_lens[vi - 1], snap_cache=snap_cache)
                ok, mode, out_p, _ = splice_3f_visit(
                    g, sj, snap, ch_inf,
                    match_ttc_speed=False, wait_step=1, max_wait=64,
                    trim_to_landing=(ch_inf["exit_act"] in (0x1926, 0x192b)), max_gp_override=16,
                )
                if ok:
                    mode = f"chain_fb({mode})"
            if not ok:
                raise RuntimeError(f"FAILED {name} after fast_basement_jrb_onpace at cum={len(compiled)}f stars={sj.stars} L{sj.level}A{sj.area} rng=0x{sj.rng:04x}")
            load_snapshot(g, snap)
            for pk in out_p:
                g.step_game(pk)
            compiled.extend(out_p)
            sb = read_save_stars_bytes(sj)
            logs.append({"segment": name, "mode": mode, "dur_f": len(out_p), "cum_frames": len(compiled), "stars": int(sj.stars), "jrb": f"0x{sb[3]:02x}", "ttm": f"0x{sb[12]:02x}", "rng": f"0x{sj.rng:04x}"})
            print(f"  [OK] {name:16s} ({mode:14s}) dur={len(out_p):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} jrb=0x{sb[3]:02x} ttm=0x{sb[12]:02x} rng=0x{sj.rng:04x}", flush=True)
        # Save unified V000..V073 checkpoint (`81★`, ALL 6 courses 7/7!)
        uni73_path = os.path.join(OUT_DIR, "unified_v000_v073_81star_jp.m64")
        jp_core.save_m64(uni73_path, hdr, compiled)
        fix_jp_m64_header(uni73_path)
        print(f"  [SAVED] {os.path.basename(uni73_path)}: {len(compiled):,}f ({sj.stars}★, saved {ch_lens[73]-len(compiled):,}f vs chain/v073!)", flush=True)

    # 2. Splice 2F (`V074..V092`, `THI + SL + WDW` -> `L6A2`):
    #    Note: `chain/v076.m64` differs from `chain/v074.m64` at frame 130,811 (84f before `len(v074)`),
    #    so splice `V074+V076` directly as one combined `ch76[ch_lens[73]:]` slice (Toad 2 + THI:S1!),
    #    then `V078 -> V079 (+1f) -> V075 (+80f) -> V080 (-21f) -> V081..V086 -> V087 (+1f) -> V088 (769f) -> V089..V092`!
    st_at_73 = int(sj.stars)
    specs_2f, _ = extract_chain_specs(gen_jp, 74, 92)
    _, ch76 = jp_core.load_m64(os.path.join(CHAIN, "v076.m64"))
    sl74_76 = ch76[ch_lens[73]:]
    sn73 = save_snapshot(g)
    ok74_76 = False
    for off74 in (0, -1, 1, -2, 2):
        load_snapshot(g, sn73)
        p74_76 = ([jp_core.NEUTRAL_PAD] * off74 + list(sl74_76)) if off74 >= 0 else list(sl74_76[-off74:])
        for pk in p74_76:
            g.step_game(pk)
        sb = read_save_stars_bytes(sj)
        if sj.level == 6 and sj.area == 2 and (sb[13] & 0x01) == 0x01 and sj.stars >= st_at_73 + 2:
            ok74_76 = True
            compiled.extend(p74_76)
            logs.append({"segment": "V074+V076_THI_S1", "mode": f"sync_{off74:+d}f", "dur_f": len(p74_76), "cum_frames": len(compiled), "stars": int(sj.stars), "thi": f"0x{sb[13]:02x}", "sl": f"0x{sb[10]:02x}", "wdw": f"0x{sb[11]:02x}", "rng": f"0x{sj.rng:04x}"})
            print(f"  [OK] {'V074+V076_THI_S1':16s} (sync_{off74:+d}f      ) dur={len(p74_76):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} thi=0x{sb[13]:02x} act=0x{sj.action:x} rng=0x{sj.rng:04x}", flush=True)
            break
    if not ok74_76:
        raise RuntimeError(f"FAILED V074+V076 sync! end L{sj.level}A{sj.area} act=0x{sj.action:x} stars={sj.stars} thi=0x{read_save_stars_bytes(sj)[13]:02x}")

    f2_plan = [
        ("V078_THI_S4",  78, os.path.join(CHAIN, "v078.m64")),
        ("V079_THI_S5",  79, os.path.join(ROOT, "runs/old_star_opt/scout-3/v079_thi_s5_opt.m64")),
        ("V075_THI_S2",  75, os.path.join(ROOT, "runs/old_star_opt/scout-3/v075_thi_s2_opt.m64")),
        ("V080_THI_S6",  80, os.path.join(ROOT, "runs/old_star_opt/scout-3/v080_thi_s6_opt.m64")),
        ("V081_SL_walk", 81, os.path.join(CHAIN, "v081.m64")),
        ("V082_SL_S6",   82, os.path.join(CHAIN, "v082.m64")),
        ("V083_SL_S1",   83, os.path.join(CHAIN, "v083.m64")),
        ("V084_SL_S2",   84, os.path.join(CHAIN, "v084.m64")),
        ("V085_SL_S3",   85, os.path.join(CHAIN, "v085.m64")),
        ("V086_SL_S4",   86, os.path.join(CHAIN, "v086.m64")),
        ("V087_WDW_S3",  87, os.path.join(ROOT, "runs/old_star_opt/scout-3/v087_wdw_s3_opt.m64")),
        ("V088_WDW_S1",  88, os.path.join(CHAIN, "v088.m64")),
        ("V089_WDW_S4",  89, os.path.join(CHAIN, "v089.m64")),
        ("V090_WDW_S6",  90, os.path.join(CHAIN, "v090.m64")),
        ("V092_WDW_S2",  92, os.path.join(CHAIN, "v092.m64")),
    ]
    i79_ref = split_visit_segments(gen_jp, os.path.join(ROOT, "runs/old_star_opt/scout-3/v079_thi_s5_opt.m64"), ch_lens[78], snap_cache=snap_cache)
    thi_huge_walk = i79_ref["slice"][: i79_ref["as_idx"] + 2]
    thi_huge_ctrl = i79_ref["idle_idx"] or i79_ref["ctrl_idx"]
    i89_ref = split_visit_segments(gen_jp, os.path.join(CHAIN, "v089.m64"), ch_lens[88], snap_cache=snap_cache)
    wdw_hub_walk = i89_ref["slice"][: i89_ref["as_idx"] + 2]
    wdw_hub_ctrl = i89_ref["idle_idx"] or i89_ref["ctrl_idx"]

    s1_pkg_dir = os.path.join(ROOT, "runs/old_star_opt/scout-1/v094_exact_and_subzero")
    if os.path.exists(s1_pkg_dir) and s1_pkg_dir not in sys.path:
        sys.path.insert(0, s1_pkg_dir)

    for name, vi, mp in f2_plan:
        if not os.path.exists(mp):
            mp = os.path.join(CHAIN, f"v{vi:03d}.m64")
        sc = None if vi == 75 else snap_cache
        info = split_visit_segments(gen_jp, mp, ch_lens[vi - 1], snap_cache=sc)
        snap = save_snapshot(g)
        ok, mode, out_p = False, "", []
        # Prefer `#356` scout-1 universal fast drop-in packages for V075 (-280..-550f!), V087 (-178f!), V088 (-14f!)
        if vi == 75 and os.path.exists(os.path.join(s1_pkg_dir, "apply_v075_fast.py")):
            try:
                import apply_v075_fast as V75_MOD
                mem_now = bytes(g.memory.read(g.store, 0, g.memory.data_len(g.store)))
                ok75, p75, m75 = V75_MOD.dial_v075_from_thi_exit(gen_jp, mem_now)
                if ok75:
                    ok, mode, out_p = True, f"s1_{m75.get('mode','fast')}", list(p75)
            except Exception as e:
                print(f"  [NOTE] apply_v075_fast fallback ({e})", flush=True)
        elif vi == 87 and os.path.exists(os.path.join(s1_pkg_dir, "apply_v087_v088_fast.py")):
            try:
                import apply_v087_v088_fast as V87_MOD
                mem_now = bytes(g.memory.read(g.store, 0, g.memory.data_len(g.store)))
                ok87, p87, m87 = V87_MOD.dial_v087_from_sl_exit(gen_jp, mem_now)
                if ok87:
                    ok, mode, out_p = True, f"s1_{m87.get('mode','fast')}", list(p87)
            except Exception as e:
                print(f"  [NOTE] apply_v087_fast fallback ({e})", flush=True)
        elif vi == 88 and os.path.exists(os.path.join(s1_pkg_dir, "apply_v087_v088_fast.py")):
            try:
                import apply_v087_v088_fast as V87_MOD
                mem_now = bytes(g.memory.read(g.store, 0, g.memory.data_len(g.store)))
                ok88, p88, m88 = V87_MOD.dial_v088_from_wdw_exit(gen_jp, mem_now, align_at2=True)
                if ok88:
                    ok, mode, out_p = True, f"s1_{m88.get('mode','fast')}", list(p88)
            except Exception as e:
                print(f"  [NOTE] apply_v088_fast fallback ({e})", flush=True)

        if not ok:
            hub_ov, ctrl_ov = None, None
            if vi == 75:
                hub_ov, ctrl_ov = thi_huge_walk, thi_huge_ctrl
            elif vi == 87:
                hub_ov, ctrl_ov = wdw_hub_walk, wdw_hub_ctrl
            trim_l = (info["exit_act"] in (0x1926, 0x192b))
            ok, mode, out_p, _ = splice_3f_visit(
                g, sj, snap, info,
                hub_walk_override=hub_ov, hub_ctrl_override=ctrl_ov,
                match_ttc_speed=False, wait_step=1, max_wait=64,
                trim_to_landing=trim_l, max_gp_override=16,
            )
        sp_fix = dict(specs_2f[vi])
        sp_fix["delta_mask"] = info["delta_mask"]
        sp_fix["exit_lv"] = info["exit_lv"]
        sp_fix["exit_area"] = info["exit_ar"]
        sp_fix["exit_pos"] = info["exit_pos"]
        if not ok and vi == 88:
            ok, out_p, _ = try_wdw_high_water_lockstep(gen_jp, gen_us, us_pads, g, sj, snap, info["target_act"] or 1, sp_fix, info_slice=info["slice"], as_idx=info["as_idx"])
            if ok:
                mode = "wdw_dj_v088"
        if not ok:
            ok, mode, out_p, _ = try_hub_gp_reenter(g, sj, snap, info["slice"], sp_fix)
        if not ok:
            ok, mode, out_p, _ = try_shifted_slice(g, sj, snap, info["slice"], sp_fix, max_wait=32)
        if not ok and mp != os.path.join(CHAIN, f"v{vi:03d}.m64"):
            ch_inf = split_visit_segments(gen_jp, os.path.join(CHAIN, f"v{vi:03d}.m64"), ch_lens[vi - 1], snap_cache=snap_cache)
            ok, mode, out_p, _ = splice_3f_visit(g, sj, snap, ch_inf, match_ttc_speed=False, wait_step=1, max_wait=64, trim_to_landing=(ch_inf["exit_act"] in (0x1926, 0x192b)), max_gp_override=16)
            if ok:
                mode = f"chain_fb({mode})"
        if not ok:
            # Skip already-covered or RNG-pinpoint 100c if chain fallback is strictly 0-delta (e.g. V077/V081/V091 in chain)
            if not any(info["delta_mask"]):
                load_snapshot(g, snap)
                print(f"  [SKIP] {name:16s} (0-star chain placeholder)", flush=True)
                continue
            raise RuntimeError(f"FAILED 2F {name} at cum={len(compiled)}f stars={sj.stars} L{sj.level}A{sj.area} rng=0x{sj.rng:04x}")
        load_snapshot(g, snap)
        for pk in out_p:
            g.step_game(pk)
        compiled.extend(out_p)
        sb = read_save_stars_bytes(sj)
        logs.append({"segment": name, "mode": mode, "dur_f": len(out_p), "cum_frames": len(compiled), "stars": int(sj.stars), "thi": f"0x{sb[13]:02x}", "sl": f"0x{sb[10]:02x}", "wdw": f"0x{sb[11]:02x}", "rng": f"0x{sj.rng:04x}"})
        print(f"  [OK] {name:16s} ({mode:14s}) dur={len(out_p):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} thi=0x{sb[13]:02x} sl=0x{sb[10]:02x} wdw=0x{sb[11]:02x} rng=0x{sj.rng:04x}", flush=True)

    # 3. Splice 3F + BitS + Bowser 3 Grand Star (`V093..V108`, `RR 7/7 + TTC 7/7 + WMotR + BitS + Grand Star 0x1909`!)
    #    First try `#344` `apply_v093_and_v094(g, sj, variant="auto")` (`0xf620` `+13f` OR `0x88bd` `+212f` -> `RR=0x60`!)
    #    which chains 100% VERBATIM into `#341` `fast_3f_ALL5_TTC_r2_grandstar_v2.m64[144414:]` (`14,203f` to Grand Star `0x1909`)!
    def run_3f(name: str, mp: str, plen: int, is_ttc: bool = False, hub_ov=None, hub_ctrl=None, trim_land: bool = True):
        info = split_visit_segments(gen_jp, mp, plen, snap_cache=snap_cache)
        snap = save_snapshot(g)
        ok, mode, out_p, _ = splice_3f_visit(
            g, sj, snap, info,
            hub_walk_override=hub_ov,
            hub_ctrl_override=hub_ctrl,
            match_ttc_speed=is_ttc,
            wait_step=(15 if is_ttc else 1),
            max_wait=380,
            trim_to_landing=trim_land,
        )
        if not ok:
            raise RuntimeError(f"FAILED 3F {name} at cum={len(compiled)}f stars={sj.stars} L{sj.level}A{sj.area} rng=0x{sj.rng:04x}")
        load_snapshot(g, snap)
        for pk in out_p:
            g.step_game(pk)
        compiled.extend(out_p)
        sb = read_save_stars_bytes(sj)
        logs.append({"segment": name, "mode": mode, "dur_f": len(out_p), "cum_frames": len(compiled), "stars": int(sj.stars), "rr": f"0x{sb[15]:02x}", "ttc": f"0x{sb[14]:02x}", "rng": f"0x{sj.rng:04x}"})
        print(f"  [OK] {name:16s} ({mode:14s}) dur={len(out_p):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} rr=0x{sb[15]:02x} ttc=0x{sb[14]:02x} rng=0x{sj.rng:04x}", flush=True)
        return info

    got_v94 = False
    v94_pkg_dir = os.path.join(ROOT, "runs/old_star_opt/scout-1/v094_exact_and_subzero")
    if os.path.exists(os.path.join(v94_pkg_dir, "apply_v094_exact.py")):
        sn_pre_93 = save_snapshot(g)
        try:
            if v94_pkg_dir not in sys.path:
                sys.path.insert(0, v94_pkg_dir)
            import apply_v094_exact as V94_MOD
            p93_94, info94 = V94_MOD.apply_v093_and_v094(g, sj, variant="auto")
            sb94 = read_save_stars_bytes(sj)
            if (sb94[15] & 0x60) == 0x60:
                compiled.extend(p93_94)
                got_v94 = True
                logs.append({"segment": "V093+V094_RR_100c", "mode": f"exact_{info94['variant']}", "dur_f": len(p93_94), "cum_frames": len(compiled), "stars": int(sj.stars), "rr": f"0x{sb94[15]:02x}", "ttc": f"0x{sb94[14]:02x}", "rng": f"0x{sj.rng:04x}", "meta": info94})
                print(f"  [OK] {'V093+V094_RR_100c':16s} (exact_{info94['variant']:8s}) dur={len(p93_94):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} rr=0x{sb94[15]:02x} ttc=0x{sb94[14]:02x} rng=0x{sj.rng:04x}", flush=True)
        except Exception as e:
            print(f"  [NOTE] apply_v093_and_v094 skipped ({e}); falling back to V093 + V094", flush=True)
            load_snapshot(g, sn_pre_93)

    if not got_v94:
        # Walk 2F WDW exit -> 3F via `chain/v093.m64` (Toad + 3F stairs -> L15A2 RR Act Select!)
        run_3f("V093_Toad_3F", os.path.join(CHAIN, "v093.m64"), ch_lens[92], is_ttc=False)
        v94_pol = os.path.join(ROOT, "runs/old_star_opt/coin100-runner/v094_0x88bd_polished.m64")
        sn_after_93 = save_snapshot(g)
        len_after_93 = len(compiled)
        logs_after_93 = len(logs)
        try:
            run_3f("V094_RR_100c", v94_pol, 142001, is_ttc=False)
            got_v94 = (read_save_stars_bytes(sj)[15] & 0x60) == 0x60
        except Exception:
            got_v94 = False
        if not got_v94:
            load_snapshot(g, sn_after_93)
            del compiled[len_after_93:]
            del logs[logs_after_93:]
            print(f"  [NOTE] V094_RR_100c skipped (RNG 0x{sj.rng:04x} != 0x88bd); continuing at L{sj.level}A{sj.area} from V093 exit!", flush=True)

    # Check if scout-1's verified RANDOM=2 3F->Bowser 3 tail splices directly onto our V094 exit!
    r2_3f_cands = [
        ("scout1_ALL5_TTC_r2_v2", os.path.join(ROOT, "runs/old_star_opt/scout-1/ttc_random2/fast_3f_ALL5_TTC_r2_grandstar_v2.m64"), 144414),
        ("scout1_ALL5_TTC_r2", os.path.join(ROOT, "runs/old_star_opt/scout-1/ttc_random2/fast_3f_ALL5_TTC_r2_grandstar.m64"), 144414),
        ("scout1_r2_v102_v105", os.path.join(ROOT, "runs/old_star_opt/scout-1/ttc_random2/fast_3f_r2_v102_v105_chain.m64"), 144414),
    ]
    used_r2_tail = False
    sn_after_94 = save_snapshot(g)
    if got_v94:
        for r2_tag, r2_path, r2_anchor in r2_3f_cands:
            if not os.path.exists(r2_path):
                continue
            _, r2_pads = jp_core.load_m64(r2_path)
            if len(r2_pads) <= r2_anchor:
                continue
            r2_tail = r2_pads[r2_anchor:]
            for off3f in [0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, -6]:
                load_snapshot(g, sn_after_94)
                cand3f = ([jp_core.NEUTRAL_PAD] * off3f + list(r2_tail)) if off3f >= 0 else list(r2_tail[-off3f:])
                for pk in cand3f:
                    g.step_game(pk)
                    if sj.level == 34 and sj.area == 1 and sj.action == 0x00001909:
                        break
                sb = read_save_stars_bytes(sj)
                if sj.level == 34 and sj.area == 1 and sj.action == 0x00001909 and sb[14] == 0x7F and sb[15] == 0x7F:
                    used_r2_tail = True
                    load_snapshot(g, sn_after_94)
                    out_r2: List[jp_core.GamePad] = []
                    for pk in cand3f:
                        g.step_game(pk); out_r2.append(pk)
                        if sj.level == 34 and sj.area == 1 and sj.action == 0x00001909:
                            break
                    compiled.extend(out_r2)
                    logs.append({"segment": "3F_V095..V108_R2", "mode": f"{r2_tag}_off{off3f:+d}", "dur_f": len(out_r2), "cum_frames": len(compiled), "stars": int(sj.stars), "rr": f"0x{sb[15]:02x}", "ttc": f"0x{sb[14]:02x}", "act": f"0x{sj.action:x}", "rng": f"0x{sj.rng:04x}"})
                    print(f"  [OK] {'3F_V095..V108_R2':16s} ({r2_tag} {off3f:+d}f) dur={len(out_r2):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} rr=0x{sb[15]:02x} ttc=0x{sb[14]:02x} GRAND STAR (0x{sj.action:x})!", flush=True)
                    break
            if used_r2_tail:
                break

    if not used_r2_tail:
        load_snapshot(g, sn_after_94)
        i97 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v097.m64"), 142786, snap_cache=snap_cache)
        rr_hub_walk = i97["slice"][: i97["as_idx"] + 2]
        rr_hub_ctrl = i97["ctrl_idx"]

        if not got_v94 and sj.level == 15:
            # Already inside L15A2 RR Act Select right after V093! Replay chain/v095 directly!
            i95 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v095.m64"), 142001, snap_cache=snap_cache)
            sn95 = save_snapshot(g)
            ok95 = False
            for off95 in (0, 1, -1, 2, -2, 3, -3):
                load_snapshot(g, sn95)
                p95 = ([jp_core.NEUTRAL_PAD] * off95 + list(i95["slice"])) if off95 >= 0 else list(i95["slice"][-off95:])
                for pk in p95:
                    g.step_game(pk)
                sb = read_save_stars_bytes(sj)
                if sj.level == 6 and sj.area == 2 and star_mask_superset(sb, i95["delta_mask"]):
                    ok95 = True
                    compiled.extend(p95)
                    logs.append({"segment": "V095_RR_S1", "mode": f"l15_sync_{off95:+d}f", "dur_f": len(p95), "cum_frames": len(compiled), "stars": int(sj.stars), "rr": f"0x{sb[15]:02x}", "ttc": f"0x{sb[14]:02x}", "rng": f"0x{sj.rng:04x}"})
                    print(f"  [OK] {'V095_RR_S1':16s} (l15_sync_{off95:+d}f  ) dur={len(p95):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} rr=0x{sb[15]:02x} ttc=0x{sb[14]:02x} rng=0x{sj.rng:04x}", flush=True)
                    break
            if not ok95:
                raise RuntimeError(f"FAILED V095_RR_S1 from L15A2! end L{sj.level}A{sj.area} rr=0x{read_save_stars_bytes(sj)[15]:02x}")
        else:
            run_3f("V095_RR_S1",   os.path.join(CHAIN, "v095.m64"), 142001, hub_ov=rr_hub_walk, hub_ctrl=rr_hub_ctrl)
        v96_mp = os.path.join(ROOT, "runs/old_star_opt/scout-4/v096_rr_s4_onpace.m64")
        if not os.path.exists(v96_mp):
            v96_mp = os.path.join(ROOT, "runs/old_star_opt/scout-4/v096_opt.m64")
        all5_pkg_path = os.path.join(ROOT, "runs/old_star_opt/scout-1/ttc_random2/all5_ttc_random2_package.json")
        used_all5_r2 = False
        if os.path.exists(all5_pkg_path):
            all5_pkg = json.load(open(all5_pkg_path))
            _, p107_full = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/coin100-runner/v107_reconv.m64"))
            v107_sl = list(p107_full[147446:])
            sn_after_95 = save_snapshot(g)
            len_after_95 = len(compiled)
            logs_after_95 = len(logs)
            rr_spec_map = {
                96: ("V096_RR_S4", v96_mp, 142786),
                97: ("V097_RR_S5", os.path.join(CHAIN, "v097.m64"), 142786),
                98: ("V098_RR_S3", os.path.join(CHAIN, "v098.m64"), 143647),
                99: ("V099_RR_S6", os.path.join(CHAIN, "v099.m64"), 144639),
            }
            # Try RR permutations covering all 4 mod-4 residues:
            # Mode B (#341 v2): if RR exits within <= 1,500t of 0x7316, climb directly via sl_v100[:233] -> ALL5_TTC_R2 -> V100 -> V106 -> V107 verbatim (-260f!)!
            # Mode C: else run V100 -> V106 first (burning ~3,720t for free!) -> WMotR->TTC 0x7316 -> ALL5_TTC_R2 -> V107!
            _, ch100_full = jp_core.load_m64(os.path.join(CHAIN, "v100.m64"))
            sl_v100_climb = list(ch100_full[145317 : 145317 + 233])
            for rr_perm in [(97, 98, 99, 96), (96, 98, 99, 97), (96, 98, 97, 99), (96, 97, 98, 99), (97, 96, 98, 99)]:
                load_snapshot(g, sn_after_95)
                del compiled[len_after_95:]
                del logs[logs_after_95:]
                try:
                    for rvi in rr_perm:
                        rnm, rmp, rpl = rr_spec_map[rvi]
                        run_3f(rnm, rmp, rpl)
                    rem_rr = rng_dist(sj.rng, 0x7316)
                    if rem_rr <= 1500:
                        # Mode B (#341 v2): RR -> sl_v100[:233] -> 2-hop dial -> L14A2 0x7316 spd=2 -> ALL5_TTC -> V100 -> V106 -> V107 verbatim!
                        sn_rr = save_snapshot(g)
                        out_b: List[jp_core.GamePad] = []
                        for pk in sl_v100_climb:
                            g.step_game(pk); out_b.append(pk)
                        rem_led = rng_dist(sj.rng, 0x7316)
                        if rem_led % 4 == 0 and rem_led <= 120:
                            # Burn rem_led ticks on the y=2714 clock ledge via hops (4t each) -> enter spd=2!
                            for _ in range(rem_led // 4):
                                g.step_game(jp_core.GamePad(jp_core.A_BTN, 0, 0)); out_b.append(jp_core.GamePad(jp_core.A_BTN, 0, 0))
                                for _ in range(28):
                                    g.step_game(jp_core.NEUTRAL_PAD); out_b.append(jp_core.NEUTRAL_PAD)
                                    if sj.action == jp_core.ACT_IDLE:
                                        break
                            if sj.rng == 0x7316:
                                sn_led = save_snapshot(g)
                                ok_b_ent = False
                                for wb in range(0, 380, 10):
                                    load_snapshot(g, sn_led)
                                    tb: List[jp_core.GamePad] = [jp_core.NEUTRAL_PAD] * wb
                                    for pk in tb:
                                        g.step_game(pk)
                                    for _ in range(40):
                                        if sj.level == 14 and sj.area == 2:
                                            if sj.rng == 0x7316 and jp_core.read_i16(sj.base, TTC_SPD_OFF) == 2:
                                                ok_b_ent = True; out_b.extend(tb); break
                                            break
                                        pk = steer_3f(sj, -205.0, 7500.0, 0, 35.0)
                                        g.step_game(pk); tb.append(pk)
                                    if ok_b_ent:
                                        break
                                if ok_b_ent:
                                    all5_pads = [jp_core.GamePad(*x) for x in all5_pkg["v101_l14a2_to_l6a2_pads"]] + [jp_core.GamePad(*x) for x in all5_pkg["v102_to_v105_pads"]]
                                    for pk in all5_pads:
                                        g.step_game(pk); out_b.append(pk)
                                    if sj.level == 6 and sj.area == 2 and (read_save_stars_bytes(sj)[14] & 0x7B) == 0x7B:
                                        compiled.extend(out_b)
                                        logs.append({"segment": "RR->ALL5_TTC_R2_v2", "mode": f"v2_perm{rr_perm}", "dur_f": len(out_b), "cum_frames": len(compiled), "stars": int(sj.stars), "ttc": f"0x{read_save_stars_bytes(sj)[14]:02x}", "rng": f"0x{sj.rng:04x}"})
                                        run_3f("V100_TTC_S3", os.path.join(CHAIN, "v100.m64"), 145317, is_ttc=True)
                                        run_3f("V106_WMotR",  os.path.join(CHAIN, "v106.m64"), 145950)
                                        run_3f("V107_BitS",   os.path.join(ROOT, "runs/old_star_opt/coin100-runner/v107_reconv.m64"), 147446, trim_land=False)
                                        used_all5_r2 = True
                                        break
                        load_snapshot(g, sn_rr)
                    run_3f("V100_TTC_S3", os.path.join(CHAIN, "v100.m64"), 145317, is_ttc=True)
                    run_3f("V106_WMotR",  os.path.join(CHAIN, "v106.m64"), 145950)
                    sn_106 = save_snapshot(g)
                    ok_a5, pads_a5, meta_a5 = run_wmotr_to_all5_ttc_and_bits(g, sj, sn_106, v107_sl, all5_pkg)
                    if ok_a5:
                        compiled.extend(pads_a5)
                        sb = read_save_stars_bytes(sj)
                        logs.append({"segment": "ALL5_TTC_R2+V107", "mode": f"perm{rr_perm}_d{meta_a5['dial_f']}f", "dur_f": len(pads_a5), "cum_frames": len(compiled), "stars": int(sj.stars), "rr": f"0x{sb[15]:02x}", "ttc": f"0x{sb[14]:02x}", "bits": f"0x{sb[18]:02x}", "rng": f"0x{sj.rng:04x}", "meta": meta_a5})
                        print(f"  [OK] {'ALL5_TTC_R2+V107':16s} (dial={meta_a5['dial_f']}f a5={meta_a5['all5_f']}f) dur={len(pads_a5):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} ttc=0x{sb[14]:02x} bits=0x{sb[18]:02x} -> L{sj.level}A{sj.area}", flush=True)
                        used_all5_r2 = True
                        break
                    else:
                        print(f"  [TRY perm={rr_perm}] ALL5_TTC_R2 skipped ({meta_a5.get('err')})", flush=True)
                except Exception as e:
                    print(f"  [TRY perm={rr_perm}] failed ({e})", flush=True)
            if not used_all5_r2:
                load_snapshot(g, sn_after_95)
                del compiled[len_after_95:]
                del logs[logs_after_95:]

        if not used_all5_r2:
            run_3f("V096_RR_S2",   v96_mp, 142786)
            run_3f("V097_RR_S3",   os.path.join(CHAIN, "v097.m64"), 142786)
            run_3f("V098_RR_S4",   os.path.join(CHAIN, "v098.m64"), 143647)
            run_3f("V099_RR_S5",   os.path.join(CHAIN, "v099.m64"), 144639)
            run_3f("V100_TTC_S3",  os.path.join(CHAIN, "v100.m64"), 145317, is_ttc=True)
            run_3f("V103_TTC_S1",  os.path.join(ROOT, "runs/TTC_rng_free_rocket_JP.m64"), 145950, is_ttc=True)
            run_3f("V104_TTC_S2",  os.path.join(ROOT, "runs/old_star_opt/scout-3/v104_ttc_s2_fast1_rocket_opt.m64"), 145950, is_ttc=True)
            run_3f("V105_TTC_S5",  os.path.join(ROOT, "runs/old_star_opt/scout-3/v105_ttc_s5_fast1_rocket_opt.m64"), 145950, is_ttc=True)
            run_3f("V102_TTC_S4",  os.path.join(ROOT, "runs/old_star_opt/scout-3/v102_ttc_s4_fast1_rocket_opt.m64"), 145950, is_ttc=True)
            v101_4box = os.path.join(ROOT, "runs/old_star_opt/tas120-explorer/ttc_rocket/v101_100c_s6_fast1_4box_opt.m64")
            sn_101 = save_snapshot(g)
            try:
                run_3f("V101_TTC_100c", v101_4box, 145950, is_ttc=True)
            except Exception:
                load_snapshot(g, sn_101)
                run_3f("V101_TTC_100c", os.path.join(ROOT, "runs/old_star_opt/tas120-explorer/ttc_exact/v101_100c_s6_slow0_opt.m64"), 145950, is_ttc=True)
            run_3f("V106_WMotR",   os.path.join(CHAIN, "v106.m64"), 145950)
            run_3f("V107_BitS",    os.path.join(ROOT, "runs/old_star_opt/coin100-runner/v107_reconv.m64"), 147446, trim_land=False)

        # 4. Append V108 Bowser 3 Grand Star (`L34A1 act=0x1909`) via live LockstepSession vs US 7310M!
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
            raise RuntimeError(f"FAILED V108 Bowser 3 Grand Star! end L{sj.level}A{sj.area} act=0x{sj.action:x}")
        v108_pads = list(sess.jp_pads)
        compiled.extend(v108_pads)
        logs.append({"segment": "V108_Bowser3", "mode": "lockstep_7310m", "dur_f": len(v108_pads), "cum_frames": len(compiled), "stars": int(sj.stars), "act": f"0x{sj.action:x}", "rng": f"0x{sj.rng:04x}"})
        print(f"  [OK] {'V108_Bowser3':16s} (lockstep_7310m ) dur={len(v108_pads):5d}f cum={len(compiled):6d}f stars={sj.stars:3d} GRAND STAR (0x{sj.action:x})!", flush=True)

    # Save & Independent Continuous Frame-0 JP WASM Verification!
    out_m64 = os.path.join(OUT_DIR, "master_pass2_bowser3_jp.m64")
    jp_core.save_m64(out_m64, hdr, compiled)
    fix_jp_m64_header(out_m64)

    gv = gen_jp.create_game()
    sv = jp_core.FastState(gv, jp_core.JP)
    for pk in compiled:
        gv.step_game(pk)
    mv = read_save_stars_bytes(sv)
    passed = (int(sv.level) == 34 and int(sv.area) == 1 and int(sv.action) == 0x00001909 and int(sv.stars) >= 106)
    rep = {
        "out_m64": out_m64,
        "base_v000_v073": os.path.basename(base_path),
        "passed_frame0": passed,
        "total_frames": len(compiled),
        "stars": int(sv.stars),
        "grand_star_cutscene": (int(sv.action) == 0x00001909),
        "course_masks": {
            "bbh": f"0x{mv[5]:02x}", "hmc": f"0x{mv[6]:02x}", "lll": f"0x{mv[7]:02x}",
            "ssl": f"0x{mv[8]:02x}", "sl": f"0x{mv[10]:02x}", "wdw": f"0x{mv[11]:02x}",
            "ttm": f"0x{mv[12]:02x}", "thi": f"0x{mv[13]:02x}", "ttc": f"0x{mv[14]:02x}",
            "rr": f"0x{mv[15]:02x}", "wmotr": f"0x{mv[23]:02x}", "bits": f"0x{mv[18]:02x}",
        },
        "end_state": {"lv": int(sv.level), "ar": int(sv.area), "act": f"0x{sv.action:x}", "rng": f"0x{sv.rng:04x}"},
        "elapsed_s": round(time.time() - t0, 1),
        "segments": logs,
    }
    rep_path = os.path.join(OUT_DIR, "master_pass2_bowser3_jp_report.json")
    with open(rep_path, "w") as f:
        json.dump(rep, f, indent=2)
    print(f"\n=== MASTER PASS-2 CONTINUOUS FRAME-0 (`V000..V108` -> GRAND STAR 0x1909) ===", flush=True)
    print(f"  Frame-0 Verified: {passed} | stars={sv.stars} | TOTAL={len(compiled):,}f ({len(compiled)/30:.1f}s) | L{sv.level}A{sv.area} act=0x{sv.action:x}", flush=True)
    if not passed:
        raise RuntimeError("Frame-0 verification FAILED!")


if __name__ == "__main__":
    main()
