#!/usr/bin/env python3
"""SURGICAL HIT #3 LOCK ON V080 THI:S6 WIGGLER -> -40f..-60f SUB-ZERO!!
At u=930 (j=905, ALREADY -25f!), JP is only 22.4u from US and misses Hit #3 stomp at u=936..942 by 12u!
Steering directly onto Wiggler head for u=910..945 lands Hit #3 ON THE EXACT US FRAME (-25f!)
-> triggers JP DIALOG_152 (-18..-27f MORE!) -> total -43f..-55f SUB-ZERO!!"""
from __future__ import annotations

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

    # First run Lockstep pd=(1.5, 0.5, 12.0) to u_rel=905 (j=880, d=-25f) and snapshot!
    ls0 = jp_core.LockstepSession(gu, 99260, g, us_pads, jp_pads_out=out0, jp_gen=gen_jp, pd_gain=(1.5, 0.5, 12.0))
    while ls0.u_idx < 99260 + 905:
        ls0.step_once()
    snap_j905 = jp_core.dump_mutable(gen_jp, g)
    snap_u905 = jp_core.dump_mutable(gen_us, gu)
    base_len = len(out0)
    print(f"@u=905: j={base_len-a2_idx} (d={base_len-a2_idx-905:+d}f) pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})", flush=True)

    # Sweep surgical Hit #3 stomp homing window [h_start..h_end] onto Wiggler head,
    # keeping US buttons (jump/bounce!), then hand right back to Lockstep!
    best = None
    for h_start in (905, 912, 918, 924, 930):
        for h_end in (938, 944, 950, 958):
            for pd_after in ((1.5, 0.5, 12.0), (2.2, 0.7, 18.0), None):
                jp_core.restore_mutable(gen_jp, g, snap_j905)
                jp_core.restore_mutable(gen_us, gu, snap_u905)
                out = list(out0)
                ls = jp_core.LockstepSession(gu, 99260 + 905, g, us_pads, jp_pads_out=out, jp_gen=gen_jp, pd_gain=pd_after)
                stomp_hit = False
                while ls.u_idx <= 100625 and (len(out) - a2_idx) < 1450:
                    r = ls.u_idx - 99260
                    wig, _ = sv80.find_wiggler_and_star(sj)
                    if wig is not None and wig[4] == 3:
                        stomp_hit = True
                    if h_start <= r < h_end and wig is not None and wig[4] == 1 and not stomp_hit:
                        up = us_pads[ls.u_idx]
                        p = sv80.steer(sj, wig[1], wig[3], btn=up.button, mag=80.0)
                        ls._step_us()
                        ls._step_jp(p)
                    else:
                        ls.step_once()
                    if sj.level == 6 and sj.area == 2:
                        break
                hit = (sj.level == 6 and sj.area == 2 and sj.stars == 80)
                dur = len(out) - a2_idx
                if hit or stomp_hit:
                    dlgs = [(d["us_id"], d["us_dur"], d["jp_dur"], d["delta"], round(d["post_dist"], 1)) for d in ls.dialogs_synced]
                    if hit or (h_end == 944 and pd_after is None):
                        print(f"[h={h_start}..{h_end} pd={pd_after}] stomp={stomp_hit} HIT={hit} dur={dur}f (delta={dur-1366:+d}f) stars={sj.stars} dlgs={dlgs}", flush=True)
                if hit and (best is None or dur < best[0]):
                    best = (dur, list(out), f"stomp({h_start}..{h_end},pd={pd_after})")

    if best:
        dur, full, desc = best
        out_p = f"{OUT_DIR}/v080_thi_s6_wiggler_opt.m64"
        sv87.save_jp_m64(out_p, hdr, full)
        v = sv80.verify_v080_frame0(out_p, seed_m64)
        rp, rgp = sv80s.test_coverage(gen_jp, full, a2_idx, n_trials=20)
        print(f"\n>>> SUB-ZERO CHAMPION V080 ({desc}): VERIFY={v}", flush=True)
        print(f">>> COVERAGE (20 trials): rng={rp}/20 rng+gt={rgp}/20", flush=True)
    else:
        print("No full Hit #3 Lockstep yet — checking why stomp_hit didn't finish!", flush=True)


if __name__ == "__main__":
    main()
