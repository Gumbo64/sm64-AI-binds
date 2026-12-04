#!/usr/bin/env python3
"""Solve #2 V057 SSL:100c+S6 via fast ground coin-pickup + 2-frame Standing Pyramid Top Clip
+ verbatim 1,179f 7310M L8A2 splice!

Verifies exact camera->world stick mapping first, then:
  Route from f=106,852 (52c, [-5877, 93, -864]):
    1. Grab (-5920, 72, -920) (+1c -> 53c) + nearby coin OR head to Pyramid north ledge (-2290..-1970, 768, -2180) (+3c -> 56c) + top coin (+1c -> 57c)
       OR kill Pokey #2 (-6929, 20, -3692) (+5c -> 57c!) and head straight to Pyramid top plateau (-1951, 1280, -902)!
    2. Stand on (-1951.1, 1280.0, -902.5) and execute the 2-frame Standing Pyramid Top Clip!
    3. Splice verbatim 7310M L8A2 (1,179f) -> 63*, cs_ssl=0x75, L6A3, d=0.00u!
"""
import json, math, os, shutil, struct, sys, time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_ROOT = os.path.join(BASE, "runs/old_star_opt/tas120-explorer")
PRE_LEN = 104205
US_VISIT_LEN = 2536
OBJ_SIZE = 0x260


def world_to_stick(cam_yaw, dx, dz, mag=127.0):
    """Exact SM64 camera-to-stick conversion.
    In SM64 (mario.c update_mario_inputs):
      intendedYaw = atan2s(-stickY, stickX) + m->area->camera->yaw
    where atan2s(y, x) = atan2(x, y) (0 = +Z, +16384 = +X).
    So rel = world_yaw - cam_yaw = atan2(stickX, -stickY)
    WAIT: in SM64, camera->yaw is OPPOSITE to lakitu look dir (or +pi),
    AND gCamera->yaw is at gCamera + 0x06 or similar. We calibrate against sj.lakitu_yaw!
    Empirically from previous check (lakitu_yaw=3955=21.7deg, want +X=90deg):
      pad=(118,-47) walked (dx=+37, dz=-381) = 174deg!
      Notice 174deg - 90deg = +84deg -> we were off by ~+90deg because atan2s(-sy, sx) has
      y=-sy, x=sx => angle=atan2(sx, -sy) = 90 - atan2(-sy, sx)!
      Wait: in SM64 atan2s(y, x): first arg is Z (forward/back = -sy), second arg is X (left/right = sx)!
      No! SM64 atan2s(y, x) returns angle with sin=x, cos=y!
      AND stick_y > 0 = UP = walk AWAY from camera (forward = cam_yaw + pi)!
      So rel = world_yaw - (cam_yaw + pi) = atan2(dx, dz) - cam_rad - pi.
      Then forward (sy > 0) is rel = 0 => sy = +mag * cos(rel),
      right (sx > 0) is rel = -pi/2 => sx = -mag * sin(rel)!
    """
    cam_rad = (cam_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
    world_rad = math.atan2(dx, dz)
    # forward (sy=+127) goes in direction cam_rad + pi
    rel = world_rad - (cam_rad + math.pi)
    sy = int(round(mag * math.cos(rel)))
    sx = int(round(-mag * math.sin(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, jp_v57_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v057.m64"))
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    for p in jp_v57_pads[:106852]: g.step_game(p)
    snap = jc.dump_mutable(jp_gen, g)

    # Verify all 4 cardinal directions!
    for name, dx, dz in [("+X", 1000, 0), ("-X", -1000, 0), ("+Z", 0, 1000), ("-Z", 0, -1000)]:
        jc.restore_mutable(jp_gen, g, snap); sj.refresh_base()
        x0, _, z0 = sj.pos
        for _ in range(15):
            sx, sy = world_to_stick(sj.lakitu_yaw, dx, dz)
            g.step_game(GamePad(0, sx, sy))
        print(f"want {name}: moved dx={sj.pos[0]-x0:+6.1f} dz={sj.pos[2]-z0:+6.1f} (lakitu_yaw={sj.lakitu_yaw})")

if __name__ == "__main__":
    main()
