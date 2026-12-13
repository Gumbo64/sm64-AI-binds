"""SL shell inverse controls and US replay telemetry. Frame F follows input F-1."""

import argparse
import json
from pathlib import Path


# US headless behaviour pointers. Keep enemy drops separate from Moneybag coins.
YELLOW, RED, SPINDRIFT = 0x7F7AD0, 0x7FB210, 0x7F84C0


def scatter_margin(origin_x, burst_frame, red_frame, delay=4, mario_speed=65):
    """Optimistic X overlap in units, assuming a normal shell crossing.

    A coin first seen at burst_frame has moved once. The collision for
    red_frame + delay uses the preceding state. Ignore drag, Z and height.
    Each contact allows 37 (Mario) + 100 (coin) units of horizontal slack.
    """
    steps = red_frame + delay - burst_frame
    if delay < 1 or steps < 0 or mario_speed < 0:
        raise ValueError("invalid pickup window")
    return origin_x + steps * 10 + delay * mario_speed + 2 * 137 - 4750


def intercept_budget(rows, red_frame=101935, extra=420):
    """Conditional reach for the observed burst origin and normal coin drag.

    Project each leg onto its centerline. A red contact offset contributes
    (incoming unit vector - outgoing unit vector) dot offset, so each red
    can shorten the sum by at most 137 times the norm of that difference.
    """
    from math import ceil, dist

    first = rows[0]
    if first["count"] != 88 or extra < 0:
        raise ValueError("expected 88c start and nonnegative extra displacement")
    for i, row in enumerate(rows[1:], 1):
        fresh = [o for o in row["approach"].values()
                 if o["behavior"] == YELLOW and o["timer"] == 1
                 and o["pos"][0] > 3000 and o["pos"][2] < -4000]
        if len(fresh) == 3:
            break
    else:
        raise ValueError("missing eastern burst")
    enemies = [o for o in rows[i - 1]["approach"].values()
               if o["behavior"] == SPINDRIFT and o["pos"][0] > 3000 and o["pos"][2] < -4000]
    enemy, = enemies
    origin = enemy["pos"][::2]
    centers = [first["pos"][::2], (-529, -5329), (416, -4522), origin]
    lengths = [dist(a, b) for a, b in zip(centers, centers[1:])]
    unit = [((b[0] - a[0]) / d, (b[1] - a[1]) / d)
            for a, b, d in zip(centers, centers[1:], lengths)]
    lower = sum(lengths) - 137 * sum(dist(a, b) for a, b in zip(unit, unit[1:])) - 127
    travel = [dist(a["pos"][::2], b["pos"][::2]) for a, b in zip(rows[:i-1], rows[1:i])]
    earliest = first["f"] + max(0, ceil((lower - extra) / 64)) + 1
    # Relax the two-axis drag to a scalar envelope for speed <= 10.
    speed, reach = 10.0, 0.0
    for _ in range(max(0, red_frame + 4 - earliest)):
        speed -= 0.0007 * speed ** 2
        reach += speed
    return dict(burst=row["f"], observed=sum(travel), lower=lower,
                excess=sum(max(0, d - 64) for d in travel), earliest=earliest,
                reach=reach, margin=origin[0] + reach + 4 * 65 + 274 - 4750)


def nearest_yellow_xz(pos, approach, coins):
    """Horizontal distance only. Overlap still requires height and tangibility."""
    from math import dist

    drops = (o for o in approach.values() if o["behavior"] == YELLOW)
    distances = (dist(pos[::2], o["pos"][::2]) for o in (*drops, *coins.values()))
    return min(distances, default=None)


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
        bags, coins, approach = {}, {}, {}
        if state.level == 10:
            for slot in range(240):
                a = POOL + slot * jc.OBJECT_SIZE
                if not jc.read_i16(base, a + jc.OBJ_activeFlags):
                    continue
                behavior = jc.read_u32(base, a + jc.OBJ_behavior)
                if behavior not in (BAG, COIN, YELLOW, RED, SPINDRIFT):
                    continue
                obj = {
                    "pos": [jc.read_f32(base, a + jc.OBJ_oPosX + j) for j in (0, 4, 8)],
                    "vel": [jc.read_f32(base, a + jc.OBJ_oVelY + j) for j in (-4, 0, 4)],
                    "vy": jc.read_f32(base, a + jc.OBJ_oVelY),
                    "action": jc.read_i32(base, a + jc.OBJ_oAction),
                    "timer": jc.read_i32(base, a + jc.OBJ_oTimer),
                }
                if behavior == BAG:
                    bags[slot] = dict(obj, hop=jc.read_i32(base, a + 0xF4))
                elif behavior != COIN:
                    approach[slot] = dict(obj, behavior=behavior)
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
                "approach": approach,
                "yellow_xz": nearest_yellow_xz(state.pos, approach, coins),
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


RED6_XZ = (-529, -5329)


def exit_key(frame, coins, deadline=101813):
    """Exactly 93 allows three reds and one yellow. Rank misses for diagnosis."""
    return coins != 93, frame > deadline, abs(coins - 93), frame


def exit_order(frame, coins, deadline=101813):
    """Stable lexicographic ordering on the device, matching live replay."""
    import torch

    order = torch.arange(len(frame), device=frame.device)
    for field in reversed(exit_key(frame, coins, deadline)):
        order = order[field[order].long().argsort(stable=True)]
    return order


def meadow_tracks(rows, free, start, end):
    """Follow root coins through coasting and later bursts through the guide.

    A freed slot can be reused. Only extend an original track with coast
    samples while the same object has been continuously present.
    """
    tracks = {}
    root = rows[start]["coins"]
    remaining = set(root)
    live = {}
    for frame in range(start, end):
        coins = rows[frame]["coins"]
        live = {slot: live.get(slot, (frame, slot)) for slot in coins}
        remaining.intersection_update(free[frame]["coins"])
        for slot in remaining:
            tracks.setdefault((start, slot), {})[frame] = free[frame]["coins"][slot]["pos"]
        for slot, key in live.items():
            tracks.setdefault(key, {})[frame] = coins[slot]["pos"]
    return [tracks[key] for key in sorted(
        tracks, key=lambda k: (k[0], -root[k[1]]["timer"] if k[0] == start else 0, k[1])
    )]


def coverage(
    data, coast, start, end, device, turns=False, tangent=None, aim=None,
    deadline=101813, meadow=False,
):
    """Fixed six-arc steering map. One pickup per tick, oldest coin first."""
    import torch

    if end - start < 6 or (tangent is not None and (turns or tangent <= 0)):
        raise ValueError("invalid sweep range or grid")
    if aim is not None and (not (turns or tangent) or not start + 6 <= aim < end):
        raise ValueError("Red 6 requires steering arcs followed by an approach")
    model = Shell(data, device)
    rows = {r["f"]: r for r in data["rows"]}
    free = {r["f"]: r for r in coast["rows"]}
    root = rows[start]
    if root != free[start] or (not turns and tangent is None and root["count"] != 58):
        raise ValueError("inconsistent sweep root")
    slots = sorted(root["coins"], key=lambda s: -root["coins"][s]["timer"])
    tracks = meadow_tracks(rows, free, start, end) if meadow else None
    width = len(tracks) if meadow else len(slots)
    if not width:
        raise ValueError("no coin tracks in sweep")
    cuts = CUTS
    if turns:
        axis = torch.arange(-2048, 2049, 512, device=device)
        offsets = torch.cartesian_prod(*([axis] * 6))
        cuts = [round(((aim or end) - start) * i / 6) for i in range(1, 6)]
    elif tangent is not None:
        if meadow and aim is not None:
            cuts = [round((aim - start) * i / 6) for i in range(1, 6)]
        axis = torch.arange(-4, 5, device=device) * tangent
        offsets = torch.cartesian_prod(*([axis] * 6))
    else:
        axis = torch.arange(-512, 513, 128, device=device)
        offsets = torch.cartesian_prod(
            axis + 1152, axis + 384, axis + 768, axis, axis * 2 + 1536, axis * 2 + 1536
        )
    state = tuple(t.expand(len(offsets)) for t in unpack([root], device))
    collected = torch.zeros((len(offsets), width), dtype=torch.bool, device=device)
    priority = torch.arange(width, 0, -1, device=device)
    hit = torch.full_like(offsets[:, 0], end + 1)
    arrival = torch.full_like(hit, -1)
    no_jump = torch.zeros_like(hit, dtype=torch.bool)
    for f in range(start, end):
        x, y, z = state[:3]
        if aim is not None:
            dx, dz = RED6_XZ[0] - x, RED6_XZ[1] - z
            contact = (dx.square() + dz.square() < 137**2) & (hit > end)
            arrival = torch.where(contact, collected.sum(1) + root["count"], arrival)
            hit = torch.where(contact, f + 1, hit)
        if meadow:
            positions = [track.get(f, [1e5] * 3) for track in tracks]
        else:
            cloud = free[f]["coins"] | rows[f]["coins"]
            positions = [cloud[s]["pos"] if s in cloud else [1e5] * 3 for s in slots]
        cx, cy, cz = torch.tensor(positions, device=device).T
        inside = (x[:, None] - cx).square() + (z[:, None] - cz).square() < 137**2
        dy = cy - y[:, None]
        reach = inside & (dy >= -64) & (dy <= 160) & ~collected
        score, idx = (reach * priority).max(1)
        collected.scatter_(
            1, idx[:, None], (score > 0)[:, None] | collected.gather(1, idx[:, None])
        )
        if aim is None:
            hit = torch.where(
                (collected.sum(1) + root["count"] >= 88) & (hit > end), f + 1, hit
            )
        heading = state[4] if turns else rows[f + 1]["yaw"]
        target = heading + offsets[:, sum(f - start >= cut for cut in cuts)]
        if aim is not None and f >= aim:
            from sl_moneybag_gpu_screen import angle

            target = angle(dx, dz, model.atan)
        state, _, _ = model.step(state, target, torch.ones_like(x), no_jump, no_jump)
    count = collected.sum(1) + root["count"]
    if aim is not None:
        count = arrival
        ranking = exit_order(hit, count, deadline)
        timely = count[(hit <= deadline) & (count >= 0)]
        print("best by deadline", timely.max().item() if timely.numel() else None)
    else:
        ranking = (hit * 100 - count).argsort(stable=True)
    print("lanes", len(offsets), "max", count.max().item())
    limit = 64 if turns or tangent else 10
    plans = []
    for i in ranking[:limit].tolist():
        plan = dict(start=start, end=end, estimate=count[i].item(), hit=hit[i].item())
        if aim is not None:
            plan["aim"] = aim
            plan["deadline"] = deadline
        if turns:
            plan.update(cuts=cuts, rates=offsets[i].tolist())
        else:
            plan.update(cuts=cuts, offsets=offsets[i].tolist())
        plans.append(plan)
    return plans


def steering_goal(plan, frame, live_yaw, reference_yaw):
    arc = sum(frame - plan["start"] >= cut for cut in plan.get("cuts", CUTS))
    if "rates" in plan:
        return live_yaw + plan["rates"][arc]
    return reference_yaw + plan["offsets"][arc]


def red6_slot(row):
    matches = [
        int(slot) for slot, obj in row["approach"].items()
        if obj["behavior"] == RED and tuple(obj["pos"][::2]) == RED6_XZ
    ]
    if len(matches) != 1:
        raise ValueError("expected one Red 6 at the sweep root")
    return matches[0]


def steer(rom, movie, data, plans, out):
    import math

    from sl_moneybag_trace import jc

    gen = jc.SM64GameGenerator.new(rom.read_bytes())
    game = gen.create_game()
    state = jc.FastState(game, jc.US)
    hdr, pads = jc.load_m64(movie)
    rows = {r["f"]: r for r in data["rows"]}
    if not plans:
        raise ValueError("empty plan list")
    start = plans[0]["start"]
    if out.exists():
        raise FileExistsError(out)
    for p in pads[:start]:
        game.step_game(p)
    if state.rng != rows[start]["rng"] or not state.camera_selection_flags & 4:
        raise ValueError("unexpected RNG or camera mode")
    if list(state.pos) != rows[start]["pos"]:
        raise ValueError("trace mismatch")
    if state.coins != rows[start]["count"] or state.stars != 89 or state.level != 10:
        raise ValueError("unexpected root")
    snap = jc.dump_mutable(gen, game)
    best = None
    if "aim" in plans[0]:
        from sl_moneybag_trace import POOL

        red = POOL + red6_slot(rows[start]) * jc.OBJECT_SIZE
        best_key = None

    def raw(v):
        n = round(v * 110)
        return n + 6 if n > 0 else n - 6 if n < 0 else 0

    for i, plan in enumerate(plans):
        jc.restore_mutable(gen, game, snap)
        arcs = plan.get("offsets", plan.get("rates"))
        if (
            plan["start"] != start
            or ("aim" in plan) != ("aim" in plans[0])
            or not arcs
            or len(arcs) != len(CUTS) + 1
            or not start < plan["end"] <= len(pads)
        ):
            raise ValueError("invalid plan")
        for f in range(start, plan["end"]):
            goal = steering_goal(plan, f, state.yaw, rows[f + 1]["yaw"])
            if "aim" in plan and f >= plan["aim"]:
                x, _, z = state.pos
                goal = round(math.atan2(RED6_XZ[0] - x, RED6_XZ[1] - z) * 65536 / math.tau)
            angle = (goal - state.lakitu_yaw) * math.tau / 65536

            pad = jc.GamePad(pads[f].button, raw(math.sin(angle)), raw(-math.cos(angle)))
            if "aim" in plan:
                pad = jc.GamePad(pad.button & ~0x8000, pad.stick_x, pad.stick_y)
                before = state.coins
            pads[f] = pad
            game.step_game(pad)
            if not state.camera_selection_flags & 4:
                raise ValueError("camera mode changed")
            if len(plans) == 1:
                print(f + 1, state.coins, *map(round, state.pos), state.yaw,
                      signed(state.yaw - goal))
            if "aim" in plan:
                if (jc.read_i16(state.base, red + jc.OBJ_activeFlags)
                        and jc.read_u32(state.base, red + jc.OBJ_behavior) == RED):
                    continue
                if state.coins == before + 2:
                    key = exit_key(f + 1, before, plan.get("deadline", 101813))
                    print("red6", i, f + 1, before, state.coins, state.camera_selection_flags)
                    if best_key is None or key < best_key:
                        best_key, best = key, pads[:f + 1]
                break
            if state.coins >= 88:
                if best is None or f + 1 < len(best):
                    best = pads[:f + 1]
                break
        print("plan", i, "frame", f + 1, "coins", state.coins)
    if best is not None:
        jc.save_m64(out, hdr, best, rom="us")
        return
    raise ValueError("live replay missed the sweep goal")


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


def burst_signature(base, frame):
    """Identify fresh eastern drops by type, position and age before time stop."""
    from sl_moneybag_trace import jc, POOL

    drops = []
    for slot in range(jc.OBJECT_COUNT):
        a = POOL + slot * jc.OBJECT_SIZE
        if (jc.read_i16(base, a + jc.OBJ_activeFlags)
                and jc.read_u32(base, a + jc.OBJ_behavior) == YELLOW
                and jc.read_f32(base, a + jc.OBJ_oPosX) > 3000
                and jc.read_f32(base, a + jc.OBJ_oPosZ) < -4000):
            age = jc.read_i32(base, a + jc.OBJ_oTimer)
            if 1 <= age <= 32:
                vel = [jc.read_f32(base, a + jc.OBJ_oVelY + j) for j in (-4, 0, 4)]
                drops.append((frame + 1 - age, vel))
    return sorted(drops)


def pickup_bank(rom, movie, start, stop, out, guide=None, returning=False, merge=False, red6=False):
    """Measure midlevel-0f stick options on the actual pickup timeline."""
    import sys
    from sl_moneybag_trace import jc

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from midlevel_0f import generate_candidates_for_frame

    pads = jc.load_m64(movie)[1]
    if guide:
        pads[101714:] = jc.load_m64(guide)[1][101736:101812]
    end = 102397 if returning else 101790
    lower = 102275 if returning else 101590
    if red6:
        lower, end = 101628, 101850
    if merge:
        lower, end = 101786, 101950
        # Complete the diagnostic window even when a nudge delays the freeze.
        if len(pads) == 101932:
            pads.extend(jc.GamePad(0, 0, 0) for _ in range(end - len(pads)))
    if not lower <= start < stop < end or len(pads) < end:
        raise ValueError("expected k42 harvest range")
    raw = [(p.button, p.stick_x, p.stick_y) for p in pads]
    gen = jc.SM64GameGenerator.new(rom.read_bytes())
    game = gen.create_game()
    state = jc.FastState(game, jc.US)
    for pad in pads[:start]:
        game.step_game(pad)
    with out.open("x") as stream:
        for i in range(start, stop):
            snap = jc.dump_mutable(gen, game)
            for _, label, edits in generate_candidates_for_frame(
                raw, i, ("stick1", "wiggle2")
            ):
                jc.restore_mutable(gen, game, snap)
                span = pads[i:end]
                span[:len(edits)] = [jc.GamePad(*e) for e in edits]
                burst = None
                counts = {}
                hit = None
                previous = state.coins
                for frame, pad in enumerate(span, i + 1):
                    if red6:
                        before_pos = state.pos
                    game.step_game(pad)
                    if not state.camera_selection_flags & 4:
                        break
                    if red6:
                        if frame in (101678, 101714, 101741, 101786):
                            counts[frame] = state.coins
                        if state.coins == previous + 2 and hit is None:
                            x, _, z = before_pos
                            if (x - RED6_XZ[0])**2 + (z - RED6_XZ[1])**2 < 137**2:
                                hit = frame
                                counts[frame - 1] = previous
                                counts[frame] = state.coins
                        previous = state.coins
                        continue
                    if merge:
                        if frame == 101911:
                            burst = burst_signature(state.base, frame)
                        if state.coins != previous:
                            counts[frame] = state.coins
                            previous = state.coins
                        if state.coins >= 100 and hit is None:
                            hit = frame
                        continue
                    if frame in (101678, 101714, 101741, 101756, 101778, 101790):
                        counts[frame] = state.coins
                    if returning and frame in (102361, 102380, end):
                        counts[frame] = list(map(round, state.pos))
                    reached = state.stars >= 91 if returning else state.coins >= 88
                    if reached and hit is None:
                        hit = frame
                else:
                    row = dict(index=i, label=label, edits=edits, counts=counts, hit=hit)
                    if burst is not None:
                        row["burst"] = burst
                    print(json.dumps(row), file=stream)
            jc.restore_mutable(gen, game, snap)
            game.step_game(pads[i])
            stream.flush()


def direct_heading(frame, guide):
    """World yaw and buttons for the direct red route after the f101786 sweep."""
    for end, yaw in ((101801, 27300), (101823, 27600), (101830, 21000), (101837, 16384)):
        if frame <= end:
            return yaw, 0
    if frame <= 101884:
        row = guide[frame - (27 if frame <= 101870 else 28)]
        return row["intended"], row["pad"][0]
    # Brake in the air before red 8. Release A after the first braking tick.
    braking = 101911 <= frame <= 101924
    jump = frame <= 101890 or frame in (101911, 101928)
    return 17400 + 32768 * braking, 0x8000 if jump else 0


def intercept_heading(frame):
    """World yaw for the k42 hop, wind crossing and return arc."""
    for end, yaw in (
        (101831, 23900), (101833, 16500), (101850, 9900),
        (101865, 17400), (101879, 16700), (101900, 20700),
        (101917, 22900), (101928, 0), (101950, -16384),
    ):
        if 101808 <= frame <= end:
            jump = frame in (101811, 101855) or 101882 <= frame <= 101886
            return yaw, jump
    raise ValueError("outside intercept")


def intercept(rom, seed, skip, out):
    """Use skip's camera buttons unchanged through its final input."""
    import math
    from sl_moneybag_trace import jc

    hdr, pads = jc.load_m64(seed)
    guide = jc.load_m64(skip)[1]

    def raw(p):
        return p.button, p.stick_x, p.stick_y

    if (len(pads) != 101786 or len(guide) != 101932
            or any(raw(a) != raw(b) for a, b in zip(pads, guide))
            or raw(guide[101786]) != (0, -95, 58)):
        raise ValueError("expected k42 88c seed and 99c skip")
    if out.exists():
        raise FileExistsError(out)
    pads.append(jc.GamePad(0, -103, 58))
    pads.extend(guide[101787:101807])
    gen = jc.SM64GameGenerator.new(rom.read_bytes())
    game = gen.create_game()
    state = jc.FastState(game, jc.US)
    checks = {101786: 88, 101807: 93, 101836: 95, 101853: 97,
              101933: 97, 101934: 99}
    for frame in range(1, 101951):
        if frame > 101807:
            yaw, jump = intercept_heading(frame)
            angle = (yaw - state.lakitu_yaw) * math.tau / 65536
            buttons = guide[frame - 1].button & ~0x8000 if frame <= len(guide) else 0
            pads.append(jc.GamePad(buttons | (0x8000 if jump else 0),
                                   raw_stick(math.sin(angle)), raw_stick(-math.cos(angle))))
        game.step_game(pads[frame - 1])
        if frame >= 101786 and not state.camera_selection_flags & 4:
            raise ValueError(f"camera mode changed at {frame}")
        if frame in checks and (state.level, state.stars, state.coins) != (10, 89, checks[frame]):
            raise ValueError(f"unexpected intercept state at {frame}")
    jc.save_m64(out, hdr, pads, rom="us")


def exit_heading(frame):
    """Fixed timing diagnostic. Frames refer to the state after each input."""
    arcs = (
        (101805, 21800), (101826, 9970), (101844, 19000), (101857, 17400),
        (101882, 20800), (101911, 21600), (101922, 0), (101941, -16384),
        (101942, -15600), (101943, -14750), (101944, -12700), (101950, -17500),
    )
    for end, yaw in arcs:
        if 101804 <= frame <= end:
            return yaw, frame == 101830 or 101860 <= frame <= 101865
    raise ValueError("outside exit diagnostic")


def exit_probe(rom, sweep, guide, out):
    """Reproduce the early Red 6 and R+4 yellow with a 17-coin shortfall."""
    import math
    from sl_moneybag_trace import jc

    hdr, pads = jc.load_m64(sweep)
    reference = jc.load_m64(guide)[1]
    if len(pads) != 101808 or len(reference) < 101950:
        raise ValueError("expected early Red 6 sweep and hop guide")
    if out.exists():
        raise FileExistsError(out)
    del pads[101803:]
    gen = jc.SM64GameGenerator.new(rom.read_bytes())

    def extend(end):
        game = gen.create_game()
        state = jc.FastState(game, jc.US)
        checks = {101803: 76, 101807: 76, 101808: 78, 101829: 80,
                  101944: 80, 101945: 82, 101948: 82, 101949: 83}
        for frame in range(1, end + 1):
            if frame > len(pads):
                yaw, jump = exit_heading(frame)
                angle = (yaw - state.lakitu_yaw) * math.tau / 65536
                buttons = reference[frame - 1].button & ~0x8000
                pads.append(jc.GamePad(buttons | (0x8000 if jump else 0),
                                       raw_stick(math.sin(angle)), raw_stick(-math.cos(angle))))
            game.step_game(pads[frame - 1])
            if frame >= 101628 and not state.camera_selection_flags & 4:
                raise ValueError(f"camera mode changed at {frame}")
            if frame in checks and state.coins != checks[frame]:
                raise ValueError(f"unexpected count at {frame}")

    # Preserve the original open-loop sticks through the burst after the wiggle.
    extend(101882)
    pads[101810:101812] = [jc.GamePad(0, 92, 84), jc.GamePad(0, 66, 92)]
    extend(101950)
    jc.save_m64(out, hdr, pads, rom="us")


def reverse_heading(frame):
    """Fixed shell turn for the 97-coin approach, in world yaw units."""
    return max(-16384, 26900 - 2048 * max(0, frame - 101919))


def skip_probe(rom, movie, out, reverse=False):
    """Replay a single stick edit on the direct movie through the red-star freeze."""
    import math
    from sl_moneybag_trace import jc

    if out.exists():
        raise FileExistsError(out)
    hdr, pads = jc.load_m64(movie)
    end = 101941 if reverse else 101932
    if len(pads) < end:
        raise ValueError("expected the direct k42 movie through the freeze")
    pads = pads[:end]
    p = pads[101786]
    if (p.button, p.stick_x, p.stick_y) != (0, -103, 58):
        raise ValueError("unexpected direct input at index 101786")
    pads[101786] = jc.GamePad(0, -95, 58)
    gen = jc.SM64GameGenerator.new(rom.read_bytes())
    game = gen.create_game()
    state = jc.FastState(game, jc.US)
    checks = {101786: 88, 101816: 93, 101839: 95, 101857: 97,
              end - 5: 97, end - 4: 99, end: 99}
    for frame, pad in enumerate(pads, 1):
        if reverse and frame > 101906:
            angle = (reverse_heading(frame) - state.lakitu_yaw) * math.tau / 65536
            # Keep all camera inputs and release A to stay on the ground.
            pad = jc.GamePad(pad.button & ~0x8000, raw_stick(math.sin(angle)),
                             raw_stick(-math.cos(angle)))
            pads[frame - 1] = pad
        game.step_game(pad)
        if frame >= 101786 and not state.camera_selection_flags & 4:
            raise ValueError(f"camera mode changed at {frame}")
        if frame in checks and (state.level, state.stars, state.coins) != (10, 89, checks[frame]):
            raise ValueError(f"unexpected pickup state at {frame}")
    jc.save_m64(out, hdr, pads, rom="us")


def raw_stick(v):
    return round(110 * v) + (6 if v > 0 else -6)


def direct(rom, movie, data, out):
    """Replay the fixed k42 route from 88 coins through SL star 7."""
    import math
    from sl_moneybag_trace import jc

    if out.exists():
        raise FileExistsError(out)
    guide = {r["f"]: r for r in data["rows"]}
    hdr, pads = jc.load_m64(movie)
    if len(pads) != 101786:
        raise ValueError("expected the f101786 tangent prefix")
    gen = jc.SM64GameGenerator.new(rom.read_bytes())
    game = gen.create_game()
    state = jc.FastState(game, jc.US)
    for pad in pads:
        game.step_game(pad)
    if (state.level, state.stars, state.coins, state.rng) != (10, 89, 88, 0x9996):
        raise ValueError("unexpected meadow endpoint")

    for frame in range(101787, 102033):
        if frame <= 101928:
            yaw, button = direct_heading(frame, guide)
            angle = (yaw - state.lakitu_yaw) * math.tau / 65536
            pad = jc.GamePad(button, raw_stick(math.sin(angle)), raw_stick(-math.cos(angle)))
        else:
            pad = jc.GamePad(0x8000 if frame <= 102030 else 0, 0, 0)
        pads.append(pad)
        game.step_game(pad)
        if not state.camera_selection_flags & 4:
            raise ValueError("camera mode changed")
        if (state.coins >= 100) != (frame >= 101928) or state.stars != 89 + (frame == 102032):
            raise ValueError(f"direct route diverged at {frame}")
    jc.save_m64(out, hdr, pads, rom="us")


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
    budget = sub.add_parser("budget", help="conditional path and burst timing bounds")
    budget.add_argument("data", type=Path)
    budget.add_argument("--red-frame", type=int, default=101935)
    budget.add_argument("--extra", type=float, default=420)
    check = sub.add_parser("audit", help="compare every one-step prediction with WASM")
    check.add_argument("start", type=int)
    check.add_argument("end", type=int)
    air = sub.add_parser("hop", help="GPU inverse station keeping")
    sweep = sub.add_parser("sweep", help="GPU six-arc meadow coverage or Red 6 approach")
    for cmd in (check, air, sweep):
        cmd.add_argument("data", type=Path)
        cmd.add_argument("--device", default="cuda")
    sweep.add_argument("coast", type=Path)
    grid = sweep.add_mutually_exclusive_group()
    grid.add_argument("--turn-from", type=int, help="first frame for live yaw rates")
    grid.add_argument("--tangent", type=int, help="offset interval around observed heading")
    sweep.add_argument("--tangent-from", type=int, default=101741)
    sweep.add_argument("--aim", type=int, help="aim at Red 6 after the six turn arcs")
    sweep.add_argument("--deadline", type=int, default=101813)
    sweep.add_argument("--meadow", action="store_true", help="include observed later bursts")
    sweep.add_argument("--until", type=int, default=101778)
    for cmd in (air, sweep):
        cmd.add_argument("out", type=Path)
    play = sub.add_parser("play", help="realize sweeps in WASM, export at 88c or Red 6")
    for key in ("rom", "movie", "data", "plans", "out"):
        play.add_argument(key, type=Path)
    selection = play.add_mutually_exclusive_group()
    selection.add_argument("--all", action="store_true", help="validate all GPU plans in WASM")
    selection.add_argument("--index", type=int, default=0)
    bank = sub.add_parser("pickups", help="measure stick-only midlevel-0f options")
    for key in ("rom", "movie", "start", "stop", "out"):
        bank.add_argument(key, type=int if key in ("start", "stop") else Path)
    mode = bank.add_mutually_exclusive_group()
    mode.add_argument("--guide", type=Path, help="use aligned WR after 101714")
    mode.add_argument("--returning", action="store_true", help="measure star 91 by f102397")
    mode.add_argument("--red6", action="store_true", help="measure Red 6 arrivals through 101850")
    mode.add_argument("--merge", action="store_true", help="record coin changes through f101950")
    prefix = sub.add_parser("red6-prefix", help="apply the fixed 101834 Red 6 inputs")
    prefix.add_argument("hop", type=Path)
    prefix.add_argument("out", type=Path)
    early = sub.add_parser("exit-probe", help="replay the 83c Red 6 timing diagnostic")
    for key in ("rom", "sweep", "guide", "out"):
        early.add_argument(key, type=Path)
    cross = sub.add_parser("intercept", help="play the k42 Spindrift hop and return")
    for key in ("rom", "seed", "skip", "out"):
        cross.add_argument(key, type=Path)
    probe = sub.add_parser("skip", help="replay the one-yellow skip on the direct movie")
    for key in ("rom", "movie", "out"):
        probe.add_argument(key, type=Path)
    probe.add_argument("--reverse", action="store_true", help="turn back toward the scatter")
    route = sub.add_parser("direct", help="play f101786 to star 90 using a WR trace")
    for key in ("rom", "movie", "data", "out"):
        route.add_argument(key, type=Path)
    args = parser.parse_args()
    if args.command == "red6-prefix":
        from sl_moneybag_trace import jc

        hdr, pads = jc.load_m64(args.hop)
        if args.out.exists():
            raise FileExistsError(args.out)
        if len(pads) != 101950:
            parser.error("expected hop through 101950")
        pads = pads[:101834]
        pads[101786] = jc.GamePad(pads[101786].button, -103, 60)
        pad = pads[101811]
        pads[101811] = jc.GamePad(pad.button | 0x8000, pad.stick_x, pad.stick_y)
        for i in range(101831, 101834):
            pads[i] = jc.GamePad(pads[i].button, 6, 116)
        jc.save_m64(args.out, hdr, pads, rom="us")
        return
    if args.command == "exit-probe":
        exit_probe(args.rom, args.sweep, args.guide, args.out)
        return
    if args.command == "intercept":
        intercept(args.rom, args.seed, args.skip, args.out)
        return
    if args.command == "skip":
        skip_probe(args.rom, args.movie, args.out, args.reverse)
        return
    if args.command == "pickups":
        pickup_bank(
            args.rom, args.movie, args.start, args.stop, args.out, args.guide, args.returning, args.merge, args.red6
        )
        return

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
    if args.command == "budget":
        print(json.dumps(intercept_budget(data["rows"], args.red_frame, args.extra)))
    elif args.command == "direct":
        direct(args.rom, args.movie, data, args.out)
    elif args.command == "audit":
        rows = [r for r in data["rows"] if args.start <= r["f"] <= args.end]
        if args.start >= args.end or [r["f"] for r in rows] != list(
            range(args.start, args.end + 1)
        ):
            parser.error("missing trace steps")
        audit(dict(data, rows=rows), args.device)
    elif args.command == "hop":
        args.out.write_text(json.dumps(hops(data, args.device)))
    elif args.command == "sweep":
        if args.meadow and args.turn_from is None and args.tangent is None:
            parser.error("--meadow requires --turn-from or --tangent")
        if args.aim is not None and args.turn_from is None and args.tangent is None:
            parser.error("--aim requires --turn-from or --tangent")
        if args.tangent is not None or args.turn_from is not None:
            plans = coverage(
                data, read(args.coast), args.turn_from or args.tangent_from,
                args.until, args.device, turns=args.turn_from is not None,
                tangent=args.tangent, aim=args.aim, deadline=args.deadline, meadow=args.meadow,
            )
        else:
            plans = coverage(data, read(args.coast), 101741, 101792, args.device)
        print(plans)
        args.out.write_text(json.dumps(plans))
    else:
        plans = read(args.plans)
        steer(args.rom, args.movie, data, plans if args.all else [plans[args.index]], args.out)


if __name__ == "__main__":
    main()
