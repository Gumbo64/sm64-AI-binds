#!/usr/bin/env python3
"""SOLVE V075 THI:S2 (us_dur=521f, u=92660..93180) TO ~+12f..+20f AND 10/10 RNG+GT-FREE!!
task-1631 reached peninsula (-4449.5,-3016.8,6325.7) only 37.3u from US rel=158 and fell only 80u
short of (-2841.4,5452.6) ONLY because fv was 31.5 instead of US's 47.0!
Crossing Gap #1 with a DIVE / LONG-JUMP (or doing a 1-dive boost on the peninsula) gives fv=47..52
at (-4114.3,-3118.2,6188.3) -> verbatim LockstepSession(u=92825..93180) Long Jump + Slope BLJ -> THI:S2 -> L6A2!"""
from __future__ import annotations

import math
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3")
import jp_core
import solve_v087_wdw_s3 as sv87
import solve_v075_thi_s2 as sv75
import solve_v075_ocean_blj as sv75o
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
    seed_m64 = f"{CHAIN}/v074.m64"
    hdr, sp = jp_core.load_m64(seed_m64)

    gj = gen_jp.create_game()
    sj = jp_core.FastState(gj, jp_core.JP)
    for p in sp:
        gj.step_game(p)

    gu = gen_us.create_game()
    for i in range(92660):
        gu.step_game(us_pads[i])

    out98 = list(sp)
    ls0 = jp_core.LockstepSession(gu, 92660, gj, us_pads, jp_pads_out=out98, jp_gen=gen_jp)
    while ls0.u_idx < 92660 + 98:
        ls0.step_once()
    snap_j98 = jp_core.dump_mutable(gen_jp, gj)

    # Pre-snapshot US states across rel=130..167!
    us_snaps = {}
    gu_s = gen_us.create_game()
    su_s = jp_core.FastState(gu_s, jp_core.US)
    for i in range(92660 + 168):
        gu_s.step_game(us_pads[i])
        r = i - 92660 + 1
        if 130 <= r <= 167:
            us_snaps[r] = (su_s.pos, su_s.fvel, jp_core.dump_mutable(gen_us, gu_s))

    # TEST 1: Right after clearing Goomba slot 63 (rel=122, (-6471,-2969,7114), fv=32.0),
    # do a FAST dive-rollout straight along US ridge -> hand straight off to LockstepSession(u=92660+130..166)!
    best = None
    for s_rel in (102, 103):
        jp_core.restore_mutable(gen_jp, gj, snap_j98)
        out122 = list(out98)
        for step_i in range(24):
            rel = 98 + step_i
            up = us_pads[92660 + rel]
            p = GamePad(0x8000, up.stick_x, up.stick_y) if (s_rel <= rel < s_rel + 10) else sv75o.steer(sj, -5787.0, 6768.0, btn=0, mag=80.0)
            gj.step_game(p); out122.append(p)
        snap122 = jp_core.dump_mutable(gen_jp, gj)

        # Run dive-rollout along US exact waypoints (-5787, 6768) -> (-5071, 6492) -> (-4114, 6188)
        # and at EVERY ground/rollout frame where we're within 180u of a US frame with matching speed, test Lockstep!
        for dive_delay in (0, 2, 4, 6, 8):
            jp_core.restore_mutable(gen_jp, gj, snap122)
            out = list(out122)
            for t in range(60):
                tx, tz = (-5071.4, 6491.6) if sj.pos[0] < -5150.0 else (-4114.3, 6188.3)
                btn = 0
                if sj.action == 0x00880456:
                    btn = 0x8000
                elif t >= dive_delay and not (sj.action & 0x00000800) and sj.fvel > 25.0:
                    btn = 0x4000
                p = sv75o.steer(sj, tx, tz, btn=btn, mag=80.0)
                gj.step_game(p); out.append(p)

                # Check if close to any US snapshot in rel=130..166 with high fv!
                if sj.fvel >= 42.0 and sj.pos[0] > -5900.0 and sj.pos[0] < -4050.0:
                    best_u = min(us_snaps.keys(), key=lambda r: math.hypot(sj.pos[0] - us_snaps[r][0][0], sj.pos[2] - us_snaps[r][0][2]))
                    upos, ufv, usnap = us_snaps[best_u]
                    d0 = math.hypot(sj.pos[0] - upos[0], sj.pos[2] - upos[2])
                    if d0 < 120.0 and abs(sj.pos[1] - upos[1]) < 60.0:
                        snap_now = jp_core.dump_mutable(gen_jp, gj)
                        for pd in ((2.0, 0.6, 18.0), (3.5, 1.0, 28.0), None):
                            jp_core.restore_mutable(gen_jp, gj, snap_now)
                            jp_core.restore_mutable(gen_us, gu_s, usnap)
                            cand = list(out)
                            ls = jp_core.LockstepSession(gu_s, 92660 + best_u, gj, us_pads, jp_pads_out=cand, jp_gen=gen_jp, pd_gain=pd)
                            while ls.u_idx <= 93180 and (len(cand) - len(sp)) < 580:
                                ls.step_once()
                                if sj.level == 6 and sj.area == 2:
                                    break
                            if sj.level == 6 and sj.area == 2 and sj.stars == 78:
                                dur = len(cand) - len(sp)
                                print(f"*** V075 SOLVED!! s={s_rel} dd={dive_delay} t={t} u_rel={best_u} d0={d0:.1f}u fv={sj.fvel:.1f} pd={pd}: dur={dur}f (DELTA={dur-521:+d}f!!) rng=0x{sj.rng:04x} ***", flush=True)
                                if best is None or dur < best[0]:
                                    best = (dur, list(cand), f"s={s_rel},dd={dive_delay},t={t},u={best_u},pd={pd}")
                                    out_p = f"{OUT_DIR}/v075_thi_s2_opt.m64"
                                    sv87.save_jp_m64(out_p, hdr, cand)
                                    v = sv75.verify_v075_frame0(out_p, seed_m64)
                                    cov = sv75.eval_coverage(gen_jp, cand, v["first_a1"])
                                    print(f"  >>> VERIFIED V075: {v} cov={cov}", flush=True)
                                    if cov == ("10/10", "10/10") and dur <= 535:
                                        return
                        jp_core.restore_mutable(gen_jp, gj, snap_now)

    if best:
        dur, cand, desc = best
        out_p = f"{OUT_DIR}/v075_thi_s2_opt.m64"
        sv87.save_jp_m64(out_p, hdr, cand)
        v = sv75.verify_v075_frame0(out_p, seed_m64)
        cov = sv75.eval_coverage(gen_jp, cand, v["first_a1"])
        print(f"\n>>> CHAMPION V075 ({desc}): VERIFY={v} cov={cov}", flush=True)
    else:
        print("No hit yet in dive-sync — checking max x & fv reached!", flush=True)


if __name__ == "__main__":
    main()
