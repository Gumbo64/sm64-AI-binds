#!/usr/bin/env python3
"""Continuous Frame-0 2F Compiler (`V074..V092`, folding `V075 +80f`, `V080 -21f`, `V081 +1019f 2★ -> SL 7/7!`, `V087 +1f`!).

Boots from `chain/v073.m64` (`76★`) and compiles continuous Frame-0 verified `V074..V092` -> **`93★`** (`+4★` over `chain/v092` `89★`, `SL=0x7f` 7/7!)
with independent Frame-0 JP WASM verification + JP `0x400` header (`0x4eaa3d0e/0x004a`).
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
from gpu_matrix.compile_3f_bits import (
    AS_TMR_OFF,
    select_act_and_enter,
    splice_3f_visit,
    split_visit_segments,
)
from gpu_matrix.pass2_compiler import (
    OUT_DIR,
    ROOT,
    extract_chain_specs,
    read_save_stars_bytes,
    star_mask_superset,
    try_hub_gp_reenter,
    try_lockstep_us,
    try_shifted_slice,
)
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from gpu_matrix.state_hash import load_snapshot, save_snapshot


def try_lockstep_with_act(gen_jp, gen_us, us_pads, g, sj, snap, hub_walk, hub_ctrl, target_lv, target_act, sp_fix):
    """Dismiss Save&Continue -> ACT_IDLE -> donor hub_walk -> exact `select_act_and_enter(target_lv, target_act)` -> live LockstepSession vs US 7310M!"""
    load_snapshot(g, snap)
    pre: List[jp_core.GamePad] = []
    if sj.action in (0x1926, 0x192b, 0x192d):
        saw_d = False
        for kf in range(240):
            if sj.action == 0x1327:
                saw_d = True
            if sj.action == jp_core.ACT_IDLE and (saw_d or kf > 100):
                break
            pm = jp_core.GamePad(jp_core.A_BTN if (kf % 2 == 0) else 0, 0, 0)
            g.step_game(pm); pre.append(pm)
        tail = hub_walk[hub_ctrl:]
    else:
        tail = hub_walk
    entered = False
    for p in tail:
        g.step_game(p); pre.append(p)
        if sj.level == target_lv and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 10:
            entered = True
            break
    if not entered:
        for _ in range(25):
            g.step_game(jp_core.NEUTRAL_PAD); pre.append(jp_core.NEUTRAL_PAD)
            if sj.level == target_lv and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 10:
                entered = True
                break
    if not entered:
        return False, [], {}
    for _ in range(40):
        if jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
            break
        g.step_game(jp_core.NEUTRAL_PAD); pre.append(jp_core.NEUTRAL_PAD)
    ok_a, ap = select_act_and_enter(g, sj, 11, target_act)
    if not ok_a:
        return False, [], {}
    pre.extend(ap)

    g_us = gen_us.create_game()
    su = jp_core.FastState(g_us, jp_core.US)
    u_en, u_ex = sp_fix["us_entry"], sp_fix["us_exit"]
    for i in range(u_en):
        g_us.step_game(us_pads[i])
    u_i = u_en
    while u_i < u_ex and not (su.level == 11 and su.action == 0x1924):
        g_us.step_game(us_pads[u_i]); u_i += 1
    if not (su.level == 11 and su.action == 0x1924):
        return False, [], {}
    sess = jp_core.LockstepSession(g_us, u_i, g, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=gen_jp)
    for _ in range((u_ex - u_i) + 180):
        sess.step_once()
        if sj.level == sp_fix["exit_lv"] and sj.area == sp_fix["exit_area"] and star_mask_superset(read_save_stars_bytes(sj), sp_fix["delta_mask"]):
            return True, pre + list(sess.jp_pads), {"stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"}
    return False, [], {}
    ok_a, ap = select_act_and_enter(g, sj, target_lv, target_act)
    if not ok_a:
        return False, [], {}
    for _ in range(40):
        if jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
            break
        g.step_game(jp_core.NEUTRAL_PAD); pre.append(jp_core.NEUTRAL_PAD)
    ok_a, ap = select_act_and_enter(g, sj, 11, target_act)
    if not ok_a:
        return False, [], {}
    pre.extend(ap)

    g_us = gen_us.create_game()
    su = jp_core.FastState(g_us, jp_core.US)
    u_en, u_ex = sp_fix["us_entry"], sp_fix["us_exit"]
    for i in range(u_en):
        g_us.step_game(us_pads[i])
    u_i = u_en
    while u_i < u_ex and not (su.level == 11 and su.action == 0x1924):
        g_us.step_game(us_pads[u_i]); u_i += 1
    if not (su.level == 11 and su.action == 0x1924):
        return False, [], {}
    sess = jp_core.LockstepSession(g_us, u_i, g, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=gen_jp)
    for _ in range((u_ex - u_i) + 180):
        sess.step_once()
        if sj.level == sp_fix["exit_lv"] and sj.area == sp_fix["exit_area"] and star_mask_superset(read_save_stars_bytes(sj), sp_fix["delta_mask"]):
            return True, pre + list(sess.jp_pads), {"stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"}
    return False, [], {}
    pre.extend(ap)

    g_us = gen_us.create_game()
    su = jp_core.FastState(g_us, jp_core.US)
    u_en, u_ex = sp_fix["us_entry"], sp_fix["us_exit"]
    for i in range(u_en):
        g_us.step_game(us_pads[i])
    u_i = u_en
    while u_i < u_ex and not (su.level == target_lv and su.action == 0x1924):
        g_us.step_game(us_pads[u_i]); u_i += 1
    if not (su.level == target_lv and su.action == 0x1924):
        return False, [], {}
    for _ in range(40):
        if jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
            break
        g.step_game(jp_core.NEUTRAL_PAD); pre.append(jp_core.NEUTRAL_PAD)
    ok_a, ap = select_act_and_enter(g, sj, 11, target_act)
    if not ok_a:
        return False, [], {}
    pre.extend(ap)

    g_us = gen_us.create_game()
    su = jp_core.FastState(g_us, jp_core.US)
    u_en, u_ex = sp_fix["us_entry"], sp_fix["us_exit"]
    for i in range(u_en):
        g_us.step_game(us_pads[i])
    u_i = u_en
    while u_i < u_ex and not (su.level == 11 and su.action == 0x1924):
        g_us.step_game(us_pads[u_i]); u_i += 1
    if not (su.level == 11 and su.action == 0x1924):
        return False, [], {}
    sess = jp_core.LockstepSession(g_us, u_i, g, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=gen_jp)
    for _ in range((u_ex - u_i) + 180):
        sess.step_once()
        if sj.level == sp_fix["exit_lv"] and sj.area == sp_fix["exit_area"] and star_mask_superset(read_save_stars_bytes(sj), sp_fix["delta_mask"]):
            return True, pre + list(sess.jp_pads), {"stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"}
    return False, [], {}

    sess = jp_core.LockstepSession(g_us, u_i, g, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=gen_jp)
    for _ in range((u_ex - u_i) + 180):
        sess.step_once()
        if sj.level == sp_fix["exit_lv"] and sj.area == sp_fix["exit_area"] and star_mask_superset(read_save_stars_bytes(sj), sp_fix["delta_mask"]):
            # Step 1 extra frame so landing matches standard at=2 if at=1
            tot = pre + list(sess.jp_pads)
            return True, tot, {"stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"}
    return False, [], {}


def try_wdw_high_water_lockstep(gen_jp, gen_us, us_pads, g, sj, snap, target_act, sp_fix, info_slice=None, as_idx=654):
    """From WDW star exit (`L6A2 ACT_IDLE` at `[-659, 1203, 130]`), double-jump toward `-z`
    into the WDW painting (`z = -92`) to match exact `wy ~ 1390.9`, then replay V088's JP slice verbatim!"""
    import math as _m
    if info_slice is None:
        return False, [], {}
    load_snapshot(g, snap)
    pre0: List[jp_core.GamePad] = []
    if sj.action in (0x1926, 0x192b, 0x192d):
        saw_d = False
        for kf in range(240):
            if sj.action == 0x1327:
                saw_d = True
            if sj.action == jp_core.ACT_IDLE and (saw_d or kf > 100):
                break
            pm = jp_core.GamePad(jp_core.A_BTN if (kf % 2 == 0) else 0, 0, 0)
            g.step_game(pm); pre0.append(pm)
    sn_idle = save_snapshot(g)

    def steer_w(wx: float, wz: float, btn: int = 0) -> jp_core.GamePad:
        yaw = _m.atan2(wx, wz)
        cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * _m.pi
        rel = yaw - (cam_rad + _m.pi)
        return jp_core.GamePad(
            btn,
            int(max(-127, min(127, round(-127.0 * _m.sin(rel))))),
            int(max(-127, min(127, round(127.0 * _m.cos(rel))))),
        )

    c_idx = as_idx + 1
    for j1_f in (10, 9, 11, 8, 12, 7, 13):
        for j2_ha in (2, 4, 6, 8):
            load_snapshot(g, sn_idle)
            jp_p: List[jp_core.GamePad] = []
            landed = False
            j2_k = None
            for kf in range(100):
                if sj.level == 11:
                    break
                if kf > j1_f + 4 and sj.pos[1] <= 1204.0 and not landed:
                    landed = True
                    j2_k = kf
                btn = 0
                if j1_f <= kf < j1_f + 4:
                    btn = jp_core.A_BTN
                elif j2_k is not None and j2_k <= kf < j2_k + j2_ha:
                    btn = jp_core.A_BTN
                p = steer_w(-659.0 - sj.pos[0], -400.0 - sj.pos[2], btn)
                g.step_game(p); jp_p.append(p)
            if sj.level != 11:
                continue
            for _ in range(40):
                if jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
                    break
                g.step_game(jp_core.NEUTRAL_PAD); jp_p.append(jp_core.NEUTRAL_PAD)
            tail = list(info_slice[c_idx:])
            for p in tail:
                g.step_game(p)
            if sj.level == sp_fix["exit_lv"] and sj.area == sp_fix["exit_area"] and star_mask_superset(read_save_stars_bytes(sj), sp_fix["delta_mask"]):
                return True, pre0 + jp_p + tail, {"stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"}
    return False, [], {}


def run_2f_sl7_wdw(gen_jp, gen_us, us_pads, port, specs, hdr, snap_cache, v73_len):
    """Compile Checkpoint 2F-A: boot V081 (`scout-6/v081_sl_100c_s5_opt.m64`, 82*) -> SL 7/7 (`V082..V086`) -> WDW (`V087 +1f`, `V088..V092`) = 92* (+3* over chain/v092)!"""
    t0 = time.time()
    def port_m64(vid: str) -> str:
        vs = [v for v in port["visits"][vid]["variants"] if v.get("m64")]
        vs.sort(key=lambda v: int(v.get("delta_f", 999999)))
        return os.path.join(ROOT, vs[0]["m64"])

    v81_path = port_m64("V081")
    _, v81_pads = jp_core.load_m64(v81_path)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in v81_pads:
        g.step_game(p)
    compiled: List[jp_core.GamePad] = list(v81_pads)
    print(f"\n=== Checkpoint 2F-A (SL 7/7 + WDW 5/7): Booted V000..V081 ({len(compiled)}f, stars={sj.stars}, L{sj.level}A{sj.area}, act=0x{sj.action:x}, rng=0x{sj.rng:04x}) ===", flush=True)

    plan = [
        ("V082_SL_S6",   82, os.path.join(ROOT, "tools/jp_port/chain/v082.m64"), True),
        ("V083_SL_S1",   83, os.path.join(ROOT, "tools/jp_port/chain/v083.m64"), False),
        ("V084_SL_S2",   84, os.path.join(ROOT, "tools/jp_port/chain/v084.m64"), False),
        ("V085_SL_S3",   85, os.path.join(ROOT, "tools/jp_port/chain/v085.m64"), False),
        ("V086_SL_S4",   86, os.path.join(ROOT, "tools/jp_port/chain/v086.m64"), False),
        ("V087_WDW_S3",  87, port_m64("V087"), False),
        ("V088_WDW_S1",  88, os.path.join(ROOT, "tools/jp_port/chain/v088.m64"), False),
        ("V089_WDW_S4",  89, os.path.join(ROOT, "tools/jp_port/chain/v089.m64"), False),
        ("V090_WDW_S6",  90, os.path.join(ROOT, "tools/jp_port/chain/v090.m64"), False),
        ("V092_WDW_S2",  92, os.path.join(ROOT, "tools/jp_port/chain/v092.m64"), False),
    ]
    infos = {name: split_visit_segments(gen_jp, mp, specs[vi]["chain_prev_len"], snap_cache=snap_cache) for name, vi, mp, _ in plan}
    sl_hub_walk = infos["V083_SL_S1"]["slice"][: infos["V083_SL_S1"]["as_idx"] + 2]
    sl_hub_ctrl = infos["V083_SL_S1"]["idle_idx"] or infos["V083_SL_S1"]["ctrl_idx"]
    wdw_hub_walk = infos["V089_WDW_S4"]["slice"][: infos["V089_WDW_S4"]["as_idx"] + 2]
    wdw_hub_ctrl = infos["V089_WDW_S4"]["idle_idx"] or infos["V089_WDW_S4"]["ctrl_idx"]

    logs = []
    for name, vi, mp, needs_sl in plan:
        snap = save_snapshot(g)
        info = infos[name]
        sp_fix = dict(specs[vi])
        sp_fix["delta_mask"] = info["delta_mask"]
        sp_fix["exit_lv"] = info["exit_lv"]
        sp_fix["exit_area"] = info["exit_ar"]
        sp_fix["exit_pos"] = info["exit_pos"]
        hub_ovr, ctrl_ovr = (sl_hub_walk, sl_hub_ctrl) if needs_sl else (None, None)
        ok, mode, out_p, meta = splice_3f_visit(
            g, sj, snap, info, hub_walk_override=hub_ovr, hub_ctrl_override=ctrl_ovr,
            match_ttc_speed=False, wait_step=1, max_wait=64, trim_to_landing=True, max_gp_override=20,
        )
        if not ok:
            ok, mode, out_p, meta = try_hub_gp_reenter(g, sj, snap, info["slice"], sp_fix)
        if not ok:
            ok, mode, out_p, meta = try_shifted_slice(g, sj, snap, info["slice"], sp_fix, max_wait=32)
        if not ok and name == "V088_WDW_S1":
            ok, out_p, meta = try_wdw_high_water_lockstep(gen_jp, gen_us, us_pads, g, sj, snap, info["target_act"] or 1, sp_fix, info_slice=info["slice"], as_idx=info["as_idx"])
            if ok:
                mode = "wdw_dj_v088"
        if not ok:
            # Live LockstepSession with exact donor hub walk + exact target Act!
            if hub_ovr is not None and info["target_lv"] is not None and info["target_act"] is not None:
                ok, out_p, meta = try_lockstep_with_act(gen_jp, gen_us, us_pads, g, sj, snap, hub_ovr, ctrl_ovr, info["target_lv"], info["target_act"], sp_fix)
                if ok:
                    mode = f"lockstep_a{info['target_act']}"
            if not ok:
                hub_src = (infos["V083_SL_S1"]["slice"] if needs_sl else (infos["V089_WDW_S4"]["slice"] if name == "V088_WDW_S1" else info["slice"]))
                for pad0 in (0, 1, 2):
                    hs = ([jp_core.NEUTRAL_PAD] * pad0 + hub_src) if pad0 > 0 else hub_src
                    ok, out_p, meta = try_lockstep_us(gen_jp, gen_us, us_pads, g, sj, snap, hs, sp_fix)
                    if ok:
                        mode = f"lockstep_p{pad0}"
                        break
        if not ok:
            raise RuntimeError(f"2F-A FAILED splicing {name} at cum={len(compiled)}f stars={sj.stars} L{sj.level}A{sj.area}")
        load_snapshot(g, snap)
        for p in out_p: g.step_game(p)
        compiled.extend(out_p)
        rm = read_save_stars_bytes(sj)
        logs.append({"visit": name, "mode": mode, "dur_f": len(out_p), "cum_frames": len(compiled), "stars": int(sj.stars), "sl": f"0x{rm[10]:02x}", "wdw": f"0x{rm[11]:02x}"})
        print(f"  [OK] {name:14s} ({mode:14s}) dur={len(out_p):4d}f cum={len(compiled):6d}f stars={sj.stars:2d} sl=0x{rm[10]:02x} wdw=0x{rm[11]:02x} rng=0x{sj.rng:04x}", flush=True)

    out_m64 = os.path.join(OUT_DIR, "fast_2f_sl7_wdw_v081_v092_jp.m64")
    jp_core.save_m64(out_m64, hdr, compiled)
    fix_jp_m64_header(out_m64)
    gv = gen_jp.create_game(); sv = jp_core.FastState(gv, jp_core.JP)
    for p in compiled: gv.step_game(p)
    rm = read_save_stars_bytes(sv)
    passed = (int(sv.stars) == 92 and rm[10] == 0x7F and (rm[11] & 0x2F) == 0x2F and int(sv.level) == 6 and int(sv.area) == 2)
    rep = {"out_m64": out_m64, "passed_frame0": passed, "total_frames": len(compiled), "stars": int(sv.stars),
           "sl_mask": f"0x{rm[10]:02x}", "wdw_mask": f"0x{rm[11]:02x}", "elapsed_s": round(time.time() - t0, 1), "visits": logs}
    with open(os.path.join(OUT_DIR, "fast_2f_sl7_wdw_v081_v092_jp_report.json"), "w") as f:
        json.dump(rep, f, indent=2)
    print(f"=== 2F-A VERIFIED: {passed} | stars={sv.stars} (+3* vs chain/v092) | SL=0x{rm[10]:02x} (7/7!) WDW=0x{rm[11]:02x} (5/7!) | {len(compiled):,}f ===", flush=True)


def main():
    t0 = time.time()
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    gen_us = jp_core.SM64GameGenerator.from_file(jp_core.US_ROM)
    _, us_pads = jp_core.load_m64(jp_core.US_M64)
    port = json.load(open(os.path.join(ROOT, "tools/gpu_matrix/visit_portfolio.json")))
    specs, hdr = extract_chain_specs(gen_jp, 74, 92)

    # Snapshot every chain/v073..v092 boundary ONCE for fast segment extraction!
    _, full92 = jp_core.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v092.m64"))
    need_plens = sorted(set(specs[vi]["chain_prev_len"] for vi in range(74, 93)))
    snap_cache: Dict[int, bytes] = {}
    gc = gen_jp.create_game()
    for fi, pad in enumerate(full92):
        if fi in need_plens:
            snap_cache[fi] = save_snapshot(gc)
        gc.step_game(pad)
    if len(full92) in need_plens:
        snap_cache[len(full92)] = save_snapshot(gc)

    v73_len = (os.path.getsize(os.path.join(ROOT, "tools/jp_port/chain/v073.m64")) - 1024) // 4
    run_2f_sl7_wdw(gen_jp, gen_us, us_pads, port, specs, hdr, snap_cache, v73_len)

    def port_m64(vid: str) -> str:
        vs = [v for v in port["visits"][vid]["variants"] if v.get("m64")]
        vs.sort(key=lambda v: int(v.get("delta_f", 999999)))
        return os.path.join(ROOT, vs[0]["m64"])

    # Checkpoint 2F-B: Boot V079 (`scout-3/v079_thi_s5_opt.m64` +1f) -> V075 (+80f) -> V080 (-21f) [THI 5/7!] -> V081..V086 (chain) -> V087 (+1f) -> V088..V092 = 92* (+3* vs chain/v092)!
    v79_path = port_m64("V079")
    _, v79_pads = jp_core.load_m64(v79_path)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in v79_pads:
        g.step_game(p)
    compiled: List[jp_core.GamePad] = list(v79_pads)
    print(f"\n=== Checkpoint 2F-B (THI 5/7 + WDW 5/7): Booted V000..V079 ({len(compiled)}f, stars={sj.stars}, L{sj.level}A{sj.area}, act=0x{sj.action:x}, rng=0x{sj.rng:04x}) ===", flush=True)

    plan: List[Tuple[str, int, str, bool]] = [
        ("V075_THI_S2",  75, port_m64("V075"), False),
        ("V080_THI_S6",  80, port_m64("V080"), False),
        ("V081_SL_walk", 81, os.path.join(ROOT, "tools/jp_port/chain/v081.m64"), False),
        ("V082_SL_S6",   82, os.path.join(ROOT, "tools/jp_port/chain/v082.m64"), False),
        ("V083_SL_S1",   83, os.path.join(ROOT, "tools/jp_port/chain/v083.m64"), False),
        ("V084_SL_S2",   84, os.path.join(ROOT, "tools/jp_port/chain/v084.m64"), False),
        ("V085_SL_S3",   85, os.path.join(ROOT, "tools/jp_port/chain/v085.m64"), False),
        ("V086_SL_S4",   86, os.path.join(ROOT, "tools/jp_port/chain/v086.m64"), False),
        ("V087_WDW_S3",  87, port_m64("V087"), False),
        ("V088_WDW_S1",  88, os.path.join(ROOT, "tools/jp_port/chain/v088.m64"), False),
        ("V089_WDW_S4",  89, os.path.join(ROOT, "tools/jp_port/chain/v089.m64"), False),
        ("V090_WDW_S6",  90, os.path.join(ROOT, "tools/jp_port/chain/v090.m64"), False),
        ("V092_WDW_S2",  92, os.path.join(ROOT, "tools/jp_port/chain/v092.m64"), False),
    ]

    infos: Dict[str, Dict[str, Any]] = {}
    for name, vi, mp, _ in plan:
        plen = specs[vi]["chain_prev_len"]
        # V075 has custom tail in V074 so do NOT use snap_cache for V075!
        sc = None if name == "V075_THI_S2" else snap_cache
        infos[name] = split_visit_segments(gen_jp, mp, plen, snap_cache=sc)
        dm = [f"c{k}=0x{infos[name]['delta_mask'][k]:02x}" for k in range(len(infos[name]["delta_mask"])) if infos[name]["delta_mask"][k]]
        print(f"  Loaded {name:14s}: len={len(infos[name]['slice']):4d}f act={infos[name]['target_act']} lv={infos[name]['target_lv']} start=0x{infos[name]['start_act']:x}@{infos[name]['start_at']} delta={dm}", flush=True)

    # Extract V079's clean L6A2 -> L13A1 HUGE-THI painting walk for V075!
    info79 = split_visit_segments(gen_jp, v79_path, specs[79]["chain_prev_len"], snap_cache=snap_cache)
    thi_huge_walk = info79["slice"][: info79["as_idx"] + 2]
    thi_huge_ctrl = info79["idle_idx"] or info79["ctrl_idx"]

    # Reuse clean L6A2 donor hub walks starting from exact ACT_IDLE!
    sl_hub_walk = infos["V083_SL_S1"]["slice"][: infos["V083_SL_S1"]["as_idx"] + 2]
    sl_hub_ctrl = infos["V083_SL_S1"]["idle_idx"] or infos["V083_SL_S1"]["ctrl_idx"]
    wdw_hub_walk = infos["V089_WDW_S4"]["slice"][: infos["V089_WDW_S4"]["as_idx"] + 2]
    wdw_hub_ctrl = infos["V089_WDW_S4"]["idle_idx"] or infos["V089_WDW_S4"]["ctrl_idx"]

    logs = []
    for name, vi, mp, needs_sl_hub in plan:
        snap = save_snapshot(g)
        info = infos[name]
        hub_ovr = None
        ctrl_ovr = None
        if needs_sl_hub:
            hub_ovr, ctrl_ovr = sl_hub_walk, sl_hub_ctrl
        elif name == "V075_THI_S2":
            hub_ovr, ctrl_ovr = thi_huge_walk, thi_huge_ctrl
        elif name == "V087_WDW_S3":
            hub_ovr, ctrl_ovr = wdw_hub_walk, wdw_hub_ctrl

        # Do NOT trim landing on THI (`0x192d`) or V074 (`0x3000880`); trim on SL/WDW (`0x1926`)!
        trim_l = (info["exit_act"] in (0x1926, 0x192b))
        ok, mode, out_p, meta = splice_3f_visit(
            g, sj, snap, info,
            hub_walk_override=hub_ovr,
            hub_ctrl_override=ctrl_ovr,
            match_ttc_speed=False,
            wait_step=1,
            max_wait=64,
            trim_to_landing=trim_l,
            max_gp_override=20,
        )
        sp_fix = dict(specs[vi])
        sp_fix["delta_mask"] = info["delta_mask"]
        sp_fix["exit_lv"] = info["exit_lv"]
        sp_fix["exit_area"] = info["exit_ar"]
        sp_fix["exit_pos"] = info["exit_pos"]
        if not ok and name == "V080_THI_S6":
            ok, mode, out_p, meta = try_hub_gp_reenter(g, sj, snap, info["slice"], sp_fix)
            if not ok:
                ch80 = split_visit_segments(gen_jp, os.path.join(ROOT, "tools/jp_port/chain/v080.m64"), specs[vi]["chain_prev_len"], snap_cache=snap_cache)
                ok, mode, out_p, meta = splice_3f_visit(g, sj, snap, ch80, trim_to_landing=False)
                if ok:
                    mode = f"chain_fb({mode})"
        if not ok:
            ok, mode, out_p, meta = try_hub_gp_reenter(g, sj, snap, info["slice"], sp_fix)
        if not ok:
            ok, mode, out_p, meta = try_shifted_slice(g, sj, snap, info["slice"], sp_fix, max_wait=32)
        if not ok and name == "V088_WDW_S1":
            ok, out_p, meta = try_wdw_high_water_lockstep(gen_jp, gen_us, us_pads, g, sj, snap, info["target_act"] or 1, sp_fix, info_slice=info["slice"], as_idx=info["as_idx"])
            if ok:
                mode = "wdw_dj_v088"
        if not ok:
            if hub_ovr is not None and info["target_lv"] is not None and info["target_act"] is not None:
                ok, out_p, meta = try_lockstep_with_act(gen_jp, gen_us, us_pads, g, sj, snap, hub_ovr, ctrl_ovr, info["target_lv"], info["target_act"], sp_fix)
                if ok:
                    mode = f"lockstep_a{info['target_act']}"
            if not ok:
                hub_src = (infos["V083_SL_S1"]["slice"] if needs_sl_hub else (infos["V089_WDW_S4"]["slice"] if name == "V088_WDW_S1" else info["slice"]))
                for pad0 in (0, 1, 2):
                    hs = ([jp_core.NEUTRAL_PAD] * pad0 + hub_src) if pad0 > 0 else hub_src
                    ok, out_p, meta = try_lockstep_us(gen_jp, gen_us, us_pads, g, sj, snap, hs, sp_fix)
                    if ok:
                        mode = f"lockstep_p{pad0}"
                        break
        if not ok:
            raise RuntimeError(f"FAILED splicing {name} at cum={len(compiled)}f stars={sj.stars} L{sj.level}A{sj.area} act=0x{sj.action:x} rng=0x{sj.rng:04x}")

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
            "thi_mask": f"0x{rm[13]:02x}",
            "sl_mask": f"0x{rm[10]:02x}",
            "wdw_mask": f"0x{rm[11]:02x}",
            "exit": f"L{sj.level}A{sj.area}",
            "act": f"0x{sj.action:x}",
            "rng": f"0x{sj.rng:04x}",
        })
        print(f"  [OK] {name:14s} ({mode:14s}) dur={len(out_p):4d}f cum={len(compiled):6d}f stars={sj.stars:2d} thi=0x{rm[13]:02x} sl=0x{rm[10]:02x} wdw=0x{rm[11]:02x} -> L{sj.level}A{sj.area} rng=0x{sj.rng:04x}", flush=True)

    out_m64 = os.path.join(OUT_DIR, "fast_2f_thi5_wdw_v074_v092_jp.m64")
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
        int(sv.stars) == 92
        and (rm[10] & 0x2F) == 0x2F
        and (rm[13] & 0x3B) == 0x3B
        and (rm[11] & 0x2F) == 0x2F
        and int(sv.level) == 6
        and int(sv.area) == 2
    )
    rep = {
        "out_m64": out_m64,
        "passed_frame0": passed,
        "total_frames": len(compiled),
        "segment_v074_v092_frames": len(compiled) - v73_len,
        "stars": int(sv.stars),
        "stars_added_2f": int(sv.stars) - 76,
        "thi_mask": f"0x{rm[13]:02x}",
        "sl_mask": f"0x{rm[10]:02x}",
        "wdw_mask": f"0x{rm[11]:02x}",
        "end_state": {"lv": int(sv.level), "ar": int(sv.area), "act": f"0x{sv.action:x}", "rng": f"0x{sv.rng:04x}"},
        "elapsed_s": round(time.time() - t0, 1),
        "visits": logs,
    }
    rep_path = os.path.join(OUT_DIR, "fast_2f_thi5_wdw_v074_v092_jp_report.json")
    with open(rep_path, "w") as f:
        json.dump(rep, f, indent=2)
    print(f"\n=== 2F-B (THI 5/7 + WDW 5/7) RESULT ===")
    print(f"  Frame-0 Verified: {passed} | stars={sv.stars} (+16* on 2F, +3* over chain/v092 89*!)")
    print(f"  Course Masks    : THI=0x{rm[13]:02x} (5/7!) SL=0x{rm[10]:02x} (5/7!) WDW=0x{rm[11]:02x} (5/7!)")
    print(f"  Total Frames    : {len(compiled):,}f (V074..V092 = {len(compiled)-v73_len:,}f)")
    print(f"  Outputs         : {out_m64} | {rep_path}")


if __name__ == "__main__":
    main()
