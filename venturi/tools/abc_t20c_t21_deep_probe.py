#!/usr/bin/env python3
"""Deep diagnostic probe for Trial 20C (Chuckya 130 Y=8022 wall bypass)
and Trial 21 (Heave-Ho 129 -> Ascent21 Y=8612).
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
import abc_t20_inspect as ins20
import abc_t20c_t21_shoot as sh
import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator


def probe_20c_live_from_t20(gen: SM64GameGenerator, base_state: bytes):
    print("\n=== PROBE 20C: LIVE LIGHT-HOLD PICKUP & WALL BYPASS FROM T20 (f=10252) ===")
    # First: let's see what happens if we just step neutral 60f from f=10252 to understand T20 end state!
    g = gen.create_game()
    jc.restore_mutable(gen, g, base_state)
    for t in range(40):
        g.step_game(GamePad(0, 0, 0))
        m = ins.read_mario_ext(g)
        c = ins.read_obj(g, 130)
        if t in (0, 5, 10, 15, 20, 30, 39):
            print(f"  neutral t{t:2d}: M=({m['pos'][0]:.1f},{m['pos'][1]:.1f},{m['pos'][2]:.1f}) act={m['act']:#x} fv={m['fvel']:.1f} | C=({c['pos'][0]:.1f},{c['pos'][1]:.1f},{c['pos'][2]:.1f}) act={c['act']} sub={c['sub']} tmr={c['timer']}")

    # Now probe the wall bypass mechanics directly using authentic light-hold state!
    # Wait: how does Chuckya get past Z=[4501, 4691] (Y=[7222, 8022])?
    # Let's test stepping off east edge X=-6744 with ACT_HOLD_WALKING, pressing B on HOLD_FREEFALL,
    # AND doing the 10-pulse escape at yaw=release!
    print("\n--- Testing east-edge ACT_HOLD_FREEFALL + B (ACT_AIR_THROW) + grab escape ---")
    for z_start in (4720.0, 4740.0, 4760.0, 4790.0, 4830.0):
        for side_x in (0.15, 0.24, 0.35, 0.50, 0.70, 1.0):
            for esc_yaw in (None, 32768, 34816, 36864, 38912, 40960, 28672, 30720):
                jc.restore_mutable(gen, g, base_state)
                # Place Mario light-holding Chuckya on the bridge near east edge walking SE/S off X=-6744
                sh.poke_mario(g, pos=(-6765.0, 7322.0, z_start), vel=(0, 0, 0), fvel=12.0, yaw=30000, act=0x00000442, held_slot=130)
                sh.poke_obj(g, 130, pos=(-6765.0, 7322.0, z_start), act=0, sub=0, timer=0, held=1)
                grab_spin = 0
                prev_cyaw = None
                threw = False
                grabbed = False
                max_cy = 0.0
                min_mz = 9999.0
                landed_arena = False
                landed_wall = False
                c_at_grab = None
                m_at_esc = None
                for t in range(180):
                    m = ins.read_mario_ext(g)
                    c = ins.read_obj(g, 130)
                    mx, my, mz = m["pos"]
                    if c:
                        max_cy = max(max_cy, c["pos"][1])
                    min_mz = min(min_mz, mz)
                    if m["act"] == 0x00020370 and c and c["act"] == 1:
                        if not grabbed:
                            grabbed = True
                            c_at_grab = (t, round(c["pos"][0], 1), round(c["pos"][1], 1), round(c["pos"][2], 1), c["myaw"])
                        if c["sub"] == 1:
                            grab_spin += 1
                            if esc_yaw is not None and ((grab_spin <= 20 and grab_spin % 2 == 1) or c["myaw"] == esc_yaw):
                                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.0, 127)
                                pad = GamePad(0, sx, sy)
                                if c["myaw"] == esc_yaw and grab_spin > 20:
                                    m_at_esc = (t, round(mx, 1), round(my, 1), round(mz, 1), c["myaw"])
                            else:
                                pad = GamePad(0, 0, 0)
                        else:
                            pad = GamePad(0, 0, 0)
                    elif m["held_slot"] == 130:
                        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], side_x, -1.0, 127)
                        btn = jc.B_BTN if m["act"] == 0x010008A1 else 0
                        if btn:
                            threw = True
                        pad = GamePad(btn, sx, sy)
                    else:
                        if mz < 4700.0 and not grabbed:
                            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.0, -1.0, 127)
                            pad = GamePad(0, sx, sy)
                        else:
                            pad = GamePad(0, 0, 0)
                    g.step_game(pad)
                    m = ins.read_mario_ext(g)
                    mx, my, mz = m["pos"]
                    if m["floor_h"] == 8022.0 and abs(my - 8022.0) < 1.0:
                        landed_wall = True
                    if mz < 4501.0 and my >= 7322.0 and m["floor_h"] == 7322.0 and abs(my - 7322.0) < 1.0:
                        landed_arena = True
                        print(f"  *** ARENA PASS!! z0={z_start} side={side_x} esc={esc_yaw} t={t} M=({mx:.1f},{my:.1f},{mz:.1f}) grab={c_at_grab} esc={m_at_esc} ***")
                        break
                    if my < 6500.0:
                        break
                if (not landed_arena) and (landed_wall or min_mz < 4550.0):
                    print(f"  [CLOSE] z0={z_start} side={side_x} esc={esc_yaw} wall={landed_wall} min_mz={min_mz:.1f} max_cy={max_cy:.1f} grab={c_at_grab} esc={m_at_esc}")


def probe_21_heave_ho_exact(gen: SM64GameGenerator, base_state: bytes):
    print("\n=== PROBE 21: EXACT HEAVE-HO 129 HEIGHT & CONTACT MECHANICS ===")
    g = gen.create_game()
    # Test EVERY Y from 7322 to 7450 and EVERY vy from -20 to +45, plus real dive->rollout sequence!
    print("-- Part A: Real dive + rollout sequence into Heave-Ho 129 --")
    for hh_z in (2200.0, 2000.0, 1800.0, 1650.0):
        for start_dz in range(420, 900, 20):
            jc.restore_mutable(gen, g, base_state)
            sh.poke_obj(g, 129, pos=(-7144.0, 7322.0, hh_z), vel=(0, 0, 0), fvel=0.0, myaw=0, fyaw=0, act=2, sub=0, timer=10, held=0)
            sh.poke_mario(g, pos=(-7144.0, 7322.0, hh_z + start_dz), vel=(0, 0, -32.0), fvel=32.0, yaw=32768, act=0x04000440, held_slot=-1)
            dived = False
            rolled = False
            flung = False
            max_y = 0.0
            finfo = None
            for t in range(110):
                m = ins.read_mario_ext(g)
                mx, my, mz = m["pos"]
                max_y = max(max_y, my)
                if m["act"] == 0x010208BE and not flung:
                    flung = True
                    finfo = (t, round(my, 1), round(mz, 1), round(m["vel"][1], 1), round(m["fvel"], 1))
                if mz <= 1301.0 and my >= 8612.0 and m["floor_h"] == 8612.0 and abs(my - 8612.0) < 1.0:
                    print(f"  *** A21 PASS!! hh_z={hh_z} start_dz={start_dz} max_y={max_y:.1f} land=({mx:.1f},{my:.1f},{mz:.1f}) fling={finfo} ***")
                    break
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.0, -1.0, 127)
                btn = 0
                if not dived and m["fvel"] >= 29.0 and m["act"] == 0x04000440:
                    btn = jc.B_BTN
                    dived = True
                elif dived and not rolled and m["act"] == 0x00880456:
                    btn = jc.B_BTN
                    rolled = True
                g.step_game(GamePad(btn, sx, sy) if not flung else GamePad(0, 0, 0))
            if flung and max_y >= 8550.0 and not (mz <= 1301.0 and my >= 8612.0):
                print(f"  [HIGH] hh_z={hh_z} start_dz={start_dz} max_y={max_y:.1f} end_z={m['pos'][2]:.1f} fling={finfo}")

    print("-- Part B: Direct Y/vy sweep of Heave-Ho contact --")
    for y0 in range(7390, 7450, 5):
        for vy0 in (0.0, 15.0, 25.0, 35.0):
            jc.restore_mutable(gen, g, base_state)
            sh.poke_obj(g, 129, pos=(-7144.0, 7322.0, 2000.0), vel=(0, 0, 0), fvel=0.0, myaw=0, fyaw=0, act=2, sub=0, timer=10, held=0)
            sh.poke_mario(g, pos=(-7144.0, float(y0), 2060.0), vel=(0, vy0, -40.0), fvel=40.0, yaw=32768, act=0x010008A6, held_slot=-1)
            max_y = 0.0
            flung = False
            finfo = None
            for t in range(80):
                g.step_game(GamePad(0, 0, 0))
                m = ins.read_mario_ext(g)
                max_y = max(max_y, m["pos"][1])
                if m["act"] == 0x010208BE and not flung:
                    flung = True
                    finfo = (t, round(m["pos"][1], 1), round(m["vel"][1], 1))
                if m["pos"][2] <= 1301.0 and m["floor_h"] == 8612.0 and abs(m["pos"][1] - 8612.0) < 1.0:
                    print(f"  *** DIRECT A21 PASS!! y0={y0} vy0={vy0} max_y={max_y:.1f} land_z={m['pos'][2]:.1f} fling={finfo} ***")
                    break
            if flung and max_y >= 8600.0 and not (m["pos"][2] <= 1301.0 and m["floor_h"] == 8612.0):
                print(f"  [NEAR] y0={y0} vy0={vy0} max_y={max_y:.1f} end_z={m['pos'][2]:.1f} fling={finfo}")


def main():
    t20 = ins20.find_t20_m64()
    raw = t20.read_bytes()[1024:]
    pads = list(struct.iter_unpack(">Hbb", raw))
    gen = SM64GameGenerator(ins.WASM.read_bytes())
    g = gen.create_game()
    for b, sx, sy in pads:
        g.step_game(GamePad(b, sx, sy))
    base_state = jc.dump_mutable(gen, g)
    probe_20c_live_from_t20(gen, base_state)
    probe_21_heave_ho_exact(gen, base_state)


if __name__ == "__main__":
    main()
