#!/usr/bin/env python3
"""Push V080 THI:S6 Wiggler from -5f -> -25f..-45f SUB-ZERO!
Fixes the dlg_seen bug (distinguishing DIALOG_168 from DIALOG_152!) and optimizes
the exact post-unfreeze Star Grab (testing standing at (5,21), single jump, and backflip offsets)."""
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


def finish_v4(g, sj, out, jump_delay=0, hold_a=6, gp_r=115.0, grab_mode="hop", wait_off=(5.0, 21.3)):
    prev_btn = 0
    hit3_done = False
    dlg152_seen = False
    hit3_t = None
    dlg152_t = None
    star_t = None
    grab_t = None
    for t in range(540):
        if sj.level == 6 and sj.area == 2:
            return True, out, (hit3_t, dlg152_t, star_t, grab_t)
        if grab_t is None and sj.stars == 80:
            grab_t = t
        if sj.dialog != -1 or sj.action in (0x20001306, 0x20001307, 0x00001302, 0x00001303, 0x00001304, 0x00001305):
            if hit3_done and not dlg152_seen:
                dlg152_seen = True
                dlg152_t = t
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
                p = sv80.steer(sj, sx, sz, btn=0, mag=80.0 if d_xz > 12.0 else 0.0)
            else:
                if d_xz < 130.0:
                    if grab_mode == "hop":
                        # Simple A jump straight up (hold A for 7f, release 2f)
                        btn = 0x8000 if ((t - star_t) % 9 < 7) else 0
                        p = sv80.steer(sj, sx, sz, btn=btn, mag=60.0 if d_xz > 15.0 else 0.0)
                    elif grab_mode == "backflip":
                        if sj.action in (0x0C008220, 0x0C000221, 0x0C008222, 0x0C000223):
                            p = GamePad(0xA000, 0, 0)
                        else:
                            p = sv80.steer(sj, sx, sz, btn=0x2000, mag=0.0)
                    else:  # jump_dive
                        btn = 0x8000 if ((t - star_t) % 8 < 5) else 0
                        p = sv80.steer(sj, sx, sz, btn=btn, mag=80.0)
                else:
                    p = sv80.steer(sj, sx, sz, btn=0, mag=80.0)
        elif not hit3_done:
            if oact == 1:
                pass
            if oact in (3, 4) and t > 15:
                hit3_done = True
                hit3_t = t
                dx, dz = sj.pos[0] - wx, sj.pos[2] - wz
                n = max(1.0, math.hypot(dx, dz))
                p = sv80.steer(sj, wx + dx / n * (gp_r + 120.0), wz + dz / n * (gp_r + 120.0), btn=0, mag=80.0)
            else:
                d_xz = math.hypot(sj.pos[0] - wx, sj.pos[2] - wz)
                if sj.action & 0x00000800:
                    if d_xz < 110.0 and sj.pos[1] > wy + 45.0:
                        p = GamePad(0x2000, 0, 0)
                    else:
                        btn = 0x8000 if (t < jump_delay + hold_a) else 0
                        p = sv80.steer(sj, wx, wz, btn=btn, mag=80.0)
                else:
                    btn = 0x8000 if (t >= jump_delay and d_xz < 450.0 and ((t - jump_delay) % (hold_a + 4) < hold_a)) else 0
                    p = sv80.steer(sj, wx, wz, btn=btn, mag=80.0)
        elif not dlg152_seen:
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
            # Post-DIALOG_152: sprint straight to exact wait_off!
            d_st = math.hypot(sj.pos[0] - wait_off[0], sj.pos[2] - wait_off[1])
            if d_st > 14.0:
                btn = 0x4000 if (d_st > 260.0 and sj.fvel > 28.0 and not (sj.action & 0x00000800)) else 0
                p = sv80.steer(sj, wait_off[0], wait_off[1], btn=btn, mag=80.0 if d_st > 40.0 else 30.0)
            else:
                p = GamePad(0, 0, 0)

        prev_btn = p.button
        g.step_game(p); out.append(p)
    return False, out, (hit3_t, dlg152_t, star_t, grab_t)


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
    for cut_u in (875, 880, 885, 892, 900, 908):
        jp_core.restore_mutable(gen_jp, g, snap_a2)
        jp_core.restore_mutable(gen_us, gu, snap_us0)
        out_cut = list(out0)
        ls = jp_core.LockstepSession(gu, 99260, g, us_pads, jp_pads_out=out_cut, jp_gen=gen_jp, pd_gain=(1.5, 0.5, 12.0))
        while ls.u_idx < 99260 + cut_u:
            ls.step_once()
        snap_cut = jp_core.dump_mutable(gen_jp, g)
        for jd in (0, 2, 4):
            for gp_r in (95.0, 125.0, 155.0):
                for grab_mode in ("hop", "backflip"):
                    jp_core.restore_mutable(gen_jp, g, snap_cut)
                    ok, full, meta = finish_v4(g, sj, list(out_cut), jump_delay=jd, hold_a=6, gp_r=gp_r, grab_mode=grab_mode)
                    if ok and sj.stars == 80:
                        dur = len(full) - a2_idx
                        if best is None or dur < best[0]:
                            best = (dur, full, (cut_u, jd, gp_r, grab_mode, meta))
                            print(f"*** NEW BEST V080! dur={dur}f (DELTA={dur-1366:+d}f!!) cut={cut_u} jd={jd} gpr={gp_r} mode={grab_mode} meta={meta} ***", flush=True)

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
