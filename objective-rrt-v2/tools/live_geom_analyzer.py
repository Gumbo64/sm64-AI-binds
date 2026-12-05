#!/usr/bin/env python3
"""Rank collision opportunities observed in a power-on SM64 JP/US replay.

Distances use the live integer collision triangles. Between consecutive poses
the seam test interpolates matching vertices. Floor probes sample Mario's and
nearby stars' surroundings using the engine's cell and floor-list ordering.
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
import struct

from oss2_cli import CliError, Emu, jc, load_power_on_movie, replay_window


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
            owners[p] = Owner(slot, behavior, name,
                              jc.read_u32(emu.b, p + jc.OBJ_collisionData),
                              jc.read_i32(emu.b, p + jc.OBJ_oAction), jc.read_i32(emu.b, p + jc.OBJ_oTimer),
                              jc.read_i32(emu.b, p + jc.OBJ_oFaceAnglePitch),
                              jc.read_i32(emu.b, p + jc.OBJ_oAngleVelPitch), seesaw_vel)
        owner = owners[tri.owner]
        identity = (owner.slot, owner.behavior, owner.model)
        index = indices[identity]
        indices[identity] += 1
        dynamic[(*identity, index)] = tri
    terrain = jc.read_u16(emu.b, area + 2) if 0 < area <= emu.mlen - 4 else 0
    warp_op = jc.read_i16(emu.b, emu.A["sDelayedWarpOp"])
    return Scene(emu.frame, (st.level, st.area), terrain, centers, static, dynamic,
                 static_floors, {cell: dynamic_floors[cell] for cell in cells}, owners, warp_op)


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


def analyze(scenes, first, radius):
    previous, episodes, rows = None, {}, []
    for scene in scenes:
        if previous is not None and (scene.zone != previous.zone or not previous.centers):
            previous = None
        if scene.frame >= first:
            sources = motion_sources(scene, previous)
            events = (
                ("seams", seam_events(scene, sources, radius)),
                ("slope_windows", slope_events(scene, previous, sources, radius)),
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
            for category in ("seams", "slope_windows", "pockets", "surface_changes")}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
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
        if args.out and args.out.exists() and args.out.samefile(args.m64):
            raise CliError("--out must differ from the input movie")
        frames = replay_window(Emu(rom), pads, max(0, args.first - 1), args.last)
        findings = analyze((read_scene(emu, args.radius) for emu in frames), args.first, args.radius)
        report = {"file": args.m64, "rom": rom, "from": args.first, "to": args.last,
                  "radius": args.radius, "header_problems": problems, **findings}
        output = json.dumps(report, indent=2, allow_nan=False)
        if args.out:
            args.out.write_text(output + "\n")
        else:
            print(output)
    except (CliError, OSError, ValueError) as error:
        parser.exit(2, f"ERROR: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
