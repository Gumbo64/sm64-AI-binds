#!/usr/bin/env python3
"""Zero-reference, zero-RAM-edit, 0-A-press closed-loop forward solver for Trials 31-35:
Ascent31 (Y=12,283.0) ->
  Trial 31: bhvTTCPendulum s98 midair squish-cancel (ACT_IDLE above pendulum floor -> ACT_FREEFALL)
            -> 0xA slow ledge climb onto Ascent32 (Y=12,533.0)
  Trial 32: Rollout peak frame 8 (+128u -> Y=12,661.0) into s97's SE X_PROJ/Z_PROJ integer-truncation
            vertex seam (+78u find_floor snap -> Y=12,739.0, Ascent33)
  Trial 33: Live hexagon-edge side-edge freefall air-dive recapture + pause-buffered rollout
            from s97 onto bhvTTCCog s96 (Y=12,893.0, Ascent34)
  Trial 34: Live-tracking rotating edge recapture + pause-buffered rollout
            from s96 onto bhvTTCCog s95 (Y=13,047.0, Ascent35)
  Trial 35: Live-tracking rotating edge recapture + pause-buffered rollout
            from s95 onto Ascent36 (flat deck Y=13,201.0, X=[6065, 7465], Z=[-5499, -3899]).

All transitions are 100% 0xA, zero damage (hp=640), zero RAM edits, zero reference inputs.
"""

from __future__ import annotations

import hashlib
import math
import struct
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(TOOLS_DIR / "jp_port"))

import abc_t18_backward_shoot as bs
import abc_t18_inspect as ins
import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

MAIN_VENTURI = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi")
T30_M64 = MAIN_VENTURI / "runs/abc_trials/neon_continuous_t30_0xa.m64"
WASM_PATH = MAIN_VENTURI / "runs/abc_trials/sm64_headless_abc_trials.wasm"
OUT_ABC = MAIN_VENTURI / "runs/abc_trials/neon_continuous_t35_0xa.m64"
OUT_SHARED = MAIN_VENTURI / "runs/ds_swarm/shared_notes/neon_continuous_t35_0xa.m64"

BTN_A = jc.A_BTN
BTN_B = jc.B_BTN
BTN_START = 0x1000
ACT_WALKING = 0x04000440
ACT_FREEFALL = 0x0100088C
ACT_DIVE_SLIDE = 0x00880456
ACT_FORWARD_ROLLOUT = 0x010008A6


def write_m64(path: Path, header: bytes, pads: list[tuple[int, int, int]]) -> None:
    assert all((b & BTN_A) == 0 for b, _, _ in pads), "FORBIDDEN A-PRESS DETECTED!"
    hdr = bytearray(header[:1024])
    struct.pack_into("<I", hdr, 0x18, len(pads))
    struct.pack_into("<I", hdr, 0x0C, len(pads) * 2)
    body = b"".join(struct.pack(">Hbb", b, sx, sy) for b, sx, sy in pads)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(hdr) + body)


def step(g, btn: int, sx: int, sy: int, pads: list[tuple[int, int, int]]) -> dict:
    assert (btn & BTN_A) == 0, "FORBIDDEN A-PRESS!"
    g.step_game(GamePad(btn, sx, sy))
    pads.append((btn, sx, sy))
    return ins.read_mario_ext(g)


def steer_dir(st: dict, dx: float, dz: float, mag: int = 127) -> tuple[int, int]:
    return bs.stick_for_world_dir(st["cam_yaw"], dx, dz, mag)


def walk_to(g, tx: float, tz: float, tol: float, max_f: int, pads: list[tuple[int, int, int]]) -> dict:
    st = ins.read_mario_ext(g)
    for _ in range(max_f):
        dx, dz = tx - st["pos"][0], tz - st["pos"][2]
        if math.hypot(dx, dz) <= tol:
            break
        st = step(g, 0, *steer_dir(st, dx, dz, 127), pads)
    return st


def stop_clean(g, max_f: int, pads: list[tuple[int, int, int]]) -> dict:
    st = ins.read_mario_ext(g)
    for _ in range(max_f):
        if st["fvel"] < 0.5:
            break
        st = step(g, 0, 0, 0, pads)
    return st


def get_floor_obj(g) -> int | None:
    m_addr = jc.US["gMarioStates"]
    pool = jc.US["gObjectPool"]
    fp = struct.unpack("<I", ins._read(g, m_addr + 0x68, 4))[0]
    if not fp:
        return None
    op = struct.unpack("<I", ins._read(g, fp + 0x2C, 4))[0]
    if not op:
        return None
    if op >= pool and (op - pool) % jc.OBJECT_SIZE == 0:
        return (op - pool) // jc.OBJECT_SIZE
    return None


def cog_edges(g, slot: int, cx: float, cz: float):
    pool = jc.US["gObjectPool"]
    yaw = struct.unpack("<i", ins._read(g, pool + slot * jc.OBJECT_SIZE + 0xD4, 4))[0]
    rad = (yaw & 0xFFFF) * 2.0 * math.pi / 65536.0
    c, s = math.cos(rad), math.sin(rad)
    lvs = [(307, 0), (154, 266), (-153, 266), (-306, 0), (-153, -265), (154, -265)]
    wvs = [(cx + lx * c + lz * s, cz - lx * s + lz * c) for lx, lz in lvs]
    edges = []
    for i in range(6):
        a, b = wvs[i], wvs[(i + 1) % 6]
        ex, ez = b[0] - a[0], b[1] - a[1]
        el = math.hypot(ex, ez)
        ex, ez = ex / el, ez / el
        mx, mz = 0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1])
        nx, nz = mx - cx, mz - cz
        nl = math.hypot(nx, nz)
        nx, nz = nx / nl, nz / nl
        edges.append((a, b, (ex, ez), (nx, nz), (mx, mz)))
    return edges


def unpause_dir(g, dx: float, dz: float, pads: list[tuple[int, int, int]]) -> dict:
    st = ins.read_mario_ext(g)
    pf = 0
    while st["play_mode"] != 0 and pf < 18:
        pb = BTN_START if (pf >= 2 and pf % 2 == 0) else 0
        st = step(g, pb, *steer_dir(st, dx, dz, 127), pads)
        pf += 1
    return st


def solve_t35() -> None:
    raw = T30_M64.read_bytes()
    header = raw[:1024]
    prefix_pads = list(struct.iter_unpack(">Hbb", raw[1024:]))
    gen = SM64GameGenerator(WASM_PATH.read_bytes())
    g = gen.create_game()
    for b, sx, sy in prefix_pads:
        g.step_game(GamePad(b, sx, sy))

    pads: list[tuple[int, int, int]] = []

    # --- T31: Ascent31 (Y=12,283) -> s98 Pendulum midair squish-cancel -> Ascent32 (Y=12,533) ---
    walk_to(g, 4200.0, -7050.0, tol=35.0, max_f=180, pads=pads)
    stop_clean(g, 25, pads)
    for _ in range(90):
        step(g, 0, 0, 0, pads)
    dived = False
    for _ in range(110):
        st = ins.read_mario_ext(g)
        x, y, z = st["pos"]
        if y >= 12532.9 and st["act"] == ACT_WALKING and x >= 6050.0:
            break
        if not dived:
            dx, dz = 5815.0 - x, -7040.0 - z
            sx, sy = steer_dir(st, dx, dz, 127)
            if x >= 4950.0 and st["fvel"] >= 29.0:
                step(g, BTN_B, sx, sy, pads)
                dived = True
            else:
                step(g, 0, sx, sy, pads)
        elif st["act"] == ACT_DIVE_SLIDE:
            step(g, BTN_B, *steer_dir(st, 1.0, 0.0, 127), pads)
        else:
            step(g, 0, *steer_dir(st, 1.0, 0.0, 127), pads)
    st = ins.read_mario_ext(g)
    assert st["pos"][1] >= 12532.9 and st["health"] == 640
    print(f"T31 Ascent32 (+{len(pads)}f): pos={tuple(round(v, 1) for v in st['pos'])} hp={st['health']}")

    # --- T32: Ascent32 (Y=12,533) -> s97 SE integer-truncation vertex seam (Y=12,739, Ascent33) ---
    walk_to(g, 7480.0, -7830.0, tol=40.0, max_f=160, pads=pads)
    stop_clean(g, 25, pads)
    for _ in range(21):
        step(g, 0, 0, 0, pads)
    dived = rolled = False
    rf = 0
    pads5 = [(-63, 65), (-63, 1), (-100, -127), (-68, -107), (-68, -107)]
    for _ in range(80):
        st = ins.read_mario_ext(g)
        x, y, z = st["pos"]
        dx, dz = 6755.5 - x, -6485.5 - z
        d = math.hypot(dx, dz)
        sx, sy = steer_dir(st, dx, dz, 127)
        if not dived:
            if st["fvel"] >= 29.0 and d <= 905.0:
                step(g, BTN_B, sx, sy, pads)
                dived = True
            else:
                step(g, 0, sx, sy, pads)
        elif st["act"] == ACT_DIVE_SLIDE and not rolled:
            step(g, BTN_B, sx, sy, pads)
            rolled = True
        elif rolled:
            rf += 1
            if rf == 3:
                for px, py in pads5:
                    step(g, 0, px, py, pads)
                break
            step(g, 0, sx, sy, pads)
        else:
            step(g, 0, sx, sy, pads)
    st = ins.read_mario_ext(g)
    assert get_floor_obj(g) == 97 and st["pos"][1] >= 12738.9 and st["health"] == 640
    print(f"T32 Ascent33 s97 (+{len(pads)}f): pos={tuple(round(v, 1) for v in st['pos'])} hp={st['health']}")

    # --- T33: s97 (Y=12,739) -> live hexagon-edge recapture -> s96 (Y=12,893, Ascent34) ---
    for _ in range(10):
        st = ins.read_mario_ext(g)
        step(g, 0, *steer_dir(st, 6515.0 - st["pos"][0], -6299.0 - st["pos"][2], 127), pads)
    for _ in range(5):
        st = ins.read_mario_ext(g)
        step(g, 0, *steer_dir(st, 6515.0 - st["pos"][0], -6299.0 - st["pos"][2], 40), pads)
    a, b, (ex, ez), (nx, nz), _ = cog_edges(g, 97, 6515.0, -6299.0)[0]
    dx_e, dz_e = -ex, -ez
    st_x, st_z = b[0] - 20.0 * nx + 40.0 * dx_e, b[1] - 20.0 * nz + 40.0 * dz_e
    for _ in range(28):
        st = ins.read_mario_ext(g)
        if math.hypot(st_x - st["pos"][0], st_z - st["pos"][2]) < 22.0:
            break
        step(g, 0, *steer_dir(st, st_x - st["pos"][0], st_z - st["pos"][2], 127), pads)
    for _ in range(20):
        st = ins.read_mario_ext(g)
        if st["act"] == ACT_FREEFALL:
            step(g, BTN_B | BTN_START, *steer_dir(st, -nx, -nz, 127), pads)
            unpause_dir(g, -nx, -nz, pads)
            for _ in range(3):
                s2 = ins.read_mario_ext(g)
                if s2["act"] == ACT_DIVE_SLIDE:
                    break
                step(g, 0, *steer_dir(s2, -nx, -nz, 127), pads)
            break
        step(g, 0, *steer_dir(st, dx_e + 0.08 * nx, dz_e + 0.08 * nz, 127), pads)
    s3 = ins.read_mario_ext(g)
    step(g, 0, *steer_dir(s3, 6815.0 - s3["pos"][0], -5999.0 - s3["pos"][2], 127), pads)
    s3 = ins.read_mario_ext(g)
    step(g, BTN_B, *steer_dir(s3, 6815.0 - s3["pos"][0], -5999.0 - s3["pos"][2], 127), pads)
    for _ in range(12):
        s4 = ins.read_mario_ext(g)
        if s4["pos"][1] >= 12892.0 and abs(s4["pos"][1] - s4["floor_h"]) < 1.0 and get_floor_obj(g) == 96:
            break
        step(g, 0, *steer_dir(s4, 6815.0 - s4["pos"][0], -5999.0 - s4["pos"][2], 127), pads)
    st = ins.read_mario_ext(g)
    assert get_floor_obj(g) == 96 and st["pos"][1] >= 12892.9 and st["health"] == 640
    print(f"T33 Ascent34 s96 (+{len(pads)}f): pos={tuple(round(v, 1) for v in st['pos'])} hp={st['health']}")

    # --- T34: s96 (Y=12,893) -> live-tracking rotating edge recapture -> s95 (Y=13,047, Ascent35) ---
    for _ in range(6):
        st = ins.read_mario_ext(g)
        step(g, 0, *steer_dir(st, 6600.0 - st["pos"][0], -5999.0 - st["pos"][2], 127), pads)
    for _ in range(25):
        st = ins.read_mario_ext(g)
        a, b, (ex, ez), (nx, nz), _ = cog_edges(g, 96, 6815.0, -5999.0)[3]
        dx_e, dz_e = -ex, -ez
        st_x, st_z = b[0] - 20.0 * nx + 35.0 * dx_e, b[1] - 20.0 * nz + 35.0 * dz_e
        if math.hypot(st_x - st["pos"][0], st_z - st["pos"][2]) < 22.0:
            break
        step(g, 0, *steer_dir(st, st_x - st["pos"][0], st_z - st["pos"][2], 127), pads)
    for _ in range(28):
        st = ins.read_mario_ext(g)
        a, b, (ex, ez), (nx, nz), _ = cog_edges(g, 96, 6815.0, -5999.0)[3]
        dx_e, dz_e = -ex, -ez
        if st["act"] == ACT_FREEFALL:
            step(g, BTN_B | BTN_START, *steer_dir(st, -nx, -nz, 127), pads)
            unpause_dir(g, -nx, -nz, pads)
            for _ in range(3):
                s2 = ins.read_mario_ext(g)
                if s2["act"] == ACT_DIVE_SLIDE:
                    break
                step(g, 0, *steer_dir(s2, -nx, -nz, 127), pads)
            break
        step(g, 0, *steer_dir(st, dx_e + 0.14 * nx, dz_e + 0.14 * nz, 127), pads)
    s3 = ins.read_mario_ext(g)
    ar = s3["yaw"] * math.pi / 32768.0 + math.radians(90.0)
    step(g, BTN_B, *steer_dir(s3, math.sin(ar), math.cos(ar), 127), pads)
    for _ in range(16):
        s4 = ins.read_mario_ext(g)
        if s4["pos"][1] >= 13046.0 and abs(s4["pos"][1] - s4["floor_h"]) < 1.0 and get_floor_obj(g) == 95:
            break
        ar = s4["yaw"] * math.pi / 32768.0 + math.radians(90.0)
        step(g, 0, *steer_dir(s4, math.sin(ar), math.cos(ar), 127), pads)
    st = ins.read_mario_ext(g)
    assert get_floor_obj(g) == 95 and st["pos"][1] >= 13046.9 and st["health"] == 640
    print(f"T34 Ascent35 s95 (+{len(pads)}f): pos={tuple(round(v, 1) for v in st['pos'])} hp={st['health']}")

    # --- T35: s95 (Y=13,047) -> live-tracking rotating edge recapture -> Ascent36 (Y=13,201) ---
    for _ in range(8):
        st = ins.read_mario_ext(g)
        step(g, 0, *steer_dir(st, 7015.0 - st["pos"][0], -5999.0 - st["pos"][2], 127), pads)
    for _ in range(12):
        st = ins.read_mario_ext(g)
        step(g, 0, *steer_dir(st, 7015.0 - st["pos"][0], -5999.0 - st["pos"][2], 40), pads)
    for _ in range(25):
        st = ins.read_mario_ext(g)
        a, b, (ex, ez), (nx, nz), _ = cog_edges(g, 95, 7015.0, -5999.0)[1]
        dx_e, dz_e = -ex, -ez
        st_x, st_z = b[0] - 20.0 * nx + 35.0 * dx_e, b[1] - 20.0 * nz + 35.0 * dz_e
        if math.hypot(st_x - st["pos"][0], st_z - st["pos"][2]) < 22.0:
            break
        step(g, 0, *steer_dir(st, st_x - st["pos"][0], st_z - st["pos"][2], 127), pads)
    for _ in range(28):
        st = ins.read_mario_ext(g)
        a, b, (ex, ez), (nx, nz), _ = cog_edges(g, 95, 7015.0, -5999.0)[1]
        dx_e, dz_e = -ex, -ez
        if st["act"] == ACT_FREEFALL:
            step(g, BTN_B | BTN_START, *steer_dir(st, -nx, -nz, 127), pads)
            unpause_dir(g, -nx, -nz, pads)
            for _ in range(3):
                s2 = ins.read_mario_ext(g)
                if s2["act"] == ACT_DIVE_SLIDE:
                    break
                step(g, 0, *steer_dir(s2, -nx, -nz, 127), pads)
            break
        step(g, 0, *steer_dir(st, dx_e + 0.06 * nx, dz_e + 0.06 * nz, 127), pads)
    s3 = ins.read_mario_ext(g)
    step(g, BTN_B, *steer_dir(s3, 6870.0 - s3["pos"][0], -5400.0 - s3["pos"][2], 127), pads)
    for _ in range(16):
        s4 = ins.read_mario_ext(g)
        if s4["pos"][1] >= 13200.0 and abs(s4["pos"][1] - s4["floor_h"]) < 1.0 and get_floor_obj(g) is None:
            break
        step(g, 0, *steer_dir(s4, 6870.0 - s4["pos"][0], -5400.0 - s4["pos"][2], 127), pads)
    # Settle solidly onto Ascent36 interior
    for _ in range(12):
        st = ins.read_mario_ext(g)
        step(g, 0, *steer_dir(st, 6765.0 - st["pos"][0], -5300.0 - st["pos"][2], 127), pads)
    st = ins.read_mario_ext(g)
    assert get_floor_obj(g) is None and st["pos"][1] >= 13200.9 and st["health"] == 640
    print(f"T35 Ascent36 (+{len(pads)}f): pos={tuple(round(v, 1) for v in st['pos'])} act=0x{st['act']:08x} hp={st['health']}")

    all_pads = prefix_pads + pads
    write_m64(OUT_ABC, header, all_pads)
    write_m64(OUT_SHARED, header, all_pads)
    sha = hashlib.sha256(OUT_ABC.read_bytes()).hexdigest()
    print(f"Exported {OUT_ABC} ({len(all_pads)} inputs, +{len(pads)}f from T30)")
    print(f"SHA-256: {sha}")


if __name__ == "__main__":
    solve_t35()
