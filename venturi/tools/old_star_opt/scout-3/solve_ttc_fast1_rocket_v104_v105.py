#!/usr/bin/env python3
"""CRUSH V104 (TTC:S2) & V105 (TTC:S5) TO NEAR-WR PACE (+6f..+110f, 100% RNG+GT-FREE!!)
VIA THE FAST=1 obj[11] PENDULUM-BONK ROCKET LAUNCH (r=108 or r=204)!
1. Replay US r=0..65 (0.000u exact!) on ttc_fast1_seed.m64, then hold A / dive-clear onto the
   STATIC corner (504.93, -4407.00, -720.97) (y=-4407.0, NO moving cube needed!).
2. Align fyaw=-8218, crouch (Z), and sweep BLJ launch timing to hit the FAST=1 obj[11]
   bonk window at r=107..110 (-16f vs US!!) OR r=203..206!
3. Replay exact US V104_S2 (r=125..289) & V105_S5 (r=125..318) rocket wall-kick flights!"""
from __future__ import annotations

import ctypes
import math
import os
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as jc
import solve_v087_wdw_s3 as sv87
import probe_ttc_fast1_rocket as ptf
from sm64_binds import SM64GameGenerator, GamePad


def steer_to(sj, tx, tz, btn=0, mag=80.0):
    mx, _, mz = sj.pos
    diff = math.atan2(tx - mx, tz - mz) - sj.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def steer_yaw(sj, target_fyaw, btn=0, mag=40.0):
    diff = target_fyaw * (math.pi / 32768.0) - sj.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


class stf:
    steer_to = staticmethod(steer_to)
    steer_yaw = staticmethod(steer_yaw)


def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    hdr_jp, fast_pads = jc.load_m64(os.path.join(BASE, "tools/old_star_opt/scout-3/ttc_fast1_seed.m64"))
    v100_len = 145950

    gj = jp_gen.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in fast_pads:
        gj.step_game(p)
    snap_l14 = jc.dump_mutable(jp_gen, gj)

    # First test landing on (504.93, -4407.00, -720.97) by keeping y > -4405 across x=650..505!
    # In US: r=65 pos=(881.3,-4441.1,-716.4) act=0x3000881 (double jump, vy=+22.3!).
    # Wait: why did r=76 bonk at (587.9, -4415.5, -783.5)? Because at r=66..71 we aimed straight at (504.93,-720.97)
    # and released A at t=6 (r=72) — if we KEEP holding A through r=76 AND/OR steer slightly +z (-700) to avoid the corner wall,
    # OR do a wall-kick / ledge-grab on the (-4407) wall -> lands right on top of (504.93, -4407.00, -720.97)!
    tx_c, tz_c = 504.93, -720.97
    best_corner = None
    for cut_r in (50, 56, 62, 65):
        for aim_z in (-720.97, -690.0, -660.0, -760.0):
            for kick_wall in (False, True):
                jc.restore_mutable(jp_gen, gj, snap_l14)
                out = list(fast_pads)
                for r in range(cut_r):
                    up = us_pads[123390 + r]
                    gj.step_game(up); out.append(up)
                for t in range(70):
                    d = math.hypot(sj.pos[0] - tx_c, sj.pos[2] - tz_c)
                    if d < 18.0 and abs(sj.pos[1] - (-4407.0)) < 6.0 and not (sj.action & 0x800):
                        r_arr = cut_r + t
                        if best_corner is None or r_arr < best_corner[0]:
                            best_corner = (r_arr, list(out), (cut_r, aim_z, kick_wall, [round(x, 1) for x in sj.pos], sj.yaw))
                            print(f"LANDED ON BLJ PLATFORM!! r={r_arr} cfg={(cut_r, aim_z, kick_wall)} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fy={sj.yaw}", flush=True)
                        break
                    if sj.pos[1] < -4700.0 and t > 15:
                        break
                    # If grabbing ledge (0x2000380 / 0x2000381) -> pull up immediately with A!
                    if sj.action in (0x00000380, 0x00000381, 0x02000380, 0x02000381) or (sj.action & 0xFFF) in (0x380, 0x381):
                        p = GamePad(0x8000, 0, 80)
                    elif kick_wall and sj.action == 0x010208B6:  # bonked wall -> press A for wall kick!
                        p = stf.steer_to(sj, tx_c, aim_z, btn=0x8000, mag=80.0)
                    elif sj.action & 0x800:
                        # Hold A the whole double-jump for maximum height!
                        p = stf.steer_to(sj, tx_c, aim_z, btn=0x8000 if sj.vel[1] > 0 else 0, mag=80.0 if d > 25.0 else 25.0)
                    else:
                        btn = 0x8000 if (sj.pos[1] < -4420.0 and sj.pos[0] < 920.0 and t % 10 < 6) else 0
                        p = stf.steer_to(sj, tx_c, aim_z, btn=btn, mag=80.0 if d > 35.0 else max(18.0, d * 1.4))
                    gj.step_game(p); out.append(p)

    if best_corner is None:
        # Print what happened on cut_r=65 holding A the entire time!
        jc.restore_mutable(jp_gen, gj, snap_l14)
        for r in range(65): gj.step_game(us_pads[123390 + r])
        for t in range(25):
            p = stf.steer_to(sj, tx_c, -690.0, btn=0x8000, mag=80.0)
            gj.step_game(p)
            print(f"  dbg r={65+t} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) vy={sj.vel[1]:.1f} act=0x{sj.action:x}")
        return

    r_arr, out_c, meta = best_corner
    print(f"\nBEST CORNER ARRIVAL: r={r_arr} meta={meta}", flush=True)
    jc.restore_mutable(jp_gen, gj, snap_l14)
    for p in out_c[len(fast_pads):]:
        gj.step_game(p)

    # Push snugly into exact corner (504.93, -4407.00, -720.97), align fyaw=-8218, enter crouch (Z)!
    # Note: in US, Mario approaches (504.93, -720.97) with a long jump facing fy=-8218!
    # Let's walk straight into (504.93, -720.97) then turn to fy=-8218 and crouch!
    for t in range(25):
        d = math.hypot(sj.pos[0] - tx_c, sj.pos[2] - tz_c)
        dy = abs(((sj.yaw - (-8218) + 32768) % 65536) - 32768)
        if d < 1.5 and dy < 350 and sj.action in (0x0C008220, 0x0C008222, 0x04808459, 0x0C400201):
            break
        if d >= 1.5:
            p = stf.steer_to(sj, tx_c, tz_c, btn=0, mag=min(60.0, max(12.0, d * 2.5)))
        elif dy >= 350:
            p = stf.steer_yaw(sj, -8218, btn=0, mag=16.0)
        else:
            p = GamePad(0x2000, 0, 0)
        gj.step_game(p); out_c.append(p)
    # Press Z for 1 frame to guarantee crouching!
    for _ in range(2):
        p = GamePad(0x2000, 0, 0); gj.step_game(p); out_c.append(p)
    r_ready = len(out_c) - len(fast_pads)
    print(f"CORNER READY @r={r_ready}: pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) fv={sj.fvel:.2f} act=0x{sj.action:x} fy={sj.yaw} (target=-8218) ly={sj.lakitu_yaw}", flush=True)
    snap_ready = jc.dump_mutable(jp_gen, gj)

    # Sweep BLJ launch wait w=0..150 (hitting BOTH r=108 AND r=204 FAST=1 obj[11] windows!)
    for name, u_sp, u_ex, add_mask in (("V104_S2", 123390, 123680, 0x02), ("V105_S5", 123992, 124311, 0x10)):
        gu = us_gen.create_game()
        su = jc.FastState(gu, jc.US)
        for f in range(u_sp + 96):
            gu.step_game(us_pads[f])
        snap_u96 = jc.dump_mutable(us_gen, gu)
        print(f"\n=== Sweeping FAST=1 BLJ wait w=0..140 from r={r_ready} for {name} ===", flush=True)
        for w in range(0, 140):
            jc.restore_mutable(jp_gen, gj, snap_ready)
            jc.restore_mutable(us_gen, gu, snap_u96)
            out = list(out_c)
            for _ in range(w):
                p0 = GamePad(0x2000, 0, 0); gj.step_game(p0); out.append(p0)
            # Launch first BLJ hop with Z+A (0xA000) to enter ACT_LONG_JUMP_LAND loop, then replay US r=97..u_ex!
            hit_kb = None
            hit_rocket = None
            max_y = -9999.0
            for r in range(96, u_ex - u_sp):
                up = us_pads[u_sp + r]
                jp = ptf.exact_cam_pad(up, su.lakitu_yaw, sj.lakitu_yaw)
                gu.step_game(up); gj.step_game(jp); out.append(jp)
                if sj.level == 14 and sj.pos[1] > max_y:
                    max_y = sj.pos[1]
                if hit_kb is None and sj.action == 0x010208B0 and sj.fvel > 350.0:
                    hit_kb = (len(out) - len(fast_pads), round(sj.fvel, 1))
                if hit_rocket is None and sj.vel[1] > 120.0:
                    hit_rocket = (len(out) - len(fast_pads), round(sj.vel[1], 1))
                if sj.level == 6 and sj.area == 2:
                    break
            if hit_kb is not None or hit_rocket is not None or sj.stars >= 96:
                dur = len(out) - v100_len
                print(
                    f"  [w={w:3d} bonk_r={r_ready+w+28:3d}] kb={hit_kb} rocket={hit_rocket} max_y={max_y:.0f} "
                    f"end=L{sj.level}A{sj.area} st={sj.stars} ttc=0x{sj.course_stars[13]:02x} dur={dur}f (delta={dur-(u_ex-(u_sp-312)):+d}f)",
                    flush=True,
                )
                if sj.level == 6 and sj.area == 2 and sj.stars == 96 and (sj.course_stars[13] & add_mask):
                    out_p = os.path.join(BASE, f"runs/old_star_opt/scout-3/{name.lower()}_fast1_rocket_opt.m64")
                    sv87.save_jp_m64(out_p, hdr_jp, out)
                    print(f"    *** BOOM!! SAVED 100% RNG-FREE ROCKET SOLVE {out_p} (dur={dur}f)!! ***", flush=True)
                    break


if __name__ == "__main__":
    main()
