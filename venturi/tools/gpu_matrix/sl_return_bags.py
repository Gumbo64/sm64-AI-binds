"""Compare a k42 return trace with the surviving bags on the west guide."""

import argparse
import json
from pathlib import Path

from sl_meadow_events import events
from sl_shell_inverse_planner import RED6_XZ


def summarize(guide, run, anchor=101741):
    """Require a common live bag pool before steering and account through Red 6."""
    reference = {row["f"]: row for row in guide}
    if not guide or not run or guide[0] != run[0]:
        raise ValueError("start both traces at the same pre-burst bag layout")
    if anchor not in reference:
        raise ValueError("guide does not cover anchor")
    targets = reference[anchor]["bags"]
    if not targets.keys() <= run[0]["bags"].keys():
        raise ValueError("target absent from initial pool")
    records = {slot: dict(burst=None, drops=0, pickups=[]) for slot in targets}
    frames = {row["f"]: row for row in run}
    for kind, frame, slot, parent, born, x, _, z in events(run):
        if kind == "red" and (x, z) == RED6_XZ:
            before, after = frames[frame - 1]["count"], frames[frame]["count"]
            if after != before + 2:
                raise ValueError("ambiguous Red 6 contact")
            return dict(red6=frame, before=before, after=after, bags=records)
        if kind == "burst" and slot in targets:
            if records[slot]["burst"] is not None:
                raise ValueError("target slot reused")
            records[slot]["burst"] = frame
        if kind in ("spawn", "pickup") and str(parent) in targets:
            bag = records[str(parent)]
            if born != bag["burst"]:
                raise ValueError("inconsistent drop origin")
            if kind == "spawn":
                bag["drops"] += 1
            else:
                bag["pickups"].append(frame)
    raise ValueError("missing Red 6")


def positions(rows, start, end):
    """Full precision, only live bags at each frame."""
    frames = {row["f"]: row for row in rows}
    for f in range(start, end + 1):
        row = frames[f]
        yield dict(frame=f, mario=row["pos"], coins=row["count"], yaw=row["yaw"],
                   speed=row["fv"], bags={s: b["pos"] for s, b in row["bags"].items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("west", type=Path)
    parser.add_argument("runs", type=Path, nargs="*")
    parser.add_argument("--map", type=Path)
    args = parser.parse_args()
    guide = json.loads(args.west.read_text())["rows"]
    for path in [args.west, *args.runs]:
        rows = json.loads(path.read_text())["rows"]
        print(json.dumps(dict(trace=path.name, **summarize(guide, rows))))
    if args.map:
        with args.map.open("x") as stream:
            for row in positions(guide, 101715, 101797):
                print(json.dumps(row), file=stream)


if __name__ == "__main__":
    main()
