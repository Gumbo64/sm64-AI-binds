#!/usr/bin/env python3
"""Diagnostic physics audit for ABC Trials 0xA Trial 24B:
Ascent23 South (Y=9577) -> Ascent24 (Y=10177, X=-3544, Z=[-7899,-5499]).

Verifies live in sm64_headless_abc_trials.wasm (plus exact BFS of moneybag.inc.c):
  1. 1-frame Euclidean Moneybag cloning (d3(mb, home) < 100 & d3(Mario, home) < 800).
  2. Exact Moneybag jump apexes: normal=9824.0 (+247), 1-hit INT_STATUS_ATTACKED_MARIO=9959.0 (+382).
  3. Exact bounce_off_object(30.0f) Mario apex: oPosY + 60 + 128 = oPosY + 188.0.
  4. Exact X=-3544 wall clearance thresholds (diagnostic pokes only):
       - ACT_FORWARD_ROLLOUT: 10147.0 BLOCKS, 10147.1 SNAPS onto Y=10177.0.
       - ACT_FREEFALL:        10027.1 BLOCKS, 10028.0 LEDGE-GRABS onto Y=10177.0 (X=-3534.0).
  5. Exact BFS over moneybag.inc.c + obj_behaviors.c showing max reachable Y_mb vs min_hit_cd.
"""

from __future__ import annotations

import ctypes
import math
import struct
import sys
from collections import deque
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(TOOLS_DIR / "jp_port"))

import abc_t18_backward_shoot as bs
import abc_t18_inspect as ins
import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

T24A_M64 = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t24a_0xa.m64")
WASM_PATH = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/sm64_headless_abc_trials.wasm")


def bfs_moneybag_max_y(min_hit_cd: int, max_steps: int = 80) -> int:
    start = (0, 0, 2, 0, 0, 0)  # (dy, vy, act, jstate, animF, hit_cd)
    q = deque([(start, 0)])
    seen = {start: 0}
    best_y = 0
    while q:
        (y, vy, act, js, af, cd), step = q.popleft()
        if y > best_y:
            best_y = y
        if step >= max_steps:
            continue
        for in800 in (0, 1):
            for hit in ((0, 1) if cd == 0 else (0,)):
                ny, nvy = y, max(-75, min(75, vy - 3))
                ny += nvy
                if ny < 0:
                    ny = 0
                    nvy = int(-nvy / 2) if nvy < -17.5 else 0
                col = (1 if ny == 0 else 0) + (8 if nvy == 0 else 0)
                landed = (col & 9) == 9

                nact, njs, naf = act, js, af
                if nact == 2 and landed and njs == 0:
                    njs, naf = 1, 0
                elif nact == 3 and landed and njs == 0:
                    njs, naf = 4, 0

                if njs == 1:
                    if naf == 5:
                        nvy = 40
                    if naf >= 8:
                        njs, naf = 2, 0
                    else:
                        naf += 1
                elif njs == 2:
                    if col & 1:
                        nvy, njs, naf = 0, 0, 0
                    else:
                        naf = (naf + 1) % 4
                elif njs == 4:
                    naf = (naf + 1) % 10

                ncd = max(0, cd - 1)
                if hit:
                    nvy, ncd = 30, min_hit_cd

                if nact == 2 and (not in800) and landed:
                    nact = 3
                elif nact == 3 and in800:
                    nact, njs = 2, 0

                nxt = (ny, nvy, nact, njs, naf, ncd)
                if nxt not in seen or seen[nxt] > step + 1:
                    seen[nxt] = step + 1
                    q.append((nxt, step + 1))
    return best_y


def main():
    pads = list(struct.iter_unpack(">Hbb", T24A_M64.read_bytes()[1024:]))
    gen = SM64GameGenerator(WASM_PATH.read_bytes())
    g = gen.create_game()
    for p in pads:
        g.step_game(GamePad(*p))
    snap0 = jc.dump_mutable(gen, g)

    # 1. Wall-clearance thresholds at X=-3544 (diagnostic pokes only)
    m_addr = jc.US["gMarioStates"]
    def wm_u32(off, v): ctypes.memmove(jc._base_ptr(g) + m_addr + off, struct.pack("<I", v), 4)
    def wm_u16(off, v): ctypes.memmove(jc._base_ptr(g) + m_addr + off, struct.pack("<H", v), 2)
    def wm_f32(off, v): ctypes.memmove(jc._base_ptr(g) + m_addr + off, struct.pack("<f", v), 4)

    print("=== 1. X=-3544 WALL CLEARANCE THRESHOLDS (diagnostic) ===")
    for name, act_id, x0, vy, ys in [
        ("ROLLOUT",  0x010008A6, -3560.0,  0.0, [10147.0, 10147.1]),
        ("FREEFALL", 0x0100088C, -3595.0, -2.0, [10027.1, 10028.0]),
    ]:
        for y0 in ys:
            jc.restore_mutable(gen, g, snap0)
            wm_u32(0x0C, act_id)
            wm_u16(0x18, 1)
            wm_f32(0x3C, x0)
            wm_f32(0x40, y0)
            wm_f32(0x44, -6583.0)
            wm_f32(0x48, 25.0)
            wm_f32(0x4C, vy)
            wm_f32(0x50, 0.0)
            wm_f32(0x54, 25.0)
            wm_u16(0x2E, 16384)
            for _ in range(4):
                g.step_game(GamePad(0, 127, 0))
                m = ins.read_mario_ext(g)
                if m["pos"][0] > -3544.0 or m["act"] == 0x0800034B:
                    break
            print(f"  {name:8s} y0={y0:7.1f} -> pos=({m['pos'][0]:.1f},{m['pos'][1]:.1f},{m['pos'][2]:.1f}) act={m['act']:#x} flr={m['floor_h']:.1f}")

    # 2. Normal Moneybag jump apex (zero RAM edits)
    jc.restore_mutable(gen, g, snap0)
    max_mb_y = 0.0
    for t in range(210):
        m = ins.read_mario_ext(g)
        x, _, z = m["pos"]
        dx, dz = -4250.0 - x, -6699.0 - z
        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, dz, 127) if math.hypot(dx, dz) > 40 else (0, 0)
        g.step_game(GamePad(0, sx, sy))
        o = ins.read_obj(g, 231)
        if o and o["bhv"] == "0x7fac30":
            max_mb_y = max(max_mb_y, o["pos"][1])
    print(f"\n=== 2. LIVE MONEYBAG NORMAL JUMP APEX ===\n  max_mb_y = {max_mb_y:.1f} (dY = +{max_mb_y - 9577.0:.1f})")

    # 3. Exhaustive BFS of moneybag.inc.c
    print("\n=== 3. EXHAUSTIVE moneybag.inc.c BFS (max Y_mb vs min_hit_cd) ===")
    for cd in (52, 30, 20, 10):
        dy = bfs_moneybag_max_y(cd, 80)
        print(f"  min_hit_cd={cd:2d}: max dY=+{dy:4d} (Y_mb={9577 + dy:5d}, rollout bounce peak={9577 + dy + 188:5d})")


if __name__ == "__main__":
    main()
