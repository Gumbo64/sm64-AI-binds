"""Reproduce the v136 JP splice diagnostics using only controller inputs."""

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys


@dataclass(frozen=True)
class Cut:
    donor: str
    digest: str
    start: int
    stop: int
    src_start: int
    src_stop: int
    gate: int  # reference frame after the cut

    @property
    def shift(self):
        return (self.stop - self.start) - (self.src_stop - self.src_start)


BASE = "jp_v136_astra_cf4_120star_129176_268096vi.m64"
BASE_SHA = "51816a6036644295df2febd5d9d4405b6ec984ac1ae156556fbd3a988451404f"
CUTS = {
    "sl_s1": Cut("sl_s1_v45_minus1f_prefix103852.m64",
                 "997ba0ef2c4ac009d495af5a6ca5a30a2263c7dfa8b51b2bb4f29f17b1d80c53",
                 101290, 101519, 103624, 103852, 103976),
    "sl_s5": Cut("sl_s5_v51_minus8f_95star_105685.m64",
                 "f2e4e9cd53d30a0386b45dcec702b6ac2ddc8026f13331c96b8a39dae2ef189d",
                 105055, 105295, 105183, 105415, 106556),
    "ttc_100c_s6": Cut("v37_ttc_100c_s6_1f_122367.m64",
                       "0280964154c4950745645c14564e3c1723f1d5ecf04a28d3580550942dad4674",
                       120698, 122033, 121033, 122367, 122413),
}


def checked(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected source revision: {path}")
    return data


def splice(base, donor, cut):
    """Replace half-open input ranges. Keep the v136 power-on header."""
    hdr = base[:1024]
    a, b = base[1024:], donor[1024:]
    if (len(hdr) != 1024 or len(a) % 4 or len(b) % 4
            or not 0 <= cut.start < cut.stop <= cut.gate <= len(a) // 4
            or not 0 <= cut.src_start < cut.src_stop <= len(b) // 4):
        raise ValueError("Invalid input range or incomplete movie")
    pads = a[:4*cut.start] + b[4*cut.src_start:4*cut.src_stop] + a[4*cut.stop:]
    return with_inputs(hdr, pads)


def with_inputs(header, pads):
    hdr = bytearray(header)
    struct.pack_into("<I", hdr, 12, len(pads) // 2)
    struct.pack_into("<I", hdr, 24, len(pads) // 4)
    return bytes(hdr) + pads


def wdw_bridge(movie):
    """The verified zero-frame stick edit in the SL S5 splice."""
    offset = 1024 + 4 * 105190
    if movie[offset:offset+4] != struct.pack(">Hbb", 0x4000, 79, 11):
        raise ValueError("SL S5 bridge pad does not match")
    return movie[:offset+2] + bytes([78]) + movie[offset+3:]


def trace(path, start, gate):
    import venturi_cli as cli

    _, pads = cli.jc.load_m64(path)
    emu = cli.Emu("jp")
    st = emu.st
    bad_cf = None
    events = []
    for frame, pad in enumerate(pads, 1):
        emu.game.step_game(pad)
        if frame < start:
            continue
        if bad_cf is None and not st.camera_selection_flags & 4:
            bad_cf = frame
        if not events or st.stars != events[-1][1]:
            events.append((frame, st.stars))
        if frame == gate:
            state = dict(frame=frame, level=st.level, area=st.area, gt=st.gt,
                         stars=st.stars, rng=st.rng, cf=st.camera_selection_flags)
    return dict(gate=state, first_cf_loss=bad_cf, stars=events)


def main():
    from midlevel_0f import build_rng_index, RNG_CYCLE_LEN

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", action="store_true",
                        help="Apply the SL S5 stick adjustment and compare WDW 100c entry")
    parser.add_argument("--prefix", action="store_true",
                        help="End the bridge at WDW 100c entry and verify only 100 stars")
    parser.add_argument("notes", type=Path)
    parser.add_argument("name", choices=CUTS)
    parser.add_argument("out", type=Path, help="New diagnostic movie path")
    args = parser.parse_args()
    if args.bridge and args.name != "sl_s5":
        parser.error("--bridge requires sl_s5")
    if args.prefix and not args.bridge:
        parser.error("--prefix requires --bridge")
    cut = CUTS[args.name]
    base = args.notes / BASE
    data = splice(checked(base, BASE_SHA), checked(args.notes / cut.donor, cut.digest), cut)
    gate = cut.gate
    if args.bridge:
        data = wdw_bridge(data)
        gate = 109900
    if args.prefix:
        data = with_inputs(data[:1024], data[1024:1024 + 4 * (gate - cut.shift)])
    with args.out.open("xb") as fp:
        fp.write(data)
    ref = trace(base, cut.start, gate)
    trial = trace(args.out, cut.start, gate - cut.shift)
    idx = build_rng_index()
    diff = idx[trial["gate"]["rng"]] - idx[ref["gate"]["rng"]]
    half = RNG_CYCLE_LEN // 2
    print(json.dumps(dict(reference=ref, trial=trial,
                          delta_calls=(diff + half) % RNG_CYCLE_LEN - half), indent=2), flush=True)
    goals = ["100"] if args.prefix else ["120", "--expect-grand-star"]
    result = subprocess.run(["python3", str(Path(__file__).with_name("venturi_cli.py")),
                             "verify", str(args.out), "--rom", "jp", "--expect-stars",
                             *goals])
    return result.returncode or int(trial["first_cf_loss"] is not None)


if __name__ == "__main__":
    sys.exit(main())
