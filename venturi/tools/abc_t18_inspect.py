#!/usr/bin/env python3
"""Inspect ABC Trials 0xA geometry, objects, and mechanics across Ascent17 -> Ascent22."""

from __future__ import annotations

import ctypes
import json
import math
import struct
import sys
from collections import defaultdict
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(TOOLS_DIR / "jp_port"))

import jp_core as jc
from abc_trials_extract import TERRAIN, checked_rom, collision
from sm64_binds import SM64GameGenerator

SCRATCH = Path("/home/vscode/.gemini/antigravity-cli/brain/cf4ff078-33d9-486a-be6c-3151a16569a2/scratch/abc_trials")
WASM = SCRATCH / "sm64_headless_abc_trials.wasm"
ROM = SCRATCH / "abc_trials.z64"
REF_M64 = SCRATCH / "jongyon_iCantTurnBackTime61b_3rdEra_2.m64"
T17_M64 = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/astra_continuous_t17_0xa.m64")

# Additional object offsets (US layout)
OBJ_oVelX = 0xAC
OBJ_oVelY = 0xB0
OBJ_oVelZ = 0xB4
OBJ_oForwardVel = 0xB8
OBJ_oMoveAngleYaw = 0xC8
OBJ_oFaceAngleYaw = 0xD4
OBJ_oHomeX = 0x164
OBJ_oHomeY = 0x168
OBJ_oHomeZ = 0x16C
OBJ_oBobombFuseTimer = 0xF4  # oBobombBlinkTimer / oTimer / action fields
OBJ_oBobombBlinkTimer = 0xF4


def _read(game, addr: int, n: int) -> bytes:
    return ctypes.string_at(jc._base_ptr(game) + addr, n)


def read_obj(game, slot: int) -> dict | None:
    base = jc.US["gObjectPool"] + slot * jc.OBJECT_SIZE
    buf = _read(game, base, jc.OBJECT_SIZE)
    active = struct.unpack_from("<h", buf, jc.OBJ_activeFlags)[0]
    if active == 0:
        return None
    x, y, z = struct.unpack_from("<3f", buf, jc.OBJ_oPosX)
    vx, vy, vz = struct.unpack_from("<3f", buf, OBJ_oVelX)
    fvel = struct.unpack_from("<f", buf, OBJ_oForwardVel)[0]
    myaw = struct.unpack_from("<i", buf, OBJ_oMoveAngleYaw)[0] & 0xFFFF
    fyaw = struct.unpack_from("<i", buf, OBJ_oFaceAngleYaw)[0] & 0xFFFF
    held = struct.unpack_from("<i", buf, jc.OBJ_oHeldState)[0]
    act = struct.unpack_from("<i", buf, jc.OBJ_oAction)[0]
    sub = struct.unpack_from("<i", buf, jc.OBJ_oSubAction)[0]
    tmr = struct.unpack_from("<i", buf, jc.OBJ_oTimer)[0]
    hx, hy, hz = struct.unpack_from("<3f", buf, OBJ_oHomeX)
    bhv = struct.unpack_from("<I", buf, jc.OBJ_behavior)[0]
    itype = struct.unpack_from("<I", buf, jc.OBJ_oInteractType)[0]
    istatus = struct.unpack_from("<I", buf, jc.OBJ_oInteractStatus)[0]
    f4 = struct.unpack_from("<i", buf, 0xF4)[0]
    f8 = struct.unpack_from("<i", buf, 0xF8)[0]
    fc = struct.unpack_from("<i", buf, 0xFC)[0]
    return {
        "slot": slot,
        "active": active,
        "pos": (x, y, z),
        "vel": (vx, vy, vz),
        "fvel": fvel,
        "myaw": myaw,
        "fyaw": fyaw,
        "held": held,
        "act": act,
        "sub": sub,
        "timer": tmr,
        "home": (hx, hy, hz),
        "bhv": hex(bhv),
        "itype": hex(itype),
        "istatus": hex(istatus),
        "oF4": f4,
        "oF8": f8,
        "oFC": fc,
    }


def read_mario_ext(game) -> dict:
    ms = jc.US["gMarioStates"]
    mbuf = _read(game, ms, jc.MARIO_STATE_SIZE)
    pos = struct.unpack_from("<3f", mbuf, jc.MARIO_pos)
    vel = struct.unpack_from("<3f", mbuf, jc.MARIO_vel)
    fvel = struct.unpack_from("<f", mbuf, jc.MARIO_forwardVel)[0]
    act = struct.unpack_from("<I", mbuf, jc.MARIO_action)[0]
    act_state = struct.unpack_from("<H", mbuf, jc.MARIO_actionState)[0]
    act_timer = struct.unpack_from("<H", mbuf, jc.MARIO_actionTimer)[0]
    face_pitch, face_yaw, face_roll = struct.unpack_from("<3h", mbuf, jc.MARIO_faceAngle)
    held_ptr = struct.unpack_from("<I", mbuf, jc.MARIO_heldObj)[0]
    held_slot = (held_ptr - jc.US["gObjectPool"]) // jc.OBJECT_SIZE if held_ptr >= jc.US["gObjectPool"] else None
    floor_h = struct.unpack_from("<f", mbuf, 0x70)[0]
    ceil_h = struct.unpack_from("<f", mbuf, 0x74)[0]
    wall_ptr = struct.unpack_from("<I", mbuf, 0x64)[0]
    health = struct.unpack_from("<h", mbuf, jc.MARIO_health)[0]
    gt = struct.unpack_from("<I", _read(game, jc.US["gGlobalTimer"], 4), 0)[0]
    rng = struct.unpack_from("<H", _read(game, jc.US["gRandomSeed16"], 2), 0)[0]
    cam_yaw = struct.unpack_from("<h", _read(game, jc.US["gLakituState"] + jc.LAKITU_yaw, 2), 0)[0] & 0xFFFF
    cam_flags = struct.unpack_from("<H", _read(game, jc.US["sSelectionFlags"], 2), 0)[0]
    play_mode = struct.unpack_from("<h", _read(game, jc.US["sCurrPlayMode"], 2), 0)[0]
    return {
        "pos": pos,
        "vel": vel,
        "fvel": fvel,
        "act": act,
        "act_state": act_state,
        "act_timer": act_timer,
        "yaw": face_yaw & 0xFFFF,
        "held_slot": held_slot,
        "floor_h": floor_h,
        "ceil_h": ceil_h,
        "has_wall": wall_ptr != 0,
        "health": health,
        "gt": gt,
        "rng": rng,
        "cam_yaw": cam_yaw,
        "cam_flags": cam_flags,
        "play_mode": play_mode,
    }


def dump_terrain(ymin: float, ymax: float):
    rom = checked_rom(ROM)
    col = collision(rom, TERRAIN)
    verts = col["vertices"]
    floors = defaultdict(list)
    walls = []
    ceils = []
    for tri in col["triangles"]:
        v0, v1, v2 = [verts[i] for i in tri["indices"]]
        ys = [v0[1], v1[1], v2[1]]
        if max(ys) < ymin or min(ys) > ymax:
            continue
        ux, uy, uz = v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]
        vx, vy, vz = v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        mag = math.sqrt(nx * nx + ny * ny + nz * nz)
        if mag == 0:
            continue
        nx, ny, nz = nx / mag, ny / mag, nz / mag
        xs = [v0[0], v1[0], v2[0]]
        zs = [v0[2], v1[2], v2[2]]
        rec = (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs), round(nx, 3), round(ny, 3), round(nz, 3), tri["surface"])
        if ny > 0.01:
            floors[(min(ys), max(ys), tri["surface"], round(ny, 2))].append(rec)
        elif ny < -0.01:
            ceils.append(rec)
        else:
            walls.append(rec)

    print(f"=== STATIC FLOORS Y in [{ymin}, {ymax}] ===")
    for key in sorted(floors.keys()):
        tris = floors[key]
        # Cluster disconnected x/z components loosely by grouping tris that overlap in XZ
        clusters = []
        for t in tris:
            placed = False
            for c in clusters:
                # check overlap with margin 20
                if not (t[1] + 20 < c[0] or t[0] - 20 > c[1] or t[5] + 20 < c[4] or t[4] - 20 > c[5]):
                    c[0] = min(c[0], t[0])
                    c[1] = max(c[1], t[1])
                    c[4] = min(c[4], t[4])
                    c[5] = max(c[5], t[5])
                    c[6] += 1
                    placed = True
                    break
            if not placed:
                clusters.append([t[0], t[1], t[2], t[3], t[4], t[5], 1])
        # Merge overlapping clusters
        merged = True
        while merged:
            merged = False
            out = []
            for c in clusters:
                did = False
                for o in out:
                    if not (c[1] + 20 < o[0] or c[0] - 20 > o[1] or c[5] + 20 < o[4] or c[4] - 20 > o[5]):
                        o[0] = min(o[0], c[0])
                        o[1] = max(o[1], c[1])
                        o[4] = min(o[4], c[4])
                        o[5] = max(o[5], c[5])
                        o[6] += c[6]
                        did = True
                        merged = True
                        break
                if not did:
                    out.append(c)
            clusters = out
        for c in sorted(clusters, key=lambda r: (-r[1], r[4])):
            print(f"  Y=[{key[0]},{key[1]}] surf={key[2]} ny={key[3]} | X=[{c[0]},{c[1]}] (w={c[1]-c[0]}) Z=[{c[4]},{c[5]}] (d={c[5]-c[4]}) tris={c[6]}")

    print(f"\n=== STATIC WALLS Y in [6300, 7600] (count={len([w for w in walls if w[3]>=6300 and w[2]<=7600])}) ===")
    for w in sorted(walls, key=lambda r: (r[2], -r[1])):
        if w[3] >= 6300 and w[2] <= 7600:
            print(f"  X=[{w[0]},{w[1]}] Y=[{w[2]},{w[3]}] Z=[{w[4]},{w[5]}] n=({w[6]},{w[7]},{w[8]}) surf={w[9]}")


def pad_str(b: int, sx: int, sy: int) -> str:
    names = []
    for bit, name in [
        (0x8000, "A"), (0x4000, "B"), (0x2000, "Z"), (0x1000, "S"),
        (0x0010, "R"), (0x0008, "CU"), (0x0004, "CD"), (0x0002, "CL"), (0x0001, "CR"),
    ]:
        if b & bit:
            names.append(name)
    return f"btn={'+'.join(names) or '-':6s} st=({sx:4d},{sy:4d})"


def inspect_t17_end(gen: SM64GameGenerator):
    raw = T17_M64.read_bytes()[1024:]
    game = gen.create_game()
    for fields in struct.iter_unpack(">Hbb", raw):
        game.step_game(jc.GamePad(*fields))
    m = read_mario_ext(game)
    print(f"\n=== ASTRA CONTINUOUS T17 END (f{len(raw)//4}) ===")
    print(json.dumps(m, indent=2))
    print("\n=== ACTIVE OBJECTS Y in [6000, 9600] at T17 f7925 ===")
    for slot in range(jc.OBJECT_COUNT):
        o = read_obj(game, slot)
        if o and 6000 <= o["pos"][1] <= 9600:
            print(
                f"  slot={slot:3d} bhv={o['bhv']} pos=({o['pos'][0]:7.1f},{o['pos'][1]:7.1f},{o['pos'][2]:7.1f}) "
                f"home=({o['home'][0]:7.1f},{o['home'][1]:7.1f},{o['home'][2]:7.1f}) "
                f"act={o['act']} sub={o['sub']} tmr={o['timer']} yaw={o['myaw']} held={o['held']} oF4={o['oF4']} oF8={o['oF8']}"
            )


def inspect_reference(gen: SM64GameGenerator):
    raw = REF_M64.read_bytes()[1024:]
    pads = list(struct.iter_unpack(">Hbb", raw))
    game = gen.create_game()
    print("\n=== JONGYON REFERENCE DIAGNOSTIC (f5760..f6650: Ascent17 -> Ascent18 -> Ledge) ===")
    for i, fields in enumerate(pads[:8815]):
        game.step_game(jc.GamePad(*fields))
        f = i + 1
        # Detailed dump for Bob-omb 131 & 119 / Goomba 120 section
        if (5870 <= f <= 6100) or (6450 <= f <= 6650) or (f in (5768, 5800, 5850, 6150, 6200, 6250, 6300, 6350, 6400)):
            m = read_mario_ext(game)
            o131 = read_obj(game, 131)
            o119 = read_obj(game, 119)
            o120 = read_obj(game, 120)
            s131 = f"b131=({o131['pos'][0]:.1f},{o131['pos'][1]:.1f},{o131['pos'][2]:.1f}) a={o131['act']} t={o131['timer']} h={o131['held']} f4={o131['oF4']} y={o131['myaw']}" if o131 else "b131=NONE"
            s119 = f"b119=({o119['pos'][0]:.1f},{o119['pos'][1]:.1f},{o119['pos'][2]:.1f}) a={o119['act']} h={o119['held']}" if o119 else "b119=NONE"
            s120 = f"g120=({o120['pos'][0]:.1f},{o120['pos'][1]:.1f},{o120['pos'][2]:.1f}) a={o120['act']}" if o120 else "g120=NONE"
            extra = s131 if f <= 6100 else f"{s119} {s120}"
            print(
                f"f{f:4d} {pad_str(*fields)} | M=({m['pos'][0]:8.2f},{m['pos'][1]:7.2f},{m['pos'][2]:7.2f}) "
                f"v=({m['vel'][0]:6.2f},{m['vel'][1]:6.2f},{m['vel'][2]:6.2f}) fv={m['fvel']:6.2f} "
                f"act={m['act']:08x}[{m['act_state']}:{m['act_timer']}] yaw={m['yaw']:5d} cam={m['cam_yaw']:5d} "
                f"fl={m['floor_h']:6.1f} w={int(m['has_wall'])} hold={m['held_slot']} gt={m['gt']} | {extra}"
            )
        # Summary milestones for T19-T22
        if f in (6680, 6786, 6970, 7090, 7440, 7550, 7608, 7855, 8411, 8450, 8667, 8675, 8805):
            m = read_mario_ext(game)
            o130 = read_obj(game, 130)
            o129 = read_obj(game, 129)
            print(
                f"[SUMMARY] f{f:4d} M=({m['pos'][0]:8.1f},{m['pos'][1]:7.1f},{m['pos'][2]:7.1f}) "
                f"act={m['act']:08x} hold={m['held_slot']} | "
                f"c130={o130['pos'] if o130 else None} hh129={o129['pos'] if o129 else None}"
            )


def main():
    dump_terrain(6000, 9600)
    gen = SM64GameGenerator(WASM.read_bytes())
    inspect_t17_end(gen)
    inspect_reference(gen)


if __name__ == "__main__":
    main()
