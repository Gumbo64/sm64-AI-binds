#!/usr/bin/env python3
"""Diagnostic 6 (Completing Critical Question #2):
  1. Track 85 (slot 85) rising catch (-3270 -> -2866) on a charged OOB Bully 27!
  2. Exact PU (0, +k) Pyramid 1 upward lift landing DIRECTLY ON TOP OF the static
     y = -1279 Upper Deck (x in [3379..4403], z in [-204..819]) LIVE on JP WASM!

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
    OBJ_oPosX,
    OBJ_oPosY,
    OBJ_oPosZ,
    OBJ_oForwardVel,
    OBJ_oMoveAngleYaw,
    OBJ_oAction,
    MS_MARIO_OBJ,
    load_m64_pads,
    save_mem,
    load_mem,
    read_mario,
    read_obj,
    obj_addr,
    wf32,
    ws32,
    ru32,
)
from bitfs_0xa_oob_battery_v17_export import OUT_M64 as V17_M64  # noqa: E402
from bitfs_0xa_v18_extract_and_squish_diag import place_mario, build_pyr1_snap  # noqa: E402


def test_track85_catch(g, snap17):
    print("=" * 78)
    print("TEST 1: TRACK 85 RISING (-3270 -> -2866) CATCHING CHARGED OOB BULLY 27")
    print("=" * 78)
    # Wait ~15 frames from v17 while Track 85 is rising through y in [-3181..-3103]!
    load_mem(g, snap17)
    mobj = ru32(g, MS_MARIO_OBJ)
    b_addr = obj_addr(27)
    # Check Track 85 trajectory over 20 frames from v17 (in v17, T85 starts at (-2840, -3270, 0)!)
    t85_snap = None
    for f in range(1, 35):
        g.step_game(GamePad(0, 0, 0))
        tr = read_obj(g, 85)
        if -3170.0 <= tr["pos"][1] <= -3120.0 and t85_snap is None:
            t85_snap = (f, save_mem(g), tr["pos"])
            print(f"  Track 85 enters capture window at +{f}f: pos={tuple(round(v,1) for v in tr['pos'])}")
            break
    if t85_snap is None:
        print("  Track 85 did not enter [-3170..-3120] in 35f from v17")
        return

    _, snap_t, tpos = t85_snap
    # Place Bully 27 at P_A = (-1710.66, -3181.0, -378.96) with velocity pointing STRAIGHT
    # at Track 85's current XZ (distance = hypot(tpos[0]+1710.66, tpos[2]+378.96) ~ 1350u)!
    dx = tpos[0] - (-1710.66)
    dz = tpos[2] - (-378.96)
    dist = math.hypot(dx, dz)
    yaw_to_t85 = int(round(math.atan2(dx, dz) * 32768.0 / math.pi)) & 0xFFFF
    print(f"  Testing charged OOB Bully at P_A=(-1710.7,-3181,-379) aimed at Track 85 (V={dist:.1f}, yaw={yaw_to_t85}):")
    load_mem(g, snap_t)
    wf32(g, b_addr + OBJ_oPosX, -1710.66)
    wf32(g, b_addr + OBJ_oPosY, -3181.0)
    wf32(g, b_addr + OBJ_oPosZ, -378.96)
    wf32(g, b_addr + OBJ_oForwardVel, dist)
    ws32(g, b_addr + OBJ_oMoveAngleYaw, yaw_to_t85)
    ws32(g, b_addr + OBJ_oAction, 2)
    for t in range(1, 8):
        g.step_game(GamePad(0, 0, 0))
        b = read_obj(g, 27)
        tr = read_obj(g, 85)
        print(f"    +{t}f: B=({b['pos'][0]:7.1f},{b['pos'][1]:7.1f},{b['pos'][2]:7.1f}) fv={b['fv']:7.1f} act={b['act']} | T85=({tr['pos'][0]:.0f},{tr['pos'][1]:.0f},{tr['pos'][2]:.0f})")


def test_upper_deck_landing(g, snap17):
    print("\n" + "=" * 78)
    print("TEST 2: LIVE JP WASM PU PYRAMID 1 LIFT -> DIRECT LANDING ON y = -1279 UPPER DECK!")
    print("  Static Upper Deck floor: x in [3379..4403], y = -1279, z in [-204..819]")
    print("=" * 78)
    mobj = ru32(g, MS_MARIO_OBJ)
    nx, ny, nz = -0.20, 0.72, -0.60
    L = math.sqrt(nx * nx + ny * ny + nz * nz)
    nx, ny, nz = nx / L, ny / L, nz / L
    snap_p = build_pyr1_snap(g, snap17, nx, ny, nz)

    # Sweep m_pu in 94..102 (remember m_pu=90 gave x = 65641.7 == +105.7 mod 65536, y = -421.2!
    # At dx ~ +375.8/PU, +3800u in X takes ~+10 PUs -> m_pu ~ 95..96!)
    # Also adjust start z slightly so z mod 65536 lands in [-204..819] (Upper Deck Z range)!
    for m_pu in range(92, 102):
        load_mem(g, snap_p)
        mx, mz, my = -1945.0 + 250 * nx, -715.0 + 250 * nz, -3225.0 + 307 * ny + 15.0
        place_mario(g, mobj, mx, my, mz, act=0x0100088C, fv=0.0, vy=-25.0, yaw=0)
        g.step_game(GamePad(0, 0, 0))
        g.step_game(GamePad(0, 0, 0))
        mp = read_mario(g)
        # Note: after T+3 lift, Mario is high above the deck (y ~ -300) and falls under gravity!
        # Let's see what (x mod 65536, y, z mod 65536) and fl_h he hits!
        fv = 262144.0 * m_pu + 1.35
        place_mario(g, mobj, mp["pos"][0], mp["pos"][1] + 5.0, mp["pos"][2], act=0x0100088C, fv=fv, vy=-25.0, yaw=0)
        g.step_game(GamePad(0, 0, 0))  # T+2: land on Pyr 1 in PU(0, 2*m_pu)
        g.step_game(GamePad(0, 0, 0))  # T+3: PU PYRAMID LIFT FIRES!!
        m2 = read_mario(g)
        x_mod = ((m2["pos"][0] + 32768.0) % 65536.0) - 32768.0
        z_mod = ((m2["pos"][2] + 32768.0) % 65536.0) - 32768.0
        in_deck_x = 3379.0 <= x_mod <= 4403.0
        print(
            f"  m_pu={m_pu:3d}: y={m2['pos'][1]:7.1f} x_mod={x_mod:7.1f} z_mod={z_mod:7.1f} fl={m2['fl_h']:7.1f} "
            f"{'<-- OVER UPPER DECK X=[3379..4403]!!' if in_deck_x else ''}"
        )


def main():
    gen = SM64GameGenerator(JP_WASM.read_bytes())
    g = gen.create_game()
    for p in load_m64_pads(V17_M64):
        g.step_game(p)
    snap17 = save_mem(g)
    test_track85_catch(g, snap17)
    test_upper_deck_landing(g, snap17)


if __name__ == "__main__":
    main()
