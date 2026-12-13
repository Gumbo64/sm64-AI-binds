"""Fixed JP controller experiments and CUDA contact analysis. F counts completed inputs."""

import argparse
import json
import math
import struct
import sys
from pathlib import Path

if __package__:
    from . import bitfs_inverse_squish as sq
else:
    import bitfs_inverse_squish as sq

TRACK = "v8_track_aligned_f3544_jp.m64"
BULLY = "v6_bully_recovery_f3857_jp.m64"
# Holds are (duration, stick X, stick Y, optional buttons).
LOAD = [(11, 80, 0), (23, 0, 0)]
KICK = [(4, 80, 0), (1, 80, 0, 0x2000), (1, 80, 0, 0x6000), (10, 80, 0)]
HIT = [(30, 80, 50), (27, 0, 0)]
BRIDGE = HIT + [(19, -65, 80)]
POLE = BRIDGE + [
    (100, 0, 0), (50, 0, 80), (28, 80, 0), (43, -80, 0),
    (37, 0, -80), (120, 0, 80), (4, 0, 0), (24, 0, 80),
]
# Additional waits at f3394, then resume through v8 f3471.
CASES = {
    "track_lip": (TRACK, 3471, 10, LOAD + KICK),
    "early": (TRACK, 3471, 8, LOAD + KICK),
    "angled": (TRACK, 3471, 6, LOAD + [(5, 80, 27), (1, 80, 27, 0x2000),
                                      (1, 80, 0, 0x6000), (10, 80, 0)]),
    "cross": (TRACK, 3471, 2, [(12, 80, 70), (25, 0, 0), (6, 60, -80),
                               (1, 60, -80, 0x2000), (1, 60, -80, 0x6000), (12, 60, -80)]),
    "walk": (TRACK, 3471, 10, LOAD + [(16, 80, 0)]),
    "diagonal": (TRACK, 3471, 0, [(13, 80, 70), (41, 0, 0)]),
    "west_lip_overlap": (TRACK, 3531, -56, [(3, 0, 0), (10, 80, -10), (16, 10, -80),
                                            (1, 10, -80, 0x2000), (1, 10, -80, 0x6000),
                                            (9, 10, -80), (8, 0, 0)]),
    "west_corner_gap78": (TRACK, 3531, -52, [(3, 0, 0), (8, 80, 0), (15, 24, -80),
                                             (1, 24, -80, 0x2000), (1, 24, -80, 0x6000),
                                             (15, 24, -80)]),
    "edge": (BULLY, 3769, 0, HIT + [(16, 0, 80), (75, 0, 0)]),
    "slope": (BULLY, 3769, 0, BRIDGE + [(167, 0, 0)]),
    "bully_pole": (BULLY, 3769, 0, POLE),
}


def replay(j, gen, case):
    name, cut, wait, holds = CASES[case]
    raw = (sq.RUN / name).read_bytes()
    header = raw[:1024]
    if struct.unpack_from("<I", header, 24)[0] < cut or len(raw) < 1024 + 4 * cut:
        raise ValueError(f"Short prefix in {name}")
    source = [j.GamePad(*pad) for pad in struct.iter_unpack(">Hbb", raw[1024:1024 + 4 * cut])]
    if wait >= 0:
        pads = source[:3394] + [j.NEUTRAL_PAD] * wait + source[3394:cut]
    else:
        if name != TRACK or 80 + wait < 0:
            raise ValueError("Negative wait only trims v8 neutral pad block")
        pads = source[:3314] + [j.NEUTRAL_PAD] * (80 + wait) + source[3394:cut]
    for count, x, y, *buttons in holds:
        pads.extend([j.GamePad(buttons[0] if buttons else 0, x, y)] * count)
    if any(p.button & 0x8000 for p in pads[2960:]):
        raise ValueError("A held after f2960")
    game = gen.create_game()
    s = j.FastState(game, j.JP)
    pool, m = j.JP["gObjectPool"], j.JP["gMarioStates"]

    def obj(i):
        return pool + i * j.OBJECT_SIZE

    def slot(ptr):
        return (ptr - pool) // j.OBJECT_SIZE if ptr else None

    def vec(ptr):
        return [j.read_f32(s.base, ptr + i) for i in (0, 4, 8)]

    def face(offset):
        ptr = j.read_u32(s.base, m + offset)
        if ptr:
            return [slot(j.read_u32(s.base, ptr + 44)), j.read_i16(s.base, ptr), *vec(ptr + 28)]

    rows = []
    for f, pad in enumerate(pads, 1):
        game.step_game(pad)
        if f < cut + wait:
            continue
        if (s.level, s.area) != (19, 1) or s.health < 0x100:
            raise ValueError((case, f, s.health))
        row = dict(f=f, pos=s.pos, vel=s.vel, fv=s.fvel, action=hex(s.action),
                   hp=s.health, floor=face(104), ceil=face(100), wall=face(96),
                   floor_y=j.read_f32(s.base, m + 112), ceil_y=j.read_f32(s.base, m + 108),
                   flags=j.read_u16(s.base, m + 2), cf=s.camera_selection_flags,
                   interact=slot(j.read_u32(s.base, m + j.MARIO_interactObj)),
                   used=slot(j.read_u32(s.base, m + j.MARIO_usedObj)))
        if name == TRACK:
            mario = j.read_u32(s.base, m + j.MARIO_marioObj)
            row.update(normal=vec(obj(84) + 244), track=vec(obj(85) + 160),
                       platform=slot(j.read_u32(s.base, mario + 0x214)),
                       rider=vec(mario + 160))
            if 3514 <= f <= 3526:
                row["cell"] = sq.surfaces(j, s.base, {0: "static", obj(84): "pyramid",
                                                      obj(85): "track"}, s.pos[0], s.pos[2])
        else:
            row.update(bully=vec(obj(27) + 160), speed=j.read_f32(s.base, obj(27) + 184),
                       state=j.read_i32(s.base, obj(27) + 332))
        rows.append(row)
    return header, pads, rows


def hits(rows):
    """Count new soft KB entries with explicit Mario interaction pointer."""
    return [b["f"] for a, b in zip(rows, rows[1:])
            if b["interact"] == 27 and b["action"] in ("0x20465", "0x20462")
            and a["action"] != b["action"]]


def on_lip(row):
    x, y, z = row["pos"]
    return (3518 <= row["f"] <= 3525 and -2164 <= x <= -1724 and -306 <= z <= -294
            and -2164 <= row["track"][0] <= -1724 and row["normal"][2] >= .40
            and row["platform"] == 85 and row["floor"] is not None and row["floor"][:2] == [85, 0]
            and abs(y - row["floor_y"]) < 1 and row["hp"] == 0x880)


def clean_release(a, b):
    return (on_lip(a) and a["action"] == "0x20339" and a["flags"] & 64 != 0
            and a["ceil"] is not None and a["ceil"][0] == 84
            and b["f"] == a["f"] + 1 and b["action"] == "0xc400201"
            and b["floor"] is not None and b["floor"][:2] == [85, 0] and b["hp"] == a["hp"])


def gap78_squish_pixels(row):
    """Return integer (x, z, gap) on Track where find_floor rejects Pyramid top (>78u) and find_ceil hits Pyramid."""
    cell = row.get("cell")
    if not cell or "track" not in row:
        return []
    trk_y = int(row["track"][1] + 205)
    if trk_y <= -3071:
        return []
    pyr_floors = [s for s in cell if s[0] == "pyramid" and s[1] == 0]
    pyr_ceils = [s for s in cell if s[0] == "pyramid" and s[1] == 1]
    trk_floors = [s for s in cell if s[0] == "track" and s[1] == 0]
    pixels = []
    for z in range(-306, -294):
        for x in range(-2260, -1600):
            on_trk = any(
                (s[5] - z) * (s[6] - s[3]) - (s[3] - x) * (s[8] - s[5]) >= 0
                and (s[8] - z) * (s[9] - s[6]) - (s[6] - x) * (s[11] - s[8]) >= 0
                and (s[11] - z) * (s[3] - s[9]) - (s[9] - x) * (s[5] - s[11]) >= 0
                for s in trk_floors
            )
            if not on_trk:
                continue
            ce_h = None
            for s in pyr_ceils:
                if ((s[5] - z) * (s[6] - s[3]) - (s[3] - x) * (s[8] - s[5]) <= 0
                        and (s[8] - z) * (s[9] - s[6]) - (s[6] - x) * (s[11] - s[8]) <= 0
                        and (s[11] - z) * (s[3] - s[9]) - (s[9] - x) * (s[5] - s[11]) <= 0):
                    h = -(x * s[12] + z * s[14] + s[15]) / s[13]
                    if (trk_y + 80) - (h + 78.0) <= 0.0:
                        ce_h = h
                        break
            if ce_h is None:
                continue
            gap = ce_h - trk_y
            if not (0.0 <= gap <= 150.0):
                continue
            blocked = False
            for s in pyr_floors:
                if ((s[5] - z) * (s[6] - s[3]) - (s[3] - x) * (s[8] - s[5]) >= 0
                        and (s[8] - z) * (s[9] - s[6]) - (s[6] - x) * (s[11] - s[8]) >= 0
                        and (s[11] - z) * (s[3] - s[9]) - (s[9] - x) * (s[5] - s[11]) >= 0):
                    h = -(x * s[12] + z * s[14] + s[15]) / s[13]
                    if trk_y >= h - 78.0:
                        blocked = True
                        break
            if not blocked:
                pixels.append((x, z, round(gap, 2)))
    return pixels


def capture(path, export):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jp_port"))
    import jp_core as j

    gen = j.SM64GameGenerator((sq.ROOT / "sm64-binds-jp/WASM/sm64_headless.jp.wasm").read_bytes())
    if path.exists():
        raise FileExistsError(path)
    data = {}
    for case in CASES:
        header, pads, rows = replay(j, gen, case)
        data[case] = rows
        if "normal" in rows[0]:
            print(case, "lip", [r["f"] for r in rows if on_lip(r)], "releases",
                  [b["f"] for a, b in zip(rows, rows[1:]) if clean_release(a, b)])
        else:
            print(case, "hits", hits(rows), "peak |fv|", max(abs(r["fv"]) for r in rows),
                  "peak y", max(r["pos"][1] for r in rows))
        if case in export:
            if case in ("track_lip", "cross", "early", "angled"):
                ok = any(map(on_lip, rows)) and all(r["hp"] == 0x880 for r in rows)
                prefix = "v9"
            elif case == "west_lip_overlap":
                ok = (any(r["f"] == 3515 and r["floor"] and r["floor"][:2] == [85, 0]
                          and r["pos"][0] <= -2210 and -306 <= r["pos"][2] <= -304
                          and r["normal"][2] >= .40 for r in rows)
                      and all(r["hp"] == 0x880 for r in rows))
                prefix = "v10"
            elif case == "west_corner_gap78":
                ok = (any(r["f"] == 3515 and r["normal"][0] >= .24 and r["normal"][2] >= .375
                          for r in rows)
                      and any(r["f"] == 3516 and r["floor"] and r["floor"][:2] == [85, 0]
                              and r["pos"][0] <= -2170 and -306 <= r["pos"][2] <= -298
                              for r in rows)
                      and all(r["hp"] == 0x880 for r in rows))
                prefix = "v10"
            elif case == "slope":
                ok = len(hits(rows)) == 4 and rows[hits(rows)[-1] - rows[0]["f"]]["floor"][3] < .8
                prefix = "v9"
            else:
                ok = (len(hits(rows)) >= 3 and rows[-1]["action"] == "0x100345"
                      and rows[-1]["used"] == 67 and rows[-1]["pos"][1] > -1887)
                prefix = "v9"
            if not ok:
                raise ValueError(case)
            target = sq.RUN / f"{prefix}_{case}_f{len(pads)}_jp.m64"
            if target.exists():
                raise FileExistsError(target)
            j.save_m64(str(target), header, pads)
    with path.open("x") as out:
        json.dump(data, out)


def support_bounds(total):
    """Necessary horizontal dot product and top-plane upper bound, see report."""
    r = total / math.sqrt(2)
    return (500 * r * (r - .01415) / math.sqrt(1 - r*r),
            307 * math.hypot(1, r + .01415) - 154 + 6)


def analyse(path):
    import torch

    data = json.loads(path.read_text())
    print(torch.cuda.get_device_name())
    rows = data["track_lip"]
    # Project the third kick tick's four quarter-steps onto the Track lip.
    previous, before = [r for r in rows if r["f"] in (3521, 3522)]
    # Constant stick and face yaw above the drag threshold give constant
    # horizontal acceleration. Vertical velocity here is before gravity.
    velocity = 2 * torch.tensor(before["vel"], device="cuda") - torch.tensor(
        previous["vel"], device="cuda")
    velocity[1] = before["vel"][1]
    quarters = torch.arange(1, 5, device="cuda")[:, None]
    points = (torch.tensor(before["pos"], device="cuda")
              + quarters * velocity / 4)
    print("horizontal quarters", points[:, [0, 2]].tolist())
    # Solve the necessary height condition at the first quarter inside
    # the lip, assuming the same approach before encountering the Track.
    point = points[points[:, 2].int() >= -306][0]
    phases = [r for r in rows if 3518 <= r["f"] <= 3525]
    top = torch.tensor([int(r["track"][1] + 205) for r in phases], device="cuda")
    waits = torch.arange(5, 13, device="cuda")
    print("height-compatible extra waits", waits[(point[1] <= top) &
          (point[1].int() >= top - 78)].tolist())
    print("support bounds", support_bounds(.839))
    x_grid = torch.arange(-2164, -1723, device="cuda")[None, :, None]
    z = torch.arange(-306, -293, device="cuda")[None, None, :]
    for case, (movie, *_) in CASES.items():
        if movie != TRACK:
            continue
        series = data[case]
        raw = torch.tensor([r["normal"] for r in series], device="cuda")
        d = torch.tensor([r["rider"] for r in series[:-1]], device="cuda") - torch.tensor(
            sq.PIVOT, device="cuda")
        d[:, 1] = 500
        d[torch.tensor([r["platform"] != 84 for r in series[:-1]], device="cuda")] = torch.tensor(
            [0., 500., 0.], device="cuda")
        target = d / d.norm(dim=1, keepdim=True)
        err = (raw[:-1] + (target - raw[:-1]).clamp(-.01, .01) - raw[1:]).abs().max()
        print(case, "max normal error", err.item())
        if err > 1e-6:
            raise ValueError(case)
        phases = [r for r in series if 3518 <= r["f"] <= 3525]
        normals = torch.tensor([r["normal"] for r in phases], device="cuda")
        top = torch.tensor([int(r["track"][1] + 205) for r in phases], device="cuda")[:, None, None]
        gap, valid = sq.track_gap(normals, x_grid, z, top)
        print(case, "gentle entries", (valid & (gap >= 10.1) & (gap <= 150)).sum((1, 2)).tolist())
    # Reconstruct the original synthetic release domain using actual Track phases.
    phases = [r for r in rows if 3518 <= r["f"] <= 3526]
    states = [p for i in range(8) for p in sq.lip_slice(phases[i:i+2], "cuda")]
    a, _, b, x, _, _ = torch.tensor(states, device="cuda").T
    total = a.abs() + b
    print("release rows", len(states), "min sum", total.min().item(),
          "below .839", (total < .839).sum().item(),
          "max signed x", ((x + 1945) * a.sign()).max().item())

    # Finer grid of *post-update* normals for a kick with two off-rider
    # updates. This tests geometry only. No controller or RAM manipulation.
    grid = torch.cartesian_prod(*(torch.arange(lo, hi + 1, device="cuda")
                                  for lo, hi in ((-39, 39), (70, 100), (40, 60))))
    grid = grid[grid[:, 0].abs() + grid[:, 2] <= 79] / 100
    print("post-update normals", len(grid))
    for phase in phases[:8]:
        height = int(phase["track"][1] + 205)
        count = torch.zeros((), device="cuda", dtype=torch.long)
        for n in grid.split(1500):
            g, v = sq.track_gap(n, x_grid, z, height)
            relax = n + .01 * (torch.tensor([0., 1., 0.], device="cuda") - n).sign()
            h, w = sq.track_gap(relax, x_grid + 8, z, height + 6, height)
            count += (v & w & (g >= 10.1) & (g <= 150) & (h > 160)).sum()
        print("local stationary releases", phase["f"], count.item())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "analyse"))
    parser.add_argument("path", type=Path)
    parser.add_argument("--export", nargs="+", choices=("track_lip", "cross", "early", "angled", "west_lip_overlap", "west_corner_gap78", "slope", "bully_pole"), default=[])
    args = parser.parse_args()
    if args.mode == "capture":
        capture(args.path, args.export)
    elif args.export:
        parser.error("only capture can export")
    else:
        analyse(args.path)
