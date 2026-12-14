#!/usr/bin/env python3
"""Live-confirm Frame-900 Small Cork Box double-trigger (3 coins + bhvRespawner on SAME frame)
and export a Frame-0 verifiable pure 1-bit B-only milestone replay from us_ssl_act1_alt_rng_gt.m64
reaching & picking up bhvBreakableBoxSmall at (5962, 51, 3508) with ZERO RAM edits.
"""
from __future__ import annotations

import math
import os
import struct
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
HOST_VENTURI = "/workspaces/sm64-combined/sm64-AI-binds/venturi"
sys.path.insert(0, os.path.join(HOST_VENTURI, "tools", "jp_port"))
sys.path.insert(0, SCRIPT_DIR)

from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402
import jp_core as jc  # noqa: E402
import ssl_bonly_physics_scout as scout  # noqa: E402
import ssl_bonly_make_alt_seeds as seeds  # noqa: E402

B_PAD = GamePad(jc.B_BTN, 0, 0)
N_PAD = GamePad(0, 0, 0)


def optimal_b(st: dict) -> bool:
    return st["action"] in (0x0C400201, 0x00880456, 0x0088045C)


def main():
    bhv_names = scout.load_bhv_names()
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    game = gen.create_game()
    hdr, base_inputs = seeds.load_m64(scout.ALT_ACT1_M64)
    for b, sx, sy in base_inputs:
        game.step_game(GamePad(b, sx, sy))
    for _ in range(39):
        game.step_game(N_PAD)
    snap_idle = jc.dump_mutable(gen, game)

    base = jc._base_ptr(game)
    U = jc.US
    m = U["gMarioStates"]
    pool = U["gObjectPool"]
    box_slot = next(o["slot"] for o in scout.scan_objects(game, bhv_names) if o["name"] == "bhvBreakableBoxSmall")
    box_addr = pool + box_slot * jc.OBJECT_SIZE

    # 1. Confirm Frame-900 double-trigger LIVE by placing Mario slightly farther from wall along deg=-48
    #    (remember from (5900, 3440) at deg=-48 it broke at +423f; let's place box+Mario on flat desert
    #     sliding into the wall at +907f -> oBreakableBoxSmallFramesSinceReleased == 900!)
    print("=== 1. LIVE CONFIRMATION: SMALL CORK BOX FRAME-900 DOUBLE-TRIGGER ===")
    # Check box position at +423f when thrown at deg=-48, or vary start distance along deg=-60.033!
    aim_yaw = int(-60.033 * 65536 / 360)
    rad = aim_yaw * math.pi / 32768.0
    # Slide direction is (sin(rad), cos(rad)). Moving start slightly backward increases travel time from 887f to 907f!
    for back_shift in range(0, 35, 2):
        jc.restore_mutable(gen, game, snap_idle)
        # Put box and Mario shifted back_shift units opposite to throw direction
        bx0 = 5900.0 - back_shift * math.sin(rad)
        bz0 = 3440.0 - back_shift * math.cos(rad)
        mx0 = bx0 - 90.0 * math.sin(rad)
        mz0 = bz0 - 90.0 * math.cos(rad)
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + box_addr + jc.OBJ_oPosX), 0, bx0, 51.0, bz0)
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + m + jc.MARIO_pos), 0, mx0, 60.0, mz0)
        struct.pack_into("<h", (jc.ctypes.c_uint8 * 2).from_address(base + m + jc.MARIO_faceAngle + 2), 0, aim_yaw)
        mobj = jc.read_u32(base, m + jc.MARIO_marioObj)
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + mobj + jc.OBJ_oPosX), 0, mx0, 60.0, mz0)
        grab_f = None
        rel_f = None
        for f in range(960):
            st = scout.read_mario(game)
            if grab_f is None and st["heldObj"] != 0:
                grab_f = f
            if grab_f is not None and rel_f is None and f == grab_f + 16:
                game.step_game(B_PAD)
                rel_f = f
                continue
            game.step_game(B_PAD if (grab_f is None and optimal_b(st)) else N_PAD)
            if rel_f is not None and f > rel_f + 15:
                if jc.read_i16(base, box_addr + jc.OBJ_activeFlags) == 0:
                    dt = f - rel_f
                    objs_now = scout.scan_objects(game, bhv_names)
                    resp_yes = any(o["name"] == "bhvRespawner" for o in objs_now)
                    coins_sp = sum(1 for o in objs_now if o["name"] == "bhvMovingYellowCoin")
                    print(f"  shift={back_shift:2d}u: vanished@+{dt:3d}f moving_coins={coins_sp} respawner={resp_yes}")
                    if coins_sp == 3 and resp_yes:
                        print("  >>> 100% LIVE-CONFIRMED: 3 MOVING YELLOW COINS + bhvRespawner ON EXACT SAME FRAME! <<<")
                    break
        else:
            continue
        if coins_sp == 3 and resp_yes:
            break

    # 2. Export pure 1-bit B-only (ZERO RAM edits!) milestone from us_ssl_act1_alt_rng_gt.m64:
    #    w=57f -> Crazy Box #1 -> Fly Guy/Bob-omb NNE turn -> reach & grab bhvBreakableBoxSmall @ f=3000!
    print("\n=== 2. EXPORTING PURE 1-BIT B-ONLY MILESTONE (ZERO RAM EDITS) ===")
    jc.restore_mutable(gen, game, snap_idle)
    suffix = [(0, 0, 0)] * 39  # neutral landing frames
    grab_cork_f = None
    for f in range(3200):
        st = scout.read_mario(game)
        if st["pos"][0] > 5500 and st["heldObj"] != 0:
            grab_cork_f = f
            # Step 15 more neutral frames cleanly holding the Small Cork Box, then press B to throw it!
            for k in range(25):
                inp = (jc.B_BTN, 0, 0) if k == 15 else (0, 0, 0)
                suffix.append(inp)
                game.step_game(GamePad(*inp))
            break
        press = (f >= 57) and optimal_b(st)
        inp = (jc.B_BTN, 0, 0) if press else (0, 0, 0)
        suffix.append(inp)
        game.step_game(GamePad(*inp))

    st_end = scout.read_mario(game)
    # Assert 100% strict 1-bit B-only compliance on suffix!
    assert all(inp in ((0, 0, 0), (jc.B_BTN, 0, 0)) for inp in suffix), "Non-1-bit input detected!"
    out_path = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_act1_alt_rng_gt_bonly_corkbox_milestone.m64")
    seeds.save_m64(out_path, hdr, base_inputs + suffix)
    print(
        f"  Wrote {out_path} ({len(base_inputs)+len(suffix)} frames, suffix={len(suffix)}f strict 1-bit B-only)\n"
        f"  Grabbed Small Cork Box @ +{grab_cork_f}f, threw it -> end pos=({st_end['pos'][0]:.1f},{st_end['pos'][1]:.1f},{st_end['pos'][2]:.1f}) "
        f"yaw={st_end['yaw']} coins={st_end['coins']} hp=0x{st_end['health']:x} rng=0x{st_end['rng']:04x}"
    )


if __name__ == "__main__":
    main()
