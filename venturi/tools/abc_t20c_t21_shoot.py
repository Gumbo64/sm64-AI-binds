#!/usr/bin/env python3
"""Backward Diagnostic Shooting for Trial 20C (Y=8022 Wall Bypass via Chuckya 130)
and Trial 21 (Heave-Ho 129 -> Ascent21 Y=8612).

Diagnostic RAM pokes are used ONLY for probing feasible entry boxes;
no poked state is ever exported as a movie.
"""

from __future__ import annotations

import ctypes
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
import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator


def poke_mario(game, pos=None, vel=None, fvel=None, yaw=None, act=None, held_slot=None):
    base = jc._base_ptr(game) + jc.US["gMarioStates"]
    if pos is not None:
        ctypes.memmove(base + jc.MARIO_pos, struct.pack("<3f", *pos), 12)
    if vel is not None:
        ctypes.memmove(base + jc.MARIO_vel, struct.pack("<3f", *vel), 12)
    if fvel is not None:
        ctypes.memmove(base + jc.MARIO_forwardVel, struct.pack("<f", fvel), 4)
    if yaw is not None:
        ctypes.memmove(base + jc.MARIO_faceAngle + 2, struct.pack("<h", yaw if yaw < 32768 else yaw - 65536), 2)
    if act is not None:
        ctypes.memmove(base + jc.MARIO_action, struct.pack("<I", act), 4)
        ctypes.memmove(base + jc.MARIO_actionState, struct.pack("<H", 0), 2)
        ctypes.memmove(base + jc.MARIO_actionTimer, struct.pack("<H", 0), 2)
    if held_slot is not None:
        ptr = 0 if held_slot < 0 else (jc.US["gObjectPool"] + held_slot * jc.OBJECT_SIZE)
        ctypes.memmove(base + jc.MARIO_heldObj, struct.pack("<I", ptr), 4)


def poke_obj(game, slot: int, pos=None, vel=None, fvel=None, myaw=None, fyaw=None, act=None, sub=None, timer=None, held=None):
    base = jc._base_ptr(game) + jc.US["gObjectPool"] + slot * jc.OBJECT_SIZE
    if pos is not None:
        ctypes.memmove(base + jc.OBJ_oPosX, struct.pack("<3f", *pos), 12)
    if vel is not None:
        ctypes.memmove(base + ins.OBJ_oVelX, struct.pack("<3f", *vel), 12)
    if fvel is not None:
        ctypes.memmove(base + ins.OBJ_oForwardVel, struct.pack("<f", fvel), 4)
    if myaw is not None:
        ctypes.memmove(base + ins.OBJ_oMoveAngleYaw, struct.pack("<i", myaw), 4)
    if fyaw is not None:
        ctypes.memmove(base + ins.OBJ_oFaceAngleYaw, struct.pack("<i", fyaw), 4)
    if act is not None:
        ctypes.memmove(base + jc.OBJ_oAction, struct.pack("<i", act), 4)
    if sub is not None:
        ctypes.memmove(base + jc.OBJ_oSubAction, struct.pack("<i", sub), 4)
    if timer is not None:
        ctypes.memmove(base + jc.OBJ_oTimer, struct.pack("<i", timer), 4)
    if held is not None:
        ctypes.memmove(base + jc.OBJ_oHeldState, struct.pack("<i", held), 4)


def test_20c_wall_bypass(gen: SM64GameGenerator, base_state: bytes):
    print("\n=== PROBE 20C: CHUCKYA 130 LIGHT-HOLD AIR-THROW BYPASS OF Y=8022 WALL ===")
    # Test air-throwing Chuckya 130 from east edge X=-6744, Z in [4700..4800], facing various yaws (-Z = 32768, etc.)
    hits = []
    g = gen.create_game()
    for x0 in (-6740.0, -6738.0, -6735.0, -6725.0):
        for z0 in (4710.0, 4730.0, 4750.0, 4780.0):
            for yaw in (28672, 30720, 32768, 34816, 36864, 40960, 49152):
                for hold_mode in ("light_air", "heavy_throw"):
                    jc.restore_mutable(gen, g, base_state)
                    if hold_mode == "light_air":
                        # Mario in ACT_HOLD_FREEFALL (0x010008a1) right off east edge X=-6744
                        poke_mario(g, pos=(x0, 7318.0, z0), vel=(2.0, -4.0, -10.0), fvel=10.0, yaw=yaw, act=0x010008A1, held_slot=130)
                        poke_obj(g, 130, pos=(x0, 7318.0, z0), act=0, sub=0, timer=0, held=1)
                    else:
                        # Mario grounded near Z=4720 in ACT_HOLD_HEAVY_IDLE (0x00000208)
                        poke_mario(g, pos=(-7000.0, 7322.0, z0), vel=(0.0, 0.0, 0.0), fvel=0.0, yaw=yaw, act=0x00000208, held_slot=130)
                        poke_obj(g, 130, pos=(-7000.0, 7322.0, z0), act=0, sub=0, timer=0, held=1)

                    max_cy = 0.0
                    min_cz = 9999.0
                    max_my = 0.0
                    min_mz = 9999.0
                    grabbed = False
                    landed_arena = False
                    landed_wall = False
                    trace_ev = None
                    for t in range(180):
                        btn = jc.B_BTN if t == 0 else 0
                        g.step_game(GamePad(btn, 0, 0))
                        m = ins.read_mario_ext(g)
                        c = ins.read_obj(g, 130)
                        mx, my, mz = m["pos"]
                        if c:
                            cx, cy, cz = c["pos"]
                            max_cy = max(max_cy, cy)
                            min_cz = min(min_cz, cz)
                        max_my = max(max_my, my)
                        min_mz = min(min_mz, mz)
                        if m["act"] == 0x00020370 and not grabbed:
                            grabbed = True
                            trace_ev = f"GRAB@t{t} M=({mx:.1f},{my:.1f},{mz:.1f}) C=({c['pos'][0]:.1f},{c['pos'][1]:.1f},{c['pos'][2]:.1f})"
                        if m["floor_h"] == 8022.0 and abs(my - 8022.0) < 1.0:
                            landed_wall = True
                        if mz < 4501.0 and my >= 7322.0 and m["floor_h"] == 7322.0 and abs(my - 7322.0) < 1.0:
                            landed_arena = True
                            break
                        if my < 6500.0:
                            break
                    if landed_arena or landed_wall or max_cy >= 8000.0 or min_cz < 4501.0 or grabbed:
                        hits.append((hold_mode, x0, z0, yaw, landed_arena, landed_wall, grabbed, round(max_cy, 1), round(min_cz, 1), round(max_my, 1), round(min_mz, 1), trace_ev))
    print(f"Found {len(hits)} interesting 20C outcomes:")
    for h in hits[:30]:
        print(" ", h)


def test_20c_below_wall_and_side(gen: SM64GameGenerator, base_state: bytes):
    print("\n=== PROBE 20C-ALT: CHECK CHUCKYA WALL CLIP / SIDE THROW / UNDER-WALL ===")
    # Also test: what if Mario is at Z=4720 on bridge facing -Z, air-throws Chuckya with different Y/X/Z?
    g = gen.create_game()
    for mode_name, x0, y0, z0, vx, vy, vz, fv, yaw in [
        ("east_lip_drop_S", -6738.6, 7318.0, 4741.0, 4.0, -4.0, -16.0, 16.0, 32768),
        ("east_lip_drop_SW", -6738.6, 7318.0, 4741.0, 0.0, -4.0, -16.0, 16.0, 36000),
        ("east_lip_drop_SE", -6738.6, 7318.0, 4741.0, 8.0, -4.0, -14.0, 16.0, 29000),
        ("east_lip_drop_E", -6738.6, 7318.0, 4741.0, 16.0, -4.0, 0.0, 16.0, 16384),
        ("east_lip_drop_W", -6738.6, 7318.0, 4741.0, -16.0, -4.0, 0.0, 16.0, 49152),
        ("bridge_mid_S", -7144.0, 7350.0, 4750.0, 0.0, 10.0, -20.0, 20.0, 32768),
        ("east_corner_SE", -6740.0, 7318.0, 4700.0, 16.0, -4.0, -16.0, 22.0, 24576),
        ("east_far_out", -6360.0, 7318.0, 4700.0, 0.0, -4.0, -24.0, 24.0, 32768),
    ]:
        jc.restore_mutable(gen, g, base_state)
        poke_mario(g, pos=(x0, y0, z0), vel=(vx, vy, vz), fvel=fv, yaw=yaw, act=0x010008A1, held_slot=130)
        poke_obj(g, 130, pos=(x0, y0, z0), act=0, sub=0, timer=0, held=1)
        log = []
        for t in range(80):
            btn = jc.B_BTN if t == 0 else 0
            g.step_game(GamePad(btn, 0, 0))
            m = ins.read_mario_ext(g)
            c = ins.read_obj(g, 130)
            if t in (0, 1, 2, 3, 5, 10, 20, 40) or m["act"] in (0x00020370, 0x010208BD):
                cp = c["pos"] if c else (0, 0, 0)
                ca = c["act"] if c else -1
                ch = c["held"] if c else -1
                log.append(f"t{t}:M=({m['pos'][0]:.0f},{m['pos'][1]:.0f},{m['pos'][2]:.0f},a={m['act']:#x}) C=({cp[0]:.0f},{cp[1]:.0f},{cp[2]:.0f},a={ca},h={ch})")
            if m["pos"][1] < 6500.0:
                break
        print(f"  [{mode_name}]: " + " | ".join(log[:7]))


def test_21_heave_ho(gen: SM64GameGenerator, base_state: bytes):
    print("\n=== PROBE 21: HEAVE-HO 129 FLING TO ASCENT21 (Y=8612, Z<=1301) ===")
    # Heave-Ho 129 home is (-7641, 7322, 3696), Arena is X=[-7944,-6344], Z=[1301,4501]
    # Test Mario hitting Heave-Ho from: (a) ground walk, (b) dive, (c) forward rollout at various heights/distances!
    results = []
    g = gen.create_game()
    for hh_z in (2200.0, 2000.0, 1800.0, 1600.0, 1450.0):
        for hh_yaw in (0, 32768):  # 0 = facing +Z (Mario approaches from +Z -> flung -Z!), 32768 = facing -Z
            for mode in ("walk", "rollout_low", "rollout_mid", "rollout_high"):
                jc.restore_mutable(gen, g, base_state)
                poke_obj(g, 129, pos=(-7144.0, 7322.0, hh_z), vel=(0, 0, 0), fvel=0.0, myaw=hh_yaw, fyaw=hh_yaw, act=2, sub=0, timer=10, held=0)
                if mode == "walk":
                    poke_mario(g, pos=(-7144.0, 7322.0, hh_z + 180.0), vel=(0, 0, -32.0), fvel=32.0, yaw=32768, act=0x04000440, held_slot=-1)
                elif mode == "rollout_low":
                    poke_mario(g, pos=(-7144.0, 7370.0, hh_z + 160.0), vel=(0, 15.0, -40.0), fvel=40.0, yaw=32768, act=0x010008A6, held_slot=-1)
                elif mode == "rollout_mid":
                    poke_mario(g, pos=(-7144.0, 7420.0, hh_z + 150.0), vel=(0, 8.0, -40.0), fvel=40.0, yaw=32768, act=0x010008A6, held_slot=-1)
                elif mode == "rollout_high":
                    poke_mario(g, pos=(-7144.0, 7455.0, hh_z + 140.0), vel=(0, 0.0, -40.0), fvel=40.0, yaw=32768, act=0x010008A6, held_slot=-1)
                flung = False
                fling_info = None
                max_y = 0.0
                landed_a21 = False
                for t in range(100):
                    # Steer -Z (sy=+127 at cam_yaw=0 -> wait: at cam_yaw=0, sy=+127 is -Z! Let's check!)
                    sx, sy = bs.stick_for_world_dir(0, 0.0, -1.0, 127)
                    g.step_game(GamePad(0, sx, sy) if not flung else GamePad(0, 0, 0))
                    m = ins.read_mario_ext(g)
                    mx, my, mz = m["pos"]
                    max_y = max(max_y, my)
                    if m["act"] == 0x010208BE and not flung:
                        flung = True
                        fling_info = (t, round(my, 1), round(mz, 1), round(m["vel"][1], 1), round(m["fvel"], 1), m["yaw"])
                    if mz <= 1301.0 and my >= 8612.0 and m["floor_h"] == 8612.0 and abs(my - 8612.0) < 1.0:
                        landed_a21 = True
                        results.append((hh_z, hh_yaw, mode, "PASS_A21", round(max_y, 1), round(mz, 1), fling_info))
                        break
                if flung and not landed_a21:
                    results.append((hh_z, hh_yaw, mode, f"FLUNG_MISS(my={max_y:.1f},mz={m['pos'][2]:.1f})", round(max_y, 1), round(m["pos"][2], 1), fling_info))
    for r in results:
        print(" ", r)


def main():
    t20 = ins20.find_t20_m64()
    raw = t20.read_bytes()[1024:]
    pads = list(struct.iter_unpack(">Hbb", raw))
    gen = SM64GameGenerator(ins.WASM.read_bytes())
    g = gen.create_game()
    for b, sx, sy in pads:
        g.step_game(GamePad(b, sx, sy))
    base_state = jc.dump_mutable(gen, g)
    print(f"Saved authentic T20 state at f={len(pads)}")
    test_20c_wall_bypass(gen, base_state)
    test_20c_below_wall_and_side(gen, base_state)
    test_21_heave_ho(gen, base_state)


if __name__ == "__main__":
    main()
