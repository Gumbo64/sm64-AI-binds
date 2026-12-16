"""SM64 random_u16, its reachable cycle, and forward distances."""
from functools import lru_cache
from typing import List, Optional, Tuple

RNG_CYCLE_LEN = 65114


def random_u16(s: int) -> int:
    if s == 22026:
        s = 0
    t = ((s << 8) & 0xFFFF) ^ s
    t = (((t & 0xFF) << 1) ^ (((t & 0xFF) << 8) | (t >> 8))) & 0xFFFF
    n = (t >> 1) ^ 0xFF80
    if t & 1:
        return (n ^ 0x8180) & 0xFFFF
    if n == 43605:
        return 0
    return (n ^ 0x1FF4) & 0xFFFF


@lru_cache(maxsize=1)
def rng_tables() -> Tuple[List[int], List[int]]:
    """Read-only by convention. Off-cycle u16 values have index -1."""
    idx = [-1] * 65536
    seq = []
    seed = 0
    for i in range(RNG_CYCLE_LEN):
        idx[seed] = i
        seq.append(seed)
        seed = random_u16(seed)
    return idx, seq


def build_rng_index():
    return {seed: i for i, seed in enumerate(rng_tables()[1])}


def rng_distance(a: int, b: int) -> Optional[int]:
    if not (0 <= a < 65536 and 0 <= b < 65536):
        return None
    idx, _ = rng_tables()
    ia, ib = idx[a], idx[b]
    if ia < 0 or ib < 0:
        return None
    return (ib - ia) % RNG_CYCLE_LEN


def rng_signed_delta(a: int, b: int) -> Optional[int]:
    d = rng_distance(a, b)
    if d is None:
        return None
    return d if d <= RNG_CYCLE_LEN // 2 else d - RNG_CYCLE_LEN


def forward_rng_calls(source, target):
    """Shortest forward distance, including the rare seeds outside the main cycle."""
    idx, _ = rng_tables()

    seen = set()
    while source != target and idx[source] < 0 and source not in seen:
        seen.add(source)
        source = random_u16(source)
    if source == target:
        return len(seen)
    remaining = rng_distance(source, target)
    return None if remaining is None else len(seen) + remaining
