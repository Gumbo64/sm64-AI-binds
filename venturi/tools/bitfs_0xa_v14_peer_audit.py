#!/usr/bin/env python3
"""Independent live JP WASM peer audit of BitFS 0xA (v13/v14) geometry, objects,
Track cycle, squish spots, and Bully 27 bounce/multi-hit/lava-interrupt ballistics.
"""
import argparse
import ctypes
import math
import os
import re
import struct
import sys
from pathlib import Path

VENTURI_DIR = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi")
SM64_PORT = Path("/workspaces/sm64-combined/sm64-binds/sm64-port")
sys.path.insert(0, str(VENTURI_DIR / "tools"))
sys.path.insert(0, str(VENTURI_DIR / "tools" / "jp_port"))

import jp_core as jc  # noqa: E402
from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402


V13_M64 = VENTURI_DIR / "runs" / "bitfs_0xa" / "v13_bully_escort_shelf_jp.m64"
V14_M64 = VENTURI_DIR / "runs" / "bitfs_0xa" / "v14_bully_dry_ramp_jp.m64"
V5_TRACK_M64 = VENTURI_DIR / "runs" / "bitfs_0xa" / "v5_track_full_hp_f3682_jp.m64"
JP_WASM = Path("/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm")

# Additional object offsets from core/src/layout/common.rs / object_fields.h
OBJ_oPosX = 0xA0
OBJ_oPosY = 0xA4
OBJ_oPosZ = 0xA8
OBJ_oVelX = 0xAC
OBJ_oVelY = 0xB0
OBJ_oVelZ = 0xB4
OBJ_oForwardVel = 0xB8
OBJ_oMoveAngleYaw = 0xC8
OBJ_oFaceAngleYaw = 0xD4
OBJ_oInteractStatus = 0x134
OBJ_oAction = 0x14C
OBJ_oTimer = 0x154
OBJ_oHomeX = 0x164
OBJ_oHomeY = 0x168
OBJ_oHomeZ = 0x16C
OBJ_hitboxRadius = 0x1F8
OBJ_hitboxHeight = 0x1FC
OBJ_oGravity = 0xE4
OBJ_oFriction = 0xEC


def load_m64_pads(path: Path):
    raw = path.read_bytes()
    if raw[:4] != b"M64\x1a":
        raise ValueError(f"Bad M64 header: {path}")
    off = 0x400 if struct.unpack_from("<I", raw, 4)[0] >= 3 else 0x200
    n = (len(raw) - off) // 4
    pads = []
    for i in range(n):
        btn, sx, sy = struct.unpack_from(">Hbb", raw, off + i * 4)
        pads.append(GamePad(btn, sx, sy))
    return pads


def bhv_table_jp():
    layout = VENTURI_DIR / "core" / "src" / "layout" / "jp.rs"
    return {
        int(addr, 16): name
        for addr, name in re.findall(r'\((0x[0-9a-f]+), "(bhv\w+)"\)', layout.read_text())
    }


def read_bytes(game, addr, n):
    return ctypes.string_at(jc._base_ptr(game) + addr, n)


def save_mem(game):
    mlen = game.memory.data_len(game.store)
    return ctypes.string_at(jc._base_ptr(game), mlen)


def load_mem(game, snap):
    ctypes.memmove(jc._base_ptr(game), snap, len(snap))


def read_f32(game, addr):
    return struct.unpack("<f", read_bytes(game, addr, 4))[0]


def read_s32(game, addr):
    return struct.unpack("<i", read_bytes(game, addr, 4))[0]


def read_u32(game, addr):
    return struct.unpack("<I", read_bytes(game, addr, 4))[0]


def read_s16(game, addr):
    return struct.unpack("<h", read_bytes(game, addr, 2))[0]


def read_u16(game, addr):
    return struct.unpack("<H", read_bytes(game, addr, 2))[0]


def write_f32(game, addr, val):
    jc.write_bytes(game, addr, struct.pack("<f", val))


def write_s32(game, addr, val):
    jc.write_bytes(game, addr, struct.pack("<i", val))


def write_u32(game, addr, val):
    jc.write_bytes(game, addr, struct.pack("<I", val))


def write_s16(game, addr, val):
    jc.write_bytes(game, addr, struct.pack("<h", val))


def obj_addr(slot):
    return jc.JP["gObjectPool"] + slot * jc.OBJECT_SIZE


def read_obj(game, slot, bhv_names):
    a = obj_addr(slot)
    af = read_s16(game, a + jc.OBJ_activeFlags)
    if af == 0:
        return None
    bhv = read_u32(game, a + jc.OBJ_behavior)
    return {
        "slot": slot,
        "active": af,
        "bhv": bhv_names.get(bhv, f"0x{bhv:06x}"),
        "pos": (read_f32(game, a + OBJ_oPosX), read_f32(game, a + OBJ_oPosY), read_f32(game, a + OBJ_oPosZ)),
        "vel": (read_f32(game, a + OBJ_oVelX), read_f32(game, a + OBJ_oVelY), read_f32(game, a + OBJ_oVelZ)),
        "fv": read_f32(game, a + OBJ_oForwardVel),
        "yaw": read_s32(game, a + OBJ_oMoveAngleYaw),
        "act": read_s32(game, a + OBJ_oAction),
        "timer": read_s32(game, a + OBJ_oTimer),
        "home": (read_f32(game, a + OBJ_oHomeX), read_f32(game, a + OBJ_oHomeY), read_f32(game, a + OBJ_oHomeZ)),
        "rad": read_f32(game, a + OBJ_hitboxRadius),
        "h": read_f32(game, a + OBJ_hitboxHeight),
        "bp": read_u32(game, a + jc.OBJ_oBehParams),
    }


def read_mario(game):
    ms = jc.JP["gMarioStates"]
    pos = struct.unpack("<3f", read_bytes(game, ms + jc.MARIO_pos, 12))
    vel = struct.unpack("<3f", read_bytes(game, ms + jc.MARIO_vel, 12))
    fv = read_f32(game, ms + jc.MARIO_forwardVel)
    act = read_u32(game, ms + jc.MARIO_action)
    yaw = read_s16(game, ms + jc.MARIO_faceAngle + 2)
    hp = read_s16(game, ms + jc.MARIO_health)
    return {"pos": pos, "vel": vel, "fv": fv, "act": act, "yaw": yaw, "hp": hp}


def parse_static_collision():
    text = (SM64_PORT / "levels" / "bitfs" / "areas" / "1" / "collision.inc.c").read_text()
    verts = []
    for m in re.finditer(r"COL_VERTEX\(\s*(-?\d+),\s*(-?\d+),\s*(-?\d+)\)", text):
        verts.append((int(m.group(1)), int(m.group(2)), int(m.group(3))))
    tris = []
    cur_surf = "UNKNOWN"
    for line in text.splitlines():
        m_init = re.search(r"COL_TRI_INIT\(\s*(\w+),", line)
        if m_init:
            cur_surf = m_init.group(1)
            continue
        m_tri = re.search(r"COL_TRI\(\s*(\d+),\s*(\d+),\s*(\d+)\)", line)
        if m_tri:
            i0, i1, i2 = int(m_tri.group(1)), int(m_tri.group(2)), int(m_tri.group(3))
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
            xs = (v0[0], v1[0], v2[0])
            ys = (v0[1], v1[1], v2[1])
            zs = (v0[2], v1[2], v2[2])
            tris.append({
                "surf": cur_surf,
                "idx": (i0, i1, i2),
                "v": (v0, v1, v2),
                "n": (nx, ny, nz),
                "xmin": min(xs), "xmax": max(xs),
                "ymin": min(ys), "ymax": max(ys),
                "zmin": min(zs), "zmax": max(zs),
            })
    return verts, tris


def audit_geometry():
    verts, tris = parse_static_collision()
    print(f"=== STATIC COLLISION AUDIT ({len(verts)} verts, {len(tris)} tris) ===")
    floors_roi = [
        t for t in tris
        if t["n"][1] > 0.01
        and t["xmax"] >= -1200 and t["xmin"] <= 1400
        and t["zmax"] >= -2400 and t["zmin"] <= 1000
        and t["ymax"] >= -3200 and t["ymin"] <= -1200
        and t["surf"] != "SURFACE_BURNING"
    ]
    print(f"Non-lava floors in ROI x[-1200..1400], z[-2400..1000], y[-3200..-1200]: {len(floors_roi)}")
    for t in sorted(floors_roi, key=lambda r: (r["ymax"], r["xmin"], r["zmin"])):
        print(
            f"  {t['surf']:22s} x=[{t['xmin']:5d},{t['xmax']:5d}] "
            f"y=[{t['ymin']:5d},{t['ymax']:5d}] z=[{t['zmin']:5d},{t['zmax']:5d}] "
            f"n=({t['n'][0]:+.3f},{t['n'][1]:+.3f},{t['n'][2]:+.3f}) idx={t['idx']}"
        )

    # Also check ALL floors in the lower level (y <= -1200) for steep ceilings or steep floors
    steep_ceils = [
        t for t in tris
        if t["n"][1] < -0.01 and t["n"][1] > -0.5
        and t["ymin"] <= -1200
    ]
    print(f"\nStatic steep ceilings (-0.5 < ny < -0.01) below y=-1200: {len(steep_ceils)}")
    for t in steep_ceils[:20]:
        print(
            f"  {t['surf']:22s} x=[{t['xmin']:5d},{t['xmax']:5d}] "
            f"y=[{t['ymin']:5d},{t['ymax']:5d}] z=[{t['zmin']:5d},{t['zmax']:5d}] "
            f"n=({t['n'][0]:+.3f},{t['n'][1]:+.3f},{t['n'][2]:+.3f})"
        )

    # Check ALL lower-level ramp/deck triangles (x in [700..3100], y in [-2800..-2100])
    print("\n=== LOWER DECK & UPPER RIM EXACT POLYGONS (x=[700..3100], y=[-2764..-2149]) ===")
    deck_tris = [
        t for t in tris
        if t["n"][1] > 0.5
        and t["xmin"] >= 700 and t["xmax"] <= 3100
        and t["ymin"] >= -2765 and t["ymax"] <= -2140
        and t["surf"] != "SURFACE_BURNING"
    ]
    for y_band, lo, hi in [("UPPER RIM (-2149)", -2160, -2140), ("RAMP 2 (-2457..-2149)", -2456, -2150), ("LOWER DECK (-2457)", -2465, -2450), ("RAMP 1 (-2764..-2457)", -2763, -2458)]:
        sub = [t for t in deck_tris if lo <= (t["ymin"] + t["ymax"]) / 2 <= hi]
        if sub:
            print(f"  {y_band}: {len(sub)} tris")
            for t in sorted(sub, key=lambda r: (r["xmin"], r["zmax"])):
                print(
                    f"    x=[{t['xmin']:5d},{t['xmax']:5d}] y=[{t['ymin']:5d},{t['ymax']:5d}] "
                    f"z=[{t['zmin']:5d},{t['zmax']:5d}] n=({t['n'][0]:+.2f},{t['n'][1]:+.2f},{t['n'][2]:+.2f}) v={t['v']}"
                )


def audit_objects_and_track():
    bhv_names = bhv_table_jp()
    gen = SM64GameGenerator(JP_WASM.read_bytes())
    game = gen.create_game()
    pads = load_m64_pads(V14_M64)
    for p in pads:
        game.step_game(p)

    print(f"\n=== LIVE JP WASM OBJECT POOL AT v14 END (f{len(pads)}) ===")
    m = read_mario(game)
    print(f"Mario: pos={tuple(round(v,2) for v in m['pos'])} fv={m['fv']:.2f} act=0x{m['act']:08x} hp=0x{m['hp']:x}")
    objs = []
    for slot in range(jc.OBJECT_COUNT):
        o = read_obj(game, slot, bhv_names)
        if o:
            objs.append(o)
    print(f"Total active objects: {len(objs)}")
    interesting = []
    for o in objs:
        b = o["bhv"]
        if any(k in b for k in ("Bully", "Track", "Pyramid", "Sinking", "Seesaw", "Goomba", "Amp", "Bobomb", "Flame", "Pole", "Elevator", "Sliding", "Squish", "Warp")):
            interesting.append(o)
    for o in interesting:
        p = tuple(round(v, 1) for v in o["pos"])
        h = tuple(round(v, 1) for v in o["home"])
        print(f"  slot {o['slot']:3d} {o['bhv']:34s} pos={str(p):26s} home={str(h):26s} act={o['act']:3d} rad={o['rad']:.0f} h={o['h']:.0f} bp=0x{o['bp']:08x}")

    # Track platform full cycle audit using v5_track_full_hp_f3682_jp.m64
    print("\n=== TRACK PLATFORM (bhvPlatformOnTrack) LIVE CYCLE AUDIT ===")
    game2 = gen.create_game()
    pads5 = load_m64_pads(V5_TRACK_M64)
    track_slot = None
    for f, p in enumerate(pads5, 1):
        game2.step_game(p)
        if f == 3100:
            for slot in range(jc.OBJECT_COUNT):
                o = read_obj(game2, slot, bhv_names)
                if o and o["bhv"] == "bhvPlatformOnTrack":
                    track_slot = slot
                    break
            print(f"Track slot in JP WASM: {track_slot}")
        if track_slot is not None and f in (3100, 3400, 3500, 3600, 3650, 3657, 3682):
            o = read_obj(game2, track_slot, bhv_names)
            print(f"  v5 f{f}: pos=({o['pos'][0]:.2f}, {o['pos'][1]:.2f}, {o['pos'][2]:.2f}) act={o['act']} timer={o['timer']} fv={o['fv']:.1f}")

    # Continue stepping neutral from v5 f3682 to measure full period & eastmost extent
    if track_slot is not None:
        max_x = -1e9
        min_x = 1e9
        max_x_f = 0
        min_x_f = 0
        east_frames = []
        for dt in range(1, 1500):
            game2.step_game(jc.NEUTRAL_PAD)
            o = read_obj(game2, track_slot, bhv_names)
            if o is None or o["bhv"] != "bhvPlatformOnTrack":
                break
            x, y, z = o["pos"]
            if x > max_x:
                max_x, max_x_f = x, len(pads5) + dt
            if x < min_x:
                min_x, min_x_f = x, len(pads5) + dt
            if x >= -700:
                east_frames.append((len(pads5) + dt, x, y, z, o["act"]))
        print(f"Track neutral sweep (1500f): min_x={min_x:.2f} (f{min_x_f}), max_x={max_x:.2f} (f{max_x_f}), east_edge_max_x={max_x+307:.2f}, top_y={-3072+205}")
        if east_frames:
            print(f"  Frames with center x >= -700: {len(east_frames)}, sample first/peak/last: {east_frames[0]}, {max(east_frames, key=lambda r: r[1])}, {east_frames[-1]}")


def sim_bully_bounce_diagnostics():
    """Test isolated JP WASM diagnostic injections (DIAGNOSTIC ONLY, NOT A RECORDING):
    1. Drop/knock Bully 27 from LOWER DECK (y=-2457) onto Sinking Platform 81 -> bounce -> Shelf (x<=0, y=-2866)!
    2. Drop/knock Bully 27 from UPPER RIM (y=-2149) onto Sinking Platform 81 -> bounce -> Shelf!
    3. Drop/knock Bully 27 from UPPER RIM onto LAVA -> bounce + lava-death interrupt!
    4. Perpendicular body-bump speed transfer > 46.47 u/f!
    """
    bhv_names = bhv_table_jp()
    gen = SM64GameGenerator(JP_WASM.read_bytes())

    # Load v14 up to end (f4475) and capture snapshot
    game = gen.create_game()
    pads14 = load_m64_pads(V14_M64)
    for p in pads14:
        game.step_game(p)
    snap14 = save_mem(game)

    # Find Bully 27 slot & Sinking Platform 81 slot
    bully_slot = None
    sink_slot = None
    for slot in range(jc.OBJECT_COUNT):
        o = read_obj(game, slot, bhv_names)
        if not o:
            continue
        if o["bhv"] == "bhvSmallBully" and o["pos"][1] < -2000:
            bully_slot = slot
        if o["bhv"] == "bhvBitfsSinkingPlatforms" and o["pos"][1] < -2000:
            sink_slot = slot
    print(f"\n=== ISOLATED BULLY BOUNCE DIAGNOSTICS (bully={bully_slot}, sink={sink_slot}) ===")
    sink = read_obj(game, sink_slot, bhv_names)
    print(f"Sinking platform {sink_slot} at v14 f4475: pos={sink['pos']}")

    def test_launch(label, bx, by, bz, fv, yaw_deg, ticks=45):
        load_mem(game, snap14)
        ba = obj_addr(bully_slot)
        yaw_s16 = int(round(yaw_deg * 65536.0 / 360.0)) & 0xFFFF
        if yaw_s16 >= 0x8000:
            yaw_s16 -= 0x10000
        write_f32(game, ba + OBJ_oPosX, bx)
        write_f32(game, ba + OBJ_oPosY, by)
        write_f32(game, ba + OBJ_oPosZ, bz)
        write_f32(game, ba + OBJ_oVelY, 0.0)
        write_f32(game, ba + OBJ_oForwardVel, fv)
        write_s32(game, ba + OBJ_oMoveAngleYaw, yaw_s16)
        write_s32(game, ba + OBJ_oAction, 2)  # BULLY_ACT_KNOCKBACK
        write_s32(game, ba + OBJ_oTimer, 0)
        # Clear knockback timer counter (0x1B0? Let's just step and observe!)
        reached_shelf = False
        bounced = False
        max_y_after_bounce = -9999.0
        min_x_alive = bx
        trace = []
        for t in range(1, ticks + 1):
            game.step_game(jc.NEUTRAL_PAD)
            o = read_obj(game, bully_slot, bhv_names)
            if not o:
                trace.append((t, "DEACT"))
                break
            x, y, z = o["pos"]
            vy = o["vel"][1]
            act = o["act"]
            if vy > 5.0:
                bounced = True
            if bounced and y > max_y_after_bounce:
                max_y_after_bounce = y
            if act != 100 and x < min_x_alive:
                min_x_alive = x
            if act != 100 and x <= 0.0 and y >= -2870.0 and -310.0 <= z <= 930.0:
                reached_shelf = True
            trace.append((t, round(x, 1), round(y, 1), round(z, 1), round(vy, 1), round(o["fv"], 1), act))
            if act == 100 and len(trace) > 2 and trace[-2][-1] == 100:
                break
        print(f"\n[{label}] start=({bx},{by},{bz}) fv={fv:.2f} yaw={yaw_deg}deg")
        print(f"  bounced={bounced} max_y_after_bounce={max_y_after_bounce:.1f} min_x_alive={min_x_alive:.1f} REACHED_SHELF={reached_shelf}")
        for row in trace:
            if row[0] in (1, 10, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 35, 40) or (isinstance(row[1], float) and (row[4] > 0 or row[1] <= 10 or row[6] == 100)):
                print(f"    t={row[0]:2d} pos=({row[1]:7.1f},{row[2]:7.1f},{row[3]:7.1f}) vy={row[4]:+6.1f} fv={row[5]:5.1f} act={row[6]}")

    # 1. From LOWER DECK southwest corner (1024, -2457, -306) westward onto sinking plat 81 -> bounce -> shelf!
    for (bx, by, bz, yaw_deg) in [
        (1025.0, -2457.0, -306.0, -90.0),
        (1025.0, -2457.0, -306.0, -85.0),
        (1025.0, -2457.0, -306.0, -80.0),
        (1025.0, -2457.0, -306.0, -75.0),
        (1025.0, -2457.0, -310.0, -70.0),
        (1100.0, -2457.0, -310.0, -82.0),
        (1200.0, -2457.0, -310.0, -85.0),
        (1025.0, -2457.0, -400.0, -78.0),
        (769.0, -2149.0, -1289.0, -10.0),
        (769.0, -2149.0, -1289.0, -15.0),
        (769.0, -2149.0, -1289.0, -20.0),
        (769.0, -2149.0, -1289.0, -25.0),
        (769.0, -2149.0, -1289.0, -35.0),
    ]:
        test_launch("SINGLE-HIT", bx, by, bz, 3392.0 / 73.0, yaw_deg)

    # Also test: what if Bully drops from lower deck at x=1434, y=-2457, z=-450 onto sinking plat (x=513, y=-3009) at high phase vs low phase?
    # And what if Bully drops from x=1030, y=-2457, z=-470 at DIFFERENT yaw angles?
    # Wait: let's check what static floor ACTUALLY exists at x=1030, z=-470 first!


if __name__ == "__main__":
    audit_geometry()
    audit_objects_and_track()
    sim_bully_bounce_diagnostics()
