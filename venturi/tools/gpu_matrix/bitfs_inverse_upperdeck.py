"""Inverse BitFS support and speed constraints. No pad generation or movie export."""

import argparse
import json
import struct
import sys
from pathlib import Path

if __package__:
    from .bitfs_inverse_squish import LEVEL, ROOT, RUN, contains, mesh
else:
    from bitfs_inverse_squish import LEVEL, ROOT, RUN, contains, mesh


def snapshots(out):
    """Collect loaded world-space dynamic meshes without touching the game state."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jp_port"))
    import jp_core as j

    gen = j.SM64GameGenerator(
        (ROOT / "sm64-binds-jp/WASM/sm64_headless.jp.wasm").read_bytes()
    )
    result = {}
    for name, frames in [
        ("v5_track_full_hp_f3682_jp.m64", [3100, 3250, 3518, 3544, 3682]),
        ("v6_bully_recovery_f3857_jp.m64", [3812]),
        ("v7_seesaw_crest_f3751_jp.m64", [3751]),
        ("v5_pole_top_f3703_jp.m64", [3703]),
    ]:
        game = gen.create_game()
        s = j.FastState(game, j.JP)
        for f, pad in enumerate(j.load_m64(RUN / name)[1], 1):
            game.step_game(pad)
            if f not in frames:
                continue
            if (s.level, s.area) != (19, 1):
                raise ValueError("Expected BitFS")
            unique = {}
            for head in range(16 * 16 * 3):
                node = j.read_u32(s.base, j.JP["gDynamicSurfacePartition"] + 8 * head)
                while node:
                    ptr = j.read_u32(s.base, node + 4)
                    node = j.read_u32(s.base, node)
                    if ptr not in unique:
                        owner = j.read_u32(s.base, ptr + 44)
                        slot = (owner - j.JP["gObjectPool"]) // j.OBJECT_SIZE
                        v = [j.read_i16(s.base, ptr + i) for i in range(10, 28, 2)]
                        unique[ptr] = [slot, [v[:3], v[3:6], v[6:]]]
            result[str(f)] = list(unique.values())
    out.write_text(json.dumps(result))


def diagnostic():
    """Replay the low platforms for two cycles, then test a synthetic deck initial state."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jp_port"))
    import jp_core as j

    gen = j.SM64GameGenerator(
        (ROOT / "sm64-binds-jp/WASM/sm64_headless.jp.wasm").read_bytes()
    )
    game = gen.create_game()
    state = j.FastState(game, j.JP)
    m, pool = j.JP["gMarioStates"], j.JP["gObjectPool"]
    for pad in j.load_m64(RUN / "v5_pole_top_f3703_jp.m64")[1]:
        game.step_game(pad)
    objects = j.scan_jp_objects(state)
    for x, bhv in [(1126, 8346176), (6605, 8346224)]:
        (obj,) = [
            o
            for o in objects
            if o["pos"][0] == x and o["bhv"] == bhv and o["pos"][1] < -3000
        ]
        addr = pool + j.OBJECT_SIZE * obj["slot"]
        samples = []
        test = gen.create_game()
        for pad in j.load_m64(RUN / "v5_pole_top_f3703_jp.m64")[1]:
            test.step_game(pad)
        base = j.FastState(test, j.JP).base
        for _ in range(512):
            samples.append((j.read_f32(base, addr + 164), j.read_u16(base, addr + 244)))
            test.step_game(j.NEUTRAL_PAD)
        print(
            x, min(samples), max(samples), "cycle match", samples[:256] == samples[256:]
        )

    # Diagnostic only. This game instance cannot be used to export a movie.
    print("SYNTHETIC JP ramp test, edited initial state")
    for offset, fmt, values in [
        (12, "I", [0x0C400201]),
        (24, "II", [0, 0]),
        (46, "h", [-16384]),
        (60, "7f", [3500, -1279, 307, 0, 0, 0, 0]),
    ]:
        j.write_bytes(game, m + offset, struct.pack("<" + fmt, *values))
    for tick in range(1, 211):
        game.step_game(j.GamePad(0, 0, -80) if tick <= 25 else j.NEUTRAL_PAD)
        floor = j.read_u32(state.base, m + 104)
        owner = j.read_u32(state.base, floor + 44) if floor else 0
        if tick in (10, 25, 26, 48, 201, 202, 210):
            print(
                tick,
                state.pos,
                state.fvel,
                hex(state.action),
                (owner - pool) // 608 if owner else None,
            )
        if tick == 26 and (state.pos[1] != -1125 or owner != pool + 75 * j.OBJECT_SIZE):
            raise ValueError("Missing elevator contact")


def target_mask(x, z, elevator=False):
    """Closed triangle edges belong to the floor, including the four shaft edges."""
    if elevator:
        return (2663 <= x) & (x <= 3072) & (103 <= z) & (z <= 512)
    deck = (3379 <= x) & (x <= 4403) & (-204 <= z) & (z <= 819)
    return deck & ((x <= 3738) | (x >= 4045) | (z <= 154) | (z >= 461))


def landing(y, height, ceil):
    """Local AIR_STEP_LANDED preimage after wall resolution for a selected flat floor."""
    return (y.trunc() >= height - 78) & (y <= height) & (ceil - height > 160)


def inverse_y(starts, height, vy, gravity, terminal, frames):
    """For each launch Y return first/last admissible quarter, ignoring intermediate hits."""
    import torch

    first = torch.zeros_like(starts, dtype=torch.int32)
    last = first.clone()
    y = starts.clone()
    speed = torch.tensor(float(vy), device=y.device)
    peak = y
    for q in range(1, 4 * frames + 1):
        y = y + speed / 4
        peak = torch.maximum(y, peak)
        hit = landing(y, height, 20000)
        first = torch.where(hit & (first == 0), q, first)
        last = torch.where(hit, q, last)
        if q % 4 == 0:
            speed = (speed - gravity).clamp_min(-terminal)
    return first, last, peak


def pin_intervals(faces, device):
    """Clip each constant-distance wall line to floor and projected wall triangles.

    Continuous geometry only. An interval is a possible contact, not a stable pin.
    Each row gives floor/wall indices, probe radius and endpoints in XYZ.
    """
    import torch

    v = torch.tensor([face for _, face in faces], device=device, dtype=torch.float64)
    normal = torch.linalg.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 1])
    normal /= torch.linalg.vector_norm(normal, dim=1)[:, None]
    fi = torch.where(normal[:, 1] > 0.01)[0]
    wi = torch.where(normal[:, 1].abs() <= 0.01)[0]
    count = len(fi) * len(wi)
    f, w = torch.cartesian_prod(fi, wi).T
    lo, hi = v.amin(1), v.amax(1)
    near = ((lo[f] <= hi[w] + 60) & (lo[w] <= hi[f] + 60)).all(1)
    f, w = f[near], w[near]

    def clip(radius, offset):
        nf, nw = normal[f], normal[w]
        # Solve the two planes with the wall's dominant horizontal axis as dependent.
        axis = torch.where(nw[:, 0].abs() > 0.707, 0, 2)
        i = torch.arange(len(f), device=device)
        j = 2 - axis
        det = nf[:, 1] * nw[i, axis] - nw[:, 1] * nf[i, axis]
        if (det.abs() < 1e-12).any():
            raise ValueError("Parallel probe planes")

        def line(t):
            a = (nf * v[f, 0]).sum(1) - t * nf[i, j]
            b = (nw * v[w, 0]).sum(1) + radius - offset * nw[:, 1] - t * nw[i, j]
            p = torch.empty_like(nf)
            p[:, 1] = (a * nw[i, axis] - b * nf[i, axis]) / det
            p[i, axis] = (b * nf[:, 1] - a * nw[:, 1]) / det
            p[i, j] = t
            return p

        def tests(p):
            values = []
            for k in range(3):
                a, b = v[f, k], v[f, (k + 1) % 3]
                values.append(
                    (a[:, 2] - p[:, 2]) * (b[:, 0] - a[:, 0])
                    - (a[:, 0] - p[:, 0]) * (b[:, 2] - a[:, 2])
                )
                a, b = v[w, k], v[w, (k + 1) % 3]
                sign = torch.where(axis == 0, 1, -1) * nw[i, axis].sign()
                values.append(
                    sign
                    * (
                        (a[:, 1] - p[:, 1] - offset) * (b[i, j] - a[i, j])
                        - (a[i, j] - p[i, j]) * (b[:, 1] - a[:, 1])
                    )
                )
            return torch.stack(values)

        a = tests(line(0))
        d = tests(line(1)) - a
        lower = torch.where(d > 1e-8, -a / d, -torch.inf).amax(0)
        upper = torch.where(d < -1e-8, -a / d, torch.inf).amin(0)
        valid = (lower <= upper + 1e-6) & ~((d.abs() <= 1e-8) & (a < -1e-6)).any(0)
        return torch.column_stack(
            (f, w, torch.full_like(f, radius), line(lower), line(upper))
        )[valid]

    return count, torch.cat((clip(50, 60), clip(24, 30))), normal


def breakout(faces, intervals, normals):
    """At each contact midpoint, test a normal exit 51 units behind the wall.

    Return unconstrained speed thresholds and JP static floor/ceiling probes.
    Does not resolve a second wall, a slope transition, or dynamic blockers.
    """
    import torch

    device = intervals.device
    f, w = intervals[:, :2].long().T
    mid = (intervals[:, 3:6] + intervals[:, 6:]) / 2
    direction = normals[w][:, [0, 2]]
    length = torch.linalg.vector_norm(direction, dim=1)
    distance = (intervals[:, 2] + 51) / length
    speed = 4 * distance / normals[f, 1]
    dest = mid[:, [0, 2]] - direction * (distance / length)[:, None]
    x, z = dest.int().T
    y = mid[:, 1].int()
    v = torch.tensor([face for _, face in faces], device=device, dtype=torch.int32)
    cross = torch.linalg.cross(
        (v[:, 1] - v[:, 0]).double(), (v[:, 2] - v[:, 1]).double()
    ).float()
    nx, ny, nz = cross.T
    inv = (1 / torch.sqrt(nx * nx + ny * ny + nz * nz).double()).float()
    nx, ny, nz = nx * inv, ny * inv, nz * inv
    offset = -(nx * v[:, 0, 0] + ny * v[:, 0, 1] + nz * v[:, 0, 2])

    def query(sign, qy, default):
        ids = torch.where(sign * ny > 0.01)[0]
        order = torch.argsort(-sign * v[ids, 0, 1], stable=True)
        ids = ids[order]
        vertices = v[ids].permute(1, 2, 0)
        valid = contains(vertices, x[:, None], z[:, None], sign)
        h = -(x[:, None] * nx[ids] + nz[ids] * z[:, None] + offset[ids]) / ny[ids]
        valid &= sign * (qy[:, None] - (h - sign * 78)) >= 0
        i = valid.int().argmax(1)
        return torch.where(valid.any(1), h.gather(1, i[:, None]).flatten(), default)

    floor = query(1, y, -11000.0)
    ceil = query(-1, (floor + 80).int(), 20000.0)
    clear = (floor > -11000) & (ceil > torch.maximum(mid[:, 1], floor) + 160)
    material = torch.tensor(
        [
            {"SURFACE_DEFAULT": 1.7, "SURFACE_VERY_SLIPPERY": 5.3}.get(m, 0.0)
            for m, _ in faces
        ],
        device=device,
    )[f]
    slope = torch.sqrt(1 - normals[f, 1].square())
    # Optimistic magnitudes, before action exits or yaw constraints.
    accel = material * slope
    walk_gain = accel > 1.1
    brake_gain = accel > torch.where(material > 5, 0.4, 4.0)
    low = mid[:, 1] < -1279
    print(
        "midpoints below deck / clear / walk gain / brake gain",
        *[int((low & mask).sum()) for mask in (low, clear, walk_gain, brake_gain)],
    )
    return torch.column_stack((dest, speed, floor, ceil, clear, walk_gain, brake_gain))


def inverse_bully(out_xz, separation, radius=73.0):
    """Real-valued inverse of the normal exchange, before yaw rounding and action logic.

    out_xz[..., 0, :] is Mario and out_xz[..., 1, :] is the Bully.
    """
    import torch

    norm = (separation * separation).sum(-1, keepdim=True)
    if (norm == 0).any():
        raise ValueError("Coincident centers have no unique exchange axis")
    axis = separation.unsqueeze(-2)
    projected = (out_xz * axis).sum(-1, keepdim=True) / norm.unsqueeze(-2) * axis
    scale = torch.tensor(
        [radius / 53.0, 53.0 / (3 * radius)], dtype=out_xz.dtype, device=out_xz.device
    )
    return out_xz - projected + projected.flip(-2) * scale[:, None]


def quarter_preimage(x, y, z, nxz, normal_y, speed, elevator=False):
    """Filter exact constant-speed ground quarters ending on the target footprint.

    nxz contains table (sin, cos) rows. No intermediate geometry or speed updates.
    """
    import torch

    vx, vz = (nxz * speed).unbind(-1)
    x = x + normal_y * (vx / 4)
    z = z + normal_y * (vz / 4)
    height = -1125 if elevator else -1279
    return (
        target_mask(x.int(), z.int(), elevator)
        & (torch.trunc(y) >= height - 78)
        & (y <= height + 100)
    )


def table(device):
    import re

    import torch

    source = (LEVEL.parents[1] / "include/trig_tables.inc.c").read_text()
    values = re.findall(r"(-?\d+\.\d+(?:[eE][-+]?\d+)?)f", source)
    if len(values) < 5120:
        raise ValueError("JP trig table incomplete")
    sine = torch.tensor(list(map(float, values[:4096])), device=device)
    return torch.stack((sine, sine.roll(-1024)), dim=1)


def pole_release(directions):
    """Upper bound for the direct -1324 soft bonk with pole push and no other objects.

    During five ticks the radius stays below 62, so neither shaft wall probe
    reaches a face. Tick five ends below the deck floor query buffer.
    """
    import torch

    center = torch.tensor([3890.0, 266.0], device=directions.device)
    pos = center.expand_as(directions)
    velocity = -2 * directions
    y = -1324.0
    radii = []
    for tick in range(5):
        if tick:
            delta = pos - center
            r = torch.sqrt(delta[:, 0] ** 2 + delta[:, 1] ** 2)
            pos = pos + ((70 - r).clamp_min(0) / 70)[:, None] * delta
        for _ in range(4):
            pos = pos + velocity / 4
            y -= tick
        radii.append(torch.linalg.vector_norm(pos - center, dim=1).max())
    return torch.stack(radii), y


def solve(device, out, live=None):
    import torch

    faces = mesh("areas/1")
    for elevator in (False, True):
        x = torch.arange(2600, 4500, device=device)[:, None]
        z = torch.arange(-250, 850, device=device)[None, :]
        top = torch.zeros((len(x), z.numel()), dtype=torch.bool, device=device)
        for _, face in mesh("elevator") if elevator else faces:
            if all(p[1] == (154 if elevator else -1279) for p in face):
                top |= contains(
                    face, x - 2867 if elevator else x, z - 307 if elevator else z
                )
        target = target_mask(x, z, elevator)
        if (target ^ top).any():
            raise ValueError("JP mesh differs from target footprint")
        print("top cells", int(top.sum()))
        height = -1125 if elevator else -1279
        starts = (
            torch.arange(
                -3300 * 256, height * 256 + 1, device=device, dtype=torch.float32
            )
            / 256
        )
        for args in [(30, 4, 75, 20), (84, 3.2, 65, 56)]:
            first, last, peak = inverse_y(starts, height, *args)
            print(height, args, "minimum launch", starts[first > 0].min().item())
            for y in (-3071, -1871, -1324, -1279):
                i = (y + 3300) * 256
                print(y, int(first[i]), int(last[i]), float(peak[i]))
    # Example backwards slice from the shaft at release height.
    directions = table(device)
    radii, end_y = pole_release(directions)
    print("pole radius bounds", radii.tolist(), end_y)
    speeds = torch.arange(0, 1025, device=device)[:, None]
    hit = quarter_preimage(
        3890.0,
        torch.tensor(-1324.0, device=device),
        266.0,
        directions[None],
        1.0,
        speeds[:, :, None],
    )
    print("shaft minimum integer one-quarter speed", int(speeds[hit.any(1)].min()))
    # All yaw-table directions at a lower bound for a flat quarter into another PU.
    # 65536 separation minus two open 8192 half-widths for arbitrary endpoints.
    unit = torch.nn.functional.normalize(directions.double(), dim=1)
    outgoing = torch.stack((unit * 196608, torch.zeros_like(unit)), 1)
    required = inverse_bully(outgoing, directions.double())
    print(
        "minimum radial Bully input at PU bound",
        torch.linalg.vector_norm(required[:, 1], dim=-1).min().item(),
    )
    results = {}
    for path in ["areas/1"] + sorted(
        p.parent.name for p in LEVEL.glob("*/collision.inc.c")
    ):
        triangles = mesh(path)
        count, intervals, normals = pin_intervals(triangles, device)
        print(path, len(triangles), count, len(intervals))
        results[path] = intervals.tolist()
        if path == "areas/1":
            results["breakout"] = breakout(triangles, intervals, normals).tolist()
    if live:
        for frame, dynamic in json.loads(live.read_text()).items():
            count, intervals, _ = pin_intervals(faces + dynamic, device)
            extra = intervals[(intervals[:, :2] >= len(faces)).any(1)]
            print("live", frame, len(dynamic), count, len(extra))
            results["live" + frame] = extra.tolist()
    if out:
        out.write_text(json.dumps(results))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diagnostic", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--live", type=Path)
    args = parser.parse_args()
    if args.capture:
        snapshots(args.capture)
    elif args.diagnostic:
        diagnostic()
    else:
        solve("cuda", args.out, args.live)
