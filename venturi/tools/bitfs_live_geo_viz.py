#!/usr/bin/env python3
"""Exhaustive Every-Frame Live Static + Dynamic Surface Partition Scanner for BitFS 0xA (JP WASM).

Reads BOTH `gStaticSurfacePartition` and `gDynamicSurfacePartition` (plus live object state
from `gObjectPool` and `gMarioStates`) DIRECTLY out of live `sm64_headless.jp.wasm` RAM on
every frame, and runs bit-for-bit faithful SM64 `float32` collision queries (`find_floor`,
`find_ceil`, `find_wall_collisions` with exact partition list ordering and surface cucking)
across ALL vertical floor layers and ALL 21 dynamic collision objects in BitFS (`L19A1`).

Detects 5 exact exploit/hazard layers without hand-coded approximations:
  Layer 1: Static vs Live Dynamic Floors, Steep Slopes, Walls (X/Z-proj), Ceilings, Lava,
           Exposed Invisible Walls (`find_floor == NULL`), Exposed Ceilings.
  Layer 2: Live Steep-Ceiling `INPUT_SQUISHED` Pockets (`2 <= ceil_h - floor_h <= 160`,
           strict `<= 150`, steep ceiling normal `ny > -0.95` / unclamped release `ny > -0.866`,
           with exact shadowed-floor verification `find_floor(x, fl_h, z) == fl_s`),
           both Non-Lava and Lava-Floor, Static and Dynamic.
  Layer 3: Live OOB (`find_floor == NULL`) Cracks & `+78u/f` Dynamic Extraction Ledges
           (`y in [-3155, -3071]` adjacent to OOB / lava `-3071`).
  Layer 4: Live Upward PU-Lift Faces (`carry_y > 0` per PU jump across all 8 compass PU
           directions via exact SM64 `mtxf_align_terrain_normal` + `linear_mtxf_mul_vec3f`),
           scoring `+u/PU`, lateral drift, and minimum `m_pu` to clear Upper Deck `y = -1279`.
  Layer 5: Live Pinning / Corner-Trap / Slope-Wall / Moving-Platform Pinch Wedges AND
           Platform-to-Platform 0xA Step-Up (`<= 78u`), Dive-Recover/KB (`<= 140u`), and
           Lava-Boost/Catapult (`<= 360u`) Reachability Seams across ALL platform phases.

Suites:
  - Suite A: Full-BitFS Static Exhaustive Multi-Layer Scan (16u global + 8u lower-to-deck).
  - Suite B: Real Power-On Every-Frame Replay Scans (ZERO RAM edits!):
      * `v18b_bitfs_0xa_live_extract_jp.m64` (`f=3001..7118` + `200f` neutral coast)
      * `v17_bitfs_0xa_oob_bully_battery_jp.m64` (`f=6000..6061` + `120f` coast)
      * `v10_west_corner_gap78_f3522_jp.m64` (`f=3350..3522`)
      * `v7_seesaw_crest_f3751_jp.m64` (`f=3400..3751` + `200f` coast)
      * `v5_pole_top_f3703_jp.m64` (`f=3450..3703`)
  - Suite C: Diagnostic `M(phi)` All-21-Dynamic-Objects Phase & Joint-Permutation Sweep
      (strictly in-memory diagnostic; NEVER exports any `.m64`!):
      * C1: All 21 dynamic collision objects loaded simultaneously (`oCollisionDistance=20000`)
            across a full 360-frame autonomous cycle.
      * C2: Joint `Track 85 oPosY x Pyramid 1/2 (nx, nz)` tilt-phase matrix sweep.
      * C3: Exhaustive `Seesaw 72 & 73` pitch sweep (`-56°..+56°`, `0x100` step) against
            static steep underside ceilings (`ny = -0.528`), Pole 67, Sinking Cage 79, & Deck.
      * C4: `Elevator 75` full stroke + `Sinking Platforms` sunk-by-Mario sweep + `Sliding Bars`
            + `Squishable Platform 74` + 8-compass Pyramid PU-lift envelope.
      * C5: Exact 0xA Lower-to-Upper-Deck (`y = -3071 -> -1279`) Barrier Audit.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import math
import re
import struct
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if "/usr/lib/python3/dist-packages" not in sys.path:
    sys.path.append("/usr/lib/python3/dist-packages")

import numpy as np  # noqa: E402

VENTURI_ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi")
if str(VENTURI_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(VENTURI_ROOT / "tools"))
if str(VENTURI_ROOT / "tools" / "jp_port") not in sys.path:
    sys.path.insert(0, str(VENTURI_ROOT / "tools" / "jp_port"))

import jp_core as jc  # noqa: E402
from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402

JP_WASM = Path("/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm")
DEFAULT_OUT_DIR = Path(
    "/home/vscode/.gemini/antigravity-cli/brain/cf4ff078-33d9-486a-be6c-3151a16569a2"
    "/scratch/bitfs_live_geo_viz"
)

# Exact JP SM64 struct Surface & partition constants
BOUNDARY = 8192
CELL_SIZE = 1024
NUM_CELLS = 16
SURFACE_STRUCT = struct.Struct("<hhbbhh9h4fI")
SURFACE_NODE_STRUCT = struct.Struct("<II")

SURFACE_FLAG_DYNAMIC = 1 << 0
SURFACE_FLAG_NO_CAM_COLLISION = 1 << 1
SURFACE_FLAG_X_PROJECTION = 1 << 3

SURFACE_BURNING = 0x0001
SURFACE_INTANGIBLE = 0x0012
SURFACE_CAMERA_BOUNDARY = 0x0072

FLOOR_LOWER_LIMIT = -11000.0
CELL_HEIGHT_LIMIT = 20000.0

# JP RAM offsets (verified against sm64-binds-jp/sm64-port/include/object_fields.h)
A_JP = jc.JP
MS_BASE = A_JP["gMarioStates"]
OBJ_POOL = A_JP["gObjectPool"]
OBJ_SIZE = jc.OBJECT_SIZE

MS_ACTION = MS_BASE + 0x0C
MS_FACE_YAW = MS_BASE + 0x2E
MS_POS = MS_BASE + 0x3C
MS_VEL = MS_BASE + 0x48
MS_FORWARD_VEL = MS_BASE + 0x54
MS_CEIL_PTR = MS_BASE + 0x64
MS_FLOOR_PTR = MS_BASE + 0x68
MS_CEIL_HEIGHT = MS_BASE + 0x6C
MS_FLOOR_HEIGHT = MS_BASE + 0x70
MS_MARIO_OBJ = MS_BASE + 0x88
MS_HEALTH = MS_BASE + 0xAE
MS_SQUISH_TIMER = MS_BASE + 0xB4

OBJ_oPosX = 0xA0
OBJ_oPosY = 0xA4
OBJ_oPosZ = 0xA8
OBJ_oVelX = 0xAC
OBJ_oVelY = 0xB0
OBJ_oVelZ = 0xB4
OBJ_oForwardVel = 0xB8
OBJ_oMoveAngleYaw = 0xC8
OBJ_oFaceAnglePitch = 0xD0
OBJ_oFaceAngleYaw = 0xD4
OBJ_oFaceAngleRoll = 0xD8
OBJ_oTiltingPyramidNormalX = 0xF4
OBJ_oTiltingPyramidNormalY = 0xF8
OBJ_oTiltingPyramidNormalZ = 0xFC
OBJ_oTiltingPyramidMarioOnPlatform = 0x100
OBJ_oSeesawPlatformPitchVel = 0xF4
OBJ_oAngleVelPitch = 0x114
OBJ_oAngleVelYaw = 0x118
OBJ_oAngleVelRoll = 0x11C
OBJ_oAction = 0x14C
OBJ_oTimer = 0x154
OBJ_oDistanceToMario = 0x15C
OBJ_oCollisionDistance = 0x194
OBJ_oDrawingDistance = 0x19C
OBJ_platform = 0x214


def load_behavior_names() -> dict[int, str]:
    layout_path = VENTURI_ROOT / "core" / "src" / "layout" / "jp.rs"
    txt = layout_path.read_text()
    return {int(addr, 16): name for addr, name in re.findall(r'\((0x[0-9a-f]+), "(bhv\w+)"\)', txt)}


BHV_NAMES = load_behavior_names()


def load_m64_pads(path: Path) -> list[GamePad]:
    raw = path.read_bytes()
    off = 0x400 if struct.unpack_from("<I", raw, 4)[0] >= 3 else 0x200
    n = (len(raw) - off) // 4
    return [GamePad(*struct.unpack_from(">Hbb", raw, off + i * 4)) for i in range(n)]


def signed16_scalar(v: float) -> int:
    iv = int(v)
    return ((iv + 32768) & 0xFFFF) - 32768


def steep_limit_for_type(stype: int, terrain: int = 0) -> float:
    if stype in (0x14, 0x2A, 0x35, 0x79):
        return float(np.float32(0.9396926))
    if stype in (0x13, 0x2E, 0x36, 0x73, 0x74, 0x75, 0x78) or (
        (terrain & 7) == 6 and stype not in (0x15, 0x37, 0x7A)
    ):
        return float(np.float32(0.9659258))
    return float(np.float32(0.8660254))


@dataclass(slots=True)
class Surf:
    addr: int
    kind: int  # 0=floor, 1=ceil, 2=wall
    stype: int
    flags: int
    lower_y: int
    upper_y: int
    v1: tuple[int, int, int]
    v2: tuple[int, int, int]
    v3: tuple[int, int, int]
    normal: tuple[float, float, float]
    offset: float
    owner_slot: int  # -1 for static
    dynamic: bool
    min_x: int
    max_x: int
    min_z: int
    max_z: int


class PartitionSnapshot:
    """Exact copy of SM64's 16x16x3 spatial partition lists (preserving exact linked-list order)."""

    __slots__ = (
        "cells",
        "tris",
        "static_tris",
        "dynamic_tris",
        "terrain",
        "nodes_allocated",
        "owners",
        "mario",
        "frame",
    )

    def __init__(self, frame: int, terrain: int, nodes_allocated: int, mario: dict[str, Any]):
        self.frame = frame
        self.terrain = terrain
        self.nodes_allocated = nodes_allocated
        self.mario = mario
        self.cells: dict[tuple[bool, int, int, int], list[Surf]] = {}
        self.tris: dict[int, Surf] = {}
        self.static_tris: list[Surf] = []
        self.dynamic_tris: list[Surf] = []
        self.owners: dict[int, dict[str, Any]] = {}

    def find_floor_exact(self, x_in: float, y_in: float, z_in: float) -> tuple[Surf | None, float]:
        x = signed16_scalar(x_in)
        y = signed16_scalar(y_in)
        z = signed16_scalar(z_in)
        if x <= -BOUNDARY or x >= BOUNDARY or z <= -BOUNDARY or z >= BOUNDARY:
            return None, FLOOR_LOWER_LIMIT
        cx = ((x + BOUNDARY) // CELL_SIZE) & 15
        cz = ((z + BOUNDARY) // CELL_SIZE) & 15

        dyn_surf, dyn_h = self._find_floor_list(self.cells.get((True, cx, cz, 0), ()), x, y, z)
        st_surf, st_h = self._find_floor_list(self.cells.get((False, cx, cz, 0), ()), x, y, z)
        if st_surf is not None and st_surf.stype == SURFACE_INTANGIBLE:
            st_surf, st_h = self._find_floor_list(
                self.cells.get((False, cx, cz, 0), ()), x, int(st_h - 200.0), z
            )
        if dyn_h > st_h:
            return dyn_surf, dyn_h
        return st_surf, st_h

    @staticmethod
    def _find_floor_list(surfs, x: int, y: int, z: int) -> tuple[Surf | None, float]:
        for s in surfs:
            if s.stype == SURFACE_CAMERA_BOUNDARY:
                continue
            if x < s.min_x or x > s.max_x or z < s.min_z or z > s.max_z:
                continue
            x1, _, z1 = s.v1
            x2, _, z2 = s.v2
            if (z1 - z) * (x2 - x1) - (x1 - x) * (z2 - z1) < 0:
                continue
            x3, _, z3 = s.v3
            if (z2 - z) * (x3 - x2) - (x2 - x) * (z3 - z2) < 0:
                continue
            if (z3 - z) * (x1 - x3) - (x3 - x) * (z1 - z3) < 0:
                continue
            nx, ny, nz = s.normal
            if ny == 0.0:
                continue
            h = float(np.float32(-np.float32(np.float32(np.float32(x) * np.float32(nx)) + np.float32(np.float32(z) * np.float32(nz)) + np.float32(s.offset)) / np.float32(ny)))
            if float(np.float32(y)) - float(np.float32(np.float32(h) - np.float32(78.0))) < 0.0:
                continue
            return s, h
        return None, FLOOR_LOWER_LIMIT

    def find_ceil_exact(self, x_in: float, y_in: float, z_in: float) -> tuple[Surf | None, float]:
        x = signed16_scalar(x_in)
        y = signed16_scalar(y_in)
        z = signed16_scalar(z_in)
        if x <= -BOUNDARY or x >= BOUNDARY or z <= -BOUNDARY or z >= BOUNDARY:
            return None, CELL_HEIGHT_LIMIT
        cx = ((x + BOUNDARY) // CELL_SIZE) & 15
        cz = ((z + BOUNDARY) // CELL_SIZE) & 15

        dyn_surf, dyn_h = self._find_ceil_list(self.cells.get((True, cx, cz, 1), ()), x, y, z)
        st_surf, st_h = self._find_ceil_list(self.cells.get((False, cx, cz, 1), ()), x, y, z)
        if dyn_h < st_h:
            return dyn_surf, dyn_h
        return st_surf, st_h

    @staticmethod
    def _find_ceil_list(surfs, x: int, y: int, z: int) -> tuple[Surf | None, float]:
        for s in surfs:
            if s.stype == SURFACE_CAMERA_BOUNDARY:
                continue
            if x < s.min_x or x > s.max_x or z < s.min_z or z > s.max_z:
                continue
            x1, _, z1 = s.v1
            x2, _, z2 = s.v2
            if (z1 - z) * (x2 - x1) - (x1 - x) * (z2 - z1) > 0:
                continue
            x3, _, z3 = s.v3
            if (z2 - z) * (x3 - x2) - (x2 - x) * (z3 - z2) > 0:
                continue
            if (z3 - z) * (x1 - x3) - (x3 - x) * (z1 - z3) > 0:
                continue
            nx, ny, nz = s.normal
            if ny == 0.0:
                continue
            h = float(np.float32(-np.float32(np.float32(np.float32(x) * np.float32(nx)) + np.float32(np.float32(z) * np.float32(nz)) + np.float32(s.offset)) / np.float32(ny)))
            if float(np.float32(y)) - float(np.float32(np.float32(h) + np.float32(78.0))) > 0.0:
                continue
            return s, h
        return None, CELL_HEIGHT_LIMIT

    def find_walls_exact(
        self, x_in: float, y_in: float, z_in: float, offset_y: float = 24.0, radius: float = 50.0
    ) -> list[tuple[Surf, float]]:
        x = signed16_scalar(x_in)
        z = signed16_scalar(z_in)
        if x <= -BOUNDARY or x >= BOUNDARY or z <= -BOUNDARY or z >= BOUNDARY:
            return []
        cx = ((x + BOUNDARY) // CELL_SIZE) & 15
        cz = ((z + BOUNDARY) // CELL_SIZE) & 15
        px = float(np.float32(x_in))
        py = float(np.float32(np.float32(y_in) + np.float32(offset_y)))
        pz = float(np.float32(z_in))
        hits: list[tuple[Surf, float]] = []
        for dyn in (True, False):
            for s in self.cells.get((dyn, cx, cz, 2), ()):
                if s.stype == SURFACE_CAMERA_BOUNDARY:
                    continue
                if py < s.lower_y or py > s.upper_y:
                    continue
                if px < s.min_x - radius or px > s.max_x + radius or pz < s.min_z - radius or pz > s.max_z + radius:
                    continue
                nx, ny, nz = s.normal
                off = nx * px + ny * py + nz * pz + s.offset
                if off < -radius or off > radius:
                    continue
                if s.flags & SURFACE_FLAG_X_PROJECTION:
                    w1, w2, w3 = -s.v1[2], -s.v2[2], -s.v3[2]
                    y1, y2, y3 = s.v1[1], s.v2[1], s.v3[1]
                    if nx > 0.0:
                        if (y1 - py) * (w2 - w1) - (w1 - (-pz)) * (y2 - y1) > 0.0:
                            continue
                        if (y2 - py) * (w3 - w2) - (w2 - (-pz)) * (y3 - y2) > 0.0:
                            continue
                        if (y3 - py) * (w1 - w3) - (w3 - (-pz)) * (y1 - y3) > 0.0:
                            continue
                    else:
                        if (y1 - py) * (w2 - w1) - (w1 - (-pz)) * (y2 - y1) < 0.0:
                            continue
                        if (y2 - py) * (w3 - w2) - (w2 - (-pz)) * (y3 - y2) < 0.0:
                            continue
                        if (y3 - py) * (w1 - w3) - (w3 - (-pz)) * (y1 - y3) < 0.0:
                            continue
                else:
                    w1, w2, w3 = s.v1[0], s.v2[0], s.v3[0]
                    y1, y2, y3 = s.v1[1], s.v2[1], s.v3[1]
                    if nz > 0.0:
                        if (y1 - py) * (w2 - w1) - (w1 - px) * (y2 - y1) > 0.0:
                            continue
                        if (y2 - py) * (w3 - w2) - (w2 - px) * (y3 - y2) > 0.0:
                            continue
                        if (y3 - py) * (w1 - w3) - (w3 - px) * (y1 - y3) > 0.0:
                            continue
                    else:
                        if (y1 - py) * (w2 - w1) - (w1 - px) * (y2 - y1) < 0.0:
                            continue
                        if (y2 - py) * (w3 - w2) - (w2 - px) * (y3 - y2) < 0.0:
                            continue
                        if (y3 - py) * (w1 - w3) - (w3 - px) * (y1 - y3) < 0.0:
                            continue
                hits.append((s, off))
        return hits

    def all_floors_at(self, x_in: float, z_in: float) -> list[tuple[Surf, float]]:
        x = signed16_scalar(x_in)
        z = signed16_scalar(z_in)
        if x <= -BOUNDARY or x >= BOUNDARY or z <= -BOUNDARY or z >= BOUNDARY:
            return []
        cx = ((x + BOUNDARY) // CELL_SIZE) & 15
        cz = ((z + BOUNDARY) // CELL_SIZE) & 15
        hits: list[tuple[Surf, float]] = []
        for dyn in (True, False):
            for s in self.cells.get((dyn, cx, cz, 0), ()):
                if s.stype == SURFACE_CAMERA_BOUNDARY or s.stype == SURFACE_INTANGIBLE:
                    continue
                if x < s.min_x or x > s.max_x or z < s.min_z or z > s.max_z:
                    continue
                x1, _, z1 = s.v1
                x2, _, z2 = s.v2
                if (z1 - z) * (x2 - x1) - (x1 - x) * (z2 - z1) < 0:
                    continue
                x3, _, z3 = s.v3
                if (z2 - z) * (x3 - x2) - (x2 - x) * (z3 - z2) < 0:
                    continue
                if (z3 - z) * (x1 - x3) - (x3 - x) * (z1 - z3) < 0:
                    continue
                nx, ny, nz = s.normal
                if ny == 0.0:
                    continue
                h = float(np.float32(-np.float32(np.float32(np.float32(x) * np.float32(nx)) + np.float32(np.float32(z) * np.float32(nz)) + np.float32(s.offset)) / np.float32(ny)))
                hits.append((s, h))
        hits.sort(key=lambda item: item[1], reverse=True)
        return hits


class LiveSurfaceReader:
    """Fast live WASM RAM reader with static partition caching per level/area."""

    def __init__(self, game):
        self.game = game
        self._static_cache_key: tuple[int, int] | None = None
        self._static_cells: dict[tuple[bool, int, int, int], list[Surf]] = {}
        self._static_tris: dict[int, Surf] = {}
        self._static_list: list[Surf] = []

    def _unpack_surf(self, mem_bytes: bytes, addr: int, kind: int, dynamic: bool) -> Surf:
        raw = SURFACE_STRUCT.unpack_from(mem_bytes, addr)
        owner_ptr = raw[19]
        owner_slot = -1
        if dynamic and owner_ptr >= OBJ_POOL:
            diff = owner_ptr - OBJ_POOL
            if diff % OBJ_SIZE == 0 and diff // OBJ_SIZE < jc.OBJECT_COUNT:
                owner_slot = diff // OBJ_SIZE
        v1 = (raw[6], raw[7], raw[8])
        v2 = (raw[9], raw[10], raw[11])
        v3 = (raw[12], raw[13], raw[14])
        return Surf(
            addr=addr,
            kind=kind,
            stype=raw[0],
            flags=raw[2],
            lower_y=raw[4],
            upper_y=raw[5],
            v1=v1,
            v2=v2,
            v3=v3,
            normal=(raw[15], raw[16], raw[17]),
            offset=raw[18],
            owner_slot=owner_slot,
            dynamic=dynamic,
            min_x=min(v1[0], v2[0], v3[0]),
            max_x=max(v1[0], v2[0], v3[0]),
            min_z=min(v1[2], v2[2], v3[2]),
            max_z=max(v1[2], v2[2], v3[2]),
        )

    def _read_partition_lists(
        self, mem_bytes: bytes, part_addr: int, dynamic: bool
    ) -> tuple[dict[tuple[bool, int, int, int], list[Surf]], dict[int, Surf], list[Surf]]:
        cells: dict[tuple[bool, int, int, int], list[Surf]] = {}
        tris: dict[int, Surf] = {}
        mlen = len(mem_bytes)
        for cz in range(NUM_CELLS):
            for cx in range(NUM_CELLS):
                head = part_addr + (cz * NUM_CELLS + cx) * 24
                for kind in (0, 1, 2):
                    node, _ = SURFACE_NODE_STRUCT.unpack_from(mem_bytes, head + kind * 8)
                    if not node:
                        continue
                    lst: list[Surf] = []
                    guard = 0
                    while node and guard < 4096:
                        guard += 1
                        if node + 8 > mlen:
                            break
                        next_node, s_addr = SURFACE_NODE_STRUCT.unpack_from(mem_bytes, node)
                        node = next_node
                        if not s_addr or s_addr + SURFACE_STRUCT.size > mlen:
                            continue
                        s = tris.get(s_addr)
                        if s is None:
                            s = self._unpack_surf(mem_bytes, s_addr, kind, dynamic)
                            tris[s_addr] = s
                        lst.append(s)
                    if lst:
                        cells[(dynamic, cx, cz, kind)] = lst
        return cells, tris, list(tris.values())

    def read_snapshot(self, frame: int) -> PartitionSnapshot:
        b = jc._base_ptr(self.game)
        mlen = self.game.memory.data_len(self.game.store)
        mem_bytes = ctypes.string_at(b, mlen)

        lvl = struct.unpack_from("<h", mem_bytes, A_JP["gCurrLevelNum"])[0]
        area_idx = struct.unpack_from("<h", mem_bytes, A_JP["gCurrAreaIndex"])[0]
        area_ptr = struct.unpack_from("<I", mem_bytes, A_JP["gCurrentArea"])[0]
        terrain = struct.unpack_from("<H", mem_bytes, area_ptr + 2)[0] if 0 < area_ptr < mlen - 4 else 0
        nodes_alloc = struct.unpack_from("<I", mem_bytes, A_JP["gSurfaceNodesAllocated"])[0]

        mobj = struct.unpack_from("<I", mem_bytes, MS_MARIO_OBJ)[0]
        mplat = struct.unpack_from("<I", mem_bytes, mobj + OBJ_platform)[0] if 0 < mobj < mlen - 0x220 else 0
        mplat_slot = (
            (mplat - OBJ_POOL) // OBJ_SIZE
            if mplat >= OBJ_POOL and (mplat - OBJ_POOL) % OBJ_SIZE == 0
            else -1
        )
        mario = {
            "level": lvl,
            "area": area_idx,
            "pos": struct.unpack_from("<3f", mem_bytes, MS_POS),
            "vel": struct.unpack_from("<3f", mem_bytes, MS_VEL),
            "fv": struct.unpack_from("<f", mem_bytes, MS_FORWARD_VEL)[0],
            "yaw": struct.unpack_from("<h", mem_bytes, MS_FACE_YAW)[0],
            "act": struct.unpack_from("<I", mem_bytes, MS_ACTION)[0],
            "fl_h": struct.unpack_from("<f", mem_bytes, MS_FLOOR_HEIGHT)[0],
            "cl_h": struct.unpack_from("<f", mem_bytes, MS_CEIL_HEIGHT)[0],
            "fl_ptr": struct.unpack_from("<I", mem_bytes, MS_FLOOR_PTR)[0],
            "cl_ptr": struct.unpack_from("<I", mem_bytes, MS_CEIL_PTR)[0],
            "hp": struct.unpack_from("<h", mem_bytes, MS_HEALTH)[0],
            "squish": mem_bytes[MS_SQUISH_TIMER],
            "platform_slot": mplat_slot,
            "gt": struct.unpack_from("<I", mem_bytes, A_JP["gGlobalTimer"])[0],
        }

        snap = PartitionSnapshot(frame, terrain, nodes_alloc, mario)

        cache_key = (lvl, area_idx)
        if self._static_cache_key != cache_key:
            self._static_cells, self._static_tris, self._static_list = self._read_partition_lists(
                mem_bytes, A_JP["gStaticSurfacePartition"], False
            )
            self._static_cache_key = cache_key

        dyn_cells, dyn_tris, dyn_list = self._read_partition_lists(
            mem_bytes, A_JP["gDynamicSurfacePartition"], True
        )

        snap.cells = dict(self._static_cells)
        snap.cells.update(dyn_cells)
        snap.tris = dict(self._static_tris)
        snap.tris.update(dyn_tris)
        snap.static_tris = self._static_list
        snap.dynamic_tris = dyn_list

        interesting_slots = {27, 32, 34, 35, 36, 43, 59, 62, 67, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85, 87}
        for s in dyn_list:
            if s.owner_slot >= 0:
                interesting_slots.add(s.owner_slot)
        for slot in sorted(interesting_slots):
            o = OBJ_POOL + slot * OBJ_SIZE
            if o + OBJ_SIZE > mlen:
                continue
            af = struct.unpack_from("<H", mem_bytes, o + jc.OBJ_activeFlags)[0]
            if not af:
                continue
            bhv = struct.unpack_from("<I", mem_bytes, o + jc.OBJ_behavior)[0]
            name = BHV_NAMES.get(bhv & 0xFFFFFF, f"0x{bhv:08x}")
            info: dict[str, Any] = {
                "slot": slot,
                "name": name,
                "pos": struct.unpack_from("<3f", mem_bytes, o + OBJ_oPosX),
                "vel": struct.unpack_from("<3f", mem_bytes, o + OBJ_oVelX),
                "fv": struct.unpack_from("<f", mem_bytes, o + OBJ_oForwardVel)[0],
                "act": struct.unpack_from("<i", mem_bytes, o + OBJ_oAction)[0],
                "tmr": struct.unpack_from("<i", mem_bytes, o + OBJ_oTimer)[0],
                "face": (
                    struct.unpack_from("<i", mem_bytes, o + OBJ_oFaceAnglePitch)[0],
                    struct.unpack_from("<i", mem_bytes, o + OBJ_oFaceAngleYaw)[0],
                    struct.unpack_from("<i", mem_bytes, o + OBJ_oFaceAngleRoll)[0],
                ),
                "ang_vel": (
                    struct.unpack_from("<i", mem_bytes, o + OBJ_oAngleVelPitch)[0],
                    struct.unpack_from("<i", mem_bytes, o + OBJ_oAngleVelYaw)[0],
                    struct.unpack_from("<i", mem_bytes, o + OBJ_oAngleVelRoll)[0],
                ),
                "col_dist": struct.unpack_from("<f", mem_bytes, o + OBJ_oCollisionDistance)[0],
            }
            if "TiltingInvertedPyramid" in name:
                info["norm"] = struct.unpack_from("<3f", mem_bytes, o + OBJ_oTiltingPyramidNormalX)
                info["latch"] = struct.unpack_from("<i", mem_bytes, o + OBJ_oTiltingPyramidMarioOnPlatform)[0]
            if "SeesawPlatform" in name:
                info["seesaw_pitch_vel"] = struct.unpack_from("<f", mem_bytes, o + OBJ_oSeesawPlatformPitchVel)[0]
            snap.owners[slot] = info
        return snap


# ==============================================================================
# Exact SM64 PU-Lift Math (`mtxf_align_terrain_normal` + `linear_mtxf_mul_vec3f`)
# ==============================================================================
def mtxf_align_terrain_normal_mat3(nx: float, ny: float, nz: float) -> np.ndarray:
    up = np.array([nx, ny, nz], dtype=np.float32)
    un = float(np.linalg.norm(up))
    up = up / np.float32(un) if un > 0.0 else np.array([0.0, 1.0, 0.0], dtype=np.float32)
    lat = np.array([0.0, 0.0, 1.0], dtype=np.float32)
    left = np.cross(up, lat).astype(np.float32)
    ln = float(np.linalg.norm(left))
    left = left / np.float32(ln) if ln > 0.0 else np.array([1.0, 0.0, 0.0], dtype=np.float32)
    fwd = np.cross(left, up).astype(np.float32)
    fn = float(np.linalg.norm(fwd))
    fwd = fwd / np.float32(fn) if fn > 0.0 else np.array([0.0, 0.0, 1.0], dtype=np.float32)
    return np.stack([left, up, fwd], axis=0)


def approach_by_inc(goal: float, src: float, inc: float = 0.01) -> float:
    if src <= goal:
        return goal if (goal - src) < inc else src + inc
    return goal if (goal - src) > -inc else src - inc


COMPASS_PUS = (
    ("PU(+1,0)", 1, 0),
    ("PU(-1,0)", -1, 0),
    ("PU(0,+1)", 0, 1),
    ("PU(0,-1)", 0, -1),
    ("PU(+1,+1)", 1, 1),
    ("PU(+1,-1)", 1, -1),
    ("PU(-1,+1)", -1, 1),
    ("PU(-1,-1)", -1, -1),
)


def compute_pyramid_pu_lift(
    norm: tuple[float, float, float], obj_pos: tuple[float, float, float]
) -> dict[str, Any]:
    """Exact SM64 `tilting_inverted_pyramid.inc.c` PU carry across all 8 compass PU directions."""
    nx, ny, nz = norm
    m_before = mtxf_align_terrain_normal_mat3(nx, ny, nz)
    best = {"max_dy_per_pu": 0.0, "axis": None, "carry_vec_per_pu": (0.0, 0.0, 0.0), "min_m_pu_to_deck": None}
    for label, pu_x, pu_z in COMPASS_PUS:
        dx = 65536.0 * pu_x
        dz = 65536.0 * pu_z
        d = math.sqrt(dx * dx + 500.0 * 500.0 + dz * dz)
        gx, gy, gz = dx / d, 500.0 / d, dz / d
        nx2 = approach_by_inc(gx, nx, 0.01)
        ny2 = approach_by_inc(gy, ny, 0.01)
        nz2 = approach_by_inc(gz, nz, 0.01)
        m_after = mtxf_align_terrain_normal_mat3(nx2, ny2, nz2)
        dm = m_after - m_before
        v = np.array([dx, 300.0, dz], dtype=np.float32)
        carry = dm.T @ v  # Exact SM64 linear_mtxf_mul_vec3f: dst[i] = sum_k M[k][i] * v[k]
        cy = float(carry[1])
        if cy > best["max_dy_per_pu"]:
            need_dy = max(0.0, -1279.0 - (obj_pos[1] + 307.0) + 50.0)
            m_pu = math.ceil(need_dy / cy) if cy > 1e-3 else None
            best = {
                "max_dy_per_pu": round(cy, 2),
                "axis": label,
                "carry_vec_per_pu": (round(float(carry[0]), 2), round(cy, 2), round(float(carry[2]), 2)),
                "min_m_pu_to_deck": m_pu,
                "norm_after": (round(nx2, 4), round(ny2, 4), round(nz2, 4)),
            }
    return best


def verify_collision_parity(snap: PartitionSnapshot) -> dict[str, Any]:
    mx, my, mz = snap.mario["pos"]
    fl_s, fl_h = snap.find_floor_exact(mx, my, mz)
    cl_s, cl_h = snap.find_ceil_exact(mx, fl_h + 80.0, mz)
    return {
        "mario_fl_h": snap.mario["fl_h"],
        "our_fl_h": fl_h,
        "fl_err": abs(snap.mario["fl_h"] - fl_h),
        "mario_cl_h": snap.mario["cl_h"],
        "our_cl_h": cl_h,
        "cl_err": abs(snap.mario["cl_h"] - cl_h),
        "fl_ptr_match": (fl_s.addr if fl_s else 0) == snap.mario["fl_ptr"],
        "cl_ptr_match": (cl_s.addr if cl_s else 0) == snap.mario["cl_ptr"],
    }


# ==============================================================================
# Fast Triangle-BBox Vectorized Multi-Layer 5-Layer Scanner
# ==============================================================================
def scan_region_fast(
    snap: PartitionSnapshot,
    x_min: int,
    x_max: int,
    z_min: int,
    z_max: int,
    step: int,
    y_min: float = -4000.0,
    y_max: float = 6000.0,
    bully_y: float | None = None,
    check_walls: bool = True,
    dynamic_only_filter: bool = False,
    check_oob: bool = True,
) -> dict[str, Any]:
    """Vectorized triangle-bbox 5-layer scanner (~25-60x faster than pixel-loop, exact SM64 math)."""
    xs_arr = np.arange(x_min, x_max + 1, step, dtype=np.int32)
    zs_arr = np.arange(z_min, z_max + 1, step, dtype=np.int32)
    nx_g = len(xs_arr)
    nz_g = len(zs_arr)
    if nx_g == 0 or nz_g == 0:
        return {
            "squish_pockets": [],
            "oob_cracks": [],
            "extract_ledges": [],
            "wall_pins": [],
            "slope_wall_pins": [],
            "exposed_ceils": [],
            "seam_pairs": [],
        }

    # Collect relevant floor triangles in bbox + y_band
    cand_floors: list[Surf] = []
    # Include static floors even in dynamic_only_filter so dynamic ceilings & seams against static floors work!
    for s in snap.static_tris:
        if s.kind != 0 or s.stype in (SURFACE_CAMERA_BOUNDARY, SURFACE_INTANGIBLE) or s.normal[1] == 0.0:
            continue
        if s.max_x < x_min or s.min_x > x_max or s.max_z < z_min or s.min_z > z_max:
            continue
        if s.upper_y < y_min or s.lower_y > y_max:
            continue
        cand_floors.append(s)
    for s in snap.dynamic_tris:
        if s.kind != 0 or s.stype in (SURFACE_CAMERA_BOUNDARY, SURFACE_INTANGIBLE) or s.normal[1] == 0.0:
            continue
        if s.max_x < x_min or s.min_x > x_max or s.max_z < z_min or s.min_z > z_max:
            continue
        if s.upper_y < y_min or s.lower_y > y_max:
            continue
        cand_floors.append(s)

    # Also build dynamic-surface xz mask if dynamic_only_filter=True so we only run expensive
    # ceil/wall queries on pixels near a dynamic surface (floor, ceil, or wall)!
    dyn_mask = None
    if dynamic_only_filter:
        dyn_mask = np.zeros((nz_g, nx_g), dtype=bool)
        for s in snap.dynamic_tris:
            if s.max_x < x_min - 64 or s.min_x > x_max + 64 or s.max_z < z_min - 64 or s.min_z > z_max + 64:
                continue
            if s.upper_y < y_min - 200 or s.lower_y > y_max + 200:
                continue
            ix0 = max(0, (s.min_x - 64 - x_min) // step)
            ix1 = min(nx_g - 1, (s.max_x + 64 - x_min + step - 1) // step)
            iz0 = max(0, (s.min_z - 64 - z_min) // step)
            iz1 = min(nz_g - 1, (s.max_z + 64 - z_min + step - 1) // step)
            if ix0 <= ix1 and iz0 <= iz1:
                dyn_mask[iz0 : iz1 + 1, ix0 : ix1 + 1] = True

    # Rasterize all floor layers using per-triangle vectorized bbox!
    grid_top_h = np.full((nz_g, nx_g), FLOOR_LOWER_LIMIT, dtype=np.float32)
    grid_top_owner = np.full((nz_g, nx_g), -999, dtype=np.int32)
    grid_top_type = np.full((nz_g, nx_g), -1, dtype=np.int32)

    # For squish / extract / wall-pin checks, store candidate (iz, ix, surf, fl_h)
    layer_hits: list[tuple[int, int, Surf, float]] = []

    for s in cand_floors:
        ix0 = max(0, (s.min_x - x_min + step - 1) // step)
        ix1 = min(nx_g - 1, (s.max_x - x_min) // step)
        iz0 = max(0, (s.min_z - z_min + step - 1) // step)
        iz1 = min(nz_g - 1, (s.max_z - z_min) // step)
        if ix0 > ix1 or iz0 > iz1:
            continue
        sub_x = xs_arr[ix0 : ix1 + 1]
        sub_z = zs_arr[iz0 : iz1 + 1]
        X, Z = np.meshgrid(sub_x, sub_z)
        x1, _, z1 = s.v1
        x2, _, z2 = s.v2
        x3, _, z3 = s.v3
        m = ((z1 - Z) * (x2 - x1) - (x1 - X) * (z2 - z1) >= 0) & (
            (z2 - Z) * (x3 - x2) - (x2 - X) * (z3 - z2) >= 0
        ) & ((z3 - Z) * (x1 - x3) - (x3 - X) * (z1 - z3) >= 0)
        if not np.any(m):
            continue
        nx_f = np.float32(s.normal[0])
        ny_f = np.float32(s.normal[1])
        nz_f = np.float32(s.normal[2])
        oo_f = np.float32(s.offset)
        H = -(X.astype(np.float32) * nx_f + Z.astype(np.float32) * nz_f + oo_f) / ny_f
        m &= (H >= np.float32(y_min)) & (H <= np.float32(y_max))
        if not np.any(m):
            continue

        # Update top floor grid
        sub_top = grid_top_h[iz0 : iz1 + 1, ix0 : ix1 + 1]
        better = m & (H > sub_top)
        if np.any(better):
            sub_top[better] = H[better]
            grid_top_owner[iz0 : iz1 + 1, ix0 : ix1 + 1][better] = s.owner_slot
            grid_top_type[iz0 : iz1 + 1, ix0 : ix1 + 1][better] = s.stype

        # Keep pixels that pass dynamic_only_filter (or all pixels in static mode)
        if dyn_mask is not None:
            m_eval = m & dyn_mask[iz0 : iz1 + 1, ix0 : ix1 + 1]
        else:
            m_eval = m
        if np.any(m_eval):
            rz, rx = np.nonzero(m_eval)
            hs = H[rz, rx]
            for j in range(len(rz)):
                layer_hits.append((iz0 + int(rz[j]), ix0 + int(rx[j]), s, float(hs[j])))

    # Pre-build ceiling bbox mask so we only call find_ceil_exact where a ceiling actually overlaps!
    ceil_mask = np.zeros((nz_g, nx_g), dtype=bool)
    for s in snap.static_tris:
        if s.kind != 1 or s.stype == SURFACE_CAMERA_BOUNDARY:
            continue
        if s.max_x < x_min or s.min_x > x_max or s.max_z < z_min or s.min_z > z_max:
            continue
        ix0 = max(0, (s.min_x - x_min) // step)
        ix1 = min(nx_g - 1, (s.max_x - x_min + step - 1) // step)
        iz0 = max(0, (s.min_z - z_min) // step)
        iz1 = min(nz_g - 1, (s.max_z - z_min + step - 1) // step)
        if ix0 <= ix1 and iz0 <= iz1:
            ceil_mask[iz0 : iz1 + 1, ix0 : ix1 + 1] = True
    for s in snap.dynamic_tris:
        if s.kind != 1 or s.stype == SURFACE_CAMERA_BOUNDARY:
            continue
        if s.max_x < x_min or s.min_x > x_max or s.max_z < z_min or s.min_z > z_max:
            continue
        ix0 = max(0, (s.min_x - x_min) // step)
        ix1 = min(nx_g - 1, (s.max_x - x_min + step - 1) // step)
        iz0 = max(0, (s.min_z - z_min) // step)
        iz1 = min(nz_g - 1, (s.max_z - z_min + step - 1) // step)
        if ix0 <= ix1 and iz0 <= iz1:
            ceil_mask[iz0 : iz1 + 1, ix0 : ix1 + 1] = True

    wall_mask = np.zeros((nz_g, nx_g), dtype=bool)
    if check_walls:
        for lst in (snap.static_tris, snap.dynamic_tris):
            for s in lst:
                if s.kind != 2 or s.stype == SURFACE_CAMERA_BOUNDARY:
                    continue
                if s.upper_y < y_min - 80 or s.lower_y > y_max + 80:
                    continue
                if s.max_x < x_min - 52 or s.min_x > x_max + 52 or s.max_z < z_min - 52 or s.min_z > z_max + 52:
                    continue
                ix0 = max(0, (s.min_x - 52 - x_min) // step)
                ix1 = min(nx_g - 1, (s.max_x + 52 - x_min + step - 1) // step)
                iz0 = max(0, (s.min_z - 52 - z_min) // step)
                iz1 = min(nz_g - 1, (s.max_z + 52 - z_min + step - 1) // step)
                if ix0 <= ix1 and iz0 <= iz1:
                    wall_mask[iz0 : iz1 + 1, ix0 : ix1 + 1] = True

    squish_pockets: list[dict[str, Any]] = []
    extract_ledges: list[dict[str, Any]] = []
    wall_pins: list[dict[str, Any]] = []
    slope_wall_pins: list[dict[str, Any]] = []
    grid_top_ceil = np.full((nz_g, nx_g), CELL_HEIGHT_LIMIT, dtype=np.float32)

    mpos = snap.mario["pos"]
    b27 = snap.owners.get(27)
    bpos = b27["pos"] if b27 else None

    for iz, ix, fl_s, fl_h in layer_hits:
        x = int(xs_arr[ix])
        z = int(zs_arr[iz])

        # Layer 3b: Dynamic Extraction Ledges (y in [-3155, -3071])
        if fl_s.dynamic and -3155.0 <= fl_h <= -3071.0:
            extract_ledges.append(
                {
                    "x": x,
                    "z": z,
                    "fl_h": round(fl_h, 2),
                    "owner": fl_s.owner_slot,
                    "cap_3161": fl_h <= -3161.0 + 78.0,
                    "cap_3181": fl_h <= -3181.0 + 78.0,
                    "cap_cur_bully": (bully_y is not None) and (fl_h <= bully_y + 78.0) and (fl_h > bully_y + 1.0),
                    "ny": round(fl_s.normal[1], 4),
                }
            )

        cl_s = None
        cl_h = CELL_HEIGHT_LIMIT
        if ceil_mask[iz, ix]:
            cl_s, cl_h = snap.find_ceil_exact(x, fl_h + 80.0, z)
            if abs(fl_h - float(grid_top_h[iz, ix])) < 0.05:
                grid_top_ceil[iz, ix] = cl_h

            # Layer 2: Exact INPUT_SQUISHED (requires fl_dyn or cl_dyn, mario.c:1350!)
            # vs Static Pedro Spot / Exposed-Ceiling Wall (mario_step.c:301 & 438!)
            if cl_s is not None:
                gap = cl_h - fl_h
                if 2.0 <= gap <= 160.0:
                    if (not dynamic_only_filter) or fl_s.dynamic or cl_s.dynamic:
                        # CRITICAL EXACTNESS CHECK: Does SM64's find_floor(x, fl_h, z) actually
                        # return `fl_s` (not snap up <= 78u onto a higher floor like lava -3071)?
                        fl_win, fl_win_h = snap.find_floor_exact(x, fl_h, z)
                        standable = (fl_win is not None) and (fl_win.addr == fl_s.addr)
                        if standable:
                            cnx, cny, cnz = cl_s.normal
                            is_dyn_squish = (fl_s.dynamic or cl_s.dynamic) and (gap <= 150.0)
                            is_pedro_spot = (not fl_s.dynamic) and (not cl_s.dynamic)
                            is_steep_ceil = cny > -0.95
                            is_unclamped = is_dyn_squish and (cny > -0.866 or (math.hypot(cnx, cnz) >= 0.30))
                            dm = math.hypot(x - mpos[0], z - mpos[2])
                            db = math.hypot(x - bpos[0], z - bpos[2]) if bpos else 99999.0
                            squish_pockets.append(
                                {
                                    "x": x,
                                    "z": z,
                                    "fl_h": round(fl_h, 2),
                                    "cl_h": round(cl_h, 2),
                                    "gap": round(gap, 2),
                                    "strict_150": gap <= 150.0,
                                    "dyn_squish": is_dyn_squish,
                                    "pedro_spot": is_pedro_spot,
                                    "fl_owner": fl_s.owner_slot,
                                    "fl_dyn": fl_s.dynamic,
                                    "fl_type": fl_s.stype,
                                    "lava": fl_s.stype == SURFACE_BURNING,
                                    "cl_owner": cl_s.owner_slot,
                                    "cl_dyn": cl_s.dynamic,
                                    "cl_normal": (round(cnx, 4), round(cny, 4), round(cnz, 4)),
                                    "steep_ceil": is_steep_ceil,
                                    "unclamped_release": is_unclamped,
                                    "dist_mario_xz": round(dm, 1),
                                    "dist_b27_xz": round(db, 1),
                                }
                            )

        # Layer 5a & 5b: Exact Wall-Wall & Steep-Slope-into-Wall Pinning Wedges
        if check_walls and wall_mask[iz, ix]:
            w24 = snap.find_walls_exact(x, fl_h, z, offset_y=24.0, radius=50.0)
            w50 = snap.find_walls_exact(x, fl_h, z, offset_y=50.0, radius=50.0)
            if not w24 and not w50:
                continue
            wmap = {w.addr: (w, off) for (w, off) in w24}
            for w, off in w50:
                if w.addr not in wmap:
                    wmap[w.addr] = (w, off)
            wlist = list(wmap.values())
            if dynamic_only_filter and not (fl_s.dynamic or any(w.dynamic for w, _ in wlist)):
                continue

            if len(wlist) >= 2:
                min_dot = 1.0
                best_pair = None
                for i in range(len(wlist)):
                    w1, _ = wlist[i]
                    n1x, _, n1z = w1.normal
                    l1 = math.hypot(n1x, n1z)
                    if l1 < 1e-4:
                        continue
                    for j in range(i + 1, len(wlist)):
                        w2, _ = wlist[j]
                        n2x, _, n2z = w2.normal
                        l2 = math.hypot(n2x, n2z)
                        if l2 < 1e-4:
                            continue
                        d = (n1x * n2x + n1z * n2z) / (l1 * l2)
                        if d < min_dot:
                            min_dot = d
                            best_pair = (w1, w2)
                if min_dot < -0.25 and best_pair is not None:
                    w1, w2 = best_pair
                    wall_pins.append(
                        {
                            "x": x,
                            "z": z,
                            "fl_h": round(fl_h, 2),
                            "fl_owner": fl_s.owner_slot,
                            "fl_lava": fl_s.stype == SURFACE_BURNING,
                            "w1_owner": w1.owner_slot,
                            "w2_owner": w2.owner_slot,
                            "w1_n": (round(w1.normal[0], 3), round(w1.normal[2], 3)),
                            "w2_n": (round(w2.normal[0], 3), round(w2.normal[2], 3)),
                            "dot_xz": round(min_dot, 3),
                            "num_walls": len(wlist),
                            "has_dyn": fl_s.dynamic or w1.dynamic or w2.dynamic,
                            "ceil_gap": round(cl_h - fl_h, 1) if cl_s else None,
                        }
                    )

            slim = steep_limit_for_type(fl_s.stype, snap.terrain)
            if fl_s.normal[1] <= slim:
                fnx, fny, fnz = fl_s.normal
                fl_l = math.hypot(fnx, fnz)
                if fl_l > 1e-4:
                    for w, _ in wlist:
                        wnx, _, wnz = w.normal
                        wl = math.hypot(wnx, wnz)
                        if wl > 1e-4:
                            d = (fnx * wnx + fnz * wnz) / (fl_l * wl)
                            if d < -0.25:
                                slope_wall_pins.append(
                                    {
                                        "x": x,
                                        "z": z,
                                        "fl_h": round(fl_h, 2),
                                        "fl_owner": fl_s.owner_slot,
                                        "fl_ny": round(fny, 4),
                                        "w_owner": w.owner_slot,
                                        "w_n": (round(wnx, 3), round(wnz, 3)),
                                        "dot_slope_wall": round(d, 3),
                                        "has_dyn": fl_s.dynamic or w.dynamic,
                                        "ceil_gap": round(cl_h - fl_h, 1) if cl_s else None,
                                    }
                                )
                                break

    # Vectorized Adjacency Pass: OOB cracks, Exposed Ceilings, Platform-to-Platform Seams
    oob_cracks: list[dict[str, Any]] = []
    exposed_ceils: list[dict[str, Any]] = []
    seam_pairs: dict[tuple[int, int], dict[str, Any]] = {}

    valid = grid_top_owner != -999
    if check_oob:
        # Find NULL pixels adjacent to valid pixels
        adj_valid = np.zeros_like(valid)
        adj_valid[:, 1:] |= valid[:, :-1]
        adj_valid[:, :-1] |= valid[:, 1:]
        adj_valid[1:, :] |= valid[:-1, :]
        adj_valid[:-1, :] |= valid[1:, :]
        oob_cand = (~valid) & adj_valid
        rz, rx = np.nonzero(oob_cand)
        for j in range(len(rz)):
            iz, ix = int(rz[j]), int(rx[j])
            x1, z1 = int(xs_arr[ix]), int(zs_arr[iz])
            fl_any, _ = snap.find_floor_exact(x1, 10000.0, z1)
            if fl_any is None:
                # Pick first valid neighbor
                for dz, dx in ((0, 1), (1, 0), (0, -1), (-1, 0)):
                    nz2, nx2 = iz + dz, ix + dx
                    if 0 <= nz2 < nz_g and 0 <= nx2 < nx_g and valid[nz2, nx2]:
                        oob_cracks.append(
                            {
                                "x": x1,
                                "z": z1,
                                "adj_owner": int(grid_top_owner[nz2, nx2]),
                                "adj_h": round(float(grid_top_h[nz2, nx2]), 1),
                                "adj_lava": int(grid_top_type[nz2, nx2]) == SURFACE_BURNING,
                            }
                        )
                        break

    # Exposed ceilings (low ceiling < 160u next to open neighbor within 78u vertical)
    gap_grid = grid_top_ceil - grid_top_h
    low_c = valid & (grid_top_ceil < CELL_HEIGHT_LIMIT) & (gap_grid >= 2.0) & (gap_grid < 160.0)
    if np.any(low_c):
        rz, rx = np.nonzero(low_c)
        for j in range(len(rz)):
            iz, ix = int(rz[j]), int(rx[j])
            h1 = float(grid_top_h[iz, ix])
            for dz, dx in ((0, 1), (1, 0), (0, -1), (-1, 0)):
                nz2, nx2 = iz + dz, ix + dx
                if 0 <= nz2 < nz_g and 0 <= nx2 < nx_g and valid[nz2, nx2]:
                    if float(gap_grid[nz2, nx2]) >= 160.0 and abs(float(grid_top_h[nz2, nx2]) - h1) <= 78.0:
                        exposed_ceils.append(
                            {
                                "x": int(xs_arr[ix]),
                                "z": int(zs_arr[iz]),
                                "fl_h": round(h1, 1),
                                "cl_h": round(float(grid_top_ceil[iz, ix]), 1),
                                "gap": round(float(gap_grid[iz, ix]), 1),
                                "owner": int(grid_top_owner[iz, ix]),
                            }
                        )
                        break

    # Platform-to-platform seam pairs (east and south edges where owner changes)
    for (sl_a, sl_b) in (
        ((slice(None), slice(None, -1)), (slice(None), slice(1, None))),
        ((slice(None, -1), slice(None)), (slice(1, None), slice(None))),
    ):
        oa = grid_top_owner[sl_a]
        ob = grid_top_owner[sl_b]
        diff = (oa != -999) & (ob != -999) & (oa != ob)
        if not np.any(diff):
            continue
        rz, rx = np.nonzero(diff)
        ha = grid_top_h[sl_a]
        hb = grid_top_h[sl_b]
        ta = grid_top_type[sl_a]
        tb = grid_top_type[sl_b]
        for j in range(len(rz)):
            iz, ix = int(rz[j]), int(rx[j])
            o1, o2 = int(oa[iz, ix]), int(ob[iz, ix])
            h1, h2 = float(ha[iz, ix]), float(hb[iz, ix])
            dy = abs(h2 - h1)
            pair = (min(o1, o2), max(o1, o2))
            prev = seam_pairs.get(pair)
            if prev is None or dy < prev["min_dy"]:
                seam_pairs[pair] = {
                    "owner_a": pair[0],
                    "owner_b": pair[1],
                    "min_dy": round(dy, 2),
                    "h_low": round(min(h1, h2), 2),
                    "h_high": round(max(h1, h2), 2),
                    "x": int(xs_arr[ix]),
                    "z": int(zs_arr[iz]),
                    "involves_lava": (int(ta[iz, ix]) == SURFACE_BURNING) or (int(tb[iz, ix]) == SURFACE_BURNING),
                    "reach_class": (
                        "STEP_UP_78"
                        if dy <= 78.0
                        else "LIP_0XA_140"
                        if dy <= 140.0
                        else "BOOST_0XA_360"
                        if dy <= 360.0
                        else "BARRIER"
                    ),
                }

    return {
        "squish_pockets": squish_pockets,
        "oob_cracks": oob_cracks,
        "extract_ledges": extract_ledges,
        "wall_pins": wall_pins,
        "slope_wall_pins": slope_wall_pins,
        "exposed_ceils": exposed_ceils,
        "seam_pairs": list(seam_pairs.values()),
    }


def cluster_points(points: list[dict[str, Any]], cell_size: int = 200, key_extra=None) -> list[dict[str, Any]]:
    buckets: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for p in points:
        bx = int(p["x"]) // cell_size
        bz = int(p["z"]) // cell_size
        by = int(p.get("fl_h", p.get("adj_h", 0.0))) // 250
        extra = key_extra(p) if key_extra else ()
        buckets[(bx, by, bz) + extra].append(p)
    clusters = []
    for k, pts in buckets.items():
        xs = [p["x"] for p in pts]
        zs = [p["z"] for p in pts]
        rep = pts[0]
        entry = {
            "count_px": len(pts),
            "x_range": [min(xs), max(xs)],
            "z_range": [min(zs), max(zs)],
            "center_xz": [round(sum(xs) / len(xs), 1), round(sum(zs) / len(zs), 1)],
            "sample": rep,
        }
        if "gap" in rep:
            entry["min_gap"] = round(min(p["gap"] for p in pts), 2)
            entry["max_gap"] = round(max(p["gap"] for p in pts), 2)
            entry["any_strict_150"] = any(p["strict_150"] for p in pts)
            entry["any_unclamped"] = any(p["unclamped_release"] for p in pts)
            entry["any_non_lava"] = any(not p["lava"] for p in pts)
        if "fl_h" in rep:
            entry["fl_h_range"] = [round(min(p["fl_h"] for p in pts), 1), round(max(p["fl_h"] for p in pts), 1)]
        if "dot_xz" in rep:
            entry["min_dot_xz"] = round(min(p["dot_xz"] for p in pts), 3)
        if "dot_slope_wall" in rep:
            entry["min_dot_slope_wall"] = round(min(p["dot_slope_wall"] for p in pts), 3)
        clusters.append(entry)
    clusters.sort(key=lambda c: (-c["count_px"], c["center_xz"][0], c["center_xz"][1]))
    return clusters


# ==============================================================================
# Suite A: Full-BitFS Static Multi-Layer Scan (16u global + 8u lower-to-deck)
# ==============================================================================
def run_suite_a_static(gen: SM64GameGenerator, ref_pads: list[GamePad]) -> dict[str, Any]:
    t0 = time.time()
    g = gen.create_game()
    for p in ref_pads[:3005]:
        g.step_game(p)
    reader = LiveSurfaceReader(g)
    snap = reader.read_snapshot(3005)
    parity = verify_collision_parity(snap)

    non_lava_xs, non_lava_zs = [], []
    for s in snap.static_tris:
        if s.kind == 0 and s.stype == SURFACE_BURNING:
            continue
        for v in (s.v1, s.v2, s.v3):
            non_lava_xs.append(v[0])
            non_lava_zs.append(v[2])
    gx0 = max(-8160, (min(non_lava_xs) // 16) * 16 - 64)
    gx1 = min(8160, (max(non_lava_xs) // 16) * 16 + 64)
    gz0 = max(-8160, (min(non_lava_zs) // 16) * 16 - 64)
    gz1 = min(8160, (max(non_lava_zs) // 16) * 16 + 64)

    res_global = scan_region_fast(snap, gx0, gx1, gz0, gz1, step=16, y_min=-3500.0, y_max=6000.0, check_walls=True)
    res_lower = scan_region_fast(snap, -3600, 7400, -1400, 1000, step=8, y_min=-3200.0, y_max=-900.0, check_walls=True)

    # Also check ALL static floors below Upper Deck (-1279) with their exact 3D bboxes (for 0xA barrier graph!)
    static_lower_ledges = defaultdict(lambda: [1e9, -1e9, 1e9, -1e9, 1e9, -1e9, 0])
    for s in snap.static_tris:
        if s.kind == 0 and s.stype != SURFACE_BURNING and s.lower_y <= -900:
            tier = int(round(s.upper_y / 40.0) * 40)
            bx = int(((s.min_x + s.max_x) // 2) // 800)
            rec = static_lower_ledges[(tier, bx)]
            rec[0] = min(rec[0], s.min_x)
            rec[1] = max(rec[1], s.max_x)
            rec[2] = min(rec[2], s.lower_y)
            rec[3] = max(rec[3], s.upper_y)
            rec[4] = min(rec[4], s.min_z)
            rec[5] = max(rec[5], s.max_z)
            rec[6] += 1
    lower_ledge_summary = [
        {"x": [v[0], v[1]], "y": [v[2], v[3]], "z": [v[4], v[5]], "tris": v[6]}
        for _, v in sorted(static_lower_ledges.items(), key=lambda kv: -kv[1][3])
    ]

    squish_all = cluster_points(
        res_global["squish_pockets"] + res_lower["squish_pockets"],
        cell_size=200,
        key_extra=lambda p: (p["lava"], p["unclamped_release"]),
    )
    wall_pins_all = cluster_points(
        res_global["wall_pins"] + res_lower["wall_pins"],
        cell_size=200,
        key_extra=lambda p: (p["fl_lava"],),
    )
    slope_pins_all = cluster_points(
        res_global["slope_wall_pins"] + res_lower["slope_wall_pins"],
        cell_size=200,
        key_extra=lambda p: (),
    )
    oob_all = cluster_points(
        res_global["oob_cracks"] + res_lower["oob_cracks"],
        cell_size=256,
        key_extra=lambda p: (p["adj_lava"],),
    )

    return {
        "elapsed_s": round(time.time() - t0, 2),
        "parity": parity,
        "static_tri_counts": {
            "total": len(snap.static_tris),
            "floor": sum(1 for s in snap.static_tris if s.kind == 0),
            "ceil": sum(1 for s in snap.static_tris if s.kind == 1),
            "wall": sum(1 for s in snap.static_tris if s.kind == 2),
        },
        "scan_bbox_global": [gx0, gx1, gz0, gz1],
        "squish_clusters": squish_all,
        "wall_pin_clusters": wall_pins_all,
        "slope_wall_pin_clusters": slope_pins_all,
        "oob_crack_clusters": oob_all[:40],
        "exposed_ceil_count": len(res_global["exposed_ceils"]) + len(res_lower["exposed_ceils"]),
        "lower_static_ledges": lower_ledge_summary,
    }


# ==============================================================================
# Suite B: Real Power-On Every-Frame Replay Scanner (ZERO RAM Edits!)
# ==============================================================================
def run_replay_scan(
    gen: SM64GameGenerator,
    label: str,
    m64_path: Path,
    scan_from: int,
    scan_to: int | None = None,
    coast_frames: int = 0,
    stride: int = 1,
    box_radius: int = 850,
    grid_step: int = 16,
) -> dict[str, Any]:
    t0 = time.time()
    pads = load_m64_pads(m64_path)
    if scan_to is None:
        scan_to = len(pads)
    g = gen.create_game()
    reader = LiveSurfaceReader(g)

    max_fl_err = 0.0
    max_cl_err = 0.0
    parity_checks = 0

    squish_events: list[dict[str, Any]] = []
    extract_events: list[dict[str, Any]] = []
    pin_events: list[dict[str, Any]] = []
    pu_lift_best: dict[int, dict[str, Any]] = {}
    seam_best: dict[tuple[int, int], dict[str, Any]] = {}
    dyn_slots_seen: set[int] = set()
    mario_squish_frames: list[dict[str, Any]] = []
    neutral = GamePad(0, 0, 0)
    total_frames = scan_to + coast_frames

    for f in range(1, total_frames + 1):
        pad = pads[f - 1] if f <= len(pads) else neutral
        g.step_game(pad)
        if f < scan_from:
            continue
        if (f - scan_from) % stride != 0 and f != scan_to and f != total_frames:
            continue

        snap = reader.read_snapshot(f)
        if snap.mario["level"] != 19:
            continue

        if parity_checks < 300 and (f % 20 == 0 or f == scan_to):
            par = verify_collision_parity(snap)
            max_fl_err = max(max_fl_err, par["fl_err"])
            max_cl_err = max(max_cl_err, par["cl_err"])
            parity_checks += 1

        if snap.mario["squish"] > 0 or snap.mario["act"] == 0x00020339:
            mario_squish_frames.append(
                {
                    "frame": f,
                    "pos": [round(v, 1) for v in snap.mario["pos"]],
                    "act": hex(snap.mario["act"]),
                    "fv": round(snap.mario["fv"], 2),
                }
            )

        for s in snap.dynamic_tris:
            if s.owner_slot >= 0:
                dyn_slots_seen.add(s.owner_slot)

        # Layer 4: Only TiltingInvertedPyramid applies rotational PU carry (verified from C source!)
        for slot, info in snap.owners.items():
            if "TiltingInvertedPyramid" in info["name"]:
                pu = compute_pyramid_pu_lift(info["norm"], info["pos"])
                prev = pu_lift_best.get(slot)
                if prev is None or pu["max_dy_per_pu"] > prev["max_dy_per_pu"]:
                    pu_lift_best[slot] = {
                        "frame": f,
                        "slot": slot,
                        "name": info["name"],
                        "norm": [round(v, 4) for v in info["norm"]],
                        **pu,
                    }

        mx, my, mz = snap.mario["pos"]
        x0 = max(-8160, int(mx - box_radius) // grid_step * grid_step)
        x1 = min(8160, int(mx + box_radius) // grid_step * grid_step)
        z0 = max(-8160, int(mz - box_radius) // grid_step * grid_step)
        z1 = min(8160, int(mz + box_radius) // grid_step * grid_step)
        b27 = snap.owners.get(27)
        bully_y = b27["pos"][1] if b27 else None

        res = scan_region_fast(
            snap,
            x0,
            x1,
            z0,
            z1,
            step=grid_step,
            y_min=my - 600.0,
            y_max=my + 600.0,
            bully_y=bully_y,
            check_walls=True,
            dynamic_only_filter=True,
            check_oob=False,
        )

        steep_sq = [p for p in res["squish_pockets"] if p["unclamped_release"]]
        nonlava_sq = [p for p in res["squish_pockets"] if not p["lava"]]
        if steep_sq or nonlava_sq:
            squish_events.append(
                {
                    "frame": f,
                    "coast": f > scan_to,
                    "n_steep_px": len(steep_sq),
                    "n_nonlava_px": len(nonlava_sq),
                    "n_nonlava_steep_px": sum(1 for p in nonlava_sq if p["unclamped_release"]),
                    "best_nonlava": min(nonlava_sq, key=lambda p: p["dist_mario_xz"]) if nonlava_sq else None,
                    "best_steep": min(steep_sq, key=lambda p: p["dist_mario_xz"]) if steep_sq else None,
                }
            )

        cap_ledges = [p for p in res["extract_ledges"] if p["cap_3161"] or p["cap_3181"] or p["cap_cur_bully"]]
        if cap_ledges:
            extract_events.append(
                {
                    "frame": f,
                    "coast": f > scan_to,
                    "n_px": len(cap_ledges),
                    "n_cap_3161": sum(1 for p in cap_ledges if p["cap_3161"]),
                    "n_cap_3181": sum(1 for p in cap_ledges if p["cap_3181"]),
                    "n_cap_cur": sum(1 for p in cap_ledges if p["cap_cur_bully"]),
                    "min_y": round(min(p["fl_h"] for p in cap_ledges), 2),
                    "owners": sorted({p["owner"] for p in cap_ledges}),
                    "bully_y": round(bully_y, 2) if bully_y is not None else None,
                    "bully_fv": round(b27["fv"], 2) if b27 else None,
                }
            )

        if res["wall_pins"] or res["slope_wall_pins"]:
            pin_events.append(
                {
                    "frame": f,
                    "n_wall_pins": len(res["wall_pins"]),
                    "n_slope_pins": len(res["slope_wall_pins"]),
                    "sample_wall": res["wall_pins"][0] if res["wall_pins"] else None,
                    "sample_slope": res["slope_wall_pins"][0] if res["slope_wall_pins"] else None,
                }
            )

        for sm in res["seam_pairs"]:
            pair = (sm["owner_a"], sm["owner_b"])
            prev = seam_best.get(pair)
            if prev is None or sm["min_dy"] < prev["min_dy"]:
                seam_best[pair] = {"frame": f, **sm}

    nonlava_steep_frames = [e for e in squish_events if e["n_nonlava_steep_px"] > 0]
    nonlava_any_frames = [e for e in squish_events if e["n_nonlava_px"] > 0]
    extract_cur_frames = [e for e in extract_events if e["n_cap_cur"] > 0]

    return {
        "label": label,
        "m64": str(m64_path.name),
        "mode": "power_on_zero_ram_edits",
        "scan_range": [scan_from, scan_to],
        "coast_frames": coast_frames,
        "stride": stride,
        "elapsed_s": round(time.time() - t0, 2),
        "parity": {"checks": parity_checks, "max_fl_err": round(max_fl_err, 5), "max_cl_err": round(max_cl_err, 5)},
        "dyn_slots_loaded": sorted(dyn_slots_seen),
        "mario_live_squish_frames_count": len(mario_squish_frames),
        "squish_summary": {
            "frames_with_steep_squish": len(squish_events),
            "frames_with_nonlava_squish": len(nonlava_any_frames),
            "frames_with_nonlava_steep_squish": len(nonlava_steep_frames),
            "peak_nonlava_steep": max(nonlava_steep_frames, key=lambda e: e["n_nonlava_steep_px"]) if nonlava_steep_frames else None,
            "first_nonlava_steep": nonlava_steep_frames[0] if nonlava_steep_frames else None,
            "peak_steep_any": max(squish_events, key=lambda e: e["n_steep_px"]) if squish_events else None,
        },
        "extract_summary": {
            "frames_with_extract_ledge": len(extract_events),
            "frames_capturing_live_bully": len(extract_cur_frames),
            "first_live_capture": extract_cur_frames[0] if extract_cur_frames else None,
            "deepest_ledge": min(extract_events, key=lambda e: e["min_y"]) if extract_events else None,
        },
        "pin_summary": {
            "frames_with_dyn_pins": len(pin_events),
            "peak_wall_pins": max(pin_events, key=lambda e: e["n_wall_pins"]) if pin_events else None,
            "peak_slope_pins": max(pin_events, key=lambda e: e["n_slope_pins"]) if pin_events else None,
        },
        "pu_lift_best": list(pu_lift_best.values()),
        "seam_matrix_best": sorted(seam_best.values(), key=lambda s: s["min_dy"]),
    }


# ==============================================================================
# Suite C: Diagnostic M(phi) All-21-Dynamic-Objects Phase & Joint-Permutation Sweep
# ==============================================================================
def _save_mem(g) -> bytes:
    return ctypes.string_at(jc._base_ptr(g), g.memory.data_len(g.store))


def _load_mem(g, snap: bytes) -> None:
    ctypes.memmove(jc._base_ptr(g), snap, len(snap))


def _wf32(g, addr: int, val: float) -> None:
    ctypes.memmove(jc._base_ptr(g) + addr, struct.pack("<f", val), 4)


def _ws32(g, addr: int, val: int) -> None:
    ctypes.memmove(jc._base_ptr(g) + addr, struct.pack("<i", val), 4)


def _wu32(g, addr: int, val: int) -> None:
    ctypes.memmove(jc._base_ptr(g) + addr, struct.pack("<I", val), 4)


def _force_all_collision_loaded(g) -> list[int]:
    """Diagnostic-only: set oCollisionDistance=25000 on every BitFS collision object so SM64's
    native `load_object_collision_model()` populates all 21 objects in gDynamicSurfacePartition."""
    b = jc._base_ptr(g)
    slots = []
    for slot in range(jc.OBJECT_COUNT):
        o = OBJ_POOL + slot * OBJ_SIZE
        if not jc.read_u16(b, o + jc.OBJ_activeFlags):
            continue
        if jc.read_u32(b, o + jc.OBJ_collisionData):
            _wf32(g, o + OBJ_oCollisionDistance, 25000.0)
            _wf32(g, o + OBJ_oDrawingDistance, 25000.0)
            slots.append(slot)
    return slots


def _park_mario_far(g) -> None:
    """Keep Mario safely parked in air without triggering platform tilts/sinks."""
    b = jc._base_ptr(g)
    mobj = struct.unpack("<I", ctypes.string_at(b + MS_MARIO_OBJ, 4))[0]
    for a in (MS_POS, mobj + OBJ_oPosX, mobj + 0x20):
        _wf32(g, a, -7500.0)
        _wf32(g, a + 4, 2500.0)
        _wf32(g, a + 8, 0.0)
    _wu32(g, MS_ACTION, 0x0100088C)
    _wf32(g, MS_FORWARD_VEL, 0.0)
    _wf32(g, MS_VEL, 0.0)
    _wf32(g, MS_VEL + 4, 0.0)
    _wf32(g, MS_VEL + 8, 0.0)


def run_suite_c_m_phi_sweep(gen: SM64GameGenerator, ref_pads: list[GamePad], v10_pads: list[GamePad] | None = None) -> dict[str, Any]:
    t0 = time.time()
    g = gen.create_game()
    # Start from v10@3120 where Track 85 is already naturally activated so it sweeps its FULL loop!
    seed_pads = v10_pads if v10_pads is not None else ref_pads
    for p in seed_pads[:3120]:
        g.step_game(p)
    all_col_slots = _force_all_collision_loaded(g)
    base_snap = _save_mem(g)
    reader = LiveSurfaceReader(g)
    neutral = GamePad(0, 0, 0)

    # ------------------------------------------------------------------
    # C1: Full 750-frame Autonomous Cycle across ALL 21 Dynamic Objects
    #     (750f covers the ENTIRE Track 85 loop past Pyr2 -> Pyr1 -> Shelf!)
    # ------------------------------------------------------------------
    _load_mem(g, base_snap)
    c1_slots_loaded: set[int] = set()
    c1_slot_bounds: dict[int, list[float]] = {}
    c1_squish: list[dict[str, Any]] = []
    c1_pins: list[dict[str, Any]] = []
    c1_seams: dict[tuple[int, int], dict[str, Any]] = {}
    c1_ang_vel_nonzero: set[int] = set()
    track85_phase_snaps: list[tuple[int, float, float, bytes]] = []

    for t in range(1, 751):
        _park_mario_far(g)
        g.step_game(neutral)

        # Save snapshots across Track 85's passage under Pyramid 2 (-2866) & Pyramid 1 (-1945)
        b = jc._base_ptr(g)
        t85_x = jc.read_f32(b, OBJ_POOL + 85 * OBJ_SIZE + OBJ_oPosX)
        t85_y = jc.read_f32(b, OBJ_POOL + 85 * OBJ_SIZE + OBJ_oPosY)
        if t % 6 == 0 and -3350.0 <= t85_x <= -1450.0 and t85_y >= -3280.0:
            track85_phase_snaps.append((t, t85_x, t85_y, _save_mem(g)))

        if t <= 360 and t % 4 != 0:
            continue
        if t > 360 and t % 12 != 0:
            continue
        snap = reader.read_snapshot(t)
        for s in snap.dynamic_tris:
            if s.owner_slot >= 0:
                c1_slots_loaded.add(s.owner_slot)
                bb = c1_slot_bounds.setdefault(s.owner_slot, [1e9, -1e9, 1e9, -1e9, 1e9, -1e9])
                bb[0] = min(bb[0], s.min_x)
                bb[1] = max(bb[1], s.max_x)
                bb[2] = min(bb[2], s.lower_y)
                bb[3] = max(bb[3], s.upper_y)
                bb[4] = min(bb[4], s.min_z)
                bb[5] = max(bb[5], s.max_z)
        for slot, info in snap.owners.items():
            if any(v != 0 for v in info["ang_vel"]):
                c1_ang_vel_nonzero.add(slot)

        # Scan full BitFS dynamic footprint at 24u
        res = scan_region_fast(
            snap, -7600, 7400, -1300, 1100, step=24, y_min=-3600.0, y_max=5800.0,
            check_walls=True, dynamic_only_filter=True, check_oob=False
        )
        for p in res["squish_pockets"]:
            if p["unclamped_release"] or not p["lava"]:
                p["phase_t"] = t
                c1_squish.append(p)
        for p in res["wall_pins"]:
            p["phase_t"] = t
            c1_pins.append({"kind": "wall_pin", **p})
        for p in res["slope_wall_pins"]:
            p["phase_t"] = t
            c1_pins.append({"kind": "slope_wall_pin", **p})
        for sm in res["seam_pairs"]:
            pair = (sm["owner_a"], sm["owner_b"])
            prev = c1_seams.get(pair)
            if prev is None or sm["min_dy"] < prev["min_dy"]:
                c1_seams[pair] = {"phase_t": t, **sm}

    # ------------------------------------------------------------------
    # C2: Joint M(phi) Sweep — Track 85 Phase x Pyramid 1 (84) & Pyramid 2 (83) Tilt Grid
    # ------------------------------------------------------------------
    c2_nonlava_squish: list[dict[str, Any]] = []
    c2_steep_squish_any: list[dict[str, Any]] = []
    c2_pins: list[dict[str, Any]] = []
    c2_seams: dict[tuple[int, int], dict[str, Any]] = {}
    c2_pu_best: dict[int, dict[str, Any]] = {}
    c2_combos_tested = 0

    # Ensure we have Track 85 snapshots across BOTH Pyramid 2 (-2866) and Pyramid 1 (-1945)
    if len(track85_phase_snaps) > 10:
        idxs = np.linspace(0, len(track85_phase_snaps) - 1, 10, dtype=int)
        track85_phase_snaps = [track85_phase_snaps[i] for i in idxs]
    elif not track85_phase_snaps:
        track85_phase_snaps = [(0, -2600.0, -3200.0, base_snap)]

    tilt_vals = (-0.45, -0.30, -0.15, 0.0, 0.15, 0.30, 0.45)
    # Dense PU lift sweep across full reachable normal hemisphere (exact formula, pure math -> instant!)
    for slot, cx, cz in ((83, -2866.0, -715.0), (84, -1945.0, -715.0)):
        best_pu = {"max_dy_per_pu": 0.0}
        for nxi in np.linspace(-0.60, 0.60, 25):
            for nzi in np.linspace(-0.60, 0.60, 25):
                if nxi * nxi + nzi * nzi > 0.56:  # reachable |n_xz| <= 0.75
                    continue
                nyi = math.sqrt(max(0.01, 1.0 - nxi * nxi - nzi * nzi))
                pu = compute_pyramid_pu_lift((float(nxi), nyi, float(nzi)), (cx, -3225.0, cz))
                if pu["max_dy_per_pu"] > best_pu["max_dy_per_pu"]:
                    best_pu = {"norm": [round(float(nxi), 3), round(nyi, 3), round(float(nzi), 3)], **pu}
        c2_pu_best[slot] = best_pu

    # Live WASM joint Track 85 x Pyramid 1 & 2 collision sweep
    for t_ph, t85_x, t85_y, ph_snap in track85_phase_snaps:
        for nx_i in (-0.45, -0.25, 0.0, 0.25, 0.45):
            for nz_i in (-0.45, -0.25, 0.0, 0.25, 0.45):
                if nx_i * nx_i + nz_i * nz_i > 0.45:
                    continue
                ny_i = math.sqrt(1.0 - nx_i * nx_i - nz_i * nz_i)
                _load_mem(g, ph_snap)
                for pslot in (83, 84):
                    po = OBJ_POOL + pslot * OBJ_SIZE
                    _wf32(g, po + OBJ_oTiltingPyramidNormalX, nx_i)
                    _wf32(g, po + OBJ_oTiltingPyramidNormalY, ny_i)
                    _wf32(g, po + OBJ_oTiltingPyramidNormalZ, nz_i)
                    _ws32(g, po + OBJ_oTiltingPyramidMarioOnPlatform, 0)
                _park_mario_far(g)
                g.step_game(neutral)
                snap = reader.read_snapshot(t_ph)
                c2_combos_tested += 1

                res = scan_region_fast(
                    snap, -3400, -1400, -1200, 150, step=16, y_min=-3500.0, y_max=-2600.0,
                    check_walls=True, dynamic_only_filter=True, check_oob=False
                )
                for p in res["squish_pockets"]:
                    p["t_ph"] = t_ph
                    p["t85_xy"] = [round(t85_x, 1), round(t85_y, 1)]
                    p["pyr_norm"] = [round(nx_i, 2), round(ny_i, 3), round(nz_i, 2)]
                    if not p["lava"]:
                        c2_nonlava_squish.append(p)
                    elif p["unclamped_release"]:
                        c2_steep_squish_any.append(p)
                for p in res["wall_pins"]:
                    p["t_ph"] = t_ph
                    p["pyr_norm"] = [round(nx_i, 2), round(ny_i, 3), round(nz_i, 2)]
                    c2_pins.append({"kind": "wall_pin", **p})
                for p in res["slope_wall_pins"]:
                    p["t_ph"] = t_ph
                    p["pyr_norm"] = [round(nx_i, 2), round(ny_i, 3), round(nz_i, 2)]
                    c2_pins.append({"kind": "slope_wall_pin", **p})
                for sm in res["seam_pairs"]:
                    pair = (sm["owner_a"], sm["owner_b"])
                    prev = c2_seams.get(pair)
                    if prev is None or sm["min_dy"] < prev["min_dy"]:
                        c2_seams[pair] = {"t_ph": t_ph, "t85_y": round(t85_y, 1), "pyr_norm": [nx_i, round(ny_i, 2), nz_i], **sm}

    # ------------------------------------------------------------------
    # C3: Exhaustive Seesaw 72 & 73 Extreme Pitch Sweep (-56°..+56°, step 0x200)
    #     Checking static steep underside ceilings (ny=-0.528), Pole 67, Cage 79, & Upper Deck!
    # ------------------------------------------------------------------
    c3_seesaw_results = []
    for slot in (72, 73):
        o = OBJ_POOL + slot * OBJ_SIZE
        best_max_y = -99999.0
        best_pitch = 0
        best_crest_xyz = None
        nonlava_sq_hits = []
        lava_sq_hits = []
        pin_hits = []
        best_seams: dict[tuple[int, int], dict[str, Any]] = {}
        for pitch in range(-0x2800, 0x2801, 0x200):
            _load_mem(g, base_snap)
            _ws32(g, o + OBJ_oFaceAnglePitch, pitch)
            _wf32(g, o + OBJ_oSeesawPlatformPitchVel, 0.0)
            _park_mario_far(g)
            g.step_game(neutral)
            snap = reader.read_snapshot(pitch)
            s_tris = [s for s in snap.dynamic_tris if s.owner_slot == slot]
            if not s_tris:
                continue
            for s in s_tris:
                if s.kind == 0:
                    for v in (s.v1, s.v2, s.v3):
                        if v[1] > best_max_y:
                            best_max_y = v[1]
                            best_pitch = pitch
                            best_crest_xyz = list(v)
            bx = [v[0] for s in s_tris for v in (s.v1, s.v2, s.v3)]
            bz = [v[2] for s in s_tris for v in (s.v1, s.v2, s.v3)]
            res = scan_region_fast(
                snap, min(bx) - 120, max(bx) + 120, min(bz) - 120, max(bz) + 120,
                step=12, y_min=-3400.0, y_max=-1000.0, check_walls=True, dynamic_only_filter=True, check_oob=False
            )
            nl_sq = [p for p in res["squish_pockets"] if not p["lava"]]
            lv_sq = [p for p in res["squish_pockets"] if p["lava"] and p["unclamped_release"]]
            if nl_sq:
                nonlava_sq_hits.append({"pitch_deg": round(pitch * 360.0 / 65536.0, 1), "n_px": len(nl_sq), "n_steep": sum(1 for p in nl_sq if p["unclamped_release"]), "sample": nl_sq[0]})
            if lv_sq:
                lava_sq_hits.append({"pitch_deg": round(pitch * 360.0 / 65536.0, 1), "n_px": len(lv_sq), "sample": lv_sq[0]})
            if res["wall_pins"] or res["slope_wall_pins"]:
                pin_hits.append({"pitch_deg": round(pitch * 360.0 / 65536.0, 1), "n_wall": len(res["wall_pins"]), "n_slope": len(res["slope_wall_pins"]), "sample": (res["wall_pins"] or res["slope_wall_pins"])[0]})
            for sm in res["seam_pairs"]:
                pair = (sm["owner_a"], sm["owner_b"])
                prev = best_seams.get(pair)
                if prev is None or sm["min_dy"] < prev["min_dy"]:
                    best_seams[pair] = {"pitch_deg": round(pitch * 360.0 / 65536.0, 1), **sm}

        c3_seesaw_results.append(
            {
                "slot": slot,
                "max_crest_y": best_max_y,
                "gap_to_upper_deck_m1279": round(-1279.0 - best_max_y, 1),
                "best_pitch_deg": round(best_pitch * 360.0 / 65536.0, 1),
                "best_crest_xyz": best_crest_xyz,
                "nonlava_squish_pitches": nonlava_sq_hits[:10],
                "lava_steep_squish_pitches": lava_sq_hits[:5],
                "pin_pitches": pin_hits[:10],
                "seam_matrix_best": sorted(best_seams.values(), key=lambda s: s["min_dy"]),
            }
        )

    # ------------------------------------------------------------------
    # C4: Elevator 75 Full Activated Stroke (real Mario ride -> full ascent!) + Sinking Plat 81
    # ------------------------------------------------------------------
    _load_mem(g, base_snap)
    o75 = OBJ_POOL + 75 * OBJ_SIZE
    e75_squish: list[dict[str, Any]] = []
    e75_pins: list[dict[str, Any]] = []
    e75_seams: dict[tuple[int, int], dict[str, Any]] = {}
    e75_y_min, e75_y_max = 1e9, -1e9
    e75_x_min, e75_x_max = 1e9, -1e9
    # Place Mario onto Elevator 75 once so SM64 naturally lands him on it and rides it all the way up!
    b = jc._base_ptr(g)
    ex0, ey0, ez0 = struct.unpack_from("<3f", ctypes.string_at(b + o75 + OBJ_oPosX, 12), 0)
    mobj = struct.unpack("<I", ctypes.string_at(b + MS_MARIO_OBJ, 4))[0]
    _wu32(g, mobj + OBJ_platform, 0)
    for a in (MS_POS, mobj + OBJ_oPosX, mobj + 0x20):
        _wf32(g, a, ex0)
        _wf32(g, a + 4, ey0 + 180.0)
        _wf32(g, a + 8, ez0)
    _wu32(g, MS_ACTION, 0x0100088C)
    _wf32(g, MS_FORWARD_VEL, 0.0)
    _wf32(g, MS_VEL, 0.0)
    _wf32(g, MS_VEL + 4, 0.0)
    _wf32(g, MS_VEL + 8, 0.0)
    for t in range(1, 320):
        g.step_game(neutral)
        b = jc._base_ptr(g)
        ex, ey, ez = struct.unpack_from("<3f", ctypes.string_at(b + o75 + OBJ_oPosX, 12), 0)
        e75_x_min, e75_x_max = min(e75_x_min, ex), max(e75_x_max, ex)
        e75_y_min, e75_y_max = min(e75_y_min, ey), max(e75_y_max, ey)
        if t % 6 == 0:
            snap = reader.read_snapshot(t)
            res = scan_region_fast(
                snap, int(ex - 600), int(ex + 600), int(ez - 500), int(ez + 500),
                step=16, y_min=ey - 400.0, y_max=ey + 400.0, check_walls=True, dynamic_only_filter=True, check_oob=False
            )
            for p in res["squish_pockets"]:
                if not p["lava"] or p["unclamped_release"]:
                    p["t"] = t
                    e75_squish.append(p)
            for p in res["wall_pins"]:
                p["t"] = t
                e75_pins.append({"kind": "wall_pin", **p})
            for sm in res["seam_pairs"]:
                pair = (sm["owner_a"], sm["owner_b"])
                prev = e75_seams.get(pair)
                if prev is None or sm["min_dy"] < prev["min_dy"]:
                    e75_seams[pair] = {"t": t, "e75_y": round(ey, 1), **sm}

    # Also test Sinking Platform 81 when naturally ridden by Mario
    sinking_loaded = {}
    for sslot in (81, 79):
        _load_mem(g, base_snap)
        oslot = OBJ_POOL + sslot * OBJ_SIZE
        sy_min, sy_max = 1e9, -1e9
        sq_hits = []
        b = jc._base_ptr(g)
        sx0, sy0, sz0 = struct.unpack_from("<3f", ctypes.string_at(b + oslot + OBJ_oPosX, 12), 0)
        mobj = struct.unpack("<I", ctypes.string_at(b + MS_MARIO_OBJ, 4))[0]
        _wu32(g, mobj + OBJ_platform, 0)
        for a in (MS_POS, mobj + OBJ_oPosX, mobj + 0x20):
            _wf32(g, a, sx0)
            _wf32(g, a + 4, sy0 + 180.0)
            _wf32(g, a + 8, sz0)
        _wu32(g, MS_ACTION, 0x0100088C)
        for t in range(1, 140):
            g.step_game(neutral)
            b = jc._base_ptr(g)
            if jc.read_i16(b, A_JP["gCurrLevelNum"]) != 19:
                break
            sx, sy, sz = struct.unpack_from("<3f", ctypes.string_at(b + oslot + OBJ_oPosX, 12), 0)
            sy_min, sy_max = min(sy_min, sy), max(sy_max, sy)
            if t % 10 == 0:
                snap = reader.read_snapshot(t)
                res = scan_region_fast(
                    snap, int(sx - 500), int(sx + 500), int(sz - 500), int(sz + 500),
                    step=20, y_min=sy - 300.0, y_max=sy + 500.0, check_walls=False, dynamic_only_filter=True, check_oob=False
                )
                for p in res["squish_pockets"]:
                    if not p["lava"] or p["unclamped_release"]:
                        p["t"] = t
                        sq_hits.append(p)
        sinking_loaded[str(sslot)] = {
            "y_range_mario_loaded": [round(sy_min, 1), round(sy_max, 1)],
            "squish_count": len(sq_hits),
            "squish_sample": sq_hits[0] if sq_hits else None,
        }

    return {
        "elapsed_s": round(time.time() - t0, 2),
        "mode": "diagnostic_m_phi_phase_sweep",
        "all_collision_slots_in_bitfs": all_col_slots,
        "c1_autonomous_360f": {
            "slots_loaded_simultaneously": sorted(c1_slots_loaded),
            "slots_with_nonzero_ang_vel": sorted(c1_ang_vel_nonzero),
            "slot_3d_bounds": {str(k): [round(x, 1) for x in v] for k, v in sorted(c1_slot_bounds.items())},
            "squish_clusters": cluster_points(c1_squish, 200, lambda p: (p["lava"], p["unclamped_release"], p["cl_owner"], p["fl_owner"]))[:30],
            "pin_clusters": cluster_points(c1_pins, 200, lambda p: (p["kind"], p["fl_owner"]))[:30],
            "seam_matrix_best": sorted(c1_seams.values(), key=lambda s: s["min_dy"])[:40],
        },
        "c2_joint_track85_x_pyramids": {
            "combos_tested_live_wasm": c2_combos_tested,
            "track85_phases_sampled": [[t, round(x, 1), round(y, 1)] for t, x, y, _ in track85_phase_snaps],
            "pyramid_8compass_pu_lift_best": c2_pu_best,
            "nonlava_squish_clusters": cluster_points(c2_nonlava_squish, 150, lambda p: (p["unclamped_release"], p["fl_owner"], p["cl_owner"]))[:20],
            "lava_steep_squish_clusters": cluster_points(c2_steep_squish_any, 200, lambda p: (p["cl_owner"],))[:15],
            "pin_clusters": cluster_points(c2_pins, 200, lambda p: (p["kind"], p["fl_owner"]))[:20],
            "seam_matrix_best": sorted(c2_seams.values(), key=lambda s: s["min_dy"])[:20],
        },
        "c3_seesaw_extreme_pitch": c3_seesaw_results,
        "c4_elevator75_and_sinking": {
            "elevator_75_stroke": {
                "x_range": [round(e75_x_min, 1), round(e75_x_max, 1)],
                "y_range": [round(e75_y_min, 1), round(e75_y_max, 1)],
                "squish_clusters": cluster_points(e75_squish, 200, lambda p: (p["lava"], p["cl_owner"]))[:10],
                "pin_clusters": cluster_points(e75_pins, 200, lambda p: (p["fl_owner"],))[:10],
                "seam_matrix_best": sorted(e75_seams.values(), key=lambda s: s["min_dy"])[:15],
            },
            "sinking_mario_loaded": sinking_loaded,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Exhaustive Every-Frame Live BitFS 0xA Surface Partition Scanner (JP WASM)")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--stride", type=int, default=1, help="Frame stride for main live replays (default 1 = EVERY SINGLE FRAME)")
    parser.add_argument("--merge-suite-c", action="store_true", help="Re-run Suite C only and merge into existing bitfs_live_geo_events.json")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    t_start = time.time()
    print(f"[bitfs_live_geo_viz] Loading JP WASM: {JP_WASM}")
    gen = SM64GameGenerator(JP_WASM.read_bytes())

    shared = VENTURI_ROOT / "runs" / "ds_swarm" / "shared_notes"
    bitfs_dir = VENTURI_ROOT / "runs" / "bitfs_0xa"
    v18b_m64 = shared / "v18b_bitfs_0xa_live_extract_jp.m64"
    v17_m64 = shared / "v17_bitfs_0xa_oob_bully_battery_jp.m64"
    v10_m64 = bitfs_dir / "v10_west_corner_gap78_f3522_jp.m64"
    v7_m64 = bitfs_dir / "v7_seesaw_crest_f3751_jp.m64"
    v5_m64 = bitfs_dir / "v5_pole_top_f3703_jp.m64"
    ref_pads = load_m64_pads(v18b_m64)
    v10_pads = load_m64_pads(v10_m64)

    out_json = args.out_dir / "bitfs_live_geo_events.json"
    if args.merge_suite_c and out_json.exists():
        catalog = json.loads(out_json.read_text())
        print("[Suite C] Re-running Diagnostic M(phi) Full-Loop Track85 + All-21-Dynamic-Objects Sweep...")
        suite_c = run_suite_c_m_phi_sweep(gen, ref_pads, v10_pads)
        print(
            f"  Suite C done in {suite_c['elapsed_s']}s | ALL slots loaded: {suite_c['c1_autonomous_360f']['slots_loaded_simultaneously']} | "
            f"C2 combos={suite_c['c2_joint_track85_x_pyramids']['combos_tested_live_wasm']} nonlava_sq={len(suite_c['c2_joint_track85_x_pyramids']['nonlava_squish_clusters'])}"
        )
        catalog["suite_c_diagnostic_m_phi_sweep"] = suite_c
        catalog["meta"]["suite_c_updated_elapsed_s"] = suite_c["elapsed_s"]
        out_json.write_text(json.dumps(catalog, indent=2))
        print(f"\n[DONE] Updated catalog: {out_json} ({out_json.stat().st_size:,} bytes)")
        return

    print("[Suite A] Full-BitFS Static Exhaustive Multi-Layer Scan (16u global + 8u lower-to-deck)...")
    suite_a = run_suite_a_static(gen, ref_pads)
    print(
        f"  Suite A done in {suite_a['elapsed_s']}s | parity fl_err={suite_a['parity']['fl_err']:.5f} cl_err={suite_a['parity']['cl_err']:.5f} | "
        f"squish={len(suite_a['squish_clusters'])} wall_pins={len(suite_a['wall_pin_clusters'])} slope_pins={len(suite_a['slope_wall_pin_clusters'])}"
    )

    print(f"[Suite B] Real Power-On Live Every-Frame Replays (ZERO RAM Edits, stride={args.stride})...")
    suite_b = {}
    suite_b["v18b_early_escort_f3001_4500"] = run_replay_scan(
        gen, "v18b_early_escort", v18b_m64, scan_from=3001, scan_to=4500, coast_frames=0, stride=max(args.stride, 2), box_radius=800, grid_step=20
    )
    print(f"  v18b early (f3001..4500): {suite_b['v18b_early_escort_f3001_4500']['elapsed_s']}s")

    suite_b["v18b_shelf_to_extract_f4500_7318"] = run_replay_scan(
        gen, "v18b_shelf_to_extract_plus_coast", v18b_m64, scan_from=4500, scan_to=7118, coast_frames=200, stride=args.stride, box_radius=700, grid_step=16
    )
    print(f"  v18b main+coast (f4500..7318): {suite_b['v18b_shelf_to_extract_f4500_7318']['elapsed_s']}s")

    suite_b["v17_se_oob_battery"] = run_replay_scan(
        gen, "v17_se_oob_battery", v17_m64, scan_from=6000, scan_to=6061, coast_frames=120, stride=1, box_radius=650, grid_step=16
    )
    print(f"  v17 SE OOB (f6000..6181): {suite_b['v17_se_oob_battery']['elapsed_s']}s")

    suite_b["v10_track_gap78_squish"] = run_replay_scan(
        gen, "v10_track_gap78_squish", v10_m64, scan_from=3350, scan_to=3522, coast_frames=0, stride=1, box_radius=600, grid_step=12
    )
    print(f"  v10 Track gap78 (f3350..3522): {suite_b['v10_track_gap78_squish']['elapsed_s']}s")

    suite_b["v7_seesaw_crest_plus_coast"] = run_replay_scan(
        gen, "v7_seesaw_crest_plus_coast", v7_m64, scan_from=3400, scan_to=3751, coast_frames=200, stride=args.stride, box_radius=900, grid_step=20
    )
    print(f"  v7 Seesaw+coast (f3400..3951): {suite_b['v7_seesaw_crest_plus_coast']['elapsed_s']}s")

    suite_b["v5_pole_top"] = run_replay_scan(
        gen, "v5_pole_top", v5_m64, scan_from=3450, scan_to=3703, coast_frames=0, stride=args.stride, box_radius=900, grid_step=20
    )
    print(f"  v5 Pole top (f3450..3703): {suite_b['v5_pole_top']['elapsed_s']}s")

    print("[Suite C] Diagnostic M(phi) All-21-Dynamic-Objects Phase & Joint-Permutation Sweep...")
    suite_c = run_suite_c_m_phi_sweep(gen, ref_pads, v10_pads)
    print(
        f"  Suite C done in {suite_c['elapsed_s']}s | ALL slots loaded simultaneously: {suite_c['c1_autonomous_360f']['slots_loaded_simultaneously']}"
    )

    catalog = {
        "meta": {
            "tool": "venturi/tools/bitfs_live_geo_viz.py",
            "rom": "jp",
            "level": "L19A1 (BitFS)",
            "total_elapsed_s": round(time.time() - t_start, 2),
            "stride": args.stride,
        },
        "suite_a_static_exhaustive": suite_a,
        "suite_b_power_on_replays": suite_b,
        "suite_c_diagnostic_m_phi_sweep": suite_c,
    }

    out_json = args.out_dir / "bitfs_live_geo_events.json"
    out_json.write_text(json.dumps(catalog, indent=2))
    print(f"\n[DONE] Wrote machine-readable catalog: {out_json} ({out_json.stat().st_size:,} bytes) in {catalog['meta']['total_elapsed_s']}s")


if __name__ == "__main__":
    main()
