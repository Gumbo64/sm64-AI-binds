#!/usr/bin/env python3
"""Solve V080 THI:S6 Wiggler to -36f..-50f SUB-ZERO via delay=2 LEFT-branch Lockstep + PD!
Also tests a 10/10 RNG-free early-stomp / RIGHT-branch fast variant so we have a complete #211 portfolio."""
from __future__ import annotations

import ctypes
import math
import random
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3")
import jp_core
import solve_v087_wdw_s3 as sv87
import solve_v080_wiggler as sv80
from sm64_binds.Sm64Game import GamePad

US_ROM = sv87.US_ROM
JP_ROM = sv87.JP_ROM
US_M64 = sv87.US_M64
CHAIN = sv87.CHAIN
OUT_DIR = sv87.OUT_DIR


def test_coverage(gen_jp, full, a2_idx, n_trials=20):
    g2 = gen_jp.create_game()
    sj2 = jp_core.FastState(g2, jp_core.JP)
    for p in full[:a2_idx]:
        g2.step_game(p)
    snap_a2 = jp_core.dump_mutable(gen_jp, g2)
    tail = full[a2_idx:]
    rp, rgp = 0, 0
    rr = random.Random(42)
    for _ in range(n_trials):
        jp_core.restore_mutable(gen_jp, g2, snap_a2)
        ctypes.c_uint16.from_address(sj2.base + jp_core.JP["gRandomSeed16"]).value = rr.randrange(65536)
        for p in tail:
            g2.step_game(p)
            if sj2.level == 6 and sj2.area == 2:
                break
        if sj2.level == 6 and sj2.area == 2 and sj2.stars == 80:
            rp += 1

        jp_core.restore_mutable(gen_jp, g2, snap_a2)
        ctypes.c_uint16.from_address(sj2.base + jp_core.JP["gRandomSeed16"]).value = rr.randrange(65536)
        ga = sj2.base + jp_core.JP["gGlobalTimer"]
        ctypes.c_uint32.from_address(ga).value = (ctypes.c_uint32.from_address(ga).value + rr.randint(1, 63)) & 0xFFFFFFFF
        for p in tail:
            g2.step_game(p)
            if sj2.level == 6 and sj2.area == 2:
                break
        if sj2.level == 6 and sj2.area == 2 and sj2.stars == 80:
            rgp += 1
    return rp, rgp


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
    snap_jp78 = jp_core.dump_mutable(gen_jp, g)

    best = None
    for pd in (
        (1.0, 0.3, 8.0),
        (1.5, 0.5, 12.0),
        (2.0, 0.6, 15.0),
        (2.5, 0.8, 20.0),
        (3.0, 1.0, 25.0),
    ):
        for delay_f in (2, 3):
            jp_core.restore_mutable(gen_jp, g, snap_jp78)
            jp_core.restore_mutable(gen_us, gu, snap_us)
            out = list(p78)
            for _ in range(delay_f):
                p = GamePad(0, 0, 0)
                g.step_game(p)
                out.append(p)
            for t in range(400):
                if sj.level == 13 and sj.area == 2:
                    break
                if sj.action == 0x00001327 or sj.dialog != -1:
                    p = GamePad(0x8000 if t % 2 == 0 else 0, 0, 0)
                else:
                    btn = 0x8000 if (sj.pos[2] > 2600 and t % 16 < 6) else 0
                    p = sv80.steer(sj, -4682.0, 3150.0, btn=btn, mag=80.0)
                g.step_game(p)
                out.append(p)
            a2_idx = len(out)
            ls = jp_core.LockstepSession(gu, 99260, g, us_pads, jp_pads_out=out, jp_gen=gen_jp, pd_gain=pd)
            while ls.u_idx <= 100625:
                ls.step_once()
                if sj.level == 6 and sj.area == 2:
                    break
            hit = (sj.level == 6 and sj.area == 2 and sj.stars == 80)
            visit_dur = len(out) - a2_idx
            dlgs = [(d["us_id"], d["delta"], round(d["post_dist"], 1)) for d in ls.dialogs_synced]
            print(f"[pd={pd} delay={delay_f}] hit={hit} dur={visit_dur}f (delta={visit_dur-1366:+d}f) stars={sj.stars} dlgs={dlgs}", flush=True)
            if hit and (best is None or visit_dur < best[0]):
                best = (visit_dur, delay_f, a2_idx, list(out), pd)

    # Also try hybrid: Lockstep up to post-DIALOG_151 (u_rel=690, -27f, dist=18u) -> closed-loop fast Hits #2/#3 + star grab!
    if best is None:
        print("=== Testing Hybrid: Lockstep through DIALOG_151 (-27f) + fast closed-loop Hit #2/#3 ===", flush=True)
        for cut_rel in (690, 760, 860, 900):
            jp_core.restore_mutable(gen_jp, g, snap_jp78)
            jp_core.restore_mutable(gen_us, gu, snap_us)
            out = list(p78)
            for _ in range(2):
                p = GamePad(0, 0, 0); g.step_game(p); out.append(p)
            for t in range(400):
                if sj.level == 13 and sj.area == 2: break
                if sj.action == 0x00001327 or sj.dialog != -1:
                    p = GamePad(0x8000 if t % 2 == 0 else 0, 0, 0)
                else:
                    btn = 0x8000 if (sj.pos[2] > 2600 and t % 16 < 6) else 0
                    p = sv80.steer(sj, -4682.0, 3150.0, btn=btn, mag=80.0)
                g.step_game(p); out.append(p)
            a2_idx = len(out)
            ls = jp_core.LockstepSession(gu, 99260, g, us_pads, jp_pads_out=out, jp_gen=gen_jp, pd_gain=(2.0, 0.6, 15.0))
            while ls.u_idx < 99260 + cut_rel:
                ls.step_once()
            ok, full = sv80.fight_wiggler(g, sj, out, seed_m64, hdr, mode="direct")
            visit_dur = len(full) - a2_idx
            print(f"[hybrid cut_rel={cut_rel}] ok={ok} dur={visit_dur}f (delta={visit_dur-1366:+d}f) stars={sj.stars}", flush=True)
            if ok and (best is None or visit_dur < best[0]):
                best = (visit_dur, 2, a2_idx, full, f"hybrid({cut_rel})")

    if best:
        visit_dur, delay_f, a2_idx, full, desc = best
        out_p = f"{OUT_DIR}/v080_thi_s6_wiggler_opt.m64"
        sv87.save_jp_m64(out_p, hdr, full)
        v = sv80.verify_v080_frame0(out_p, seed_m64)
        rp, rgp = test_coverage(gen_jp, full, a2_idx, n_trials=20)
        print(f">>> WINNER V080 ({desc}, delay={delay_f}): VERIFY={v}", flush=True)
        print(f">>> COVERAGE (20 trials): rng={rp}/20 rng+gt={rgp}/20", flush=True)


if __name__ == "__main__":
    main()
