#!/usr/bin/env python3
"""Push V080 THI:S6 Wiggler from -1f -> -30f..-55f SUB-ZERO!
1. On Hit #3 stomp (oAction in (3,4)), trigger Z Ground Pound as soon as d_xz >= gp_r (90..145u)
   -> slams Mario onto the floor 25f faster to fire DIALOG_152 immediately!
2. During Wiggler shrink after DIALOG_152, sprint to exact (5.0, 21.3) and jump right as
   cutscene unfreezes (or stand at exact US grab spot (-35, 53)) for 0x1302 Frame-1 Star Grab!
3. Also sweep cut_u=875..935 and Hit #3 jump/dive angles to stomp Hit #3 15-30f earlier!"""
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


def ultra_finish(g, sj, out, jump_delay=0, hold_a=6, gp_r=110.0, use_gp_hit=True, star_x=5.0, star_z=21.3, jump_star_at=0):
    prev_btn = 0
    hit3_done = False
    dlg_seen = False
    hit3_t = None
    dlg_t = None
    star_t = None
    unfreeze_t = 0
    for t in range(560):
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
                p = sv80.steer(sj, sx, sz, btn=0, mag=80.0 if d_xz > 15.0 else 0.0)
            else:
                if d_xz < 130.0:
                    # Backflip straight up into y=2048 star on Frame 1 of unfreeze! (Z -> Z+A)
                    if sj.action in (0x0C008220, 0x0C000221, 0x0C008222, 0x0C000223):  # crouching
                        p = GamePad(0xA000, 0, 0)
                    else:
                        p = sv80.steer(sj, sx, sz, btn=0x2000 if d_xz < 65.0 else 0x8000, mag=80.0 if d_xz > 25.0 else 0.0)
                else:
                    p = sv80.steer(sj, sx, sz, btn=0, mag=80.0)
        elif not hit3_done:
            if oact in (3, 4):
                hit3_done = True
                hit3_t = t
                dx, dz = sj.pos[0] - wx, sj.pos[2] - wz
                n = max(1.0, math.hypot(dx, dz))
                p = sv80.steer(sj, wx + dx / n * (gp_r + 120.0), wz + dz / n * (gp_r + 120.0), btn=0, mag=80.0)
            else:
                d_xz = math.hypot(sj.pos[0] - wx, sj.pos[2] - wz)
                if sj.action & 0x00000800:
                    if use_gp_hit and d_xz < 110.0 and sj.pos[1] > wy + 45.0:
                        p = GamePad(0x2000, 0, 0)
                    else:
                        btn = 0x8000 if (t < jump_delay + hold_a) else 0
                        p = sv80.steer(sj, wx, wz, btn=btn, mag=80.0)
                else:
                    btn = 0x8000 if (t >= jump_delay and d_xz < 450.0 and ((t - jump_delay) % (hold_a + 4) < hold_a)) else 0
                    p = sv80.steer(sj, wx, wz, btn=btn, mag=80.0)
        elif not dlg_seen:
            # Slam onto floor as soon as clear of Wiggler's head hitbox!
            d_xz = math.hypot(sj.pos[0] - wx, sj.pos[2] - wz)
            if d_xz < gp_r:
                dx, dz = sj.pos[0] - wx, sj.pos[2] - wz
                n = max(1.0, math.hypot(dx, dz))
                p = sv80.steer(sj, wx + dx / n * (gp_r + 120.0), wz + dz / n * (gp_r + 120.0), btn=0, mag=80.0)
            elif (sj.action & 0x00000800) and sj.pos[1] > 1880.0:
                p = GamePad(0x2000, 0, 0)
            else:
                p = GamePad(0, 0, 0)
        else:
            # Post-DIALOG_152: sprint straight to exact Star spawn (star_x, star_z) and STOP cleanly!
            d_st = math.hypot(sj.pos[0] - star_x, sj.pos[2] - star_z)
            if d_st > 12.0:
                btn = 0x4000 if (d_st > 260.0 and sj.fvel > 28.0 and not (sj.action & 0x00000800)) else 0
                p = sv80.steer(sj, star_x, star_z, btn=btn, mag=80.0 if d_st > 40.0 else 30.0)
            else:
                p = GamePad(0, 0, 0)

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
    # Sweep cut_u across 880..935 + tight gp_r (90..150) + early jump_delay!
    for cut_u in (880, 890, 896, 900, 904, 910, 918, 926):
        jp_core.restore_mutable(gen_jp, g, snap_a2)
        jp_core.restore_mutable(gen_us, gu, snap_us0)
        out_cut = list(out0)
        ls = jp_core.LockstepSession(gu, 99260, g, us_pads, jp_pads_out=out_cut, jp_gen=gen_jp, pd_gain=(1.5, 0.5, 12.0))
        while ls.u_idx < 99260 + cut_u:
            ls.step_once()
        snap_cut = jp_core.dump_mutable(gen_jp, g)
        for jd in (0, 2, 5, 9):
            for gp_r in (95.0, 120.0, 145.0, 170.0):
                jp_core.restore_mutable(gen_jp, g, snap_cut)
                ok, full, meta = ultra_finish(g, sj, list(out_cut), jump_delay=jd, hold_a=6, gp_r=gp_r, use_gp_hit=True)
                if ok and sj.stars == 80:
                    dur = len(full) - a2_idx
                    if best is None or dur < best[0]:
                        best = (dur, full, (cut_u, jd, gp_r, meta))
                        print(f"*** NEW BEST V080! dur={dur}f (DELTA={dur-1366:+d}f!!) cut={cut_u} jd={jd} gpr={gp_r} meta={meta} ***", flush=True)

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
