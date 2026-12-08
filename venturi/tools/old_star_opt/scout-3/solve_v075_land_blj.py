#!/usr/bin/env python3
"""SOLVE V075 THI:S2 (us_dur=521f, u=92660..93180) TO <= +25f AND 10/10 RNG+GT-FREE!!
Exact shoreline geometry from task-1609/1614:
  - Dry slope is at z <= 5480, x in [-2860..-2680] (y=-3157.8)!
  - Water is at z >= 5500 or x < -2880 or x > -2550!
Aim the Water Bay #2 long jump at (-2841.4, 5380..5450) and release stick (or steer -x,-z DRY!)
to land DEAD ON (-2841.37, -3157.77, 5452.56) -> exact LockstepSession(u=92858..93180) Slope BLJ -> THI:S2 -> L6A2!"""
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

    gu_198 = gen_us.create_game()
    for i in range(92858):
        gu_198.step_game(us_pads[i])
    su_198 = jp_core.FastState(gu_198, jp_core.US)
    tx_idle, ty_idle, tz_idle = su_198.pos
    snap_u198 = jp_core.dump_mutable(gen_us, gu_198)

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

    best = None
    for lj_delay in (8, 9, 10, 11, 12, 13, 14):
        for aim_z in (5340.0, 5390.0, 5430.0, 5452.6):
            for coast_x in (-3400.0, -3200.0, -3050.0, -2950.0, -2850.0):
                jp_core.restore_mutable(gen_jp, gj, snap_p2)
                out = list(out_p2)
                z_arm = False
                lj_done = False
                landed = False
                arrived = False
                land_info = None
                for t in range(90):
                    d_goal = math.hypot(sj.pos[0] - tx_idle, sj.pos[2] - tz_idle)
                    if landed and d_goal <= 2.5 and sj.fvel < 1.8 and not (sj.action & 0x00000800):
                        arrived = True
                        break
                    if sj.action in (0x300022c2, 0x380022c0, 0x300022e2):
                        break
                    if not lj_done:
                        btn = 0
                        if t >= lj_delay and not (sj.action & 0x00000800) and sj.fvel > 14.0:
                            if not z_arm:
                                btn = 0x2000; z_arm = True
                            else:
                                btn = 0xA000; z_arm = False; lj_done = True
                        p = sv75o.steer(sj, tx_idle, aim_z, btn=btn, mag=80.0)
                    elif not landed:
                        if not (sj.action & 0x00000800):
                            landed = True
                            land_info = (len(out) - len(sp), round(sj.pos[0], 1), round(sj.pos[1], 1), round(sj.pos[2], 1), hex(sj.action))
                            p = GamePad(0, 0, 0)  # ACT_LONG_JUMP_LAND_STOP!
                        elif sj.pos[0] >= coast_x:
                            # Release stick (or gently back-brake toward DRY land -z!) to stop cleanly on landing!
                            p = GamePad(0, 0, 0)
                        else:
                            p = sv75o.steer(sj, tx_idle, aim_z, btn=0, mag=80.0)
                    else:
                        if sj.action in (0x0c000232, 0x04000479):
                            p = GamePad(0, 0, 0)
                        elif d_goal <= 2.2:
                            p = GamePad(0, 0, 0)
                        elif sj.fvel > 4.5 and d_goal < 18.0:
                            p = GamePad(0, 0, 0)
                        else:
                            mag = min(80.0, max(12.0, d_goal * 1.1))
                            p = sv75o.steer(sj, tx_idle, tz_idle, btn=0, mag=mag)
                    gj.step_game(p); out.append(p)

                if arrived:
                    rel_arr = len(out) - len(sp)
                    print(f"[ARRIVED!! lj_d={lj_delay} az={aim_z:.0f} cx={coast_x:.0f}] land={land_info} arr_rel={rel_arr} (+{rel_arr-198}f) pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) act=0x{sj.action:x} fyaw={sj.yaw}", flush=True)
                    snap_arr = jp_core.dump_mutable(gen_jp, gj)
                    for settle in (0, 1, 2):
                        for pd_b in (None, (1.5, 0.5, 12.0), (2.5, 0.8, 18.0)):
                            jp_core.restore_mutable(gen_jp, gj, snap_arr)
                            jp_core.restore_mutable(gen_us, gu_198, snap_u198)
                            cand = list(out)
                            for _ in range(settle):
                                p0 = GamePad(0, 0, 0); gj.step_game(p0); cand.append(p0)
                            ls_b = jp_core.LockstepSession(gu_198, 92858, gj, us_pads, jp_pads_out=cand, jp_gen=gen_jp, pd_gain=pd_b)
                            while ls_b.u_idx <= 93180 and (len(cand) - len(sp)) < 620:
                                ls_b.step_once()
                                if sj.level == 6 and sj.area == 2:
                                    break
                            if sj.level == 6 and sj.area == 2 and sj.stars == 78:
                                dur = len(cand) - len(sp)
                                print(f"  *** V075 SOLVED!! lj_d={lj_delay} az={aim_z:.0f} cx={coast_x:.0f} set={settle} pd={pd_b}: dur={dur}f (DELTA={dur-521:+d}f!!) rng=0x{sj.rng:04x} ***", flush=True)
                                if best is None or dur < best[0]:
                                    best = (dur, list(cand), f"lj_d={lj_delay},az={aim_z:.0f},cx={coast_x:.0f},set={settle},pd={pd_b}")
                                break
                        if best and best[0] <= 545:
                            break
                elif land_info is not None and coast_x == -3050.0 and aim_z in (5340.0, 5430.0):
                    print(f"  [land lj_d={lj_delay} az={aim_z:.0f}] land={land_info} end=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x} d={math.hypot(sj.pos[0]-tx_idle,sj.pos[2]-tz_idle):.1f}", flush=True)
        if best and best[0] <= 540:
            break

    if best:
        dur, out, desc = best
        out_p = f"{OUT_DIR}/v075_thi_s2_opt.m64"
        sv87.save_jp_m64(out_p, hdr, out)
        v = sv75.verify_v075_frame0(out_p, seed_m64)
        cov = sv75.eval_coverage(gen_jp, out, v["first_a1"])
        print(f"\n>>> CHAMPION V075 ({desc}): VERIFY={v} cov={cov}", flush=True)


if __name__ == "__main__":
    main()
