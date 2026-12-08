#!/usr/bin/env python3
"""Inspect exact US frames around Throw #1/#2/#3 and map summit rim around x=1298."""
import os
import re
import sys

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

US_ROM = "/workspaces/sm64-combined/sm64-binds/baserom.us.z64"
US_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"

def get_kbb(st, pool, kbb_bhv):
    for i in range(240):
        b = pool + i * 0x260
        if C.read_i16(st.base, b + 0x74) and C.read_u32(st.base, b + 0x20C) == kbb_bhv:
            return (
                C.read_i32(st.base, b + 332),     # oAction
                C.read_i32(st.base, b + 340),     # oTimer (0x154)
                C.read_f32(st.base, b + 0xA0),
                C.read_f32(st.base, b + 0xA4),
                C.read_f32(st.base, b + 0xA8),
                C.read_i16(st.base, b + 0xD4),    # yaw
                C.read_u32(st.base, b + 0x130),   # oInteractType
                C.read_i32(st.base, b + 0x138),   # oIntangibleTimer
            )
    return None

def main():
    us_gen = SM64GameGenerator.from_file(US_ROM)
    _, us_pads = C.load_m64(US_M64)
    g_us = us_gen.create_game()
    for f in range(22935):
        g_us.step_game(us_pads[f])
    su = C.FastState(g_us, C.US)
    txt_us = open(os.path.join(OBRRT, "core/src/layout/us.rs")).read()
    kbb_us = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_us).group(1).replace("_", ""), 16)

    print("=== US 22935..22954 (Throw #2 setup + 1f rim-drop) ===")
    for f in range(22935, 22955):
        k = get_kbb(su, C.US["gObjectPool"], kbb_us)
        p = us_pads[f]
        print(f"u={f} M=({su.pos[0]:6.2f},{su.pos[1]:6.1f},{su.pos[2]:7.2f}) fv={su.fvel:5.1f} y={su.yaw:6d} act={su.action:#010x} "
              f"KBB=(a={k[0]} t={k[1]:2d} ({k[2]:6.1f},{k[4]:7.1f}) y={k[5]:6d} it={k[6]:#x} intang={k[7]}) "
              f"pad=({p.button:#06x},{p.stick_x:4d},{p.stick_y:4d})")
        g_us.step_game(p)

    # Advance to 23030
    for f in range(22955, 23030):
        g_us.step_game(us_pads[f])
    print("\n=== US 23030..23049 (Throw #3 setup + 1f rim-drop) ===")
    for f in range(23030, 23050):
        k = get_kbb(su, C.US["gObjectPool"], kbb_us)
        p = us_pads[f]
        print(f"u={f} M=({su.pos[0]:6.2f},{su.pos[1]:6.1f},{su.pos[2]:7.2f}) fv={su.fvel:5.1f} y={su.yaw:6d} act={su.action:#010x} "
              f"KBB=(a={k[0]} t={k[1]:2d} ({k[2]:6.1f},{k[4]:7.1f}) y={k[5]:6d} it={k[6]:#x} intang={k[7]}) "
              f"pad=({p.button:#06x},{p.stick_x:4d},{p.stick_y:4d})")
        g_us.step_game(p)

if __name__ == "__main__":
    main()
