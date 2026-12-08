#!/usr/bin/env python3
"""Compile & Frame-0 verify `runs/pass2_compile/fast_30star_v026_v2.m64` atop `scout-1/v018_to_v019_weld.m64` (`28,002f`)!

Chains:
  - `V000..V017` (`chain/v017`, `22,807f`)
  - `V018 (-26f) + V019 (+109f) + V022 (+0f)` (`scout-1/v018_to_v019_weld.m64`, `28,002f`, `24★`, `bob=0x73`!)
  - `V020` (`BoB S6`), `V021` (`BoB S4`) -> `26★` (`bob=0x7f` 7/7!)
  - `V022` AUTO-SKIPPED (`bob=0x73` already collected!)
  - `V023 BBH:S1` (`scout-1/v023_opt` `+155f` -> `v023_opt_ne` `+164f` -> `opt3` `+463f` -> `opt2` `+467f` with `door_gp`!)
  - `V024`, `V025`, `V026` -> `30★` at `L26A1` ready for `V027` Milestone-1 closer!
"""
from __future__ import annotations

import json
import math
import os
import struct
import sys
import time
from typing import List, Optional, Tuple

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.pass2_compiler import (
    OUT_DIR,
    ROOT,
    extract_chain_specs,
    read_save_stars_bytes,
    star_mask_superset,
    try_hub_gp_reenter,
    try_lockstep_us,
    try_shifted_slice,
    verify_slice_on_state,
)
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from gpu_matrix.state_hash import load_snapshot, save_snapshot


def try_door_gp_wide(g, sj, snap_start: bytes, cpads: List[jp_core.GamePad], spec, max_ngp: int = 16):
    """Extended `door_gp` (up to `max_ngp` Ground Pounds before the Courtyard door) for `2/10` V023 opts (`+155f`/`+164f`)!"""
    load_snapshot(g, snap_start)
    start_lv = int(sj.level)
    door_pos = None
    as_start = None
    target_lv = None
    target_ar = None
    hub_traj = []
    for i, p in enumerate(cpads):
        if sj.level == start_lv:
            door_pos = (float(sj.pos[0]), float(sj.pos[2]))
            if sj.action not in (0x1300, 0x1321, 0x1322):
                hub_traj.append((i, float(sj.pos[0]), float(sj.pos[2])))
        if as_start is None and sj.level != start_lv:
            as_start = i; target_lv = int(sj.level); target_ar = int(sj.area); break
        g.step_game(p)
    if as_start is None or door_pos is None:
        return False, "", [], {}
    stop_idx = None; brake_pos = None
    for idx_t, xt, zt in reversed(hub_traj):
        if math.hypot(door_pos[0] - xt, door_pos[1] - zt) >= 1650.0:
            stop_idx = idx_t; brake_pos = (xt, zt); break
    if stop_idx is None:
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

    tx, tz = door_pos
    for ngp in range(0, max_ngp + 1):
        load_snapshot(g, snap_start)
        out: List[jp_core.GamePad] = []
        for p in cpads[:stop_idx]:
            g.step_game(p); out.append(p)
        for _ in range(40):
            if sj.action == jp_core.ACT_IDLE or sj.level != start_lv: break
            p = steer_to(brake_pos[0], brake_pos[1], 0); g.step_game(p); out.append(p)
        for _ in range(15):
            if sj.action == jp_core.ACT_IDLE or sj.level != start_lv: break
            g.step_game(jp_core.NEUTRAL_PAD); out.append(jp_core.NEUTRAL_PAD)
        if sj.level != start_lv: continue
        for _ in range(ngp):
            for k in range(56):
                p = jp_core.GamePad(jp_core.A_BTN, 0, 0) if k < 4 else (jp_core.GamePad(0x2000, 0, 0) if k in (7, 8) else jp_core.NEUTRAL_PAD)
                g.step_game(p); out.append(p)
                if k >= 22 and sj.action == jp_core.ACT_IDLE: break
        for _ in range(200):
            if sj.level == target_lv and sj.area == target_ar: break
            mid_z = (brake_pos[1] + tz) * 0.5
            use_mid = (abs(sj.pos[0] - tx) > 150.0 and math.hypot(sj.pos[0] - tx, sj.pos[2] - tz) > 800.0)
            p = steer_to(tx, mid_z if use_mid else tz, 0); g.step_game(p); out.append(p)
        if not (sj.level == target_lv and sj.area == target_ar): continue
        for off in (as_start, max(0, as_start - 1)):
            ok, full_out, meta = verify_slice_on_state(g, sj, snap_start, out + cpads[off:], spec)
            if ok:
                return True, f"door_gp{ngp}", full_out, meta
    return False, "", [], {}


def main():
    t0 = time.time()
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    gen_us = jp_core.SM64GameGenerator.from_file(jp_core.US_ROM)
    _, us_pads = jp_core.load_m64(jp_core.US_M64)
    specs, hdr = extract_chain_specs(gen_jp, 17, 26)

    # 1. Independently Frame-0 verify scout-1/v018_to_v019_weld.m64!
    weld_path = os.path.join(ROOT, "runs/old_star_opt/scout-1/v018_to_v019_weld.m64")
    raw = open(weld_path, "rb").read()
    crc, cc = struct.unpack_from("<IH", raw, 0xE4)
    _, weld_pads = jp_core.load_m64(weld_path)
    _, ch17 = jp_core.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v017.m64"))
    pref_ok = (len(weld_pads) > len(ch17) and weld_pads[:len(ch17)] == ch17)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in weld_pads:
        g.step_game(p)
    rm = read_save_stars_bytes(sj)
    print(f"Verified v018_to_v019_weld: len={len(weld_pads)}f crc=0x{crc:08x} cc=0x{cc:04x} pref_ok={pref_ok} stars={sj.stars} bob=0x{rm[1]:02x} L{sj.level}A{sj.area} act=0x{sj.action:x} at={sj.action_timer} rng=0x{sj.rng:04x}", flush=True)
    if not (pref_ok and crc == 0x4EAA3D0E and cc == 0x004A and sj.stars == 24 and rm[1] == 0x73):
        raise RuntimeError("v018_to_v019_weld verification failed!")

    compiled: List[jp_core.GamePad] = list(weld_pads)
    logs = [{"visit": "V000..V019+V022_weld", "mode": "direct", "dur_f": len(compiled), "cum_frames": len(compiled), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"}]

    def splice_visit(vi: int, cands: List[Tuple[str, List[jp_core.GamePad]]], allow_wide_door: bool = False):
        spec = specs[vi]
        snap = save_snapshot(g)
        # Measure live ctrl_delta
        load_snapshot(g, snap); slv = int(sj.level); cl = None
        for kf in range(260):
            if kf > 5 and sj.level == slv and not sj.busy() and sj.action not in (0x1926,0x192b,0x1928,0x192c,0x1327):
                cl = kf; break
            g.step_game(jp_core.NEUTRAL_PAD)
        cr = spec.get("ctrl_ref")
        cd = (cl - cr) if (cl is not None and cr is not None) else 0

        for cname, cpads in cands:
            synced = ([jp_core.NEUTRAL_PAD]*cd + cpads) if cd > 0 else (cpads[-cd:] if cd < 0 and len(cpads) > (-cd)+20 else cpads)
            ok, out_p, meta = verify_slice_on_state(g, sj, snap, cpads, spec)
            if ok:
                return cname, "direct", out_p
            for off in (cd, cd+1, cd-1, 1, -1, 2, -2, 3, -3, 4, -4):
                if off == 0 or abs(off) > 80: continue
                mp = ([jp_core.NEUTRAL_PAD]*off + cpads) if off > 0 else (cpads[-off:] if len(cpads) > (-off)+20 else None)
                if mp is None: continue
                ok, out_p, meta = verify_slice_on_state(g, sj, snap, mp, spec)
                if ok:
                    return cname, f"sync_{off:+d}f", out_p
            if allow_wide_door:
                ok, lbl, out_p, meta = try_door_gp_wide(g, sj, snap, synced, spec, max_ngp=16)
                if ok:
                    return cname, lbl, out_p
            else:
                ok, lbl, out_p, meta = try_hub_gp_reenter(g, sj, snap, synced, spec)
                if ok:
                    return cname, lbl, out_p
            ok, lbl, out_p, meta = try_shifted_slice(g, sj, snap, synced, spec, max_wait=8)
            if ok:
                return cname, lbl, out_p
        # Clean ACT_IDLE wait sweep (`w = 0..32` at exact post-Save&Continue ACT_IDLE -> +4 RNG/f in L26A1 Courtyard with 0.0u drift!)
        for cname, cpads in cands:
            load_snapshot(g, snap)
            idle_i = None; saw_d = False
            for idx, p in enumerate(cpads[:240]):
                if sj.action == 0x1327: saw_d = True
                if sj.action == jp_core.ACT_IDLE and (saw_d or idx > 100):
                    idle_i = idx; break
                g.step_game(p)
            if idle_i is not None:
                for w_id in range(1, 33):
                    mp = cpads[:idle_i] + [jp_core.NEUTRAL_PAD] * w_id + cpads[idle_i:]
                    ok, out_p, meta = verify_slice_on_state(g, sj, snap, mp, spec)
                    if ok:
                        return cname, f"idle_w{w_id}f", out_p
        # Lockstep fallback (with 0..12f wait at exact ACT_IDLE!)
        ch_sl = spec["chain_slice"]
        synced = ([jp_core.NEUTRAL_PAD]*cd + ch_sl) if cd > 0 else (ch_sl[-cd:] if cd < 0 and len(ch_sl) > (-cd)+20 else ch_sl)
        load_snapshot(g, snap); c_ins = None; saw_d = False
        for idx, p in enumerate(synced[:240]):
            if sj.action == 0x1327: saw_d = True
            if sj.action == jp_core.ACT_IDLE and (saw_d or idx > 100):
                c_ins = idx; break
            g.step_game(p)
        c_ins = c_ins if c_ins is not None else 155
        for w_ls in range(0, 16):
            hs = synced if w_ls == 0 else (synced[:c_ins] + [jp_core.NEUTRAL_PAD] * w_ls + synced[c_ins:])
            ok, out_p, meta = try_lockstep_us(gen_jp, gen_us, us_pads, g, sj, snap, hs, spec)
            if ok:
                return "lockstep_7310m", (f"lockstep_w{w_ls}" if w_ls > 0 else "lockstep"), out_p
            if w_ls in (0, 1):
                print(f"    [debug V{vi:03d} w_ls={w_ls}] c_ins={c_ins} cd={cd} meta={meta} end=L{sj.level}A{sj.area} stars={sj.stars} pos={[round(x,1) for x in sj.pos]}", flush=True)
        raise RuntimeError(f"FAILED splicing V{vi:03d} at cum={len(compiled)}f stars={sj.stars} rng=0x{sj.rng:04x}")

    # Load V023 Pareto candidates sorted fastest -> widest!
    v23_prev = specs[23]["chain_prev_len"]
    v23_cands = []
    for cname, relp in [
        ("v023_scout1_opt_p155",    "runs/old_star_opt/scout-1/v023_opt.m64"),
        ("v023_scout1_opt_ne_p164", "runs/old_star_opt/scout-1/v023_opt_ne.m64"),
        ("v023_bbh_s1_opt3",        "runs/old_star_opt/scout-3/v023_bbh_s1_opt3.m64"),
        ("v023_bbh_s1_opt2",        "runs/old_star_opt/scout-3/v023_bbh_s1_opt2.m64"),
    ]:
        _, ps = jp_core.load_m64(os.path.join(ROOT, relp))
        v23_cands.append((cname, list(ps[v23_prev:])))

    _, p26_opt = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/scout-2/v026_opt.m64"))
    v26_cands = [("v026_opt", list(p26_opt[specs[26]["chain_prev_len"]:])), ("chain", specs[26]["chain_slice"])]

    # Try V023 Pareto choices (v023_scout1_opt_p155 -> v023_scout1_opt_ne_p164 -> opt3 -> opt2) until V024..V026 all pass cleanly!
    # Also sweep door_gp on V023 so if V026 hits an unlucky Big Boo RNG, the next V023 alt-RNG unlocks V026 cleanly!
    for vi in (20, 21):
        snap = save_snapshot(g)
        cname, mode, out_p = splice_visit(vi, [("chain", specs[vi]["chain_slice"])], allow_wide_door=False)
        load_snapshot(g, snap)
        for p in out_p: g.step_game(p)
        compiled.extend(out_p)
        logs.append({"visit": f"V{vi:03d}", "variant": cname, "mode": mode, "dur_f": len(out_p), "cum_frames": len(compiled), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"})
        print(f"  [OK] V{vi:03d} {cname:24s} ({mode:11s}) dur={len(out_p):4d}f cum={len(compiled):5d}f stars={sj.stars:2d} L{sj.level}A{sj.area} rng=0x{sj.rng:04x}", flush=True)

    snap_v21 = save_snapshot(g)
    plen_v21 = len(compiled)
    llen_v21 = len(logs)

    # Try each V023 variant in Pareto order; commit the first one whose downstream V024->V025->V026 ALL succeed!
    chain_ok = False
    for v23_name, v23_sl in v23_cands:
        load_snapshot(g, snap_v21)
        compiled = compiled[:plen_v21]
        logs = logs[:llen_v21]
        try:
            cname23, mode23, out23 = splice_visit(23, [(v23_name, v23_sl)], allow_wide_door=True)
            load_snapshot(g, snap_v21)
            for p in out23: g.step_game(p)
            compiled.extend(out23)
            logs.append({"visit": "V023", "variant": cname23, "mode": mode23, "dur_f": len(out23), "cum_frames": len(compiled), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"})
            print(f"  [OK] V023 {cname23:24s} ({mode23:11s}) dur={len(out23):4d}f cum={len(compiled):5d}f stars={sj.stars:2d} L{sj.level}A{sj.area} rng=0x{sj.rng:04x}", flush=True)
            for vi, cands in [
                (24, [("chain", specs[24]["chain_slice"])]),
                (25, [("chain", specs[25]["chain_slice"])]),
                (26, v26_cands),
            ]:
                snap = save_snapshot(g)
                cname, mode, out_p = splice_visit(vi, cands, allow_wide_door=False)
                load_snapshot(g, snap)
                for p in out_p: g.step_game(p)
                compiled.extend(out_p)
                logs.append({"visit": f"V{vi:03d}", "variant": cname, "mode": mode, "dur_f": len(out_p), "cum_frames": len(compiled), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"})
                print(f"  [OK] V{vi:03d} {cname:24s} ({mode:11s}) dur={len(out_p):4d}f cum={len(compiled):5d}f stars={sj.stars:2d} L{sj.level}A{sj.area} rng=0x{sj.rng:04x}", flush=True)
            chain_ok = True
            break
        except RuntimeError as e:
            print(f"  [PARETO NEXT] V023 {v23_name} blocked downstream ({e}); trying next #211 V023 variant...", flush=True)
    if not chain_ok:
        raise RuntimeError("All V023 Pareto variants failed downstream V024..V026!")

    out_m64 = os.path.join(OUT_DIR, "fast_30star_v026_v2.m64")
    jp_core.save_m64(out_m64, hdr, compiled)
    fix_jp_m64_header(out_m64)

    print(f"\nRunning independent Frame-0 JP WASM replay on {out_m64} ({len(compiled)}f)...", flush=True)
    gv = gen_jp.create_game(); sv = jp_core.FastState(gv, jp_core.JP)
    for p in compiled: gv.step_game(p)
    rm_end = read_save_stars_bytes(sv)
    passed = (int(sv.stars) == 30 and star_mask_superset(rm_end, specs[26]["req_mask"]) and int(sv.level) == 26 and int(sv.area) == 1)
    ch26 = specs[26]["chain_end_len"]
    us26 = specs[26]["us_exit"]
    rep = {
        "out_m64": out_m64, "passed_frame0": passed, "total_frames": len(compiled),
        "vs_fast_v1_37188f": len(compiled) - 37188,
        "saved_vs_chain_v026_frames": ch26 - len(compiled),
        "us_7310m_v026_frames": us26, "delta_vs_us_frames": len(compiled) - us26,
        "stars": int(sv.stars),
        "end_state": {"lv": int(sv.level), "ar": int(sv.area), "act": f"0x{sv.action:x}", "rng": f"0x{sv.rng:04x}"},
        "elapsed_s": round(time.time() - t0, 1), "visits": logs,
    }
    with open(os.path.join(OUT_DIR, "fast_30star_v026_v2_report.json"), "w") as f:
        json.dump(rep, f, indent=2)
    print(f"\n=== FAST 30* V026 v2 RESULT ===")
    print(f"  Frame-0 Verified: {passed} | stars={sv.stars} L{sv.level}A{sv.area} act=0x{sv.action:x} rng=0x{sv.rng:04x}")
    print(f"  Total Frames    : {len(compiled):,}f (vs fast_v1 37,188f => {len(compiled)-37188:+,}f! vs chain/v026 {ch26:,}f => SAVED {ch26-len(compiled):,}f!)")
    print(f"  vs US 7310M     : {len(compiled)-us26:+,}f (US={us26:,}f)")


if __name__ == "__main__":
    main()
