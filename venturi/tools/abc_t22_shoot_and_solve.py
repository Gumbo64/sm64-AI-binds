#!/usr/bin/env python3
"""Backward Diagnostic Shooting for Trial 22 (Flying Bookends 118/128 -> Ascent22 Y=9087)
starting from verified neon_continuous_t21_0xa.m64 (f=11203).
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
import abc_t20c_t21_shoot as sh
import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

T21_M64 = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t21_0xa.m64")


def probe_bookends_mechanics(gen: SM64GameGenerator, base_snap):
    print("=== PROBE 22A: BOOKEND 128 WAKE & FLIGHT TRAJECTORY ===")
    g = gen.create_game()
    jc.restore_mutable(gen, g, base_snap)
    # Walk Mario from (-7362, 8612, 1035) to (-7720, 8612, 301) [dist to (-7844, 8962, 301) = hypot(124, 350) = 371 < 400!]
    woke = False
    for t in range(180):
        m = ins.read_mario_ext(g)
        b128 = ins.read_obj(g, 128)
        b118 = ins.read_obj(g, 118)
        x, y, z = m["pos"]
        if b128 and b128["act"] != 0 and not woke:
            woke = True
            print(f"  t{t}: B128 WOKE! M=({x:.1f},{y:.1f},{z:.1f}) B128=({b128['pos'][0]:.1f},{b128['pos'][1]:.1f},{b128['pos'][2]:.1f}) act={b128['act']}")
        if woke and b128 and t % 5 == 0:
            print(f"  t{t:3d}: B128=({b128['pos'][0]:7.1f},{b128['pos'][1]:6.1f},{b128['pos'][2]:6.1f}) a={b128['act']} tmr={b128['timer']} fv={b128['fvel']:.1f} | M=({x:.1f},{y:.1f},{z:.1f})")
        if not woke:
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -7720.0 - x, 301.0 - z, 127)
            g.step_game(GamePad(0, sx, sy))
        else:
            # Move east slightly so we can watch B128 fly all the way to floor
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -7450.0 - x, 100.0 - z, 127)
            g.step_game(GamePad(0, sx, sy))
            if b128 is None:
                print(f"  t{t}: B128 died/landed!")
                break

    print("\n=== PROBE 22B: SINGLE & DOUBLE BOOKEND BOUNCE HEIGHT TEST ===")
    # Test bouncing off B118 at various heights (Y_book in [8740..8962]) while Mario is in ACT_FORWARD_ROLLOUT or ACT_FREEFALL or ACT_DIVE!
    for act_name, act_id, vy0, my0, by0 in [
        ("rollout_desc_b128_8740", 0x010008A6, -8.0, 8750.0, 8735.0),
        ("rollout_desc_b128_8760", 0x010008A6, -4.0, 8765.0, 8755.0),
        ("rollout_asc_b128_8730",  0x010008A6, 18.0, 8720.0, 8730.0),
        ("dive_b128_8720",         0x0188088A, -4.0, 8730.0, 8720.0),
        ("freefall_b118_8962",     0x0100088C, -4.0, 8970.0, 8962.0),
        ("rollout_b118_8940",      0x010008A6, -8.0, 8955.0, 8940.0),
        ("rollout_b118_8910",      0x010008A6, -8.0, 8925.0, 8910.0),
        ("rollout_b118_8880",      0x010008A6, -8.0, 8895.0, 8880.0),
    ]:
        jc.restore_mutable(gen, g, base_snap)
        sh.poke_obj(g, 118, pos=(-7400.0, by0, -140.0), vel=(0, 0, 0), fvel=0.0, myaw=16384, fyaw=16384, act=2, sub=0, timer=5, held=0)
        sh.poke_mario(g, pos=(-7400.0, my0, -110.0), vel=(0, vy0, -32.0), fvel=32.0, yaw=32768, act=act_id, held_slot=-1)
        max_y = my0
        ev = []
        landed_a22 = False
        for t in range(45):
            sx, sy = bs.stick_for_world_dir(0, 0.0, -1.0, 127)
            g.step_game(GamePad(0, sx, sy))
            m = ins.read_mario_ext(g)
            b118 = ins.read_obj(g, 118)
            max_y = max(max_y, m["pos"][1])
            if t < 6 or (b118 is None and len(ev) < 3):
                ev.append(f"t{t}:y={m['pos'][1]:.1f},vy={m['vel'][1]:.1f},a={m['act']:#x},hp={m['health']},b={'ok' if b118 else 'dead'}")
            if m["pos"][2] <= -299.0 and m["floor_h"] == 9087.0 and abs(m["pos"][1] - 9087.0) < 1.0:
                landed_a22 = True
                break
        print(f"  [{act_name:24s}]: max_y={max_y:6.1f} A22={landed_a22} | {' ; '.join(ev[:4])}")


def main():
    raw = T21_M64.read_bytes()[1024:]
    pads = list(struct.iter_unpack(">Hbb", raw))
    gen = SM64GameGenerator(ins.WASM.read_bytes())
    g = gen.create_game()
    for p in pads:
        g.step_game(GamePad(*p))
    base_snap = jc.dump_mutable(gen, g)
    print(f"Loaded verified T21 state at f={len(pads)}")
    probe_bookends_mechanics(gen, base_snap)


if __name__ == "__main__":
    main()
