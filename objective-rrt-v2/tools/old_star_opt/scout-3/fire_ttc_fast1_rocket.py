#!/usr/bin/env python3
"""FIRE THE FAST=1 (100% RNG+GT-FREE!) TTC PENDULUM-BONK ROCKET (vy=+187.5 u/f)!!
Using our proven d_c=0.05u, fy=-8182, fv -> -1807.8 BLJ lock!
1. Print exact BLJ ramp (r, fv, ang11, vel11) for our locked corner seeds.
2. Time release so fv in [-750, -450] hits obj[11] right in ang=3500..4700 ->
   ACT_BACKWARD_AIR_KB (fv=+598) -> ACT_IDLE -> JUMP (vy=+187.5 u/f)!!
3. Save runs/old_star_opt/scout-3/ttc_rocket_fast1/TTC_rocket_launch_only.m64 AND
   immediately test verbatim US V103 (S1 Cage), V104 (S2), V105 (S5) star flights!!"""
from __future__ import annotations

import math
import os
import struct
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-3/ttc_rocket_fast1")
SEED_M64 = os.path.join(BASE, "tools/old_star_opt/scout-3/ttc_fast1_seed.m64")


def exact_cam_pad(up: GamePad, u_ly: int, j_ly: int) -> GamePad:
    if up.stick_x == 0 and up.stick_y == 0:
        return up
    d = (u_ly - j_ly) * (math.pi / 32768.0)
    c, s = math.cos(d), math.sin(d)
    ax, ay = up.stick_x, -up.stick_y
    return GamePad(up.button, max(-127, min(127, int(round(ax * c + ay * s)))), max(-127, min(127, int(round(-(-ax * s + ay * c))))))


def steer_yaw(sj, target_fyaw, btn=0, mag=80.0):
    diff = target_fyaw * (math.pi / 32768.0) - sj.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def build_corner_lock(jp_gen, us_pads, fast_pads, us_states, w=65, wait_f=4, yoff=275, tmag=38.0, turn_f=8, k_br=9, b_yaw_off=-400, b_mag=105.0):
    gj = jp_gen.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in fast_pads:
        gj.step_game(p)
    pads = list(fast_pads)
    for r in range(39):
        p = us_pads[123390 + r]
        gj.step_game(p); pads.append(p)
    for _ in range(w):
        p = GamePad(0x8000, 0, 0)
        gj.step_game(p); pads.append(p)
    for r in range(39, 64):
        p = exact_cam_pad(us_states[r][1], us_states[r][0], sj.lakitu_yaw)
        gj.step_game(p); pads.append(p)
    m_j = jc.JP["gMarioStates"]
    b_obj11 = jc.JP["gObjectPool"] + 11 * 0x260
    for r in range(64, 78):
        u_ly, up = us_states[r]
        p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
        btn = (p.button & ~0x4000) | (0x4000 if r == 65 else 0)
        p = GamePad(btn, p.stick_x, p.stick_y)
        gj.step_game(p); pads.append(p)
        fl_p = struct.unpack_from("<I", gj.read_memory(m_j + 0x68, 4))[0]
        if fl_p != 0:
            obj_p = struct.unpack_from("<I", gj.read_memory(fl_p + 0x2C, 4))[0]
            if obj_p == b_obj11 and abs(sj.pos[1] - struct.unpack_from("<f", gj.read_memory(m_j + 0x70, 4))[0]) < 2.0 and sj.pos[0] < 745.0:
                break
    for _ in range(wait_f):
        p = GamePad(0, 0, 0); gj.step_game(p); pads.append(p)
    ty = -8218 + yoff
    for tf in range(turn_f):
        mag = 127.0 if tf >= turn_f - 2 else tmag
        p = steer_yaw(sj, ty, btn=0, mag=mag); gj.step_game(p); pads.append(p)
    p = steer_yaw(sj, ty, btn=0x2000, mag=127.0); gj.step_game(p); pads.append(p)
    p = steer_yaw(sj, ty, btn=0xA006, mag=80.0); gj.step_game(p); pads.append(p)
    for ur in range(80, 112):
        t_air = ur - 80
        if t_air < k_br:
            u_idx = min(ur, 96)
            p = exact_cam_pad(us_states[u_idx][1], us_states[u_idx][0], sj.lakitu_yaw)
        else:
            p = steer_yaw(sj, sj.yaw + 32768 + b_yaw_off, btn=0x2000, mag=b_mag)
        gj.step_game(p); pads.append(p)
        if sj.action == 0x00000479 and abs(sj.pos[1] - (-4407.0)) < 2.0:
            break
    return gj, sj, pads


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    hdr, fast_pads = jc.load_m64(SEED_M64)
    fast_len = len(fast_pads)

    gu = us_gen.create_game()
    su = jc.FastState(gu, jc.US)
    for f in range(123390):
        gu.step_game(us_pads[f])
    us_states = []
    for r in range(132):
        us_states.append((su.lakitu_yaw, us_pads[123390 + r]))
        gu.step_game(us_pads[123390 + r])

    b_obj11 = jc.JP["gObjectPool"] + 11 * 0x260
    gj, sj, pads_479 = build_corner_lock(jp_gen, us_pads, fast_pads, us_states)
    r0 = len(pads_479) - fast_len
    print(f"LOCKED 0x479 @r={r0}: pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) fy={sj.yaw} fv={sj.fvel:.2f} act=0x{sj.action:x}")
    snap_479 = jc.dump_mutable(jp_gen, gj)

    # First find WHICH blj_yaw/mag keeps Mario pinned to fv < -1500 AND print every frame!
    back0 = sj.yaw + 32768
    best_cfg = None
    for slide_w in (0, 1, 2, 3):
        for off in range(-1800, 1801, 200):
            for mag in (65.0, 85.0, 110.0):
                jc.restore_mutable(jp_gen, gj, snap_479)
                for _ in range(slide_w):
                    gj.step_game(steer_yaw(sj, back0 + off, btn=0x2000, mag=60.0))
                min_fv = sj.fvel
                for bt in range(40):
                    btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
                    gj.step_game(steer_yaw(sj, back0 + off, btn=btn, mag=mag))
                    if sj.fvel < min_fv:
                        min_fv = sj.fvel
                    if sj.pos[1] < -4420.0:
                        break
                if min_fv < -1000.0:
                    best_cfg = (slide_w, off, mag, min_fv)
                    break
            if best_cfg: break
        if best_cfg: break
    print(f"Found deep BLJ cfg: {best_cfg}", flush=True)
    slide_w, off, mag, _ = best_cfg

    # Trace EVERY frame of the BLJ ramp!
    jc.restore_mutable(jp_gen, gj, snap_479)
    bc = list(pads_479)
    for _ in range(slide_w):
        p = steer_yaw(sj, back0 + off, btn=0x2000, mag=60.0)
        gj.step_game(p); bc.append(p)

    # We can ALSO control WHEN fv hits -630 by holding Z (0x2000) for hold_f frames at fv~-1.5 BEFORE starting Z+A,
    # OR holding Z on 0x479 for 1-2 extra frames! Wait: while holding Z at fv=-1.5, does Mario stay pinned? Let's check!
    print("\n=== Tracing BLJ ramp ===")
    ramp_snaps = []
    for bt in range(36):
        ang11, vel11 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
        r_cur = len(bc) - fast_len
        print(f"  bt={bt:2d} r={r_cur:3d}: pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) fv={sj.fvel:8.2f} act=0x{sj.action:08x} obj11=({ang11:6.0f},{vel11:5.0f})")
        if sj.action == 0x00000479 and -1500.0 <= sj.fvel <= -350.0:
            ramp_snaps.append((bt, r_cur, sj.fvel, ang11, vel11, jc.dump_mutable(jp_gen, gj), list(bc)))
        btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
        p = steer_yaw(sj, back0 + off, btn=btn, mag=mag)
        gj.step_game(p); bc.append(p)
        if sj.pos[1] < -4420.0:
            break

    # Now test: can we DELAY the BLJ start by holding Z (0x2000) OR alternating small Z+A/idle OR holding Z at fv=-630
    # so that fv in [-700, -520] lands EXACTLY on r=203..206 (or r=299..302)??
    print("\n=== Testing exact-timed BLJ release into obj[11] at r=202..207 AND r=298..303! ===", flush=True)
    # Try holding Z (0x2000) for d_pre frames at the start (at fv~-7..-15) OR skipping Z+A every few frames to pace fv!
    for hold_pre in range(0, 120):
        jc.restore_mutable(jp_gen, gj, snap_479)
        bc = list(pads_479)
        ok = True
        for _ in range(slide_w):
            p = steer_yaw(sj, back0 + off, btn=0x2000, mag=60.0)
            gj.step_game(p); bc.append(p)
        for _ in range(hold_pre):
            # Hold gentle Z in corner so Mario stays in 0x479 or 0x0c000220? Check!
            p = steer_yaw(sj, back0 + off, btn=0x2000, mag=60.0)
            gj.step_game(p); bc.append(p)
            if sj.action != 0x00000479 or sj.pos[1] < -4410.0:
                ok = False; break
        if not ok:
            if hold_pre == 1:
                print(f"  Note: hold_pre=1 left 0x479 (act=0x{sj.action:x} pos={sj.pos})")
            break
        # Pump BLJ and test releasing at EVERY 0x479 frame where fv in [-950, -350] and r in [200..210] or [295..306]!
        for bt in range(40):
            r_cur = len(bc) - fast_len
            ang11, vel11 = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
            if sj.action == 0x00000479 and -950.0 <= sj.fvel <= -350.0 and (2500.0 <= ang11 <= 5600.0) and vel11 < -50.0:
                snap_rel = jc.dump_mutable(jp_gen, gj)
                for rm in range(5):
                    jc.restore_mutable(jp_gen, gj, snap_rel)
                    rc = list(bc)
                    # Release using US r=123..128!
                    max_vy = -999.0; max_y = -9999.0; lf = None; kb_seen = False
                    for rr in range(123, 132):
                        u_ly, up = us_states[min(rr, 130)]
                        if rm == 0:
                            p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
                        elif rm == 1:
                            p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
                            if sj.action == 0x0C400201 and sj.fvel > 250.0:
                                p = GamePad(0x8000, p.stick_x, p.stick_y)
                        elif rm == 2:
                            if rr == 123: p = steer_yaw(sj, back0 + 10000, btn=0x2000, mag=85.0)
                            elif rr == 124: p = steer_yaw(sj, back0 + 10000, btn=0x6000, mag=105.0)
                            elif sj.action == 0x0C400201 and sj.fvel > 250.0: p = GamePad(0x8000, 0, 0)
                            else: p = GamePad(0x2000, 0, 0)
                        elif rm == 3:
                            if rr == 123: p = steer_yaw(sj, back0 - 10000, btn=0x2000, mag=85.0)
                            elif rr == 124: p = steer_yaw(sj, back0 - 10000, btn=0x6000, mag=105.0)
                            elif sj.action == 0x0C400201 and sj.fvel > 250.0: p = GamePad(0x8000, 0, 0)
                            else: p = GamePad(0x2000, 0, 0)
                        else:
                            if rr == 123: p = GamePad(0x2000, 0, 0)
                            elif rr == 124: p = GamePad(0x6000, 0, 0)
                            elif sj.action == 0x0C400201 and sj.fvel > 250.0: p = GamePad(0x8000, 0, 0)
                            else: p = GamePad(0x2000, 0, 0)
                        gj.step_game(p); rc.append(p)
                        if sj.action == 0x010208B0 and sj.fvel > 250.0:
                            kb_seen = True
                        if sj.vel[1] > max_vy:
                            max_vy = sj.vel[1]
                            if max_vy > 100.0 and lf is None:
                                lf = len(rc) - 1
                        if sj.pos[1] > max_y:
                            max_y = sj.pos[1]
                    if kb_seen or max_vy > 100.0:
                        print(f"  *** ROCKET/KB!! hold_pre={hold_pre} r={r_cur} fv0={sj.fvel:.1f} rm={rm} kb={kb_seen} max_vy={max_vy:.2f} lf={lf} ***", flush=True)
                    if max_vy > 100.0:
                        for _ in range(70):
                            p = GamePad(0x8000, 0, 0); gj.step_game(p); rc.append(p)
                            if sj.pos[1] > max_y: max_y = sj.pos[1]
                        out_p = os.path.join(OUT_DIR, "TTC_rocket_launch_only.m64")
                        jc.save_m64(out_p, hdr, rc)
                        print(f"  *** SAVED ROCKET LAUNCH!! {out_p} len={len(rc)} launch_f={lf} peak_vy={max_vy:.2f} peak_y={max_y:.2f} ***", flush=True)
                        return
                jc.restore_mutable(jp_gen, gj, snap_rel)
            btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
            p = steer_yaw(sj, back0 + off, btn=btn, mag=mag)
            gj.step_game(p); bc.append(p)
            if sj.pos[1] < -4420.0:
                break


if __name__ == "__main__":
    main()
