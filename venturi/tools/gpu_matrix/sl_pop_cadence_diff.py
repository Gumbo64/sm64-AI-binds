"""Compare SL shell passes after F inputs. Run with the SM64 WASM interpreter."""
import argparse
import json
import math
from pathlib import Path
from statistics import mean

from sl_moneybag_trace import POOL, jc, observe


def xz(p):
    return p[0], p[2]


def spacing(points):
    center = [mean(axis) for axis in zip(*points)]
    return dict(center=center, rms_xz=math.sqrt(mean(math.dist(xz(p), xz(center)) ** 2
                                                    for p in points)),
                neighbors274=mean(sum(math.dist(xz(p), xz(q)) <= 274 for q in points) - 1
                                  for p in points))


def slot(address):
    return (address - POOL) // jc.OBJECT_SIZE


def candidates(state, bags):
    """Mirror the pre-change directive to identify competing coin targets."""
    pos = state.pos
    angle = state.yaw * math.tau / 65536
    radius = math.hypot(*xz(state.vel)) / .19635
    items = []
    for i in range(240):
        a = POOL + i * jc.OBJECT_SIZE
        if not jc.read_i16(state.base, a + jc.OBJ_activeFlags):
            continue
        if a in bags:
            if jc.read_i32(state.base, a + jc.OBJ_oAction) not in (2, 3):
                continue
            p = bags[a]
        elif (jc.read_u32(state.base, a + jc.OBJ_oInteractType) == 16 and
              not jc.read_u32(state.base, a + jc.OBJ_oInteractStatus) & 32768):
            p = [jc.read_f32(state.base, a + jc.OBJ_oPosX + j) for j in (0, 4, 8)]
        else:
            continue
        if math.dist(p, pos) > 1600 or abs(p[1] - pos[1]) > 500:
            continue
        dx, dz = p[0] - pos[0], p[2] - pos[2]
        d = max(1., math.hypot(dx, dz))
        cosine = (dx * math.sin(angle) + dz * math.cos(angle)) / d
        inside = radius * .19635 >= 20 and 100 < d < 2 * radius * math.sqrt(max(0, 1-cosine**2))
        items.append(dict(slot=i, bag=a in bags, pos=p, distance=d,
                          reachable=cosine >= .25 and not inside))
    weight = 5 if state.coins + sum(not v["bag"] for v in items) < 105 else 1.5
    for v in items:
        density = sum(weight if u["bag"] else 1 for u in items
                      if math.dist(xz(u["pos"]), xz(v["pos"])) <= 274)
        v["score"] = density + (.5 if v["reachable"] else -8) - v["distance"]/400
    return max(items, key=lambda v: (v["score"], v["bag"], v["slot"]), default=None), sum(
        v["bag"] and v["reachable"] for v in items)


def capture(gen, movie, start, end):
    game = gen.create_game()
    state = jc.FastState(game, jc.US)
    pads = jc.load_m64(movie)[1]
    for pad in pads[:start]:
        game.step_game(pad)
    previous, _ = observe(state.base)
    if len(previous) != 29 or state.level != 10 or len(pads) < end:
        raise ValueError(f"unexpected SL input at {start}")
    frames, pops = [], []
    initial = spacing(previous.values())
    for f in range(start, end + 1):
        if f > start:
            game.step_game(pads[f-1])
        bags, newborn = observe(state.base)
        target, forward = candidates(state, bags)
        last = frames[-1] if frames else dict(pos=state.pos, yaw=state.yaw)
        turn = (state.yaw - last["yaw"] + 32768) % 65536 - 32768
        step = math.dist(xz(state.pos), xz(last["pos"]))
        frames.append(dict(frame=f, pos=state.pos, yaw=state.yaw, speed=state.fvel,
                           cf4=state.camera_selection_flags & 4, rng=state.rng,
                           coins=state.coins, turn=turn, step=step,
                           radius=step * 65536 / (math.tau * abs(turn)) if turn else None,
                           bags={slot(a): [*p, jc.read_i32(state.base, a + jc.OBJ_oAction)]
                                 for a, p in bags.items()}, legacy_target=target,
                           forward_bags=forward))
        if f == start:
            continue
        for a, group in newborn.items():
            if a not in previous or len(group) != 5:
                raise ValueError(f"unexpected burst at {f}")
            prev = pops[-1]["frame"] if pops else f
            span = frames[prev-start+1:]
            pops.append(dict(frame=f, slot=slot(a), origin=previous[a], gap=f-prev,
                             path=sum(r["step"] for r in span),
                             turn_degrees=sum(abs(r["turn"]) for r in span)*360/65536,
                             coin_bias_frames=sum(bool(r["legacy_target"] and
                                 not r["legacy_target"]["bag"] and r["forward_bags"] >= 2)
                                 for r in span)))
        previous = bags
    if len(pops) != 27 or state.coins != 88:
        raise ValueError(f"unexpected endpoint at {end}: {len(pops)} pops, {state.coins} coins")
    totals = {k: sum(p[k] for p in pops)
              for k in ("gap", "path", "turn_degrees", "coin_bias_frames")}
    return dict(initial=initial, frames=frames, pops=pops, totals=totals)


def compare(wr, k42):
    """Pair by burst ordinal, never by pool index across movies."""
    extra = 0
    for i, (a, b) in enumerate(zip(wr["pops"], k42["pops"], strict=True), 1):
        delta = b["gap"] - a["gap"]
        extra += delta
        yield dict(pop=i, wr=a, k42=b, extra=delta, cumulative=extra)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path, help="US ROM and three named movies")
    p.add_argument("out", type=Path)
    args = p.parse_args()
    root = args.directory
    tail = root / "us_v132_m22f_k42_c88_101792_VERIFIED.m64"
    prefix = (root / "seed_k42_30bags_101628.m64").read_bytes()[1024:]
    if len(prefix) != 4*101628 or not tail.read_bytes()[1024:].startswith(prefix):
        p.error("continuation differs from prefix")
    gen = jc.SM64GameGenerator.new((root / "baserom.us.z64").read_bytes())
    wr = capture(gen, root / "us_v115_cf4_120star_128778_VERIFIED_WR.m64", 101650, 101778)
    k42 = capture(gen, tail, 101628, 101792)
    diff = list(compare(wr, k42))
    args.out.write_text(json.dumps(dict(wr=wr, k42=k42, diff=diff)))
    print("initial spacing", wr["initial"], k42["initial"])
    print("first to last burst", wr["totals"], k42["totals"])
    print("pop WR k42 extra cumulative")
    for r in diff:
        print(r["pop"], r["wr"]["frame"], r["k42"]["frame"], r["extra"], r["cumulative"])


if __name__ == "__main__":
    main()
