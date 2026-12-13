"""US camera sweep using the existing lag-post inverter and composite VI verifier."""
import argparse
import json
import struct
import tempfile
from itertools import accumulate
from pathlib import Path

import vi_composite_mine as composite
import convert_camera_mode as camera
import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

BUTTONS = ("C_LEFT", "C_RIGHT", "C_UP", "R")
LEADS = (10, 20, 40, 60, 80)


def convert(game, state, inv, trace, pads, start, end, name):
    """Fail fast on path divergence. Preserve raw swimming controls and original buttons."""
    mask = composite.lag.CAM_BUTTONS[name]
    if pads[start].button & mask or pads[start - 1].button & mask:
        return
    edits = {}
    yaw_frames = 0
    cur = trace[start]
    for f in range(start, end):
        p = pads[f]
        if f == start:
            q = GamePad(p.button | mask, p.stick_x, p.stick_y)
        elif cur["cyaw"] != trace[f]["cyaw"]:
            q = camera.remap_frame_pad(inv, p, trace[f], trace[f + 1], cur, "preserve", "auto")
        else:
            q = p
        if (q.button, q.stick_x, q.stick_y) != (p.button, p.stick_x, p.stick_y):
            if cur["level"] in (5, 10) or not cur["cf"] & 4:
                return
            edits[f] = (q.button, q.stick_x, q.stick_y)
        game.step_game(q)
        cur = camera.read_state(game, state, "us")
        ref = trace[f + 1]
        if (not camera._mario_exact(cur, ref) or
                any(cur[k] != ref[k] for k in ("area", "rng", "gt", "cf"))):
            return
        yaw_frames += cur["cyaw"] != ref["cyaw"]
    return dict(frame=start, button=name, yaw_frames=yaw_frames, edits=edits)


def variants(movie, visits, points):
    _, pads = jc.load_m64(str(movie))
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    game = gen.create_game()
    state = jc.FastState(game, jc.US)
    inv = camera.ExactStickInverter(game, rom="us")
    cursor = 0
    for vid in sorted(points):
        v = visits[vid]
        end = v["end_frame"]
        taps = sorted(set(points[vid]))
        if v["course"] in composite.SNOW or not v["start_frame"] < taps[0] <= taps[-1] < end:
            raise ValueError(vid)
        for p in pads[cursor:taps[0]]:
            game.step_game(p)
        trace = {}
        snaps = {}
        for f in range(taps[0], end):
            trace[f] = camera.read_state(game, state, "us")
            if f in taps and trace[f]["cf"] & 4 and trace[f]["level"] not in (5, 10):
                snaps[f] = camera._save_snap(game)
            game.step_game(pads[f])
        trace[end] = camera.read_state(game, state, "us")
        resume = camera._save_snap(game)
        for t, snap in snaps.items():
            for name in BUTTONS:
                camera._load_snap(game, snap)
                var = convert(game, state, inv, trace, pads, t, end, name)
                if var:
                    yield vid, var
        camera._load_snap(game, resume)
        cursor = end


def spikes(cache, frames=None):
    """Decode every lag poll, including warp and loading costs, without top-N truncation."""
    lag = cache["lag"]
    if lag["enc"] != "gap" or lag["default"] != 2:
        raise ValueError("expected gap-encoded viewer cache")
    costs = dict(zip(accumulate(lag["f"]), lag["d"], strict=True))
    if frames is not None:
        if len(frames) != cache["total_frames"] or any(
            r["f"] != i or r["vi_delta"] != costs.get(i, 2) for i, r in enumerate(frames)
        ):
            raise ValueError("fresh lag trace differs from viewer cache")
    for v in cache["visits"]:
        if v["course"] in composite.SNOW:
            continue
        span = range(v["start_frame"], v["end_frame"])
        if sum(costs.get(i, 2) for i in span) != v["dur_vis"]:
            raise ValueError(f"poll costs disagree at {v['visit']}")
        yield v, {i: costs[i] for i in span if costs.get(i, 2) > 2}


def plan(rows, targets):
    """Each requested zero-based lag poll yields up to five in-visit injections."""
    points = {}
    missing = set(targets)
    for v, polls in rows:
        for f in missing.intersection(polls):
            points.setdefault(v["visit"], []).extend(
                f - lead for lead in LEADS if f - lead > v["start_frame"])
            missing.remove(f)
    if missing or any(not ts for ts in points.values()):
        raise ValueError(f"need eligible lag polls with room for a tap, unmatched {missing}")
    return points


def screen_prefix(path, header, batch, visits, selected):
    """Measure all edited intervals in one short trace. Never export prefix results."""
    end = max(v["end_frame"] for v in visits if v["visit"] in selected)
    cut = bytearray(header)
    struct.pack_into("<I", cut, 12, end * 2)
    struct.pack_into("<I", cut, 24, end)
    composite.skip._write_m64(str(path), cut, batch[:end])
    trace = composite.lag.vi_scorer.mupen_trace(
        str(path), "us", lead=1, extra=240, randomize_interrupt=False)
    vi = trace["vi"]
    changes = {}
    for v in visits:
        if v["end_frame"] > end:
            break
        delta = vi[v["end_frame"] + 1] - vi[v["start_frame"] + 1] - v["dur_vis"]
        if v["visit"] in selected:
            changes[v["visit"]] = delta
        elif delta:
            raise ValueError(f"timing spill into {v['visit']}")
    return changes


def score_batch(movie, cache, selected, out, screen=False):
    """Recheck the actual combination from power-on after each removal."""
    header, pads = composite.skip._load_pads(str(movie))
    ref = composite.skip.replay("us", pads)
    first = composite.verify(movie, "us")
    ends = {v["visit"]: v["end_frame"] - 1 for v in cache["visits"]}
    with tempfile.TemporaryDirectory() as tmp:
        trial = Path(tmp) / "trial.m64"
        while selected:
            batch = pads.copy()
            for var in selected.values():
                for f, pad in var["edits"].items():
                    batch[f] = pad
            composite.check_edits(ref, pads, batch)
            result = composite.skip.replay("us", batch)
            composite.check_replay(ref, result)
            for vid in selected:
                i = ends[vid]
                if ref["fp"][i] != result["fp"][i]:
                    raise ValueError(f"exit mismatch at {vid}")
            if screen:
                changes = screen_prefix(trial, header, batch, cache["visits"], selected)
                print("prefix", changes, flush=True)
                selected = {k: v for k, v in selected.items() if changes[k] < 0}
                screen = False
                continue
            composite.skip._write_m64(str(trial), header, batch)
            if composite.verify(trial, "us") != first:
                raise ValueError("Grand Star timing changed")
            score = composite.measure(trial, "us")
            changes = composite.deltas(cache, score, selected)
            print(score["total_vis"], changes, flush=True)
            if all(delta < 0 for delta in changes.values()):
                score["taps"] = {k: [v["frame"], v["button"]] for k, v in selected.items()}
                composite.export(out, trial, cache, score, first, changes)
                return
            selected = {k: v for k, v in selected.items() if changes[k] < 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("movie", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--trace", type=Path, help="vi_scorer score --lag-spikes JSON")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--poll", type=int, nargs="+", help="list exact variants for these lag inputs")
    mode.add_argument("--batch", nargs="+", metavar="FRAME:BUTTON")
    parser.add_argument("--screen", action="store_true", help="screen the prefix before full scoring")
    parser.add_argument("--out", type=Path, help="fresh .m64 for verified improvements")
    args = parser.parse_args()
    cache = json.loads(args.cache.read_text())
    visits = composite.validate(cache, args.movie.read_bytes())
    if cache["rom"] != "us":
        parser.error("requires a US cache")
    frames = json.loads(args.trace.read_text())["frames"] if args.trace else None
    rows = list(spikes(cache, frames))
    if args.batch:
        if not args.out or args.out.suffix != ".m64" or len(args.batch) not in (4, 5):
            parser.error("use four or five independent taps and --out FILE.m64")
        requested = {}
        for spec in args.batch:
            f, name = spec.split(":")
            f = int(f)
            vid = next((v["visit"] for v, polls in rows if any(10 <= t - f <= 80 for t in polls)
                        and v["start_frame"] < f), None)
            if not vid or vid in requested or name not in BUTTONS:
                parser.error(f"overlapping or off-grid tap {spec}")
            requested[vid] = (f, name)
        points = {k: [f] for k, (f, _) in requested.items()}
        selected = {k: v for k, v in variants(args.movie, visits, points)
                    if requested[k] == (v["frame"], v["button"])}
        if selected.keys() != requested.keys():
            parser.error(f"inexact taps at {requested.keys() - selected.keys()}")
        score_batch(args.movie, cache, selected, args.out, args.screen)
    elif args.poll:
        for vid, var in variants(args.movie, visits, plan(rows, args.poll)):
            print(vid, var["frame"], var["button"], var["yaw_frames"], len(var["edits"]))
    else:
        for v, polls in rows:
            lag = v["dur_vis"] - 2 * v["dur_frames"]
            if lag > 85:
                print(v["visit"], v["course"], lag, polls)


if __name__ == "__main__":
    main()
