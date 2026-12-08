#!/usr/bin/env python3
"""Cache a finalized, movement-invariant SM64 segment's RNG transition.

Frames are state boundaries in a power-on movie. The entry anchor includes all
preceding controller inputs. Seed writes occur only in discarded measurement
replays. The two-byte format stores a little-endian RNG step count. A nonlinear
file stores 65,536 little-endian outputs indexed by input seed, with a separate
reverse index of u32 offsets followed by u16 input seeds.
"""

from array import array
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import random
import struct
import sys
from tempfile import NamedTemporaryFile

from tas120_explore.rng_toggles.mine_toggle_bank import RNG_INDEX, RNG_CYCLE_LEN, _rng_step


SEEDS = 1 << 16
RNG_CYCLE = tuple(RNG_INDEX)
PROBES = (0, 22026, 0xFFFF, *random.Random(211).sample(range(1, SEEDS - 1), 17))


def _bytes(values):
    if sys.byteorder != "little":
        values = values[:]
        values.byteswap()
    return values.tobytes()


def _array(kind, data):
    values = array(kind)
    values.frombytes(data)
    if sys.byteorder != "little":
        values.byteswap()
    return values


def pad_bytes(pads):
    return b"".join(struct.pack(">Hbb", *pad) for pad in pads)


def content_key(segment, rom_digest, anchor):
    digest = hashlib.sha256(b"venturi-rnglut-v1\0")
    digest.update(bytes.fromhex(rom_digest))
    digest.update(bytes.fromhex(anchor))
    digest.update(segment)
    return digest.hexdigest()


def advance(seed, steps):
    while steps and seed not in RNG_INDEX:
        seed = _rng_step(seed)
        steps -= 1
    if not steps:
        return seed
    return RNG_CYCLE[(RNG_INDEX[seed] + steps) % RNG_CYCLE_LEN]


def affine_steps(probe):
    results = [(seed, probe(seed)) for seed in PROBES]
    start, end = RNG_INDEX[0], RNG_INDEX.get(results[0][1], -1)
    if end < 0:
        return None
    steps = (end - start) % RNG_CYCLE_LEN
    for candidate in range(steps, SEEDS, RNG_CYCLE_LEN):
        if all(advance(seed, candidate) == value for seed, value in results):
            return candidate
    return None


def reverse_index(forward):
    counts = array("I", [0]) * (SEEDS + 1)
    for end in forward:
        counts[end + 1] += 1
    for i in range(SEEDS):
        counts[i + 1] += counts[i]
    next_slot = counts[:]
    seeds = array("H", [0]) * SEEDS
    for start, end in enumerate(forward):
        seeds[next_slot[end]] = start
        next_slot[end] += 1
    return counts, seeds


class RngLut:
    def __init__(self, data, reverse=None):
        if len(data) == 2:
            self.steps = int.from_bytes(data, "little")
            self.forward = None
        elif len(data) == 2 * SEEDS:
            self.steps = None
            self.forward = _array("H", data)
        else:
            raise ValueError("RngLut must be 2 or 131072 bytes")
        self.reverse = None
        if reverse is not None:
            boundary = 4 * (SEEDS + 1)
            if self.forward is None or len(reverse) != boundary + 2 * SEEDS:
                raise ValueError("invalid RngLut reverse index size")
            offsets, seeds = _array("I", reverse[:boundary]), _array("H", reverse[boundary:])
            if (offsets[0] != 0 or offsets[-1] != SEEDS
                    or any(a > b for a, b in zip(offsets, offsets[1:]))
                    or any(self.forward[seeds[i]] != end for end in range(SEEDS)
                           for i in range(offsets[end], offsets[end + 1]))
                    or len(set(seeds)) != SEEDS):
                raise ValueError("invalid RngLut reverse index")
            self.reverse = offsets, seeds

    def __call__(self, seed):
        return self.forward[seed] if self.forward is not None else advance(seed, self.steps)

    def preimage(self, seed):
        if self.reverse is None:
            forward = self.forward if self.forward is not None else array("H", map(self, range(SEEDS)))
            self.reverse = reverse_index(forward)
        offsets, seeds = self.reverse
        return seeds[offsets[seed]:offsets[seed + 1]]

    @classmethod
    def load(cls, metadata, expected_key=None):
        meta = json.loads(metadata.read_text())
        if meta["version"] != 1 or (expected_key is not None and meta["sha256"] != expected_key):
            raise ValueError(f"RngLut content key mismatch in {metadata}")
        data = (metadata.parent / meta["forward"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != meta["forward_sha256"]:
            raise ValueError(f"RngLut checksum mismatch in {metadata}")
        reverse = (metadata.parent / meta["reverse"]).read_bytes() if meta.get("reverse") else None
        return cls(data, reverse)


def _motion(st):
    return (st.level, st.area, st.act, st.action, st.action_state, st.action_timer, st.pos, st.vel, st.yaw,
            st.health, st.stars, st.save_flags, st.course_stars)


class _Replay:
    def __init__(self, emu, anchor, pads, motion, restore):
        self.emu, self.anchor, self.pads, self.motion = emu, anchor, pads, motion
        self.restore = restore

    def __call__(self, seed):
        emu = self.emu
        self.restore(emu.gen, emu.game, self.anchor)
        ctypes.c_uint16.from_address(emu.b + emu.A["gRandomSeed16"]).value = seed
        for pad, baseline in zip(self.pads, self.motion, strict=True):
            emu.game.step_game(pad)
            if _motion(emu.st) != baseline:
                raise ValueError(f"segment movement or progress diverges at seed {seed:#06x}")
        return emu.st.rng


_worker = None


def _init_worker(rom, anchor, pads, motion):
    from venturi_cli import Emu, jc

    global _worker
    _worker = _Replay(Emu(rom), anchor, pads, motion, jc.restore_mutable)


def _range(bounds):
    return array("H", (_worker(seed) for seed in range(*bounds)))


def _atomic(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(data)
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def build(movie, start, end, out, rom, delta_frames=None, workers=4):
    from venturi_cli import CliError, Emu, ROM_FILE, WASM, detect_rom, jc, read_m64
    from sm64_binds import GamePad

    try:
        hdr, pads = read_m64(movie)
        detected, _, problems = detect_rom(hdr, len(pads), rom)
    except CliError as exc:
        raise ValueError(str(exc)) from exc
    if detected != rom or problems or not 0 <= start < end <= len(pads):
        raise ValueError(f"invalid {rom} power-on movie or segment: {problems}")
    with Path(ROM_FILE[rom]).open("rb") as rom_file:
        rom_digest = hashlib.file_digest(rom_file, "sha256").hexdigest()
    anchor_id = hashlib.sha256(pad_bytes(pads[:start])).hexdigest()
    relative = pad_bytes(pads[start:end])
    key = content_key(relative, rom_digest, anchor_id)
    out.mkdir(parents=True, exist_ok=True)
    metadata = out / f"{key}.json"
    core_digest = hashlib.sha256(Path(WASM[rom]).read_bytes()).hexdigest()
    if metadata.exists():
        meta = json.loads(metadata.read_text())
        if meta.get("core_sha256") == core_digest:
            RngLut.load(metadata, key)
            return metadata

    emu = Emu(rom)
    emu.run_to(pads, start)
    anchor = jc.dump_mutable(emu.gen, emu.game)
    rng_in = emu.st.rng
    motion = []
    for pad in pads[start:end]:
        emu.step(pad)
        motion.append(_motion(emu.st))
    rng_out = emu.st.rng
    replay = _Replay(emu, anchor, [GamePad(*p) for p in pads[start:end]], motion, jc.restore_mutable)
    steps = affine_steps(replay)
    if steps is not None and advance(rng_in, steps) != rng_out:
        steps = None

    reverse = None
    if steps is not None:
        data = struct.pack("<H", steps)
    else:
        if delta_frames is None or delta_frames > 5:
            raise ValueError("nonlinear sweeps require a finalized visit/hub within +5f of reference")
        spans = [(i, min(i + 256, SEEDS)) for i in range(0, SEEDS, 256)]
        forward = array("H")
        with ProcessPoolExecutor(max_workers=workers, mp_context=get_context("spawn"),
                                 initializer=_init_worker,
                                 initargs=(rom, anchor, replay.pads, motion)) as pool:
            for chunk in pool.map(_range, spans):
                forward.extend(chunk)
        if forward[rng_in] != rng_out:
            raise ValueError("nonlinear sweep did not reproduce the unmodified reference RNG")
        data = _bytes(forward)
        offsets, seeds = reverse_index(forward)
        reverse = f"{key}.rnglut.rev"
        _atomic(out / reverse, _bytes(offsets) + _bytes(seeds))

    name = f"{key}.rnglut.bin"
    _atomic(out / name, data)
    _atomic(metadata, json.dumps({
        "version": 1, "sha256": key, "rom": rom, "rom_sha256": rom_digest,
        "core_sha256": core_digest, "anchor_sha256": anchor_id,
        "inputs_sha256": hashlib.sha256(relative).hexdigest(),
        "start": start, "end": end, "probe_count": len(PROBES),
        "kind": "affine" if steps is not None else "nonlinear",
        "delta_frames": delta_frames, "forward": name, "reverse": reverse,
        "forward_sha256": hashlib.sha256(data).hexdigest(),
    }, indent=2).encode() + b"\n")
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("movie", type=Path)
    parser.add_argument("start", type=int)
    parser.add_argument("end", type=int)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rom", choices=("jp", "us"), default="jp")
    parser.add_argument("--finalized-delta", type=int, help="Finalized visit/hub delta against its reference")
    parser.add_argument("--workers", type=int, default=min(os.cpu_count() or 1, 16))
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be positive")
    try:
        print(build(args.movie, args.start, args.end, args.out, args.rom,
                    args.finalized_delta, args.workers))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
