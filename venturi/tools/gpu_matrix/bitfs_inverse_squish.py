"""BitFS JP contact preimages. Run capture with binds Python, solve with CUDA Python."""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined")
LEVEL = ROOT / "sm64-binds-jp/sm64-port/levels/bitfs"
RUN = ROOT / "sm64-AI-binds/venturi/runs/bitfs_0xa"
PIVOT = (-1945, -3225, -715)


def mesh(name, level=LEVEL):
    """Read triangle order and material names directly from the JP collision macros."""
    vertices, faces = [], []
    for line in (level / name / "collision.inc.c").read_text().splitlines():
        match = re.search(r"COL_(VERTEX|TRI_INIT|TRI)\(([^)]+)\)", line)
        if not match:
            continue
        op, args = match.groups()
        if op == "TRI_INIT":
            material = args.split(",")[0]
        elif op == "VERTEX":
            vertices.append(tuple(map(int, args.split(","))))
        else:
            faces.append((material, [vertices[int(i)] for i in args.split(",")]))
    if not faces:
        raise ValueError(name)
    return faces


def surfaces(j, base, owners, x, z):
    """Read transformed s16 vertices and binary32 planes in JP list order."""
    rows = []
    cell = ((int(z) + 8192) // 1024) * 16 + (int(x) + 8192) // 1024
    for part in ("gStaticSurfacePartition", "gDynamicSurfacePartition"):
        for kind in range(3):
            node = j.read_u32(base, j.JP[part] + cell * 24 + kind * 8)
            while node:
                ptr = j.read_u32(base, node + 4)
                node = j.read_u32(base, node)
                owner = j.read_u32(base, ptr + 44)
                if owner in owners:
                    rows.append(
                        [
                            owners[owner],
                            kind,
                            j.read_i16(base, ptr),
                            *[j.read_i16(base, ptr + i) for i in range(10, 28, 2)],
                            *[j.read_f32(base, ptr + i) for i in range(28, 44, 4)],
                        ]
                    )
    return rows


def capture(out, export):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jp_port"))
    import jp_core as j

    gen = j.SM64GameGenerator(
        (ROOT / "sm64-binds-jp/WASM/sm64_headless.jp.wasm").read_bytes()
    )
    hdr, v5 = j.load_m64(RUN / "v5_track_full_hp_f3682_jp.m64")
    osc = j.load_m64(RUN / "seeds/bitfs-osc-final-jp.m64")[1]
    positive = j.load_m64(RUN / "v7_positive_tilt_f3434_jp.m64")[1]
    cases = {}
    for k in (0, 60, 80, 100, 120):
        wait = [j.NEUTRAL_PAD] * k
        cases[f"pre{k}"] = v5[:3250] + wait + v5[3250:3286] + positive[3257:]
        cases[f"osc{k}"] = osc[:3221] + wait + positive[3221:]
        cases[f"load{k}"] = v5[:3314] + wait + positive[3285:] + [j.NEUTRAL_PAD]
    cases["lip"] = v5[:3528]
    cases["control"] = j.load_m64(RUN / "v3_squish_cell85662_jp.m64")[1]
    result = {}
    for name, pads in cases.items():
        if any(p.button & 0x8000 for p in pads[2960:]):
            raise ValueError("A after f2960")
        game = gen.create_game()
        s = j.FastState(game, j.JP)
        m = j.JP["gMarioStates"]
        for p in pads[:3100]:
            game.step_game(p)
        (pyramid,) = [o for o in j.scan_jp_objects(s, [0x7F5AE0]) if o["pos"] == PIVOT]
        (track,) = j.scan_jp_objects(s, [0x7F9810])
        pool = j.JP["gObjectPool"]
        py, tr = [pool + o["slot"] * j.OBJECT_SIZE for o in (pyramid, track)]
        owners = {0: "static", py: "pyramid", tr: "track"}
        rows = []
        for f, pad in enumerate(pads[3100:] + [j.NEUTRAL_PAD] * 16, 3101):
            game.step_game(pad)
            if f < len(pads) - 10 or (s.level, s.area) != (19, 1):
                continue

            def vec(addr, s=s):
                return [j.read_f32(s.base, addr + i) for i in (0, 4, 8)]

            x, _, z = s.pos
            rows.append(
                {
                    "f": f,
                    "pos": s.pos,
                    "vel": s.vel,
                    "fv": s.fvel,
                    "yaw": s.yaw,
                    "normal": vec(py + 244),
                    "track": vec(tr + 160),
                    "action": hex(s.action),
                    "health": s.health,
                    "input": j.read_u16(s.base, m + 2),
                    "floor": j.read_f32(s.base, m + 112),
                    "ceil": j.read_f32(s.base, m + 108),
                    "surfaces": surfaces(j, s.base, owners, x, z),
                }
            )
        result[name] = rows
        end = next((r for r in rows if r["f"] == len(pads)), None)
        if not end:
            print(name, "outside L19A1 at endpoint")
        if end:
            print(
                name,
                end["f"],
                *map(round, end["pos"]),
                round(end["normal"][0], 4),
                round(end["track"][0]),
                end["action"],
            )
        if export and name == "load80":
            if not (
                end
                and abs(end["normal"][0]) > 0.4
                and abs(end["pos"][2] + 473) <= 12
                and abs(end["track"][0] - end["pos"][0]) < 306
            ):
                raise ValueError("JP phase regression")
            target = RUN / f"v8_track_aligned_f{len(pads)}_jp.m64"
            if target.exists():
                raise FileExistsError(target)
            j.save_m64(str(target), hdr, pads)
    out.write_text(json.dumps(result))


def diagnostic(batch):
    """Synthetic local witness only. Never save this edited game instance."""
    import struct

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jp_port"))
    import jp_core as j

    gen = j.SM64GameGenerator(
        (ROOT / "sm64-binds-jp/WASM/sm64_headless.jp.wasm").read_bytes()
    )
    print("SYNTHETIC JP lip test, edited initial state")
    groups = (
        json.loads(batch.read_text())
        if batch
        else {"3518": [[-0.50, 0.70, 0.42, -1838, -306, 77.339111328125]]}
    )
    for frame, states in groups.items():
        if not states:
            continue
        game = gen.create_game()
        s = j.FastState(game, j.JP)
        for pad in j.load_m64(RUN / "v5_track_full_hp_f3682_jp.m64")[1][
            : int(frame) - 1
        ]:
            game.step_game(pad)
        (pyramid,) = [o for o in j.scan_jp_objects(s, [0x7F5AE0]) if o["pos"] == PIVOT]
        (track,) = j.scan_jp_objects(s, [0x7F9810])
        pool, m = j.JP["gObjectPool"], j.JP["gMarioStates"]
        py, tr = [pool + o["slot"] * j.OBJECT_SIZE for o in (pyramid, track)]
        mario = j.read_u32(s.base, m + j.MARIO_marioObj)
        riding = j.read_u32(s.base, mario + 0x214) == tr
        snap = j.dump_mutable(gen, game)
        game.step_game(j.NEUTRAL_PAD)
        dx = j.read_f32(s.base, tr + 160) - track["pos"][0] if riding else 0
        y = int(j.read_f32(s.base, tr + 164) + 205)
        mismatches = [0, 0, 0]
        for nx, ny, nz, x, z, expected in states:
            j.restore_mutable(gen, game, snap)
            j.write_bytes(game, py + 244, struct.pack("<3f", nx, ny, nz))
            j.write_bytes(game, m + 12, struct.pack("<I", 0x0C400201))
            j.write_bytes(game, m + 24, bytes(8))
            j.write_bytes(game, m + 60, struct.pack("<7f", x - dx, y, z, 0, 0, 0, 0))
            for tick in range(2 if batch else 6):
                game.step_game(j.NEUTRAL_PAD)
                floor, ceil = (j.read_u32(s.base, m + i) for i in (104, 100))
                gap = j.read_f32(s.base, m + 108) - j.read_f32(s.base, m + 112)
                timer = j.read_i8(s.base, m + 180)
                if not batch:
                    print(tick, s.pos, hex(s.action), gap, timer, s.health)
                if tick == 0 and gap != expected:
                    mismatches[2] += 1
                if (
                    s.health != 0x880
                    or not floor
                    or j.read_u32(s.base, floor + 44) != tr
                    or s.action != (0x20339 if tick == 0 else 0xC400201)
                    or timer != (-1 if tick == 0 else 0)
                    or (
                        tick == 0
                        and (
                            not j.read_u16(s.base, m + 2) & 64
                            or not ceil
                            or j.read_u32(s.base, ceil + 44) != py
                        )
                    )
                ):
                    mismatches[int(tick > 0)] += 1
                    break
        print(
            "synthetic", frame, len(states), "entry/release/gap mismatches", mismatches
        )
        if any(mismatches):
            raise ValueError("Unexpected JP lip transition")


def overlap(z, lip, radius):
    """Necessary Track contact, including the wider ground wall probe."""
    return z + radius >= lip


def contains(vertices, x, z, sign=1):
    """JP's three inclusive edge tests. Inputs must already be s16 queries."""
    hit = True
    for a, b in zip(vertices, (*vertices[1:], vertices[0])):
        hit = hit & (
            sign * ((a[2] - z) * (b[0] - a[0]) - (a[0] - x) * (b[2] - a[2])) >= 0
        )
    return hit


def probe(rows, x, y, z):
    """Post-wall collision queries for one captured cell, with separate list priorities."""
    import torch

    x, z = x.int(), z.int()

    def lookup(kind, query):
        sign = 1 if kind == 0 else -1
        best = torch.full_like(
            x, -11000.0 if not kind else 20000.0, dtype=torch.float32
        )
        owner = torch.zeros_like(x)
        for dynamic in (False, True):
            found = torch.zeros_like(x, dtype=torch.bool)
            for name, k, _, *face in rows:
                if k != kind or (name != "static") != dynamic:
                    continue
                nx, ny, nz, offset = face[9:]
                vertices = [face[i : i + 3] for i in (0, 3, 6)]
                height = -(x * nx + nz * z + offset) / torch.tensor(ny, device=x.device)
                ok = contains(vertices, x, z, sign) & (
                    sign * (query.int() - (height - sign * 78)) >= 0
                )
                take = ok & ~found & (sign * (height - best) > 0)
                found |= ok
                best = torch.where(take, height, best)
                owner = torch.where(
                    take, ("static", "pyramid", "track").index(name), owner
                )
        return best, owner

    floor, support = lookup(0, y)
    ceil, overhead = lookup(1, floor + 80)
    return floor, support, ceil, overhead


def contact_map(row, device):
    """Invert the height tests at lava level and Track-top level in the observed cell."""
    import torch

    x0, z0 = (int(row["pos"][axis]) // 1024 * 1024 for axis in (0, 2))
    x = torch.arange(x0, x0 + 1024, device=device)[None, None, :]
    z = torch.arange(z0, z0 + 1024, device=device)[None, :, None]
    y = torch.tensor([-3071, int(row["track"][1] + 205)], device=device)[:, None, None]
    f, support, c, overhead = probe(row["surfaces"], *torch.broadcast_tensors(x, y, z))
    gap = c - f
    hit = (gap >= 0) & (gap <= 150) & (overhead == 1)
    return torch.stack([hit.sum((1, 2)), (hit & (support == 2)).sum((1, 2))]).tolist()


def transformed(raw):
    """mtxf_align_terrain_normal at yaw 0, then JP s16 vertex truncation."""
    import torch

    def unit(v):
        a, b, c = v.unbind(-1)
        inv = (1.0 / torch.sqrt(a * a + b * b + c * c).double()).float()
        return v * inv[..., None]

    up = unit(raw)
    lateral = torch.zeros_like(up)
    lateral[:, 2] = 1
    left = unit(torch.linalg.cross(up, lateral))
    # Separate products prevent FMA contraction at s16 truncation boundaries.
    a, b, _ = left.unbind(-1)
    i, j, k = up.unbind(-1)
    forward = unit(torch.stack((b * k, -a * k, a * j - b * i), dim=-1))
    local = torch.tensor(
        [face for _, face in mesh("tilting_square_platform")], device=raw.device
    )
    x, y, z = local.unbind(-1)
    world = (
        x[..., None] * left[:, None, None]
        + y[..., None] * up[:, None, None]
        + z[..., None] * forward[:, None, None]
        + torch.tensor(PIVOT, device=raw.device)
    )
    return world.int()


def track_gap(raw, x, z, top, query_y=None):
    """Conservative subset. Require no Pyramid floor above Track within floor buffer.

    Reject steep ceiling exits and any Pyramid wall. At least 51 units inside
    the Track sides in X. On its top neither wall probe intersects Track Y.
    """
    import torch

    if query_y is None:
        query_y = top
    tri = transformed(raw)
    a, b, c = tri.unbind(2)
    cross = torch.linalg.cross((b - a).double(), (c - b).double()).float()
    i, j, k = cross.unbind(-1)
    inv = (1.0 / torch.sqrt(i * i + j * j + k * k).double()).float()
    nx, ny, nz = i * inv, j * inv, k * inv
    oo = -(nx * a[..., 0] + ny * a[..., 1] + nz * a[..., 2])
    x, z = x.int(), z.int()
    valid = (ny.abs() > 0.01).all(1)[:, None, None]
    gap = torch.full_like(x, 20000.0, dtype=torch.float32)
    priority = torch.full_like(x, 32767)
    gentle = True
    for index in range(6):

        def col(t, index=index):
            return t[:, index, None, None]

        vertices = [v[:, index].T[:, :, None, None] for v in (a, b, c)]
        h = -(x * col(nx) + col(nz) * z + col(oo)) / col(ny)
        floor = (col(ny) > 0.01) & contains(vertices, x, z)
        valid = valid & ~(floor & (h >= top) & (h <= query_y + 78))
        ceil = (col(ny) < -0.01) & contains(vertices, x, z, -1)
        rank = col(a[..., 1])
        take = ceil & (h + 78 >= top + 80) & (rank < priority)
        gap = torch.where(take, h - top, gap)
        priority = torch.where(take, rank, priority)
        gentle = torch.where(take, col(ny) <= -0.5, gentle)
    return gap, valid & gentle


def lip_slice(rows, device):
    """Inverse state-0 normal release on the actual lip, outside the rejected strip."""
    import torch

    t, u = rows[:2]
    start = torch.cartesian_prod(
        *[
            torch.tensor(v, device=device)
            for v in (
                [-0.50, -0.45, -0.42, 0.42, 0.45, 0.50],
                [0.70, 0.75, 0.80, 0.85],
                [0.38, 0.40, 0.42, 0.44, 0.46, 0.48, 0.50],
            )
        ]
    )
    delta = torch.sign(torch.tensor([0.0, 1.0, 0.0], device=device) - start) * 0.01
    # X is after displacement. The next tick adds Track velocity.
    x = torch.arange(-250, 251, device=device)[None, :, None] + int(t["track"][0])
    z = torch.arange(-306, -279, device=device)[None, None, :]
    top = int(t["track"][1] + 205)
    gap, ok = track_gap(start + delta, x, z, top)
    next_gap, next_ok = track_gap(
        start + delta + delta,
        x + (u["track"][0] - t["track"][0]),
        z,
        int(u["track"][1] + 205),
        top,
    )
    squish = ok & (gap >= 10.1) & (gap <= 150)
    release = squish & next_ok & (next_gap > 160)
    print(
        "synthetic lip states",
        t["f"],
        release.numel(),
        int(squish.sum()),
        int(release.sum()),
    )
    if release.any():
        a, b, c = release.nonzero()[0].tolist()
        print(
            "pre-tick raw",
            start[a].tolist(),
            "x,z",
            x[0, b, 0].item(),
            z[0, 0, c].item(),
            "gaps",
            gap[a, b, c].item(),
            next_gap[a, b, c].item(),
        )

    a, b, c = release.nonzero(as_tuple=True)
    return torch.column_stack((start[a], x[0, b, 0], z[0, 0, c], gap[a, b, c])).tolist()


def solve(path, batch, device="cuda"):
    import torch

    trajectory = (LEVEL / "areas/1/trajectory.inc.c").read_text()
    points = re.findall(r"TRAJECTORY_POS\(\d+, /\*pos\*/([^)]*)\)", trajectory)
    if len(points) != 40 or any(int(p.split(",")[2]) for p in points):
        raise ValueError("Expected the planar JP path")
    if "0x07330000" not in next(
        l
        for l in (LEVEL / "script.c").read_text().splitlines()
        if "bhvPlatformOnTrack" in l
    ):
        raise ValueError("Check yaw, roll and scale flags")
    lip = min(v[2] for _, face in mesh("platform_on_track") for v in face)
    # Every integer floor probe in the strip. Phase, orientation, fv and yaw
    # are free variables because the projection onto z alone is empty.
    strip = torch.arange(-485, -460, device=device)
    if overlap(strip, lip, 50).any():
        raise ValueError(
            "Strip intersects potential wall contact, need full narrow phase"
        )
    print("Track minimum z", lip, "minimum wall clearance", lip - 50 - int(strip.max()))
    data = json.loads(path.read_text())
    groups = {
        r["f"]: lip_slice(data["lip"][i : i + 2], device)
        for i, r in enumerate(data["lip"][:17])
    }
    if batch:
        batch.write_text(json.dumps(groups))
    rows = [r for case in data.values() for r in case]
    aligned = [
        r
        for r in rows
        if abs(r["normal"][0]) > 0.4
        and abs(r["pos"][2] + 473) <= 12
        and -306 <= int(r["pos"][0]) - r["track"][0] <= 307
    ]
    for r in aligned:
        track = [t for t in r["surfaces"] if t[0] == "track"]
        if not track or min(min(t[5:12:3]) for t in track) != lip:
            raise ValueError("Unexpected transformed lip")
    print("x-aligned high-tilt samples", len(aligned))
    # Compare all loaded Pyramid triangle vertices as a multiset, since JP
    # partitions by normal and sorts by first-vertex height.
    if not aligned:
        raise ValueError("No signed crossing alongside the Track")
    actual = transformed(
        torch.tensor([r["normal"] for r in aligned], device=device)
    ).tolist()
    for row, triangles in zip(aligned, actual):
        loaded = [face[3:12] for face in row["surfaces"] if face[0] == "pyramid"]
        if sorted(loaded) != sorted([n for v in face for n in v] for face in triangles):
            raise ValueError("GPU transform differs from JP")
    for name in ("load80", "control"):
        r = data[name][10]
        x, y, z = torch.tensor(r["pos"], device=device)
        f, _, c, _ = probe(r["surfaces"], x, y, z)
        print(
            name,
            "point",
            f.item(),
            c.item(),
            "pyramid/track counts",
            contact_map(r, device),
        )
    print(
        "control",
        [
            (r["f"], r["ceil"] - r["floor"])
            for r in data["control"]
            if r["action"] == "0x20339"
        ],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "solve", "diagnostic"))
    parser.add_argument("path", type=Path, nargs="?")
    parser.add_argument("--export", action="store_true")
    parser.add_argument(
        "--batch",
        type=Path,
        help="synthetic states JSON, written by solve and read by diagnostic",
    )
    args = parser.parse_args()
    if args.mode == "diagnostic":
        if args.export:
            parser.error("Diagnostic states cannot be exported")
        diagnostic(args.batch)
    elif not args.path:
        parser.error("capture and solve require a JSON path")
    elif args.mode == "capture":
        capture(args.path, args.export)
    else:
        solve(args.path, args.batch)
