"""Replay a canonical single-pad, power-on M64 with libmupen64plus."""

import argparse
import json
import os
import struct
import subprocess
import tempfile
from pathlib import Path

from abc_trials_extract import checked_rom

RECORD = struct.Struct("<iiIIIIhhhhhH10f")
ATLAS = Path(__file__).resolve().parents[1] / "engine/atlases/abc_trials_0xa.json"


def samples(movie):
    if (
        len(movie) <= 1024
        or movie[:8] != b"M64\x1a\x03\0\0\0"
        or movie[0x15] != 1
        or movie[0x1C:0x1E] != b"\x02\x00"
        or (len(movie) - 1024) % 4
    ):
        raise ValueError("Expected a complete v3 power-on one-controller M64")
    body = movie[1024:]
    # Accept trailing samples, checking and replaying every stored input.
    count = len(body) // 4
    (declared,) = struct.unpack_from("<I", movie, 24)
    if not 0 < declared <= count + 1:
        raise ValueError("Sample count inconsistent with file size")
    for i, button in enumerate(body[::4]):
        if button & 0x80:
            raise ValueError(f"A held at input {i}")
    return count


def records(raw):
    rows = list(RECORD.iter_unpack(raw))
    if not rows or any(r[0] != i for i, r in enumerate(rows)):
        raise ValueError("Missing or discontinuous controller polls")
    return rows


def milestones():
    atlas = json.loads(ATLAS.read_text())["atlas"]
    stage = next(c for c in atlas["children"] if c["name"] == "Trials")
    return sorted(stage["params"]["progress"]["steps"], key=lambda s: s["bonus"])


def first_crossings(rows, steps):
    for step in steps:
        for row in rows:
            if (
                row[6:8] == (9, 1)
                and row[13] >= step["min_y"]
                and row[12] >= step.get("min_x", float("-inf"))
            ):
                yield step["bonus"], row
                break


def summarize(rows, steps):
    area = [r for r in rows if r[6:8] == (9, 1)]
    # The hacked Grand Star clears action then warps to L25. The earlier
    # normal star is neither sufficient nor necessary to identify the warp.
    hit = next(
        (
            r[0]
            for r in area
            if r[0] > 0
            and r[3] == 0
            and rows[r[0] - 1][3] != 0
            and abs(r[13] - 28713) <= 200
            and (r[12] - 1840) ** 2 + (r[14] + 6752) ** 2 <= 210**2
            and any(x[6] == 25 for x in rows[r[0] + 1 : r[0] + 41])
        ),
        None,
    )
    high = max((r[13] for r in area), default=None)
    milestone = max((n for n, _ in first_crossings(area, steps)), default=0)
    return {
        "a_presses": 0,
        "max_y": high,
        "trial_reached": 64 if hit else milestone,
        "trial_basis": "estimated spatial milestone",
        "stars": max((r[8] for r in area), default=0),
        "grand_star": hit is not None,
        "grand_star_poll": hit,
        "first_star_poll": next((r[0] for r in area if r[8]), None),
        "end_pos": rows[-1][12:15],
        "end_action": hex(rows[-1][3]),
    }


def compile_tracer(directory):
    source = Path(__file__).with_name("abc_trials_tracer.c")
    for name, flags in [
        ("frontend", []),
        ("gfx.so", ["-DBUILD_GFX", "-shared", "-fPIC"]),
        ("input.so", ["-DBUILD_INPUT", "-shared", "-fPIC"]),
    ]:
        subprocess.run(["cc", "-O2", *flags, source, "-o", directory / name, "-ldl"], check=True)


def replay(movie, rom, output, rsp):
    count = samples(movie.read_bytes())
    checked_rom(rom)
    with tempfile.TemporaryDirectory() as tmp:
        tracer = Path(tmp)
        compile_tracer(tracer)
        trace = tracer / "polls.bin"
        env = dict(
            os.environ,
            HOME=tmp,
            XDG_CONFIG_HOME=tmp,
            XDG_DATA_HOME=tmp,
            VIS_M64=str(movie.resolve()),
            VIS_OUT=str(trace),
            VIS_LEAD="1",
            VIS_QUIT_AT=str(count + 1),
        )
        subprocess.run(
            [tracer / "frontend", rom, rsp, tracer / "input.so", tracer / "gfx.so"],
            env=env,
            check=True,
            timeout=max(90, count / 100),
        )
        raw = trace.read_bytes()
        rows = records(raw)
        if len(rows) != count + 2:
            raise ValueError("Incomplete Mupen64Plus trace")
        if output:
            with output.open("xb") as f:
                f.write(raw)
        return rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("movie", type=Path)
    p.add_argument("--rom", type=Path, required=True)
    p.add_argument("--trace", type=Path)
    p.add_argument(
        "--rsp",
        type=Path,
        default=Path("/usr/lib/x86_64-linux-gnu/mupen64plus/mupen64plus-rsp-hle.so"),
    )
    args = p.parse_args()
    rows = replay(args.movie, args.rom, args.trace, args.rsp)
    print(json.dumps(summarize(rows, milestones()), indent=2))


if __name__ == "__main__":
    main()
