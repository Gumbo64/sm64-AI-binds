#!/usr/bin/env python3
"""Read exact US r=97 floor & ceil Surface structs (vertices, normal, object ptr, height)
AND also check what surface Mario stood on at US r=73 (640.24, -4403.50, -782.84)!"""
from __future__ import annotations

import os
import struct
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator


def dump_surface(g, ptr, label):
    if ptr == 0:
        print(f"  {label}: NULL")
        return
    # Surface struct in SM64 (32-bit WASM):
    # 0x00: s16 type, 0x02: s16 force, 0x04: s8 flags, 0x05: s8 room, 0x06: s16 lowerY, 0x08: s16 upperY
    # 0x0A: Vec3s vertex1 (6B), 0x10: Vec3s vertex2 (6B), 0x16: Vec3s vertex3 (6B)
    # 0x1C: struct { f32 x, y, z } normal (12B), 0x28: f32 originOffset, 0x2C: Object *object
    raw = g.read_memory(ptr, 0x30)
    stype, force, flags, room, ly, uy = struct.unpack_from("<hhbbhh", raw, 0x00)
    v1 = struct.unpack_from("<hhh", raw, 0x0A)
    v2 = struct.unpack_from("<hhh", raw, 0x10)
    v3 = struct.unpack_from("<hhh", raw, 0x16)
    nx, ny, nz, orig, obj_ptr = struct.unpack_from("<ffffI", raw, 0x1C)
    print(f"  {label} @0x{ptr:08x}: type={stype} ly={ly} uy={uy} v1={v1} v2={v2} v3={v3} n=({nx:.3f},{ny:.3f},{nz:.3f}) obj=0x{obj_ptr:08x}")
    if obj_ptr != 0:
        ox, oy, oz = struct.unpack_from("<fff", g.read_memory(obj_ptr + 0xA0, 12))
        beh = struct.unpack_from("<I", g.read_memory(obj_ptr + 0x20C, 4))[0]
        print(f"    -> obj pos=({ox:.1f},{oy:.1f},{oz:.1f}) beh=0x{beh:08x} idx={(obj_ptr - jc.US['gObjectPool']) // 0x260}")


def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    gu = us_gen.create_game()
    m_u = jc.US["gMarioStates"]
    for f in range(123390 + 125):
        if f in (123390 + 73, 123390 + 85, 123390 + 95, 123390 + 97, 123390 + 123, 123390 + 124):
            r = f - 123390
            mx, my, mz = struct.unpack_from("<fff", gu.read_memory(m_u + 0x3C, 12))
            wall_p, ceil_p, fl_p = struct.unpack_from("<III", gu.read_memory(m_u + 0x60, 12))
            cl_h, fl_h = struct.unpack_from("<ff", gu.read_memory(m_u + 0x6C, 8))
            print(f"\n=== US r={r}: pos=({mx:.2f},{my:.2f},{mz:.2f}) flH={fl_h:.2f} clH={cl_h:.2f} ===")
            dump_surface(gu, fl_p, "FLOOR")
            dump_surface(gu, ceil_p, "CEIL ")
            dump_surface(gu, wall_p, "WALL ")
        gu.step_game(us_pads[f])


if __name__ == "__main__":
    main()
