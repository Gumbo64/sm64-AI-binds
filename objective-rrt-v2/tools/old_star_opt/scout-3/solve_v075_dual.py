#!/usr/bin/env python3
"""SOLVE V075 THI:S2 (us_dur=521f, u=92660..93180)!!
Tests two clean fixes on top of our already-working rel=171 peninsula (-4449.5, -3016.8, 6325.7):
  Method 1 (ZERO WATER, ~+15f!): Dive-rollout on peninsula (-4449 -> -4114) to hit fv=47..50,
    then hand straight off to LockstepSession(u=92825..93180) (US's exact Jump+Dive -> 1f stop -> Slope BLJ!).
  Method 2 (Water-jump out from (-2853, -3151, 5472)): Pull stick DOWN (sy=-127) to pitch UP to surface,
    jump out onto dry slope -> walk onto (-2841.37, -3157.77, 5452.56) -> LockstepSession(u=92858..93180)!"""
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

    # Pre-snapshot US states at rel=162..168 and rel=198!
    us_snaps = {}
    gu_s = gen_us.create_game()
    su_s = jp_core.FastState(gu_s, jp_core.US)
    for i in range(92660 + 200):
        gu_s.step_game(us_pads[i])
        r = i - 92660 + 1
        if r in (160, 161, 162, 163, 164, 165, 166, 167, 198):
            us_snaps[r] = (su_s.pos, su_s.fvel, jp_core.dump_mutable(gen_us, gu_s))
    tx_idle, ty_idle, tz_idle = us_snaps[198][0]
    snap_u198 = us_snaps[198][2]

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

    # METHOD 1: Immediate Dive on peninsula (-4449, 6325) -> hits fv=47! -> LockstepSession(u=92822..93180)!
    print("=== METHOD 1: Peninsula Dive-Boost (fv=47) -> LockstepSession(u=92822..93180) ===", flush=True)
    for d_at in (0, 1, 2, 3, 4):
        jp_core.restore_mutable(gen_jp, gj, snap_p2)
        out = list(out_p2)
        for t in range(18):
            btn = 0x4000 if t == d_at else (0x8000 if sj.action == 0x00880456 else 0)
            p = sv75o.steer(sj, -4050.0, 6150.0, btn=btn, mag=80.0)
            gj.step_game(p); out.append(p)
            if sj.pos[0] > -4350.0 and sj.pos[0] < -3950.0 and sj.fvel >= 40.0 and not (sj.action & 0x00000800):
                snap_now = jp_core.dump_mutable(gen_jp, gj)
                for u_rel in (161, 162, 163, 164, 165, 166):
                    upos, ufv, usnap = us_snaps[u_rel]
                    if math.hypot(sj.pos[0] - upos[0], sj.pos[2] - upos[2]) > 140.0:
                        continue
                    for pd in (None, (2.0, 0.6, 18.0), (3.5, 1.0, 28.0)):
                        jp_core.restore_mutable(gen_jp, gj, snap_now)
                        jp_core.restore_mutable(gen_us, gu_s, usnap)
                        cand = list(out)
                        ls = jp_core.LockstepSession(gu_s, 92660 + u_rel, gj, us_pads, jp_pads_out=cand, jp_gen=gen_jp, pd_gain=pd)
                        while ls.u_idx <= 93180 and (len(cand) - len(sp)) < 600:
                            ls.step_once()
                            if sj.level == 6 and sj.area == 2: break
                        if sj.level == 6 and sj.area == 2 and sj.stars == 78:
                            dur = len(cand) - len(sp)
                            print(f"*** METHOD 1 HIT!! d_at={d_at} t={t} u_rel={u_rel} pd={pd}: dur={dur}f (DELTA={dur-521:+d}f!!) rng=0x{sj.rng:04x} ***", flush=True)
                            if best is None or dur < best[0]:
                                best = (dur, list(cand), f"m1(d={d_at},t={t},u={u_rel},pd={pd})")
                jp_core.restore_mutable(gen_jp, gj, snap_now)

    # METHOD 2: From lj_d=9, az=5220 water edge (-2848,-3151,5463), swim-hop OUT by pitching UP (stick=0,-80 -> A) onto dry land!
    if best is None:
        print("=== METHOD 2: Surface Water-Jump out onto (-2841.37,-3157.77,5452.56) -> Slope BLJ ===", flush=True)
        for lj_delay in (8, 9, 10):
            for az in (5180.0, 5220.0, 5240.0):
                jp_core.restore_mutable(gen_jp, gj, snap_p2)
                out = list(out_p2)
                z_arm = False; was_air = False; landed = False
                for t in range(110):
                    is_water = (sj.action & 0x00002000) != 0
                    is_air = (sj.action & 0x00000800) != 0
                    d_goal = math.hypot(sj.pos[0] - tx_idle, sj.pos[2] - tz_idle)
                    if landed and not is_water and not is_air and sj.action != 0x00000479 and d_goal <= 2.5 and sj.fvel < 1.5:
                        print(f"[M2 ARRIVED!! lj_d={lj_delay} az={az:.0f}] rel={len(out)-len(sp)} pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) act=0x{sj.action:x}", flush=True)
                        snap_arr = jp_core.dump_mutable(gen_jp, gj)
                        for settle in (0, 1, 2):
                            for pd_b in (None, (1.5, 0.5, 12.0), (2.5, 0.8, 18.0)):
                                jp_core.restore_mutable(gen_jp, gj, snap_arr)
                                jp_core.restore_mutable(gen_us, gu_s, snap_u198)
                                cand = list(out)
                                for _ in range(settle):
                                    p0 = GamePad(0, 0, 0); gj.step_game(p0); cand.append(p0)
                                ls_b = jp_core.LockstepSession(gu_s, 92858, gj, us_pads, jp_pads_out=cand, jp_gen=gen_jp, pd_gain=pd_b)
                                while ls_b.u_idx <= 93180 and (len(cand) - len(sp)) < 680:
                                    ls_b.step_once()
                                    if sj.level == 6 and sj.area == 2: break
                                if sj.level == 6 and sj.area == 2 and sj.stars == 78:
                                    dur = len(cand) - len(sp)
                                    print(f"  *** METHOD 2 HIT!! lj_d={lj_delay} az={az:.0f} set={settle} pd={pd_b}: dur={dur}f (DELTA={dur-521:+d}f!!) rng=0x{sj.rng:04x} ***", flush=True)
                                    if best is None or dur < best[0]:
                                        best = (dur, list(cand), f"m2(lj={lj_delay},az={az:.0f},s={settle},pd={pd_b})")
                        break
                    if not was_air:
                        btn = 0
                        if t >= lj_delay and not is_air and sj.fvel > 14.0:
                            if not z_arm: btn = 0x2000; z_arm = True
                            else: btn = 0xA000; z_arm = False
                        p = sv75o.steer(sj, tx_idle, az, btn=btn, mag=80.0)
                        gj.step_game(p); out.append(p)
                        if sj.action & 0x00000800: was_air = True
                    elif not landed:
                        if not is_air:
                            landed = True; p = GamePad(0, 0, 0)
                        elif sj.pos[0] >= -3150.0:
                            p = GamePad(0, 0, 0)
                        else:
                            p = sv75o.steer(sj, tx_idle, az, btn=0, mag=80.0)
                        gj.step_game(p); out.append(p)
                    else:
                        if is_water:
                            # Pull stick DOWN (sy=-127) to pitch UP to surface, then press A to WATER_JUMP out!
                            if sj.pos[1] < -3153.0:
                                p = GamePad(0x8000 if t % 6 == 0 else 0, 0, -127)
                            else:
                                # At surface y=-3151: steer toward (-2841, 5350) AND press A once to jump out!
                                p = sv75o.steer(sj, tx_idle, tz_idle - 80.0, btn=0x8000 if t % 6 == 0 else 0, mag=80.0)
                                # Keep sy negative so Mario doesn't dive!
                                p = GamePad(p.button, p.stick_x, min(-40, p.stick_y))
                        elif sj.action == 0x00000479:
                            p = GamePad(0, 0, 0)
                        elif is_air:
                            p = sv75o.steer(sj, tx_idle, tz_idle, btn=0, mag=40.0 if d_goal > 20.0 else 0.0)
                        elif d_goal <= 2.2:
                            p = GamePad(0, 0, 0)
                        elif sj.fvel > 4.0 and d_goal < 16.0:
                            p = GamePad(0, 0, 0)
                        else:
                            mag = min(80.0, max(12.0, d_goal * 1.1))
                            p = sv75o.steer(sj, tx_idle, tz_idle, btn=0, mag=mag)
                        gj.step_game(p); out.append(p)

    if best:
        dur, out, desc = best
        out_p = f"{OUT_DIR}/v075_thi_s2_opt.m64"
        sv87.save_jp_m64(out_p, hdr, out)
        v = sv75.verify_v075_frame0(out_p, seed_m64)
        cov = sv75.eval_coverage(gen_jp, out, v["first_a1"])
        print(f"\n>>> CHAMPION V075 ({desc}): VERIFY={v} cov={cov}", flush=True)


if __name__ == "__main__":
    main()
