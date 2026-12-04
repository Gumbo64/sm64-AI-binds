#!/usr/bin/env python3
"""CRUSH V080 THI:S6 WIGGLER TO -40f..-90f SUB-ZERO!!
At u=920..930 (j=895..905, ALREADY -25f!), Mario is ON THE HIGH RIM (y=2068) 88u ABOVE Wiggler (y=1980),
only 350u away while Wiggler charges straight at him!
One hop/dive lands Hit #3 at j~915 (-70f before US u=1006!) -> instant JP DIALOG_152 -> Star Grab -> L6A2!"""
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


def rim_pounce_and_star(g, sj, out, jump_delay=0, hold_a=7, away_r=220.0, use_gp=False):
    prev_btn = 0
    hit3_done = False
    dlg_seen = False
    hit3_t = None
    dlg_t = None
    star_t = None
    for t in range(600):
        if sj.level == 6 and sj.area == 2:
            return True, out, (hit3_t, dlg_t, star_t)
        if sj.dialog != -1 or sj.action in (0x20001306, 0x20001307, 0x00001302, 0x00001303, 0x00001304, 0x00001305):
            if not dlg_seen:
                dlg_t = t
            dlg_seen = True
            p = jp_core.dialog_mash_pad(sj, prev_btn)
            prev_btn = p.button
            g.step_game(p); out.append(p); continue

        wx, wy, wz, oact, ohp = get_wiggler(sj)
        _, star = sv80.find_wiggler_and_star(sj)

        if star is not None:
            if star_t is None:
                star_t = t
            _, sx, sy, sz = star
            d_xz = math.hypot(sj.pos[0] - sx, sj.pos[2] - sz)
            if sj.action & 0x00000800:
                p = sv80.steer(sj, sx, sz, btn=0, mag=80.0)
            else:
                btn = 0x8000 if (d_xz < 270.0 and sj.pos[1] + 40.0 < sy) else 0
                p = sv80.steer(sj, sx, sz, btn=btn, mag=80.0)
        elif not hit3_done:
            if oact in (3, 4):
                hit3_done = True
                hit3_t = t
                dx, dz = sj.pos[0] - wx, sj.pos[2] - wz
                n = max(1.0, math.hypot(dx, dz))
                p = sv80.steer(sj, wx + dx / n * (away_r + 80.0), wz + dz / n * (away_r + 80.0), btn=0, mag=80.0)
            else:
                d_xz = math.hypot(sj.pos[0] - wx, sj.pos[2] - wz)
                if sj.action & 0x00000800:
                    if use_gp and d_xz < 95.0 and sj.pos[1] > wy + 55.0:
                        p = GamePad(0x2000, 0, 0)
                    else:
                        btn = 0x8000 if (t < jump_delay + hold_a) else 0
                        p = sv80.steer(sj, wx, wz, btn=btn, mag=80.0)
                else:
                    btn = 0x8000 if (t >= jump_delay and d_xz < 450.0 and ((t - jump_delay) % (hold_a + 5) < hold_a)) else 0
                    p = sv80.steer(sj, wx, wz, btn=btn, mag=80.0)
        elif not dlg_seen:
            d_xz = math.hypot(sj.pos[0] - wx, sj.pos[2] - wz)
            if d_xz < away_r:
                dx, dz = sj.pos[0] - wx, sj.pos[2] - wz
                n = max(1.0, math.hypot(dx, dz))
                p = sv80.steer(sj, wx + dx / n * (away_r + 80.0), wz + dz / n * (away_r + 80.0), btn=0, mag=80.0)
            else:
                p = GamePad(0, 0, 0)
        else:
            p = sv80.steer(sj, wx, wz, btn=0, mag=80.0)

        prev_btn = p.button
        g.step_game(p); out.append(p)
    return False, out, (hit3_t, dlg_t, star_t)


def main():
    gen_us = jp_core.SM64GameGenerator.from_file(US_ROM)
    gen_jp = jp_core.SM64GameGenerator.from_file(JP_ROM)
    _, us_pads = jp_core.load_m64(US_M64)
    seed_m64 = f"{CHAIN}/v078.m64"
    hdr, p78 = jp_core.load_m64(seed_m64)

    gu = gen_us.create_game()
    for i in range(99260):
        gu.step_game(us_pads[i])
    snap_us0 = jp_core.dump_mutable(gen_us, gu)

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

    best = None
    for cut_u in (885, 905, 915, 920, 925, 930, 935):
        jp_core.restore_mutable(gen_jp, g, snap_a2)
        jp_core.restore_mutable(gen_us, gu, snap_us0)
        out_cut = list(out0)
        ls = jp_core.LockstepSession(gu, 99260, g, us_pads, jp_pads_out=out_cut, jp_gen=gen_jp, pd_gain=(1.5, 0.5, 12.0))
        while ls.u_idx < 99260 + cut_u:
            ls.step_once()
        snap_cut = jp_core.dump_mutable(gen_jp, g)
        for jump_delay in (0, 3, 6, 10):
            for hold_a in (6, 9):
                for use_gp in (False, True):
                    jp_core.restore_mutable(gen_jp, g, snap_cut)
                    ok, full, meta = rim_pounce_and_star(g, sj, list(out_cut), jump_delay=jump_delay, hold_a=hold_a, away_r=240.0, use_gp=use_gp)
                    if ok and sj.stars == 80:
                        dur = len(full) - a2_idx
                        if best is None or dur < best[0]:
                            best = (dur, full, (cut_u, jump_delay, hold_a, use_gp, meta))
                            print(f"*** NEW BEST V080! dur={dur}f (DELTA={dur-1366:+d}f!!) cut={cut_u} jd={jump_delay} ha={hold_a} gp={use_gp} meta={meta} ***", flush=True)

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
