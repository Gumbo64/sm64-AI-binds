"""Diagnostic only. Trace census hits from the actual downtown snapshot. Never writes movies."""
import argparse
import ctypes
import json
from pathlib import Path

from jp_wdw_downtown import ENTRY
from jp_prop_audit import NOSAVE_SHA


def entry_seeds(report):
    if (report["rom"], report["from"], report["to"]) != ("jp", ENTRY + 8, 111635):
        raise ValueError("expected the JP downtown census")
    return sorted({row["seed"] for row in report["passing"] if row["dgt"] == -8})


def probe(movie, seeds):
    import hashlib
    import venturi_cli as cli
    import seed_census as census
    from midlevel_0f import build_rng_index
    from jp_postsl_splice import with_inputs

    raw = movie.read_bytes()
    prefix = with_inputs(raw[:1024], raw[1024:1024 + 4 * ENTRY])
    if hashlib.sha256(prefix).hexdigest() != NOSAVE_SHA:
        raise ValueError("expected the verified 58-coin prefix")
    _, pads = cli.jc.load_m64(str(movie))
    e = cli.Emu("jp")
    s = e.st
    for pad in pads[:ENTRY]:
        e.game.step_game(pad)
    save, load = census._snap_api()
    snap = save(e.game)
    index = build_rng_index()
    start = index[s.rng]
    for seed in seeds:
        load(e.game, snap)
        census._poke(s, "gRandomSeed16", seed, ctypes.c_uint16)
        row = {"diagnostic_seed": hex(seed), "index": index.get(seed), "camera_ok": True}
        if seed in index:
            row["delta"] = (index[seed] - start + 32557) % 65114 - 32557
        for f, pad in enumerate(pads[ENTRY:], ENTRY + 1):
            e.game.step_game(pad)
            if not s.camera_selection_flags & 4:
                row["camera_ok"] = False
            if f in (110911, 111094, 111368, 111627):
                row[f] = [hex(s.rng), s.coins, s.stars]
            if f == 111627 and s.stars < 102:
                break
            if cli._is_grand_star(s):
                row["grand_action"] = f
                break
        row["stars"] = s.stars
        yield row


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("trial", type=Path)
    p.add_argument("census", type=Path)
    args = p.parse_args()
    for result in probe(args.trial, entry_seeds(json.loads(args.census.read_text()))):
        print(json.dumps(result), flush=True)
