#!/usr/bin/env python3
"""Unlock -40f..-60f SUB-ZERO on V080 THI:S6 Wiggler!
With pd=(1.5,0.5,12.0) + delay=2, LockstepSession already hits:
  DIALOG_150 (-18f, dist=0.0u), DIALOG_151 (-9f, dist=18.5u), DIALOG_168 (0f, dist=12.8u)!
Now we diagnose/finish Hit #3 -> DIALOG_152 -> Star Grab cleanly for -40..-60f SUB-ZERO!"""
from __future__ import annotations

import ctypes
import math
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3")
import jp_core
import solve_v087_wdw_s3 as sv87
import solve_v080_wiggler as sv80
import solve_v080_subzero as sv80s
from sm64_binds.Sm64Game import GamePad

US_ROM = sv87.US_ROM
JP_ROM = sv87.JP_ROM
US_M64 = sv87.US_M64
CHAIN = sv87.CHAIN
OUT_DIR = sv87.OUT_DIR


def main():
    gen_us = jp_core.SM64GameGenerator.from_file(US_ROM)
    gen_jp = jp_core.SM64GameGenerator.from_file(JP_ROM)
    _, us_pads = jp_core.load_m64(US_M64)
    seed_m64 = f"{CHAIN}/v078.m64"
    hdr, p78 = jp_core.load_m64(seed_m64)

    gu = gen_us.create_game()
    for i in range(99260):
        gu.step_game(us_pads[i])
    snap_us = jp_core.dump_mutable(gen_us, gu)

    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in p78:
        g.step_game(p)
    out0 = list(p78)
    for _ in range(2):
        p = GamePad(0, 0, 0); g.step_game(p); out0.append(p)
    for t in range(400):
        if sj.level == 13 and sj.area == 2:
            break
        if sj.action == 0x00001327 or sj.dialog != -1:
            p = GamePad(0x8000 if t % 2 == 0 else 0, 0, 0)
        else:
            btn = 0x8000 if (sj.pos[2] > 2600 and t % 16 < 6) else 0
            p = sv80.steer(sj, -4682.0, 3150.0, btn=btn, mag=80.0)
        g.step_game(p); out0.append(p)
    a2_idx = len(out0)
    snap_a2 = jp_core.dump_mutable(gen_jp, g)

    # 1. Sweep fine PD gains around (1.5, 0.5, 12.0) to see if pure Lockstep hits ALL 4 dialogs!
    best = None
    for pd in (
        (1.3, 0.4, 10.0),
        (1.4, 0.45, 11.0),
        (1.5, 0.5, 12.0),
        (1.6, 0.5, 13.0),
        (1.7, 0.55, 14.0),
        (1.8, 0.55, 14.0),
        (1.5, 0.3, 12.0),
        (1.5, 0.7, 14.0),
    ):
        jp_core.restore_mutable(gen_jp, g, snap_a2)
        jp_core.restore_mutable(gen_us, gu, snap_us)
        out = list(out0)
        ls = jp_core.LockstepSession(gu, 99260, g, us_pads, jp_pads_out=out, jp_gen=gen_jp, pd_gain=pd)
        while ls.u_idx <= 100625:
            ls.step_once()
            if sj.level == 6 and sj.area == 2:
                break
        hit = (sj.level == 6 and sj.area == 2 and sj.stars == 80)
        dur = len(out) - a2_idx
        dlgs = [(d["us_id"], d["delta"], round(d["post_dist"], 1)) for d in ls.dialogs_synced]
        print(f"[pure pd={pd}] hit={hit} dur={dur}f (delta={dur-1366:+d}f) stars={sj.stars} dlgs={dlgs}", flush=True)
        if hit and (best is None or dur < best[0]):
            best = (dur, list(out), f"pure_pd({pd})")

    # 2. Hybrid: Lockstep pd=(1.5, 0.5, 12.0) through DIALOG_168 (Hit #2, u_rel=852..900, ALREADY -27f, 12.8u exact!)
    #    then fast closed-loop Hit #3 -> DIALOG_152 (-20..-30f more!) -> Star Grab!
    print("=== Hybrid: Lockstep pd=(1.5,0.5,12.0) through DIALOG_168 -> fast Hit #3 ===", flush=True)
    for cut_rel in (855, 865, 880, 900, 920, 940, 960, 980):
        jp_core.restore_mutable(gen_jp, g, snap_a2)
        jp_core.restore_mutable(gen_us, gu, snap_us)
        out = list(out0)
        ls = jp_core.LockstepSession(gu, 99260, g, us_pads, jp_pads_out=out, jp_gen=gen_jp, pd_gain=(1.5, 0.5, 12.0))
        while ls.u_idx < 99260 + cut_rel:
            ls.step_once()
        # Print state at cut_rel
        wig, _ = sv80.find_wiggler_and_star(sj)
        ok, full = sv80.fight_wiggler(g, sj, out, seed_m64, hdr, mode="direct")
        dur = len(full) - a2_idx
        print(f"[hybrid(1.5) cut_rel={cut_rel}] ok={ok} dur={dur}f (delta={dur-1366:+d}f) stars={sj.stars} wig@cut={wig}", flush=True)
        if ok and (best is None or dur < best[0]):
            best = (dur, full, f"hybrid_1.5(cut={cut_rel})")

    if best:
        dur, full, desc = best
        out_p = f"{OUT_DIR}/v080_thi_s6_wiggler_opt.m64"
        sv87.save_jp_m64(out_p, hdr, full)
        v = sv80.verify_v080_frame0(out_p, seed_m64)
        rp, rgp = sv80s.test_coverage(gen_jp, full, a2_idx, n_trials=20)
        print(f">>> SUB-ZERO WINNER V080 ({desc}): VERIFY={v}", flush=True)
        print(f">>> COVERAGE (20 trials): rng={rp}/20 rng+gt={rgp}/20", flush=True)


if __name__ == "__main__":
    main()
