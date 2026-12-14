#!/usr/bin/env python3
"""Verify concrete SSL B-only route mechanics live in US WASM:
1. Terrain & height grid around Klepto's star drop (-5550, 300, -930) and all 4 pillars.
2. Crazy Box #2 (-5200, 0, 1700) exact bounce sweeps to Star 2 (-2050, 1200, -580),
   Klepto midair / SW Pillar, and Klepto star drop (-5550, 300, -930).
3. Verify Klepto hit during ACT_CRAZY_BOX_BOUNCE / ACT_TWIRLING / ACT_FREEFALL.
4. Verify Small Cork Box (5900, 51, 3440) Frame-900 double-trigger (3 coins + bhvRespawner!).
5. Pure 1-bit B-only (ZERO RAM edits) forward-check from us_ssl_act1_alt_rng_gt.m64
   crossing SSL Area 1 toward Small Cork Box / Pyramid / Tweester / Crazy Box #2!

Pure diagnostic / route-verification script (NO search algorithm).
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


def yaw_deg(y: int) -> float:
    return y * 360.0 / 65536.0


def optimal_b(st: dict) -> bool:
    return st["action"] in (0x0C400201, 0x00880456, 0x0088045C)


def main():
    bhv_names = scout.load_bhv_names()
    _, tris, _ = scout.parse_ssl_a1_collision()

    # ------------------------------------------------------------------
    # 1. Terrain around Klepto star drop (-5550, 300, -930)
    # ------------------------------------------------------------------
    print("=== 1. TERRAIN AROUND KLEPTO STAR DROP (-5550, 300, -930) ===")
    for dx in (-600, -300, 0, 300, 600, 1000):
        row = []
        for dz in (-600, -300, 0, 300, 600):
            x, z = -5550 + dx, -930 + dz
            fy, ft = scout.floor_at_xz(tris, x, z)
            s = f"{fy:5.0f}" if fy is not None else " NONE"
            row.append(f"({x:5d},{z:5d}):{s}")
        print("  " + " | ".join(row))

    # Also check where the actual star sits when spawned by Klepto!
    # Wait: spawn_default_star(-5550, 300, -930) spawns bhvStarSpawnCoordinates
    # which arcs to (-5550, 300, -930) — check floor height right under it:
    # And check the coin line at (-5920, 200, -920) (5 coins!) nearby!
    fy_drop, ft_drop = scout.floor_at_xz(tris, -5550, -930)
    fy_cl, ft_cl = scout.floor_at_xz(tris, -5920, -920)
    print(f"  Exact floor @ star drop (-5550,-930): y={fy_drop} ({ft_drop['surf'] if ft_drop else None})")
    print(f"  Exact floor @ nearby coin line (-5920,-920): y={fy_cl} ({ft_cl['surf'] if ft_cl else None})")

    # ------------------------------------------------------------------
    # Boot US WASM from verified alt_rng_gt Act 1 & Act 2 prefixes
    # ------------------------------------------------------------------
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

    def teleport(x, y, z, yaw, snap=snap_idle):
        jc.restore_mutable(gen, game, snap)
        yaw_s16 = ((yaw + 32768) % 65536) - 32768
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + m + jc.MARIO_pos), 0, x, y, z)
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + m + jc.MARIO_vel), 0, 0.0, 0.0, 0.0)
        struct.pack_into("<f", (jc.ctypes.c_uint8 * 4).from_address(base + m + jc.MARIO_forwardVel), 0, 0.0)
        struct.pack_into("<h", (jc.ctypes.c_uint8 * 2).from_address(base + m + jc.MARIO_faceAngle + 2), 0, yaw_s16)
        struct.pack_into("<I", (jc.ctypes.c_uint8 * 4).from_address(base + m + jc.MARIO_action), 0, 0x0C400201)

    # ------------------------------------------------------------------
    # 2. Crazy Box #2 (-5200, 0, 1700) exact bounce sweep for Star 2 (-2050, 1200, -580)
    # ------------------------------------------------------------------
    print("\n=== 2. CRAZY BOX #2 (-5200, 0, 1700) -> STAR 2 (-2050, 1200, -580) SWEEP (DIAGNOSTIC) ===")
    best_s2 = (99999.0, None)
    got_s2 = []
    for deg in range(115, 146, 2):
        aim_yaw = int(deg * 65536 / 360)
        rad = aim_yaw * math.pi / 32768.0
        for dist_back in (110, 140):
            sx = -5200.0 - dist_back * math.sin(rad)
            sz = 1700.0 - dist_back * math.cos(rad)
            teleport(sx, 20.0, sz, aim_yaw)
            min_d = 99999.0
            min_info = None
            stars0 = scout.read_mario(game)["stars"]
            grabbed_star = None
            for f in range(280):
                st = scout.read_mario(game)
                x, y, z = st["pos"]
                d = math.sqrt((x + 2050) ** 2 + (y - 1200) ** 2 + (z + 580) ** 2)
                if d < min_d:
                    min_d = d
                    min_info = (f, x, y, z, scout.act_name(st["action"]))
                if st["stars"] > stars0:
                    grabbed_star = (f, x, y, z)
                    break
                if st["level"] != 8:
                    break
                game.step_game(B_PAD if optimal_b(st) else N_PAD)
            if grabbed_star:
                got_s2.append((deg, dist_back, grabbed_star))
            if min_d < best_s2[0]:
                best_s2 = (min_d, (deg, dist_back, min_info))
    print(f"  Direct Star 2 grabs from Crazy Box #2: {len(got_s2)} hits! Samples: {got_s2[:5]}")
    print(f"  Closest approach to Star 2: {best_s2[0]:.1f}u @ {best_s2[1]}")

    # ------------------------------------------------------------------
    # 3. Crazy Box #2 -> Klepto hit test & SW Pillar landing test
    # ------------------------------------------------------------------
    print("\n=== 3. CRAZY BOX #2 -> SW PILLAR / KLEPTO MIDAIR HIT TEST (DIAGNOSTIC) ===")
    # Check Klepto's position when Mario is near SW Pillar / Crazy Box #2!
    # Also test: if Mario grabs Crazy Box #2 aimed at Klepto (or SW Pillar), can Bounce #3 hit Klepto directly?
    # First check landing on SW Pillar (-5896, 1024, 773) or NW Pillar (-5869, 1024, -2535)
    for deg in range(-160, -100, 5):
        aim_yaw = int(deg * 65536 / 360)
        rad = aim_yaw * math.pi / 32768.0
        sx = -5200.0 - 120.0 * math.sin(rad)
        sz = 1700.0 - 120.0 * math.cos(rad)
        teleport(sx, 20.0, sz, aim_yaw)
        max_y = -9999.0
        max_p = None
        for f in range(240):
            st = scout.read_mario(game)
            if st["pos"][1] > max_y:
                max_y = st["pos"][1]
                max_p = (f, st["pos"][0], st["pos"][1], st["pos"][2], scout.act_name(st["action"]))
            if st["level"] != 8:
                break
            game.step_game(B_PAD if optimal_b(st) else N_PAD)
        st_e = scout.read_mario(game)
        print(f"  deg={deg:+4d}: peak=({max_p[1]:6.0f},{max_p[2]:5.0f},{max_p[3]:6.0f})@f={max_p[0]} end=({st_e['pos'][0]:6.0f},{st_e['pos'][1]:5.0f},{st_e['pos'][2]:6.0f})")

    # Test hitting Klepto directly during ACT_FREEFALL, ACT_JUMP_KICK, ACT_TWIRLING, ACT_DIVE
    # (NOTE: KLEPTO_ACT_STRUCK_BY_MARIO == 6!)
    print("\n  [3B] Klepto hitbox interaction test (KLEPTO_ACT_STRUCK_BY_MARIO == 6):")
    jc.restore_mutable(gen, game, snap_idle)
    objs = scout.scan_objects(game, bhv_names)
    kl = next(o for o in objs if o["name"] == "bhvKlepto")
    kl_slot = kl["slot"]
    kx, ky, kz = kl["pos"]
    print(f"    Klepto @ spawn+39f: pos=({kx:.1f},{ky:.1f},{kz:.1f}) act={kl['act']} slot={kl_slot}")
    for test_name, mario_act, dy in [
        ("FREEFALL_below", 0x0100088C, -80.0),
        ("JUMP_KICK_below", 0x018008AC, -80.0),
        ("DIVE_below", 0x0188088A, -80.0),
        ("TWIRLING_below", 0x108008A4, -80.0),
    ]:
        teleport(kx, ky + dy, kz, 0)
        struct.pack_into("<I", (jc.ctypes.c_uint8 * 4).from_address(base + m + jc.MARIO_action), 0, mario_act)
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + m + jc.MARIO_vel), 0, 0.0, 10.0, 0.0)
        hit = False
        for f in range(10):
            game.step_game(B_PAD if test_name == "JUMP_KICK_below" else N_PAD)
            kl_act = jc.read_i32(base, pool + kl_slot * jc.OBJECT_SIZE + jc.OBJ_oAction)
            if kl_act == 6:  # KLEPTO_ACT_STRUCK_BY_MARIO
                hit = True
                objs_now = scout.scan_objects(game, bhv_names)
                star = next((o for o in objs_now if "Star" in o["name"] and o["pos"][0] < -4000), None)
                print(f"    {test_name:18s}: HIT KLEPTO @ f={f}! star_obj={star['name'] if star else None} pos={star['pos'] if star else None}")
                break
        if not hit:
            kl_act = jc.read_i32(base, pool + kl_slot * jc.OBJECT_SIZE + jc.OBJ_oAction)
            print(f"    {test_name:18s}: no hit (kl_act={kl_act})")

    # Test ACT_BURNING_GROUND (0x00020449) climbing the 45-deg pyramid straight into Star 2 (-2050, 1200, -580)!
    # South face base is around z ~ +800..+1000 (pyramid center z=-1024, base half-width ~1800 -> z=+776)
    print("\n  [3C] ACT_BURNING_GROUND (fire climb) up 45-deg South pyramid face -> Star 2 (-2050, 1200, -580):")
    for start_x, start_z, yaw_a, label in [
        (-2050.0, 820.0, -32768, "SouthFace(-2050,820)->N"),
        (-3800.0, -580.0, 16384, "WestFace(-3800,-580)->E"),
        (-300.0, -580.0, -16384, "EastFace(-300,-580)->W"),
    ]:
        fy, _ = scout.floor_at_xz(tris, start_x, start_z)
        teleport(start_x, (fy or 0.0) + 5.0, start_z, yaw_a)
        # Also set Mario's object pos so step 0 doesn't snap back!
        mobj = jc.read_u32(base, m + jc.MARIO_marioObj)
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + mobj + jc.OBJ_oPosX), 0, start_x, (fy or 0.0) + 5.0, start_z)
        struct.pack_into("<I", (jc.ctypes.c_uint8 * 4).from_address(base + m + jc.MARIO_action), 0, 0x00020449)
        stars0 = scout.read_mario(game)["stars"]
        max_y = -9999.0
        min_d_s2 = 99999.0
        got_star = None
        for f in range(120):
            st = scout.read_mario(game)
            x, y, z = st["pos"]
            if y > max_y:
                max_y = y
            d = math.sqrt((x + 2050) ** 2 + (y - 1200) ** 2 + (z + 580) ** 2)
            if d < min_d_s2:
                min_d_s2 = d
            if st["stars"] > stars0:
                got_star = (f, st["pos"], scout.act_name(st["action"]))
                break
            game.step_game(N_PAD)
        st_e = scout.read_mario(game)
        print(f"    {label:26s}: max_y={max_y:6.1f} min_d_Star2={min_d_s2:6.1f}u got_star={got_star} end=({st_e['pos'][0]:.0f},{st_e['pos'][1]:.0f},{st_e['pos'][2]:.0f}) hp=0x{st_e['health']:x}")

    # ------------------------------------------------------------------
    # 4. Verify Small Cork Box (5900, 51, 3440) throw distance & Frame-900 check (FAST slot check!)
    # ------------------------------------------------------------------
    print("\n=== 4. SMALL CORK BOX (5900, 51, 3440) PHYSICS & FRAME-900 RESPAWN VERIFICATION ===")
    jc.restore_mutable(gen, game, snap_idle)
    box_slot = next(o["slot"] for o in scout.scan_objects(game, bhv_names) if o["name"] == "bhvBreakableBoxSmall")
    box_addr = pool + box_slot * jc.OBJECT_SIZE
    print(f"  Small Cork Box slot={box_slot}")

    for deg in (0, 45, 90, 135, 180, -135, -90, -45):
        aim_yaw = int(deg * 65536 / 360)
        rad = aim_yaw * math.pi / 32768.0
        teleport(5900.0 - 90.0 * math.sin(rad), 60.0, 3440.0 - 90.0 * math.cos(rad), aim_yaw)
        grab_f = None
        rel_f = None
        broke_f = None
        coins_spawned = 0
        resp_yes = False
        for f in range(1050):
            st = scout.read_mario(game)
            if grab_f is None and st["heldObj"] != 0:
                grab_f = f
            if grab_f is not None and rel_f is None and f == grab_f + 16:
                game.step_game(B_PAD)
                rel_f = f
                continue
            game.step_game(B_PAD if (grab_f is None and optimal_b(st)) else N_PAD)
            if rel_f is not None and f > rel_f + 15:
                af = jc.read_i16(base, box_addr + jc.OBJ_activeFlags)
                if af == 0:
                    broke_f = f - rel_f
                    objs_now = scout.scan_objects(game, bhv_names)
                    resp_yes = any(o["name"] == "bhvRespawner" for o in objs_now)
                    coins_spawned = sum(1 for o in objs_now if o["name"] == "bhvMovingYellowCoin")
                    break
        print(f"    throw deg={deg:+4d}: vanished@+{broke_f}f after throw, moving_coins={coins_spawned}, respawner={resp_yes}")

    # Direct east throw trajectory snapshot (fast)
    teleport(5900.0 - 90.0, 60.0, 3440.0, 16384)
    grab_f = None
    rel_f = None
    for f in range(950):
        st = scout.read_mario(game)
        if grab_f is None and st["heldObj"] != 0:
            grab_f = f
        if grab_f is not None and rel_f is None and f == grab_f + 16:
            game.step_game(B_PAD)
            rel_f = f
            continue
        game.step_game(B_PAD if (grab_f is None and optimal_b(st)) else N_PAD)
        if rel_f is not None and (f - rel_f) in (20, 100, 300, 600, 895, 915, 920):
            af = jc.read_i16(base, box_addr + jc.OBJ_activeFlags)
            if af != 0:
                bx = jc.read_f32(base, box_addr + jc.OBJ_oPosX)
                by = jc.read_f32(base, box_addr + jc.OBJ_oPosY)
                bz = jc.read_f32(base, box_addr + jc.OBJ_oPosZ)
                bfv = jc.read_f32(base, box_addr + jc.OBJ_oForwardVel)
                bs = f"pos=({bx:.1f},{by:.1f},{bz:.1f}) fv={bfv:.3f}"
            else:
                bs = "GONE"
            resp_yes = any(o["name"] == "bhvRespawner" for o in scout.scan_objects(game, bhv_names))
            print(f"    east throw +{f-rel_f:3d}f: box={bs} respawner={resp_yes}")

    # ------------------------------------------------------------------
    # 5. Pure 1-bit B-only (ZERO RAM edits!) forward-check from alt_rng_gt Act 1
    #    Test w=35f, w=36f, w=32f, w=13f for 4,000 frames to see where Mario goes!
    # ------------------------------------------------------------------
    print("\n=== 5. PURE 1-BIT B-ONLY FORWARD-CHECK (ZERO RAM EDITS, 4,500f FROM SPAWN) ===")
    for w in (32, 35, 36, 13, 50, 57):
        jc.restore_mutable(gen, game, snap_idle)
        min_d_cork = 99999.0
        min_d_pyr = 99999.0
        min_d_tw = 99999.0
        min_d_cb2 = 99999.0
        best_pts = {}
        for f in range(4500):
            st = scout.read_mario(game)
            x, y, z = st["pos"]
            if st["level"] != 8 or st["health"] <= 0xFF:
                break
            d_cork = math.hypot(x - 5900, z - 3440)
            d_pyr = math.hypot(x + 2048, z + 580)
            d_tw = math.hypot(x + 3600, z - 2940)
            d_cb2 = math.hypot(x + 5200, z - 1700)
            if d_cork < min_d_cork:
                min_d_cork = d_cork
                best_pts["cork"] = (f, x, y, z, st["yaw"])
            if d_pyr < min_d_pyr:
                min_d_pyr = d_pyr
                best_pts["pyr"] = (f, x, y, z, st["yaw"])
            if d_tw < min_d_tw:
                min_d_tw = d_tw
                best_pts["tw"] = (f, x, y, z, st["yaw"])
            if d_cb2 < min_d_cb2:
                min_d_cb2 = d_cb2
                best_pts["cb2"] = (f, x, y, z, st["yaw"])
            press = (f >= w) and optimal_b(st)
            game.step_game(B_PAD if press else N_PAD)
        st_e = scout.read_mario(game)
        print(
            f"  w={w:2d}f end@f={f:4d} pos=({st_e['pos'][0]:6.0f},{st_e['pos'][1]:5.0f},{st_e['pos'][2]:6.0f}) "
            f"yaw={yaw_deg(st_e['yaw']):+6.1f}d hp=0x{st_e['health']:x} coins={st_e['coins']} "
            f"| minD: cork={min_d_cork:.0f}u pyr={min_d_pyr:.0f}u tw={min_d_tw:.0f}u cb2={min_d_cb2:.0f}u"
        )


if __name__ == "__main__":
    main()
