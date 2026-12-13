"""Trace the two downtown Skeeters on fixed v136 recordings from power-on."""
import argparse
import json
import struct
from pathlib import Path

from jp_postsl_splice import BASE, BASE_SHA, checked, with_inputs
from jp_prop_audit import NOSAVE_SHA

ENTRY = 110722
DELAY = 109798  # idle frame before walking to the painting
CHECKS = (109535, 109900, 110730, 110919, 111102, 111124, 111315, 111376, 111635)


def extend(base, prefix, delay=0):
    """Join after the downtown transition, optionally delaying the first walking input."""
    if len(prefix) != 1024 + 4 * ENTRY or len(base) != 1024 + 4 * 129176:
        raise ValueError("unexpected recording length")
    if delay not in (0, 1, 2):
        raise ValueError("expected zero, one or two neutral polls")
    at = 1024 + 4 * DELAY
    if prefix[at:at + 4] != struct.pack(">Hbb", 0, -23, 52):
        raise ValueError("unexpected walking input")
    return with_inputs(base[:1024], prefix[1024:at] + bytes(delay * 4) + prefix[at:]
                       + base[1024 + 4 * (ENTRY + 8):])


def group(objects, parents):
    return {o["slot"]: o["parent_slot"] for o in objects
            if o["bhv"] == "0x007f5380" and o["coin_value"] == 1
            and o["parent_slot"] in parents}


def trace(path, shift):
    import venturi_cli as cli
    from midlevel_0f import build_rng_index

    _, pads = cli.jc.load_m64(str(path))
    e = cli.Emu("jp")
    s = e.st
    index = build_rng_index()
    parents = set()
    live = {}
    events = []
    states = {}
    for f, pad in enumerate(pads[:CHECKS[-1] - shift], 1):
        e.game.step_game(pad)
        if f < 105055:
            continue
        if not s.camera_selection_flags & 4:
            raise ValueError(f"camera bit lost at {f}")
        ref = f + (8 if shift and f < DELAY else shift)
        if ref in CHECKS:
            states[f] = [s.stars, s.coins, hex(s.rng), index.get(s.rng), s.camera_selection_flags]
        if 110919 <= ref <= 111376:
            objects = e.objects()
            parents.update(o["slot"] for o in objects if o["bhv"] == "0x007fa300"
                           and o["slot"] in (74, 75))
            now = group(objects, parents)
            for slot in sorted(now.keys() - live.keys()):
                events.append([f, "spawn", now[slot], slot])
            for slot in sorted(live.keys() - now.keys()):
                events.append([f, "gone", live[slot], slot, s.coins - previous])
            live = now
        previous = s.coins
    return {"states": states, "events": events, "remaining": live}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("swarm", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    base = args.swarm / "shared_notes" / BASE
    prefix = args.swarm / "astra_jp_120star_prop_wr" / "jp_v136_sl5_m8_100star_wdw58_110722_nosave_PREFIX.m64"
    data = checked(base, BASE_SHA)
    short = checked(prefix, NOSAVE_SHA)
    args.out.mkdir(parents=True, exist_ok=True)
    print(json.dumps({"base": trace(base, 0)}), flush=True)
    for delay in (0, 1, 2):
        path = args.out / f"diagnostic_delay{delay}.m64"
        path.write_bytes(extend(data, short, delay))
        print(json.dumps({path.name: trace(path, 8 - delay)}), flush=True)


if __name__ == "__main__":
    main()
