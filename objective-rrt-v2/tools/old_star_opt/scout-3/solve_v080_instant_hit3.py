#!/usr/bin/env python3
"""BREAK V080 THI:S6 WIGGLER WIDE OPEN (-40f..-110f SUB-ZERO!!):
At u_rel=885 (j=860, ALREADY -25f from JP DIALOG_150 -18f + DIALOG_151 -9f!),
Wiggler enters oAction=1 RIGHT NEXT TO MARIO!
Instead of US 7310M's 121-frame arena lap before Hit #3 (u=1006),
Mario immediately jumps straight onto Wiggler's head at j~875..895 -> instant DIALOG_152 -> Star Grab -> L6A2!"""
from __future__ import annotations

import ctypes
import math
import struct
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


def get_wiggler(sj):
    a = sj.base + jp_core.JP["gObjectPool"] + 6 * 0x260
    x, y, z = struct.unpack_from("<fff", ctypes.string_at(a + 0xA0, 12))
    oact = ctypes.c_int32.from_address(a + 0x14C).value
    ohp = ctypes.c_int32.from_address(a + 0x188).value
    return x, y, z, oact, ohp


def fast_hit3_and_star(g, sj, out, jump_delay=0, hold_a=7, jump_dist=360.0, away_r=170.0, gp_land=False):
    prev_btn = 0
    hit3_done = False
    dlg_seen = False
    hit3_f = None
    dlg_f = None
    star_f = None
    for t in range(420):
        if sj.level == 6 and sj.area == 2:
            return True, out, (hit3_f, dlg_f, star_f)
        if sj.dialog != -1 or sj.action in (0x20001306, 0x20001307, 0x00001302, 0x00001303, 0x00001304, 0x00001305):
            if not dlg_seen:
                dlg_f = t
            dlg_seen = True
            p = jp_core.dialog_mash_pad(sj, prev_btn)
            prev_btn = p.button
            g.step_game(p); out.append(p); continue

        wx, wy, wz, oact, ohp = get_wiggler(sj)
        _, star = sv80.find_wiggler_and_star(sj)

        if star is not None:
            if star_f is None:
                star_f = t
            _, sx, sy, sz = star
            d_xz = math.hypot(sj.pos[0] - sx, sj.pos[2] - sz)
            if sj.action & 0x00000800:
                p = sv80.steer(sj, sx, sz, btn=0, mag=80.0)
            else:
                btn = 0x8000 if (d_xz < 260.0 and sj.pos[1] + 40.0 < sy) else 0
                p = sv80.steer(sj, sx, sz, btn=btn, mag=80.0)
        elif not hit3_done:
            if oact in (3, 4):
                hit3_done = True
                hit3_f = t
                # Immediately steer off Wiggler head to land!
                dx, dz = sj.pos[0] - wx, sj.pos[2] - wz
                n = max(1.0, math.hypot(dx, dz))
                p = sv80.steer(sj, wx + dx / n * (away_r + 80.0), wz + dz / n * (away_r + 80.0), btn=0, mag=80.0)
            else:
                d_xz = math.hypot(sj.pos[0] - wx, sj.pos[2] - wz)
                if sj.action & 0x00000800:
                    # Keep holding A while ascending if needed, or dive/steer right onto head!
                    btn = 0x8000 if (t < jump_delay + hold_a) else 0
                    p = sv80.steer(sj, wx, wz, btn=btn, mag=80.0)
                else:
                    btn = 0x8000 if (t >= jump_delay and d_xz < jump_dist and ((t - jump_delay) % (hold_a + 4) < hold_a)) else 0
                    p = sv80.steer(sj, wx, wz, btn=btn, mag=80.0)
        elif not dlg_seen:
            # Hit #3 landed! Drop to floor immediately away from Wiggler's head so DIALOG_152 triggers!
            d_xz = math.hypot(sj.pos[0] - wx, sj.pos[2] - wz)
            if d_xz < away_r:
                dx, dz = sj.pos[0] - wx, sj.pos[2] - wz
                n = max(1.0, math.hypot(dx, dz))
                p = sv80.steer(sj, wx + dx / n * (away_r + 80.0), wz + dz / n * (away_r + 80.0), btn=0, mag=80.0)
            elif gp_land and (sj.action & 0x00000800) and sj.pos[1] > 1920.0:
                p = GamePad(0x2000, 0, 0)
            else:
                p = GamePad(0, 0, 0)
        else:
            # Post-DIALOG_152, waiting for star to drop: walk toward (wx, wz)
            p = sv80.steer(sj, wx, wz, btn=0, mag=80.0)

        prev_btn = p.button
        g.step_game(p); out.append(p)
    return False, out, (hit3_f, dlg_f, star_f)


def main():
    gen_us = jp_core.SM64GameGenerator.from_file(US_ROM)
    gen_jp = jp_core.SM64GameGenerator.from_file(JP_ROM)
    _, us_pads = jp_core.load_m64(US_M64)
    seed_m64 = f"{CHAIN}/v078.m64"
    hdr, p78 = jp_core.load_m64(seed_m64)

    gu = gen_us.create_game()
    for i in range(99260):
        gu.step_game(us_pads[i])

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

    ls0 = jp_core.LockstepSession(gu, 99260, g, us_pads, jp_pads_out=out0, jp_gen=gen_jp, pd_gain=(1.5, 0.5, 12.0))
    while ls0.u_idx < 99260 + 885:
        ls0.step_once()
    snap_j = jp_core.dump_mutable(gen_jp, g)
    wx, wy, wz, oact, ohp = get_wiggler(sj)
    print(f"@u=885: j={len(out0)-a2_idx} (d={len(out0)-a2_idx-885:+d}f) M=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) W=({wx:.0f},{wy:.0f},{wz:.0f},act={oact})", flush=True)

    best = None
    for jump_delay in (0, 2, 4, 6, 8, 12, 16, 20):
        for hold_a in (5, 7, 10):
            for away_r in (150.0, 190.0, 230.0):
                for gp_land in (False, True):
                    jp_core.restore_mutable(gen_jp, g, snap_j)
                    ok, full, meta = fast_hit3_and_star(g, sj, list(out0), jump_delay=jump_delay, hold_a=hold_a, away_r=away_r, gp_land=gp_land)
                    if ok and sj.stars == 80:
                        dur = len(full) - a2_idx
                        if best is None or dur < best[0]:
                            best = (dur, full, (jump_delay, hold_a, away_r, gp_land, meta))
                            print(f"  NEW BEST! dur={dur}f (DELTA={dur-1366:+d}f!!) jd={jump_delay} ha={hold_a} ar={away_r} gp={gp_land} meta={meta}", flush=True)

    if best:
        dur, full, cfg = best
        out_p = f"{OUT_DIR}/v080_thi_s6_wiggler_opt.m64"
        sv87.save_jp_m64(out_p, hdr, full)
        v = sv80.verify_v080_frame0(out_p, seed_m64)
        rp, rgp = sv80s.test_coverage(gen_jp, full, a2_idx, n_trials=20)
        print(f"\n>>> SUB-ZERO CHAMPION V080 ({cfg}): VERIFY={v}", flush=True)
        print(f">>> COVERAGE (20 trials): rng={rp}/20 rng+gt={rgp}/20", flush=True)


if __name__ == "__main__":
    main()
