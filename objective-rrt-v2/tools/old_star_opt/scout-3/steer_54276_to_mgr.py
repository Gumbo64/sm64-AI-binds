#!/usr/bin/env python3
"""Steer v027_75c_54276_freshmgr.m64 (54,276f, 75c) directly through 1F -> East Shaft -> East MGR Door -> INSIDE MGR!"""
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


def run_waypoints(g, sj, pads, waypoints, max_f=900):
    out = list(pads)
    wp_i = 0
    for step in range(max_f):
        if wp_i >= len(waypoints):
            break
        tx, tz, tol, desc = waypoints[wp_i]
        d = math.hypot(tx - sj.pos[0], tz - sj.pos[2])
        if d < tol:
            print(f"  REACHED WP {wp_i} ({desc}) at +{step}f ({len(out)}f): pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) c={sj.coins} act=0x{sj.action:08x}")
            wp_i += 1
            if wp_i >= len(waypoints):
                break
            tx, tz, tol, desc = waypoints[wp_i]
        # Press B on jump/dive or just run straight into doors (doors auto-open when walking into them!)
        btn = 0
        # Wait: if stuck in door animation, push neutral
        p = steer_pad(sj, tx, tz, btn)
        g.step_game(p)
        out.append(p)
        if step % 60 == 0:
            print(f"  +{step:3d}f ({len(out)}f) -> WP {wp_i} ({desc}): pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) d={d:.0f} act=0x{sj.action:08x}")
    return out, wp_i


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, pads = C.load_m64(IN_M64)
    g = jp_gen.create_game()
    for p in pads:
        g.step_game(p)
    sj = C.FastState(g, C.JP)
    print(f"Start {len(pads)}f: pos={tuple(round(x,1) for x in sj.pos)} c={sj.coins}")

    # Wait: first check which room (-1666, 0, -446) is in!
    # In BBH 1F: Foyer is x in [0..2099], z in [0..2099]? No! Front door is (742, 0, 2099) & (589, 0, 2099)!
    # Foyer center is around (665, 0, 1000). West doors from Foyer are (-50, 0, 640) and (-50, 0, 1459)!
    # So (-1666, 0, -446) is the West/Piano Room (x < -50)! Door (-50, 0, 640) goes straight EAST into the Foyer!
    wps = [
        (-2021.0, 400.0, 220.0, "NW_to_SW_clear"),
        (-2021.0, 1075.0, 120.0, "Door_NW_to_SW"),
        (-2021.0, 1459.0, 220.0, "SW_Room"),
        (-50.0, 1459.0, 120.0, "Door_SW_to_Foyer"),
        (665.0, 1459.0, 250.0, "Foyer_Center"),
        (2099.0, 1459.0, 120.0, "Door_Foyer_to_East"),
        (2643.0, 1604.0, 180.0, "EastRoom_Shaft"),
        (1850.0, 498.0, 250.0, "Shaft_Bottom"),
        (1587.0, 205.0, 120.0, "EastMGRDoor"),
        (1078.0, 267.0, 180.0, "INSIDE_MGR"),
    ]
    out, reached = run_waypoints(g, sj, pads, wps, max_f=900)
    print(f"Finished: reached={reached}/{len(wps)} f={len(out)} (+{len(out)-len(pads)}f) pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) c={sj.coins}")
    if reached == len(wps):
        C.save_m64(OUT_M64, hdr, out)
        print(f"SAVED {OUT_M64} ({len(out)}f)!")


if __name__ == "__main__":
    main()
