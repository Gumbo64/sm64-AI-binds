#!/usr/bin/env python3
"""1T (nice -n 10) Batch 1 — Priority A (Milestone 1) Surgical Sub-Zero Speedup Sweep (#347).

Targets 8 high-ROI M1 single-star visits with surgical course-only `stars:<end_st>` windows
(skipping 115f Star Dance overhead + chaining improvements across 2 passes: full-active -> final-approach!):
  V001 (CCM:S1 Slide), V004 (CCM:S4 Reds + Hub check), V007 (PSS:S1 Box), V010 (PSS:S2 Fast),
  V008 (BitDW:S1 Reds), V012 (WF:S2 Top), V013 (WF:S3 Wild Blue), V028 (BBH:S5 Eye).

Every banked entry is Frame-0 JP WASM verified + 10/10 RNG + 10/10 GT + 10/10 Combined RNG+GT!
"""
from __future__ import annotations

import os
import shutil
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
sys.path.insert(0, os.path.join(ROOT, "tools/old_star_opt/scout-3"))
import jp_core as C
from sm64_binds import SM64GameGenerator
from subzero_driver import (
    BANK_DIR,
    analyze_visit,
    bank_if_subzero,
    load_ledger,
    load_us_durations,
    run_speedup_window,
    save_ledger,
)

BATCH1 = [
    # (vi, slug, pass1_min, pass2_tail_len, pass2_min, explore1, explore2)
    (12, "wf_s2_top",       0.75, 160, 0.50, 0.45, 0.55),
    (13, "wf_s3_wildblue",  0.75, 130, 0.50, 0.45, 0.55),
    (10, "pss_s2_fast",     1.00, 260, 0.75, 0.45, 0.55),
    (7,  "pss_s1_box",      1.00, 260, 0.75, 0.45, 0.55),
    (1,  "ccm_s1_slide",    1.00, 260, 0.75, 0.45, 0.55),
    (4,  "ccm_s4_reds",     1.00, 260, 0.75, 0.45, 0.55),
    (8,  "bitdw_s1_reds",   1.00, 260, 0.75, 0.45, 0.55),
    (28, "bbh_s5_eye",      1.00, 240, 0.75, 0.45, 0.55),
]


def main():
    t0 = time.time()
    # Cleanly rename earlier smoke entry V054 -> ssl_s1_klepto if present
    led = load_ledger()
    if "V054" in led["entries"] and led["entries"]["V054"].get("slug") == "smoke":
        old_p = led["entries"]["V054"]["m64"]
        new_p = os.path.join(BANK_DIR, "v054_ssl_s1_klepto_subzero.m64")
        if os.path.exists(old_p):
            shutil.move(old_p, new_p)
        led["entries"]["V054"]["slug"] = "ssl_s1_klepto"
        led["entries"]["V054"]["m64"] = new_p
        save_ledger(led)

    gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_durs = load_us_durations()

    for vi, slug, m1, tail_len, m2, exp1, exp2 in BATCH1:
        meta = analyze_visit(gen, vi)
        us_d = us_durs[vi]
        cur_best = list(meta["cur_pads"])
        cur_star_f = meta["star_f"]
        active = cur_star_f - meta["crs_f"]
        print(
            f"\n=== [V{vi:03d} {slug}] orig={meta['orig_dur']}f (US={us_d}f, d={meta['orig_dur']-us_d:+d}f) "
            f"crs={meta['crs_f']} star={cur_star_f} active={active}f ===",
            flush=True,
        )

        # Pass 1: Full active course window (crs_f .. star_f + 2)
        p1 = run_speedup_window(
            gen, meta, us_d, f"{slug}_p1", cur_best,
            sp_from=meta["crs_f"], sp_to=cur_star_f + 2,
            minutes=m1, seed_rng=100 + vi, explore=exp1, prop=0.35, goal_mode="star",
        )
        if p1 is not None:
            saved1 = len(cur_best) - len(p1)
            cur_best = p1
            cur_star_f -= saved1
            bank_if_subzero(gen, meta, us_d, slug, cur_best)

        # Pass 2: Tight final-approach window (max(crs_f, star_f - tail_len) .. star_f + 2)
        sp2_from = max(meta["crs_f"], cur_star_f - tail_len)
        p2 = run_speedup_window(
            gen, meta, us_d, f"{slug}_p2", cur_best,
            sp_from=sp2_from, sp_to=cur_star_f + 2,
            minutes=m2, seed_rng=200 + vi, explore=exp2, prop=0.45, goal_mode="star",
        )
        if p2 is not None:
            cur_best = p2
            bank_if_subzero(gen, meta, us_d, slug, cur_best)

    led = load_ledger()
    print(f"\n=== BATCH 1 DONE in {(time.time()-t0)/60:.1f}m | Summary: {led.get('summary')} ===", flush=True)
    for k, v in sorted(led["entries"].items()):
        print(
            f"  {k} ({v['slug']}): {v['orig_dur']}f -> {v['new_dur']}f "
            f"(dUS={v['delta_vs_us']:+d}f, inv={v['inv_rng']}/{v['inv_gt']}/{v['inv_rng_gt']})",
            flush=True,
        )


if __name__ == "__main__":
    main()
