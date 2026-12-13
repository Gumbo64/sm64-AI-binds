"""Independently compare scalar snow RNG against every WASM schedule row."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import struct

import snow_rng_model as snow


def check(path, initial):
    seen = []
    with path.open("rb") as source:
        while header := source.read(3):
            seed, pops = struct.unpack("<HB", header)
            seen.append(seed)
            rng = seed
            last = initial["last"]
            particles = initial["particles"]
            for frame in range(101629, 101742):
                pre, x, y, z, count, expected = struct.unpack("<HiiiHH", source.read(18))
                cyl = x, y, z
                particles, rng, _ = snow.snow_update(
                    snow.MODE_NORMAL, particles, count, last, cyl, snow.rng_advance(rng, pre))
                assert rng == expected, (seed, frame, rng, expected)
                last = cyl
            source.seek(pops*17, 1)
    return seen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    initial = json.loads(args.reference.read_text())["rows"][628]
    shards = list(args.directory.glob("*.bin"))
    with ProcessPoolExecutor(max_workers=min(16, len(shards))) as pool:
        jobs = [pool.submit(check, path, initial) for path in shards]
        seeds = sorted(seed for job in jobs for seed in job.result())
    assert seeds == list(range(65536))
    print("Scalar RNG parity for all 65536 seeds over 113 frames")


if __name__ == "__main__":
    main()
