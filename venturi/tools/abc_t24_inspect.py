#!/usr/bin/env python3
"""Inspect ABC Trials 0xA end state of neon_continuous_t23_0xa.m64 plus
exact collision geometry, interactive objects, poison 1-Ups, and atlas milestones
from Y = 8800 all the way to the top of the tower (Trials 24, 25, 26, 27, 28+).
"""

from __future__ import annotations

import json
import math
import struct
import sys
from collections import defaultdict
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(TOOLS_DIR / "jp_port"))

import abc_t18_inspect as ins
from abc_trials_extract import TERRAIN, checked_rom, collision
from sm64_binds import GamePad, SM64GameGenerator

T23_M64 = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t23_0xa.m64")
WASM_PATH = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/sm64_headless_abc_trials.wasm")
ATLAS_PATH = TOOLS_DIR.parent / "engine" / "atlases" / "abc_trials_0xa.json"


def dump_atlas_milestones():
    data = json.loads(ATLAS_PATH.read_text())
    print(f"\n=== ATLAS MILESTONES ({ATLAS_PATH}) ===")
    def walk(node):
        if isinstance(node, dict):
            name = node.get("name", "")
            if name.startswith("Ascent") or name.startswith("Trial") or name.startswith("Star"):
                try:
                    num = int(name[6:]) if name.startswith("Ascent") else 99
                except ValueError:
                    num = 99
                if num >= 23:
                    summary = {k: v for k, v in node.items() if k not in ("children", "lenses", "directives")}
                    print(f"  {name}: {summary}")
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for x in node:
                walk(x)
    walk(data)


def dump_geometry(y_min: float = 8800.0, y_max: float = 25000.0):
    print(f"\n=== COLLISION GEOMETRY (Y in [{y_min:.0f}, {y_max:.0f}]) ===")
    rom = checked_rom(ins.ROM)
    col = collision(rom, TERRAIN)
    verts = col["vertices"]
    max_tower_y = max(v[1] for v in verts)
    print(f"  Global max terrain vertex Y = {max_tower_y:.1f}")
    floors_by_y: dict[float, list[tuple[float, float, float, float, int]]] = defaultdict(list)
    walls = []
    slopes = []
    ceils = []
    for tri in col["triangles"]:
        v0, v1, v2 = [verts[i] for i in tri["indices"]]
        ttype = tri["surface"]
        ys = (v0[1], v1[1], v2[1])
        if max(ys) < y_min or min(ys) > y_max:
            continue
        xs = (v0[0], v1[0], v2[0])
        zs = (v0[2], v1[2], v2[2])
        ux, uy, uz = v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]
        vx, vy, vz = v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        nlen = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nlen < 1e-6:
            continue
        nx, ny, nz = nx / nlen, ny / nlen, nz / nlen
        if ny > 0.99:
            floors_by_y[round(v0[1], 1)].append((min(xs), max(xs), min(zs), max(zs), ttype))
        elif ny > 0.01:
            slopes.append((min(xs), max(xs), min(ys), max(ys), min(zs), max(zs), round(nx, 2), round(ny, 2), round(nz, 2), ttype))
        elif ny < -0.01:
            ceils.append((min(xs), max(xs), min(ys), max(ys), min(zs), max(zs), round(ny, 2), ttype))
        else:
            walls.append((min(xs), max(xs), min(ys), max(ys), min(zs), max(zs), round(nx, 2), round(nz, 2), ttype))

    print("\n-- FLAT FLOORS --")
    for y in sorted(floors_by_y):
        rects = floors_by_y[y]
        by_type = defaultdict(list)
        for r in rects:
            by_type[r[4]].append(r)
        for tt, rs in sorted(by_type.items()):
            uniq = sorted(set((r[0], r[1], r[2], r[3]) for r in rs))
            merged = True
            boxes = list(uniq)
            while merged:
                merged = False
                out = []
                used = [False] * len(boxes)
                for i in range(len(boxes)):
                    if used[i]:
                        continue
                    x0, x1, z0, z1 = boxes[i]
                    for j in range(i + 1, len(boxes)):
                        if used[j]:
                            continue
                        ax0, ax1, az0, az1 = boxes[j]
                        if (x0 == ax0 and x1 == ax1 and not (z1 < az0 or az1 < z0)) or (
                            z0 == az0 and z1 == az1 and not (x1 < ax0 or ax1 < x0)
                        ):
                            x0, x1 = min(x0, ax0), max(x1, ax1)
                            z0, z1 = min(z0, az0), max(z1, az1)
                            used[j] = True
                            merged = True
                    out.append((x0, x1, z0, z1))
                boxes = out
            print(f"  Y={y:8.1f} type={tt:#x}: {len(rs)} tris -> {len(boxes)} patches:")
            for b in sorted(boxes):
                print(f"    X=[{b[0]:7.0f}, {b[1]:7.0f}] (w={b[1]-b[0]:5.0f})  Z=[{b[2]:7.0f}, {b[3]:7.0f}] (d={b[3]-b[2]:5.0f})")

    if slopes:
        print(f"\n-- SLOPES ({len(slopes)} tris) --")
        for s in sorted(set(slopes))[:60]:
            print(f"  X=[{s[0]:.0f},{s[1]:.0f}] Y=[{s[2]:.0f},{s[3]:.0f}] Z=[{s[4]:.0f},{s[5]:.0f}] n=({s[6]},{s[7]},{s[8]}) t={s[9]:#x}")

    if ceils:
        print(f"\n-- CEILINGS ({len(ceils)} tris) --")
        cy_groups = defaultdict(list)
        for c in ceils:
            cy_groups[(c[2], c[3], c[6], c[7])].append((c[0], c[1], c[4], c[5]))
        for (y0, y1, ny, tt), bs in sorted(cy_groups.items()):
            xs = [b[0] for b in bs] + [b[1] for b in bs]
            zs = [b[2] for b in bs] + [b[3] for b in bs]
            print(f"  Y=[{y0:.0f},{y1:.0f}] ny={ny} t={tt:#x}: {len(bs)} tris X=[{min(xs):.0f},{max(xs):.0f}] Z=[{min(zs):.0f},{max(zs):.0f}]")

    print(f"\n-- WALLS ({len(walls)} tris, Y in [{y_min:.0f},{y_max:.0f}]) --")
    w_groups = defaultdict(list)
    for w in walls:
        if abs(w[6]) > 0.9:
            plane = f"X={w[0]:.0f}"
            span = (w[4], w[5])
        elif abs(w[7]) > 0.9:
            plane = f"Z={w[4]:.0f}"
            span = (w[0], w[1])
        else:
            plane = f"diag X=[{w[0]:.0f},{w[1]:.0f}] Z=[{w[4]:.0f},{w[5]:.0f}]"
            span = (0, 0)
        w_groups[(w[2], w[3], plane, w[6], w[7], w[8])].append(span)
    for (y0, y1, plane, nx, nz, tt), spans in sorted(w_groups.items()):
        s0 = min(s[0] for s in spans)
        s1 = max(s[1] for s in spans)
        print(f"  Y=[{y0:6.0f},{y1:6.0f}] {plane:12s} n=({nx:+.2f},{nz:+.2f}) span=[{s0:7.0f},{s1:7.0f}] ({len(spans)} tris, t={tt:#x})")


def dump_t23_state():
    raw = T23_M64.read_bytes()[1024:]
    pads = list(struct.iter_unpack(">Hbb", raw))
    wasm = WASM_PATH if WASM_PATH.exists() else ins.WASM
    gen = SM64GameGenerator(wasm.read_bytes())
    g = gen.create_game()
    for b, sx, sy in pads:
        g.step_game(GamePad(b, sx, sy))
    m = ins.read_mario_ext(g)
    print(f"\n=== T23 END STATE ({T23_M64}, f={len(pads)}) ===")
    print(
        f"  pos=({m['pos'][0]:.3f}, {m['pos'][1]:.3f}, {m['pos'][2]:.3f}) "
        f"vel=({m['vel'][0]:.2f}, {m['vel'][1]:.2f}, {m['vel'][2]:.2f}) fv={m['fvel']:.2f}"
    )
    print(
        f"  act={m['act']:#010x} state={m['act_state']} tmr={m['act_timer']} "
        f"yaw={m['yaw']} cam_yaw={m['cam_yaw']} held={m['held_slot']} "
        f"floor={m['floor_h']:.1f} ceil={m['ceil_h']:.1f} hp={m['health']} rng={m['rng']:#06x} gt={m['gt']}"
    )

    print("\n=== ALL ACTIVE OBJECTS WITH Y >= 8800 ===")
    objs = []
    for slot in range(240):
        o = ins.read_obj(g, slot)
        if o is None:
            continue
        ox, oy, oz = o["pos"]
        hx, hy, hz = o["home"]
        if oy >= 8800.0 or hy >= 8800.0:
            objs.append(o)
    objs.sort(key=lambda o: (o["pos"][1], o["slot"]))
    for o in objs:
        ox, oy, oz = o["pos"]
        hx, hy, hz = o["home"]
        print(
            f"  slot={o['slot']:3d} bhv={o['bhv']:10s} pos=({ox:8.1f},{oy:7.1f},{oz:8.1f}) "
            f"home=({hx:8.1f},{hy:7.1f},{hz:8.1f}) act={o['act']} sub={o['sub']} tmr={o['timer']} "
            f"held={o['held']} myaw={o['myaw']} fyaw={o['fyaw']} fv={o['fvel']:.1f} itype={o['itype']}"
        )


def main():
    dump_atlas_milestones()
    dump_geometry(8800.0, 25000.0)
    dump_t23_state()


if __name__ == "__main__":
    main()
