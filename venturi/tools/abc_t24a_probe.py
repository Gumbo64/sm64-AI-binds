#!/usr/bin/env python3
"""Fast probe for Trial 24A:
Elevate 107 -> Y=9343 (fast NE wake), elevate 108 -> Y=9144 (Ice Ramp),
then scan 1000 frames for exact (108 -> 107) convergence windows in the Ascent23 South exit zone!
"""

from __future__ import annotations

import math
import struct
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(TOOLS_DIR / "jp_port"))

import abc_t18_backward_shoot as bs
import abc_t18_inspect as ins
import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

T23_M64 = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t23_0xa.m64")
WASM_PATH = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/sm64_headless_abc_trials.wasm")


def run_probe(lure107_pt=(-6144.0, -4240.0), wake108_delay=0, lure108_pt=(-7650.0, -3560.0)):
    raw = T23_M64.read_bytes()[1024:]
    pads = list(struct.iter_unpack(">Hbb", raw))
    wasm = WASM_PATH if WASM_PATH.exists() else ins.WASM
    gen = SM64GameGenerator(wasm.read_bytes())
    g = gen.create_game()
    for p in pads:
        g.step_game(GamePad(*p))

    def step(pad: GamePad):
        assert (pad.button & jc.A_BTN) == 0
        g.step_game(pad)
        return ins.read_mario_ext(g)

    m = ins.read_mario_ext(g)
    f0 = len(pads)
    phase = "DROP"
    s107_elev = False
    s108_elev = False
    wait_cnt = 0
    hist_107 = []
    hist_108 = []

    for t in range(2400):
        f = f0 + t
        x, y, z = m["pos"]
        s7 = ins.read_obj(g, 107)
        s8 = ins.read_obj(g, 108)
        s9 = ins.read_obj(g, 109)
        if m["act"] == 0x00021312 or y < 8800.0 or m["health"] < 640:
            print(f"  f{f}: FAIL! M=({x:.1f},{y:.1f},{z:.1f}) act={m['act']:#x} hp={m['health']} phase={phase}")
            return

        if s7 and not s107_elev and s7["pos"][1] >= 9342.0:
            s107_elev = True
            print(f"  f{f}: *** 107 ELEVATED Y={s7['pos'][1]:.1f} pos=({s7['pos'][0]:.0f},{s7['pos'][2]:.0f}) myaw={s7['myaw']} ***")
        if s8 and not s108_elev and s8["pos"][1] >= 9143.0 and s8["act"] == 1 and s8["fvel"] > 15.0:
            s108_elev = True
            print(f"  f{f}: *** 108 ELEVATED Y={s8['pos'][1]:.1f} pos=({s8['pos'][0]:.0f},{s8['pos'][2]:.0f}) myaw={s8['myaw']} ***")

        if phase == "DROP":
            # Drop off Ascent23 North safely WEST of 0x23 quicksand, land at (-6600, -4200), then go E to X=-6050
            if y > 9400.0:
                tx, tz = -6700.0, -3650.0
            elif z > -4250.0:
                tx, tz = -6700.0, -4300.0
            elif x < -6150.0:
                tx, tz = -6060.0, -4300.0
            else:
                phase = "WAKE_107"
                tx, tz = -6060.0, -5350.0
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], tx - x, tz - z, 127)
            btn = jc.B_BTN if (m["act"] == 0x04000440 and m["fvel"] >= 29.0 and z > -3400.0) or m["act"] == 0x00880456 else 0
            m = step(GamePad(btn, sx, sy))
            continue

        if phase == "WAKE_107":
            # Walk south along X=-6060 toward (-6060, -5399): d(107) < 1500 while d(108) > 1630!
            if s7["act"] == 1:
                print(f"  f{f}: 107 WOKE! M=({x:.0f},{z:.0f}) 108.act={s8['act']} 109.act={s9['act']}")
                phase = "LURE_107"
                continue
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -6060.0 - x, -5399.0 - z, 127)
            m = step(GamePad(0, sx, sy))
            continue

        if phase == "LURE_107":
            # Run straight N along X=-6144 to (-6144, -4240), stopping safely 176u south of 0x23!
            dx, dz = lure107_pt[0] - x, lure107_pt[1] - z
            if z > -4260.0:
                sx, sy = 0, 0
            else:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, dz, 127) if math.hypot(dx, dz) > 25.0 else (0, 0)
            if s107_elev:
                wait_cnt += 1
                if wait_cnt >= wake108_delay:
                    phase = "WAKE_108"
            m = step(GamePad(0, sx, sy))
            continue

        if phase == "WAKE_108":
            # Go south along X=-6220 to (-6220, -5249): d(108) < 1490, d(109) > 1630!
            if s8["act"] == 1:
                print(f"  f{f}: 108 WOKE! M=({x:.0f},{z:.0f}) 109.act={s9['act']}")
                phase = "LURE_108"
                continue
            tx, tz = -6220.0, -5249.0
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], tx - x, tz - z, 127)
            m = step(GamePad(0, sx, sy))
            continue

        if phase == "LURE_108":
            # Go N around 0x23 if needed, then straight to Ice Ramp north edge (-7650, -3560) (d(109) > 1550!)
            if z < -3750.0:
                tx, tz = -6850.0, -3580.0
            else:
                tx, tz = lure108_pt
            dx, dz = tx - x, tz - z
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, dz, 127) if math.hypot(dx, dz) > 20.0 else (0, 0)
            if s108_elev:
                phase = "OBSERVE"
                print(f"  f{f}: BOTH ELEVATED! 107.Y={s7['pos'][1]:.1f} 108.Y={s8['pos'][1]:.1f} 109.act={s9['act']}")
            m = step(GamePad(0, sx, sy))
            continue

        if phase == "OBSERVE":
            # Stay at (-6800, -3650) safe from 109 wake (d(109)=1794 > 1500) and record orbits!
            dx, dz = -6800.0 - x, -3650.0 - z
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, dz, 100) if math.hypot(dx, dz) > 30.0 else (0, 0)
            hist_107.append((f, s7["pos"][0], s7["pos"][1], s7["pos"][2], s7["myaw"]))
            hist_108.append((f, s8["pos"][0], s8["pos"][1], s8["pos"][2], s8["myaw"]))
            m = step(GamePad(0, sx, sy))

    print(f"End: phase={phase} obs_frames={len(hist_107)} 107.Y={s7['pos'][1]:.1f} 108.Y={s8['pos'][1]:.1f} 109.act={s9['act']} hp={m['health']}")
    if hist_107 and hist_108:
        hits = []
        by_f8 = {r[0]: r for r in hist_108}
        for f7, x7, y7, z7, _ in hist_107:
            # Exit zone: X in [-6450, -5944] (overlap with Ascent23 South X=[-6344,-3544] + rollout reach!),
            # Z in [-5499, -5180] (rollout south carries ~200u in 8f to cross Z=-5499!)
            if -6450.0 <= x7 <= -5944.0 and -5499.0 <= z7 <= -5180.0 and y7 >= 9342.0:
                for dt in (9, 10):
                    r8 = by_f8.get(f7 - dt)
                    if r8 and r8[2] >= 9143.0:
                        d = math.hypot(x7 - r8[1], z7 - r8[3])
                        if d < 320.0:
                            hits.append((d, f7, dt, (x7, z7), (r8[1], r8[3])))
        hits.sort()
        print(f"=== CONVERGENCE WINDOWS (108 at f-dt -> 107 at f in exit zone): {len(hits)} hits ===")
        for h in hits[:20]:
            print(f"  dist={h[0]:5.1f}u  f107={h[1]} (dt={h[2]}f)  107=({h[3][0]:.0f},{h[3][1]:.0f})  108=({h[4][0]:.0f},{h[4][1]:.0f})")


if __name__ == "__main__":
    run_probe()
