"""Decode the US ABC Trials build. All ROM-derived data stays outside git."""

import argparse
import hashlib
import json
import re
import struct
from pathlib import Path

BINDS = Path("/workspaces/sm64-combined/sm64-binds")
SHA = "66ca0104be0fb4f6f8ab97cf8e9c40d5df4fbf5b633034a179d5af9713df64c9"
TERRAIN = 0x1249870  # segment 0e at 80420000 + 21170, verified at poll 31
FORCED = {4, 14, 36, 37, 39, 44, 45}


def checked_rom(path):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA:
        raise ValueError("Expected ABC Trials US fd4f4fb8 (big endian)")
    return data


def collision(data, offset=0):
    cursor = offset

    def read(n):
        nonlocal cursor
        fields = struct.unpack_from(f">{n}h", data, cursor)
        cursor += n * 2
        return fields

    cmd, count = read(2)
    if cmd != 64 or count <= 0:
        raise ValueError("Bad vertex header")
    vertices = [read(3) for _ in range(count)]
    triangles = []
    while (surface := read(1)[0]) != 65:
        (size,) = read(1)
        if size < 0 or surface in (64, 66, 67, 68):
            raise ValueError("Unexpected surface header")
        for _ in range(size):
            indices = read(3)
            if min(indices) < 0 or max(indices) >= count:
                raise ValueError("Invalid vertex index")
            triangles.append(
                {
                    "surface": surface,
                    "indices": indices,
                    "force": read(1)[0] if surface in FORCED else None,
                }
            )
    boxes = []
    while (cmd := read(1)[0]) != 66:
        if cmd != 68:
            raise ValueError(f"Unexpected terrain command {cmd}")
        boxes.extend(read(6) for _ in range(read(1)[0]))
    return {"vertices": vertices, "triangles": triangles, "water": boxes, "end": cursor}


def extract(rom, retail, tables):
    if hashlib.sha1(retail).hexdigest() != "9bef1128717f958171a4afac3ed78ee2bb4e86ce":
        raise ValueError("Expected retail US 1.0 in big endian")
    names = {int(k, 16): v for k, v in re.findall(r'Target\((0x13\w+), .*?"(bhv\w+)"', tables)}
    objects = []
    p = 0x1256CE0
    while rom[p : p + 2] == b"\x24\x18":
        acts, model, *pose, param, bhv = struct.unpack_from(">BB6hII", rom, p + 2)
        objects.append(
            {
                "acts": acts,
                "model": model,
                "pos": pose[:3],
                "rot": pose[3:],
                "param": param,
                "address": bhv,
                "behavior": names[bhv],
            }
        )
        p += 24
    if len(objects) != 184:
        raise ValueError("Unexpected placement count")
    spawn = struct.unpack_from(">4h", rom, 0x124CFE0)
    changes = [
        {"offset": i - 0x219E00, "us": retail[i], "abc": rom[i]}
        for i in range(0x219E00, 0x21F4C0)
        if rom[i] != retail[i]
    ]
    patches = {}
    for addr, size in [
        (0x802815A0, 0xF8),
        (0x80286C84, 0xD4),
        (0x802B329C, 0x90),
        (0x8040E900, 0x3C),
        (0x80402F00, 0x50),
        (0x80402F50, 0x80),
        (0x80403700, 0x100),
        (0x80409000, 0x100),
    ]:
        start = addr - (0x80245000 if addr < 0x80400000 else 0x7F200000)
        patches[hex(addr)] = rom[start : start + size].hex()
    # The area loader resolves segment 0e through the segment 19 DMA table.
    dma = struct.unpack_from(">II", rom, 0x124CCE0 + 0x5F10)
    if dma[0] + 0x21170 != TERRAIN or dma[1] < TERRAIN:
        raise ValueError("Unexpected area DMA range")
    return {
        "area_dma": dma,
        "spawn_yaw_xyz": spawn,
        "objects": objects,
        "terrain": collision(rom, TERRAIN),
        "behavior_changes": changes,
        "code_windows": patches,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rom", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--binds", type=Path, default=BINDS)
    args = parser.parse_args()
    data = extract(
        checked_rom(args.rom),
        (args.binds / "baserom.us.z64").read_bytes(),
        (args.binds / "rust/src/sm64/mupen/tables.rs").read_text(),
    )
    args.output.write_text(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
