#!/usr/bin/env python3
"""1T (nice -n 10) Batch A — Priority A (Milestone 1) Native-Propagation Sub-Zero Sweep (#347).

Uses native `atlas_search --mode speedup` (NO `OSS_TRIAL_GOAL` / `OSS_SELECT=route`, matching @scout-4's
proven config) with strict `first_hit(end_zone)` anti-phantom verification + 10/10 RNG+GT invariance audit!

Also pre-applies our verified -2f Save Menu fix on V004 (1329f -> 1327f = +0f vs US) before running speedup!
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

# (vi, slug, minutes, offset_from_crs, allow_fast_not_subzero)
BATCH_A = [
    (4,  "ccm_s4_reds",     1.20, 0,   True),   # Starts from -2f Save Menu fix (1327f = +0f vs US)!
    (8,  "bitdw_s1_reds",   1.20, 0,   True),   # +2f vs US
    (1,  "ccm_s1_slide",    1.20, 145, False),  # Focus L5A2 Slide + L5A1 exit!
    (6,  "ccm_s6_wallkick", 0.90, 0,   False),  # Short 160f active!
    (7,  "pss_s1_box",      1.10, 0,   False),
    (10, "pss_s2_fast",     1.10, 0,   False),
    (12, "wf_s2_top",       1.00, 0,   False),
    (13, "wf_s3_wildblue",  1.00, 0,   False),
    (16, "wf_s6_wall",      0.90, 0,   False),
    (20, "bob_s3_island",   1.00, 0,   True),   # +1f vs US
    (21, "bob_s4_reds",     1.10, 0,   False),
    (24, "bbh_s4_reds",     1.10, 0,   False),
    (25, "bbh_s3_books",    1.00, 0,   False),
    (28, "bbh_s5_eye",      1.10, 0,   False),
]


def build_v004_save_menu_fix(gen, meta):
    """Apply verified -2f Save Menu fix on V004 (A at k=155 -> ACT_IDLE at k=158 instead of k=160)."""
    vp4 = list(meta["cur_pads"][meta["n0"]:])
    fixed_vp = list(vp4[:145]) + [GamePad(0, 0, 0)] * 10 + [GamePad(0x8000, 0, 0)] + [GamePad(0, 0, 0)] * 2 + list(vp4[160:])
    full = list(meta["prev_pads"]) + fixed_vp
    sf, zf, _, _ = first_hit(gen, meta["snap0"], meta["n0"], full, meta["end_l"], meta["end_a"], meta["end_s"], meta["delta_mask"])
    assert zf is not None and zf == meta["orig_zf"] - 2, (zf, meta["orig_zf"])
    return full[:zf]


def main():
    t0 = time.time()
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_durs = load_us_durations()

    for vi, slug, mins, off_crs, allow_fast in BATCH_A:
        meta = analyze_visit(gen, vi)
        us_d = us_durs[vi]
        seed_pads = list(meta["cur_pads"])
        sp_from = meta["crs_f"] + off_crs
        sp_to = meta["orig_sf"] + 5

        if vi == 4:
            # First bank our verified -2f Save Menu fix (1329f -> 1327f = +0f vs US, 10/10 RNG+GT)!
            fixed4 = build_v004_save_menu_fix(gen, meta)
            bank_if_improved(gen, meta, us_d, slug, fixed4, require_subzero=False)
            seed_pads = fixed4
            sp_from -= 2
            sp_to -= 2

        print(
            f"\n=== [V{vi:03d} {slug}] orig_z={meta['orig_z_dur']}f (US={us_d}f, d={meta['orig_z_dur']-us_d:+d}f) "
            f"win=[{sp_from}..{sp_to}] ({sp_to-sp_from}f) {mins:.2f}m ===",
            flush=True,
        )
        res = run_speedup_native(
            gen, meta, us_d, slug, seed_pads,
            sp_from=sp_from, sp_to=sp_to,
            minutes=mins, seed_rng=300 + vi, explore=0.35, prop=0.35, corridor=0,
        )
        if res is not None:
            bank_if_improved(gen, meta, us_d, slug, res, require_subzero=(not allow_fast))

    led = load_ledger()
    print(f"\n=== BATCH A (M1) DONE in {(time.time()-t0)/60:.1f}m | Summary: {led.get('summary')} ===", flush=True)
    for k, v in sorted(led["entries"].items()):
        print(
            f"  {k} ({v['slug']}): z={v['orig_z_dur']}f -> {v['new_z_dur']}f "
            f"(REAL={v['real_saved']:+d}f, dUS={v['delta_vs_us']:+d}f, inv={v['inv_rng']}/{v['inv_gt']}/{v['inv_rng_gt']})",
            flush=True,
        )


if __name__ == "__main__":
    main()
