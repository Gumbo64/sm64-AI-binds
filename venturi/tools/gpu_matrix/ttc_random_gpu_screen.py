"""Rank all u16 seeds at three TTC decisions under a specified draw schedule.

Offsets count calls BEFORE the respective decision from the same checkpoint.
Use ttc_random_trace.py to measure a US schedule. Other objects can change it.
"""
import argparse
import json
from pathlib import Path
from statistics import median
import time

import torch

if __package__:
    from .state_hash import RNG_NEXT, rng_distance
else:
    from state_hash import RNG_NEXT, rng_distance


def decision(kind, seed):
    """Independent scalar decode for locating draws and validating the device."""
    a = int(RNG_NEXT[seed])
    b = int(RNG_NEXT[a])
    if kind == "pendulum":
        return [42 if a % 3 == 0 else 13,
                0 if b & 1 else 5 + int(30 * (int(RNG_NEXT[b]) / 65536.0))]
    if kind == "cog":
        return [200 * (a % 7) * (1 if b >= 32767 else -1)]
    if kind == "solid":
        return [5 + 20 * (a % 7)]
    raise ValueError(kind)


def locate(kind, event):
    """Use calibration replays only. Reserve the unmodified replay for parity."""
    states = {key: int(key) for key in event["calibration"]}
    candidates = []
    for offset in range(rng_distance(event["before"], event["after"])):
        for slot in event["slots"]:
            if all(event["calibration"][key].get(slot) == decision(kind, seed)
                   for key, seed in states.items()):
                candidates.append((offset, slot))
        states = {key: int(RNG_NEXT[s]) for key, s in states.items()}
    if not candidates:
        raise ValueError(f"no stable draw offset for {kind} at {event['frame']}")
    # First stable instance in RNG call order, independent of pool order.
    offset, slot = min(candidates)
    if sum(s == slot for _, s in candidates) != 1:
        raise ValueError(f"ambiguous {kind} draw for slot {slot}")
    return offset, slot


def calibrate(trace):
    offsets, live = {}, []
    probes = {s: [] for s in trace["probes"]}
    for kind in ("pendulum", "cog", "solid"):
        event = trace["events"][kind]
        offset, slot = locate(kind, event)
        base = rng_distance(trace["seed"], event["before"])
        if base < 0:
            raise ValueError("reference seed outside main RNG cycle")
        offsets[kind] = base + offset
        live.extend(event["slots"][slot])
        for s, data in trace["probes"].items():
            probes[s].extend(data[kind].get(slot, [None]))
        print(kind, "frame", event["frame"], "slot", slot, "offset", offsets[kind])
    return offsets, live, probes


class Screen:
    def __init__(self, device="cuda"):
        self.seeds = torch.arange(65536, device=device)
        # Binary lifting preserves off-cycle states (including 22026).
        table = torch.as_tensor(RNG_NEXT.astype("int64"), device=device)
        self.jump = [table]
        for _ in range(15):
            self.jump.append(self.jump[-1][self.jump[-1]])

    def advance(self, count):
        if not 0 <= count < 65536:
            raise ValueError("draw offset outside 0..65535")
        s = self.seeds
        for bit in range(count.bit_length()):
            if count & (1 << bit):
                s = self.jump[bit][s]
        return s

    def run(self, offsets, target=0, hold=125):
        nxt = self.jump[0]
        p, c, r = (nxt[self.advance(offsets[k])] for k in ("pendulum", "cog", "solid"))
        # random_float is u16/65536. The product with 30 is exact in f32.
        accel = torch.where(p % 3 == 0, 42, 13)
        gate = nxt[p]
        delay = torch.where(gate % 2 == 0, 5 + ((nxt[gate] * 30) >> 16), 0)
        cog = (c % 7) * 200 * torch.where(nxt[c] >= 0x7fff, 1, -1)
        solid = 5 + 20 * (r % 7)
        # Lexicographic: 42 first, earliest motion, requested signed target
        # velocity, requested platform dwell, seed. No route-time estimate.
        key = (42 - accel) * 35 + delay
        key = (key * 2401 + (cog - target).abs()) * 121 + (solid - hold).abs()
        order = torch.argsort(key * 65536 + self.seeds)
        return torch.stack((self.seeds, accel, delay, cog, solid), 1)[order].cpu()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--trace", type=Path)
    mode.add_argument("--offsets", type=int, nargs=3, metavar=("PEND", "COG", "SOLID"))
    parser.add_argument("--target", type=int, default=0, choices=range(-1200, 1201, 200))
    parser.add_argument("--hold", type=int, default=125, choices=range(5, 126, 20))
    parser.add_argument("--out", type=Path, help="all ranked rows as JSON")
    args = parser.parse_args()
    trace = None
    if args.trace:
        trace = json.loads(args.trace.read_text())
        if trace["speed"] != 2:
            parser.error("expected TTC_SPEED_RANDOM (2)")
        offsets, live, probes = calibrate(trace)
    else:
        offsets = dict(zip(("pendulum", "cog", "solid"), args.offsets))
    screen = Screen()
    times = []
    for _ in range(12):
        start = time.perf_counter()
        rows = screen.run(offsets, args.target, args.hold)
        times.append(1000 * (time.perf_counter() - start))
    print(torch.cuda.get_device_name(), "warm ms median/max", median(times[2:]), max(times[2:]))
    print("seed accel delay cog_target solid_delay")
    print(rows[:10])
    if args.out:
        args.out.write_text(json.dumps(rows.tolist()))
    if trace:
        indexed = {s: values for s, *values in rows.tolist()}
        if indexed[trace["seed"]] != live:
            raise ValueError("reference WASM mismatch")
        misses = [s for s, expected in probes.items() if indexed[int(s)] != expected]
        print("reference matched, alternate entry mismatches", len(misses), "/", len(probes))
        if misses:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
