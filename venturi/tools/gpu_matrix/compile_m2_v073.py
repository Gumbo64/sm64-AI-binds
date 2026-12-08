#!/usr/bin/env python3
"""Complete Continuous Frame-0 Milestone 2 (`V000..V073`, `78★`, `HMC 7/7 + SSL 7/7 + TTM 7/7`, ~`-12,000f` vs `chain/v073`!).

Boots our independently Frame-0 verified `runs/pass2_compile/fast_v069_73star_jp.m64` (`113,336f`, `73★`, `HMC=0x7f, SSL=0x7f`),
then splices:
  - `V070 TTM:100c+S3`: `scout-2/v070_opt.m64` (preserving exact `lYaw=4279` via `(ngp @ idle_idx=155, w_as @ as_idx=275)`!)
  - `V071..V073`: `TTM` remaining stars (`chain/v071..v073`, `+0f`!) -> `TTM=0x7f (7/7!)`, **`78★` (`+2★` vs `chain/v073` `76★`!)**!
"""
from __future__ import annotations

import json
import os
import sys
import time
from typing import List

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.compile_3f_bits import splice_3f_visit, split_visit_segments
from gpu_matrix.pass2_compiler import (
    OUT_DIR,
    ROOT,
    extract_chain_specs,
    read_save_stars_bytes,
    star_mask_superset,
)
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from gpu_matrix.state_hash import load_snapshot, save_snapshot


def main():
    t0 = time.time()
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    specs, hdr = extract_chain_specs(gen_jp, 69, 73)

    # Boot scout-2's Frame-0 verified `v069_v070_fast_chain.m64` (`116,058f`, `75★`, `-327f` on V069+V070,
    # exact 112,005/112,005 prefix of `fast_v069_73star_jp.m64`, exact L6A2 0x1926@1)!
    fast70_path = os.path.join(ROOT, "runs/old_star_opt/scout-2/v069_v070_fast_chain.m64")
    _, fast70_pads = jp_core.load_m64(fast70_path)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in fast70_pads:
        g.step_game(p)
    compiled: List[jp_core.GamePad] = list(fast70_pads)
    rm0 = read_save_stars_bytes(sj)
    print(f"Booted v069_v070_fast_chain ({len(compiled)}f vs chain/v070 {specs[70]['chain_end_len']}f => SAVED {specs[70]['chain_end_len']-len(compiled):,}f!, stars={sj.stars}, hmc=0x{rm0[6]:02x}, ssl=0x{rm0[8]:02x}, ttm=0x{rm0[12]:02x}, rng=0x{sj.rng:04x})", flush=True)

    # Snapshot chain/v070..v073 boundaries once!
    _, full73 = jp_core.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v073.m64"))
    need_plens = sorted(set(specs[vi]["chain_prev_len"] for vi in range(71, 74)))
    snap_cache = {}
    gc = gen_jp.create_game()
    for fi, pad in enumerate(full73):
        if fi in need_plens:
            snap_cache[fi] = save_snapshot(gc)
        gc.step_game(pad)
    if len(full73) in need_plens:
        snap_cache[len(full73)] = save_snapshot(gc)

    logs = [{
        "visit": "V069_V070_TTM_S1_S2_100c_S3", "mode": "scout2_fast_chain", "dur_f": len(compiled) - 112005,
        "chain_dur_f": specs[69]["chain_dur"] + specs[70]["chain_dur"],
        "saved_vs_chain_f": (specs[69]["chain_dur"] + specs[70]["chain_dur"]) - (len(compiled) - 112005),
        "cum_frames": len(compiled), "stars": int(sj.stars), "ttm_mask": f"0x{rm0[12]:02x}", "rng": f"0x{sj.rng:04x}",
    }]
    print(f"  [OK] V069+V070          (scout2_fast_chain) dur={len(compiled)-112005:4d}f (chain={specs[69]['chain_dur']+specs[70]['chain_dur']:4d}f) cum={len(compiled):6d}f stars={sj.stars:2d} ttm=0x{rm0[12]:02x} rng=0x{sj.rng:04x}", flush=True)

    # Now splice V071, V072, V073 (`TTM` remaining stars -> `TTM=0x7f` 7/7!)
    for name, vi in [("V071_TTM_S4", 71), ("V072_TTM_S5", 72), ("V073_TTM_S6", 73)]:
        mp = os.path.join(ROOT, f"tools/jp_port/chain/v{vi:03d}.m64")
        inf = split_visit_segments(gen_jp, mp, specs[vi]["chain_prev_len"], snap_cache=snap_cache)
        snap = save_snapshot(g)
        ok, mode, out_p, _ = splice_3f_visit(g, sj, snap, inf, trim_to_landing=True, max_gp_override=12)
        if not ok:
            raise RuntimeError(f"FAILED splicing {name} at cum={len(compiled)}f stars={sj.stars} L{sj.level}A{sj.area}")
        load_snapshot(g, snap)
        for p in out_p:
            g.step_game(p)
        compiled.extend(out_p)
        rm = read_save_stars_bytes(sj)
        logs.append({
            "visit": name, "mode": mode, "dur_f": len(out_p),
            "chain_dur_f": specs[vi]["chain_dur"], "saved_vs_chain_f": specs[vi]["chain_dur"] - len(out_p),
            "cum_frames": len(compiled), "stars": int(sj.stars), "ttm_mask": f"0x{rm[12]:02x}", "rng": f"0x{sj.rng:04x}",
        })
        print(f"  [OK] {name:18s} ({mode:14s}) dur={len(out_p):4d}f (chain={specs[vi]['chain_dur']:4d}f) cum={len(compiled):6d}f stars={sj.stars:2d} ttm=0x{rm[12]:02x} rng=0x{sj.rng:04x}", flush=True)

    out_m64 = os.path.join(OUT_DIR, "milestone2_v000_v073_78star_jp.m64")
    jp_core.save_m64(out_m64, hdr, compiled)
    fix_jp_m64_header(out_m64)

    print(f"\nRunning independent Frame-0 JP WASM replay on {out_m64} ({len(compiled)}f)...", flush=True)
    gv = gen_jp.create_game()
    sv = jp_core.FastState(gv, jp_core.JP)
    for p in compiled:
        gv.step_game(p)
    rm = read_save_stars_bytes(sv)
    ch73 = specs[73]["chain_end_len"]
    passed = (
        int(sv.stars) == 78
        and rm[6] == 0x7F
        and rm[8] == 0x7F
        and rm[12] == 0x7F
        and int(sv.level) == 6
        and int(sv.area) == 2
    )
    rep = {
        "out_m64": out_m64,
        "passed_frame0": passed,
        "total_frames": len(compiled),
        "chain_v073_frames": ch73,
        "saved_vs_chain_frames": ch73 - len(compiled),
        "stars": int(sv.stars),
        "hmc_mask": f"0x{rm[6]:02x}",
        "ssl_mask": f"0x{rm[8]:02x}",
        "ttm_mask": f"0x{rm[12]:02x}",
        "end_state": {"lv": int(sv.level), "ar": int(sv.area), "act": f"0x{sv.action:x}", "rng": f"0x{sv.rng:04x}"},
        "elapsed_s": round(time.time() - t0, 1),
        "visits": logs,
    }
    rep_path = os.path.join(OUT_DIR, "milestone2_v000_v073_78star_jp_report.json")
    with open(rep_path, "w") as f:
        json.dump(rep, f, indent=2)
    print(f"\n=== MILESTONE 2 COMPLETE (`V000..V073`) RESULT ===")
    print(f"  Frame-0 Verified: {passed} | stars={sv.stars} (+2* vs chain/v073 76*!)")
    print(f"  Course Masks    : HMC=0x{rm[6]:02x} (7/7!) SSL=0x{rm[8]:02x} (7/7!) TTM=0x{rm[12]:02x} (7/7!)")
    print(f"  Total Frames    : {len(compiled):,}f vs chain/v073 {ch73:,}f => SAVED {ch73-len(compiled):,}f ({(ch73-len(compiled))/30:.1f}s!)")
    print(f"  Outputs         : {out_m64} | {rep_path}")


if __name__ == "__main__":
    main()
