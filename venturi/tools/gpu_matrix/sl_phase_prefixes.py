"""Reproduce the two fixed SL controller sequences with the existing shell planner."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from sl_shell_inverse_planner import steer, trace


def rebuild(rom, movie, out, start, aim, end, cuts, rates, edits, contact):
    from sl_moneybag_trace import jc

    plan = dict(start=start, aim=aim, end=end, cuts=cuts, rates=rates)
    with TemporaryDirectory() as tmp:
        data = Path(tmp) / "trace.json"
        arc = Path(tmp) / "arc.m64"
        trace(rom, movie, start, end, data)
        steer(rom, movie, json.loads(data.read_text()), [plan], arc)
        header, pads = jc.load_m64(arc)
    if len(pads) != contact:
        raise ValueError("unexpected Red 6 frame")
    for i, dx, dy in edits:
        p = pads[i]
        pads[i] = jc.GamePad(p.button, p.stick_x + dx, p.stick_y + dy)
    jc.save_m64(out, header, pads, rom="us")


def main():
    from sl_moneybag_trace import jc

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("rom", "notes", "export", "out"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    args.out.mkdir()
    header, far = jc.load_m64(args.notes / "us_v123b_m22f_k42_c60_101726_c88_101804_VERIFIED.m64")
    _, hop = jc.load_m64(args.notes / "astra_k42_hop_99c_cf4.m64")
    # The planner needs a guide through its horizon, beyond the measured contact.
    with TemporaryDirectory() as tmp:
        movie = Path(tmp) / "far.m64"
        jc.save_m64(movie, header, far + hop[len(far):], rom="us")
        rebuild(args.rom, movie, args.out / "red42.m64", 101709, 101777, 101820,
                [11, 23, 34, 45, 57], [2048, 1536, 1024, -1536, -512, -1024],
                [(101645, 0, -1)], 101797)
    header, pads = jc.load_m64(args.out / "red42.m64")
    jc.save_m64(args.out / "far62.m64", header, pads[:101726], rom="us")
    rebuild(args.rom, args.export / "k46.m64", args.out / "red46.m64", 101680, 101775,
            101815, [16, 32, 48, 63, 79], [-2048, -512, -2048, 512, 2048, -512],
            [(101645, 2, 0), (101646, -2, 0)], 101809)


if __name__ == "__main__":
    main()
