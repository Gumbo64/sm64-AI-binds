#!/usr/bin/env python3
"""SOLVE V075 THI:S2 (us_dur=521f, u=92660..93180) BY FLYING RIGHT OVER HUGE GOOMBA SLOT 63!!
The (-7348,7333)->(-6019,6852)->(-5071,6492) path is a narrow ridge (cliff on +z, slippery slope on -z).
Instead of US's low dive-rollout at rel=103 (y=-2843, clipped by Goomba slot 63 at y=-2899),
we do a HIGH JUMP / DOUBLE JUMP / LONG JUMP at rel=101..106 straight along the ridge (y=-2700,
200u ABOVE Goomba slot 63 -> 10/10 RNG+GT-free!), then re-sync directly onto US rel=125..520
(or rel=198 ACT_IDLE Slope BLJ -> THI:S2 -> L6A2)!"""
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
    snap_j98 = jp_core.dump_mutable(gen_jp, gj)
    snap_u98 = jp_core.dump_mutable(gen_us, gu)

    # Pre-snapshot US states at rel=120..200 every 5f so we can snap onto ANY matching US frame!
    us_snaps = {}
    gu_s = gen_us.create_game()
    su_s = jp_core.FastState(gu_s, jp_core.US)
    for i in range(92660 + 205):
        gu_s.step_game(us_pads[i])
        rel = i - 92660 + 1
        if rel in (120, 125, 130, 135, 165, 198):
            us_snaps[rel] = (su_s.pos, su_s.yaw, jp_core.dump_mutable(gen_us, gu_s))

    # TEST 1: Replace rel=101..115 dive with HIGH DOUBLE JUMP (A held) or LONG JUMP (Z -> Z+A) straight along US ridge!
    # Check where Mario lands and try direct LockstepSession relock (time-shifted or exact!)
    best = None
    for mode in ("double_jump", "long_jump", "late_dive"):
        for start_rel in (100, 101, 102, 103, 104):
            for hold_f in (6, 10, 14):
                jp_core.restore_mutable(gen_jp, gj, snap_j98)
                jp_core.restore_mutable(gen_us, gu, snap_u98)
                out = list(out98)
                ls = jp_core.LockstepSession(gu, 92660 + 98, gj, us_pads, jp_pads_out=out, jp_gen=gen_jp, pd_gain=(3.0, 0.9, 25.0))
                kb = False
                for step_i in range(45):  # rel=98..143
                    rel = 98 + step_i
                    up = us_pads[92660 + rel]
                    if sj.action in (0x010208B0, 0x010208B1, 0x00020462):
                        kb = True
                    if mode == "double_jump" and start_rel <= rel < start_rel + hold_f:
                        p = GamePad(0x8000, up.stick_x, up.stick_y)
                        ls._step_us(); ls._step_jp(p)
                    elif mode == "long_jump" and rel == start_rel:
                        p = GamePad(0x2000, up.stick_x, up.stick_y)
                        ls._step_us(); ls._step_jp(p)
                    elif mode == "long_jump" and start_rel + 1 <= rel < start_rel + 1 + hold_f:
                        p = GamePad(0xA000 if rel == start_rel + 1 else 0x8000, up.stick_x, up.stick_y)
                        ls._step_us(); ls._step_jp(p)
                    elif mode == "late_dive" and start_rel <= rel < start_rel + 3:
                        p = GamePad(0x0000, up.stick_x, up.stick_y)
                        ls._step_us(); ls._step_jp(p)
                    else:
                        ls.step_once()
                if not kb and sj.pos[0] > -6100.0 and sj.pos[1] > -3050.0:
                    # Cleared Goomba slot 63 cleanly!! Finish Lockstep to L6A2!
                    print(f"[CLEARED GOOMBA!!] {mode} s={start_rel} h={hold_f}: @rel=143 pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) act=0x{sj.action:x} fv={sj.fvel:.1f}", flush=True)
                    while ls.u_idx <= 93180 and (len(out) - len(sp)) < 560:
                        ls.step_once()
                        if sj.level == 6 and sj.area == 2:
                            break
                    if sj.level == 6 and sj.area == 2 and sj.stars == 78:
                        dur = len(out) - len(sp)
                        print(f"  *** DIRECT HIT V075!! {mode} s={start_rel} h={hold_f}: dur={dur}f (DELTA={dur-521:+d}f!!) rng=0x{sj.rng:04x} ***", flush=True)
                        if best is None or dur < best[0]:
                            best = (dur, list(out), f"{mode}(s={start_rel},h={hold_f})")
                    else:
                        print(f"    after rel=143: L{sj.level}A{sj.area} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) act=0x{sj.action:x}", flush=True)

    # TEST 2: If Mario cleared Goomba on the ridge (say double_jump s=102 h=10 -> lands at (-6100, -2969, 6880)),
    # steer along the EXACT US ridge waypoints (-5787, 6768) -> (-5071, 6492) -> JUMP -> (-4114, 6188) -> (-2841.37, 5452.56) ACT_IDLE!
    if best is None:
        print("=== TEST 2: High-jump over Goomba -> follow EXACT US ridge waypoints -> rel=198 ACT_IDLE -> Lockstep BLJ ===", flush=True)
        tx_idle, ty_idle, tz_idle = us_snaps[198][0]
        snap_u198 = us_snaps[198][2]
        gu_198 = gen_us.create_game()
        for start_rel in (101, 102, 103):
            for mode in ("double_jump", "long_jump"):
                jp_core.restore_mutable(gen_jp, gj, snap_j98)
                out = list(out98)
                # First 22 frames: jump cleanly over Goomba along US ridge!
                for step_i in range(24):
                    rel = 98 + step_i
                    up = us_pads[92660 + rel]
                    if mode == "double_jump" and start_rel <= rel < start_rel + 10:
                        p = GamePad(0x8000, up.stick_x, up.stick_y)
                    elif mode == "long_jump" and rel == start_rel:
                        p = GamePad(0x2000, up.stick_x, up.stick_y)
                    elif mode == "long_jump" and start_rel + 1 <= rel < start_rel + 10:
                        p = GamePad(0xA000 if rel == start_rel + 1 else 0x8000, up.stick_x, up.stick_y)
                    else:
                        p = sv75o.steer(sj, -5787.0, 6768.0, btn=0, mag=80.0)
                    gj.step_game(p); out.append(p)
                print(f"  [{mode} s={start_rel}] post-goomba @rel=122: pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) fv={sj.fvel:.1f} act=0x{sj.action:x}", flush=True)
                # Follow exact US ridge waypoints: (-5787, 6768) -> (-5071, 6492) -> JUMP -> (-4114, 6188) -> (-2841.37, 5452.56)!
                wps = [(-5787.0, 6768.0, 260.0), (-5071.0, 6492.0, 220.0), (-4114.0, 6188.0, 260.0), (tx_idle, tz_idle, 1.8)]
                wi = 0
                arrived = False
                for t in range(170):
                    d_goal = math.hypot(sj.pos[0] - tx_idle, sj.pos[2] - tz_idle)
                    if wi == 3 and d_goal <= 2.2 and sj.fvel < 1.5 and not (sj.action & 0x00000800):
                        arrived = True; break
                    while wi < 3 and math.hypot(sj.pos[0] - wps[wi][0], sj.pos[2] - wps[wi][1]) <= wps[wi][2]:
                        wi += 1
                    tx, tz, _ = wps[wi]
                    btn = 0
                    if wi == 2 and sj.pos[0] < -4400.0:
                        # Jump cleanly across the (-5071, 6492) -> (-4114, 6188) drop!
                        btn = 0x8000 if (not (sj.action & 0x00000800) or sj.pos[1] > -2960.0) else 0
                        mag = 80.0
                    elif d_goal > 360.0:
                        if sj.action == 0x00880456:
                            btn = 0x8000
                        elif not (sj.action & 0x00000800) and sj.fvel > 26.0 and wi in (0, 3):
                            btn = 0x4000
                        mag = 80.0
                    elif d_goal > 65.0:
                        if sj.action == 0x00880456:
                            btn = 0x8000
                        mag = min(80.0, max(22.0, d_goal * 0.45))
                    else:
                        if sj.fvel > 4.0 and d_goal < 18.0:
                            p = GamePad(0, 0, 0); gj.step_game(p); out.append(p); continue
                        mag = max(14.0, min(42.0, d_goal * 1.4))
                    p = sv75o.steer(sj, tx, tz, btn=btn, mag=mag)
                    gj.step_game(p); out.append(p)
                print(f"    -> arrived={arrived} rel={len(out)-len(sp)} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x} wi={wi}", flush=True)
                if arrived:
                    snap_arr = jp_core.dump_mutable(gen_jp, gj)
                    for settle in (0, 1, 2):
                        for pd_b in (None, (2.0, 0.6, 15.0)):
                            jp_core.restore_mutable(gen_jp, gj, snap_arr)
                            jp_core.restore_mutable(gen_us, gu_198, snap_u198)
                            cand = list(out)
                            for _ in range(settle):
                                p0 = GamePad(0, 0, 0); gj.step_game(p0); cand.append(p0)
                            ls_b = jp_core.LockstepSession(gu_198, 92858, gj, us_pads, jp_pads_out=cand, jp_gen=gen_jp, pd_gain=pd_b)
                            while ls_b.u_idx <= 93180 and (len(cand) - len(sp)) < 620:
                                ls_b.step_once()
                                if sj.level == 6 and sj.area == 2: break
                            if sj.level == 6 and sj.area == 2 and sj.stars == 78:
                                dur = len(cand) - len(sp)
                                print(f"  *** TEST 2 HIT!! {mode} s={start_rel} settle={settle} pd={pd_b}: dur={dur}f (DELTA={dur-521:+d}f!!) rng=0x{sj.rng:04x} ***", flush=True)
                                if best is None or dur < best[0]:
                                    best = (dur, list(cand), f"test2({mode},s={start_rel},set={settle},pd={pd_b})")

    if best:
        dur, out, desc = best
        out_p = f"{OUT_DIR}/v075_thi_s2_opt.m64"
        sv87.save_jp_m64(out_p, hdr, out)
        v = sv75.verify_v075_frame0(out_p, seed_m64)
        cov = sv75.eval_coverage(gen_jp, out, v["first_a1"])
        print(f"\n>>> CHAMPION V075 ({desc}): VERIFY={v} cov={cov}", flush=True)


if __name__ == "__main__":
    main()
