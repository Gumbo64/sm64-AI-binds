"""SL shell inverse controls and US replay telemetry. Frame F follows input F-1."""

import argparse
import json
from pathlib import Path


def trace(rom, movie, start, end, out, coast=None, guide=None, bank=None, hop=None):
    from sl_moneybag_trace import BAG, COIN, POOL, geometry, jc

    gen = jc.SM64GameGenerator.new(rom.read_bytes())
    game = gen.create_game()
    state = jc.FastState(game, jc.US)
    base = state.base
    pads = jc.load_m64(movie)[1]
    if guide:
        if len(pads) != 101628:
            raise ValueError("expected k42 prefix")
        pads.extend(jc.load_m64(guide)[1][101650:])
    if not 1 <= start <= len(pads) or end < start:
        raise ValueError("invalid trace range")
    if end > len(pads):
        raise ValueError("movie too short")
    if bank:
        report_variants(gen, pads, bank)
    rows = []
    for frame, pad in enumerate(pads[:end], 1):
        if hop and str(frame) in hop:
            pad = jc.GamePad(pad.button, *hop[str(frame)])
        if coast and frame > coast:
            pad = jc.GamePad(pad.button, 0, 0)
        game.step_game(pad)
        if frame < start:
            continue
        if frame == start:
            tables = geometry(base)
        bags, coins = {}, {}
        if state.level == 10:
            for slot in range(240):
                a = POOL + slot * jc.OBJECT_SIZE
                if not jc.read_i16(base, a + jc.OBJ_activeFlags):
                    continue
                behavior = jc.read_u32(base, a + jc.OBJ_behavior)
                if behavior not in (BAG, COIN):
                    continue
                obj = {
                    "pos": [jc.read_f32(base, a + jc.OBJ_oPosX + j) for j in (0, 4, 8)],
                    "vy": jc.read_f32(base, a + jc.OBJ_oVelY),
                    "action": jc.read_i32(base, a + jc.OBJ_oAction),
                    "timer": jc.read_i32(base, a + jc.OBJ_oTimer),
                }
                if behavior == BAG:
                    bags[slot] = dict(obj, hop=jc.read_i32(base, a + 0xF4))
                else:
                    coins[slot] = dict(
                        obj,
                        parent=(jc.read_u32(base, a + jc.OBJ_parentObj) - POOL)
                        // jc.OBJECT_SIZE,
                    )
        m = jc.US["gMarioStates"]
        rows.append(
            {
                "f": frame,
                "pos": state.pos,
                "vel": state.vel,
                "fv": state.fvel,
                "yaw": state.yaw,
                "cam": state.lakitu_yaw,
                "action": state.action,
                "intended": jc.read_i16(base, m + 0x24),
                "mag": jc.read_f32(base, m + 0x20),
                "pad": [pad.button, pad.stick_x, pad.stick_y],
                "rng": state.rng,
                "cf": state.camera_selection_flags,
                "level": state.level,
                "area": state.area,
                "stars": state.stars,
                "count": state.coins,
                "bags": bags,
                "coins": coins,
            }
        )
    out.write_text(json.dumps(dict(rows=rows, **tables)))
    for key, n in [("count", 88), ("count", 100), ("stars", 90), ("stars", 91)]:
        print(key, n, next((r["f"] for r in rows if r[key] >= n), None))
    print("end", rows[-1]["count"], "cf", sorted({r["cf"] for r in rows}))


def signed(yaw):
    return (yaw + 32768) % 65536 - 32768


class Shell:
    """US meadow plane, no walls, wind, water or non-shell transitions."""

    def __init__(self, data, device):
        import torch

        self.sine = torch.tensor(data["sine"], device=device)
        self.atan = torch.tensor(data["atan"], device=device)
        self.plane = next(
            p
            for v, p in data["floors"]
            if v == [-1217, 1119, -3205, -1599, 1244, -5055, -4965, 1024, -2303]
        )

    def stick(self, x, y, cam, yaw):
        import torch
        from sl_moneybag_gpu_screen import angle

        def dz(v):
            return torch.where(v.abs() < 8, 0, v - v.sign() * 6).float()

        x, y = dz(x), dz(y)
        mag = (x * x + y * y).sqrt()
        scale = 64 / mag.clamp_min(64)
        target = cam + angle(x * scale, -y * scale, self.atan)
        return signed(torch.where(mag > 0, target, yaw)), (
            mag.clamp_max(64) / 64
        ).square()

    def height(self, x, z):
        nx, ny, nz, offset = self.plane
        # CUDA float division can differ by one ULP from the WASM floor.
        return (-(x.trunc() * nx + z.trunc() * nz + offset).double() / ny).float()

    def step(self, state, intended, power, pressed, held):
        import torch

        w = torch.where
        x, y, z, speed, yaw, vy, airborne = state
        jump = ~airborne & pressed
        air = airborne | jump
        dy = signed(intended - yaw)
        yaw = signed(yaw + w(air, 0, dy.clamp(-2048, 2048)))
        ground = speed + w(
            speed <= (64 * power).clamp_min(24), 1.1 - speed.clamp_min(0) / 58, -1.0
        )
        idx = (dy & 65535) >> 4
        drift = speed.sign() * (speed.abs() - 0.35).clamp_min(0)
        drift = drift + power * self.sine[idx + 1024] * 1.5
        drift = w(drift > 32, drift - 1, w(drift < -16, drift + 2, drift))
        side = w(air, power * self.sine[idx] * 10, 0.0)
        vy = w(jump, 42 + speed * 0.25, w(air, vy, 0.0))
        speed = w(air, drift, ground.clamp_max(64))
        idx = (yaw & 65535) >> 4
        sn, cs = self.sine[idx], self.sine[idx + 1024]
        vx, vz = speed * sn + side * cs, speed * cs - side * sn
        scale = w(air, 1.0, self.plane[1]) * 0.25
        for _ in range(4):
            x = x + vx * scale
            z = z + vz * scale
            floor = self.height(x, z)
            y = w(air, y + vy * 0.25, floor)
            landed = air & (y <= floor)
            air = air & ~landed
            y = w(air, y, floor)
            scale = w(landed, 0.0, scale)
        vy = w(
            airborne | jump,
            w(~held & (vy > 20), vy * 0.25, (vy - 4).clamp_min(-75)),
            0.0,
        )
        return (x, y, z, speed, yaw, vy, air), vx, vz


def unpack(rows, device):
    import torch

    def col(key):
        return torch.tensor([r[key] for r in rows], device=device)

    return (
        *col("pos").T,
        col("fv"),
        col("yaw"),
        col("vel")[:, 1],
        col("action") != 0x20810446,
    )


def audit(data, device):
    import torch

    model = Shell(data, device)
    rows = data["rows"]
    if any(r["action"] not in (0x20810446, 0x0281089A) for r in rows):
        raise ValueError("expected riding shell ground or jump")
    before, after = rows[:-1], rows[1:]
    state = unpack(before, device)
    buttons, x, y = torch.tensor([r["pad"] for r in after], device=device).T
    cam = torch.tensor([r["cam"] for r in before], device=device)
    intent, power = model.stick(x, y, cam, state[4])
    held = buttons & 32768 != 0
    pressed = held & torch.tensor(
        [not r["pad"][0] & 32768 for r in before], device=device
    )
    result, vx, vz = model.step(state, intent, power, pressed, held)
    expected = unpack(after, device)
    actual = (*result, vx, vz, intent, power)
    expected = (
        *expected,
        *torch.tensor([r["vel"] for r in after], device=device).T[::2],
        torch.tensor([r["intended"] for r in after], device=device),
        torch.tensor([r["mag"] / 32 for r in after], device=device),
    )
    mismatches = 0
    for name, a, b in zip(
        ["x", "y", "z", "fv", "yaw", "vy", "air", "vx", "vz", "intent", "power"],
        actual,
        expected,
    ):
        if a.is_floating_point():
            a, b = a.contiguous().view(torch.int32), b.contiguous().view(torch.int32)
        bad = (a != b).nonzero().flatten().tolist()
        mismatches += len(bad)
        if bad:
            print(
                name,
                len(bad),
                [(after[i]["f"], a[i].item(), b[i].item()) for i in bad[:3]],
            )

    if mismatches:
        raise ValueError(f"{mismatches} unequal fields")
    print(len(after), "steps match")


CUTS = (6, 11, 14, 19, 29)


def coverage(data, coast, start, end, device):
    """Fixed six-arc steering map. One pickup per tick, oldest coin first."""
    import torch

    model = Shell(data, device)
    rows = {r["f"]: r for r in data["rows"]}
    free = {r["f"]: r for r in coast["rows"]}
    root = rows[start]
    if root != free[start] or root["count"] != 58:
        raise ValueError("expected matching v132 observations at 58 coins")
    slots = sorted(root["coins"], key=lambda s: -root["coins"][s]["timer"])
    # Sample the offset of the intended tangent in six consecutive arcs.
    axis = torch.arange(-512, 513, 128, device=device)
    offsets = torch.cartesian_prod(
        axis + 1152, axis + 384, axis + 768, axis, axis * 2 + 1536, axis * 2 + 1536
    )
    state = tuple(t.expand(len(offsets)) for t in unpack([root], device))
    collected = torch.zeros((len(offsets), len(slots)), dtype=torch.bool, device=device)
    priority = torch.arange(len(slots), 0, -1, device=device)
    hit = torch.full_like(offsets[:, 0], end + 1)
    no_jump = torch.zeros_like(hit, dtype=torch.bool)
    for f in range(start, end):
        x, y, z = state[:3]
        cloud = free[f]["coins"] | rows[f]["coins"]
        cx, cy, cz = torch.tensor(
            [cloud[s]["pos"] if s in cloud else [1e5] * 3 for s in slots], device=device
        ).T
        inside = (x[:, None] - cx).square() + (z[:, None] - cz).square() < 137**2
        dy = cy - y[:, None]
        reach = inside & (dy >= -64) & (dy <= 160) & ~collected
        score, idx = (reach * priority).max(1)
        collected.scatter_(
            1, idx[:, None], (score > 0)[:, None] | collected.gather(1, idx[:, None])
        )
        hit = torch.where(
            (collected.sum(1) + root["count"] >= 88) & (hit > end), f + 1, hit
        )
        target = rows[f + 1]["yaw"] + offsets[:, sum(f - start >= cut for cut in CUTS)]
        state, _, _ = model.step(state, target, torch.ones_like(x), no_jump, no_jump)
    count = collected.sum(1) + root["count"]
    ranking = (hit * 100 - count).argsort(stable=True)
    print("lanes", len(offsets), "max", count.max().item())
    return [
        {
            "start": start,
            "end": end,
            "offsets": offsets[i].tolist(),
            "estimate": count[i].item(),
            "hit": hit[i].item(),
        }
        for i in ranking[:10].tolist()
    ]


def steer(rom, movie, data, plan, out):
    import math

    from sl_moneybag_trace import jc

    gen = jc.SM64GameGenerator.new(rom.read_bytes())
    game = gen.create_game()
    state = jc.FastState(game, jc.US)
    hdr, pads = jc.load_m64(movie)
    rows = {r["f"]: r for r in data["rows"]}
    start = plan["start"]
    arcs = plan["offsets"]
    if out.exists():
        raise FileExistsError(out)
    if len(arcs) != len(CUTS) + 1 or not start < plan["end"] <= len(pads):
        raise ValueError("invalid plan")
    for p in pads[:start]:
        game.step_game(p)
    if state.rng != rows[start]["rng"] or not state.camera_selection_flags & 4:
        raise ValueError("unexpected RNG or camera mode")
    if list(state.pos) != rows[start]["pos"]:
        raise ValueError("trace mismatch")
    if state.coins != 58 or state.stars != 89 or state.level != 10:
        raise ValueError("unexpected root")
    for f in range(start, plan["end"]):
        t = f - start
        arc = sum(t >= cut for cut in CUTS)
        goal = rows[f + 1]["yaw"] + arcs[arc]
        angle = (goal - state.lakitu_yaw) * math.tau / 65536

        def raw(v):
            n = round(v * 110)
            return n + 6 if n > 0 else n - 6 if n < 0 else 0

        pad = jc.GamePad(pads[f].button, raw(math.sin(angle)), raw(-math.cos(angle)))
        pads[f] = pad
        game.step_game(pad)
        if not state.camera_selection_flags & 4:
            raise ValueError("camera mode changed")
        print(
            f + 1,
            state.coins,
            *map(round, state.pos),
            state.yaw,
            signed(state.yaw - goal),
        )
        if state.coins >= 88:
            jc.save_m64(out, hdr, pads[: f + 1], rom="us")
            return
    raise ValueError("live replay missed 88c")


def report_variants(gen, pads, bank):
    """Replay every retained 0f stick-only diagnostic, never write a movie."""
    from sl_moneybag_trace import jc, observe
    from sl_pop_cadence_diff import spacing

    g = gen.create_game()
    s = jc.FastState(g, jc.US)
    start = bank["f_start"]
    for p in pads[:start]:
        g.step_game(p)
    snap = jc.dump_mutable(gen, g)
    for site in bank["sites"]:
        for option in site["options"]:
            jc.restore_mutable(gen, g, snap)
            i = option["start_frame"]
            edits = option["new_pads"]
            if not start <= i <= 101628 - len(edits) or any(
                b != pads[i + j].button for j, (b, _, _) in enumerate(edits)
            ):
                raise ValueError("expected pre-pop stick-only bank")
            span = pads[start:101628]
            span[i - start : i - start + len(edits)] = [jc.GamePad(*e) for e in edits]
            for p in span:
                g.step_game(p)
            if s.rng != option["end_rng"] or not s.camera_selection_flags & 4:
                raise ValueError("bank mismatch")
            bags = observe(s.base)[0]
            phases = {
                (jc.read_i32(s.base, a + 0xF4), jc.read_f32(s.base, a + jc.OBJ_oVelY))
                for a in bags
            }
            for p in pads[101628:101789]:
                g.step_game(p)
            print(
                i,
                option["label"],
                len(bags),
                spacing(bags.values())["rms_xz"],
                len(phases),
                s.coins,
                s.camera_selection_flags,
            )


def hops(data, device):
    """Project predicted stack displacement onto locked forward and strafe axes.
    One lane per lookahead. Freeze camera and bag observations for the GPU only.
    """
    import torch

    model = Shell(data, device)
    rows = {r["f"]: r for r in data["rows"]}
    horizon = torch.arange(1, 13, device=device)
    state = tuple(t.expand_as(horizon) for t in unpack([rows[101628]], device))
    contacts = torch.zeros_like(horizon)
    controls = {}
    for f in range(101629, 101679):
        prev, r = rows[f - 1], rows[f]
        buttons, sx, sy = r["pad"]
        x, y, z, speed, yaw, _, air = state
        hold = torch.full_like(air, bool(buttons & 32768))
        pressed = hold & (prev["pad"][0] & 32768 == 0)
        bags = torch.tensor(
            [b["pos"] for b in r["bags"].values() if b["action"] == 2], device=device
        )
        if r["action"] == 0x281089A or prev["action"] == 0x281089A:
            # Constant acceleration over h ticks: sum(v0+i*a)=h*v0+h*(h+1)*a/2.
            target = torch.stack(
                [
                    torch.tensor(
                        [
                            b["pos"]
                            for b in rows[f - 1 + h]["bags"].values()
                            if b["action"] == 2
                        ]
                    )
                    .median(0)
                    .values
                    for h in range(1, 13)
                ]
            ).to(device)
            dx, dz = target[:, 0] - x, target[:, 2] - z
            idx = (yaw & 65535) >> 4
            sn, cs = model.sine[idx], model.sine[idx + 1024]
            forward = (
                2 * ((dx * sn + dz * cs) / horizon - speed) / (horizon + 1) + 0.35
            ) / 1.5
            side = (dx * cs - dz * sn) / (10 * horizon)
            power = (forward.square() + side.square()).sqrt().clamp_max(1)
            angle = (yaw - prev["cam"]) * (3.141592653589793 / 32768) + torch.atan2(
                side, forward
            )

            def raw(v, power=power):
                n = (v * 64 * power.sqrt()).round().long()
                return n + n.sign() * 6

            sx, sy = raw(angle.sin()), raw(-angle.cos())
            controls[f] = torch.stack([sx, sy], 1)
        else:
            sx, sy = torch.full_like(yaw, sx), torch.full_like(yaw, sy)
        intent, power = model.stick(sx, sy, prev["cam"], yaw)
        state, _, _ = model.step(state, intent, power, pressed, hold)
        x, y, z = state[:3]
        bx, by, bz = bags.T
        dy = by - y[:, None]
        contacts += (
            ((x[:, None] - bx).square() + (z[:, None] - bz).square() < 157**2)
            & (dy >= -60)
            & (dy <= 160)
        ).sum(1)
    print("bag-frame overlaps by lookahead", contacts.tolist())
    lane = contacts.argmax().item()
    return {f: p[lane].tolist() for f, p in controls.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    capture = sub.add_parser("trace", help="US WASM observations after each input")
    capture.add_argument("rom", type=Path)
    capture.add_argument("movie", type=Path)
    capture.add_argument("start", type=int)
    capture.add_argument("end", type=int)
    capture.add_argument("out", type=Path)
    capture.add_argument(
        "--coast", type=int, help="neutralize sticks after F for coin tracks"
    )
    capture.add_argument(
        "--guide", type=Path, help="continue k42 seed with WR from 101650"
    )
    capture.add_argument("--bank", type=Path, help="report midlevel-0f stick variants")
    capture.add_argument("--hop", type=Path, help="play inverse air controls")
    check = sub.add_parser("audit", help="compare every one-step prediction with WASM")
    check.add_argument("start", type=int)
    check.add_argument("end", type=int)
    air = sub.add_parser("hop", help="GPU inverse station keeping")
    sweep = sub.add_parser("sweep", help="GPU six-arc coverage at f101741 on v132")
    for cmd in (check, air, sweep):
        cmd.add_argument("data", type=Path)
        cmd.add_argument("--device", default="cuda")
    sweep.add_argument("coast", type=Path)
    for cmd in (air, sweep):
        cmd.add_argument("out", type=Path)
    play = sub.add_parser("play", help="realize one sweep in WASM, export at first 88c")
    for key in ("rom", "movie", "data", "plans", "out"):
        play.add_argument(key, type=Path)
    play.add_argument("--index", type=int, default=0)
    args = parser.parse_args()

    def read(path):
        return json.loads(path.read_text()) if path else None

    if args.command == "trace":
        trace(
            args.rom,
            args.movie,
            args.start,
            args.end,
            args.out,
            args.coast,
            args.guide,
            read(args.bank),
            read(args.hop),
        )
        return
    data = read(args.data)
    if args.command == "audit":
        rows = [r for r in data["rows"] if args.start <= r["f"] <= args.end]
        if args.start >= args.end or [r["f"] for r in rows] != list(
            range(args.start, args.end + 1)
        ):
            parser.error("missing trace steps")
        audit(dict(data, rows=rows), args.device)
    elif args.command == "hop":
        args.out.write_text(json.dumps(hops(data, args.device)))
    elif args.command == "sweep":
        plans = coverage(data, read(args.coast), 101741, 101792, args.device)
        print(plans)
        args.out.write_text(json.dumps(plans))
    else:
        steer(args.rom, args.movie, data, read(args.plans)[args.index], args.out)


if __name__ == "__main__":
    main()
