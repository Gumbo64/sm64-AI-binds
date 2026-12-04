#!/usr/bin/env python3
"""Inspect US 7310M V018 fight frames (22790..23406) and JP post-DIALOG_017 state + summit rim geometry."""
import math
import os
import re
import sys

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

US_ROM = "/workspaces/sm64-combined/sm64-binds/baserom.us.z64"
US_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
PREFIX_M64 = os.path.join(OBRRT, "tools/old_star_opt/scout-4/v018_post_dlg17_prefix.m64")

def get_kbb(st, pool, kbb_bhv):
    for i in range(240):
        b = pool + i * 0x260
        if C.read_i16(st.base, b + 0x74) and C.read_u32(st.base, b + 0x20C) == kbb_bhv:
            return (
                C.read_i32(st.base, b + 332),        # oAction
                C.read_i32(st.base, b + 336),        # oSubAction / prevAction?
                C.read_i32(st.base, b + 340),        # oTimer
                C.read_f32(st.base, b + 0xA0),       # x
                C.read_f32(st.base, b + 0xA4),       # y
                C.read_f32(st.base, b + 0xA8),       # z
                C.read_i16(st.base, b + 0xD4),       # yaw
                C.read_i32(st.base, b + 0x154),      # oTimer? let's check
            )
    return None

def main():
    us_gen = SM64GameGenerator.from_file(US_ROM)
    _, us_pads = C.load_m64(US_M64)
    g_us = us_gen.create_game()
    for f in range(22790):
        g_us.step_game(us_pads[f])
    su = C.FastState(g_us, C.US)

    txt_us = open(os.path.join(OBRRT, "core/src/layout/us.rs")).read()
    kbb_us = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_us).group(1).replace("_", ""), 16)

    print("=== US 7310M V018 FIGHT KEY FRAMES (22790..23406) ===")
    prev_kbb_act = None
    prev_m_act = None
    for f in range(22790, 23407):
        p = us_pads[f]
        k = get_kbb(su, C.US["gObjectPool"], kbb_us)
        k_act = k[0] if k else -1
        # Print transitions or key windows
        key_win = (
            (22790 <= f <= 22815)
            or (22850 <= f <= 22862)
            or (22940 <= f <= 22956)
            or (23035 <= f <= 23052)
            or (23065 <= f <= 23082)
            or (23168 <= f <= 23175)
            or (23282 <= f <= 23295)
            or (k_act != prev_kbb_act)
            or (su.action != prev_m_act and f <= 23310)
        )
        if key_win:
            kx, ky, kz, kyaw = (round(k[3],1), round(k[4],1), round(k[5],1), k[6]) if k else (0,0,0,0)
            print(
                f"u={f} (rel={f-22314:4d}) "
                f"M=({su.pos[0]:6.1f},{su.pos[1]:6.1f},{su.pos[2]:7.1f}) fv={su.fvel:4.1f} yaw={su.yaw:6d} cam={su.lakitu_yaw:6d} "
                f"act={su.action:#010x} dlg={su.dialog:3d} "
                f"KBB=(a={k_act} ({kx:6.1f},{ky:6.1f},{kz:7.1f}) y={kyaw:6d}) "
                f"pad=({p.button:#06x},{p.stick_x:4d},{p.stick_y:4d})"
            )
        prev_kbb_act = k_act
        prev_m_act = su.action
        g_us.step_game(p)

    # Also print JP prefix end state
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, jp_pads = C.load_m64(PREFIX_M64)
    g_jp = jp_gen.create_game()
    for p in jp_pads:
        g_jp.step_game(p)
    sj = C.FastState(g_jp, C.JP)
    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    kj = get_kbb(sj, C.JP["gObjectPool"], kbb_jp)
    print("\n=== JP POST-DIALOG_017 PREFIX END ===")
    print(f"jp_len={len(jp_pads)} M=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) fv={sj.fvel:.2f} yaw={sj.yaw} cam={sj.lakitu_yaw} act={sj.action:#010x} rng={sj.rng:#06x}")
    print(f"KBB_JP={kj}")

if __name__ == "__main__":
    main()
