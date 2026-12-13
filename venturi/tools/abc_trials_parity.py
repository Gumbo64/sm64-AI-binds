"""Compare unmodified ABC Trials inputs with pre-input Mupen64Plus polls."""

import argparse
import json
import struct
import sys
from pathlib import Path

from abc_trials_verify import first_crossings, records, samples
from abc_trials_verify import milestones as ladder

sys.path.insert(0, str(Path(__file__).resolve().parent / "jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator


def compare(wasm, movie, rows):
    raw = movie.read_bytes()
    count = samples(raw)
    if len(rows) < count + 2:
        raise ValueError("Need one boot poll and a final post-input poll")
    gen = SM64GameGenerator(wasm.read_bytes())
    game = gen.create_game()
    state = jc.FastState(game, jc.US)
    failures = {}
    matches = []
    high = float("-inf")
    for i, fields in enumerate(struct.iter_unpack(">Hbb", raw[1024:])):
        pad = jc.GamePad(*fields)
        game.step_game(pad)
        # Poll 0 is neutral. Poll 1 supplies input 0. Poll 2 observes it.
        poll = i + 2
        ref = rows[poll]
        pos = state.pos
        high = max(high, pos[1])
        same = True
        for key, got, expected in zip(
            ("x", "y", "z", "action", "rng", "yaw", "level", "stars", "timer", "holding"),
            (
                *pos,
                state.action,
                state.rng,
                state.yaw,
                state.level,
                state.stars,
                state.gt,
                bool(state.held_obj),
            ),
            (*ref[12:15], ref[3], ref[11], ref[10], ref[6], ref[8], ref[2], bool(ref[4])),
        ):
            if (
                struct.pack("<f", got) != struct.pack("<f", expected)
                if isinstance(expected, float)
                else got != expected
            ):
                failures.setdefault(key, {"poll": poll, "wasm": got, "n64": expected})
                if key in ("x", "y", "z", "action"):
                    same = False
        matches.append(same)
    if len(matches) != count:
        raise ValueError("WASM did not consume all inputs")
    return {
        "inputs": count,
        "first_differences": failures,
        "exact_xyz_action": sum(matches),
        "max_y": high,
        "end_pos": state.pos,
        "end_action": hex(state.action),
    }, matches


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("wasm", "movie", "trace"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    rows = records(args.trace.read_bytes())
    result, matches = compare(args.wasm, args.movie, rows)
    milestones = [
        {"index": n, "poll": r[0], "pos": r[12:15]} for n, r in first_crossings(rows, ladder())
    ]
    for j, m in enumerate(milestones):
        stop = milestones[j + 1]["poll"] if j + 1 < len(milestones) else len(matches) + 2
        section = matches[m["poll"] - 2 : stop - 2]
        m.update(matching=sum(section), frames=len(section))
    print(json.dumps(dict(**result, milestones=milestones), indent=2))
    return int(bool(result["first_differences"]))


if __name__ == "__main__":
    sys.exit(main())
