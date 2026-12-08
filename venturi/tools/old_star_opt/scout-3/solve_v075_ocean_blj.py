#!/usr/bin/env python3
"""Solve V075 THI:S2 (us_dur=521f, u=92660..93180, DEFERRED in chain/v075) from exact chain/v074.m64!
Path A: Rotate Mario's rel=83..103 jump toward -z (OCEAN side, away from both Goomba slot 63 (-6633,7011)
        AND the z=7242 cliff wall!) then PD-relock directly onto US rel=115..520 (+0f..+5f!!).
Path B: Fast dive-rollout along the ocean-side beach to exact US rel=198 ACT_IDLE (-2841.4,-3157.8,5452.6)
        (0.5u exact!) -> verbatim LockstepSession(u=92858..93180) Slope BLJ -> THI:S2 -> L6A2 (10/10 RNG+GT-free!)."""
from __future__ import annotations

import ctypes
import math
import random
import struct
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


def rot_pad(p: GamePad, deg: float) -> GamePad:
    rad = math.radians(deg)
    c, s = math.cos(rad), math.sin(rad)
    sx = max(-127, min(127, int(round(p.stick_x * c - p.stick_y * s))))
    sy = max(-127, min(127, int(round(p.stick_x * s + p.stick_y * c))))
    return GamePad(p.button, sx, sy)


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
    su = jp_core.FastState(gu, jp_core.US)
    for i in range(92660):
        gu.step_game(us_pads[i])

    # Run exact Lockstep to rel=80 (Mario still in spawn landing 0x1325 at (-7348, 7333) — 0.00u exact!)
    out80 = list(sp)
    ls0 = jp_core.LockstepSession(gu, 92660, gj, us_pads, jp_pads_out=out80, jp_gen=gen_jp)
    while ls0.u_idx < 92660 + 80:
        ls0.step_once()
    snap_j80 = jp_core.dump_mutable(gen_jp, gj)
    snap_u80 = jp_core.dump_mutable(gen_us, gu)

    # PATH A: Rotate stick on rel=81..114 toward ocean (-z) OR cliff (+z) to dodge Goomba slot 63 -> PD relock to US!
    print("=== PATH A: Rotate rel=81..114 + PD relock onto US Slope BLJ ===", flush=True)
    best_a = None
    for rot_deg in (10, 14, 18, 22, 26, 30, 35, 40, -12, -16, -20):
        for r_end in (105, 110, 114, 118):
            for pd in ((2.5, 0.8, 22.0), (4.0, 1.2, 35.0), (6.0, 1.5, 50.0)):
                jp_core.restore_mutable(gen_jp, gj, snap_j80)
                jp_core.restore_mutable(gen_us, gu, snap_u80)
                out = list(out80)
                ls = jp_core.LockstepSession(gu, 92660 + 80, gj, us_pads, jp_pads_out=out, jp_gen=gen_jp, pd_gain=pd)
                while ls.u_idx <= 93180 and (len(out) - len(sp)) < 560:
                    rel = ls.u_idx - 92660
                    if 81 <= rel < r_end:
                        up = us_pads[ls.u_idx]
                        ls._step_us()
                        ls._step_jp(rot_pad(up, rot_deg))
                    else:
                        ls.step_once()
                    if sj.level == 6 and sj.area == 2:
                        break
                if sj.level == 6 and sj.area == 2 and sj.stars == 78:
                    dur = len(out) - len(sp)
                    print(f"*** PATH A HIT!! rot={rot_deg} r_end={r_end} pd={pd}: dur={dur}f (DELTA={dur-521:+d}f!!) rng=0x{sj.rng:04x} ***", flush=True)
                    if best_a is None or dur < best_a[0]:
                        best_a = (dur, list(out), f"rot={rot_deg},r_end={r_end},pd={pd}")
                        out_p = f"{OUT_DIR}/v075_thi_s2_opt.m64"
                        sv87.save_jp_m64(out_p, hdr, out)
                        v = sv75.verify_v075_frame0(out_p, seed_m64)
                        cov = sv75.eval_coverage(gen_jp, out, v["first_a1"])
                        print(f"  VERIFY: {v} cov={cov}", flush=True)
                        if cov == ("10/10", "10/10") and dur <= 525:
                            return
                elif r_end == 114 and pd == (4.0, 1.2, 35.0):
                    print(f"  [rot={rot_deg:3d}] end L{sj.level}A{sj.area} stars={sj.stars} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) act=0x{sj.action:x}", flush=True)

    # PATH B: Ocean-side fast beach dive-rollout straight to exact US rel=198 ACT_IDLE (-2841.37,-3157.77,5452.56)!
    print("=== PATH B: Ocean-side beach dive-rollout -> exact rel=198 ACT_IDLE -> Lockstep BLJ ===", flush=True)
    gu_198 = gen_us.create_game()
    for i in range(92858):  # u=92858 = rel=198 ACT_IDLE!
        gu_198.step_game(us_pads[i])
    su_198 = jp_core.FastState(gu_198, jp_core.US)
    tx_idle, ty_idle, tz_idle = su_198.pos
    snap_u198 = jp_core.dump_mutable(gen_us, gu_198)
    print(f"US@rel=198 (u=92858): pos=({tx_idle:.2f},{ty_idle:.2f},{tz_idle:.2f}) act=0x{su_198.action:x} fyaw={su_198.yaw}", flush=True)

    best_b = best_a
    for wp1_z in (6500.0, 6650.0, 6800.0):
        for dive_mode in ("dive_roll", "longjump"):
            jp_core.restore_mutable(gen_jp, gj, snap_j80)
            out = list(out80)
            wps = [(-6400.0, wp1_z, 350.0), (-4114.0, 6188.0, 320.0), (tx_idle, tz_idle, 2.0)]
            wi = 0
            arrived = False
            z_arm = False
            for t in range(180):
                d_goal = math.hypot(sj.pos[0] - tx_idle, sj.pos[2] - tz_idle)
                if d_goal <= 1.8 and sj.fvel < 1.5 and not (sj.action & 0x00000800):
                    arrived = True
                    break
                if wi < 2 and math.hypot(sj.pos[0] - wps[wi][0], sj.pos[2] - wps[wi][1]) <= wps[wi][2]:
                    wi += 1
                tx, tz, _ = wps[wi]
                btn = 0
                if d_goal > 380.0:
                    if dive_mode == "dive_roll":
                        if sj.action == 0x00880456:  # ACT_DIVE_SLIDE -> rollout!
                            btn = 0x8000
                        elif not (sj.action & 0x00000800) and sj.fvel > 26.0:
                            btn = 0x4000
                        elif sj.action == 0x00001325:
                            btn = 0x8000
                    else:
                        if not (sj.action & 0x00000800) and sj.fvel > 18.0:
                            if not z_arm:
                                btn = 0x2000; z_arm = True
                            else:
                                btn = 0xA000; z_arm = False
                        else:
                            z_arm = False
                    mag = 80.0
                elif d_goal > 60.0:
                    # Slow down smoothly without overshooting!
                    if sj.action == 0x00880456:
                        btn = 0x8000
                    mag = min(80.0, max(20.0, d_goal * 0.4))
                else:
                    # Fine walk right onto (tx_idle, tz_idle) and stop!
                    if sj.fvel > 4.0 and d_goal < 18.0:
                        p = GamePad(0, 0, 0)
                        gj.step_game(p); out.append(p); continue
                    mag = max(14.0, min(40.0, d_goal * 1.4))
                p = steer(sj, tx, tz, btn=btn, mag=mag)
                gj.step_game(p); out.append(p)
            rel_arr = len(out) - len(sp)
            d_end = math.hypot(sj.pos[0] - tx_idle, sj.pos[2] - tz_idle)
            print(f"  [PATH B wp1_z={wp1_z} {dive_mode}] arrived={arrived} rel={rel_arr} d={d_end:.2f}u pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x} fyaw={sj.yaw}", flush=True)
            if arrived:
                # Settle to ACT_IDLE (fv=0.0) in 1-2 frames, then run exact Lockstep from u=92858!
                snap_arr = jp_core.dump_mutable(gen_jp, gj)
                for settle in (0, 1, 2, 4):
                    jp_core.restore_mutable(gen_jp, gj, snap_arr)
                    jp_core.restore_mutable(gen_us, gu_198, snap_u198)
                    cand = list(out)
                    for _ in range(settle):
                        p0 = GamePad(0, 0, 0); gj.step_game(p0); cand.append(p0)
                    # Note: at u=92858 US fyaw=19847; does Lockstep with pd=(2.0,0.6,12.0) or None handle it?
                    for pd_b in (None, (2.0, 0.6, 15.0)):
                        jp_core.restore_mutable(gen_jp, gj, snap_arr)
                        jp_core.restore_mutable(gen_us, gu_198, snap_u198)
                        cand2 = list(out)
                        for _ in range(settle):
                            p0 = GamePad(0, 0, 0); gj.step_game(p0); cand2.append(p0)
                        ls_b = jp_core.LockstepSession(gu_198, 92858, gj, us_pads, jp_pads_out=cand2, jp_gen=gen_jp, pd_gain=pd_b)
                        while ls_b.u_idx <= 93180 and (len(cand2) - len(sp)) < 620:
                            ls_b.step_once()
                            if sj.level == 6 and sj.area == 2:
                                break
                        if sj.level == 6 and sj.area == 2 and sj.stars == 78:
                            dur = len(cand2) - len(sp)
                            print(f"  *** PATH B HIT!! wp1_z={wp1_z} {dive_mode} settle={settle} pd={pd_b}: dur={dur}f (DELTA={dur-521:+d}f!!) rng=0x{sj.rng:04x} ***", flush=True)
                            if best_b is None or dur < best_b[0]:
                                best_b = (dur, list(cand2), f"pathB({wp1_z},{dive_mode},s={settle},pd={pd_b})")

    if best_b:
        dur, out, desc = best_b
        out_p = f"{OUT_DIR}/v075_thi_s2_opt.m64"
        sv87.save_jp_m64(out_p, hdr, out)
        v = sv75.verify_v075_frame0(out_p, seed_m64)
        cov = sv75.eval_coverage(gen_jp, out, v["first_a1"])
        print(f"\n>>> WINNER V075 ({desc}): VERIFY={v} cov={cov}", flush=True)


if __name__ == "__main__":
    main()
