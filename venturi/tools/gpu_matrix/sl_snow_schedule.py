"""US k42 diagnostic object schedules. No coin outcomes or snow draws as inputs.

Instrument a disposable copy of the pinned headless WASM in memory. The extra
page is private to the counter. Each frame records pre-snow call count,
cylinder xyz, count, and a validation-only end RNG. Each pop records relative
frame, intra-frame offset and parent xyz before the first draw.
"""
import argparse
import ctypes
from concurrent.futures import ProcessPoolExecutor
import hashlib
import multiprocessing
from pathlib import Path
import re
import struct

from sl_moneybag_trace import jc
from snow_rng_model import US_ADDR

START, END = 101628, 101741
PAGE = 253 << 16
NOTES = Path(jc.BASE_DIR) / "runs/ds_swarm/shared_notes"


def inputs():
    tail = NOTES / "us_v132_m22f_k42_c88_101792_VERIFIED.m64"
    prefix = (NOTES / "seed_k42_30bags_101628.m64").read_bytes()[1024:]
    assert len(prefix) == START * 4 and tail.read_bytes()[1024:].startswith(prefix)
    return jc.load_m64(tail)[1]


def leb(n):
    return bytes([n]) if n < 128 else bytes([128 + n % 128]) + leb(n >> 7)


def decode(data, i):
    n = shift = 0
    while data[i] >= 128:
        n += (data[i] - 128) << shift
        i += 1
        shift += 7
    return n + (data[i] << shift), i + 1


def chunk(data):
    return leb(len(data)) + data


def instrument(wasm):
    # This US build uses padded direct calls to random_u16/float/sign
    # and five random helpers. Body 981 is snow. Body 1680 holds the
    # Moneybag's parent pointer in local 0 at the first of 15 calls.
    calls = re.compile(rb'\x10[\x85-\x87\x9d-\xa1]\x80\x80\x80\x00')
    # i32.const PAGE, i32.load, i32.store. PAGE's LEB sign bit is clear.
    base = b'\x41' + leb(PAGE)
    load = base + b'\x28\x02\x00'
    store = b'\x36\x02'
    inc = base + load + b'\x41\x01\x6a' + store + b'\x00'
    # PAGE+4 is a byte cursor for 16-byte pop records at PAGE+8.
    cursor = base + b'\x28\x02\x04'
    record = cursor + load + store + leb(PAGE + 8)
    for j in (0, 4, 8):
        record += (cursor + b'\x20\x00\x28\x02' + leb(jc.OBJ_oPosX + j)
                   + store + leb(PAGE + 12 + j))
    record += base + cursor + b'\x41\x10\x6a' + store + b'\x04'
    i = 8
    while i < len(wasm):
        section = i
        size, i = decode(wasm, i + 1)
        end = i + size
        if wasm[section] == 10:
            digest = hashlib.sha256(wasm[i:end]).hexdigest()
            if digest != "38ccc0e9eb91fa8173fe532889bee65e61ad959bf134a553018c5f44d9bd6f39":
                raise ValueError("US headless code changed, recheck RNG sites before tracing")
            count, i = decode(wasm, i)
            bodies = []
            for index in range(count):
                size, i = decode(wasm, i)
                body = wasm[i:i+size]
                i += size
                if index == 1680:
                    assert len(calls.findall(body)) == 15
                    pos = calls.search(body).start()
                    body = body[:pos] + record + body[pos:]
                if index != 981:
                    body = calls.sub(lambda m: inc + m[0], body)
                bodies.append(chunk(body))
            assert i == end
            return wasm[:section+1] + chunk(leb(count) + b''.join(bodies)) + wasm[end:]
        i = end
    raise ValueError("missing WASM code")


def collect(wasm, snapshot, pads, seeds, file):
    gen = jc.SM64GameGenerator(wasm)
    game = gen.create_game()
    assert game.memory.data_len(game.store) == PAGE
    game.memory.grow(game.store, 1)
    base = jc.FastState(game, jc.US).base
    counter = base + PAGE
    with file.open("wb") as out:
        for seed in seeds:
            jc.restore_mutable(gen, game, snapshot)
            ctypes.c_uint16.from_address(base + jc.US["gRandomSeed16"]).value = seed
            frames = bytearray()
            pops = bytearray()
            for frame, pad in enumerate(pads, 1):
                ctypes.c_uint64.from_address(counter).value = 0
                game.step_game(pad)
                pre, size = struct.unpack("<II", ctypes.string_at(counter, 8))
                assert size <= 16 * 30
                for pos in range(0, size, 16):
                    pops.extend(bytes([frame]) + ctypes.string_at(counter + 8 + pos, 16))
                frames.extend(struct.pack("<H", pre))
                frames.extend(ctypes.string_at(base + US_ADDR["gSnowCylinderLastPos"], 12))
                frames.extend(ctypes.string_at(base + US_ADDR["gSnowParticleCount"], 2))
                frames.extend(ctypes.string_at(base + jc.US["gRandomSeed16"], 2))
            out.write(struct.pack("<HB", seed, len(pops)//17) + frames + pops)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--limit", type=int, default=65536)
    args = parser.parse_args()
    assert 1 <= args.workers <= min(16, args.limit) and args.limit <= 65536
    args.out.mkdir(exist_ok=False)
    pads = inputs()
    gen = jc.SM64GameGenerator.new(Path(jc.US_ROM).read_bytes())
    original = gen.create_game()
    for pad in pads[:START]:
        original.step_game(pad)
    snapshot = jc.dump_mutable(gen, original)
    wasm = instrument(gen.wasm_bytes)
    ctx = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(args.workers, mp_context=ctx) as pool:
        jobs = [pool.submit(collect, wasm, snapshot, pads[START:END],
                            range(i, args.limit, args.workers), args.out / f"{i}.bin")
                for i in range(args.workers)]
        for job in jobs:
            job.result()


if __name__ == "__main__":
    main()
