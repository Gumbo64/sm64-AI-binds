"""US v135 SL timer diagnostics and controller-only midlevel_0f validation.

Frames are consumed input counts in reference coordinates. The diagnostic
counter uses sl_snow_schedule's pinned WASM. Never export from this module.
"""
import argparse
import ctypes
import gzip
import json
from pathlib import Path
import struct

import snow_rng_model as model

JOIN, EXIT = 100626, 102381
WAIT = 100994
START, END = 100900, 102400
BURST = 101653


def inverse(seed, calls):
    """Unique predecessor on the reachable main cycle only."""
    seq, idx = model.rng_cycle()
    return seq[(idx[seed] - calls) % len(seq)]


def bag_count(state):
    import auto_gate_cracker as gate
    from sl_moneybag_trace import BAG
    return sum(o[0] == hex(BAG) for o in gate.objects(state).values())


def measure(state, pads, delay):
    """Read the external counter page and split non-snow and snow draws."""
    import auto_gate_cracker as gate
    from auto_gate_cracker import jc
    import sl_snow_schedule as schedule
    from sl_snow_trace import snow

    counter = state.base + schedule.PAGE
    frames = {}
    for f in range(JOIN + 1, END + 1):
        if f == WAIT + 1 and delay:
            gate.advance(state, [jc.GamePad(0, 0, 0)] * delay)
        before = state.rng
        ctypes.c_uint64.from_address(counter).value = 0
        state.game.step_game(pads[f - 1])
        if f < START:
            continue
        pre, size = struct.unpack("<II", ctypes.string_at(counter, 8))
        if size % 16 or size > 65536 - 8:
            raise ValueError("Bad pop cursor")
        row = gate.state(state)
        if 101450 <= f <= 101730:
            row["bags"] = bag_count(state)
        total = model.rng_distance(before, state.rng)
        pops = []
        for offset in range(0, size, 16):
            skip, *xyz = struct.unpack("<I3f", ctypes.string_at(counter + 8 + offset, 16))
            pops.append(dict(skip=skip, xyz=xyz, seed=model.rng_advance(before, skip)))
        row.update(pre=pre, draws=total, snow_calls=0, pops=pops)
        if state.level == 10:
            obs = snow(state)
            row.update(mode=obs["mode"], last=obs["last"])
            if obs["mode"] == model.MODE_NORMAL:
                row["snow_calls"] = total - pre
            if f == 101012:
                row["initial"] = obs
        frames[f] = row
    return frames


def traces(ref, prefix, out):
    import auto_gate_cracker as gate
    from auto_gate_cracker import jc, mid
    import sl_snow_schedule as schedule

    _, original, _, pads = mid._load_rom_and_pads(ref, "us")
    gen = jc.SM64GameGenerator(schedule.instrument(original.wasm_bytes))
    game = gen.create_game()
    if game.memory.data_len(game.store) != schedule.PAGE:
        raise ValueError("Unexpected memory size")
    game.memory.grow(game.store, 1)
    state = jc.FastState(game, jc.US)
    boot = gate._save_snap(game)
    k = jc.load_m64(prefix)[1]
    if len(k) != JOIN - 22:
        raise ValueError("Expected the k42 prefix ending at 100604")
    for name, head in (("timer", pads[:JOIN]), ("live", k)):
        gate._load_snap(game, boot)
        gate.advance(state, head)
        snap = gate._save_snap(game)
        for d in range(0, -23, -1):
            gate._load_snap(game, snap)
            if name == "timer" and d:
                jc.write_bytes(game, jc.US["gGlobalTimer"], struct.pack("<I", state.gt + d))
            rows = measure(state, pads, 0 if name == "timer" else 22 + d)
            if name == "timer" and d == 0:
                validate_reference(rows)
            with gzip.open(out / f"{name}{d}.json.gz", "wt") as stream:
                json.dump(rows, stream)
            print(name, d, rows[EXIT]["stars"], rows[EXIT]["coins"],
                  [(f, r["pops"][0]) for f, r in rows.items() if r["pops"]][:1],
                  flush=True)


def validate_reference(rows):
    """Reject a different movie before using the hard-coded US frame map."""
    end = rows[EXIT]
    pops = rows[BURST]["pops"]
    if ((end["level"], end["area"], end["stars"], end["cf"] & 4) != (6, 2, 91, 4)
            or rows[BURST - 1]["rng"] != 0x93D6 or len(pops) != 1
            or (pops[0]["skip"], pops[0]["seed"]) != (6, 0x45C0)):
        raise ValueError("Reference does not match the US v135 SL burst and exit")


def read(out, name, d):
    with gzip.open(out / f"{name}{d}.json.gz", "rt") as stream:
        return {int(k): v for k, v in json.load(stream).items()}


def parity(out):
    """Check each observed schedule on CUDA without importing the WASM runtime."""
    import numpy as np
    import torch
    from sl_snow_moneybag_screen import Snow, pop_seeds, rng_step

    nxt = rng_step(torch.arange(65536, device="cuda", dtype=torch.int32))
    paths = sorted(out.glob("*.json.gz"))
    if len(paths) != 46:
        raise ValueError("Expected 23 timer and 23 live schedules")
    for path in paths:
        with gzip.open(path, "rt") as stream:
            rows = {int(k): v for k, v in json.load(stream).items()}
        start = 101012
        block = active_updates(rows, start)
        frames = np.array([[r["pre"], *r["last"], r["snow"]] for r in block])
        gpu = Snow(rows[start]["initial"], frames[None], [rows[start]["rng"]])
        np.testing.assert_array_equal(gpu.run()[0].cpu().numpy(), [r["rng"] for r in block])
        draws = [(rows[f - 1]["rng"], p["skip"], p["seed"])
                 for f in range(start + 1, END + 1) for p in rows[f]["pops"]]
        if draws:
            seeds, skips, expected = torch.tensor(draws, device="cuda").T
            actual = pop_seeds(seeds, skips[:, None], nxt)
            np.testing.assert_array_equal(actual[:, 0].cpu().numpy(), expected.cpu().numpy())
        print(path.name, "matched", len(block), "frames and", len(draws), "pop seeds")


def targets(ref, at, max_skip, schedule=None):
    """Invert the first reference pop, allowing different within-frame offsets.

    For earlier checkpoints, use the observed reference draw schedule up to
    the pop frame. Only the immediate predecessor has no intervening frames.
    """
    if at >= BURST or max_skip < 0:
        raise ValueError("Need a checkpoint before the burst and nonnegative skips")
    first = ref[BURST]["pops"][0]
    if schedule is None:
        schedule = ref
    distance = sum(schedule[f]["draws"] for f in range(at + 1, BURST))
    return [inverse(first["seed"], distance + skip) for skip in range(max_skip + 1)]


def matches(row, ref, d):
    return (row["gt"] == ref["gt"] + d and row["cf"] & 4 == 4
            and all(row[k] == ref[k] for k in ("level", "area", "stars", "mask")))


def delay_for(length, d):
    if length not in (JOIN - 22, JOIN - 4) or not length - JOIN <= d < 0:
        raise ValueError("Offset unreachable from this prefix")
    return JOIN + d - length


def solve(ref, prefix, out, offsets, lo, at, stride, cut=None, observed=False):
    """Use stock midlevel_0f banks and MITM on uninstrumented controller inputs."""
    import auto_gate_cracker as gate
    from auto_gate_cracker import jc, mid

    _, gen, addr, pads = mid._load_rom_and_pads(ref, "us")
    head = jc.load_m64(prefix)[1][:cut]
    control = read(out, "timer", 0)
    # Earlier stage targets assume the reference schedule unless --observed is set.
    wanted = targets(control, at, 15)
    if at < BURST - 1:
        wanted = [wanted[control[BURST]["pops"][0]["skip"]]]
    raw = [(p.button, p.stick_x, p.stick_y) for p in pads[lo:at]]
    modes = mid.parse_modes("stick1,wiggle2,cam")
    state = jc.FastState(gen.create_game(), addr)
    gate.advance(state, head)
    gate.advance(state, pads[JOIN:min(lo, WAIT)])
    menu = gate._save_snap(state.game)
    for d in offsets:
        gate._load_snap(state.game, menu)
        wait = [jc.GamePad(0, 0, 0)] * delay_for(len(head), d)
        if lo >= WAIT:
            gate.advance(state, wait)
            gate.advance(state, pads[WAIT:lo])
        base = gate._save_snap(state.game)
        gate.advance(state, pads[lo:at])
        seed = state.rng
        schedule = read(out, "timer" if cut else "live", d)
        if observed:
            wanted = targets(control, at, 15, schedule)
        expected = schedule[at]
        if seed != expected["rng"] or state.gt != expected["gt"]:
            raise ValueError("Clean replay disagrees with measurement")
        bank, tested, kept = mid._mine_worker((
            "us", lo, at, None, range(lo, at, stride), base, raw, seed, None,
            state.pos, state.level, state.area, state.stars, state.camera_selection_flags,
            True, 25., modes, 64))
        hits = mid.find_mitm_candidates(bank, seed, wanted, mid.build_rng_index())
        result = dict(offset=d, prefix_frames=len(head), tested=tested, kept=kept,
                      seed=seed, targets=wanted,
                      hits=[], shifts=sorted({o["delta_rng"] for site in bank for o in site["options"]}))
        for predicted, edits in hits:
            if not gate.valid_edits(edits, lo, at):
                raise ValueError("Invalid midlevel edit")
            gate._load_snap(state.game, base)
            segment = pads[lo:at]
            for edit in edits:
                for i, pad in enumerate(edit["new_pads"]):
                    segment[edit["start_frame"] - lo + i] = jc.GamePad(*pad)
            gate.advance(state, segment)
            actual = state.rng
            if at <= WAIT:
                gate.advance(state, pads[at:WAIT])
                gate.advance(state, wait)
            gate.advance(state, pads[max(at, WAIT):101650])
            bags = None
            if at <= 101650:
                bags = bag_count(state)
            gate.advance(state, pads[max(at, 101650):101664])
            coins = state.coins
            gate.advance(state, pads[101664:EXIT])
            final = gate.state(state)
            result["hits"].append(dict(edits=edits, predicted=predicted, actual=actual,
                                       coins=coins, bags=bags, final=final,
                                       exit_match=matches(final, control[EXIT], d)))
        suffix = "_observed" if observed else ""
        path = out / f"bank{len(head)}_{lo}_{at}_{d}{suffix}.json"
        with path.open("x") as stream:
            json.dump(result, stream)
        print(d, tested, kept, len(result["shifts"]), len(hits),
              sum(h["exit_match"] for h in result["hits"]), flush=True)


def input_index(frame, length, d):
    """Map a reference pad index past the splice and any act-select wait."""
    return frame + (d if frame >= WAIT else length - JOIN)


def replay(ref, prefix, out, offsets, cut=None, edits=()):
    """Fresh power-on game per offset. No snapshots, counters or memory writes."""
    import auto_gate_cracker as gate
    from auto_gate_cracker import jc, mid

    _, gen, addr, pads = mid._load_rom_and_pads(ref, "us")
    head = jc.load_m64(prefix)[1][:cut]
    control = read(out, "timer", 0)
    for d in offsets:
        delay = delay_for(len(head), d)
        movie = gate.splice(head, pads, JOIN, WAIT, delay)
        if edits:
            if not gate.valid_edits(edits, JOIN, BURST - 1):
                raise ValueError("Invalid edit boundaries")
            for edit in edits:
                for i, pad in enumerate(edit["new_pads"]):
                    f = edit["start_frame"] + i
                    movie[input_index(f, len(head), d)] = jc.GamePad(*pad)
        state = jc.FastState(gen.create_game(), addr)
        gate.advance(state, movie[:len(head)])
        cf = state.camera_selection_flags
        start = gate.state(state)
        first_coin_diff = None
        for f, pad in enumerate(movie[len(head):EXIT + d], len(head) + 1 - d):
            state.game.step_game(pad)
            cf &= state.camera_selection_flags
            if f >= 101012 and first_coin_diff is None and state.coins != control[f]["coins"]:
                first_coin_diff = f
        row = gate.state(state)
        passed = bool(cf & 4 and matches(row, control[EXIT], d))
        result = dict(offset=d, delay=delay, start=start, final=row, passed=passed,
                      camera_ok=bool(cf & 4), first_coin_diff=first_coin_diff)
        if passed:
            for f, pad in enumerate(movie[EXIT + d:], EXIT + d + 1):
                state.game.step_game(pad)
                if (state.level == 34 and state.action == 0x1909 and state.stars == 120
                        and state.camera_selection_flags & 4):
                    result.update(grand=f, end=gate.state(state))
                    break
        print(json.dumps(result), flush=True)


def active_updates(rows, start):
    """Fold draws during frozen snow into the next update's pre count."""
    block = []
    pending = 0
    for f in range(start + 1, max(rows) + 1):
        row = rows[f]
        if row.get("mode") != model.MODE_NORMAL:
            break
        if not row["snow_calls"]:
            pending += row["draws"]
            continue
        block.append(dict(row, pre=row["pre"] + pending))
        pending = 0
    return block


def summary(out):
    """Contrast timer-only schedules with the real prefix, in reference time."""
    ref = read(out, "timer", 0)
    for d in range(-1, -23, -1):
        timer = read(out, "timer", d)
        live = read(out, "live", d)

        def first(key):
            return next((f for f in timer if timer[f][key] != ref[f][key]), None)

        def first_bag_difference(rows):
            return next((f for f in rows if "bags" in rows[f]
                         and rows[f]["bags"] != ref[f]["bags"]), None)

        def delta(key):
            return sum(timer[f][key] - ref[f][key] for f in range(101012, BURST))

        def preimages(rows):
            # Hold each observed pop's frame and skip fixed. This is a seed
            # requirement, never evidence that those objects will still exist.
            return [dict(frame=f, skip=p["skip"], xyz=p["xyz"], actual=p["seed"],
                         required=inverse(ref[BURST]["pops"][0]["seed"], p["skip"]))
                    for f, r in rows.items() if 101600 <= f <= 101664 for p in r["pops"]]

        print(json.dumps(dict(offset=d, rng=first("rng"), snow=first("snow"),
                              timer_bag_diff=first_bag_difference(timer),
                              live_bag_diff=first_bag_difference(live),
                              timer_targets_101628=targets(ref, 101628, 15, timer),
                              live_targets_101628=targets(ref, 101628, 15, live),
                              at_101014=timer[101014]["snow_calls"] - ref[101014]["snow_calls"],
                              snow_delta=delta("snow_calls"), total_delta=delta("draws"),
                              first_coin_diff=first("coins"), timer_pops=preimages(timer),
                              live_pops=preimages(live), live_exit=live[EXIT])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("trace", "gpu", "summary", "solve", "replay"):
        cmd = commands.add_parser(name)
        cmd.add_argument("out", type=Path)
        if name in ("gpu", "summary"):
            continue
        cmd.add_argument("ref", type=Path)
        cmd.add_argument("prefix", type=Path)
        if name == "trace":
            continue
        cmd.add_argument("--offset", type=int, choices=range(-22, 0), action="append")
        cmd.add_argument("--cut", type=int, choices=[100622], help="BoB -4 prefix cut")
        if name == "solve":
            cmd.add_argument("--lo", type=int, default=101552)
            cmd.add_argument("--at", type=int, default=BURST - 1)
            cmd.add_argument("--stride", type=int, default=5)
            cmd.add_argument("--observed", action="store_true",
                             help="invert the shifted schedule at skips 0 through 15")
        else:
            cmd.add_argument("--bank", type=Path)
            cmd.add_argument("--hit", type=int, default=0)
    args = parser.parse_args()
    if args.action == "gpu":
        parity(args.out)
    elif args.action == "summary":
        summary(args.out)
    elif args.action == "trace":
        args.out.mkdir(parents=True, exist_ok=False)
        traces(args.ref, args.prefix, args.out)
    else:
        offsets = args.offset or range(-4 if args.cut else -22, 0)
        if args.action == "solve":
            if (not JOIN <= args.lo < args.at < BURST or args.at < START
                    or args.stride < 1 or args.lo < WAIT < args.at):
                parser.error("need a positive stride and a window before or after the menu wait")
            solve(args.ref, args.prefix, args.out, offsets, args.lo, args.at, args.stride,
                  args.cut, args.observed)
        else:
            edits = ()
            if args.bank:
                bank = json.loads(args.bank.read_text())
                if bank["prefix_frames"] != (args.cut or JOIN - 22):
                    parser.error("bank prefix length does not match --cut")
                offsets = [bank["offset"]]
                edits = bank["hits"][args.hit]["edits"]
            replay(args.ref, args.prefix, args.out, offsets, args.cut, edits)


if __name__ == "__main__":
    main()
