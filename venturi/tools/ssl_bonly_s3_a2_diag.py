#!/usr/bin/env python3
"""Export strict 1-bit L8A2 farthest-reachable checkpoint (0, 0, 2677) at the central railing,
plus run diagnostic probes on L8A2 Upper Entrance (0, 5500, 256) and elevator bottom (0, 128, 256).
"""
from __future__ import annotations

import os
import struct
import sys

HOST_VENTURI = "/workspaces/sm64-combined/sm64-AI-binds/venturi"
sys.path.insert(0, os.path.join(HOST_VENTURI, "tools", "jp_port"))
sys.path.insert(0, os.path.join(HOST_VENTURI, "tools"))

from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402
import jp_core as jc  # noqa: E402
import ssl_bonly_make_alt_seeds as seeds  # noqa: E402
import ssl_bonly_physics_scout as scout  # noqa: E402
import ssl_bonly_s2_pyramid_milestones as pm  # noqa: E402

B_PAD = pm.B_PAD
N_PAD = pm.N_PAD
ACT2_SEED_LEN = 69382


def main() -> None:
    entry_m64 = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_s3_bonly_area2_entry_VERIFIED.m64")
    hdr, base_inputs = seeds.load_m64(entry_m64)
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    game = gen.create_game()
    for b, sx, sy in base_inputs:
        game.step_game(GamePad(b, sx, sy))

    # 1. Drive strict 1-bit straight to the L8A2 railing (0.0, 0.0, 2677.0)
    suf: list[tuple[int, int, int]] = []
    min_z = 9999.0
    last_progress = 0
    for f in range(2500):
        st = scout.read_mario(game)
        p = pm.optimal_b(st)
        suf.append((jc.B_BTN, 0, 0) if p else (0, 0, 0))
        game.step_game(B_PAD if p else N_PAD)
        st2 = scout.read_mario(game)
        if st2["pos"][2] < min_z - 0.1:
            min_z = st2["pos"][2]
            last_progress = f + 1
        if f - last_progress > 40 and st2["action"] in (0x0C400201, 0x0C400205):
            break

    st_rail = scout.read_mario(game)
    all_inputs = base_inputs + suf
    for i in range(ACT2_SEED_LEN, len(all_inputs)):
        b, sx, sy = all_inputs[i]
        assert sx == 0 and sy == 0 and (b & ~jc.B_BTN) == 0, f"Illegal at {i}"

    out_rail = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_s3_bonly_area2_railing_VERIFIED.m64")
    seeds.save_m64(out_rail, hdr, all_inputs)
    print(
        f"[CHECKPOINT L8A2 RAILING] {out_rail}\n"
        f"  total={len(all_inputs)}f (railing_steps={len(suf)}f) pos=({st_rail['pos'][0]:.1f}, {st_rail['pos'][1]:.1f}, {st_rail['pos'][2]:.1f}) "
        f"yaw={st_rail['yaw']*180/32768:.2f}deg hp=0x{st_rail['health']:x} coins={st_rail['coins']} "
        f"stars={st_rail['stars']} act={scout.act_name(st_rail['action'])}",
        flush=True,
    )

    # 2. Diagnostic ONLY (RAM teleport, never saved): test Upper Entrance (0, 5500, 256) yaw=180!
    snap_a2 = jc.dump_mutable(gen, game)
    base = jc._base_ptr(game)
    U = jc.US
    m = U["gMarioStates"]

    def tp(x, y, z, yaw_deg):
        jc.restore_mutable(gen, game, snap_a2)
        yaw_s16 = int(round(yaw_deg * 32768.0 / 180.0))
        yaw_s16 = ((yaw_s16 + 32768) % 65536) - 32768
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + m + jc.MARIO_pos), 0, x, y, z)
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + m + jc.MARIO_vel), 0, 0.0, 0.0, 0.0)
        struct.pack_into("<f", (jc.ctypes.c_uint8 * 4).from_address(base + m + jc.MARIO_forwardVel), 0, 0.0)
        struct.pack_into("<h", (jc.ctypes.c_uint8 * 2).from_address(base + m + jc.MARIO_faceAngle + 2), 0, yaw_s16)
        struct.pack_into("<I", (jc.ctypes.c_uint8 * 4).from_address(base + m + jc.MARIO_action), 0, 0x0C400201)
        mobj = jc.read_u32(base, m + jc.MARIO_marioObj)
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + mobj + jc.OBJ_oPosX), 0, x, y, z)

    print("\n=== DIAGNOSTIC: Upper Entrance (0, 5500, 256) yaw=-180 ===", flush=True)
    tp(0.0, 5050.0, 256.0, -180.0)
    for f in range(800):
        st = scout.read_mario(game)
        game.step_game(B_PAD if pm.optimal_b(st) else N_PAD)
        st2 = scout.read_mario(game)
        if f in (0, 50, 100, 200, 400, 799) or st2["stars"] != st["stars"] or st2["health"] < 0x100:
            print(
                f"  f={f+1:3d}: pos=({st2['pos'][0]:6.1f},{st2['pos'][1]:6.1f},{st2['pos'][2]:6.1f}) "
                f"yaw={st2['yaw']*180/32768:.1f} hp=0x{st2['health']:x} stars={st2['stars']} act={scout.act_name(st2['action'])}",
                flush=True,
            )
            if st2["health"] < 0x100 or st2["stars"] != st["stars"]:
                break

    print("\n=== DIAGNOSTIC: Upper Entrance neutral ride elevator down (700f), then optimal_b ===", flush=True)
    tp(0.0, 5050.0, 256.0, -180.0)
    for f in range(1200):
        st = scout.read_mario(game)
        game.step_game(B_PAD if (f >= 700 and pm.optimal_b(st)) else N_PAD)
        st2 = scout.read_mario(game)
        if f in (0, 100, 300, 500, 699, 750, 900, 1199) or st2["stars"] != st["stars"] or st2["health"] < 0x100:
            print(
                f"  f={f+1:4d}: pos=({st2['pos'][0]:6.1f},{st2['pos'][1]:6.1f},{st2['pos'][2]:6.1f}) "
                f"yaw={st2['yaw']*180/32768:.1f} hp=0x{st2['health']:x} stars={st2['stars']} act={scout.act_name(st2['action'])}",
                flush=True,
            )
            if st2["health"] < 0x100 or st2["stars"] != st["stars"]:
                break


if __name__ == "__main__":
    main()
