#!/usr/bin/env python3
"""Zero-reference, zero-RAM-edit, 0-A-press closed-loop forward solver for Trials 27-30:
Ascent27 (Y=10,777.0) -> TTC Rotating Solid gauntlet:
  slot 101 (top Y=11,316.0, Ascent28)
  -> slot 100 (top Y=11,715.0, Ascent29)
  -> slot 99  (top Y=12,062.0, Ascent30)
  -> Ascent31 (flat deck Y=12,283.0, X=[1665, 5665], Z=[-7899, -6299]).

Core 0xA SM64 mechanics:
1. Diagonal NE dive + rollout from Ascent27 SW bypasses s101's vertical X=531 west wall and snaps
   onto s101's rising south tilted face (+78u find_floor snap at r101=2400).
2. Side-Edge Freefall Air-Dive Recapture + 1-frame Pause-Buffered Rollout:
   Grazing off s101's east edge (X=930.2, yaw=32422) into ACT_FREEFALL (vel[1]=0), pressing B|START
   with full inward stick (-X) recaptures s101 in ACT_DIVE_SLIDE at Z=-6334 with fv=44.7; releasing B
   while paused enables a frame-0 rollout (16f flight, Z=-6334 -> -7100) snapping directly onto s100's
   rising south face (r100=2400, Y=11,367 -> rides to Y=11,715).
3. Side-edge recapture along s100's south edge heading east -> rollout east onto s99's rising west
   edge + 0xA slow ledge climb onto flat s99 (Y=12,062.0, hp=640).
4. Orbiting s99 to build fv=32 and sprinting east onto s99's rotating crest (Y=12,127.5) -> uphill
   1-frame dive-slide + pause-buffered air-braked rollout (4f back stick) clears Ascent31's lowerWall
   at peak Y=12,263.6 (+30u > 12,283.0) -> lands cleanly on Ascent31 (1672.0, 12283.0, -7205.6), hp=640.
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
T25_M64 = MAIN_VENTURI / "runs/abc_trials/neon_continuous_t25_0xa.m64"
WASM_PATH = MAIN_VENTURI / "runs/abc_trials/sm64_headless_abc_trials.wasm"
OUT_ABC = MAIN_VENTURI / "runs/abc_trials/neon_continuous_t30_0xa.m64"
OUT_SHARED = MAIN_VENTURI / "runs/ds_swarm/shared_notes/neon_continuous_t30_0xa.m64"

BTN_A = jc.A_BTN
BTN_B = jc.B_BTN
BTN_START = 0x1000
ACT_WALKING = 0x04000440
ACT_FREEFALL = 0x0100088C
ACT_DIVE = 0x0188088A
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


def unpause_clean(g, st: dict, dx: float, dz: float, pads: list[tuple[int, int, int]]) -> dict:
    pf = 0
    while st["play_mode"] != 0 and pf < 25:
        pb = BTN_START if (pf >= 2 and pf % 2 == 0) else 0
        st = step(g, pb, *steer_dir(st, dx, dz, 127), pads)
        pf += 1
    return st


def solve_t30() -> None:
    raw = T25_M64.read_bytes()
    header = raw[:1024]
    prefix_pads = list(struct.iter_unpack(">Hbb", raw[1024:]))
    gen = SM64GameGenerator(WASM_PATH.read_bytes())
    g = gen.create_game()
    for b, sx, sy in prefix_pads:
        g.step_game(GamePad(b, sx, sy))

    pads: list[tuple[int, int, int]] = []

    # --- T27: Ascent27 -> s101 (Y=10,972 -> flat top Y=11,316) ---
    st = walk_to(g, -720.0, -5620.0, tol=25.0, max_f=150, pads=pads)
    for _ in range(12 + 31):
        st = step(g, 0, 0, 0, pads)
    dived = rolled = False
    for _ in range(60):
        dx, dz = 670.0 - st["pos"][0], -5895.0 - st["pos"][2]
        sx, sy = steer_dir(st, dx, dz, 127)
        btn = 0
        if not dived and st["pos"][0] >= -90.0 and st["fvel"] >= 29.0 and st["act"] == ACT_WALKING:
            btn = BTN_B
            dived = True
        elif dived and not rolled and st["act"] == ACT_DIVE_SLIDE and st["pos"][0] >= 425.0:
            btn = BTN_B
            rolled = True
        st = step(g, btn, sx, sy, pads)
        if rolled and st["pos"][1] >= 10920.0 and abs(st["pos"][1] - st["floor_h"]) < 1.0:
            break
    for _ in range(15):
        cx, cz = 730.0, -6139.0
        rx, rz = st["pos"][0] - cx, st["pos"][2] - cz
        ang = math.atan2(rz, rx) - 0.72
        st = step(g, 0, *steer_dir(st, cx + 120.0 * math.cos(ang) - st["pos"][0], cz + 120.0 * math.sin(ang) - st["pos"][2], 127), pads)
    print(f"T27 s101 flat top (+{len(pads)}f): pos={tuple(round(v, 1) for v in st['pos'])} hp={st['health']}")

    # --- T28: s101 -> s100 (side-edge recapture + pause-buffered 16f rollout) ---
    for _ in range(6):
        st = step(g, 0, 0, 0, pads)
    for _ in range(93):
        cx, cz = 745.0, -6139.0
        rx, rz = st["pos"][0] - cx, st["pos"][2] - cz
        ang = math.atan2(rz, rx) - 0.72
        st = step(g, 0, *steer_dir(st, cx + 145.0 * math.cos(ang) - st["pos"][0], cz + 145.0 * math.sin(ang) - st["pos"][2], 127), pads)
    for _ in range(2):
        st = step(g, 0, *steer_dir(st, 0.65, -1.0, 127), pads)
    while st["act"] != ACT_FREEFALL:
        st = step(g, 0, *steer_dir(st, 0.08, -1.0, 127), pads)
    st = step(g, BTN_B | BTN_START, *steer_dir(st, -1.0, 0.0, 127), pads)
    st = unpause_clean(g, st, -0.2, -1.0, pads)
    st = step(g, BTN_B, *steer_dir(st, -0.25, -1.0, 127), pads)
    for rf in range(1, 20):
        r2 = st["yaw"] * math.pi / 32768.0
        sx3, sy3 = steer_dir(st, -0.35, -1.0, 127) if rf <= 8 else steer_dir(st, math.sin(r2), math.cos(r2), 127)
        st = step(g, 0, sx3, sy3, pads)
        if st["pos"][2] <= -7050.0 and st["pos"][1] >= 11315.0 and abs(st["pos"][1] - st["floor_h"]) < 1.0:
            break
    print(f"T28 s100 landed (+{len(pads)}f): pos={tuple(round(v, 1) for v in st['pos'])} hp={st['health']}")

    # --- T29: s100 -> s99 (side-edge east recapture + rollout + 0xA slow ledge climb) ---
    for k in range(31):
        if k < 5:
            st = step(g, 0, *steer_dir(st, -0.6, 0.8, 127), pads)
        else:
            cx, cz = 730.0, -7339.0
            rx, rz = st["pos"][0] - cx, st["pos"][2] - cz
            ang = math.atan2(rz, rx) - 0.72
            st = step(g, 0, *steer_dir(st, cx + 120.0 * math.cos(ang) - st["pos"][0], cz + 120.0 * math.sin(ang) - st["pos"][2], 127), pads)
    while st["act"] != ACT_FREEFALL:
        st = step(g, 0, *steer_dir(st, 1.0, 0.16, 127), pads)
    st = step(g, BTN_B | BTN_START, *steer_dir(st, 0.0, -1.0, 127), pads)
    st = unpause_clean(g, st, 1.0, -0.2, pads)
    for _ in range(2):
        st = step(g, 0, *steer_dir(st, 1.0, -0.2, 127), pads)
    st = step(g, BTN_B, *steer_dir(st, 1.0, -0.15, 127), pads)
    for _ in range(1, 16):
        st = step(g, 0, *steer_dir(st, 1.0, -0.15, 127), pads)
        if st["pos"][0] >= 1110.0 and st["pos"][1] >= 11880.0 and abs(st["pos"][1] - st["floor_h"]) < 1.0:
            break
    for _ in range(10):
        st = step(g, 0, *steer_dir(st, 1329.0 - st["pos"][0], -7339.0 - st["pos"][2], 127), pads)
    print(f"T29 s99 top (+{len(pads)}f): pos={tuple(round(v, 1) for v in st['pos'])} hp={st['health']}")

    # --- T30: s99 rotating crest (Y=12,127.5) -> air-braked rollout -> Ascent31 (Y=12,283.0) ---
    for _ in range(35):
        st = step(g, 0, *steer_dir(st, 1329.0 - st["pos"][0], -7339.0 - st["pos"][2], 127), pads)
    for _ in range(25):
        st = step(g, 0, 0, 0, pads)
    for _ in range(103 - (35 + 25) + 1):
        cx, cz = 1329.0, -7339.0
        rx, rz = st["pos"][0] - cx, st["pos"][2] - cz
        ang = math.atan2(rz, rx) - 0.72
        st = step(g, 0, *steer_dir(st, cx + 115.0 * math.cos(ang) - st["pos"][0], cz + 115.0 * math.sin(ang) - st["pos"][2], 127), pads)
    for _ in range(3):
        st = step(g, 0, *steer_dir(st, 1.0, 0.0, 127), pads)
    st = step(g, BTN_B | BTN_START, *steer_dir(st, 1.0, 0.0, 127), pads)
    st = unpause_clean(g, st, 1.0, 0.0, pads)
    st = step(g, BTN_B, *steer_dir(st, 1.0, 0.0, 127), pads)
    for rf in range(1, 18):
        dx = -1.0 if rf <= 4 else 1.0
        st = step(g, 0, *steer_dir(st, dx, 0.0, 127), pads)
        if st["pos"][0] >= 1665.0 and st["pos"][1] >= 12282.0 and abs(st["pos"][1] - st["floor_h"]) < 1.0:
            break
    # Settle cleanly on Ascent31 (10f)
    for _ in range(10):
        st = step(g, 0, 0, 0, pads)

    assert st["pos"][1] >= 12282.9 and abs(st["pos"][1] - st["floor_h"]) < 0.5, f"Did not settle on Ascent31: {st}"
    assert st["health"] == 640, f"Unexpected damage: hp={st['health']}"

    full_pads = prefix_pads + pads
    write_m64(OUT_ABC, header, full_pads)
    write_m64(OUT_SHARED, header, full_pads)
    sha = hashlib.sha256(OUT_ABC.read_bytes()).hexdigest()
    print(f"EXPORTED T30: total={len(full_pads)}f (+{len(pads)}f) pos={tuple(round(v, 2) for v in st['pos'])} fl={st['floor_h']} hp={st['health']} sha256={sha}")


if __name__ == "__main__":
    solve_t30()
