#!/usr/bin/env python3
"""Inspect US V075 THI:S2 beach line (rel=43..205) and Goomba slot 63 patrol envelope across 10 RNGs."""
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

US_ROM = sv87.US_ROM
JP_ROM = sv87.JP_ROM
US_M64 = sv87.US_M64
CHAIN = sv87.CHAIN


def get_obj_pos(sj, slot, is_us=False):
    off = jp_core.US["gObjectPool"] if is_us else jp_core.JP["gObjectPool"]
    a = sj.base + off + slot * 0x260
    active = ctypes.c_uint16.from_address(a + 0x74).value
    x, y, z = struct.unpack_from("<fff", ctypes.string_at(a + 0xA0, 12))
    return active, x, y, z


def main():
    gen_us = jp_core.SM64GameGenerator.from_file(US_ROM)
    _, us_pads = jp_core.load_m64(US_M64)
    gu = gen_us.create_game()
    su = jp_core.FastState(gu, jp_core.US)
    for i in range(92660):
        gu.step_game(us_pads[i])
    print("=== US V075 rel=43..208 (every 5f + key frames) ===")
    for rel in range(0, 210):
        gu.step_game(us_pads[92660 + rel])
        if rel >= 43 and (rel % 5 == 0 or rel in (98, 103, 105, 108, 110, 112, 196, 197, 198, 199, 200, 201, 202)):
            _, gx, gy, gz = get_obj_pos(su, 63, is_us=True)
            d = math.hypot(su.pos[0] - gx, su.pos[2] - gz)
            p = us_pads[92660 + rel]
            print(
                f"rel={rel:3d} pos=({su.pos[0]:7.1f},{su.pos[1]:7.1f},{su.pos[2]:7.1f}) "
                f"fv={su.fvel:5.1f} act=0x{su.action:08x} fyaw={su.yaw:6d} "
                f"g63=({gx:7.1f},{gz:7.1f},d={d:5.1f}) pad=(0x{p.button:04x},{p.stick_x:4d},{p.stick_y:4d})"
            )


if __name__ == "__main__":
    main()
