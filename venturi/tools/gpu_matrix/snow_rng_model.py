"""Exact model of `envfx_snow.c` RNG consumption (no dependencies).

In SL and CCM, snow adds a variable number of RNG calls. Each update of `envfx_update_snow_normal` draws 2
values per live snowflake and 3 per respawned one, and whether a flake is
alive depends on the values it drew earlier.  This module is a line-by-line
port of that update (`sm64-port/src/game/envfx_snow.c`) in pure Python with
f32 rounding after every float operation, so it runs in the replay venv next
to the WASM game and is the reference the vectorized kernel
(`snow_rng_kernel.py`) is tested against.

Frame model.  One game frame draws `pre` values (object behaviors), then the
snow update draws `2*alive + 3*dead` values, then `post` values (0 in the k42 SL window).  `solve_frame` recovers that split from two consecutive
RAM observations by matching the particle buffer bit for bit.
"""
from __future__ import annotations

import struct
from typing import Dict, List, Optional, Sequence, Tuple

MODE_NONE, MODE_NORMAL, MODE_WATER, MODE_BLIZZARD = 0, 1, 2, 3
PARTICLE_SIZE = 56          # sizeof(struct EnvFxParticle)
OFF_ALIVE, OFF_X, OFF_Y, OFF_Z = 0, 4, 8, 12
MAX_PARTICLES = 140

# build/us_web_headless/sm64.map. Validated for US only.
US_ADDR = dict(gEnvFxMode=0xB09E7C, gSnowParticleMaxCount=0xB09E7E, gSnowParticleCount=0xB09E80,
               gEnvFxBuffer=0xB09E84, gSnowCylinderLastPos=0xB09E88, gGlobalTimer=0xB09E94)


def addresses(global_timer: int) -> Dict[str, int]:
    """Snow symbol addresses for a build whose `gGlobalTimer` is at `global_timer`."""
    d = global_timer - US_ADDR["gGlobalTimer"]
    return {k: v + d for k, v in US_ADDR.items()}


_F32 = struct.Struct("<f")


def f32(x: float) -> float:
    return _F32.unpack(_F32.pack(x))[0]


def s16(x: int) -> int:
    return ((int(x) + 0x8000) & 0xFFFF) - 0x8000


def s32(x: int) -> int:
    return ((int(x) + 0x80000000) & 0xFFFFFFFF) - 0x80000000


def rng_next(s: int) -> int:
    """`random_u16` (behavior_script.c): the new seed, which is also the value returned."""
    if s == 22026:
        s = 0
    t1 = (((s & 0xFF) << 8) ^ s) & 0xFFFF
    s = ((t1 & 0xFF) << 8) + ((t1 & 0xFF00) >> 8)
    t1 = (((t1 & 0xFF) << 1) ^ s) & 0xFFFF
    t2 = (t1 >> 1) ^ 0xFF80
    if t1 & 1 == 0:
        return 0 if t2 == 43605 else t2 ^ 0x1FF4
    return t2 ^ 0x8180


def rng_advance(s: int, n: int) -> int:
    for _ in range(n):
        s = rng_next(s)
    return s


_CYCLE: Optional[Tuple[List[int], Dict[int, int]]] = None


def rng_cycle() -> Tuple[List[int], Dict[int, int]]:
    """The 65,114-long main cycle from seed 0 and each member's index."""
    global _CYCLE
    if _CYCLE is None:
        seq, s = [], 0
        while True:
            seq.append(s)
            s = rng_next(s)
            if s == 0:
                break
        _CYCLE = (seq, {v: i for i, v in enumerate(seq)})
    return _CYCLE


def rng_distance(a: int, b: int) -> Optional[int]:
    """Calls from seed `a` to seed `b` (None when either is off the main cycle)."""
    seq, idx = rng_cycle()
    if a not in idx or b not in idx:
        return None
    return (idx[b] - idx[a]) % len(seq)


def alive(x: int, y: int, z: int, cx: int, cy: int, cz: int) -> bool:
    """`envfx_is_snowflake_alive`: i32 arithmetic, wrapping like the compiled game."""
    dx, dz = s32(x - cx), s32(z - cz)
    if s32(s32(dx * dx) + s32(dz * dz)) > 90000:
        return False
    return not (y < cy - 201 or cy + 201 < y)


def _trunc(v: float) -> int:
    return int(v)  # C float -> s32 conversion truncates toward zero


def update_particle(mode: int, p: Sequence[int], cyl: Sequence[int], delta: Sequence[int], seed: int):
    """One snowflake's update.  Returns `((x, y, z), seed, calls)`."""
    x, y, z = p
    cx, cy, cz = cyl
    if not alive(x, y, z, cx, cy, cz):
        seed = rng_next(seed)
        r1 = seed / 65536.0
        seed = rng_next(seed)
        r2 = seed / 65536.0
        seed = rng_next(seed)
        r3 = seed / 65536.0
        if mode == MODE_WATER:
            nx = _trunc(f32(f32(f32(400.0 * r1) - 200.0) + cx))
            nz = _trunc(f32(f32(f32(400.0 * r2) - 200.0) + cz))
            ny = _trunc(f32(f32(f32(400.0 * r3) - 200.0) + cy))
        else:
            nx = _trunc(f32(f32(f32(f32(400.0 * r1) - 200.0) + cx) + s16(delta[0] * 2)))
            nz = _trunc(f32(f32(f32(f32(400.0 * r2) - 200.0) + cz) + s16(delta[2] * 2)))
            if mode == MODE_BLIZZARD:
                ny = _trunc(f32(f32(f32(400.0 * r3) - 200.0) + cy))
            else:
                ny = _trunc(f32(f32(200.0 * r3) + cy))
        return (nx, ny, nz), seed, 3
    if mode == MODE_WATER:
        return (x, y, z), seed, 0
    seed = rng_next(seed)
    r1 = seed / 65536.0
    seed = rng_next(seed)
    r2 = seed / 65536.0
    ex = f32(f32(f32(r1 * 2.0) - 1.0) + s16(_trunc(delta[0] / 1.2)))
    ez = f32(f32(f32(r2 * 2.0) - 1.0) + s16(_trunc(delta[2] / 1.2)))
    fall = 5 if mode == MODE_BLIZZARD else 2
    if mode == MODE_BLIZZARD:
        ex = f32(ex + 20.0)
    nx = _trunc(f32(x + ex))
    ny = s32(y - (fall - s16(_trunc(delta[1] * 0.8))))
    nz = _trunc(f32(z + ez))
    return (nx, ny, nz), seed, 2


def snow_update(mode: int, particles: Sequence[Sequence[int]], count: int, last: Sequence[int],
                cyl: Sequence[int], seed: int, stop_on: Optional[Sequence[Sequence[int]]] = None):
    """`envfx_update_snow_{normal,blizzard,water}` over the first `count` flakes.

    Returns `(particles, seed, calls)`; with `stop_on` (the observed buffer)
    returns None as soon as a flake differs from it.
    """
    delta = (0, 0, 0) if mode == MODE_WATER else tuple(s32(cyl[i] - last[i]) for i in range(3))
    out = [tuple(p) for p in particles]
    calls = 0
    for i in range(count):
        out[i], seed, n = update_particle(mode, out[i], cyl, delta, seed)
        if stop_on is not None and out[i] != tuple(stop_on[i]):
            return None
        calls += n
    return out, seed, calls


def next_count(mode: int, count: int, max_count: int, timer: int) -> int:
    """`envfx_update_snowflake_count` for the modes that ignore Mario (normal, blizzard)."""
    if mode == MODE_NORMAL and max_count > count and (timer & 0x3F) == 0:
        return count + 5
    return count


def solve_frame(mode: int, before: dict, after: dict, total: int, max_pre: Optional[int] = None) -> Optional[dict]:
    """Splits one frame's `total` RNG calls into `pre + snow + post`.

    `before`/`after` are RAM observations (`particles`, `count`, `last`,
    `rng`).  The snow update ran iff the buffer or cylinder changed; the split
    is the unique `pre` whose simulated buffer equals `after` bit for bit.
    Returns None when no split reproduces the observation.
    """
    n = after["count"]
    same = (before["particles"] == after["particles"] and before["last"] == after["last"]
            and before["count"] == n)
    if mode not in (MODE_NORMAL, MODE_BLIZZARD) or same:
        return dict(ran=False, pre=total, snow=0, post=0, cyl=list(after["last"]), count=n)
    cyl = after["last"]
    hits = []
    seed = before["rng"]
    limit = total if max_pre is None else min(total, max_pre)
    for pre in range(limit + 1):
        r = snow_update(mode, before["particles"], n, before["last"], cyl, seed, stop_on=after["particles"])
        if r is not None and pre + r[2] <= total:
            hits.append(dict(ran=True, pre=pre, snow=r[2], post=total - pre - r[2], cyl=list(cyl), count=n))
        seed = rng_next(seed)
    if not hits:
        return None
    # A second split can only reproduce every flake by coincidence; prefer no trailing calls.
    hits.sort(key=lambda h: (h["post"], h["pre"]))
    hits[0]["ambiguous"] = len(hits) - 1
    return hits[0]


def read_snow(read, addr: Dict[str, int]) -> dict:
    """Snow state from RAM.  `read(address, length) -> bytes` reads linear memory."""
    mode = struct.unpack("<b", read(addr["gEnvFxMode"], 1))[0]
    max_count, count = struct.unpack("<hh", read(addr["gSnowParticleMaxCount"], 2) + read(addr["gSnowParticleCount"], 2))
    buf = struct.unpack("<I", read(addr["gEnvFxBuffer"], 4))[0]
    last = list(struct.unpack("<3i", read(addr["gSnowCylinderLastPos"], 12)))
    particles: List[Tuple[int, int, int]] = []
    if mode in (MODE_NORMAL, MODE_WATER, MODE_BLIZZARD) and buf and 0 < max_count <= MAX_PARTICLES:
        raw = read(buf, max_count * PARTICLE_SIZE)
        particles = [struct.unpack_from("<3i", raw, i * PARTICLE_SIZE + OFF_X) for i in range(max_count)]
    return dict(mode=mode, max_count=max_count, count=count, last=last, particles=particles)
