#!/usr/bin/env python3
"""Verify 4 concrete SSL B-only proofs live in US WASM:
1. ACT_BURNING_GROUND up pyramid face -> direct SSL:2 grab (ZERO buttons/stick during climb!).
2. bhvBreakableBoxSmall exact Frame-900 double-trigger -> BOTH 3 yellow coins AND bhvRespawner!
3. Trace w=57f (and nearby waits) pure 1-bit B-only (ZERO RAM edits) from alt_rng_gt Act 1
   up to 10,000 frames to measure full desert traversal & milestone reachability!
4. Identify exact ambient RNG callers per frame in SSL Area 1.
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

B_PAD = GamePad(jc.B_BTN, 0, 0)
N_PAD = GamePad(0, 0, 0)


def optimal_b(st: dict) -> bool:
    return st["action"] in (0x0C400201, 0x00880456, 0x0088045C)


def yaw_deg(y: int) -> float:
    return y * 360.0 / 65536.0


def main():
    bhv_names = scout.load_bhv_names()
    _, tris, _ = scout.parse_ssl_a1_collision()
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    game = gen.create_game()
    inputs1 = scout.load_m64_inputs(scout.ALT_ACT1_M64)
    for b, sx, sy in inputs1:
        game.step_game(GamePad(b, sx, sy))
    for _ in range(39):
        game.step_game(N_PAD)
    snap_idle = jc.dump_mutable(gen, game)

    base = jc._base_ptr(game)
    U = jc.US
    m = U["gMarioStates"]
    pool = U["gObjectPool"]

    def teleport(x, y, z, yaw, action=0x0C400201):
        jc.restore_mutable(gen, game, snap_idle)
        yaw_s16 = ((yaw + 32768) % 65536) - 32768
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + m + jc.MARIO_pos), 0, x, y, z)
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + m + jc.MARIO_vel), 0, 0.0, 0.0, 0.0)
        struct.pack_into("<f", (jc.ctypes.c_uint8 * 4).from_address(base + m + jc.MARIO_forwardVel), 0, 0.0)
        struct.pack_into("<h", (jc.ctypes.c_uint8 * 2).from_address(base + m + jc.MARIO_faceAngle + 2), 0, yaw_s16)
        struct.pack_into("<I", (jc.ctypes.c_uint8 * 4).from_address(base + m + jc.MARIO_action), 0, action)
        mobj = jc.read_u32(base, m + jc.MARIO_marioObj)
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + mobj + jc.OBJ_oPosX), 0, x, y, z)

    # ------------------------------------------------------------------
    # 1. ACT_BURNING_GROUND up pyramid -> Star 2 (-2050, 1200, -580)
    # ------------------------------------------------------------------
    print("=== 1. PROOF: ACT_BURNING_GROUND CLIMBS 45-DEG PYRAMID TO STAR 2 ===")
    for sx, sz, yaw, label in [
        (-3350.0, -580.0, 16384, "WestBase(-3350,-580)->E"),
        (-3200.0, -580.0, 16384, "WestSlope(-3200,-580)->E"),
        (-2250.0, 600.0, -32768, "SouthOffDoor(-2250,600)->N"),
        (-1800.0, 600.0, -32768, "SouthEastOffDoor(-1800,600)->N"),
        (-800.0, -580.0, -16384, "EastSlope(-800,-580)->W"),
        (-2050.0, -2300.0, 0, "NorthBase(-2050,-2300)->S"),
    ]:
        fy, _ = scout.floor_at_xz(tris, sx, sz)
        teleport(sx, (fy or 0.0) + 5.0, sz, yaw, action=0x00020449)
        stars0 = scout.read_mario(game)["stars"]
        max_y = -9999.0
        min_d = 99999.0
        got = None
        for f in range(120):
            st = scout.read_mario(game)
            x, y, z = st["pos"]
            if y > max_y:
                max_y = y
            d = math.sqrt((x + 2050) ** 2 + (y - 1200) ** 2 + (z + 580) ** 2)
            if d < min_d:
                min_d = d
            if st["stars"] > stars0:
                got = (f, (round(x, 1), round(y, 1), round(z, 1)))
                break
            game.step_game(N_PAD)
        st_e = scout.read_mario(game)
        print(
            f"  {label:30s}: fy0={fy or 0:5.0f} max_y={max_y:6.1f} min_d_S2={min_d:6.1f}u "
            f"GRABBED_S2={got} end=({st_e['pos'][0]:.0f},{st_e['pos'][1]:.0f},{st_e['pos'][2]:.0f})"
        )

    # ------------------------------------------------------------------
    # 2. Small Cork Box Frame-900 Double-Trigger (3 coins + bhvRespawner!)
    #    Sweep throw angle between -45 and -90 deg (fine steps)
    # ------------------------------------------------------------------
    print("\n=== 2. PROOF: SMALL CORK BOX FRAME-900 DOUBLE-TRIGGER (3 COINS + RESPAWNER) ===")
    jc.restore_mutable(gen, game, snap_idle)
    box_slot = next(o["slot"] for o in scout.scan_objects(game, bhv_names) if o["name"] == "bhvBreakableBoxSmall")
    box_addr = pool + box_slot * jc.OBJECT_SIZE
    hits_double = []
    for deg10 in range(-750, -450, 15):  # -75.0 to -45.0 deg in 1.5 deg steps
        deg = deg10 / 10.0
        aim_yaw = int(deg * 65536 / 360)
        rad = aim_yaw * math.pi / 32768.0
        teleport(5900.0 - 90.0 * math.sin(rad), 60.0, 3440.0 - 90.0 * math.cos(rad), aim_yaw)
        grab_f = None
        rel_f = None
        broke_f = None
        coins_sp = 0
        resp_yes = False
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
                    broke_f = f - rel_f
                    objs_now = scout.scan_objects(game, bhv_names)
                    resp_yes = any(o["name"] == "bhvRespawner" for o in objs_now)
                    coins_sp = sum(1 for o in objs_now if o["name"] == "bhvMovingYellowCoin")
                    break
        if coins_sp == 3 and resp_yes:
            hits_double.append((deg, broke_f))
        if broke_f is not None and (broke_f >= 850 or (coins_sp == 3 and resp_yes) or deg10 % 60 == 0):
            print(f"  deg={deg:+6.1f}: vanished@+{broke_f:3d}f moving_coins={coins_sp} respawner={resp_yes}")

    # Now fine-scan right around the boundary where broke_f crosses 907!
    print(f"  Coarse double-trigger hits: {hits_double}")
    # Also verify mathematically via exact slope/wall distance: place box at (5900, 51, 3440) and fine-scan -60..-45
    # Find the exact transition angle from broke_f < 907 to broke_f == 907
    lo, hi = -75.0, -45.0
    for _ in range(14):
        mid = 0.5 * (lo + hi)
        aim_yaw = int(mid * 65536 / 360)
        rad = aim_yaw * math.pi / 32768.0
        teleport(5900.0 - 90.0 * math.sin(rad), 60.0, 3440.0 - 90.0 * math.cos(rad), aim_yaw)
        grab_f = None
        rel_f = None
        broke_f = None
        coins_sp = 0
        resp_yes = False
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
                    broke_f = f - rel_f
                    objs_now = scout.scan_objects(game, bhv_names)
                    resp_yes = any(o["name"] == "bhvRespawner" for o in objs_now)
                    coins_sp = sum(1 for o in objs_now if o["name"] == "bhvMovingYellowCoin")
                    break
        print(f"    bisect deg={mid:+8.4f}: vanished@+{broke_f}f coins={coins_sp} respawner={resp_yes}")
        if coins_sp == 3 and resp_yes:
            print(f"  >>> VERIFIED FRAME-900 DOUBLE-TRIGGER LIVE @ deg={mid:+.4f} (+{broke_f}f): 3 COINS + RESPAWNER! <<<")
            break
        if coins_sp == 3:
            hi = mid
        else:
            lo = mid

    # ------------------------------------------------------------------
    # 3. Trace w=57f (and w=56..60f) pure 1-bit B-only ZERO RAM EDITS for 9,000f!
    # ------------------------------------------------------------------
    print("\n=== 3. PURE 1-BIT B-ONLY (ZERO RAM EDITS) TRACE OF w=57f (9,000f) ===")
    jc.restore_mutable(gen, game, snap_idle)
    last_yaw = 16384
    for f in range(9000):
        st = scout.read_mario(game)
        x, y, z = st["pos"]
        if f % 500 == 0 or abs(((st["yaw"] - last_yaw + 32768) % 65536) - 32768) > 200:
            print(
                f"  f={f:4d} pos=({x:6.0f},{y:5.0f},{z:6.0f}) yaw={st['yaw']:+6d}({yaw_deg(st['yaw']):+6.1f}d) "
                f"act={scout.act_name(st['action']):18s} hp=0x{st['health']:x} coins={st['coins']} held=0x{st['heldObj']:x}"
            )
            last_yaw = st["yaw"]
        if st["level"] != 8 or st["health"] <= 0xFF:
            print(f"  STOPPED @ f={f}: L{st['level']} pos=({x:.0f},{y:.0f},{z:.0f}) hp=0x{st['health']:x}")
            break
        press = (f >= 57) and optimal_b(st)
        game.step_game(B_PAD if press else N_PAD)

    # ------------------------------------------------------------------
    # 4. Identify WHICH objects burn RNG on neutral frames in SSL Area 1
    #    Deactivate one behavior group at a time (diagnostic!) and measure 60f RNG calls
    # ------------------------------------------------------------------
    print("\n=== 4. AMBIENT RNG CONSUMERS PER 60 NEUTRAL FRAMES IN SSL AREA 1 (DIAGNOSTIC) ===")
    jc.restore_mutable(gen, game, snap_idle)
    r0 = scout.read_mario(game)["rng"]
    base_calls = 0
    r_prev = r0
    for _ in range(60):
        game.step_game(N_PAD)
        r_now = scout.read_mario(game)["rng"]
        base_calls += scout.rng_steps_between(r_prev, r_now, 500)
        r_prev = r_now
    print(f"  Baseline 60 neutral frames: {base_calls} RNG calls ({base_calls/60:.2f} calls/f)")

    groups = sorted(set(o["name"] for o in scout.scan_objects(game, bhv_names)) - {"bhvMario"})
    contribs = []
    for gname in groups:
        jc.restore_mutable(gen, game, snap_idle)
        objs_g = [o for o in scout.scan_objects(game, bhv_names) if o["name"] == gname]
        for o in objs_g:
            struct.pack_into("<h", (jc.ctypes.c_uint8 * 2).from_address(base + pool + o["slot"] * jc.OBJECT_SIZE + jc.OBJ_activeFlags), 0, 0)
        r_prev = scout.read_mario(game)["rng"]
        calls = 0
        for _ in range(60):
            game.step_game(N_PAD)
            r_now = scout.read_mario(game)["rng"]
            c = scout.rng_steps_between(r_prev, r_now, 500)
            if c >= 0:
                calls += c
            r_prev = r_now
        diff = base_calls - calls
        if diff != 0:
            contribs.append((diff, gname, len(objs_g)))
    contribs.sort(reverse=True)
    for diff, gname, cnt in contribs:
        print(f"  {gname:28s} (x{cnt:2d}): {diff:+4d} calls / 60f ({diff/60:+.2f} calls/f)")


if __name__ == "__main__":
    main()
