"""Account for SL meadow coins in consecutive inverse-planner trace rows."""

import argparse
import csv
import json
import math
from pathlib import Path

from sl_shell_inverse_planner import RED


def events(rows):
    """Yield event, frame, slot, parent, spawn frame and observed XYZ.

    Start before any bag bursts. A pickup is measured in the state before
    removal. Disappearing out-of-range coins do not increment the counter.
    """
    if not rows or rows[0]["coins"]:
        raise ValueError("start with a pre-burst row")
    born = {}
    for prev, row in zip(rows, rows[1:]):
        frame = row["f"]
        if frame != prev["f"] + 1 or not (prev["cf"] & row["cf"] & 4):
            raise ValueError(f"trace gap or camera change at {frame}")
        before, after = prev["coins"], row["coins"]
        parents = set()
        for slot in sorted(after.keys() - before.keys(), key=int):
            coin = after[slot]
            parent = str(coin["parent"])
            if parent not in parents:
                bag = prev["bags"][parent]
                yield "burst", frame, parent, "", "", *bag["pos"]
                parents.add(parent)
            born[slot] = frame
            yield "spawn", frame, slot, parent, frame, *coin["pos"]

        delta = row["count"] - prev["count"]
        for slot in prev["approach"].keys() - row["approach"].keys():
            obj = prev["approach"][slot]
            if obj["behavior"] == RED:
                yield "red", frame, slot, "", "", *obj["pos"]
                delta -= 2

        for slot in sorted(before.keys() - after.keys(), key=int):
            coin = before[slot]
            xyz = coin["pos"]
            near = math.dist(prev["pos"][::2], xyz[::2]) < 137
            pickup = near and delta == 1
            yield ("pickup" if pickup else "loss"), frame, slot, coin["parent"], born.pop(slot), *xyz
            delta -= int(pickup)
        if delta:
            raise ValueError(f"unaccounted counter change at {frame}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--end", type=int, default=101813)
    args = parser.parse_args()
    rows = json.loads(args.trace.read_text())["rows"]
    if not rows or rows[-1]["f"] < args.end or rows[0]["f"] >= args.end:
        parser.error("trace must cover the requested end")
    records = list(events([r for r in rows if r["f"] <= args.end]))
    with args.out.open("x", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["event", "frame", "slot", "parent", "born", "x", "y", "z"])
        writer.writerows(records)


if __name__ == "__main__":
    main()
