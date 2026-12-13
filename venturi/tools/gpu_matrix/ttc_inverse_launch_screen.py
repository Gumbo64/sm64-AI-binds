"""Factor TTC inverse RNG constraints at object calls, never at frame starts.

Each output array contains raw seeds immediately BEFORE the specified draw.
A row of 'pairs' indexes two sets by delay. Take their Cartesian product
with the chosen gate set, then intersect with reachable replay histories.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import torch

if __package__:
    from .state_hash import RNG_FROM_INDEX
else:
    from state_hash import RNG_FROM_INDEX


# Half-open ranges of quantized face yaw restoring the IL position at +148.
YAW_WINDOWS = {
    "S2": ((21136, 21152),),
    "S5": ((2672, 3440), (13696, 14368), (24624, 25296),
           (35536, 36240), (46352, 47136), (57232, 58048)),
}
# Post-update yaw, speed at the last IL redraw, active updates to contact.
# The pause freezes +136..138. S2 redraws at +128 and S5 at +113.
COG_STATE = {"S2": (28800, 0, 17), "S5": (14800, 800, 32)}


def transitions(device):
    seed = torch.as_tensor(RNG_FROM_INDEX.astype(np.int32), device=device)
    a, b, c = (seed.roll(-i) for i in (1, 2, 3))
    accel = torch.where(a % 3 == 0, 42, 13)
    delay = torch.where(b % 2 == 0, 5 + ((30 * c) >> 16), 0)
    target = 200 * (a % 7) * torch.where(b >= 0x7fff, 1, -1)
    dwell = 5 + 20 * (a % 7)
    return seed, accel, delay, target, dwell



# Expected action and f32 coordinates on the IL contact frame.
CONTACT = {
    "S1": (0x4000470, -1519.1929931640625, -2930.980224609375, 1186.9212646484375),
    "S4": (0x4000470, -1520.8695068359375, -2933.162841796875, 1185.3275146484375),
    "S2": (0x8a7, 1126.056640625, -1782.86279296875, -1077.3204345703125),
    "S5": (0x4000470, 960.892578125, -1781.0, -1275.74462890625),
}


def pendulum_indices(table, frame1, frame2, solid_calls=0):
    """Advance past slots 8..10. Frame 2 is +99 plus the delay of slot 11."""
    seed, accel, delay, _, _ = table
    lookup = torch.full((65536,), -1, dtype=torch.long, device=seed.device)
    lookup[seed.long()] = torch.arange(len(seed), device=seed.device)
    first = lookup[frame1]
    prior = []
    for _ in range(3):
        prior.append(first)
        first = (first + 2 + (delay[first] != 0)) % len(seed)
    second = (lookup[frame2] + solid_calls) % len(seed)
    for index in prior:
        redraw = (accel[index] == 42) & (delay[index] == delay[first])
        second = (second + redraw * (2 + (delay[second] != 0))) % len(seed)
    return first, second


def joint(path, star, table, limit):
    """Intersect local conditions with a fixed-pad, continuous WASM census."""
    import csv

    with path.open() as stream:
        rows = list(csv.reader(stream))
    seed, accel, delay, _, _ = table
    if sorted(int(row[0]) for row in rows) != sorted(RNG_FROM_INDEX.tolist()):
        raise ValueError("expected one row per cycle seed")
    data = torch.tensor([[int(x) for x in row[:7]] + [0] * max(0, 7 - len(row))
                         for row in rows], device=seed.device)
    solid_calls = torch.tensor([int(row[-1]) if len(row) in (8, 16) else 0
                                for row in rows], device=seed.device)
    first, second = pendulum_indices(table, data[:, 1], data[:, 4], solid_calls)
    paired = (accel[first] == 42) & (delay[first] <= limit - 117)
    for indices, observed in ((first, data[:, 2:4]), (second[paired], data[paired, 5:7])):
        if not torch.equal(torch.stack((accel[indices], delay[indices]), 1), observed):
            raise ValueError("pre-draw offsets failed WASM parity")
    launch = 117 + delay[first] + delay[second]
    eligible = paired & (accel[second] == 13) & (launch <= limit)
    print("entries", len(rows), "paired", int(paired.sum()), "timing", int(eligible.sum()))
    keep = eligible.nonzero().flatten()
    gate_rows = [rows[i] for i in keep.tolist()]
    if not gate_rows:
        return np.empty((0, 3), dtype=np.int32)
    rolls = torch.tensor([[int(x) for x in row[7:10]] for row in gate_rows],
                         device=seed.device)
    passed = rolls[:, 0] == 4573
    print("IL roll", int(passed.sum()))
    if star in YAW_WINDOWS:
        passed &= yaw_pass(star, rolls[:, 2])
    else:
        passed &= rolls[:, 1] == 22384
    # Angle alone does not imply that Mario reached the object.
    contact = torch.tensor([tuple(map(float, row[10:14])) == CONTACT[star]
                            for row in gate_rows], device=seed.device)
    if (contact & ~passed).any():
        raise ValueError("geometry filter rejected a matching contact")
    keep = keep[passed & contact]
    result = torch.stack((data[keep, 0], seed[first[keep]], seed[second[keep]]), 1)
    print("IL contact", len(result))
    expected_stars = {"S4": 115, "S1": 116, "S2": 117, "S5": 118}[star]
    hits = [int(row[0]) for row in gate_rows if int(row[14]) == expected_stars]
    print("diagnostic star entries", sorted(hits))
    return result[result[:, 0].argsort()].cpu().numpy()


def yaw_pass(star, yaw):
    yaw = yaw & 0xffff
    passed = torch.zeros_like(yaw, dtype=torch.bool)
    for low, high in YAW_WINDOWS[star]:
        passed |= (yaw >= low) & (yaw < high)
    return passed


def cog_gate(star, target):
    """Preimage conditional on this being the final redraw before contact."""
    yaw, speed, steps = COG_STATE[star]
    # A target reached earlier consumes another pair of random numbers.
    # Even a target equal to current speed retriggers on the next update.
    final = (target - speed).abs() > 50 * (steps - 1)
    direction = (target - speed).sign()
    yaw = (yaw + steps * speed + direction * (25 * steps * (steps + 1))) & 0xffff
    return final & yaw_pass(star, yaw)


def verify(directory, accel, delay, target, dwell):
    zero = torch.zeros_like(delay)
    for rel, a, b in ((21, target, zero), (40, dwell, zero),
                      (63, accel, delay), (99, accel, delay)):
        observed = np.fromfile(directory / f"{rel}.bin", dtype="<i2").reshape(-1, 2)
        predicted = torch.stack((a, b), dim=1).cpu().numpy()
        np.testing.assert_array_equal(predicted, observed)
        print(f"+{rel} WASM parity {len(observed)}/{len(observed)}")
    for star in YAW_WINDOWS:
        bins = np.fromfile(directory / f"{star}.yaw", dtype=np.uint8)
        angles = torch.arange(0, 65536, 16, device=delay.device)
        np.testing.assert_array_equal(yaw_pass(star, angles).cpu().numpy(), bins)
        print(f"{star} yaw parity {len(bins)}/{len(bins)}")


def factors(table, limit):
    seed, accel, delay, target, dwell = table
    if not 117 <= limit <= 124:
        raise ValueError("expected launch limit in 117..124")
    result = {}
    # The 42/13 branch only. A second 42 does not produce the IL roll.
    delays = [0, *range(5, limit - 116)]
    for d in delays:
        for name, value in (("first", 42), ("second", 13)):
            result[f"{name}_{d}"] = seed[(accel == value) & (delay == d)].cpu().numpy()
    result["pairs"] = np.array([(a, b) for a in delays for b in delays
                                if 117 + a + b <= limit], dtype=np.int32)
    # At +40 the cube has completed one turn. Dwell 65 gives five
    # 0x4b0 increments by +135 after the dip and six-frame sound timer.
    result["S1"] = result["S4"] = seed[dwell == 65].cpu().numpy()
    for star in COG_STATE:
        result[star] = seed[cog_gate(star, target)].cpu().numpy()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    parser.add_argument("--limit", type=int, choices=range(117, 125), default=122)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--contacts-out", type=Path, help="write joint K seeds as JSON")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--census", type=Path, help="S5.csv etc. from ttc_inverse_trace")
    args = parser.parse_args()
    table = transitions(args.device)
    if args.verify:
        verify(args.verify, *table[1:])
    sets = factors(table, args.limit)
    for name, values in sets.items():
        print(name, values.tolist() if name == "pairs" else len(values))
    if args.census:
        sets["joint"] = joint(args.census, args.census.stem, table, args.limit)
        if args.contacts_out:
            args.contacts_out.write_text(json.dumps(sets["joint"][:, 0].tolist()) + "\n")
    if args.out:
        np.savez_compressed(args.out, **sets)


if __name__ == "__main__":
    main()
