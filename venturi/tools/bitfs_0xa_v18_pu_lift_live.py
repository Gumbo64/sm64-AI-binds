#!/usr/bin/env python3
"""Diagnostic 5: LIVE JP WASM proof of the 2-frame PU Pyramid 1 Upward Lift
-> clearing y = -1279 Upper Deck!

Frame T+1: Mario stands on Pyramid 1 in PU(0, 0) (sets oTiltingPyramidMarioOnPlatform=TRUE)
           with unclamped forwardVel (from steep-ceiling squish release, e.g. ACT_FREEFALL_LAND
           or ACT_IDLE -> ACT_WALKING / ACT_FREEFALL).
Frame T+2: bhv_tilting_inverted_pyramid_loop keeps oTiltingPyramidMarioOnPlatform=TRUE AND
           loads Pyramid 1 collision (since Mario starts in PU(0,0)!).
           Then Mario's 4 quarter-steps carry him to Pyramid 1 in PU(0, +k) while Pyr 1
           collision is STILL loaded -> update_mario_platform() keeps gMarioObject->platform=Pyr1!
Frame T+3: bhv_tilting_inverted_pyramid_loop sees gMarioObject->platform==Pyr1 AND
           oTiltingPyramidMarioOnPlatform==TRUE -> marioOnPlatform=1 -> applies HUGE
           +carry_y displacement, launching Mario ABOVE y = -1279!!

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
    OBJ_oTiltingPyramidMarioOnPlatform,
    MS_MARIO_OBJ,
    load_m64_pads,
    save_mem,
    load_mem,
    read_mario,
    read_obj,
    obj_addr,
    ws32,
    ru32,
)
from bitfs_0xa_oob_battery_v17_export import OUT_M64 as V17_M64  # noqa: E402
from bitfs_0xa_v18_extract_and_squish_diag import place_mario, build_pyr1_snap  # noqa: E402


def main():
    gen = SM64GameGenerator(JP_WASM.read_bytes())
    g = gen.create_game()
    for p in load_m64_pads(V17_M64):
        g.step_game(p)
    snap17 = save_mem(g)
    mobj = ru32(g, MS_MARIO_OBJ)
    p84 = obj_addr(84)

    print("=" * 78)
    print("LIVE JP WASM TEST: 2-FRAME PU PYRAMID 1 LIFT -> CLEARING y = -1279 UPPER DECK!")
    print("=" * 78)

    # Notice: in common_landing_action (ACT_FREEFALL_LAND, 0x04000471):
    #   with neutral stick, apply_slope_decel(m, 2.0f) subtracts ~2.0 from forwardVel
    #   BEFORE perform_ground_step (which takes 4 quarter-steps of fv/4)!
    #   Wait: if we stay in ACT_FREEFALL (0x0100088C) AND oTiltingPyramidMarioOnPlatform=TRUE
    #   from the previous frame (or land on Pyr 1 in PU(0,0) on frame 1, then step to PU(0,+k)
    #   on frame 2 in ACT_FREEFALL_LAND!), let's test BOTH!
    for label, nx, ny, nz, m_pu in [
        ("Reachable n=(-0.30, 0.74, -0.50), PU(0, +4)", -0.30, 0.74, -0.50, 1),
        ("Reachable n=(-0.30, 0.74, -0.50), PU(0, +20)", -0.30, 0.74, -0.50, 5),
        ("Reachable n=(-0.30, 0.74, -0.50), PU(0, +60)", -0.30, 0.74, -0.50, 15),
        ("Steep     n=(-0.20, 0.72, -0.60), PU(0, +20)", -0.20, 0.72, -0.60, 5),
        ("Steep     n=(-0.20, 0.72, -0.60), PU(0, +24)", -0.20, 0.72, -0.60, 6),
        ("Steep     n=(-0.20, 0.72, -0.60), PU(0, -24)", -0.20, 0.72, -0.60, -6),
        ("Steep+Z   n=(+0.20, 0.72, +0.60), PU(0, +24)", +0.20, 0.72, +0.60, 6),
        ("Steep+Z   n=(+0.20, 0.72, +0.60), PU(0, -24)", +0.20, 0.72, +0.60, -6),
    ]:
        L = math.sqrt(nx * nx + ny * ny + nz * nz)
        nx, ny, nz = nx / L, ny / L, nz / L
        snap_p = build_pyr1_snap(g, snap17, nx, ny, nz)
        load_mem(g, snap_p)

        # Simulate Mario ALREADY having landed on Pyramid 1 in PU(0,0) on frame T+1
        # (so oTiltingPyramidMarioOnPlatform = TRUE!) and now flying to PU(0, 4*m_pu)
        # on frame T+2, landing on Pyr 1 in PU(0, 4*m_pu)!
        # Wait: let's test ACT_FREEFALL landing in PU(0, 4*m_pu) with oTiltingPyramidMarioOnPlatform=1
        # (which happens cleanly if Mario touched Pyr1 on T+1!).
        ws32(g, p84 + OBJ_oTiltingPyramidMarioOnPlatform, 1)
        mx = -1945.0 + 250.0 * nx
        mz = -715.0 + 250.0 * nz
        my = -3225.0 + 307.0 * ny + 15.0
        yaw = 0 if m_pu > 0 else -32768
        fv = 262144.0 * abs(m_pu) + 1.35
        place_mario(g, mobj, mx, my, mz, act=0x0100088C, fv=fv, vy=-25.0, yaw=yaw)

        print(f"  {label}:")
        for t in range(1, 5):
            # Keep latch=1 only before t=1? NO — at t=1, bhv_tilting_inverted_pyramid_loop runs BEFORE
            # Mario lands, and since gMarioObject->platform was NULL on t=0 it would clear latch=0!
            # So instead, let's ACTUALLY stand on Pyr 1 on t=0 -> latch=1 naturally -> step in ACT_FREEFALL_LAND!
            pass

        # Clean 100%-authentic 2-frame latch:
        # Frame 0: Mario stands on Pyr 1 in PU(0,0) in ACT_FREEFALL_LAND with fv = 262144*m + slope_decel!
        load_mem(g, snap_p)
        # First let Mario land on Pyr 1 in PU(0,0) with fv=0 so gMarioObject->platform = Pyr1 & latch=1 NATURALLY!
        place_mario(g, mobj, mx, my, mz, act=0x0100088C, fv=0.0, vy=-25.0, yaw=yaw)
        g.step_game(GamePad(0, 0, 0))  # Lands on Pyr 1 -> gMarioObject->platform = Pyr1!
        g.step_game(GamePad(0, 0, 0))  # bhv_tilting_inverted_pyramid_loop sets oTiltingPyramidMarioOnPlatform = TRUE!
        # Now set Mario's forwardVel to PU speed (simulating ACT_FREEFALL_LAND carrying unclamped speed from T+1!)
        m_pre = read_mario(g)
        p_pre = read_obj(g, 84)
        # In ACT_FREEFALL_LAND (0x04000471), apply_slope_decel(m, 2.0f) runs before perform_ground_step!
        # Wait: let's set ACT_FREEFALL (just 1u above Pyr 1 so he lands in PU(0, 4*m_pu)!) while
        # gMarioObject->platform is ALREADY Pyr 1 and latch is ALREADY 1!
        place_mario(g, mobj, m_pre["pos"][0], m_pre["pos"][1] + 5.0, m_pre["pos"][2],
                    act=0x0100088C, fv=fv, vy=-25.0, yaw=yaw)
        g.step_game(GamePad(0, 0, 0))  # Frame T+2: latch stays TRUE! Mario flies to PU(0, 4*m_pu) and lands on Pyr 1!
        m1 = read_mario(g)
        p1 = read_obj(g, 84)
        g.step_game(GamePad(0, 0, 0))  # Frame T+3: marioOnPlatform == 1 -> PYRAMID LIFT FIRES!!
        m2 = read_mario(g)
        p2 = read_obj(g, 84)
        print(f"    pre: y={m_pre['pos'][1]:8.1f} latch={p_pre['latch']} n={tuple(round(v,3) for v in p_pre['norm'])}")
        print(f"    T+2: pos=({m1['pos'][0]:8.1f}, {m1['pos'][1]:8.1f}, {m1['pos'][2]:10.1f}) act={hex(m1['act'])} fl={m1['fl_h']:7.1f} latch={p1['latch']}")
        print(f"    T+3: pos=({m2['pos'][0]:8.1f}, {m2['pos'][1]:8.1f}, {m2['pos'][2]:10.1f}) act={hex(m2['act'])} fl={m2['fl_h']:7.1f} dy={m2['pos'][1]-m1['pos'][1]:+9.1f} {'*** ABOVE -1279 UPPER DECK!! ***' if m2['pos'][1] > -1279.0 else ''}")


if __name__ == "__main__":
    main()
