#!/usr/bin/env python3
"""Steer v027_75c_54276_freshmgr.m64 (54,276f, 75c) via Shed Shaft Drop + West MGR Door -> INSIDE MERRY-GO-ROUND ROOM!"""
import math
import os
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
IN_M64 = os.path.join(OUT_TOOL, "v027_75c_54276_freshmgr.m64")
OUT_M64 = os.path.join(OUT_TOOL, "v027_75c_in_mgr_room.m64")


def steer_pad(sj, tx, tz, btn=0):
    mx, my, mz = sj.pos
    dx, dz = tx - mx, tz - mz
    target_yaw = math.atan2(dx, dz)
    cam_rad = sj.lakitu_yaw * (math.pi / 32768.0)
    diff = target_yaw - cam_rad
    sx = int(round(80 * math.sin(diff)))
    sy = int(round(-80 * math.cos(diff)))
    return GamePad(btn, max(-80, min(80, sx)), max(-80, min(80, sy)))


def run_wps(g, sj, out, wps, max_f=900):
    wp_i = 0
    for step in range(max_f):
        if wp_i >= len(wps):
            break
        tx, tz, tol, desc, jump_mode = wps[wp_i]
        d = math.hypot(tx - sj.pos[0], tz - sj.pos[2])
        if d < tol:
            print(f"  REACHED {desc} at {len(out)}f: pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) c={sj.coins} act=0x{sj.action:08x}")
            wp_i += 1
            if wp_i >= len(wps):
                break
            tx, tz, tol, desc, jump_mode = wps[wp_i]
        btn = 0
        if jump_mode == "lj" and sj.action == 0x04000440 and (step % 14 == 0):
            btn = 0x2000 | 0x8000  # Z+A long jump!
        elif jump_mode == "jump" and sj.action == 0x04000440 and (step % 18 == 0):
            btn = 0x8000  # A jump!
        elif jump_mode == "dive" and sj.action == 0x04000440 and (step % 14 == 0):
            btn = 0x4000  # B dive!
        p = steer_pad(sj, tx, tz, btn)
        g.step_game(p)
        out.append(p)
        if step % 80 == 0:
            print(f"  +{step:3d}f ({len(out)}f) -> {desc}: pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) d={d:.0f} act=0x{sj.action:08x}")
    return wp_i


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, pads = C.load_m64(IN_M64)
    g = jp_gen.create_game()
    for p in pads:
        g.step_game(p)
    sj = C.FastState(g, C.JP)
    out = list(pads)

    # Stage 1: NorthDoor -> West Yard -> Shed Shaft (-3150, 4950) (drops 90f instead of 197f elevator!)
    wps1 = [
        (-1561.0, -1586.0, 110.0, "NorthDoor", "run"),
        (-2800.0, -2100.0, 300.0, "NW_Yard", "run"),
        (-3100.0, 1000.0, 400.0, "West_Yard", "run"),
        (-2200.0, 4500.0, 300.0, "Shed_Approach", "run"),
        (-2250.0, 5200.0, 220.0, "Shed_OpenSide", "run"),
        (-3150.0, 4950.0, 180.0, "Shed_ShaftDrop", "run"),
    ]
    r1 = run_wps(g, sj, out, wps1, max_f=650)
    print(f"Stage 1: {r1}/{len(wps1)} f={len(out)} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})")

    # Wait for shaft fall until y < -2400!
    for k in range(220):
        p = steer_pad(sj, -3150.0, 4950.0, 0) if sj.pos[1] > -500 else steer_pad(sj, -1500.0, 4800.0, 0)
        g.step_game(p)
        out.append(p)
        if sj.pos[1] < -2400:
            print(f"  Landed basement at {len(out)}f (+{k+1}f fall): pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})")
            break

    # Stage 2: Basement Hall -> Door1 -> Door2 -> Jump over (-1500, -1996, 1586) -> (-1980, 1171) -> WestMGRDoor (-1996, 205) -> INSIDE MGR (-1400, 260)!
    wps2 = [
        (-30.0, 4800.0, 200.0, "Base_Door1_App", "run"),
        (0.0, 4659.0, 110.0, "Base_Door1", "run"),
        (0.0, 2099.0, 110.0, "Base_Door2", "run"),
        (-520.0, 1623.0, 180.0, "Corridor_South", "run"),
        (-1600.0, 1586.0, 220.0, "Jump_Slope_1586", "jump"),
        (-2050.0, 1100.0, 220.0, "Corridor_SW_Turn", "run"),
        (-2150.0, 220.0, 180.0, "WestDoor_App", "run"),
        (-1996.0, 205.0, 110.0, "WestMGRDoor", "run"),
        (-1450.0, 280.0, 220.0, "INSIDE_MGR_ROOM", "run"),
    ]
    r2 = run_wps(g, sj, out, wps2, max_f=650)
    print(f"Stage 2: {r2}/{len(wps2)} f={len(out)} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) c={sj.coins}")
    if r2 == len(wps2):
        C.save_m64(OUT_M64, hdr, out)
        print(f"BOOM!! SAVED {OUT_M64} at {len(out)}f (vs chain/v027 MGR entry 56,160f: {56160 - len(out):+d}f AHEAD!!)")


if __name__ == "__main__":
    main()
