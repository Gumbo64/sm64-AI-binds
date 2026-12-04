#!/usr/bin/env python3
"""Steer v027_75c_inside_mgr.m64 (55,545f, pos=(0,-2457,1799)) ~40f into MGR BooManager trigger so MGR Boos are ACTIVE!"""
import math
import os
import struct
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOL = os.path.join(OBRRT, "tools/old_star_opt/scout-3")
IN_M64 = os.path.join(OUT_TOOL, "v027_75c_inside_mgr.m64")
OUT_M64 = os.path.join(OUT_TOOL, "v027_75c_mgr_active.m64")


def steer_pad(sj, tx, tz, btn=0):
    mx, my, mz = sj.pos
    dx, dz = tx - mx, tz - mz
    target_yaw = math.atan2(dx, dz)
    cam_rad = sj.lakitu_yaw * (math.pi / 32768.0)
    diff = target_yaw - cam_rad
    sx = int(round(80 * math.sin(diff)))
    sy = int(round(-80 * math.cos(diff)))
    sx = max(-80, min(80, sx))
    sy = max(-80, min(80, sy))
    return GamePad(btn, sx, sy)


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, pads = C.load_m64(IN_M64)
    g = jp_gen.create_game()
    for p in pads:
        g.step_game(p)
    sj = C.FastState(g, C.JP)
    print(f"Start {len(pads)}f: pos={tuple(round(x,1) for x in sj.pos)} coins={sj.coins} lakitu_yaw={sj.lakitu_yaw}")

    # Check MerryGoRoundBooManager (0x007f72a0 = 8352416) and MerryGoRoundBoo (0x007f72f8 = 8352504)
    out = list(pads)
    waypoints = [(-250.0, 1550.0), (-850.0, 1300.0), (-1100.0, 1100.0)]
    wp_i = 0
    for step in range(200):
        tx, tz = waypoints[min(wp_i, len(waypoints) - 1)]
        if math.hypot(tx - sj.pos[0], tz - sj.pos[2]) < 200.0 and wp_i < len(waypoints) - 1:
            wp_i += 1
            tx, tz = waypoints[wp_i]
        # Long-jump or dive/run smoothly (just full stick + occasional A)
        p = steer_pad(sj, tx, tz, 0)
        g.step_game(p)
        out.append(p)
        # Check if any bhvMerryGoRoundBoo exists or BooManager act >= 1!
        objs = C.scan_jp_objects(sj)
        mgr_boos = [o for o in objs if o["bhv"] == 8352504]
        mgr_mgr = [o for o in objs if o["bhv"] == 8352416]
        if step % 20 == 0 or mgr_boos:
            m_act = mgr_mgr[0]["action"] if mgr_mgr else -1
            print(f"  +{step+1:3d}f ({len(out)}f): pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) d_mgr={math.dist(sj.pos,(-1100,-2372,1100)):.0f} mgr_act={m_act} mgr_boos={len(mgr_boos)} coins={sj.coins}")
        if len(mgr_boos) >= 1:
            break

    C.save_m64(OUT_M64, hdr, out)
    print(f"Saved {OUT_M64}: {len(out)}f (coins={sj.coins}, pos={tuple(round(x,1) for x in sj.pos)})")


if __name__ == "__main__":
    main()
