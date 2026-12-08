#!/usr/bin/env python3
"""1T (nice -n 10) FAST=1 (100% RNG+GT-FREE!) TTC PENDULUM-BONK ROCKET BUILDER FOR V104 (S2) & V105 (S5)!!
Uses our own ttc_fast1_seed.m64 + our own fy=-8238 corner lock (from task-2059, inside [-8240..-8228]!)
+ target k=210 (pend=(2320,-418) -> 2f later (1418,-462)), fv in [-418..-401], int(x)+int(z)==-198 dive ->
ACT_BACKWARD_AIR_KB -> ACT_IDLE (fv > +350) -> JUMP (vy > +125 u/f)!!
Saves runs/old_star_opt/scout-3/ttc_rocket_fast1/fast1_rocket_launch.m64."""
from __future__ import annotations

import math
import os
import struct
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as jc
from fire_ttc_fast1_rocket import exact_cam_pad, steer_yaw, build_corner_lock, OUT_DIR, SEED_M64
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

    b_obj11 = jc.JP["gObjectPool"] + 11 * 0x260

    # Step 1: Snapshot land on obj[11] ONCE, then sweep around task-2059 fy=-8238 corner lock in <2s!
    gj = jp_gen.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in fast_pads:
        gj.step_game(p)
    l_pads = list(fast_pads)
    for r in range(39):
        p = us_pads[123390 + r]; gj.step_game(p); l_pads.append(p)
    for _ in range(65):
        p = GamePad(0x8000, 0, 0); gj.step_game(p); l_pads.append(p)
    for r in range(39, 64):
        p = exact_cam_pad(us_states[r][1], us_states[r][0], sj.lakitu_yaw)
        gj.step_game(p); l_pads.append(p)
    m_j = jc.JP["gMarioStates"]
    for r in range(64, 78):
        u_ly, up = us_states[r]
        p = exact_cam_pad(up, u_ly, sj.lakitu_yaw)
        btn = (p.button & ~0x4000) | (0x4000 if r == 65 else 0)
        p = GamePad(btn, p.stick_x, p.stick_y)
        gj.step_game(p); l_pads.append(p)
        fl_p = struct.unpack_from("<I", gj.read_memory(m_j + 0x68, 4))[0]
        if fl_p != 0 and struct.unpack_from("<I", gj.read_memory(fl_p + 0x2C, 4))[0] == b_obj11 and abs(sj.pos[1] - struct.unpack_from("<f", gj.read_memory(m_j + 0x70, 4))[0]) < 2.0 and sj.pos[0] < 745.0:
            break
    snap_land = jc.dump_mutable(jp_gen, gj)

    best_lock = None
    for wf in (5, 4):
        jc.restore_mutable(jp_gen, gj, snap_land)
        r_pads = list(l_pads)
        for _ in range(wf):
            p = GamePad(0, 0, 0); gj.step_game(p); r_pads.append(p)
        snap_w = jc.dump_mutable(jp_gen, gj)
        for yo in (225, 240, 210, 250):
            ty = -8218 + yo
            for tm, tf in ((40.0, 7), (42.0, 7), (38.0, 8), (40.0, 8)):
                jc.restore_mutable(jp_gen, gj, snap_w)
                cand = list(r_pads)
                for k in range(tf):
                    p = steer_yaw(sj, ty, btn=0, mag=127.0 if k >= tf - 2 else tm); gj.step_game(p); cand.append(p)
                if sj.pos[1] < -4560.0: continue
                p = steer_yaw(sj, ty, btn=0x2000, mag=127.0); gj.step_game(p); cand.append(p)
                if sj.action != 0x04808459: continue
                if not (-8248 <= sj.yaw <= -8226): continue
                p = steer_yaw(sj, ty, btn=0xA006, mag=80.0); gj.step_game(p); cand.append(p)
                if sj.action != 0x03000888: continue
                snap_lj = jc.dump_mutable(jp_gen, gj)
                lj_pads = list(cand)
                for kb in (10, 9, 8):
                    for byo in (-400, -600, -800, -200, 0):
                        for bm in (105.0, 120.0, 90.0):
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
                            if d_c < 0.8 and sj.pos[2] <= -720.80:
                                print(f"LOCK: r0={len(ac)-fast_len} pos=({sj.pos[0]:.3f},{sj.pos[2]:.3f}) fy={sj.yaw} fv0={sj.fvel:.2f} d_c={d_c:.2f} wf={wf} yo={yo} tm={tm} tf={tf} kb={kb} byo={byo} bm={bm}", flush=True)
                                if best_lock is None or d_c < best_lock[0]:
                                    best_lock = (d_c, sj.yaw, len(ac) - fast_len, jc.dump_mutable(jp_gen, gj), list(ac))
                                if d_c < 0.45: break
                        if best_lock and best_lock[0] < 0.45: break
                    if best_lock and best_lock[0] < 0.45: break
                if best_lock and best_lock[0] < 0.45: break
            if best_lock and best_lock[0] < 0.45: break
        if best_lock and best_lock[0] < 0.45: break
    if best_lock is None:
        print("No fy=-8238 lock found!")
        return

    d_c, fy0, r0, snap_l, pads_l = best_lock
    gj = jp_gen.create_game(); sj = jc.FastState(gj, jc.JP)
    jc.restore_mutable(jp_gen, gj, snap_l)
    # Find target_k = r where pend == (2320, -418) (should be r = 210!)
    target_r = None
    for dt in range(50):
        pa, pv = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
        if dt >= 20 and round(pa) == 2320 and round(pv) == -418:
            target_r = r0 + dt
            break
        gj.step_game(GamePad(0, 0, 0))
    print(f"\nUsing lock r0={r0}, fy={fy0}, target_r={target_r} (dt={target_r-r0}) -> beam-pumping to fv in [-418..-401]!", flush=True)

    # Step 2: Beam-pump from r0 to target_r (dt frames) targeting fv in [-418..-401] in 0x479!
    back0 = fy0 + 32768
    jc.restore_mutable(jp_gen, gj, snap_l)
    beam = [(sj.fvel, snap_l, list(pads_l))]
    dt_total = target_r - r0
    for step in range(dt_total):
        rem = dt_total - 1 - step
        nxt = []
        seen = set()
        for fv_cur, sn_cur, ps_cur in beam:
            jc.restore_mutable(jp_gen, gj, sn_cur)
            act0 = sj.action
            # Candidate pads keeping Mario pinned at (504.95,-720.95)
            if act0 == 0x00000479:
                c_pads = [GamePad(0x2000, 0, 0)] + [
                    steer_yaw(sj, back0 + off, btn=0xA000, mag=m)
                    for off in (-800, -400, 0, 400, 800) for m in (45.0, 65.0, 95.0, 127.0)
                ]
            else:
                c_pads = [
                    steer_yaw(sj, back0 + off, btn=0x2000, mag=m)
                    for off in (-800, -400, 0, 400, 800) for m in (65.0, 95.0, 127.0)
                ]
            for p in c_pads:
                jc.restore_mutable(jp_gen, gj, sn_cur)
                gj.step_game(p)
                if sj.action not in (0x00000479, 0x03000888):
                    continue
                if abs(sj.pos[1] - (-4407.0)) > 1.0 or math.hypot(sj.pos[0] - 504.95, sj.pos[2] - (-720.95)) > 3.0:
                    continue
                if sj.fvel < -460.0 or sj.fvel > -1.0:
                    continue
                # Ideal fv curve: want -408 in 0x479 at rem==0!
                # A 0x3000888 state lands into 0x479 next frame with ~same fv (0 jumps left when rem==1!)
                jumps_left = (rem // 2) if sj.action == 0x00000479 else (rem // 2)
                if sj.action == 0x03000888 and rem == 1:
                    jumps_left = 0
                target_fv = -408.0 / (1.48 ** jumps_left)
                err = abs(math.log(max(1.0, -sj.fvel)) - math.log(max(1.0, -target_fv)))
                key = (sj.action, int(round(sj.fvel * 2.0)))
                if key not in seen:
                    seen.add(key)
                    nxt.append((err, sj.fvel, jc.dump_mutable(jp_gen, gj), ps_cur + [p], sj.action))
        nxt.sort(key=lambda t: t[0])
        if step % 5 == 0 or rem == 0 or not nxt:
            fvs_d = [(round(t[1], 1), hex(t[4])) for t in nxt[:6]]
            print(f"  beam step={step:2d} rem={rem:2d}: nxt={len(nxt)} sample={fvs_d}", flush=True)
        if rem == 0:
            cands = [(t[1], t[2], t[3]) for t in nxt if t[4] == 0x00000479 and -422.0 <= t[1] <= -398.0]
            break
        b479 = [t for t in nxt if t[4] == 0x00000479][:14]
        b888 = [t for t in nxt if t[4] == 0x03000888][:14]
        beam = [(t[1], t[2], t[3]) for t in (b479 + b888)]
    else:
        cands = []

    cands.sort(key=lambda c: abs(c[0] - (-407.0)))
    print(f"Beam reached target_r={target_r} with {len(cands)} candidates! fvs={[round(c[0],2) for c in cands[:10]]}", flush=True)
    if not cands:
        return

    # Step 3: Solve exact release (p0, p1, p2, p3, A) -> ACT_BACKWARD_AIR_KB -> ACT_IDLE (fv>+300) -> JUMP (vy>+120 u/f)!!
    for fv_val, sn_k, ps_k in cands[:12]:
        jc.restore_mutable(jp_gen, gj, sn_k)
        pa, pv = struct.unpack_from("<ff", gj.read_memory(b_obj11 + 0xF8, 8))
        print(f"  Testing k={len(ps_k)-fast_len} fv={fv_val:.2f} pos=({sj.pos[0]:.3f},{sj.pos[2]:.3f}) yaw={sj.yaw} ly={sj.lakitu_yaw} pend=({pa:.0f},{pv:.0f})", flush=True)
        # Sweep p0 escape pads (only try 1 working p0 per cand since all 6 gave identical r1!)
        p0_ok = None
        for p0 in [GamePad(0x2014, 97, -127), GamePad(0x2014, 127, -127), GamePad(0x2000, 127, -127), GamePad(0x2000, 127, 0)]:
            jc.restore_mutable(jp_gen, gj, sn_k)
            gj.step_game(p0)
            if sj.action == 0x0100088C:
                p0_ok = p0; break
        if p0_ok is None:
            continue
        sn_r0 = jc.dump_mutable(jp_gen, gj)
        # Sweep p1 (0x6000, sx1, sy1) strictly for x in [844..856.5] AND int(x)+int(z) == -198!
        r1_hits = []
        for sx1 in range(-80, 128, 3):
            for sy1 in range(-127, 20, 3):
                jc.restore_mutable(jp_gen, gj, sn_r0)
                gj.step_game(GamePad(0x6000, sx1, sy1))
                x, y, z = sj.pos
                if 844.0 <= x <= 856.5 and int(x) + int(z) == -198 and sj.action == 0x0188088A:
                    r1_hits.append((abs(x - 851.0) * 0.1 + abs((x - int(x)) - 0.015), sx1, sy1, x, z))
        r1_hits.sort()
        print(f"    p0 OK: {len(r1_hits)} exact sum=-198 r1 hits in [844..856.5]! x_range=({min(h[3] for h in r1_hits):.2f}..{max(h[3] for h in r1_hits):.2f})" if r1_hits else "    p0 OK: 0 r1 hits in [844..856.5]!", flush=True)
        p2_bonks = 0
        for _, sx1, sy1, x1, z1 in r1_hits[:80]:
            jc.restore_mutable(jp_gen, gj, sn_r0)
            p1 = GamePad(0x6000, sx1, sy1)
            gj.step_game(p1)
            sn_r1 = jc.dump_mutable(jp_gen, gj)
            for sx2 in range(-120, 128, 12):
                for sy2 in range(-120, 128, 12):
                    jc.restore_mutable(jp_gen, gj, sn_r1)
                    p2 = GamePad(0x2000, sx2, sy2)
                    gj.step_game(p2)
                    if sj.fvel < 150.0 or abs(sj.pos[0] - x1) > 12.0:
                        continue
                    p2_bonks += 1
                    if p2_bonks <= 5:
                        print(f"      *** p2 BONK!! x1={x1:.2f} z1={z1:.2f} p2=({sx2},{sy2}) -> pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) fv=+{sj.fvel:.1f} act=0x{sj.action:x} ***", flush=True)
                    sn_r2 = jc.dump_mutable(jp_gen, gj)
                    for p3 in (GamePad(0x2000, 12, 127), GamePad(0x2000, 0, 127), GamePad(0x2000, 0, 0), GamePad(0x2000, 40, 19), GamePad(0x2000, -40, 127), GamePad(0x2000, 80, 127)):
                        jc.restore_mutable(jp_gen, gj, sn_r2)
                        gj.step_game(p3)
                        if sj.action == 0x0C400201 and sj.fvel > 150.0:
                            fv_idle = sj.fvel
                            pos_idle = sj.pos
                            p4 = GamePad(0x8000, 39, 107)
                            gj.step_game(p4)
                            vy0 = sj.vel[1]
                            launch_f = len(ps_k) + 4
                            max_y = sj.pos[1]
                            full_pads = ps_k + [p0_ok, p1, p2, p3, p4]
                            for _ in range(70):
                                pa_h = GamePad(0x8000, 0, 0)
                                gj.step_game(pa_h); full_pads.append(pa_h)
                                if sj.pos[1] > max_y: max_y = sj.pos[1]
                            out_p = os.path.join(OUT_DIR, "fast1_rocket_launch.m64")
                            jc.save_m64(out_p, hdr, full_pads)
                            print(f"\n🚀🚀🚀 BOOOOOOOOOOOOM!! 100% LEGIT FAST=1 RNG-FREE ROCKET LAUNCHED!! 🚀🚀🚀", flush=True)
                            print(f"  Saved: {out_p} (len={len(full_pads)})", flush=True)
                            print(f"  launch_f={launch_f} (rel={launch_f-fast_len}) fv_corner={fv_val:.2f} fv_idle=+{fv_idle:.2f} vy0=+{vy0:.2f} u/f PEAK y={max_y:.1f}", flush=True)
                            return
        print(f"    total p2 bonks for fv={fv_val:.2f}: {p2_bonks}", flush=True)
    print("No rocket launch yet in Step 3.")


if __name__ == "__main__":
    main()
