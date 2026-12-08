#!/usr/bin/env python3
"""SOLVE V075 THI:S2 (us_dur=521f, u=92660..93180) BY HANDING OFF TO LockstepSession ON THE PENINSULA (rel=160..166)!!
1. rel=80..122: double_jump s=102 flies CLEANLY OVER Huge Goomba slot 63 (10/10 RNG+GT-free!).
2. rel=122..171: fast dive-rollout + gap jump lands on peninsula at (-4449.5,-3016.8,6325.7) — right next to US rel=160 (-4333.3,-3051.9,6284.8)!
3. Walk 0..14f toward (-4114.3, 6188.3) and hand straight off to LockstepSession(u=92820..93180)
   -> US's exact Water Bay #2 Long Jump + exact (-2841.4,-3157.8,5452.6) ACT_IDLE + exact fv=-1357 Slope BLJ -> THI:S2 -> L6A2!"""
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

    # Seg1+Seg2+Seg3 -> peninsula at rel=171 (-4449.5, -3016.8, 6325.7)
    out_p2 = list(out98)
    for step_i in range(24):
        rel = 98 + step_i
        up = us_pads[92660 + rel]
        p = GamePad(0x8000, up.stick_x, up.stick_y) if (102 <= rel < 112) else sv75o.steer(sj, -5787.0, 6768.0, btn=0, mag=80.0)
        gj.step_game(p); out_p2.append(p)
    phase = 0
    for t in range(100):
        btn = 0
        if phase == 0:
            tx, tz = -5250.0, 6500.0
            if sj.pos[0] >= -5370.0: phase = 1
            elif sj.action == 0x00880456: btn = 0x8000
            elif not (sj.action & 0x00000800) and sj.fvel > 26.0 and sj.pos[0] < -5700.0: btn = 0x4000
        else:
            tx, tz = -4114.0, 6188.0
            if sj.pos[0] > -4450.0 and not (sj.action & 0x00000800): break
            elif sj.pos[0] < -4700.0: btn = 0x8000
        p = sv75o.steer(sj, tx, tz, btn=btn, mag=80.0)
        gj.step_game(p); out_p2.append(p)
    snap_p2 = jp_core.dump_mutable(gen_jp, gj)

    # Pre-snapshot US states across rel=158..167!
    us_snaps = {}
    gu_s = gen_us.create_game()
    su_s = jp_core.FastState(gu_s, jp_core.US)
    for i in range(92660 + 168):
        gu_s.step_game(us_pads[i])
        r = i - 92660 + 1
        if 158 <= r <= 167:
            us_snaps[r] = (su_s.pos, jp_core.dump_mutable(gen_us, gu_s))

    best = None
    for walk_f in range(0, 14):
        jp_core.restore_mutable(gen_jp, gj, snap_p2)
        out_w = list(out_p2)
        for _ in range(walk_f):
            p = sv75o.steer(sj, -4114.3, 6188.3, btn=0, mag=80.0)
            gj.step_game(p); out_w.append(p)
        snap_w = jp_core.dump_mutable(gen_jp, gj)
        # Find closest US rel in 158..167!
        for u_rel in range(158, 167):
            upos, usnap = us_snaps[u_rel]
            d0 = math.hypot(sj.pos[0] - upos[0], sj.pos[2] - upos[2])
            if d0 > 180.0:
                continue
            for pd in (None, (1.5, 0.5, 14.0), (2.5, 0.8, 22.0), (4.0, 1.2, 32.0)):
                jp_core.restore_mutable(gen_jp, gj, snap_w)
                jp_core.restore_mutable(gen_us, gu_s, usnap)
                cand = list(out_w)
                ls = jp_core.LockstepSession(gu_s, 92660 + u_rel, gj, us_pads, jp_pads_out=cand, jp_gen=gen_jp, pd_gain=pd)
                while ls.u_idx <= 93180 and (len(cand) - len(sp)) < 600:
                    ls.step_once()
                    if sj.level == 6 and sj.area == 2:
                        break
                if sj.level == 6 and sj.area == 2 and sj.stars == 78:
                    dur = len(cand) - len(sp)
                    print(f"*** V075 PENINSULA LOCKSTEP HIT!! walk={walk_f} u_rel={u_rel} d0={d0:.1f}u pd={pd}: dur={dur}f (DELTA={dur-521:+d}f!!) rng=0x{sj.rng:04x} ***", flush=True)
                    if best is None or dur < best[0]:
                        best = (dur, list(cand), f"walk={walk_f},u_rel={u_rel},pd={pd}")
                        out_p = f"{OUT_DIR}/v075_thi_s2_opt.m64"
                        sv87.save_jp_m64(out_p, hdr, cand)
                        v = sv75.verify_v075_frame0(out_p, seed_m64)
                        cov = sv75.eval_coverage(gen_jp, cand, v["first_a1"])
                        print(f"  >>> VERIFIED V075: {v} cov={cov}", flush=True)
                        if cov == ("10/10", "10/10") and dur <= 545:
                            return
                elif pd == (2.5, 0.8, 22.0) and d0 < 80.0:
                    print(f"  [near walk={walk_f} u_rel={u_rel} d0={d0:.1f}u] end L{sj.level}A{sj.area} stars={sj.stars} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) fv={sj.fvel:.0f}", flush=True)


if __name__ == "__main__":
    main()
