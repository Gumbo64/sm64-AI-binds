#!/usr/bin/env python3
"""Trace Trial 20C (min_mz=4420.7) and Trial 21 (full dive->slide->rollout -> Ascent21 Y=8612)."""

from __future__ import annotations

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


def trace_20c(gen: SM64GameGenerator, base_state: bytes):
    print("=== TRACE 20C: z0=4720 side=0.24 ===")
    g = gen.create_game()
    jc.restore_mutable(gen, g, base_state)
    sh.poke_mario(g, pos=(-6765.0, 7322.0, 4720.0), vel=(0, 0, 0), fvel=12.0, yaw=30000, act=0x00000442, held_slot=130)
    sh.poke_obj(g, 130, pos=(-6765.0, 7322.0, 4720.0), act=0, sub=0, timer=0, held=1)
    for t in range(130):
        m = ins.read_mario_ext(g)
        c = ins.read_obj(g, 130)
        if m["held_slot"] == 130:
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.24, -1.0, 127)
            btn = jc.B_BTN if m["act"] == 0x010008A1 else 0
            pad = GamePad(btn, sx, sy)
        else:
            pad = GamePad(0, 0, 0)
        g.step_game(pad)
        m = ins.read_mario_ext(g)
        c = ins.read_obj(g, 130)
        if t < 25 or t % 5 == 0 or m["pos"][2] < 4600.0:
            cp = c["pos"] if c else (0, 0, 0)
            ca = c["act"] if c else -1
            cs = c["sub"] if c else -1
            cyaw = c["myaw"] if c else 0
            print(f"  t{t:3d}: M=({m['pos'][0]:7.1f},{m['pos'][1]:6.1f},{m['pos'][2]:6.1f}) a={m['act']:#010x} fl={m['floor_h']:.0f} | C=({cp[0]:7.1f},{cp[1]:6.1f},{cp[2]:6.1f}) a={ca} s={cs} yaw={cyaw}")
        if m["pos"][1] < 6500.0:
            break

    print("\n=== TEST 20C WITH GRAB-ESCAPE AT EVERY YAW WHEN C IS IN ACT 1 SUB 1 ===")
    for esc_yaw in range(0, 65536, 2048):
        jc.restore_mutable(gen, g, base_state)
        sh.poke_mario(g, pos=(-6765.0, 7322.0, 4720.0), vel=(0, 0, 0), fvel=12.0, yaw=30000, act=0x00000442, held_slot=130)
        sh.poke_obj(g, 130, pos=(-6765.0, 7322.0, 4720.0), act=0, sub=0, timer=0, held=1)
        spin = 0
        escaped = False
        for t in range(180):
            m = ins.read_mario_ext(g)
            c = ins.read_obj(g, 130)
            if m["act"] == 0x00020370 and c and c["act"] == 1 and c["sub"] == 1:
                spin += 1
                if (spin <= 20 and spin % 2 == 1) or (spin > 20 and c["myaw"] == esc_yaw):
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.0, 127)
                    pad = GamePad(0, sx, sy)
                    if spin > 20 and c["myaw"] == esc_yaw:
                        escaped = True
                else:
                    pad = GamePad(0, 0, 0)
            elif m["held_slot"] == 130:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.24, -1.0, 127)
                btn = jc.B_BTN if m["act"] == 0x010008A1 else 0
                pad = GamePad(btn, sx, sy)
            else:
                # After escape, steer toward Arena center (-7144, 4000)
                if escaped:
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -0.5, -1.0, 127)
                    pad = GamePad(0, sx, sy)
                else:
                    pad = GamePad(0, 0, 0)
            g.step_game(pad)
            m = ins.read_mario_ext(g)
            mx, my, mz = m["pos"]
            if mz < 4501.0 and m["floor_h"] == 7322.0 and abs(my - 7322.0) < 1.0:
                print(f"  *** 20C ARENA PASS!! esc_yaw={esc_yaw:5d} t={t:3d} M=({mx:.1f},{my:.1f},{mz:.1f}) act={m['act']:#x} ***")
                break
            if my < 6800.0:
                break


def trace_21_rollout(gen: SM64GameGenerator, base_state: bytes):
    print("\n=== TRACE 21: FULL DIVE -> DIVE_SLIDE -> FORWARD_ROLLOUT INTO HEAVE-HO 129 ===")
    g = gen.create_game()
    for hh_z in (2200.0, 2000.0, 1850.0, 1700.0):
        passes = []
        for start_dz in range(900, 1550, 25):
            jc.restore_mutable(gen, g, base_state)
            sh.poke_obj(g, 129, pos=(-7144.0, 7322.0, hh_z), vel=(0, 0, 0), fvel=0.0, myaw=0, fyaw=0, act=2, sub=0, timer=10, held=0)
            sh.poke_mario(g, pos=(-7144.0, 7322.0, hh_z + start_dz), vel=(0, 0, -32.0), fvel=32.0, yaw=32768, act=0x04000440, held_slot=-1)
            dived = False
            rolled = False
            flung = False
            max_y = 0.0
            finfo = None
            for t in range(120):
                m = ins.read_mario_ext(g)
                mx, my, mz = m["pos"]
                max_y = max(max_y, my)
                if m["act"] == 0x010208BE and not flung:
                    flung = True
                    finfo = (t, round(my, 1), round(mz, 1))
                if mz <= 1301.0 and m["floor_h"] == 8612.0 and abs(my - 8612.0) < 1.0:
                    passes.append((start_dz, round(max_y, 1), round(mz, 1), finfo))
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
        print(f"  hh_z={hh_z}: {len(passes)} PASSES: {passes[:8]}")


def main():
    t20 = ins20.find_t20_m64()
    raw = t20.read_bytes()[1024:]
    pads = list(struct.iter_unpack(">Hbb", raw))
    gen = SM64GameGenerator(ins.WASM.read_bytes())
    g = gen.create_game()
    for b, sx, sy in pads:
        g.step_game(GamePad(b, sx, sy))
    base_state = jc.dump_mutable(gen, g)
    trace_20c(gen, base_state)
    trace_21_rollout(gen, base_state)


if __name__ == "__main__":
    main()
