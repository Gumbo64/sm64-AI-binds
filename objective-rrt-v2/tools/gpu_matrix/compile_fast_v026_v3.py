#!/usr/bin/env python3
"""Compile & Frame-0 verify `runs/pass2_compile/fast_30star_v026_v3.m64` (`V000..V026`, `30★`),
folding `scout-1` `#283` (`v002_to_v003_weld.m64` `-230f`, `v004_opt.m64` `-2f`, `v015_opt.m64` `-2f`),
`scout-2` `V011` / `V014` (`-123f`!), `scout-1`/`scout-4`/`scout-6` `V018+V019+V022`, and `#211` Pareto `V023..V026`!

Preserves `fast_30star_v026.m64` (`37,188f`) and `fast_30star_v026_v2.m64` (`35,836f`) untouched on disk.
"""
from __future__ import annotations

import json
import os
import sys
import time
from typing import List, Tuple

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.compile_fast_v026 import try_door_gp_wide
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


def main():
    t0 = time.time()
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    gen_us = jp_core.SM64GameGenerator.from_file(jp_core.US_ROM)
    _, us_pads = jp_core.load_m64(jp_core.US_M64)
    specs, hdr = extract_chain_specs(gen_jp, 3, 26)

    def load_sl(rel: str, prev_vi: int) -> List[jp_core.GamePad]:
        plen = (os.path.getsize(os.path.join(ROOT, f"tools/jp_port/chain/v{prev_vi:03d}.m64")) - 1024) // 4
        _, ps = jp_core.load_m64(os.path.join(ROOT, rel))
        return ps[plen:]

    # 1. Boot `scout-1/v002_to_v003_weld.m64` (`7,743f`, `5★`, `-227f` vs chain/v003!)
    weld02_path = os.path.join(ROOT, "runs/old_star_opt/scout-1/v002_to_v003_weld.m64")
    _, weld02_pads = jp_core.load_m64(weld02_path)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in weld02_pads:
        g.step_game(p)
    compiled: List[jp_core.GamePad] = list(weld02_pads)
    logs = [{"visit": "V000..V003_weld", "mode": "scout1_weld", "dur_f": len(compiled), "cum_frames": len(compiled), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"}]
    print(f"Booted V002+V003 weld: {len(compiled)}f (chain/v003={specs[3]['chain_end_len']}f => SAVED {specs[3]['chain_end_len']-len(compiled)}f!) stars={sj.stars} L{sj.level}A{sj.area} act=0x{sj.action:x}@{sj.action_timer} rng=0x{sj.rng:04x}", flush=True)

    def splice_visit(vi: int, cands: List[Tuple[str, List[jp_core.GamePad]]], allow_wide_door: bool = False):
        spec = specs[vi]
        snap = save_snapshot(g)
        load_snapshot(g, snap); slv = int(sj.level); cl = None
        for kf in range(260):
            if kf > 5 and sj.level == slv and not sj.busy() and sj.action not in (0x1926,0x192b,0x1928,0x192c,0x1327):
                cl = kf; break
            g.step_game(jp_core.NEUTRAL_PAD)
        cr = spec.get("ctrl_ref")
        cd = (cl - cr) if (cl is not None and cr is not None) else 0

        for cname, cpads in cands:
            synced = ([jp_core.NEUTRAL_PAD]*cd + cpads) if cd > 0 else (cpads[-cd:] if cd < 0 and len(cpads) > (-cd)+20 else cpads)
            ok, out_p, _ = verify_slice_on_state(g, sj, snap, cpads, spec)
            if ok:
                return cname, "direct", out_p
            for off in (cd, cd+1, cd-1, 1, -1, 2, -2, 3, -3, 4, -4):
                if off == 0 or abs(off) > 80:
                    continue
                mp = ([jp_core.NEUTRAL_PAD]*off + cpads) if off > 0 else (cpads[-off:] if len(cpads) > (-off)+20 else None)
                if mp is None:
                    continue
                ok, out_p, _ = verify_slice_on_state(g, sj, snap, mp, spec)
                if ok:
                    return cname, f"sync_{off:+d}f", out_p
            if allow_wide_door:
                ok, lbl, out_p, _ = try_door_gp_wide(g, sj, snap, synced, spec, max_ngp=16)
                if ok:
                    return cname, lbl, out_p
            ok, lbl, out_p, _ = try_hub_gp_reenter(g, sj, snap, synced, spec)
            if ok:
                return cname, lbl, out_p
            ok, lbl, out_p, _ = try_shifted_slice(g, sj, snap, synced, spec, max_wait=32)
            if ok:
                return cname, lbl, out_p
        # Lockstep fallback
        ok, out_p, _ = try_lockstep_us(gen_jp, gen_us, us_pads, g, sj, snap, cands[-1][1], spec)
        if ok:
            return cands[-1][0], "lockstep", out_p
        return "", "", []

    # 2. Splice V004..V017 (`v004_opt`, `v011_opt`, `v014_opt`, `v015_opt`!)
    early_plan = {
        4:  [("v004_scout1_opt", load_sl("runs/old_star_opt/scout-1/v004_opt.m64", 3)), ("chain", load_sl("tools/jp_port/chain/v004.m64", 3))],
        11: [("v011_scout2_opt", load_sl("runs/old_star_opt/scout-2/v011_opt.m64", 10)), ("chain", load_sl("tools/jp_port/chain/v011.m64", 10))],
        14: [
            ("v014_scout2_fast", load_sl("runs/old_star_opt/scout-2/v014_wf_100c_s4_fast.m64", 13)),
            ("v014_tas120_opt",  load_sl("runs/old_star_opt/tas120-explorer/v014_opt.m64", 13)),
            ("chain",            load_sl("tools/jp_port/chain/v014.m64", 13)),
        ],
        15: [("v015_scout1_opt", load_sl("runs/old_star_opt/scout-1/v015_opt.m64", 14)), ("chain", load_sl("tools/jp_port/chain/v015.m64", 14))],
    }
    for vi in range(4, 18):
        cands = early_plan.get(vi, [("chain", load_sl(f"tools/jp_port/chain/v{vi:03d}.m64", vi - 1))])
        sn = save_snapshot(g)
        cname, mode, out_p = splice_visit(vi, cands)
        if not out_p:
            raise RuntimeError(f"FAILED V{vi:03d} at cum={len(compiled)}f stars={sj.stars}")
        load_snapshot(g, sn)
        for p in out_p:
            g.step_game(p)
        compiled.extend(out_p)
        logs.append({"visit": f"V{vi:03d}", "variant": cname, "mode": mode, "dur_f": len(out_p), "cum_frames": len(compiled), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"})
        print(f"  [OK] V{vi:03d} {cname:22s} ({mode:12s}) dur={len(out_p):4d}f (chain={specs[vi]['chain_dur']:4d}f) cum={len(compiled):6d}f stars={sj.stars:2d} rng=0x{sj.rng:04x}", flush=True)

    # 3. V018..V019(+V022): Try scout-1 v018_to_v019_weld slice first, else v018_opt_subzero + v019 Pareto cascade!
    sn17 = save_snapshot(g)
    sl_weld18 = load_sl("runs/old_star_opt/scout-1/v018_to_v019_weld.m64", 17)
    weld18_ok = False
    for sh in (0, 1, -1, 2, -2):
        load_snapshot(g, sn17)
        cand = ([jp_core.NEUTRAL_PAD]*sh + sl_weld18) if sh > 0 else (sl_weld18[-sh:] if sh < 0 else sl_weld18)
        for p in cand:
            g.step_game(p)
        rm = read_save_stars_bytes(sj)
        if sj.stars == 24 and rm[1] == 0x73 and sj.level == 6 and sj.area == 1:
            weld18_ok = True
            compiled.extend(cand)
            logs.append({"visit": "V018+V019+V022", "variant": "v018_to_v019_weld", "mode": f"sh{sh:+d}", "dur_f": len(cand), "cum_frames": len(compiled), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"})
            print(f"  [OK] V018+V019+V022 weld  (sh{sh:+d}        ) dur={len(cand):4d}f cum={len(compiled):6d}f stars={sj.stars:2d} bob=0x{rm[1]:02x} rng=0x{sj.rng:04x}", flush=True)
            break

    if not weld18_ok:
        load_snapshot(g, sn17)
        v18_cands = [
            ("v018_opt_subzero", load_sl("runs/old_star_opt/scout-4/v018_opt.m64", 17)),
            ("v018_chain",       load_sl("tools/jp_port/chain/v018.m64", 17)),
        ]
        cname, mode, out_p = splice_visit(18, v18_cands)
        if not out_p:
            raise RuntimeError("FAILED V018!")
        load_snapshot(g, sn17)
        for p in out_p: g.step_game(p)
        compiled.extend(out_p)
        logs.append({"visit": "V018", "variant": cname, "mode": mode, "dur_f": len(out_p), "cum_frames": len(compiled), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"})
        print(f"  [OK] V018 {cname:22s} ({mode:12s}) dur={len(out_p):4d}f cum={len(compiled):6d}f stars={sj.stars:2d} rng=0x{sj.rng:04x}", flush=True)

        sn18 = save_snapshot(g)
        v19_cands = [
            ("v019_scout1_p152",   load_sl("runs/old_star_opt/scout-1/v019_opt.m64", 18)),
            ("v019_scout6_p257",   load_sl("runs/old_star_opt/scout-6/v019_opt.m64", 18)),
            ("v019_scout6_alt274", load_sl("runs/old_star_opt/scout-6/v019_opt_7310m_alt_rng.m64", 18)),
            ("v019_rng_free",      load_sl("runs/old_star_opt/scout-6/v019_opt_rng_free.m64", 18)),
        ]
        # Note: v019_scout1/scout6 collect BOTH V019 (0x63) and V022 (0x10) -> bob=0x73!
        sp19 = dict(specs[19])
        cname, mode, out_p = splice_visit(19, v19_cands)
        if not out_p:
            raise RuntimeError("FAILED V019!")
        load_snapshot(g, sn18)
        for p in out_p: g.step_game(p)
        compiled.extend(out_p)
        logs.append({"visit": "V019", "variant": cname, "mode": mode, "dur_f": len(out_p), "cum_frames": len(compiled), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"})
        print(f"  [OK] V019 {cname:22s} ({mode:12s}) dur={len(out_p):4d}f cum={len(compiled):6d}f stars={sj.stars:2d} bob=0x{read_save_stars_bytes(sj)[1]:02x} rng=0x{sj.rng:04x}", flush=True)

    # 4. V020..V022 (auto-skip V022 if bob=0x73 already collected!)
    for vi in (20, 21, 22):
        rm = read_save_stars_bytes(sj)
        if star_mask_superset(rm, specs[vi]["delta_mask"]):
            print(f"  [SKIP] V{vi:03d} already satisfied!", flush=True)
            continue
        sn = save_snapshot(g)
        cname, mode, out_p = splice_visit(vi, [("chain", load_sl(f"tools/jp_port/chain/v{vi:03d}.m64", vi - 1))])
        if not out_p:
            raise RuntimeError(f"FAILED V{vi:03d}!")
        load_snapshot(g, sn)
        for p in out_p: g.step_game(p)
        compiled.extend(out_p)
        logs.append({"visit": f"V{vi:03d}", "variant": cname, "mode": mode, "dur_f": len(out_p), "cum_frames": len(compiled), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"})
        print(f"  [OK] V{vi:03d} {cname:22s} ({mode:12s}) dur={len(out_p):4d}f cum={len(compiled):6d}f stars={sj.stars:2d} rng=0x{sj.rng:04x}", flush=True)

    # 5. #211 Pareto backtracking across V023 -> V024 -> V025 -> V026!
    v23_cands = [
        ("v023_scout1_opt_p155",    load_sl("runs/old_star_opt/scout-1/v023_opt.m64", 22)),
        ("v023_scout1_opt_ne_p164", load_sl("runs/old_star_opt/scout-1/v023_opt_ne.m64", 22)),
        ("v023_bbh_s1_opt3",        load_sl("runs/old_star_opt/scout-5/v023_bbh_s1_opt3.m64", 22)),
        ("v023_bbh_s1_opt2",        load_sl("runs/old_star_opt/scout-5/v023_bbh_s1_opt2.m64", 22)),
    ]
    v26_cands = [
        ("v026_opt",   load_sl("runs/old_star_opt/tas120-explorer/v026_opt.m64", 25)),
        ("v026_chain", load_sl("tools/jp_port/chain/v026.m64", 25)),
    ]
    sn22 = save_snapshot(g)
    base_len = len(compiled)
    solved_tail = False
    for v23_name, v23_sl in v23_cands:
        load_snapshot(g, sn22)
        c23, m23, p23 = splice_visit(23, [(v23_name, v23_sl)], allow_wide_door=True)
        if not p23:
            continue
        load_snapshot(g, sn22)
        for p in p23: g.step_game(p)
        tail_pads = list(p23)
        tail_logs = [{"visit": "V023", "variant": c23, "mode": m23, "dur_f": len(p23), "cum_frames": base_len + len(tail_pads), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"}]
        print(f"  [TRY] V023 {c23:24s} ({m23:10s}) dur={len(p23):4d}f cum={base_len+len(tail_pads):6d}f rng=0x{sj.rng:04x}", flush=True)
        ok_rest = True
        for vi in (24, 25, 26):
            sn = save_snapshot(g)
            cands_i = v26_cands if vi == 26 else [("chain", load_sl(f"tools/jp_port/chain/v{vi:03d}.m64", vi - 1))]
            cn, md, op = splice_visit(vi, cands_i)
            if not op:
                print(f"    [BACKTRACK] V{vi:03d} blocked after {v23_name}; trying next #211 V023 variant...", flush=True)
                ok_rest = False
                break
            load_snapshot(g, sn)
            for p in op: g.step_game(p)
            tail_pads.extend(op)
            tail_logs.append({"visit": f"V{vi:03d}", "variant": cn, "mode": md, "dur_f": len(op), "cum_frames": base_len + len(tail_pads), "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"})
            print(f"  [OK] V{vi:03d} {cn:22s} ({md:12s}) dur={len(op):4d}f cum={base_len+len(tail_pads):6d}f stars={sj.stars:2d} rng=0x{sj.rng:04x}", flush=True)
        if ok_rest:
            compiled.extend(tail_pads)
            logs.extend(tail_logs)
            solved_tail = True
            break
    if not solved_tail:
        raise RuntimeError("FAILED V023..V026 across all #211 Pareto variants!")

    out_m64 = os.path.join(OUT_DIR, "fast_30star_v026_v3.m64")
    jp_core.save_m64(out_m64, hdr, compiled)
    fix_jp_m64_header(out_m64)

    # Independent continuous Frame-0 JP WASM replay!
    gv = gen_jp.create_game()
    sv = jp_core.FastState(gv, jp_core.JP)
    for p in compiled:
        gv.step_game(p)
    rm = read_save_stars_bytes(sv)
    ch26 = specs[26]["chain_end_len"]
    passed = (int(sv.stars) == 30 and rm[1] == 0x7F and rm[2] == 0x7F and rm[4] == 0x7F and int(sv.level) == 26 and int(sv.area) == 1)
    rep = {
        "out_m64": out_m64,
        "passed_frame0": passed,
        "total_frames": len(compiled),
        "chain_v026_frames": ch26,
        "saved_vs_chain_frames": ch26 - len(compiled),
        "saved_vs_v2_frames": 35836 - len(compiled),
        "delta_vs_us_7310m": len(compiled) - 34683,
        "stars": int(sv.stars),
        "end_state": {"lv": int(sv.level), "ar": int(sv.area), "act": f"0x{sv.action:x}", "at": int(sv.action_timer), "rng": f"0x{sv.rng:04x}"},
        "elapsed_s": round(time.time() - t0, 1),
        "visits": logs,
    }
    rep_path = os.path.join(OUT_DIR, "fast_30star_v026_v3_report.json")
    with open(rep_path, "w") as f:
        json.dump(rep, f, indent=2)
    print(f"\n=== fast_30star_v026_v3 RESULT ===", flush=True)
    print(f"  Frame-0 Verified: {passed} | stars={sv.stars} | L{sv.level}A{sv.area} act=0x{sv.action:x} rng=0x{sv.rng:04x}", flush=True)
    print(f"  Total Frames    : {len(compiled):,}f vs v2 35,836f ({len(compiled)-35836:+d}f) | vs chain {ch26:,}f (SAVED {ch26-len(compiled):,}f = {(ch26-len(compiled))/30:.1f}s!!) | vs US 34,683f ({len(compiled)-34683:+d}f!)", flush=True)
    print(f"  Outputs         : {out_m64} | {rep_path}", flush=True)


if __name__ == "__main__":
    main()
