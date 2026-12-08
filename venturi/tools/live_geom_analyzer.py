#!/usr/bin/env python3
"""Rank collision opportunities observed in a power-on SM64 JP/US replay.

Distances use the live integer collision triangles. Between consecutive poses
the seam test interpolates matching vertices. Floor probes sample Mario's and
nearby stars' surroundings using the engine's cell and floor-list ordering.
The solve subcommand accepts the atlas TargetVolume JSON and replays each
generation-zero input plan. first_hit_after counts inputs from the source
frame, and is null when the proposal misses.
"""
import argparse
from collections import defaultdict
import ctypes
from dataclasses import dataclass
from functools import lru_cache
from itertools import chain
import json
import math
from pathlib import Path
import re
import subprocess
import struct
import sys

from venturi_cli import ATLAS_AUDIT, ROM_FILE, CliError, Emu, jc, load_power_on_movie, replay_window


BOUNDARY = 8192
CELL = 1024
PARTITIONS = ("floor", "ceiling", "wall")
SURFACE = struct.Struct("<hhbbhh9h4fI")
POOL_HEADER = struct.Struct("<III")
SURFACE_NODE = struct.Struct("<II")
BUTT_BOUNCE_NY = ctypes.c_float(0.9848077).value
CAMERA_BOUNDARY = 0x72
INTANGIBLE = 0x12
HAZARDS = {0x0A: "death_exit", 0x23: "instant_quicksand", 0x2D: "instant_quicksand"}
SEAM_LIMIT = 60
PROBE_SPACING = 128


@lru_cache(maxsize=2)
def behavior_names(rom):
    # Reuse the behavior table generated for the Rust state reader.
    layout = Path(__file__).resolve().parents[1] / "core" / "src" / "layout" / f"{rom}.rs"
    return {int(addr, 16): name for addr, name in
            re.findall(r'\((0x[0-9a-f]+), "(bhv\w+)"\)', layout.read_text())}


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def lerp(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def bounds(vertices):
    axes = tuple(zip(*vertices))
    return tuple(map(min, axes)), tuple(map(max, axes))


def box_distance_sq(a, b):
    return sum(max(0, low_a - high_b, low_b - high_a) ** 2
               for low_a, high_a, low_b, high_b in zip(*a, *b))


def edges(vertices):
    a, b, c = vertices
    return ((a, b), (b, c), (c, a))


def point_segment_sq(point, a, b):
    edge = sub(b, a)
    length_sq = dot(edge, edge)
    t = max(0, min(1, dot(sub(point, a), edge) / length_sq)) if length_sq else 0
    delta = sub(point, lerp(a, b, t))
    return dot(delta, delta)


def inside(point, sides, normal):
    return all(dot(cross(sub(b, a), sub(point, a)), normal) >= -1e-8 for a, b in sides)


def point_triangle_sq(point, sides, normal, normal_sq):
    if normal_sq:
        factor = dot(sub(point, sides[0][0]), normal) / normal_sq
        projected = tuple(p - factor * n for p, n in zip(point, normal))
        if inside(projected, sides, normal):
            return factor * factor * normal_sq
    return min(point_segment_sq(point, a, b) for a, b in sides)


def segment_pair_sq(a, b, c, d):
    u, v, w = sub(b, a), sub(d, c), sub(a, c)
    uu, vv, uv = dot(u, u), dot(v, v), dot(u, v)
    denom = uu * vv - uv * uv
    if denom > 1e-12:
        uw, vw = dot(u, w), dot(v, w)
        s, t = (uv * vw - vv * uw) / denom, (uu * vw - uv * uw) / denom
        if 0 <= s <= 1 and 0 <= t <= 1:
            delta = sub(lerp(a, b, s), lerp(c, d, t))
            return dot(delta, delta)
    return min(point_segment_sq(a, c, d), point_segment_sq(b, c, d),
               point_segment_sq(c, a, b), point_segment_sq(d, a, b))


def crosses_face(sides, other_sides, normal):
    for a, b in sides:
        da = dot(sub(a, other_sides[0][0]), normal)
        db = dot(sub(b, other_sides[0][0]), normal)
        if da != db and da * db <= 0 and inside(lerp(a, b, da / (da - db)), other_sides, normal):
            return True
    return False


def triangle_distance(a, b):
    a_edges, b_edges = edges(a), edges(b)
    an = cross(sub(a[1], a[0]), sub(a[2], a[0]))
    bn = cross(sub(b[1], b[0]), sub(b[2], b[0]))
    if crosses_face(a_edges, b_edges, bn) or crosses_face(b_edges, a_edges, an):
        return 0.0
    ann, bnn = dot(an, an), dot(bn, bn)
    return math.sqrt(min(
        *(point_triangle_sq(p, b_edges, bn, bnn) for p in a),
        *(point_triangle_sq(p, a_edges, an, ann) for p in b),
        *(segment_pair_sq(*s, *t) for s in a_edges for t in b_edges),
    ))


def swept_distance(a, b, old_a, old_b):
    """Find a near sample with bounded subframe subdivision of the linear sweep."""
    # Subtract shared translation from both motions for a tighter distance bound.
    origin = sub(a[0], old_a[0])
    speed = (max(math.dist(sub(now, old), origin) for now, old in zip(a, old_a))
             + max(math.dist(sub(now, old), origin) for now, old in zip(b, old_b)))
    end = triangle_distance(a, b)
    if end == 0 or speed == 0 or end - speed >= SEAM_LIMIT:
        return end, 1.0
    start = triangle_distance(old_a, old_b)
    best = min((end, 1.0), (start, 0.0), key=lambda sample: sample[0])
    intervals = [(0.0, 1.0, start, end)]
    while intervals:
        lo, hi, dlo, dhi = intervals.pop()
        if min(dlo, dhi) - speed * (hi - lo) / 2 >= min(SEAM_LIMIT, best[0]):
            continue
        mid = (lo + hi) / 2
        distance = triangle_distance(tuple(lerp(x, y, mid) for x, y in zip(old_a, a)),
                                     tuple(lerp(x, y, mid) for x, y in zip(old_b, b)))
        best = min(best, (distance, mid), key=lambda sample: sample[0])
        if best[0] == 0:
            break
        # At most 1/64 of a frame between samples, at finer resolution near fast surfaces.
        if hi - lo > 1 / 128 and speed * (hi - lo) > 2:
            intervals.extend(((lo, mid, dlo, distance), (mid, hi, distance, dhi)))
    return (end, 1.0) if best[1] == 0 and end < SEAM_LIMIT else best


@dataclass(frozen=True, slots=True)
class Triangle:
    address: int
    kind: str
    surface_type: int
    vertices: tuple
    normal: tuple
    offset: float
    owner: int
    dynamic: bool

    def floor_height(self, x, y, z):
        if self.surface_type == CAMERA_BOUNDARY or self.normal[1] == 0:
            return None
        for (ax, _, az), (bx, _, bz) in edges(self.vertices):
            if (az - z) * (bx - ax) - (ax - x) * (bz - az) < 0:
                return None
        nx, ny, nz = self.normal
        f32 = ctypes.c_float
        plane = f32(f32(x * nx).value + f32(z * nz).value).value
        height = f32(-f32(plane + self.offset).value / ny).value
        return height if y >= f32(height - 78).value else None


def signed16(value):
    return (int(value) + 32768) % 65536 - 32768


def cell_at(x, z):
    return ((x + BOUNDARY) // CELL, (z + BOUNDARY) // CELL)


def in_bounds(x, z):
    return -BOUNDARY < x < BOUNDARY and -BOUNDARY < z < BOUNDARY


def cells_in_box(box, margin=0):
    low, high = box
    min_x, min_z = cell_at(math.floor(low[0] - margin), math.floor(low[2] - margin))
    max_x, max_z = cell_at(math.ceil(high[0] + margin), math.ceil(high[2] + margin))
    for z in range(max(0, min_z), min(15, max_z) + 1):
        for x in range(max(0, min_x), min(15, max_x) + 1):
            yield x, z


def read_at(emu, address, layout):
    if address < 0 or address + layout.size > emu.mlen:
        raise CliError(f"collision RAM pointer {address:#x} is outside WASM memory")
    return layout.unpack(ctypes.string_at(emu.b + address, layout.size))


def dynamic_pool_order(emu):
    """Index live dynamic pool allocations by block order, independent of heap addresses."""
    pool = jc.read_u32(emu.b, emu.A["sDynamicSurfacePool"])
    if not pool:
        return {}
    block, capacity, used = read_at(emu, pool, POOL_HEADER)
    blocks = []
    seen = set()
    while block:
        if block in seen or used > capacity or block + 8 + used > emu.mlen:
            raise CliError(f"invalid dynamic surface pool at {pool:#x}")
        seen.add(block)
        blocks.append(range(block + 8, block + 8 + used - SURFACE.size + 1, SURFACE.size))
        block, _ = read_at(emu, block, SURFACE_NODE)
        # Blocks grow 100, 200, 400, ...; old blocks were filled to their last whole Surface.
        capacity //= 2
        used = capacity
    return {address: order for order, address in enumerate(
        address for block_surfaces in reversed(blocks) for address in block_surfaces)}


def read_partition(emu, dynamic, cells):
    name = "gDynamicSurfacePartition" if dynamic else "gStaticSurfacePartition"
    triangles, floors = {}, {}
    limit = jc.read_u32(emu.b, emu.A["gSurfaceNodesAllocated"])
    for x, z in cells:
        head = emu.A[name] + (z * 16 + x) * 24
        floors[x, z] = []
        for index, kind in enumerate(PARTITIONS):
            node, _ = read_at(emu, head + index * 8, SURFACE_NODE)
            visited = set()
            while node:
                if node in visited or len(visited) >= limit:
                    raise CliError(f"invalid {name} {kind} list in cell {(x, z)}")
                visited.add(node)
                node, address = read_at(emu, node, SURFACE_NODE)
                if not address:
                    raise CliError(f"null surface in {name} {kind} list in cell {(x, z)}")
                if address not in triangles:
                    raw = read_at(emu, address, SURFACE)
                    vertices = tuple(raw[i:i + 3] for i in (6, 9, 12))
                    triangles[address] = Triangle(address, kind, raw[0], vertices, raw[15:18],
                                                  raw[18], raw[19], dynamic)
                if index == 0:
                    floors[x, z].append(triangles[address])
    return triangles, floors


@dataclass(frozen=True, slots=True)
class Owner:
    slot: int | None
    behavior: int
    name: str
    model: int
    action: int
    timer: int
    pitch: int
    pitch_velocity: int
    seesaw_pitch_velocity: float | None = None

    origin: tuple = (0., 0., 0.)
    velocity: tuple = (0., 0., 0.)
    yaw: int = 0
    roll: int = 0
    yaw_velocity: int = 0
    roll_velocity: int = 0
    pendulum: tuple | None = None
    seesaw_load: float | None = None

    def report(self):
        row = {"slot": self.slot, "behavior": f"{self.behavior:#010x}", "name": self.name or None,
               "action": self.action, "timer": self.timer, "face_angle_pitch": self.pitch,
               "angle_vel_pitch": self.pitch_velocity}
        if self.seesaw_pitch_velocity is not None:
            row["seesaw_pitch_velocity"] = self.seesaw_pitch_velocity
        return row


@dataclass(slots=True)
class Scene:
    frame: int
    zone: tuple
    terrain: int
    centers: dict
    static: dict
    dynamic: dict
    static_floors: dict
    dynamic_floors: dict
    owners: dict
    warp_op: int = 0
    world_pos: tuple | None = None
    velocity: tuple = (0., 0., 0.)
    forward_vel: float = 0.
    yaw: int = 0
    water_level: int | None = None

    def floor(self, pos):
        x, y, z = map(signed16, pos)
        if not in_bounds(x, z):
            return "out_of_bounds", None, None
        cell = cell_at(x, z)
        if cell not in self.static_floors:
            return "unscanned", None, None
        static, height = first_floor(self.static_floors[cell], x, y, z)
        if static and static.surface_type == INTANGIBLE:
            underneath, lower = first_floor(self.static_floors[cell], x, int(height - 200), z)
            static, height = underneath, lower if underneath else height
        dynamic, dynamic_height = first_floor(self.dynamic_floors[cell], x, y, z)
        surface, height = (dynamic, dynamic_height) if dynamic_height > height else (static, height)
        if surface is None:
            return "null_floor", None, None
        return HAZARDS.get(surface.surface_type, "floor"), surface, height


def first_floor(triangles, x, y, z):
    for tri in triangles:
        height = tri.floor_height(x, y, z)
        if height is not None:
            return tri, height
    return None, -11000.0


def read_scene(emu, radius):
    emu.st.refresh_base()
    emu.mlen = emu.game.memory.data_len(emu.game.store)
    st, pool = emu.st, emu.A["gObjectPool"]
    area = jc.read_u32(emu.b, emu.A["gCurrentArea"])
    centers = {"mario": st.pos} if area and all(map(math.isfinite, st.pos)) else {}
    if centers:
        for slot in range(jc.OBJECT_COUNT):
            p = pool + slot * jc.OBJECT_SIZE
            if jc.read_u16(emu.b, p + jc.OBJ_activeFlags) and (
                    jc.read_u32(emu.b, p + jc.OBJ_oInteractType) & jc.INTERACT_STAR_OR_KEY):
                pos = tuple(jc.read_f32(emu.b, p + jc.OBJ_oPosX + k * 4) for k in range(3))
                if math.dist(pos, st.pos) <= radius:
                    centers[f"star:{slot}"] = pos
    # Center coordinates can belong to a parallel universe. Collision wraps each axis.
    centers = {key: tuple(v - (int(v) - signed16(v)) for v in pos)
               for key, pos in centers.items() if all(map(math.isfinite, pos))}
    cells = set()
    for pos in centers.values():
        cells.update(cells_in_box((pos, pos), radius + SEAM_LIMIT))
    if centers and getattr(st, "fvel", 0.) < -16:
        cells = {(x, z) for x in range(16) for z in range(16)}
    static, static_floors = read_partition(emu, False, sorted(cells))
    # Index every loaded dynamic triangle so a moving surface retains its owner-local index
    # even when it leaves some of the cells being probed.
    active_cells = ((x, z) for z in range(16) for x in range(16)) if centers else ()
    active, dynamic_floors = read_partition(emu, True, active_cells)
    order = dynamic_pool_order(emu) if active else {}
    owners, dynamic, indices = {}, {}, defaultdict(int)
    names = behavior_names(emu.rom)
    for tri in sorted(active.values(), key=lambda tri: order.get(tri.address, math.inf)):
        if tri.address not in order:
            raise CliError(f"dynamic surface {tri.address:#x} is outside the live surface pool")
        if tri.owner not in owners:
            slot = jc.object_slot(pool, tri.owner)
            if slot is None:
                continue
            p = tri.owner
            behavior = jc.read_u32(emu.b, p + jc.OBJ_behavior)
            name = names.get(behavior & 0xFFFFFF, "")
            seesaw_vel = jc.read_f32(emu.b, p + jc.OBJ_oSeesawPlatformPitchVel) if name == "bhvSeesawPlatform" else None
            pendulum = None
            if name == "bhvTTCPendulum":
                pendulum = (*[jc.read_f32(emu.b, p + k) for k in (0xF4, 0xF8, 0xFC, 0x100)],
                            jc.read_i32(emu.b, p + 0x104), st.ttc_speed)
            load = None
            if seesaw_vel is not None and "gMarioStates" in emu.A:
                mario = jc.read_u32(emu.b, emu.A["gMarioStates"] + jc.MARIO_marioObj)
                # Object.platform is a pointer to the platform Mario is riding.
                if mario and jc.read_u32(emu.b, mario + 0x214) == p:
                    yaw = jc.read_i32(emu.b, p + jc.OBJ_oMoveAngleYaw)
                    diff = jc.read_i32(emu.b, p + 0x160) - yaw
                    load = jc.read_f32(emu.b, p + 0x15C) * math.cos(diff * math.tau / 65536)
            owners[p] = Owner(slot, behavior, name,
                              jc.read_u32(emu.b, p + jc.OBJ_collisionData),
                              jc.read_i32(emu.b, p + jc.OBJ_oAction), jc.read_i32(emu.b, p + jc.OBJ_oTimer),
                              jc.read_i32(emu.b, p + jc.OBJ_oFaceAnglePitch),
                              jc.read_i32(emu.b, p + jc.OBJ_oAngleVelPitch), seesaw_vel,
                              tuple(jc.read_f32(emu.b, p + k) for k in (0xA0, 0xA4, 0xA8)),
                              tuple(jc.read_f32(emu.b, p + k) for k in (0xAC, 0xB0, 0xB4)),
                              *(jc.read_i32(emu.b, p+k) for k in (0xD4, 0xD8, 0x118, 0x11C)),
                              pendulum, load)
        owner = owners[tri.owner]
        identity = (owner.slot, owner.behavior, owner.model)
        index = indices[identity]
        indices[identity] += 1
        dynamic[(*identity, index)] = tri
    terrain = jc.read_u16(emu.b, area + 2) if 0 < area <= emu.mlen - 4 else 0
    warp_op = jc.read_i16(emu.b, emu.A["sDelayedWarpOp"])
    water_level = jc.read_i16(emu.b, emu.A["gMarioStates"] + 0x76) if "gMarioStates" in emu.A else None
    return Scene(emu.frame, (st.level, st.area), terrain, centers, static, dynamic,
                 static_floors, {cell: dynamic_floors[cell] for cell in cells}, owners, warp_op,
                 st.pos if centers else None, getattr(st, "vel", (0., 0., 0.)),
                 getattr(st, "fvel", 0.), getattr(st, "yaw", 0), water_level)


def steep_limit(surface_type, terrain):
    if surface_type in (0x14, 0x2A, 0x35, 0x79):
        value = 0.9396926
    elif surface_type in (0x13, 0x2E, 0x36, 0x73, 0x74, 0x75, 0x78) or (
            terrain & 7 == 6 and surface_type not in (0x15, 0x37, 0x7A)):
        value = 0.9659258
    else:
        value = 0.8660254
    return ctypes.c_float(value).value


def describe(tri, scene):
    owner = scene.owners.get(tri.owner) if tri.dynamic else None
    return {"surface": f"{tri.address:#x}", "partition": "dynamic" if tri.dynamic else "static",
            "kind": tri.kind, "type": f"{tri.surface_type:#06x}", "vertices": tri.vertices,
            "normal": tri.normal, "object": owner.report() if owner else None}


def nearby(box, centers, radius, margin=0):
    return any(math.sqrt(box_distance_sq(box, (p, p))) <= radius + margin for p in centers.values())


def motion_sources(scene, previous):
    # A model that changes triangle count (or an owner that changes identity) starts a new phase.
    counts = defaultdict(int)
    if previous:
        for key in previous.dynamic:
            counts[key[:-1]] -= 1
        for key in scene.dynamic:
            counts[key[:-1]] += 1
    return {key: previous.dynamic.get(key) if previous and counts[key[:-1]] == 0 else None
            for key in scene.dynamic}


def surface_changes(scene, previous, radius):
    if previous is None:
        return
    for change, source, target in (("loaded", scene, previous), ("unloaded", previous, scene)):
        lost = set(source.owners) - set(target.owners)
        nearby_by_owner = defaultdict(list)
        for tri in source.dynamic.values():
            if tri.owner in lost and nearby(bounds(tri.vertices), scene.centers, radius):
                nearby_by_owner[tri.owner].append(tri)
        for pointer, triangles in nearby_by_owner.items():
            owner = source.owners[pointer]
            yield (change, owner.slot), {"kind": change, "score": 50, "object": owner.report(),
                                         "nearby_triangles": len(triangles),
                                         "surface_frame": source.frame,
                                         "sample_triangle": describe(triangles[0], source)}


def slope_events(scene, previous, sources, radius):
    disappeared = ((key, tri) for key, tri in previous.dynamic.items() if key not in scene.dynamic) if previous else ()
    for key, sample in chain(scene.dynamic.items(), disappeared):
        tri = scene.dynamic.get(key)
        old = sources.get(key) if tri else sample
        if not nearby(bounds(sample.vertices), scene.centers, radius):
            continue
        ny = tri.normal[1] if tri else None
        steep = steep_limit(sample.surface_type, scene.terrain)
        previous_steep = steep_limit(old.surface_type, previous.terrain) if old else steep
        for name, threshold, eligible, was_eligible in (
            ("steep_blj", steep, ny is not None and ny <= steep, old and old.normal[1] <= previous_steep),
            ("butt_bounce", BUTT_BOUNCE_NY, ny is not None and ny >= BUTT_BOUNCE_NY,
             old and old.normal[1] >= BUTT_BOUNCE_NY),
        ):
            was = bool(old and old.kind == "floor" and was_eligible)
            now = bool(tri and tri.kind == "floor" and eligible)
            if now == was:
                continue
            yield (name, key), {"kind": name, "change": "entered" if now else "left", "threshold_ny": threshold,
                                "previous_ny": old.normal[1] if old else None, "ny": ny,
                                "score": 60 if old and tri else 30,
                                "triangle": describe(tri, scene) if tri else describe(old, previous)}


def seam_events(scene, sources, radius):
    spatial = defaultdict(list)
    records = {}
    for key, tri, prev in chain(
            ((("static", addr), tri, tri) for addr, tri in scene.static.items()),
            ((key, tri, sources[key]) for key, tri in scene.dynamic.items())):
        before = prev.vertices if prev else tri.vertices
        box = bounds(tri.vertices + before)
        if not nearby(box, scene.centers, radius, SEAM_LIMIT):
            continue
        records[key] = tri, before, box, prev
        for cell in cells_in_box(box):
            spatial[cell].append(key)

    visited = set()
    for key, (tri, before, box, prev) in records.items():
        if not tri.dynamic:
            continue
        others = {other for cell in cells_in_box(box, SEAM_LIMIT) for other in spatial[cell]}
        for other in sorted(others, key=lambda k: (isinstance(k[0], str), k)):
            second, prior_second, box_second, prev_second = records[other]
            if second.dynamic and tri.owner == second.owner:
                continue
            if prev and prev_second and before == tri.vertices and prior_second == second.vertices:
                continue
            pair = frozenset((key, other))
            if pair in visited or box_distance_sq(box, box_second) >= SEAM_LIMIT ** 2:
                continue
            visited.add(pair)
            # On activation, both endpoints have only the current phase in common.
            if prev is None or prev_second is None:
                distance, fraction = triangle_distance(tri.vertices, second.vertices), 1.0
            else:
                distance, fraction = swept_distance(tri.vertices, second.vertices, before, prior_second)
            # A t=0 sample belongs to the prior frame if it was already in range.
            if distance >= SEAM_LIMIT or fraction == 0:
                continue
            normals = dot(tri.normal, second.normal)
            if distance <= 0.001:
                kind = "clip"
            elif normals < -0.5:
                kind = "pinch"
            elif abs(normals) < 0.95:
                kind = "corner_snap"
            else:
                kind = "close_seam"
            moving, target = tri, second
            if second.dynamic and prev and before == tri.vertices and (
                    prev_second is None or prior_second != second.vertices):
                moving, target = second, tri
            yield ("seam", pair), {"kind": kind, "pair": "dynamic-dynamic" if second.dynamic else "dynamic-static",
                                   "distance": round(distance, 5), "fraction_from_previous_frame": fraction,
                                   "score": round(100 - distance, 5), "moving": describe(moving, scene),
                                   "other": describe(target, scene)}


def probe_points(center, radius):
    cx, cy, cz = center
    yield center
    # Fine probes near the anchor and a world-aligned grid for the rest of the pocket.
    for d in (32, 64):
        if d <= radius:
            for dx, dz in ((d, 0), (-d, 0), (0, d), (0, -d)):
                yield cx + dx, cy, cz + dz
    for x in range(math.ceil(max(-32768, cx - radius) / PROBE_SPACING) * PROBE_SPACING,
                   math.floor(min(32767, cx + radius)) + 1, PROBE_SPACING):
        for z in range(math.ceil(max(-32768, cz - radius) / PROBE_SPACING) * PROBE_SPACING,
                       math.floor(min(32767, cz + radius)) + 1, PROBE_SPACING):
            if math.hypot(x - cx, z - cz) <= radius and (x, z) != (cx, cz):
                yield x, cy, z


def edge_probes(triangles, center, radius):
    cx, cy, cz = center
    checked = set()
    for tri in triangles:
        if tri.kind != "floor" or math.sqrt(box_distance_sq(bounds(tri.vertices), (center, center))) > radius:
            continue
        for a, b in edges(tri.vertices):
            edge = frozenset((a, b))
            if edge in checked:
                continue
            checked.add(edge)
            dx, _, dz = sub(b, a)
            length = math.hypot(dx, dz)
            if not length:
                continue
            x, _, z = lerp(a, b, 0.5)
            for offset in (-8, 0, 8):
                px, pz = x - dz * offset / length, z + dx * offset / length
                if math.hypot(px - cx, pz - cz) <= radius:
                    yield px, cy, pz


def pocket_events(scene, previous, radius):
    for anchor, center in scene.centers.items():
        best = {}
        previous_triangles = previous.dynamic.values() if previous else ()
        floor_edges = edge_probes(chain(scene.dynamic.values(), previous_triangles), center, radius)
        sampled = set()
        for pos in chain(probe_points(center, radius), floor_edges):
            point = tuple(map(signed16, pos))
            if point in sampled:
                continue
            sampled.add(point)
            kind, surface, height = scene.floor(pos)
            if kind in ("floor", "unscanned"):
                continue
            old_surface = previous.floor(pos)[1] if previous else None
            lost_dynamic = old_surface is not None and old_surface.dynamic and (
                surface is None or not surface.dynamic or old_surface.owner != surface.owner)
            distance = math.dist(pos, center)
            score = 90 - 40 * distance / radius + 30 * lost_dynamic + 10 * (scene.warp_op == 0x12)
            old_report = describe(old_surface, previous) if lost_dynamic else None
            key = (kind, anchor, cell_at(signed16(pos[0]), signed16(pos[2])),
                   old_surface.owner if lost_dynamic else None)
            row = {"kind": kind, "anchor": anchor, "probe": pos, "floor_height": height,
                   "anchor_distance": round(distance, 3), "score": round(score, 5),
                   "floor": describe(surface, scene) if surface else None, "lost_dynamic_floor": old_report,
                   "delayed_warp_op": f"{scene.warp_op:#04x}"}
            if key not in best or score > best[key]["score"]:
                best[key] = row
        yield from best.items()


def clip_height(poly, y, above):
    clipped = []
    for i, b in enumerate(poly):
        a = poly[i - 1]
        keep_a, keep_b = (a[1] >= y, b[1] >= y) if above else (a[1] <= y, b[1] <= y)
        if keep_a != keep_b:
            clipped.append(lerp(a, b, (y - a[1]) / (b[1] - a[1])))
        if keep_b:
            clipped.append(b)
    return clipped


def cylinder_wall(a, b, vertices):
    """Horizontal r=50, h=160 cylinder swept between two feet at the same height."""
    poly = clip_height(clip_height(vertices, a[1], True), a[1] + 160, False)
    if not poly:
        return False
    flat = lambda p: (p[0], 0, p[2])
    poly = [flat(p) for p in poly]
    for i, v in enumerate(poly):
        if segment_pair_sq(flat(a), flat(b), poly[i - 1], v) <= 50 ** 2:
            return True
    # A near-horizontal wall can cover the whole disk in projection.
    for p in (flat(a), flat(b)):
        sides = [cross(sub(v, poly[i - 1]), sub(p, v))[1] for i, v in enumerate(poly)]
        if min(sides) > 0 or max(sides) < 0:
            return True
    return False


def quarter_sweep(scene, start, yaw, fv):
    """Probe a horizontal release. Collision samples repeat in X/Z every 65536u."""
    theta = yaw * math.tau / 65536
    dx, dz = fv * math.sin(theta) / 4, fv * math.cos(theta) / 4
    walls = [tri for tri in chain(scene.static.values(), scene.dynamic.values())
             if tri.kind == "wall" and tri.surface_type != CAMERA_BOUNDARY]
    rows = []
    for q in range(1, 5):
        a = (start[0] + (q - 1) * dx, start[1], start[2] + (q - 1) * dz)
        b = (a[0] + dx, a[1], a[2] + dz)
        end = tuple(map(signed16, b))
        contacts = [w.address for w in walls if cylinder_wall(end, end, w.vertices)]
        crossed = set()
        # Split at PU boundaries so wrapping cannot invent a sweep through the
        # main universe. Each interval lies wholly in one translated partition.
        cuts = {0., 1.}
        complete = True
        for coord, delta in ((a[0], dx), (a[2], dz)):
            if delta:
                low, high = sorted((coord, coord + delta))
                first = math.ceil((low - 32768) / 65536)
                last = math.ceil((high - 32768) / 65536)
                # Endpoint probes remain exact at hyperspeeds. Bound the
                # optional continuous visualization on multi-million-PU rays.
                if last - first > 128:
                    complete = False
                    break
                for k in range(first, last):
                    cuts.add((32768 + k * 65536 - coord) / delta)
        cuts = sorted(cuts) if complete else []
        for t0, t1 in zip(cuts, cuts[1:]):
            mid = lerp(a, b, (t0 + t1) / 2)
            offset = (65536 * math.floor((mid[0] + 32768) / 65536),
                      int(a[1]) - signed16(a[1]), 65536 * math.floor((mid[2] + 32768) / 65536))
            lo, hi = sub(lerp(a, b, t0), offset), sub(lerp(a, b, t1), offset)
            crossed.update(w.address for w in walls if cylinder_wall(lo, hi, w.vertices))
        kind, surface, height = scene.floor(b)
        rows.append({"q": q, "end": b, "pu": ((int(b[0])-end[0])//65536, (int(b[2])-end[2])//65536),
                     "floor": kind, "floor_height": height, "contact_walls": contacts,
                     "crossed_walls": sorted(crossed) if complete else None,
                     "step_reachable": bool(surface and end[1] - 100 <= height <= end[1] + 78)})
    return rows


def rotate(p, angles):
    """SM64 Z-X-Y object orientation, in 65536 units per revolution."""
    x, y, z = p
    pitch, yaw, roll = (a * math.tau / 65536 for a in angles)
    sr, cr = math.sin(roll), math.cos(roll)
    x, y = cr*x - sr*y, sr*x + cr*y
    sp, cp = math.sin(pitch), math.cos(pitch)
    y, z = cp*y - sp*z, sp*y + cp*z
    sy, cy = math.sin(yaw), math.cos(yaw)
    return (cy*x + sy*z, y, cy*z - sy*x)


def platform_angles(owner, frames, rates):
    angles = (owner.pitch, owner.yaw, owner.roll)
    result = [a + r * frames for a, r in zip(angles, rates)]
    if owner.seesaw_pitch_velocity is None and owner.pendulum is None:
        return result
    # Interpolate fractional display frames between integer behavior updates.
    pitch, velocity = owner.pitch, owner.seesaw_pitch_velocity
    pendulum = owner.pendulum
    before = (pitch, owner.roll)
    after = before
    for _ in range(math.ceil(frames)):
        before = after
        if velocity is not None:
            pitch += int(velocity)
            if owner.seesaw_load is None:
                start = pitch
                pitch += int(velocity)
                if pitch == 0 or (ctypes.c_int32(pitch * start).value < 0 and abs(velocity) < 6):
                    pitch, velocity = 0, 0.
                else:
                    accel = -3 if pitch >= 0 else 3
                    velocity += accel * (3 if velocity * accel < 0 else 1)
            else:
                accel = owner.seesaw_load * (0.04 if owner.seesaw_load * velocity < 0 else 0.02)
                velocity = min(50., max(-50., velocity + accel))
        roll = before[1]
        if pendulum is not None:
            direction, angle, speed, accel, delay, setting = pendulum
            if setting != 3:
                if delay:
                    delay -= 1
                else:
                    if angle * direction > 0:
                        direction = -direction
                    speed += accel * direction
                    if speed == 0 and setting == 2:
                        return None
                    angle += speed
            roll = int(angle)
            pendulum = direction, angle, speed, accel, delay, setting
        after = pitch, roll
    fraction = frames - math.floor(frames) or 1.
    if velocity is not None:
        result[0] = before[0] + fraction * (after[0] - before[0])
    if pendulum is not None:
        result[2] = before[1] + fraction * (after[1] - before[1])
    return result


def project_platform(tri, owner, frames, old_owner=None):
    angles = (owner.pitch, owner.yaw, owner.roll)
    rates = (int(owner.seesaw_pitch_velocity) if owner.seesaw_pitch_velocity is not None else owner.pitch_velocity,
             owner.yaw_velocity, owner.roll_velocity)
    velocity = owner.velocity
    if old_owner and (owner.slot, owner.behavior, owner.model) == (old_owner.slot, old_owner.behavior, old_owner.model):
        # Pendulums/carpets can set position/angles directly, leaving oVel at zero.
        velocity = sub(owner.origin, old_owner.origin)
        old_angles = (old_owner.pitch, old_owner.yaw, old_owner.roll)
        rates = tuple(r or signed16(a - b) for r, a, b in zip(rates, angles, old_angles))
    future = platform_angles(owner, frames, rates)
    if future is None:
        return {"ahead": frames, "vertices": None, "reason": "random_pendulum_reversal"}
    # Transpose the current orthonormal basis to recover object-local vertices.
    basis = [rotate(p, angles) for p in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
    vertices = []
    for v in tri.vertices:
        local = tuple(dot(sub(v, owner.origin), axis) for axis in basis)
        rotated = rotate(local, future)
        vertices.append(tuple(p + d * frames + rv for p, d, rv in zip(owner.origin, velocity, rotated)))
    return {"ahead": frames, "face_angle_pitch": future[0], "vertices": vertices}


def floor_class(surface_type, terrain):
    """Exact mirror of mario_get_floor_class() in sm64-port/src/game/mario.c."""
    if surface_type in (0x15, 0x37, 0x7A):
        return "not_slippery"
    if surface_type in (0x14, 0x2A, 0x35, 0x79):
        return "slippery"
    if surface_type in (0x13, 0x2E, 0x36, 0x73, 0x74, 0x75, 0x78) or (terrain & 7) == 6:
        return "very_slippery"
    return "default"


_SLOPE_THRESHOLDS = {
    "very_slippery": ctypes.c_float(0.9961947).value,  # ~cos(5 deg)
    "slippery": ctypes.c_float(0.9848077).value,       # ~cos(10 deg)
    "default": ctypes.c_float(0.9659258).value,        # ~cos(15 deg)
    "not_slippery": ctypes.c_float(0.9396926).value,   # ~cos(20 deg)
}
_SLIPPERY_THRESHOLDS = {
    "very_slippery": ctypes.c_float(0.9848077).value,  # ~cos(10 deg)
    "slippery": ctypes.c_float(0.9396926).value,       # ~cos(20 deg)
    "default": ctypes.c_float(0.7880108).value,        # ~cos(38 deg)
    "not_slippery": 0.0,
}
_SLOPE_ACCEL_COEF = {
    "very_slippery": 5.3,
    "slippery": 2.7,
    "default": 1.7,
    "not_slippery": 0.0,
}
_BRAKE_DECEL = {  # apply_slope_decel(m, 2.0f) in mario_actions_moving.c
    "very_slippery": 0.4,
    "slippery": 1.4,
    "default": 4.0,
    "not_slippery": 6.0,
}
_TERRAIN_SLIDE_NY = ctypes.c_float(0.9998477).value  # ~cos(1 deg)
_CRAWL_WALK_ACCEL = 1.1  # update_walking_speed() backward accel (+1.1f, no negative clamp)


def classify_braking_hsg_slope(tri, terrain, water_level=None):
    """3-way act_braking HSG + ACT_CRAWLING hyperspeed slope classifier.

    Uses exact SM64 engine constants from mario.c / mario_actions_moving.c to
    classify floor triangles where slope gravity overpowers braking friction
    (act_braking) or walking backward accel (+1.1f in act_crawling):

      (a) 'c_up'             -- INPUT_FIRST_PERSON skips check_common_action_exits()/should_begin_sliding()
      (b) 'shallow_water'    -- water_level - 140 <= y <= water_level - 40 skips INPUT_ABOVE_SLIDE
      (c) 'sub_slip_neutral' -- mario_floor_is_slope() is true while mario_floor_is_slippery() is false
                                (neutral stick builds HSG with NO C-Up and NO water, e.g. 5-10 deg ice!)

    Also flags Hyperspeed Crawling (ACT_CRAWLING) slopes where should_begin_sliding()
    is bypassed (sub_slip_neutral or shallow_water; C-Up exits crawling) and
    crawl_slope_accel > 1.1f (no negative speed clamp in update_walking_speed).
    """
    if tri.kind != "floor":
        return {
            "can_hsg_brake": False,
            "bypasses": [],
            "can_hsg_crawl": False,
            "crawl_bypasses": [],
            "crawl_needs_shallow_water": False,
            "floor_class": None,
            "slope_accel": 0.0,
            "braking_friction": 0.0,
            "net_braking_accel": 0.0,
            "is_slope": False,
            "is_slippery": False,
        }
    nx, ny, nz = tri.normal
    steepness = math.hypot(nx, nz)
    fclass = floor_class(tri.surface_type, terrain)
    slide_terrain = (terrain & 7) == 6
    is_slope = (slide_terrain and ny < _TERRAIN_SLIDE_NY) or (ny <= _SLOPE_THRESHOLDS[fclass])
    is_slippery = (slide_terrain and ny < _TERRAIN_SLIDE_NY) or (ny <= _SLIPPERY_THRESHOLDS[fclass])

    slope_accel = _SLOPE_ACCEL_COEF[fclass] * steepness if is_slope else 0.0
    braking_friction = _BRAKE_DECEL[fclass]
    net_braking = slope_accel - braking_friction
    can_hsg_brake = is_slope and slope_accel > braking_friction

    ys = [v[1] for v in tri.vertices]
    min_y, max_y = min(ys), max(ys)
    # Shallow-water bypass band: pos[1] <= waterLevel - 40 (no INPUT_ABOVE_SLIDE)
    # while pos[1] >= waterLevel - 140 (stays grounded, does not plunge into swimming).
    shallow_water_level_range = (min_y + 40.0, max_y + 140.0)
    in_shallow_water = (
        water_level is not None
        and max_y >= water_level - 140.0
        and min_y <= water_level - 40.0
    )
    fully_submerged = water_level is not None and max_y < water_level - 140.0

    bypasses = []
    if can_hsg_brake and not fully_submerged:
        if not is_slippery:
            bypasses.append("sub_slip_neutral")
        else:
            if in_shallow_water:
                bypasses.append("shallow_water")
            if water_level is None or max_y > water_level - 140.0:
                bypasses.append("c_up")

    # ACT_CRAWLING: mario.c:427 downgrades default floors with ny > 0.5 to NOT_SLIPPERY.
    crawl_class = "not_slippery" if (fclass == "default" and ny > 0.5) else fclass
    crawl_is_slope = (slide_terrain and ny < _TERRAIN_SLIDE_NY) or (ny <= _SLOPE_THRESHOLDS[crawl_class])
    crawl_is_slippery = (slide_terrain and ny < _TERRAIN_SLIDE_NY) or (ny <= _SLIPPERY_THRESHOLDS[crawl_class])
    crawl_accel = _SLOPE_ACCEL_COEF[crawl_class] * steepness if crawl_is_slope else 0.0
    crawl_overpowers = crawl_is_slope and crawl_accel > _CRAWL_WALK_ACCEL
    crawl_bypasses = []
    if crawl_overpowers and not fully_submerged:
        if not crawl_is_slippery:
            crawl_bypasses.append("sub_slip_neutral")
        elif in_shallow_water:
            crawl_bypasses.append("shallow_water")
    can_hsg_crawl = bool(crawl_bypasses)
    crawl_needs_shallow_water = bool(crawl_overpowers and crawl_is_slippery)

    return {
        "can_hsg_brake": can_hsg_brake,
        "bypasses": bypasses,
        "can_hsg_crawl": can_hsg_crawl,
        "crawl_bypasses": crawl_bypasses,
        "crawl_needs_shallow_water": crawl_needs_shallow_water,
        "floor_class": fclass,
        "slope_accel": round(slope_accel, 5),
        "braking_friction": braking_friction,
        "net_braking_accel": round(net_braking, 5),
        "crawl_slope_accel": round(crawl_accel, 5),
        "net_crawl_accel": round(crawl_accel - _CRAWL_WALK_ACCEL, 5),
        "is_slope": is_slope,
        "is_slippery": is_slippery,
        "shallow_water_level_range": shallow_water_level_range,
    }


def adjust_n64_stick(raw_x, raw_y):
    """Exact mirror of adjust_analog_stick() in sm64-port/src/game/game_init.c."""
    sx = float(raw_x + 6) if raw_x <= -8 else (float(raw_x - 6) if raw_x >= 8 else 0.0)
    sy = float(raw_y + 6) if raw_y <= -8 else (float(raw_y - 6) if raw_y >= 8 else 0.0)
    mag = math.hypot(sx, sy)
    if mag > 64.0:
        sx *= 64.0 / mag
        sy *= 64.0 / mag
        mag = 64.0
    return sx, sy, mag


def n64_stick_intended_yaw(raw_x, raw_y, cam_yaw):
    """Return (intended_yaw_s16, intended_mag) for integer N64 stick (raw_x, raw_y), or None in deadzone."""
    sx, sy, mag = adjust_n64_stick(raw_x, raw_y)
    if mag <= 0.0:
        return None
    intended_mag = (mag / 64.0) ** 2 * 32.0
    rel = signed16(round(math.atan2(sx, -sy) * 65536.0 / math.tau))
    return signed16(cam_yaw + rel), intended_mag


def solve_discrete_stick_angle(desired_yaw, cam_yaw, *, min_mag=32.0, max_err=16, mario_yaw=None):
    """Compute exact feasible N64 integer (stick_x, stick_y) for desired_yaw at cam_yaw.

    When desired_yaw falls inside a discrete N64 stick deadzone/sub-angle gap
    (|err| > max_err), also evaluates 1-frame C-Left (0x0002), C-Right (0x0001),
    and R (0x0010) camera-shift pre-steps that move the lattice onto desired_yaw.
    """
    desired_yaw = signed16(desired_yaw)
    cam_yaw = signed16(cam_yaw)

    def best_for_cam(cy):
        rel = signed16(desired_yaw - cy) * math.tau / 65536.0
        sin_r, cos_r = math.sin(rel), math.cos(rel)
        best = (0, -127, 32767, math.inf, 0.0, cy)
        seen = set()

        def consider(rx, ry):
            nonlocal best
            if (rx, ry) in seen:
                return
            seen.add((rx, ry))
            res = n64_stick_intended_yaw(rx, ry, cy)
            if res is None:
                return
            iyaw, imag = res
            if imag + 1e-4 < min_mag:
                return
            err = signed16(iyaw - desired_yaw)
            aerr = abs(err)
            mpen = abs(32.0 - imag)
            if aerr < abs(best[2]) or (aerr == abs(best[2]) and mpen < best[3]):
                best = (rx, ry, err, mpen, imag, iyaw)

        for rx in (0, 127, -128):
            for ry in (0, 127, -128):
                consider(rx, ry)
        for r in range(8, 128):
            x0 = round(r * sin_r)
            y0 = round(-r * cos_r)
            for dx in (-2, -1, 0, 1, 2):
                rx = max(-128, min(127, x0 + dx))
                for dy in (-2, -1, 0, 1, 2):
                    ry = max(-128, min(127, y0 + dy))
                    consider(rx, ry)
        return {
            "stick": (best[0], best[1]),
            "cam_yaw": cy,
            "achieved_yaw": best[5],
            "yaw_error": best[2],
            "intended_mag": round(best[4], 4),
        }

    direct = best_for_cam(cam_yaw)
    in_gap = abs(direct["yaw_error"]) > max_err
    pre_camera_shifts = []
    if in_gap:
        r_target = signed16((0 if mario_yaw is None else mario_yaw) + 0x8000)
        r_delta = max(-0x0800, min(0x0800, signed16(r_target - cam_yaw))) or 0x0400
        for label, button, dcam in (
            ("C-Left", 0x0002, -0x1000),
            ("C-Right", 0x0001, 0x1000),
            ("R", 0x0010, r_delta),
        ):
            shifted = best_for_cam(signed16(cam_yaw + dcam))
            if abs(shifted["yaw_error"]) < abs(direct["yaw_error"]):
                pre_camera_shifts.append({
                    "pre_button_name": label,
                    "pre_button": button,
                    "delta_cam_yaw": dcam,
                    **shifted,
                })
        pre_camera_shifts.sort(key=lambda row: abs(row["yaw_error"]))

    return {
        "desired_yaw": desired_yaw,
        "in_gap": in_gap,
        "direct": direct,
        "pre_camera_shifts": pre_camera_shifts,
    }


def pause_buffer_schedule(action_pad, *, pause_frames=1):
    """Build a legal START (0x1000) pause-buffer schedule for frame-1 unpause timing.

    action_pad: (buttons, stick_x, stick_y) tuple delivered on live frame 1 after unpause.
    Returns a list of dicts with frame offset, role, and (buttons, stick_x, stick_y).
    """
    btn, sx, sy = action_pad
    hold = max(1, int(pause_frames))
    schedule = [{"offset": 0, "role": "pause_enter", "pad": (0x1000, 0, 0)}]
    for i in range(1, hold + 1):
        schedule.append({"offset": i, "role": "pause_hold", "pad": (0, 0, 0)})
    schedule.append({"offset": hold + 1, "role": "pause_exit", "pad": (0x1000, sx, sy)})
    schedule.append({"offset": hold + 2, "role": "unpause_frame1", "pad": (btn, sx, sy)})
    return schedule


def slope_motion(tri, velocity, terrain):
    nx, ny, nz = tri.normal
    along = nx * velocity[0] + nz * velocity[2]
    if tri.kind != "floor":
        return "wall_or_ceiling"
    if tri.surface_type in (0x15, 0x37, 0x7A):
        limit = 0.
    elif tri.surface_type in (0x14, 0x2A, 0x35, 0x79):
        limit = 0.9396926
    elif tri.surface_type in (0x13, 0x2E, 0x36, 0x73, 0x74, 0x75, 0x78) or terrain & 7 == 6:
        limit = 0.9848077
    else:
        limit = 0.7880108
    if ny <= ctypes.c_float(limit).value or (terrain & 7 == 6 and ny < 0.9998477):
        return "sliding_downhill" if along >= 0 else "braking_uphill"
    return "braking_possible"


def solve_window(args, rom):
    """Use the live Venturi binder and score each raw gen-0 plan in a separate replay."""
    command = [ATLAS_AUDIT, "inverse", "--m64", args.m64, "--rom", ROM_FILE[rom],
               "--from", str(args.first), "--to", str(args.last), "--target", json.dumps(args.target),
               "--kind", args.kind]
    if args.next_target is not None:
        command.extend(["--next-target", json.dumps(args.next_target)])
    if args.target.get("kind") == "GuideTransition":
        if not args.guide_m64:
            raise CliError("GuideTransition requires --guide-m64")
        guide_rom, _, _ = load_power_on_movie(args.guide_m64, args.guide_rom)
        command.extend(["--guide-m64", args.guide_m64, "--guide-rom", ROM_FILE[guide_rom],
                        "--guide-frame", str(args.first if args.guide_frame is None else args.guide_frame)])
    result = subprocess.run(command, text=True, capture_output=True)
    if result.returncode:
        raise CliError(result.stderr.strip() or f"atlas_audit exited {result.returncode}")
    return json.loads(result.stdout)


def motion_events(scene, previous, radius):
    for key, tri in scene.dynamic.items():
        if tri.kind != "floor" or not nearby(bounds(tri.vertices), scene.centers, radius):
            continue
        owner = scene.owners[tri.owner]
        old = previous.owners.get(tri.owner) if previous and previous.frame+1 == scene.frame else None
        yield key, {"kind": "platform_projection", "score": 20, "object": owner.report(),
                    "slope_motion": slope_motion(tri, scene.velocity, scene.terrain),
                    "projection": [project_platform(tri, owner, t, old) for t in (0.25, 1, 4, 16)]}


def blj_events(scene):
    if scene.forward_vel >= -16 or scene.world_pos is None:
        return
    probes = quarter_sweep(scene, scene.world_pos, scene.yaw, scene.forward_vel)
    skipped = any(p["crossed_walls"] and set(p["crossed_walls"]) - set(p["contact_walls"])
                  for p in probes)
    yield "release", {"kind": "backward_release", "score": 50 if skipped else 25, "probes": probes,
                      "forward_vel": scene.forward_vel}


def hsg_slope_events(scene, radius):
    for key, tri in chain(
        ((("static", addr), tri) for addr, tri in scene.static.items()),
        scene.dynamic.items(),
    ):
        if tri.kind != "floor" or not nearby(bounds(tri.vertices), scene.centers, radius):
            continue
        info = classify_braking_hsg_slope(tri, scene.terrain, scene.water_level)
        if not (info["can_hsg_brake"] or info["can_hsg_crawl"] or info["crawl_needs_shallow_water"]):
            continue
        score = 35.0 + 10.0 * max(info["net_braking_accel"], info["net_crawl_accel"])
        if "sub_slip_neutral" in info["bypasses"]:
            score += 25.0
        if info["can_hsg_crawl"]:
            score += 15.0
        yield key, {"kind": "hsg_slope", "score": round(score, 5),
                    "classification": info, "triangle": describe(tri, scene)}


def analyze(scenes, first, radius):
    previous, episodes, rows = None, {}, []
    for scene in scenes:
        if previous is not None and (scene.zone != previous.zone or not previous.centers):
            previous = None
        if scene.frame >= first:
            sources = motion_sources(scene, previous)
            events = (
                ("platforms", motion_events(scene, previous, radius)),
                ("blj_probes", blj_events(scene)),
                ("seams", seam_events(scene, sources, radius)),
                ("slope_windows", slope_events(scene, previous, sources, radius)),
                ("hsg_slopes", hsg_slope_events(scene, radius)),
                ("pockets", pocket_events(scene, previous, radius)),
                ("surface_changes", surface_changes(scene, previous, radius)),
            )
            for category, found in events:
                for key, event in found:
                    episode_key = category, scene.zone, key, event["kind"]
                    row = episodes.get(episode_key)
                    if category == "slope_windows" or row is None or row["end_frame"] != scene.frame - 1:
                        row = {"category": category, "zone": scene.zone, "start_frame": scene.frame,
                               "end_frame": scene.frame, "frame": scene.frame, **event}
                        episodes[episode_key] = row
                        rows.append(row)
                    else:
                        row["end_frame"] = scene.frame
                        if event["score"] > row["score"]:
                            row.update(event, frame=scene.frame)
            episodes = {key: row for key, row in episodes.items() if row["end_frame"] == scene.frame}
        previous = scene
    rows.sort(key=lambda row: (-row["score"], row["frame"]))
    return {category: [row for row in rows if row["category"] == category]
            for category in ("seams", "slope_windows", "hsg_slopes", "pockets", "surface_changes", "platforms", "blj_probes")}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    solve = argv[:1] == ["solve"]
    if solve:
        argv.pop(0)
    parser = argparse.ArgumentParser(description=__doc__, epilog="solve MOVIE --target JSON --rom jp --from F --to F computes backward release and airborne candidates.")
    if solve:
        parser.add_argument("--target", required=True, type=json.loads, help="atlas TargetVolume JSON")
        parser.add_argument("--kind", default="Inverse::GoTo",
                            help="bound directive, such as Inverse::Arc or Inverse::Wallkick")
        parser.add_argument("--next-target", type=json.loads,
                            help="explicit target volume used to score post-contact momentum")
        parser.add_argument("--guide-m64", help="power-on movie supplying GuideTransition events")
        parser.add_argument("--guide-rom", choices=("jp", "us"))
        parser.add_argument("--guide-frame", type=int, help="guide frame corresponding to --from")
    parser.add_argument("m64")
    parser.add_argument("--rom", choices=("jp", "us"), required=True)
    parser.add_argument("--from", dest="first", type=int, required=True, help="first frame, inclusive")
    parser.add_argument("--to", dest="last", type=int, required=True, help="last frame, inclusive")
    parser.add_argument("--radius", type=float, default=1200)
    parser.add_argument("--out", type=Path, help="write JSON here instead of standard output")
    args = parser.parse_args(argv)
    try:
        rom, pads, problems = load_power_on_movie(args.m64, args.rom)
        if not 0 <= args.first <= args.last <= len(pads):
            raise CliError(f"window [{args.first}, {args.last}] is outside [0, {len(pads)}] or reversed")
        if not math.isfinite(args.radius) or args.radius <= 0:
            raise CliError("--radius must be finite and positive")
        movies = [args.m64]
        if solve and args.guide_m64:
            movies.append(args.guide_m64)
        if args.out and args.out.exists() and any(args.out.samefile(movie) for movie in movies):
            raise CliError("--out must differ from each input movie")
        if solve:
            if not isinstance(args.target, dict):
                raise CliError("--target must be a JSON object")
            if args.next_target is not None and not isinstance(args.next_target, dict):
                raise CliError("--next-target must be a JSON object")
            findings = {"target": args.target, "kind": args.kind, "solutions": solve_window(args, rom)}
            if args.next_target is not None:
                findings["next_target"] = args.next_target
        else:
            frames = replay_window(Emu(rom), pads, max(0, args.first - 1), args.last)
            findings = analyze((read_scene(emu, args.radius) for emu in frames), args.first, args.radius)
        report = {"file": args.m64, "rom": rom, "from": args.first, "to": args.last,
                  "radius": args.radius, "header_problems": problems, **findings}
        output = json.dumps(report, indent=2, allow_nan=False)
        if args.out:
            args.out.write_text(output + "\n")
        else:
            print(output)
    except (CliError, OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(2, f"ERROR: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
