#!/usr/bin/env python3
"""1T (nice -n 10) FAST=1 (100% RNG+GT-FREE!) ROCKET LAUNCH AT THE FAST=1 k=210 SWEET SPOT!!
Target physics:
- Corner lock at (504.97..505.00, -4407.00, -720.80..-721.00) with fy in [-8360..-8275]
- Reach r = 210 (pend = (2320, -418) -> 2f later r = 212 pend = (1418, -462)) with fv in [-420..-395]
- Release -> bonk obj[11] -> ACT_BACKWARD_AIR_KB -> ACT_IDLE (fv > +350) -> JUMP (vy > +125 u/f)!!
Then save runs/old_star_opt/scout-3/ttc_rocket_fast1/fast1_rocket_apex.m64 so we immediately solve
BOTH V104 (TTC:S2) AND V105 (TTC:S5) from the rocket apex!!"""
from __future__ import annotations

import math
import os
import struct
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as jc
from fire_ttc_fast1_rocket import exact_cam_pad, steer_yaw, OUT_DIR, SEED_M64
from sm64_binds import SM64GameGenerator, GamePad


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

    gj = jp_gen.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in fast_pads:
        gj.step_game(p)
    pads = list(fast_pads)
    for r in range(39):
        p = us_pads[123390 + r]; gj.step_game(p); pads.append(p)
    for _ in range(65):
        p = GamePad(0x8000, 0, 0); gj.step_game(p); pads.append(p)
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
        if fl_p != 0 and struct.unpack_from("<I", gj.read_memory(fl_p + 0x2C, 4))[0] == b_obj11 and abs(sj.pos[1] - struct.unpack_from("<f", gj.read_memory(m_j + 0x70, 4))[0]) < 2.0 and sj.pos[0] < 745.0:
            break
    snap_land = jc.dump_mutable(jp_gen, gj)
    l_pads = list(pads)

    # Step 1: Find a clean corner lock at (504.90..505.00, -4407.0, -720.80..-721.00) with fy in [-8360..-8275]!
    locks = []
    for wf in (4, 5, 3):
        jc.restore_mutable(jp_gen, gj, snap_land)
        r_pads = list(l_pads)
        for _ in range(wf):
            p = GamePad(0, 0, 0); gj.step_game(p); r_pads.append(p)
        snap_w = jc.dump_mutable(jp_gen, gj)
        for yoff in range(80, 210, 15):  # targets fy in [-8360..-8275]!
            ty = -8218 + yoff
            for tm in (38.0, 42.0, 46.0):
                for tf in (7, 8):
                    jc.restore_mutable(jp_gen, gj, snap_w)
                    cand = list(r_pads)
                    for k in range(tf):
                        p = steer_yaw(sj, ty, btn=0, mag=127.0 if k >= tf - 2 else tm)
                        gj.step_game(p); cand.append(p)
                    if sj.pos[1] < -4560.0: continue
                    p = steer_yaw(sj, ty, btn=0x2000, mag=127.0); gj.step_game(p); cand.append(p)
                    if sj.action != 0x04808459: continue
                    if not (-8365 <= sj.yaw <= -8270): continue
                    p = steer_yaw(sj, ty, btn=0xA006, mag=80.0); gj.step_game(p); cand.append(p)
                    if sj.action != 0x03000888: continue
                    snap_lj = jc.dump_mutable(jp_gen, gj)
                    lj_pads = list(cand)
                    for kb in (7, 8, 9, 10):
                        for byo in (-600, -400, -200, 0):
                            for bm in (95.0, 105.0, 115.0):
                                jc.restore_mutable(jp_gen, gj, snap_lj)
                                ac = list(lj_pads)
                                ok479 = False
                                for ur in range(80, 114):
                                    p = exact_cam_pad(us_states[min(ur, 96)][1], us_states[min(ur, 96)][0], sj.lakitu_yaw) if (ur - 80) < kb else steer_yaw(sj, sj.yaw + 32768 + byo, btn=0x2000, mag=bm)
                                    gj.step_game(p); ac.append(p)
                                    if sj.action == 0x00000479 and abs(sj.pos[1] - (-4407.0)) < 2.0:
                                        ok479 = True; break
                                    if sj.pos[1] < -4520.0: break
                                if not ok479: continue
                                d_c = math.hypot(sj.pos[0] - 504.95, sj.pos[2] - (-720.95))
                                r0 = len(ac) - fast_len
                                if d_c < 0.8 and r0 <= 186:
                                    print(f"*** LOCK[-8360..-8270] r0={r0} pos=({sj.pos[0]:.3f},{sj.pos[2]:.3f}) fy={sj.yaw} fv0={sj.fvel:.2f} wf={wf} yo={yoff} tm={tm} tf={tf} kb={kb} ***", flush=True)
                                    locks.append((r0, sj.pos[0], sj.pos[2], sj.yaw, jc.dump_mutable(jp_gen, gj), list(ac)))
                                    if len(locks) >= 6: break
                            if len(locks) >= 6: break
                        if len(locks) >= 6: break
                if len(locks) >= 6: break
            if len(locks) >= 6: break
        if len(locks) >= 6: break

    print(f"\nFound {len(locks)} locks in fy=[-8365..-8270]! Pumping to r=209..211, fv=[-430..-390]...", flush=True)
    # Step 2: Pump each lock to r = 209, 210, 211 (pend=(2738,-396)/(2320,-418)/(1880,-440)) with fv in [-430..-390]!
    # Remember: 0..4 hold frames (GamePad(0x2000,0,0)) + mag control dials BOTH r=210 AND fv=-408 EXACTLY!!
    rel_cands = {}
    for idx, (r0, x0, z0, fy0, snap_l, ac) in enumerate(locks):
        back0 = fy0 + 32768
        for zh_lim in (0, 1, 2):
            for off_b in (-800, -600, -400, -200, 0):
                for mlj, mld in ((65.0, 65.0), (85.0, 65.0), (105.0, 65.0), (127.0, 65.0), (85.0, 85.0), (110.0, 110.0), (127.0, 127.0)):
                    for sk in (-1, 4, 8, 12, 16, 20):
                        jc.restore_mutable(jp_gen, gj, snap_l)
                        bc = list(ac); zh = 0
                        for bt in range(36):
                            r_cur = len(bc) - fast_len
                            if r_cur > 212: break
                            if sj.action not in (0x00000479, 0x03000888) or abs(sj.pos[0] - x0) > 3.0:
                                break
                            if sj.action == 0x00000479 and 209 <= r_cur <= 211 and -430.0 <= sj.fvel <= -390.0:
                                key = (idx, r_cur, int(round(sj.fvel / 2.0)))
                                if key not in rel_cands:
                                    rel_cands[key] = (idx, r_cur, sj.fvel, fy0, jc.dump_mutable(jp_gen, gj), list(bc))
                            if sj.action == 0x03000888:
                                p = steer_yaw(sj, back0 + off_b, btn=0x2000, mag=mlj); zh = 0
                            else:
                                if (bt == sk) or (sj.fvel < -2.0 and zh < zh_lim):
                                    p = GamePad(0x2000, 0, 0); zh += 1
                                else:
                                    p = steer_yaw(sj, back0 + off_b, btn=0xA000, mag=mld); zh = 0
                            gj.step_game(p); bc.append(p)
    print(f"Collected {len(rel_cands)} (r=209..211, fv=-430..-390) release candidates!", flush=True)
    for k in sorted(rel_cands.keys())[:12]:
        idx, r_cur, fv_r, fy0, _, _ = rel_cands[k]
        print(f"  cand: lock={idx} r={r_cur} fv={fv_r:.1f} fy={fy0}")

    # Step 3: Solve exact release pads (r0, r1, r2, r3, A) -> ACT_BACKWARD_AIR_KB -> ACT_IDLE (fv > +330) -> JUMP (vy > +120 u/f)!!
    for k in sorted(rel_cands.keys()):
        idx, r_cur, fv_r, fy0, snap_r, bc = rel_cands[k]
        back0 = fy0 + 32768
        # Sweep r0 (escape), r1 (dive/steer), r2 (air steer into obj[11])!
        for r0_btn in (0x2000, 0x0000):
            for r0_ang in (back0, back0 + 8192, back0 - 8192, back0 + 16384):
                jc.restore_mutable(jp_gen, gj, snap_r)
                p0 = steer_yaw(sj, r0_ang, btn=r0_btn, mag=100.0)
                gj.step_game(p0)
                if sj.action != 0x0100088C:
                    continue
                s1 = jc.dump_mutable(jp_gen, gj)
                for r1_btn in (0x6000, 0x4000, 0x2000, 0x0000):
                    for r1_ang in (back0, back0 + 12000, back0 - 12000, fy0):
                        jc.restore_mutable(jp_gen, gj, s1)
                        p1 = steer_yaw(sj, r1_ang, btn=r1_btn, mag=105.0)
                        gj.step_game(p1)
                        s2 = jc.dump_mutable(jp_gen, gj)
                        for r2_pad in (GamePad(0x2000, 0, 127), GamePad(0x2000, 0, 0), GamePad(0, 0, 0), GamePad(0x6000, 0, 0)):
                            jc.restore_mutable(jp_gen, gj, s2)
                            gj.step_game(r2_pad)
                            # Check if bonked obj[11] (ACT_BACKWARD_AIR_KB, fv > 250) on r2 or r3!
                            rc = list(bc) + [p0, p1, r2_pad]
                            kb_ok = (sj.action == 0x010208B0 and sj.fvel > 250.0)
                            idle_ok = False; max_vy = -999.0; lf = None
                            for si in range(6):
                                if sj.action in (0x0C400201, 0x04000440, 0x04000472, 0x04000471) and sj.fvel > 250.0:
                                    idle_ok = True
                                    p = GamePad(0x8000, 0, 0)
                                elif kb_ok:
                                    p = GamePad(0x2000, 0, 127)
                                else:
                                    p = GamePad(0x2000, 0, 0)
                                gj.step_game(p); rc.append(p)
                                if sj.action == 0x010208B0 and sj.fvel > 250.0:
                                    kb_ok = True
                                if sj.vel[1] > max_vy:
                                    max_vy = sj.vel[1]
                                    if max_vy > 110.0 and lf is None: lf = len(rc) - 1
                            if kb_ok or idle_ok or max_vy > 110.0:
                                print(f"  *** HIT!! lock={idx} r={r_cur} fv={fv_r:.1f} fy={fy0} kb={kb_ok} idle={idle_ok} max_vy={max_vy:.2f} lf={lf} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) ***", flush=True)
                            if max_vy > 120.0:
                                max_y = sj.pos[1]
                                for _ in range(70):
                                    p = GamePad(0x8000, 0, 0); gj.step_game(p); rc.append(p)
                                    if sj.pos[1] > max_y: max_y = sj.pos[1]
                                out_p = os.path.join(OUT_DIR, "fast1_rocket_apex.m64")
                                jc.save_m64(out_p, hdr, rc)
                                print(f"\n🚀🚀🚀 BOOM!! FAST=1 ROCKET LAUNCHED AT k={r_cur}!! {out_p} len={len(rc)} launch_f={lf} peak_vy={max_vy:.2f} peak_y={max_y:.2f} 🚀🚀🚀", flush=True)
                                return
    print("Done.")


if __name__ == "__main__":
    main()
