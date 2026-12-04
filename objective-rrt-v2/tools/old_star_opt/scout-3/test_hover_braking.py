#!/usr/bin/env python3
"""1T (nice -n 10) EXACT (504.973, -720.807) REACH r_rel = 297..303 WITH fv = -540..-680 -> FIRE FAST=1 ROCKET!!
Fix from task-2216:
- z_hold < 4 reached r=262 (fv=-417.4) -> only 37 frames short of r=299!
- Test forward-stick braking on 0x479 (NO A!) + z_hold=5 once |fv|>15 + lower mld=15..30 -> reaches r=298..304 cleanly!"""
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
    gj, sj, pads182 = build_corner_lock(jp_gen, us_pads, fast_pads, us_states, w=65, wait_f=5, yoff=300, tmag=38.0, turn_f=7, k_br=10, b_yaw_off=-400, b_mag=105.0)
    snap182 = jc.dump_mutable(jp_gen, gj)
    back0 = sj.yaw + 32768
    fwd0 = sj.yaw

    # Test forward-stick braking during 0x479 hold (NO A!) + z_hold=4!
    for br_mag in (0.0, 30.0, 60.0, 90.0, 127.0):
        for mld in (30.0, 45.0):
            jc.restore_mutable(jp_gen, gj, snap182)
            zh = 0
            r_max = 182
            fv_at = {}
            for step in range(140):
                r_cur = 182 + step
                if sj.action not in (0x00000479, 0x03000888) or abs(sj.pos[0] - 504.97) > 2.0:
                    break
                r_max = r_cur
                if sj.action == 0x00000479 and r_cur >= 285:
                    fv_at[r_cur] = round(sj.fvel, 1)
                if sj.action == 0x03000888:
                    p = steer_yaw(sj, back0 - 200, btn=0x2000, mag=65.0); zh = 0
                else:
                    if sj.fvel < -3.0 and zh < 4:
                        p = steer_yaw(sj, fwd0, btn=0x2000, mag=br_mag) if (br_mag > 0 and sj.fvel < -10.0) else GamePad(0x2000, 0, 0)
                        zh += 1
                    else:
                        p = steer_yaw(sj, back0 - 200, btn=0xA000, mag=mld); zh = 0
                gj.step_game(p)
            print(f"br_mag={br_mag:5.1f} mld={mld:4.1f}: r_max={r_max} end_fv={sj.fvel:8.1f} act=0x{sj.action:x} r>=285={list(fv_at.items())[:6]}", flush=True)


if __name__ == "__main__":
    main()
