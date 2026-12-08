#!/usr/bin/env python3
"""1T (nice -n 10) CHECK MULTI-STAGE ROCKET CHAIN FROM _fast1_rocket_launch.m64!
1. Check ALL 5 wall-kick timings (0..4f delay in ACT_AIR_HIT_WALL at f=146509..513) AND launch angles at f=146498
   for landing on ANY floor with fv > 150 -> DOUBLE JUMP #2 (vy > +90 u/f) -> y > -1500 -> S2 (+221) & S5 (+2193)!
2. Also inspect the exact trajectory of the f=146509 wall-kick (every frame + floor height underneath!)."""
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
    _, r_pads = jc.load_m64(p_r)

    gj = jp_gen.create_game(); sj = jc.FastState(gj, jc.JP)
    for f in range(146498):
        gj.step_game(r_pads[f])
    snap498 = jc.dump_mutable(jp_gen, gj)
    m_j = jc.JP["gMarioStates"]

    # 1. Print frame-by-frame of f=146509 wall-kick (k=0) with floor height underneath!
    for f in range(146498, 146509):
        gj.step_game(r_pads[f] if f < 146506 else GamePad(0, 0, 0))
    print("=== Trace of f=146509 wall-kick (holding A=0x8000 on f=146509) ===")
    for t in range(22):
        p = GamePad(0x8000, 0, 0) if (t == 0 or sj.action == 0x000008A7) else GamePad(0, 0, 0)
        gj.step_game(p)
        fl_h = struct.unpack_from("<f", gj.read_memory(m_j + 0x70, 4))[0]
        print(f"  t={t:2d} f={146509+t}: pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:7.1f}) flH={fl_h:7.1f} fv={sj.fvel:6.1f} vy={sj.vel[1]:6.1f} fy={sj.yaw:6d} act=0x{sj.action:08x}")

    # 2. Sweep launch stick at f=146498 (ACT_IDLE -> JUMP) + air steer + wall-kick delay (0..4f)
    #    looking for ANY grounded landing with fv > 120 -> DOUBLE JUMP #2 -> max_y!!
    print("\n=== Sweeping launch stick at f=146498 + wall-kick delay 0..4f for DOUBLE-JUMP #2!! ===")
    hits = []
    for sx0 in (-127, -60, 0, 39, 80, 127):
        for sy0 in (-127, -60, 0, 60, 107, 127):
            jc.restore_mutable(jp_gen, gj, snap498)
            gj.step_game(GamePad(0x8000, sx0, sy0))
            if sj.vel[1] < 100.0:
                continue
            # Fly until AIR_HIT_WALL (0x8a7) holding A (release A 2f before wall!)
            # First find when 0x8a7 occurs!
            sn_after0 = jc.dump_mutable(jp_gen, gj)
            for rel_a_t in (6, 8, 10, 12):
                for wk_delay in (0, 1, 2, 3, 4):
                    jc.restore_mutable(jp_gen, gj, sn_after0)
                    in_wall = 0; max_y = -9999.0; land_hit = None; dj_vy = 0.0
                    for t in range(1, 55):
                        if sj.action == 0x000008A7:
                            if in_wall == wk_delay:
                                p = GamePad(0x8000, 0, 0)
                            else:
                                p = GamePad(0, 0, 0)
                            in_wall += 1
                        elif sj.action in (0x04000470, 0x04000471, 0x04000472, 0x04000440, 0x0C400201) and sj.fvel > 120.0:
                            if land_hit is None:
                                land_hit = (t, round(sj.pos[0], 1), round(sj.pos[1], 1), round(sj.pos[2], 1), round(sj.fvel, 1), hex(sj.action))
                            p = GamePad(0x8000, 0, 0)
                        elif t < rel_a_t:
                            p = GamePad(0x8000, 0, 0)
                        else:
                            p = GamePad(0x8000 if (land_hit is not None and sj.vel[1] > 0) else 0, 0, 0)
                        gj.step_game(p)
                        if sj.pos[1] > max_y: max_y = sj.pos[1]
                        if land_hit is not None and sj.vel[1] > dj_vy: dj_vy = sj.vel[1]
                    if land_hit is not None or max_y > -2500.0:
                        hits.append((max_y, dj_vy, sx0, sy0, rel_a_t, wk_delay, land_hit))
    hits.sort(reverse=True)
    print(f"Found {len(hits)} high/double-jump hits! Top 15:")
    for h in hits[:15]:
        print(f"  max_y={h[0]:7.1f} dj_vy={h[1]:5.1f} s0=({h[2]:4d},{h[3]:4d}) relA={h[4]:2d} wkd={h[5]} land={h[6]}")


if __name__ == "__main__":
    main()
