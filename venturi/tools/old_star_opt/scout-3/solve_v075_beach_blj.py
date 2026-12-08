#!/usr/bin/env python3
"""Solve V075 THI:S2 (us_dur=521f, u=92660..93180) to <= +25f (100% RNG+GT-free!)
by dodging Huge Goomba slot 63 (-6633,-2899,7011), converging onto the exact
US rel=201 (-2843.9,-3170.3,5458.7) Slope-BLJ backflip spot, and running LockstepSession
through the fv=-1357 Slope BLJ -> THI:S2 summit star grab -> L6A2 exit!"""
from __future__ import annotations

import ctypes
import math
import os
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3")
import jp_core
import solve_v087_wdw_s3 as sv87
import solve_v075_thi_s2 as sv75
from sm64_binds.Sm64Game import GamePad

US_ROM = sv87.US_ROM
JP_ROM = sv87.JP_ROM
US_M64 = sv87.US_M64
CHAIN = sv87.CHAIN
OUT_DIR = sv87.OUT_DIR


def steer(sj, tx, tz, btn=0, mag=80.0):
    mx, _, mz = sj.pos
    diff = math.atan2(tx - mx, tz - mz) - sj.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def main():
    gen_us = jp_core.SM64GameGenerator.from_file(US_ROM)
    gen_jp = jp_core.SM64GameGenerator.from_file(JP_ROM)
    _, us_pads = jp_core.load_m64(US_M64)

    # 1. Inspect exact US state at u=92858..92866 (rel=198..206) to see exact backflip setup!
    gu = gen_us.create_game()
    su = jp_core.FastState(gu, jp_core.US)
    for i in range(92857):
        gu.step_game(us_pads[i])
    for i in range(92857, 92868):
        gu.step_game(us_pads[i])
        print(
            f"US rel={i-92660} u={i} pos=({su.pos[0]:.2f},{su.pos[1]:.2f},{su.pos[2]:.2f}) "
            f"fv={su.fvel:.2f} act=0x{su.action:x} fyaw={su.yaw} lyaw={su.lakitu_yaw} "
            f"pad=(0x{us_pads[i].button:04x},{us_pads[i].stick_x},{us_pads[i].stick_y})",
            flush=True,
        )

    # 2. Check exact US state at u=92861 (rel=201) -> run a fast beach long-jump from chain/v074.m64!
    seed_m64 = f"{CHAIN}/v074.m64"
    hdr, sp = jp_core.load_m64(seed_m64)
    gj = gen_jp.create_game()
    sj = jp_core.FastState(gj, jp_core.JP)
    for p in sp:
        gj.step_game(p)

    # First replay Lockstep up to rel=95 (right before the rel=105 long jump, 0.1u exact!)
    gu0 = gen_us.create_game()
    for i in range(92660):
        gu0.step_game(us_pads[i])
    out = list(sp)
    ls0 = jp_core.LockstepSession(gu0, 92660, gj, us_pads, jp_pads_out=out, jp_gen=gen_jp)
    while ls0.u_idx < 92660 + 95:
        ls0.step_once()
    print(f"JP@rel=95: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x} fv={sj.fvel:.1f}", flush=True)

    # Wait: why did US jump at rel=90? Let's check rel=43..105 in US to see when Mario first lands on ground!
    # Actually at rel=95 Mario is airborne in a jump -> lands at rel=103!
    # Let's snapshot at rel=95, land at rel=103, and long-jump slightly NORTH (toward (-5800, 6500) -> (-2844, 5459))
    # avoiding Goomba slot 63 (-6633, 7011)!
    snap95 = jp_core.dump_mutable(gen_jp, gj)

    # Prepare US state right at u=92861 (rel=201)
    gu_bf = gen_us.create_game()
    for i in range(92861):
        gu_bf.step_game(us_pads[i])
    su_bf = jp_core.FastState(gu_bf, jp_core.US)
    target_x, target_y, target_z = su_bf.pos
    target_fyaw = su_bf.yaw
    snap_u_bf = jp_core.dump_mutable(gen_us, gu_bf)

    # Sweep mid_z (6600..7350) to curve cleanly around Goomba (-6633, 7011) and land right on (target_x, target_z)!
    best_hit = None
    for mid_z in (6650.0, 6800.0, 7280.0, 7400.0):
        for lj_delay in (0, 2, 4, 6):
            jp_core.restore_mutable(gen_jp, gj, snap95)
            extra = []
            # Walk/long-jump from rel=95 to (-5600, mid_z) then to (target_x, target_z)!
            wps = [(-5600.0, mid_z, 350.0), (target_x, target_z, 18.0)]
            wi = 0
            z_armed = False
            arrived = False
            for t in range(180):
                if wi == 1 and math.hypot(sj.pos[0] - target_x, sj.pos[2] - target_z) <= 22.0 and not (sj.action & 0x00000800):
                    arrived = True
                    break
                if wi == 0 and math.hypot(sj.pos[0] - wps[0][0], sj.pos[2] - wps[0][1]) <= wps[0][2]:
                    wi = 1
                tx, tz, _ = wps[wi]
                d_goal = math.hypot(sj.pos[0] - target_x, sj.pos[2] - target_z)
                btn = 0
                if d_goal > 450.0 and not (sj.action & 0x00000800) and sj.fvel > 18.0:
                    if not z_armed and (t >= lj_delay):
                        btn = 0x2000; z_armed = True
                    elif z_armed:
                        btn = 0xA000; z_armed = False
                else:
                    z_armed = False
                mag = 80.0 if d_goal > 220.0 else (45.0 if d_goal > 60.0 else 20.0)
                p = steer(sj, tx, tz, btn=btn, mag=mag)
                gj.step_game(p); extra.append(p)
            if not arrived:
                if lj_delay == 0:
                    print(f"  mid_z={mid_z} not arrived: pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) act=0x{sj.action:x}", flush=True)
                continue
            print(f"  ARRIVED mid_z={mid_z} lj_d={lj_delay} at rel={95+len(extra)} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} fyaw={sj.yaw} (target_fyaw={target_fyaw})", flush=True)
            # Align facing angle to target_fyaw with 1-2 gentle nudge frames, then run Lockstep from u=92861!
            snap_arr = jp_core.dump_mutable(gen_jp, gj)
            for align_f in range(0, 8):
                jp_core.restore_mutable(gen_jp, gj, snap_arr)
                jp_core.restore_mutable(gen_us, gu_bf, snap_u_bf)
                cand_out = list(out) + list(extra)
                # Gently face target_fyaw
                rad_t = target_fyaw * (math.pi / 32768.0)
                for _ in range(align_f):
                    a = rad_t - sj.lakitu_yaw * (math.pi / 32768.0)
                    p = GamePad(0, max(-127, min(127, int(round(20 * math.sin(a))))), max(-127, min(127, int(round(-20 * math.cos(a))))))
                    gj.step_game(p); cand_out.append(p)
                ls = jp_core.LockstepSession(gu_bf, 92861, gj, us_pads, jp_pads_out=cand_out, jp_gen=gen_jp, pd_gain=(2.5, 0.8, 18.0))
                while ls.u_idx <= 93180 and (len(cand_out) - len(sp)) < 600:
                    ls.step_once()
                    if ls.sj.level == 6 and ls.sj.area == 2:
                        break
                if ls.sj.level == 6 and ls.sj.area == 2 and ls.sj.stars == 78:
                    dur = len(cand_out) - len(sp)
                    print(f"  *** HIT V075!! mid_z={mid_z} lj_d={lj_delay} align={align_f}: dur={dur}f (delta={dur-521:+d}f) rng=0x{ls.sj.rng:04x} ***", flush=True)
                    if best_hit is None or dur < best_hit[0]:
                        best_hit = (dur, cand_out)
                elif align_f == 2:
                    print(f"    post-BLJ end: L{ls.sj.level}A{ls.sj.area} stars={ls.sj.stars} pos=({ls.sj.pos[0]:.0f},{ls.sj.pos[1]:.0f},{ls.sj.pos[2]:.0f})", flush=True)

    if best_hit:
        dur, cand_out = best_hit
        out_path = f"{OUT_DIR}/v075_thi_s2_opt.m64"
        sv87.save_jp_m64(out_path, hdr, cand_out)
        v = sv75.verify_v075_frame0(out_path, seed_m64)
        cov = sv75.eval_coverage(gen_jp, cand_out, v["first_a1"])
        print(f"VERIFIED V075: {v} cov={cov}", flush=True)


if __name__ == "__main__":
    main()
