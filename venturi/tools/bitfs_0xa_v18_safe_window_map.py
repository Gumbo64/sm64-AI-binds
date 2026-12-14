#!/usr/bin/env python3
"""Diagnostic Inverse-Geometry Map:
Find the EXACT (P84_norm, Bully_pos, Bully_yaw, Mario_pos, Mario_yaw) region
where a live non-attack ACT_WALKING bump on OOB Bully 27 (y_B = -3181 or -3161):
  1. Strictly increases Bully oForwardVel (dv >= +2.0 u/f from 46.4658),
  2. Keeps Bully 100% OOB (y_B unchanged, act == 2) for 40+ frames afterward, AND
  3. Keeps Mario 100% ALIVE (no lava burn, HP == 0x280) recovering onto Pyramid 1!

This tells us the EXACT physical target state to steer into from power-on!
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
from bitfs_0xa_oob_battery_v17_export import OUT_M64 as V17_M64, steer_to  # noqa: E402
from bitfs_0xa_v18_extract_and_squish_diag import place_mario, build_pyr1_snap  # noqa: E402
from bitfs_0xa_v18_multicharge_chain import is_oob  # noqa: E402


def main():
    gen = SM64GameGenerator(JP_WASM.read_bytes())
    g = gen.create_game()
    for p in load_m64_pads(V17_M64):
        g.step_game(p)
    snap17 = save_mem(g)
    mobj = ru32(g, MS_MARIO_OBJ)
    b_addr = obj_addr(27)

    # Test 3 Bully positions:
    #   (A) v17 anchor (-1710.66, -3181, -378.96), axis N-S (yaw=0 or 32768)
    #   (B) South-Rim #0 (-1772.8, -3181, -315.3), axis E-W (yaw=16384 or -16384)
    #   (C) South-Rim midpoint (-1945.0, -3181, -330.0), axis E-W (yaw=16384)
    #   (D) Shallow South-Rim (-1945.0, -3161, -330.0), axis E-W (yaw=16384)
    cases = [
        ("A: v17 SE (-1710.7,-3181,-379) N-S", -1710.66, -3181.0, -378.96, 0,      (0.18, 0.85, 0.35)),
        ("B: SouthRim0 (-1772.8,-3181,-315) E-W", -1772.8, -3181.0, -315.3, 16384, (0.05, 0.88, 0.42)),
        ("C: SouthMid (-1945,-3181,-330) E-W", -1945.0, -3181.0, -330.0, 16384,    (0.00, 0.90, 0.43)),
        ("D: SouthMid (-1945,-3161,-330) E-W", -1945.0, -3161.0, -330.0, 16384,    (0.00, 0.94, 0.34)),
    ]

    for label, bx, by, bz, byaw, (nx, ny, nz) in cases:
        L = math.sqrt(nx * nx + ny * ny + nz * nz)
        snap_p = build_pyr1_snap(g, snap17, nx / L, ny / L, nz / L)
        safe_hits = []
        fail_counts = {"no_coll": 0, "fv_drop": 0, "lava": 0, "ext": 0}
        # Sweep Mario contact offsets around (bx, bz) at dist=95u, heading toward Bully,
        # checking BOTH Bully parities (byaw and byaw + 32768)!
        for b_dir in (byaw, (byaw + 32768) & 0xFFFF):
            for m_ang_deg in range(0, 360, 15):
                ar = math.radians(m_ang_deg)
                # Mario 95u away from Bully along -ar, facing +ar (into Bully!) at fv=32!
                mx = bx - 48.0 * math.sin(ar)
                mz = bz - 48.0 * math.cos(ar)
                my = by + 112.0  # inside Bully hitbox height (123u) & above lava (-3069/-3049)!
                load_mem(g, snap_p)
                myaw = int(round(ar * 32768.0 / math.pi)) & 0xFFFF
                if myaw >= 32768:
                    myaw -= 65536
                place_mario(g, mobj, mx, my, mz, act=0x04000440, fv=32.0, vy=0.0, yaw=myaw)
                wf32(g, b_addr + OBJ_oPosX, bx)
                wf32(g, b_addr + OBJ_oPosY, by)
                wf32(g, b_addr + OBJ_oPosZ, bz)
                wf32(g, b_addr + OBJ_oForwardVel, 46.4658)
                ws32(g, b_addr + OBJ_oMoveAngleYaw, b_dir)
                ws32(g, b_addr + OBJ_oAction, 2)

                g.step_game(GamePad(0, 0, 0))
                m1, b1 = read_mario(g), read_obj(g, 27)
                if abs(b1["fv"] - 46.4658) < 0.1:
                    fail_counts["no_coll"] += 1
                    continue
                if b1["fv"] <= 46.4658 + 1.5:
                    fail_counts["fv_drop"] += 1
                    continue
                # Must actually be on Pyramid 1 (fl > -3070.5)!
                if m1["fl_h"] <= -3070.5 or m1["act"] == 0x010208B7 or m1["hp"] < 0x100:
                    fail_counts["lava"] += 1
                    continue
                if not is_oob(b1):
                    fail_counts["ext"] += 1
                    continue
                # Now steer uphill for 35 frames!
                ok = True
                fkind = None
                for _ in range(35):
                    g.step_game(steer_to(g, -1945.0, -715.0, mag=80))
                    mr, br = read_mario(g), read_obj(g, 27)
                    if not is_oob(br):
                        ok = False
                        fkind = "ext"
                        break
                    if mr["act"] == 0x010208B7 or mr["hp"] < 0x100:
                        ok = False
                        fkind = "lava"
                        break
                if not ok:
                    fail_counts[fkind] += 1
                else:
                    safe_hits.append((b1["fv"], m_ang_deg, b_dir, (round(mx, 1), round(mz, 1)), (round(m1["pos"][0], 1), round(m1["pos"][1], 1), round(m1["pos"][2], 1)), round(m1["fv"], 1), hex(m1["act"])))
        safe_hits.sort(key=lambda x: -x[0])
        print(f"=== {label} === SAFE={len(safe_hits)}, fails={fail_counts}")
        for sh in safe_hits[:4]:
            print("  SAFE:", sh)


if __name__ == "__main__":
    main()
