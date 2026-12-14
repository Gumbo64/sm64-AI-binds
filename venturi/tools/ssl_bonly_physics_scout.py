#!/usr/bin/env python3
"""SSL Literal B-Button-Only (1-bit) Physics, Geometry, Object Pool & Klepto Scout.

Pure diagnostic/inspection tool (NO search algorithm).
Uses US headless WASM from a verified power-on prefix and restricts ALL inputs
after SSL Area 1 spawn strictly to (0, 0, 0) and (0x4000, 0, 0).
"""
from __future__ import annotations

import argparse
import math
import os
import re
import struct
import sys
from collections import Counter, defaultdict

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
HOST_VENTURI = "/workspaces/sm64-combined/sm64-AI-binds/venturi"
SM64_PORT = "/workspaces/sm64-combined/sm64-binds/sm64-port"
sys.path.insert(0, os.path.join(HOST_VENTURI, "tools", "jp_port"))

from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402
import jp_core as jc  # noqa: E402

ALT_ACT1_M64 = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_act1_alt_rng_gt.m64")
ALT_ACT2_M64 = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_act2_alt_rng_gt.m64")
US_RS = os.path.join(HOST_VENTURI, "core/src/layout/us.rs")
COLLISION_A1 = os.path.join(SM64_PORT, "levels/ssl/areas/1/collision.inc.c")

B_PAD = GamePad(jc.B_BTN, 0, 0)
N_PAD = GamePad(0, 0, 0)

ACT_NAMES = {
    0x0C400201: "IDLE",
    0x0C400202: "START_SLEEPING",
    0x0C000203: "SLEEPING",
    0x0C000204: "WAKING_UP",
    0x04000440: "WALKING",
    0x00000443: "DECELERATING",
    0x00800380: "PUNCHING",
    0x00800456: "MOVE_PUNCHING",
    0x0188088A: "DIVE",
    0x00880456: "DIVE_SLIDE",
    0x00000386: "STOMACH_SLIDE_STOP",
    0x0088045C: "STOMACH_SLIDE",
    0x00840452: "BUTT_SLIDE",
    0x0000038A: "BUTT_SLIDE_STOP",
    0x01040888: "FORWARD_ROLLOUT",
    0x018008AC: "JUMP_KICK",
    0x000008AE: "CRAZY_BOX_BOUNCE",
    0x00020449: "BURNING_GROUND",
    0x0100088C: "FREEFALL",
    0x04000471: "FREEFALL_LAND",
    0x0C000232: "FREEFALL_LAND_STOP",
    0x00020466: "BONKING",
    0x010208B6: "BACKWARD_AIR_KB",
    0x00020462: "BACKWARD_GROUND_KB",
    0x00020460: "HARD_BACKWARD_GROUND_KB",
    0x010208B0: "HARD_BACKWARD_AIR_KB",
    0x00020463: "FORWARD_GROUND_KB",
    0x010208B7: "FORWARD_AIR_KB",
    0x010208B5: "SOFT_BONK",
    0x00000383: "PICKING_UP",
    0x08000207: "HOLD_IDLE",
    0x00000442: "HOLD_WALKING",
    0x80000588: "THROWING",
    0x00000387: "PLACING_DOWN",
    0x00001924: "SPAWN_NO_SPIN_AIRBORNE",
    0x00000470: "JUMP_LAND",
    0x0C000230: "JUMP_LAND_STOP",
    0x0000047A: "DIVE_PICKING_UP",
    0x108008A4: "TWIRLING",
    0x00000478: "QUICKSAND_JUMP_LAND",
    0x00020461: "HARD_FORWARD_GROUND_KB",
    0x010208B1: "HARD_FORWARD_AIR_KB",
    0x000208B2: "AIR_HIT_WALL",
    0x000008A7: "TOP_OF_POLE_JUMP",
    0x00000340: "LEDGE_GRAB",
    0x300024D0: "WATER_IDLE",
    0x300024D2: "WATER_PUNCH",
}


def act_name(a: int) -> str:
    return ACT_NAMES.get(a, f"0x{a:08x}")


def load_bhv_names() -> dict[int, str]:
    text = open(US_RS).read()
    return {int(addr, 16): name for addr, name in re.findall(r"\(0x([0-9a-fA-F]+),\s*\"([^\"]+)\"\)", text)}


def load_m64_inputs(path: str) -> list[tuple[int, int, int]]:
    data = open(path, "rb").read()
    n = (len(data) - 0x400) // 4
    return [struct.unpack_from(">Hbb", data, 0x400 + i * 4) for i in range(n)]


def read_mario(game) -> dict:
    base = jc._base_ptr(game)
    U = jc.US
    m = U["gMarioStates"]
    return {
        "level": jc.read_i16(base, U["gCurrLevelNum"]),
        "area": jc.read_i16(base, U["gCurrAreaIndex"]),
        "act": jc.read_i16(base, U["gCurrActNum"]),
        "action": jc.read_u32(base, m + jc.MARIO_action),
        "actionState": jc.read_u16(base, m + jc.MARIO_actionState),
        "actionTimer": jc.read_u16(base, m + jc.MARIO_actionTimer),
        "pos": (
            jc.read_f32(base, m + jc.MARIO_pos),
            jc.read_f32(base, m + jc.MARIO_pos + 4),
            jc.read_f32(base, m + jc.MARIO_pos + 8),
        ),
        "vel": (
            jc.read_f32(base, m + jc.MARIO_vel),
            jc.read_f32(base, m + jc.MARIO_vel + 4),
            jc.read_f32(base, m + jc.MARIO_vel + 8),
        ),
        "fv": jc.read_f32(base, m + jc.MARIO_forwardVel),
        "yaw": jc.read_i16(base, m + jc.MARIO_faceAngle + 2),
        "slideYaw": jc.read_i16(base, m + jc.MARIO_slideYaw),
        "coins": jc.read_i16(base, m + jc.MARIO_numCoins),
        "stars": jc.read_i16(base, m + jc.MARIO_numStars),
        "health": jc.read_i16(base, m + jc.MARIO_health),
        "heldObj": jc.read_u32(base, m + jc.MARIO_heldObj),
        "rng": jc.read_u16(base, U["gRandomSeed16"]),
        "gt": jc.read_u32(base, U["gGlobalTimer"]),
    }


def scan_objects(game, bhv_names: dict[int, str]) -> list[dict]:
    base = jc._base_ptr(game)
    pool = jc.US["gObjectPool"]
    out = []
    for slot in range(jc.OBJECT_COUNT):
        o = pool + slot * jc.OBJECT_SIZE
        af = jc.read_i16(base, o + jc.OBJ_activeFlags)
        if af == 0:
            continue
        bhv = jc.read_u32(base, o + jc.OBJ_behavior)
        out.append({
            "slot": slot,
            "bhv": bhv,
            "name": bhv_names.get(bhv, f"0x{bhv:08x}"),
            "pos": (
                jc.read_f32(base, o + jc.OBJ_oPosX),
                jc.read_f32(base, o + jc.OBJ_oPosY),
                jc.read_f32(base, o + jc.OBJ_oPosZ),
            ),
            "act": jc.read_i32(base, o + jc.OBJ_oAction),
            "subact": jc.read_i32(base, o + jc.OBJ_oSubAction),
            "timer": jc.read_i32(base, o + jc.OBJ_oTimer),
            "bp": jc.read_u32(base, o + jc.OBJ_oBehParams),
            "it": jc.read_u32(base, o + jc.OBJ_oInteractType),
            "fv": jc.read_f32(base, o + jc.OBJ_oForwardVel),
            "vy": jc.read_f32(base, o + jc.OBJ_oVelY),
            "yaw": jc.read_i32(base, o + jc.OBJ_oMoveAngleYaw),
            "held": jc.read_i32(base, o + jc.OBJ_oHeldState),
        })
    return out


# ---------------------------------------------------------------------------
# 1. Static SSL Area 1 Collision Parser (pyramid slopes, dunes, water, walls)
# ---------------------------------------------------------------------------
def parse_ssl_a1_collision():
    text = open(COLLISION_A1).read()
    verts = []
    for m in re.finditer(r"COL_VERTEX\(\s*(-?\d+),\s*(-?\d+),\s*(-?\d+)\s*\)", text):
        verts.append((int(m.group(1)), int(m.group(2)), int(m.group(3))))

    tris = []
    cur_surf = "UNKNOWN"
    for line in text.splitlines():
        sm = re.search(r"COL_TRI_INIT\(\s*([A-Z0-9_]+)\s*,", line)
        if sm:
            cur_surf = sm.group(1)
            continue
        tm = re.search(r"COL_TRI\(\s*(\d+),\s*(\d+),\s*(\d+)\s*\)", line)
        if tm:
            i0, i1, i2 = int(tm.group(1)), int(tm.group(2)), int(tm.group(3))
            v0, v1, v2 = verts[i0], verts[i1], verts[i2]
            e1 = (v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2])
            e2 = (v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2])
            nx = e1[1] * e2[2] - e1[2] * e2[1]
            ny = e1[2] * e2[0] - e1[0] * e2[2]
            nz = e1[0] * e2[1] - e1[1] * e2[0]
            mag = math.sqrt(nx * nx + ny * ny + nz * nz)
            if mag < 1e-6:
                continue
            nx, ny, nz = nx / mag, ny / mag, nz / mag
            cx = (v0[0] + v1[0] + v2[0]) / 3.0
            cy = (v0[1] + v1[1] + v2[1]) / 3.0
            cz = (v0[2] + v1[2] + v2[2]) / 3.0
            tris.append({
                "surf": cur_surf,
                "v": (v0, v1, v2),
                "n": (nx, ny, nz),
                "c": (cx, cy, cz),
            })

    waters = []
    for wm in re.finditer(r"COL_WATER_BOX\(\s*(\d+),\s*(-?\d+),\s*(-?\d+),\s*(-?\d+),\s*(-?\d+),\s*(-?\d+)\s*\)", text):
        waters.append(tuple(int(wm.group(i)) for i in range(1, 7)))

    return verts, tris, waters


def floor_at_xz(tris, x: float, z: float, max_y: float = 9999.0):
    best_y = -1e9
    best_t = None
    for t in tris:
        nx, ny, nz = t["n"]
        if ny <= 0.01:
            continue
        (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = t["v"]
        if x < min(x0, x1, x2) or x > max(x0, x1, x2) or z < min(z0, z1, z2) or z > max(z0, z1, z2):
            continue
        # 2D barycentric in XZ (matching SM64 find_floor orientation)
        if (z0 - z) * (x1 - x0) - (x0 - x) * (z1 - z0) < 0:
            continue
        if (z1 - z) * (x2 - x1) - (x1 - x) * (z2 - z1) < 0:
            continue
        if (z2 - z) * (x0 - x2) - (x2 - x) * (z0 - z2) < 0:
            continue
        y = -(nx * (x - x0) + nz * (z - z0)) / ny + y0
        if y <= max_y and y > best_y:
            best_y = y
            best_t = t
    return (best_y, best_t) if best_t else (None, None)


def report_geometry():
    verts, tris, waters = parse_ssl_a1_collision()
    print(f"\n=== 1. SSL AREA 1 STATIC GEOMETRY ({len(verts)} verts, {len(tris)} tris) ===")
    surf_counts = Counter(t["surf"] for t in tris)
    print("Surface types:", dict(surf_counts))
    print("Water boxes (id, x1, z1, x2, z2, y):", waters)

    # Probe key landmarks
    landmarks = [
        ("Spawn", 655, 6566),
        ("CrazyBox1", 1120, 6480),
        ("SpawnLipEast", 1250, 6566),
        ("Bobomb1", 1750, 6450),
        ("FlyGuy1", 3500, 5600),
        ("Bobomb2", 3800, 6000),
        ("Pokey1", 4602, 4622),
        ("SmallCorkBox", 5900, 3440),
        ("OasisCenter", -2200, 5500),
        ("Tweester1", -3600, 2940),
        ("KleptoStarDrop", -5550, -930),
        ("Star2_Pyramid", -2050, -580),
        ("PyramidDoor", -2048, 56),
        ("Pillar_NE", 1805, -2536),
        ("Pillar_SE", 1800, 800),
        ("Pillar_NW", -5869, -2535),
        ("Pillar_SW", -5896, 773),
        ("Klepto_T0", 2200, -2820),
        ("Klepto_T1", -6200, -2800),
        ("Klepto_T2", -6200, 1150),
    ]
    print("\nLandmark floors:")
    for name, x, z in landmarks:
        fy, ft = floor_at_xz(tris, x, z)
        if ft:
            nx, ny, nz = ft["n"]
            slope_deg = math.degrees(math.acos(max(-1.0, min(1.0, ny))))
            downhill_yaw = int(math.degrees(math.atan2(nx, nz)))
            print(f"  {name:16s} ({x:6d},{z:6d}): y={fy:7.1f} surf={ft['surf']:24s} ny={ny:.4f} ({slope_deg:4.1f} deg, downhill_yaw={downhill_yaw:+4d} deg)")
        else:
            print(f"  {name:16s} ({x:6d},{z:6d}): NO FLOOR")

    # Pyramid outer faces: pyramid centered around (-2048, y, -1024), radius ~1800
    print("\nPyramid outer face triangles (center ~ (-2048, *, -1024), cy > 80, ny > 0.05):")
    pyr_by_dir = defaultdict(list)
    for t in tris:
        cx, cy, cz = t["c"]
        nx, ny, nz = t["n"]
        if -4000 <= cx <= -100 and -3000 <= cz <= 1000 and cy > 80 and ny > 0.05:
            if abs(nx) < 0.05 and abs(nz) < 0.05:
                side = "FLAT"
            elif abs(nx) > abs(nz):
                side = "EAST(+X)" if nx > 0 else "WEST(-X)"
            else:
                side = "SOUTH(+Z)" if nz > 0 else "NORTH(-Z)"
            pyr_by_dir[(side, t["surf"], round(ny, 3))].append((cx, cy, cz, nx, ny, nz))
    for (side, surf, ny_r), lst in sorted(pyr_by_dir.items()):
        ys = [p[1] for p in lst]
        deg = math.degrees(math.acos(max(-1.0, min(1.0, ny_r))))
        print(f"  side={side:9s} surf={surf:24s} ny={ny_r:.3f} ({deg:4.1f} deg) count={len(lst):2d} y=[{min(ys):.0f}..{max(ys):.0f}]")

    # Also inspect the exact triangles near Star 2 (-2050, 1200, -580)
    print("\nTriangles near Star 2 (-2050, 1200, -580) within 600u XZ:")
    for t in tris:
        cx, cy, cz = t["c"]
        if math.hypot(cx + 2050, cz + 580) < 600 and cy > 600:
            nx, ny, nz = t["n"]
            print(f"  surf={t['surf']:22s} c=({cx:6.0f},{cy:5.0f},{cz:6.0f}) n=({nx:+.3f},{ny:+.3f},{nz:+.3f}) v={t['v']}")

    # Inspect Small Cork Box area (5900, 50, 3440): walls and steep slopes within 800u
    print("\nSmall Cork Box area (5900, 50, 3440): walls (|ny|<0.05) & slopes (0.05<ny<0.95) within 900u:")
    walls_near = 0
    slopes_near = []
    for t in tris:
        cx, cy, cz = t["c"]
        if math.hypot(cx - 5900, cz - 3440) < 900 and cy < 500:
            nx, ny, nz = t["n"]
            if abs(ny) < 0.05:
                walls_near += 1
            elif ny < 0.95:
                slopes_near.append((t["surf"], cx, cy, cz, ny))
    print(f"  walls within 900u: {walls_near}, slopes within 900u: {len(slopes_near)}")
    for s in slopes_near[:10]:
        print(f"    surf={s[0]} c=({s[1]:.0f},{s[2]:.0f},{s[3]:.0f}) ny={s[4]:.3f}")


# ---------------------------------------------------------------------------
# 2. Live US WASM Probes
# ---------------------------------------------------------------------------
def rng_steps_between(a: int, b: int, max_steps: int = 2000) -> int:
    s = a & 0xFFFF
    for k in range(max_steps + 1):
        if s == (b & 0xFFFF):
            return k
        # SM64 random_u16()
        if s == 0x560A:
            s = 0
        s0 = (s & 0xFF) << 8
        s0 ^= s
        s = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
        s0 = ((s0 & 0xFF) << 1) ^ s
        s1 = (s0 >> 1) ^ 0xFF80
        if (s0 & 1) == 0:
            s = 0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
        else:
            s = s1 ^ 0x8180
        s &= 0xFFFF
    return -1


def run_live_probes():
    bhv_names = load_bhv_names()
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    game = gen.create_game()
    inputs = load_m64_inputs(ALT_ACT1_M64)
    for b, sx, sy in inputs:
        game.step_game(GamePad(b, sx, sy))
    snap_spawn = jc.dump_mutable(gen, game)

    st0 = read_mario(game)
    print(f"\n=== 2. LIVE SSL AREA 1 OBJECT POOL @ F={len(inputs)} (rng=0x{st0['rng']:04x}, gt={st0['gt']}) ===")
    objs = scan_objects(game, bhv_names)
    by_name = Counter(o["name"] for o in objs)
    print(f"Total active objects: {len(objs)} ({len(by_name)} distinct behaviors)")
    for name, cnt in sorted(by_name.items()):
        sample = [o for o in objs if o["name"] == name]
        coords = ", ".join(f"({o['pos'][0]:.0f},{o['pos'][1]:.0f},{o['pos'][2]:.0f})" for o in sample[:4])
        extra = f" (+{cnt-4} more)" if cnt > 4 else ""
        print(f"  {name:32s} x{cnt:2d}: {coords}{extra}")

    # Advance neutrally until Mario lands & enters IDLE
    jc.restore_mutable(gen, game, snap_spawn)
    land_f = None
    for f in range(120):
        st = read_mario(game)
        if st["action"] == 0x0C400201:
            land_f = f
            break
        game.step_game(N_PAD)
    snap_idle = jc.dump_mutable(gen, game)
    st_idle = read_mario(game)
    print(
        f"\n=== 3. LANDING & NEUTRAL RNG PROFILE ===\n"
        f"Landed to IDLE at +{land_f}f: pos=({st_idle['pos'][0]:.2f},{st_idle['pos'][1]:.2f},{st_idle['pos'][2]:.2f}) "
        f"yaw={st_idle['yaw']} rng=0x{st_idle['rng']:04x} gt={st_idle['gt']}"
    )

    # Measure neutral RNG calls per frame over 120 frames
    prev_rng = st_idle["rng"]
    calls_hist = Counter()
    seq_calls = []
    for f in range(120):
        game.step_game(N_PAD)
        r = read_mario(game)["rng"]
        c = rng_steps_between(prev_rng, r, 500)
        calls_hist[c] += 1
        seq_calls.append(c)
        prev_rng = r
    print(f"Neutral 120f RNG calls/frame histogram: {dict(sorted(calls_hist.items()))}")
    print(f"First 30f neutral RNG calls/frame: {seq_calls[:30]}")

    # Measure 1-bit B-only forward locomotion speeds on flat spawn platform (60f & 120f)
    print("\n=== 4. 1-BIT B-ONLY FORWARD LOCOMOTION BENCHMARK (from IDLE @ spawn platform) ===")
    patterns = [
        ("hold_B", lambda f: True),
        ("alt_1on_1off", lambda f: (f % 2) == 0),
        ("tap_every_3f", lambda f: (f % 3) == 0),
        ("tap_every_4f", lambda f: (f % 4) == 0),
        ("tap_every_5f", lambda f: (f % 5) == 0),
        ("tap_every_6f", lambda f: (f % 6) == 0),
        ("tap_every_8f", lambda f: (f % 8) == 0),
        ("tap_every_10f", lambda f: (f % 10) == 0),
        ("tap_every_12f", lambda f: (f % 12) == 0),
        ("tap_every_15f", lambda f: (f % 15) == 0),
        ("tap_every_18f", lambda f: (f % 18) == 0),
        ("tap_every_20f", lambda f: (f % 20) == 0),
        ("tap_every_25f", lambda f: (f % 25) == 0),
        ("optimal_idle_re_tap", None),  # press B whenever action == IDLE or punching ends
    ]
    for pname, fn in patterns:
        jc.restore_mutable(gen, game, snap_idle)
        x0 = st_idle["pos"][0]
        r_prev = st_idle["rng"]
        total_rng = 0
        acts_seen = Counter()
        for f in range(120):
            st = read_mario(game)
            acts_seen[act_name(st["action"])] += 1
            if pname == "optimal_idle_re_tap":
                press = (st["action"] == 0x0C400201) or (st["action"] == 0x00800380 and st["actionState"] in (2, 4))
            else:
                press = fn(f)
            game.step_game(B_PAD if press else N_PAD)
            r_now = read_mario(game)["rng"]
            c = rng_steps_between(r_prev, r_now, 500)
            if c >= 0:
                total_rng += c
            r_prev = r_now
        st_end = read_mario(game)
        dx = st_end["pos"][0] - x0
        print(
            f"  {pname:20s}: dx={dx:6.1f}u ({dx/120:.2f} u/f) y={st_end['pos'][1]:5.1f} "
            f"yaw={st_end['yaw']:6d} held=0x{st_end['heldObj']:x} rng_calls={total_rng:4d} "
            f"acts={dict(acts_seen.most_common(4))}"
        )

    # Detailed frame-by-frame trace of single B tap & 3-hit punch combo
    print("\n=== 5. SINGLE PUNCH & 3-HIT PUNCH COMBO FRAME TRACE ===")
    jc.restore_mutable(gen, game, snap_idle)
    r_prev = st_idle["rng"]
    for f in range(45):
        press = (f in (0, 6, 12))  # try chaining 1st -> 2nd -> kick
        st = read_mario(game)
        c = rng_steps_between(r_prev, st["rng"], 500)
        r_prev = st["rng"]
        if f < 35:
            print(
                f"  f={f:2d} in={'B' if press else '.'} {act_name(st['action']):16s} "
                f"st={st['actionState']} t={st['actionTimer']:2d} x={st['pos'][0]:7.2f} fv={st['fv']:5.2f} "
                f"rng=0x{st['rng']:04x}(+{c})"
            )
        game.step_game(B_PAD if press else N_PAD)

    # 1-bit RNG sensitivity: wait w=0..15f before single B tap, measure RNG at +60f
    print("\n=== 6. 1-BIT RNG SENSITIVITY (wait w=0..15f then 1f B tap, inspect at +60f) ===")
    rngs_at_60 = {}
    for w in range(16):
        jc.restore_mutable(gen, game, snap_idle)
        for f in range(60):
            game.step_game(B_PAD if f == w else N_PAD)
        st = read_mario(game)
        rngs_at_60[w] = st["rng"]
        print(f"  wait={w:2d}f -> @+60f: rng=0x{st['rng']:04x} x={st['pos'][0]:.2f}")
    print(f"Distinct RNG states from 16 single-tap timings: {len(set(rngs_at_60.values()))}/16")

    # Long east walk/punch probe (2,000 frames) with different B-tap cadences to discover
    # Crazy Box, Bob-omb, slopes, Fly Guy, Pokey, oasis, walls, and yaw changes!
    print("\n=== 7. EASTWARD B-ONLY EXPLORATION FROM SPAWN (2,500f across B cadences) ===")
    for label, cadence, start_wait in [
        ("alt_1on_1off_w0", 2, 0),
        ("alt_1on_1off_w1", 2, 1),
        ("alt_1on_1off_w3", 2, 3),
        ("alt_1on_1off_w7", 2, 7),
        ("tap_every_5f_w0", 5, 0),
        ("tap_every_8f_w0", 8, 0),
        ("tap_every_12f_w0", 12, 0),
        ("tap_every_16f_w0", 16, 0),
    ]:
        jc.restore_mutable(gen, game, snap_idle)
        events = []
        last_yaw = st_idle["yaw"]
        last_coins = 0
        last_held = 0
        max_x = st_idle["pos"][0]
        min_z = st_idle["pos"][2]
        for f in range(2500):
            st = read_mario(game)
            x, y, z = st["pos"]
            if x > max_x:
                max_x = x
            if z < min_z:
                min_z = z
            if st["yaw"] != last_yaw and abs(((st["yaw"] - last_yaw + 32768) % 65536) - 32768) > 100:
                events.append(
                    f"f={f}: YAW {last_yaw}->{st['yaw']} ({st['yaw']*360/65536:+.1f}deg) "
                    f"act={act_name(st['action'])} pos=({x:.0f},{y:.0f},{z:.0f}) fv={st['fv']:.1f}"
                )
                last_yaw = st["yaw"]
            if st["coins"] != last_coins:
                events.append(f"f={f}: COINS {last_coins}->{st['coins']} pos=({x:.0f},{y:.0f},{z:.0f})")
                last_coins = st["coins"]
            if st["heldObj"] != last_held:
                events.append(f"f={f}: HELD 0x{last_held:x}->0x{st['heldObj']:x} act={act_name(st['action'])} pos=({x:.0f},{y:.0f},{z:.0f})")
                last_held = st["heldObj"]
            if st["level"] != 8 or st["health"] <= 0xFF:
                events.append(f"f={f}: DIED/LEFT L{st['level']} hp=0x{st['health']:x} pos=({x:.0f},{y:.0f},{z:.0f})")
                break
            press = (f >= start_wait) and (((f - start_wait) % cadence) == 0)
            game.step_game(B_PAD if press else N_PAD)
        st_end = read_mario(game)
        print(
            f"\n  [{label}] end@f={f}: pos=({st_end['pos'][0]:.0f},{st_end['pos'][1]:.0f},{st_end['pos'][2]:.0f}) "
            f"yaw={st_end['yaw']} ({st_end['yaw']*360/65536:+.1f}deg) coins={st_end['coins']} maxX={max_x:.0f} minZ={min_z:.0f}"
        )
        for ev in events[:14]:
            print(f"    {ev}")
        if len(events) > 14:
            print(f"    ... ({len(events)-14} more events)")

    # Klepto live orbit profile over 2,400 frames on alt_rng_gt seed
    print("\n=== 8. LIVE KLEPTO ORBIT PROFILE (2,400f on alt_rng_gt Act 1) ===")
    jc.restore_mutable(gen, game, snap_spawn)
    _, tris, _ = parse_ssl_a1_collision()
    min_y = 99999.0
    min_y_info = None
    min_agl = 99999.0
    min_agl_info = None
    act_transitions = []
    prev_k_act = -1
    for f in range(2400):
        objs = scan_objects(game, bhv_names)
        kl = next((o for o in objs if o["name"] == "bhvKlepto"), None)
        if kl:
            kx, ky, kz = kl["pos"]
            if ky < min_y:
                min_y = ky
                min_y_info = (f, kx, ky, kz, kl["act"])
            if f % 10 == 0:
                fy, _ = floor_at_xz(tris, kx, kz, max_y=ky + 50)
                if fy is not None:
                    agl = ky - fy
                    if agl < min_agl:
                        min_agl = agl
                        min_agl_info = (f, kx, ky, kz, fy, agl, kl["act"])
            if kl["act"] != prev_k_act:
                act_transitions.append((f, kl["act"], kx, ky, kz))
                prev_k_act = kl["act"]
        game.step_game(N_PAD)
    print(f"  Klepto min Y: {min_y_info}")
    print(f"  Klepto min AGL (above floor): {min_agl_info}")
    print(f"  Klepto action transitions (first 12):")
    for t in act_transitions[:12]:
        print(f"    f={t[0]:4d} act={t[1]} pos=({t[2]:.0f},{t[3]:.0f},{t[4]:.0f})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--geom-only", action="store_true")
    ap.add_argument("--live-only", action="store_true")
    args = ap.parse_args()
    if not args.live_only:
        report_geometry()
    if not args.geom_only:
        run_live_probes()


if __name__ == "__main__":
    main()
