#!/usr/bin/env python3
"""1T (nice -n 10) Batch B — Priority B (HMC / SSL / JRB) Native-Propagation Sub-Zero Sweep (#347),
plus quick V008 DIALOG_090 -1f check!

Strict anti-phantom verification (first_hit(end_zone), pad_diffs > 0) + 10/10 RNG+GT invariance audit!
"""
from __future__ import annotations

import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
sys.path.insert(0, os.path.join(ROOT, "tools/old_star_opt/scout-3"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad
from subzero_driver import (
    analyze_visit,
    bank_if_improved,
    first_hit,
    load_ledger,
    load_us_durations,
    run_speedup_native,
)

# (vi, slug, minutes, off_from_crs, end_pad)
BATCH_B = [
    (43, "hmc_s3_metal",     1.00, 0,   5),   # ZERO Star Dance!
    (44, "hmc_s4_toxic",     1.00, 0,   5),   # ZERO Star Dance!
    (45, "hmc_s5_emergency", 1.00, 0,   5),   # ZERO Star Dance!
    (54, "ssl_s1_klepto",    1.00, 0,   5),
    (56, "ssl_s3_pyramid",   1.10, 0,   5),
    (58, "ssl_s2_atop",      0.90, 0,   5),
    (60, "ssl_exit_key",     0.60, 0,   5),
    (61, "jrb_s1_ship_a2",   1.50, 279, 5),   # Focused L12A2 Sunken Ship (k=503..1000)!
]


def try_v008_dlg90_fix(gen, us_durs):
    meta = analyze_visit(gen, 8)
    vp8 = list(meta["cur_pads"][meta["n0"]:])
    # Try pressing A at k=347 (1f earlier than k=348) and shifting vp8[355:] by -1f!
    for a_k in (346, 347):
        cand_vp = list(vp8[:337]) + [GamePad(0, 0, 0)] * (a_k - 337) + [GamePad(0x8000, 0, 0)] + [GamePad(0, 0, 0)] * (354 - a_k - 1) + list(vp8[355:])
        full = list(meta["prev_pads"]) + cand_vp
        sf, zf, _, _ = first_hit(gen, meta["snap0"], meta["n0"], full, meta["end_l"], meta["end_a"], meta["end_s"], meta["delta_mask"])
        if zf is not None and zf < meta["orig_zf"]:
            print(f"[V008 DIALOG_090] a_k={a_k}: z={meta['orig_zf']} -> {zf} (REAL_SAVED={zf-meta['orig_zf']:+d}f)!", flush=True)
            bank_if_improved(gen, meta, us_durs[8], "bitdw_s1_reds", full[:zf], require_subzero=False)
            return
    print("[V008 DIALOG_090] -1f shift broke downstream alignment (0f saved).", flush=True)


def main():
    t0 = time.time()
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_durs = load_us_durations()

    try_v008_dlg90_fix(gen, us_durs)

    for vi, slug, mins, off_crs, end_pad in BATCH_B:
        meta = analyze_visit(gen, vi)
        us_d = us_durs[vi]
        sp_from = meta["crs_f"] + off_crs
        sp_to = (meta["orig_sf"] + end_pad) if meta["orig_sf"] else meta["orig_zf"]
        print(
            f"\n=== [V{vi:03d} {slug}] orig_z={meta['orig_z_dur']}f (US={us_d}f, d={meta['orig_z_dur']-us_d:+d}f) "
            f"win=[{sp_from}..{sp_to}] ({sp_to-sp_from}f) {mins:.2f}m ===",
            flush=True,
        )
        res = run_speedup_native(
            gen, meta, us_d, slug, meta["cur_pads"],
            sp_from=sp_from, sp_to=sp_to,
            minutes=mins, seed_rng=400 + vi, explore=0.35, prop=0.35, corridor=0,
        )
        if res is not None:
            bank_if_improved(gen, meta, us_d, slug, res, require_subzero=True)

    led = load_ledger()
    print(f"\n=== BATCH B (HMC/SSL/JRB) DONE in {(time.time()-t0)/60:.1f}m | Summary: {led.get('summary')} ===", flush=True)
    for k, v in sorted(led["entries"].items()):
        print(
            f"  {k} ({v['slug']}): z={v['orig_z_dur']}f -> {v['new_z_dur']}f "
            f"(REAL={v['real_saved']:+d}f, dUS={v['delta_vs_us']:+d}f, inv={v['inv_rng']}/{v['inv_gt']}/{v['inv_rng_gt']})",
            flush=True,
        )


if __name__ == "__main__":
    main()
