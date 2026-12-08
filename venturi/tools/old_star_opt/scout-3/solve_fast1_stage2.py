#!/usr/bin/env python3
"""1T (nice -n 10) EXPLODE UP THE TTC TOWER ON FAST=1 (100% RNG-FREE!) VIA MULTI-STAGE DOUBLE-JUMP / WALL-KICK CHAIN!!
From _fast1_rocket_launch.m64 f=146498 (ACT_IDLE fv=+377.5):
- Jump #1 (relA=6..10) -> lands at (-1143, -3492, 828) in ACT_JUMP_LAND (fv=+290.0) OR hits wall at (-1596, -3038, 1275)!
- On ACT_JUMP_LAND (fv=+290.0), aim stick AWAY from the outer wall (sweep all 16 directions!) ->
  DOUBLE-JUMP #2 (vy=+120.5 u/f, fv=+232!) -> rockets +1,815u straight up to y ~ -1,677 ->
  Stage 3 wall-kick / landing -> TRIPLE JUMP -> y = +221 (V104 S2!) & y = +2,193 (V105 S5!)!!"""
from __future__ import annotations

import math
import os
import struct
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    p_r = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket/_fast1_rocket_launch.m64")
    hdr, r_pads = jc.load_m64(p_r)

    gj = jp_gen.create_game(); sj = jc.FastState(gj, jc.JP)
    for f in range(146498):
        gj.step_game(r_pads[f])
    # Jump #1 with s0=(-60,-60), relA=6 -> lands at t=10 (-1143.1, -3492.0, 827.9) fv=290.0 act=0x4000470!
    base_p = list(r_pads[:146498])
    p0 = GamePad(0x8000, -60, -60); gj.step_game(p0); base_p.append(p0)
    for t in range(1, 10):
        p = GamePad(0x8000 if t < 6 else 0, 0, 0); gj.step_game(p); base_p.append(p)
    print(f"LAND #1 @f={len(base_p)}: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} fy={sj.yaw} ly={sj.lakitu_yaw} act=0x{sj.action:08x}")
    snap_land1 = jc.dump_mutable(jp_gen, gj)

    # Sweep 0..3 wait frames in 0x4000470 (turning Mario!) + all 32 stick directions for DOUBLE-JUMP #2!!
    best = []
    for wait_g in (0, 1, 2, 3):
        for ang_i in range(0, 32):
            ang = ang_i * (2 * math.pi / 32.0)
            sx = max(-127, min(127, int(round(127 * math.sin(ang)))))
            sy = max(-127, min(127, int(round(-127 * math.cos(ang)))))
            jc.restore_mutable(jp_gen, gj, snap_land1)
            ok = True
            for _ in range(wait_g):
                gj.step_game(GamePad(0, sx, sy))
                if sj.fvel < 120.0: ok = False; break
            if not ok: continue
            gj.step_game(GamePad(0x8000, sx, sy))
            vy2 = sj.vel[1]; fv2 = sj.fvel; fy2 = sj.yaw; act2 = sj.action
            if vy2 < 70.0: continue
            max_y = sj.pos[1]; top_st = None; land2 = None
            for t in range(1, 45):
                # Hold A for full double-jump height; if AIR_HIT_WALL -> wall-kick!
                if sj.action == 0x000008A7:
                    gj.step_game(GamePad(0x8000, 0, 0))
                elif sj.action in (0x04000470, 0x04000471, 0x04000472, 0x04000440, 0x0C400201) and sj.fvel > 80.0:
                    if land2 is None:
                        land2 = (t, round(sj.pos[0], 1), round(sj.pos[1], 1), round(sj.pos[2], 1), round(sj.fvel, 1), hex(sj.action))
                    gj.step_game(GamePad(0x8000, 0, 0))
                else:
                    gj.step_game(GamePad(0x8000 if sj.vel[1] > 0 else 0, 0, 0))
                if sj.pos[1] > max_y:
                    max_y = sj.pos[1]
                    top_st = (t, round(sj.pos[0], 1), round(sj.pos[1], 1), round(sj.pos[2], 1), round(sj.fvel, 1), hex(sj.action))
            best.append((max_y, wait_g, sx, sy, round(vy2, 1), round(fv2, 1), fy2, hex(act2), top_st, land2))
    best.sort(reverse=True)
    print("\n=== TOP 15 STAGE-2 DOUBLE-JUMP LAUNCHES ON FAST=1!! ===")
    for b in best[:15]:
        print(f"  max_y={b[0]:7.1f} wg={b[1]} s=({b[2]:4d},{b[3]:4d}) vy2={b[4]:5.1f} fv2={b[5]:5.1f} fy2={b[6]:6d} act2={b[7]} top={b[8]} land2={b[9]}")

    # Save top high-apex seed for inspection!
    if best and best[0][0] > -2500.0:
        _, wg, sx, sy, _, _, _, _, _, _ = best[0]
        jc.restore_mutable(jp_gen, gj, snap_land1)
        out = list(base_p)
        for _ in range(wg):
            p = GamePad(0, sx, sy); gj.step_game(p); out.append(p)
        p = GamePad(0x8000, sx, sy); gj.step_game(p); out.append(p)
        for t in range(1, 35):
            if sj.action == 0x000008A7:
                p = GamePad(0x8000, 0, 0)
            elif sj.action in (0x04000470, 0x04000471, 0x04000472, 0x04000440, 0x0C400201) and sj.fvel > 80.0:
                p = GamePad(0x8000, 0, 0)
            else:
                p = GamePad(0x8000 if sj.vel[1] > 0 else 0, 0, 0)
            gj.step_game(p); out.append(p)
        out_p = os.path.join(BASE, "runs/old_star_opt/scout-3/ttc_rocket_fast1/fast1_stage2_apex.m64")
        os.makedirs(os.path.dirname(out_p), exist_ok=True)
        jc.save_m64(out_p, hdr, out)
        print(f"\nSaved Stage-2 apex seed: {out_p} (len={len(out)}, peak_y={best[0][0]:.1f})")


if __name__ == "__main__":
    main()
