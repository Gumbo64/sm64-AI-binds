#!/usr/bin/env python3
"""Diagnostic 3 (Critical Question #2 — FIXED collision-matrix update):
1. On-demand Pyramid 1 Corner Elevator Extraction at V = 50, 100, 300, 1000,
   10000, 262144 u/f from y = -3181 OOB (using 1 pre-step to build Pyr 1's
   collision mesh, then progressively un-tilting Pyr 1 as Bully bounces back
   to P_A!). Also tests Track 85 rising catch.
2. Extracted High-V Bully (BOTH y=-3071 act=100 Lava Bomb AND y=-3030 act=2
   Pyramid-Elevator lift) -> Steep-Ceiling Squish Release (ACT_SQUISHED ->
   GROUND_STEP_LEFT_GROUND -> ACT_IDLE -> ACT_FREEFALL unclamped forwardVel!).
3. Unclamped ACT_FREEFALL -> PU (0, k) upward-tilted Pyramid 1 lift ->
   clearing y = -1279 Upper Deck LIVE on JP WASM!

Strictly diagnostic (in-memory RAM pokes on authentic v17 savestate; NEVER exported).
"""
import math
import sys
from pathlib import Path

VENTURI_DIR = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi")
sys.path.insert(0, str(VENTURI_DIR / "tools"))
sys.path.insert(0, str(VENTURI_DIR / "tools" / "jp_port"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402
from bitfs_0xa_neon_physics_audit import (  # noqa: E402
    JP_WASM,
    MS_POS,
    MS_VEL,
    MS_ACTION,
    MS_FORWARD_VEL,
    MS_FACE_YAW,
    MS_MARIO_OBJ,
    MS_INVINC_TIMER,
    OBJ_oPosX,
    OBJ_oPosY,
    OBJ_oPosZ,
    OBJ_oForwardVel,
    OBJ_oMoveAngleYaw,
    OBJ_oAction,
    OBJ_oTiltingPyramidNormalX,
    OBJ_oTiltingPyramidNormalY,
    OBJ_oTiltingPyramidNormalZ,
    OBJ_oTiltingPyramidMarioOnPlatform,
    load_m64_pads,
    save_mem,
    load_mem,
    read_mario,
    read_obj,
    obj_addr,
    wf32,
    ws32,
    wu32,
    ws16,
    ru32,
)
from bitfs_0xa_oob_battery_v17_export import OUT_M64 as V17_M64  # noqa: E402


def place_mario(g, mobj, x, y, z, act=0x04000440, fv=0.0, vy=0.0, yaw=0):
    wf32(g, MS_POS, x)
    wf32(g, MS_POS + 4, y)
    wf32(g, MS_POS + 8, z)
    wf32(g, mobj + OBJ_oPosX, x)
    wf32(g, mobj + OBJ_oPosY, y)
    wf32(g, mobj + OBJ_oPosZ, z)
    wf32(g, mobj + 0x20, x)
    wf32(g, mobj + 0x24, y)
    wf32(g, mobj + 0x28, z)
    wu32(g, MS_ACTION, act)
    wf32(g, MS_FORWARD_VEL, fv)
    wf32(g, MS_VEL, fv * math.sin(yaw * math.pi / 32768.0))
    wf32(g, MS_VEL + 4, vy)
    wf32(g, MS_VEL + 8, fv * math.cos(yaw * math.pi / 32768.0))
    ws16(g, MS_FACE_YAW, yaw)
    ws16(g, MS_INVINC_TIMER, 0)


def build_pyr1_snap(g, snap17, nx, ny, nz):
    """Set Pyramid 1 (slot 84) to (nx, ny, nz) with Mario temporarily parked
    off-platform in the air above Pyr 1 so gMarioPlatform clears and Pyr 1's
    collision mesh + transform matrix cleanly rebuild on 1 step."""
    load_mem(g, snap17)
    mobj = ru32(g, MS_MARIO_OBJ)
    p84 = obj_addr(84)
    # Park Mario in air off-platform for 2 frames to detach gMarioPlatform cleanly
    place_mario(g, mobj, -1945.0, -2500.0, -715.0, act=0x0100088C, fv=0.0, vy=0.0)
    g.step_game(GamePad(0, 0, 0))
    # Now set desired Pyr 1 normal and step 1 frame so load_object_collision_model updates tris!
    # Note: Pyr 1 approaches (0,1,0) by 0.01/f when Mario is off it, so pre-offset slightly.
    wf32(g, p84 + OBJ_oTiltingPyramidNormalX, nx)
    wf32(g, p84 + OBJ_oTiltingPyramidNormalY, ny)
    wf32(g, p84 + OBJ_oTiltingPyramidNormalZ, nz)
    ws32(g, p84 + OBJ_oTiltingPyramidMarioOnPlatform, 0)
    place_mario(g, mobj, -1945.0, -2500.0, -715.0, act=0x0100088C, fv=0.0, vy=0.0)
    g.step_game(GamePad(0, 0, 0))
    return save_mem(g)


def test_1_pyramid_elevator_extraction(g, snap17):
    print("=" * 78)
    print("TEST 1: ON-DEMAND PYRAMID 1 CORNER ELEVATOR EXTRACTION AT HIGH V")
    print("  Testing V = 50, 100, 300, 1000, 10000, 262144 u/f from y = -3181 OOB!")
    print("  Anchor P_A = (-1685, -3181, -345) under dipped SE tip (y_pyr ~ -3130 <= -3103)!")
    print("=" * 78)
    b_addr = obj_addr(27)
    p84 = obj_addr(84)
    # Build snap with SE corner dipped below -3103
    snap_se = build_pyr1_snap(g, snap17, 0.43, 0.79, 0.43)
    mobj = ru32(g, MS_MARIO_OBJ)

    for V in (50.0, 100.0, 300.0, 1000.0, 10000.0, 262144.0):
        load_mem(g, snap_se)
        # Keep Mario out of the way in air so only Bully + Pyr1 interact (Pyr1 naturally un-tilts 0.01/f!)
        place_mario(g, mobj, -1945.0, -2500.0, -715.0, act=0x0100088C)
        # Start Bully at P_A = (-1685, -3181, -345) heading SE (yaw=8192 -> +X, +Z out over lava/OOB!)
        wf32(g, b_addr + OBJ_oPosX, -1685.0)
        wf32(g, b_addr + OBJ_oPosY, -3181.0)
        wf32(g, b_addr + OBJ_oPosZ, -345.0)
        wf32(g, b_addr + OBJ_oForwardVel, V)
        ws32(g, b_addr + OBJ_oMoveAngleYaw, 8192)
        ws32(g, b_addr + OBJ_oAction, 2)

        max_y = -3181.0
        max_y_fv = V
        trace = []
        for t in range(1, 15):
            # Re-park Mario in air so Mario doesn't land on Pyr1 and alter its natural un-tilt
            place_mario(g, mobj, -1945.0, -2400.0, -715.0, act=0x0100088C)
            g.step_game(GamePad(0, 0, 0))
            b = read_obj(g, 27)
            if b["pos"][1] > max_y:
                max_y = b["pos"][1]
                max_y_fv = b["fv"]
            if t <= 8 or b["pos"][1] > -3100.0:
                trace.append(f"t{t}:y={b['pos'][1]:.1f},fv={b['fv']:.0f},act={b['act']}")
        print(
            f"  V={V:9.1f}: max_y={max_y:7.1f} (top={max_y+123:7.1f}, fv@max_y={max_y_fv:9.1f}) | "
            + " | ".join(trace[:7])
        )


def test_2_extracted_bully_steep_ceiling_squish(g, snap17):
    print("\n" + "=" * 78)
    print("TEST 2: EXTRACTED HIGH-V BULLY -> STEEP-CEILING SQUISH RELEASE -> UNCLAMPED FREEFALL!")
    print("=" * 78)
    snap_steep = build_pyr1_snap(g, snap17, -0.43, 0.903, 0.0)
    mobj = ru32(g, MS_MARIO_OBJ)
    b_addr = obj_addr(27)

    for case_name, b_y, b_act, b_fv in [
        ("Extracted Lava-Death Bomb (y=-3071, act=100, V=500)", -3071.0, 100, 500.0),
        ("Extracted Lava-Death Bomb (y=-3071, act=100, V=200000)", -3071.0, 100, 200000.0),
        ("Pyramid-Elevator Extracted (y=-3030, act=2, V=500)", -3030.0, 2, 500.0),
        ("Pyramid-Elevator Extracted (y=-3030, act=2, V=200000)", -3030.0, 2, 200000.0),
    ]:
        found = None
        for dx in (80, 95, 110, 125, 140, 155, 170):
            for my in (-2968, -2960, -2952, -2940, -2920):
                if my > b_y + 122.0:
                    continue
                for b_dx in (-30, +30):
                    for b_yaw in (16384, -16384):
                        load_mem(g, snap_steep)
                        mx, mz = -1945.0 + dx, -715.0
                        place_mario(g, mobj, mx, my, mz, act=0x04000440, fv=0.0, vy=0.0)
                        wf32(g, b_addr + OBJ_oPosX, mx + b_dx)
                        wf32(g, b_addr + OBJ_oPosY, b_y)
                        wf32(g, b_addr + OBJ_oPosZ, mz)
                        wf32(g, b_addr + OBJ_oForwardVel, b_fv)
                        ws32(g, b_addr + OBJ_oMoveAngleYaw, b_yaw)
                        ws32(g, b_addr + OBJ_oAction, b_act)

                        g.step_game(GamePad(0, 0, 0))
                        m1 = read_mario(g)
                        if abs(m1["fv"]) > 100.0:
                            g.step_game(GamePad(0, 0, 0))
                            m2 = read_mario(g)
                            found = (dx, my, b_dx, b_yaw, m1, m2)
                            break
                    if found:
                        break
                if found:
                    break
            if found:
                break
        if found:
            dx, my, b_dx, b_yaw, m1, m2 = found
            print(f"  [PASS!] {case_name}")
            print(f"    params=(dx={dx}, my={my}, b_dx={b_dx}, b_yaw={b_yaw})")
            print(f"    +1f: act={hex(m1['act'])} fv={m1['fv']:.1f} pos={tuple(round(v,1) for v in m1['pos'])} fl={m1['fl_h']:.1f} cl={m1['cl_h']:.1f}")
            print(f"    +2f: act={hex(m2['act'])} fv={m2['fv']:.1f} pos={tuple(round(v,1) for v in m2['pos'])} fl={m2['fl_h']:.1f}")
        else:
            print(f"  [FAIL]  {case_name}")


def test_3_pu_pyramid_upper_deck_exit(g, snap17):
    print("\n" + "=" * 78)
    print("TEST 3: LIVE JP WASM PU (0, k) UPWARD PYRAMID LIFT -> y > -1279 UPPER DECK!")
    print("=" * 78)
    mobj = ru32(g, MS_MARIO_OBJ)

    for label, nx, ny, nz, k in [
        ("n=(-0.30, 0.74, -0.50), PU(0, +1)", -0.30, 0.74, -0.50, 1),
        ("n=(-0.20, 0.72, -0.60), PU(0, +1)", -0.20, 0.72, -0.60, 1),
        ("n=(-0.20, 0.72, -0.60), PU(0, +20)", -0.20, 0.72, -0.60, 20),
        ("n=(-0.20, 0.72, -0.60), PU(0, +25)", -0.20, 0.72, -0.60, 25),
    ]:
        snap_p = build_pyr1_snap(g, snap17, nx, ny, nz)
        load_mem(g, snap_p)
        # Drop Mario right onto Pyramid 1 top in PU (0, k) (remember Mario needs to be standing ON Pyr1
        # for platform displacement to fire on the NEXT tick!)
        mx = -1945.0
        my = -2900.0
        mz = -715.0 + 65536.0 * k
        place_mario(g, mobj, mx, my, mz, act=0x0100088C, fv=0.0, vy=-25.0)
        print(f"  {label}:")
        for t in range(1, 7):
            g.step_game(GamePad(0, 0, 0))
            m = read_mario(g)
            p84 = read_obj(g, 84)
            print(
                f"    +{t}f: pos=({m['pos'][0]:9.1f}, {m['pos'][1]:8.1f}, {m['pos'][2]:10.1f}) "
                f"act={hex(m['act'])} fl={m['fl_h']:7.1f} P84_n=({p84['norm'][0]:+.3f},{p84['norm'][1]:+.3f},{p84['norm'][2]:+.3f})"
            )


def main():
    gen = SM64GameGenerator(JP_WASM.read_bytes())
    g = gen.create_game()
    for p in load_m64_pads(V17_M64):
        g.step_game(p)
    snap17 = save_mem(g)
    test_1_pyramid_elevator_extraction(g, snap17)
    test_2_extracted_bully_steep_ceiling_squish(g, snap17)
    test_3_pu_pyramid_upper_deck_exit(g, snap17)


if __name__ == "__main__":
    main()
