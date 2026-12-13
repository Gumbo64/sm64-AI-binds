"""Compare the additive prediction for JP WDW with midlevel_0f replay results."""
import argparse
import json
from pathlib import Path

from jp_wdw_downtown import DELAY, ENTRY
from jp_wdw_probe import entry_seeds
from midlevel_0f import (RNG_CYCLE_LEN, bank_levers, build_rng_index,
                        dedupe_transfer_rows, load_banks)


def signed(delta):
    half = RNG_CYCLE_LEN // 2
    return (delta + half) % RNG_CYCLE_LEN - half


def coverage(groups, targets):
    """Count distinct predicted shifts, including the unedited option at each checkpoint."""
    sums = {0}
    choices = 1
    for group in groups:
        options = {signed(d) for d in group} | {0}
        choices *= len(options)
        sums = {signed(a + b) for a in sums for b in options}
    return dict(choices=choices, distinct=len(sums), low=min(sums), high=max(sums),
                matches=sorted(sums.intersection(targets)))


def merge_transfers(banks):
    """Combine disjoint samples of a single checkpoint for replay composition only."""
    first = banks[0]
    fields = ("rom", "seed_m64", "target_frame", "base_rng", "base_pos", "base_stars",
              "base_level", "base_area", "base_cf", "max_dist", "preserve_cf")
    if any(b[k] != first[k] for b in banks for k in fields):
        raise ValueError("incompatible movie or checkpoint")
    result = {k: first[k] for k in fields}
    rows = dedupe_transfer_rows([r for b in banks for r in b["transfer"]])
    # Individual entry RNG values belong to the original sampling windows.
    result.update(f_start=min(b["f_start"] for b in banks), f_end=max(b["f_end"] for b in banks),
                  transfer=[{k: v for k, v in r.items() if k != "entry_rng"} for r in rows],
                  sites=[], tool="jp_wdw_replay_options")
    return result


def compare(banks, census, result):
    index = build_rng_index()
    base = index[0x1237]
    targets = {signed(index[s] - base) for s in entry_seeds(census)}
    if len(targets) != 11 or result["target_count"] != len(targets):
        raise ValueError("expected eleven downtown targets")
    if (banks[-1]["target_frame"] != ENTRY or banks[-1]["base_rng"] != 0x1237
            or result["check_at"] not in (None, ENTRY)
            or result["banks"] != [b["_path"] for b in banks]):
        raise ValueError("expected matching banks ending at the clean downtown checkpoint")
    groups = [[row["delta_rng"] for row in bank_levers(b)] for b in banks]
    observed = {signed(index[int(s, 16)] - base) for s in result["final_seeds_hex"]}
    if len(observed) != result["final_distinct_seeds"]:
        raise ValueError("truncated seed list")
    return dict(targets=sorted(targets), predicted=coverage(groups, targets),
                observed=sorted(observed), observed_hits=sorted(observed & targets))


def trace_edits(movie, hit, delay=0):
    """Replay a recorded composition from power-on with no state substitutions."""
    import venturi_cli as cli
    from sm64_binds import GamePad
    from midlevel_0f import apply_options_to_pads

    _, pads = cli.jc.load_m64(str(movie))
    raw = [(p.button, p.stick_x, p.stick_y) for p in pads]
    e = cli.Emu("jp")
    s = e.st
    out = {"seed": hit["final_seed"], "edits": [r["start_frame"] for r in hit["edits"]]}
    edited = apply_options_to_pads(raw, hit["edits"])
    edited[DELAY:DELAY] = [(0, 0, 0)] * delay
    out["delay"] = delay
    for frame, pad in enumerate(edited, 1):
        e.game.step_game(GamePad(*pad))
        if frame >= 104650 and not s.camera_selection_flags & 4:
            raise ValueError(f"camera changed at {frame}")
        if not delay and frame == ENTRY and (s.rng, s.coins, s.stars) != (int(hit["final_seed"], 16), 58, 100):
            raise ValueError("composition did not reproduce from power-on")
        if frame == 109527 or frame - delay in (109892, ENTRY, 110911, 111094, 111116, 111368, 111627):
            out[frame] = [hex(s.rng), s.coins, s.stars]
        if frame == 111627 + delay:
            return out
    raise ValueError("short movie")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--census", type=Path)
    parser.add_argument("replay", type=Path)
    mode.add_argument("--trace", type=Path, help="Power-on replay of listed hits using this input movie")
    parser.add_argument("--delay", choices=(0, 1, 2), type=int, default=0,
                        help="Insert neutral polls at input 109798 in a trace")
    args = parser.parse_args()
    replay = json.loads(args.replay.read_text())
    if args.trace:
        for hit in replay["hits"]:
            print(json.dumps(trace_edits(args.trace, hit, args.delay)), flush=True)
    else:
        print(json.dumps(compare(load_banks(replay["banks"]), json.loads(args.census.read_text()), replay)))
