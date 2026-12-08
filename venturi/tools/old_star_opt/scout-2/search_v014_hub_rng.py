#!/usr/bin/env python3
"""Enumerate REAL L6A1 hubs (<= 318f, <= +22f vs US 296f!) from chain/v013.m64
by varying run/crouch-slide/dive/jump dust patterns in the WF room,
and test every unique real rng(L24A1 rel=0) for:
  1. Verbatim c=100 at rel=1130 -> instant ~0f..+12f total delta!
  2. Verbatim c=95 (1 BC auto-collected!) + other BC on y=2560 near Mario's rel=1075..1135 path!
  3. Both BCs on y=2560 near Mario's rel=1075..1135 path!
"""
import math
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def min_dist_to_path(bx, bz, path_pts):
    return min(math.hypot(bx - px, bz - pz) for px, pz in path_pts)


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, seed1075 = jc.load_m64(os.path.join(WORK, "seed_v014_rel1075.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    us_entry = 18160 + 296
    jp_entry = len(v13) + 304  # 18800
    base_hub = list(seed1075[len(v13):jp_entry])  # 304f hub
    base_course = list(seed1075[jp_entry:]) + [us_pads[us_entry + r] for r in range(1075, 1150)]

    # Run to end of v13, then inspect base_hub frames 150..304 to see exact dust/WF room timing!
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in v13:
        g.step_game(p)
    snap_v13 = jc.dump_mutable(jp_gen, g)

    # Trace base_hub to find when Mario enters WF room and when L24A1 starts!
    wf_ctrl_start = None
    for i, p in enumerate(base_hub):
        g.step_game(p)
        if wf_ctrl_start is None and s.action == 0x0c400201 or (i >= 150 and s.action == 0x04000440 and wf_ctrl_start is None):
            wf_ctrl_start = i
        if i in (150, 155, 160, 170, 180, 190, 200, 210, 220, 240, 260, 280, 303):
            print(f"  hub[{i:3d}]: lvl={s.level}A{s.area} act=0x{s.action:x} pos=({s.pos[0]:.0f},{s.pos[1]:.0f},{s.pos[2]:.0f}) rng=0x{s.rng:04x} pad=({p.button},{p.stick_x},{p.stick_y})", flush=True)

    # Also capture exact Mario (x, z) path during rel=1075..1132!
    snap_rel0 = jc.dump_mutable(jp_gen, g)
    path_pts = []
    for r in range(1140):
        g.step_game(base_course[r])
        if 1075 <= r <= 1132:
            path_pts.append((s.pos[0], s.pos[2]))

    # Snapshot at hub[155] (right when Mario gains control in L6A1 after exit dance!)
    jc.restore_mutable(jp_gen, g, snap_v13)
    for i in range(155):
        g.step_game(base_hub[i])
    snap_h155 = jc.dump_mutable(jp_gen, g)
    print(f"Snap h155: act=0x{s.action:x} pos={tuple(round(v,1) for v in s.pos)} rng=0x{s.rng:04x}", flush=True)

    # Inspect base_hub[155..220] exact inputs
    print("base_hub[155..215]:", [(i, base_hub[i].button, base_hub[i].stick_x, base_hub[i].stick_y) for i in range(155, 215)], flush=True)

    # Generate diverse REAL hub variations from h155 that enter L24A1 in <= 320f (hub_dur <= 320)!
    # Strategy:
    #   - Wait w=0..18f at h155 (doing either idle, skid, crouch-slide, jump, punch/kick, sideflip, or spin-run!)
    #   - Or vary run_len (8..22f), slide_len (0..18f), stick angle, jump/dive/punch before entering WF painting!
    # Wait: base_hub[155..304] already enters L24A1 cleanly! Let's see which frames are painting approach vs painting fade vs act select!
    # Check where base_hub transitions to L24A1 (lvl=24) or ActSelect!
    jc.restore_mutable(jp_gen, g, snap_h155)
    for i in range(155, 304):
        prev_act = s.action
        g.step_game(base_hub[i])
        if s.action != prev_act or s.level != 6:
            print(f"  h[{i}]: lvl={s.level}A{s.area} act=0x{prev_act:x}->0x{s.action:x} pos=({s.pos[0]:.0f},{s.pos[1]:.0f},{s.pos[2]:.0f}) rng=0x{s.rng:04x}", flush=True)


if __name__ == "__main__":
    main()
