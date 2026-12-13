"""Controller-only US SL phase census. Frame F follows F inputs."""
import argparse
import json
from pathlib import Path

WAIT = 100972  # Before act confirmation, equivalent to v135 index 100994.
LAND = 101628
LEAD = 22
END = 101928
DELAYS = range(LEAD + 1)


def guides(seed, wr):
    if len(seed) != LAND or len(wr) < END + LEAD:
        raise ValueError("expected the f101628 seed and v135")
    return {
        "aligned": seed[WAIT:] + wr[LAND + LEAD:END + LEAD],
        "reference": wr[WAIT + LEAD:END + LEAD],
    }


def wiggle46(pads, make_pad):
    """Fixed midlevel-0f wig2_+2_+0 at movie index 101555 after four waits."""
    line = list(pads)
    i = 101555 - WAIT - 4
    for j, (dx, sy) in enumerate(((2, 73), (-2, 82)), i):
        pad = line[j]
        if (pad.button, pad.stick_x, pad.stick_y) != (0, 47, sy):
            raise ValueError("unexpected dupe stick")
        line[j] = make_pad(pad.button, 47 + dx, sy)
    return line


def measure(gen, game, snap, pads, delay):
    from sl_moneybag_trace import jc, observe, POOL

    jc.restore_mutable(gen, game, snap)
    state = jc.FastState(game, jc.US)
    result = dict(delay=delay, offset=delay - LEAD, splits={}, reds=[], births={})
    line = [jc.GamePad(0, 0, 0) for _ in range(delay)] + pads
    previous = 0
    for frame, pad in enumerate(line, WAIT + 1):
        f = frame - delay
        before = state.coins
        pos = state.pos
        game.step_game(pad)
        if not state.camera_selection_flags & 4:
            raise ValueError(f"camera mode changed at {frame}")
        if LAND - 32 <= f <= LAND:
            bags, _ = observe(state.base)
            if len(bags) != previous:
                result["births"][frame] = len(bags)
                previous = len(bags)
            if f == LAND:
                if (state.level, state.area, state.stars) != (10, 1, 89):
                    raise ValueError(f"unexpected SL state at {frame}")
                result.update(xyz=state.pos, rng=state.rng, gt=state.gt,
                              bags={(a - POOL) // jc.OBJECT_SIZE: p for a, p in bags.items()})
        if f in (LAND, 101678, 101714, 101719, 101764, 101790, END):
            result["splits"][frame] = state.coins
        if f > LAND and state.coins == before + 2:
            result["reds"].append([frame, before, pos])
    return result


def main():
    from sl_moneybag_trace import jc

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("rom", "seed", "wr", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--export", type=Path, help="new directory for fixed controller guides")
    args = parser.parse_args()
    header, seed = jc.load_m64(args.seed)
    wr = jc.load_m64(args.wr)[1]
    gen = jc.SM64GameGenerator.new(args.rom.read_bytes())
    game = gen.create_game()
    for pad in seed[:WAIT]:
        game.step_game(pad)
    snap = jc.dump_mutable(gen, game)
    lines = guides(seed, wr)
    wiggle = wiggle46(lines["aligned"], jc.GamePad)
    if args.export:
        args.export.mkdir()
        full = seed[:WAIT] + [jc.GamePad(0, 0, 0) for _ in range(4)] + wiggle
        for name, pads in (("k46", full), ("landing", full[:LAND + 4]),
                           ("aligned", seed[:WAIT] + lines["aligned"])):
            jc.save_m64(args.export / (name + ".m64"), header, pads, rom="us")
    lines["wiggle"] = wiggle
    with args.out.open("x") as stream:
        for name, pads in lines.items():
            for delay in ((4,) if name == "wiggle" else DELAYS):
                row = measure(gen, game, snap, pads, delay)
                print(name, delay, len(row["bags"]), list(row["splits"].values()),
                      [r[:2] for r in row["reds"]])
                print(json.dumps(dict(guide=name, **row)), file=stream)


if __name__ == "__main__":
    main()
