"""Clean US WASM reference trace and independent changed-seed checks."""
import argparse
import ctypes
import hashlib
import json
from pathlib import Path
import struct

import snow_rng_model as model
from sl_moneybag_trace import geometry, jc, observe
from sl_snow_schedule import START, END, inputs


def snow(state):
    return dict(model.read_snow(lambda a, n: ctypes.string_at(state.base + a, n),
                                model.US_ADDR), rng=state.rng)


def bits(rows):
    return sorted(struct.pack("<4fH", *row[:4], int(row[4])) for row in rows)


def check(gen, snapshot, pads, predictions):
    game = gen.create_game()
    state = jc.FastState(game, jc.US)
    for prediction in predictions:
        seed = prediction["seed"]
        jc.restore_mutable(gen, game, snapshot)
        jc.write_bytes(game, jc.US["gRandomSeed16"], struct.pack("<H", seed))
        expected = {}
        for frame, coins in prediction["pops"]:
            expected.setdefault(frame, []).extend(coins)
        digest = hashlib.sha256()
        count = 0
        for i, pad in enumerate(pads):
            game.step_game(pad)
            assert state.rng == prediction["rng"][i], (seed, i)
            for xyz in snow(state)["particles"][:prediction["particle_count"]]:
                digest.update(struct.pack("<3i", *xyz))
            _, groups = observe(state.base)
            live = [coin for group in groups.values() for _, coin in group.values()]
            assert bits(live) == bits(expected.get(i+1, [])), (seed, i, live, expected.get(i+1))
            count += len(live)
        assert digest.hexdigest() == prediction["xyz_digest"], seed
        print(f"{seed:#06x} matched {len(pads)} RNG states and {count} coins")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    pads = inputs()
    gen = jc.SM64GameGenerator.new(Path(jc.US_ROM).read_bytes())
    game = gen.create_game()
    state = jc.FastState(game, jc.US)
    for pad in pads[:101000]:
        game.step_game(pad)
    old = snow(state)
    rows = [old]
    for f in range(101001, END+1):
        if f == START+1:
            snapshot = jc.dump_mutable(gen, game)
            assert state.rng == 0xbce3
        game.step_game(pads[f-1])
        new = snow(state)
        assert state.level == 10 and new["mode"] == model.MODE_NORMAL
        total = model.rng_distance(old["rng"], new["rng"])
        split = model.solve_frame(new["mode"], old, new, total)
        assert split and split["ran"] and not split["ambiguous"] and not split["post"], f
        # The game increments gGlobalTimer after the snow update.
        assert new["count"] == model.next_count(new["mode"], old["count"],
                                                 new["max_count"], state.gt - 1), f
        rows.append(dict(new, pre=split["pre"]))
        old = new
    print("scalar parity", len(rows)-1, "frames")
    args.out.write_text(json.dumps(dict(rows=rows, **geometry(state.base))))
    if args.check:
        check(gen, snapshot, pads[START:END], json.loads(args.check.read_text()))


if __name__ == "__main__":
    main()
