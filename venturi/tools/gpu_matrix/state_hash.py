"""Canonical StateHash extraction, exact SM64 RNG LUT, and Course Coupling Profiles.

Supports ALL 10 RNG / `gGlobalTimer` / object-state-coupled SM64 courses:
  TTC, LLL, BBH, WF, HMC, JRB, SSL, SL, WDW, RR.
"""

from __future__ import annotations

import ctypes
from dataclasses import asdict, dataclass, field
import hashlib
import struct
from typing import Any, Dict, List, Optional, Tuple
import numpy as np


# ---------------------------------------------------------------------------
# Fast zero-overhead SM64Game snapshot & RAM helpers (mutable stack + heap only)
# ---------------------------------------------------------------------------

def _mem_base(game: Any) -> int:
    return int(ctypes.cast(game.memory.data_ptr(game.store), ctypes.c_void_p).value)


def save_snapshot(game: Any) -> Tuple[bytes, bytes, int]:
    """Snapshot mutable WASM linear memory (stack + heap, skipping constant `.rodata`)."""
    ro = game.read_only
    total = game.memory.data_len(game.store)
    base = _mem_base(game)
    stack_len = ro.start if ro.stop > ro.start else 0
    heap_start = ro.stop if ro.stop > ro.start else 0
    heap_len = total - heap_start
    stack = ctypes.string_at(base, stack_len) if stack_len > 0 else b""
    heap = ctypes.string_at(base + heap_start, heap_len)
    return (stack, heap, heap_start)


def load_snapshot(game: Any, snap: Tuple[bytes, bytes, int]) -> None:
    """Restore mutable WASM linear memory snapshot via C `memmove`."""
    stack, heap, heap_start = snap
    base = _mem_base(game)
    if stack:
        ctypes.memmove(base, stack, len(stack))
    if heap:
        ctypes.memmove(base + heap_start, heap, len(heap))


def read_mem(game: Any, addr: int, length: int) -> bytes:
    return ctypes.string_at(_mem_base(game) + addr, length)


def write_mem(game: Any, addr: int, data: bytes) -> None:
    ctypes.memmove(_mem_base(game) + addr, data, len(data))

# ---------------------------------------------------------------------------
# Exact SM64 16-bit PRNG (`src/engine/behavior_script.c: random_u16`)
# ---------------------------------------------------------------------------

def random_u16_step(seed: int) -> int:
    """Bit-exact port of SM64 `u16 random_u16(void)`."""
    s = seed & 0xFFFF
    if s == 22026:
        s = 0
    temp1 = ((s & 0x00FF) << 8) ^ s
    s = ((temp1 & 0x00FF) << 8) + ((temp1 & 0xFF00) >> 8)
    temp1 = (((temp1 & 0x00FF) << 1) ^ s) & 0xFFFF
    temp2 = ((temp1 >> 1) ^ 0xFF80) & 0xFFFF
    if (temp1 & 1) == 0:
        if temp2 == 43605:
            s = 0
        else:
            s = temp2 ^ 0x1FF4
    else:
        s = temp2 ^ 0x8180
    return s & 0xFFFF


def _build_rng_tables() -> Tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """Precompute 65,536-entry RNG transition LUT + main 65,114-cycle index map."""
    nxt = np.empty(65536, dtype=np.uint16)
    for i in range(65536):
        nxt[i] = random_u16_step(i)

    # Trace main cycle starting from seed 0 (length 65,114 in SM64).
    idx = np.full(65536, -1, dtype=np.int32)
    order: List[int] = []
    cur = 0
    step = 0
    while idx[cur] == -1:
        idx[cur] = step
        order.append(cur)
        cur = int(nxt[cur])
        step += 1
    cycle_arr = np.array(order, dtype=np.uint16)
    return nxt, idx, cycle_arr, len(order)


RNG_NEXT, RNG_INDEX, RNG_FROM_INDEX, RNG_CYCLE_LEN = _build_rng_tables()
assert RNG_CYCLE_LEN == 65114, f"Expected SM64 RNG cycle 65114, got {RNG_CYCLE_LEN}"


def rng_distance(src_seed: int, dst_seed: int) -> int:
    """Forward RNG ticks from `src_seed` to `dst_seed` on the 65,114 cycle (-1 if off-cycle)."""
    i0 = int(RNG_INDEX[src_seed & 0xFFFF])
    i1 = int(RNG_INDEX[dst_seed & 0xFFFF])
    if i0 < 0 or i1 < 0:
        return 0 if (src_seed & 0xFFFF) == (dst_seed & 0xFFFF) else -1
    return (i1 - i0) % RNG_CYCLE_LEN


# ---------------------------------------------------------------------------
# Generalized Course Coupling Profiles (all 10 coupled SM64 courses)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CourseCouplingProfile:
    """Describes what entry state variables couple into a course's star executions."""

    name: str
    level_id: int
    course_num: int
    coupling_mode: str  # "ttc_random" | "gt_phase" | "rng_only" | "rng_and_gt"
    use_rng: bool
    use_gt: bool
    gt_modulus: int  # 0 = exact gt, >0 = fold gGlobalTimer % gt_modulus
    use_ttc_speed: bool = False
    use_obj_sig: bool = True
    # Dominant moving-object behavior group tag (for live RAM signature hashing)
    obj_sig_kind: str = "generic_active"
    # Intra-course hard star prerequisites: target -> list of required star labels
    star_prereqs: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    # Legal 100c companion stars (strict 100c-first)
    coin100_companions: Tuple[str, ...] = ()
    # Representative star targets in this course
    stars: Tuple[str, ...] = ("S1", "S2", "S3", "S4", "S5", "S6")
    notes: str = ""


COURSE_PROFILES: Dict[str, CourseCouplingProfile] = {
    "TTC": CourseCouplingProfile(
        name="TTC",
        level_id=14,
        course_num=14,
        coupling_mode="ttc_random",
        use_rng=True,
        use_gt=False,
        gt_modulus=0,
        use_ttc_speed=True,
        use_obj_sig=True,
        obj_sig_kind="ttc_mechanisms",
        star_prereqs={},
        coin100_companions=("S6", "S5", "S4", "S3"),
        stars=("S1", "S2", "S3", "S4", "S5", "S6"),
        notes=(
            "TTC_SPEED_RANDOM (ttc_speed=2): 1,189 RNG ticks in 100c+S6, pure entry RNG "
            "(rng=True, gt=False) on V102..V105. Clock hand at entry sets ttc_speed."
        ),
    ),
    "LLL": CourseCouplingProfile(
        name="LLL",
        level_id=22,
        course_num=7,
        coupling_mode="gt_phase",
        use_rng=False,
        use_gt=True,
        gt_modulus=360,  # Dominant LLL moving/sinking/tilting platform cycle harmonic
        use_obj_sig=True,
        obj_sig_kind="lll_platforms",
        star_prereqs={},
        coin100_companions=("S5", "S3", "S6", "S1"),
        stars=("S1", "S2", "S3", "S4", "S5", "S6"),
        notes=(
            "V048..V052 5-pack is 100% pure gGlobalTimer phase (gt=True, rng=False): "
            "sink/drawbridge/log/elevator cycles. V053 100c+S5 has JP shell wall-bonk (reroute S3)."
        ),
    ),
    "BBH": CourseCouplingProfile(
        name="BBH",
        level_id=4,
        course_num=5,
        coupling_mode="rng_and_gt",
        use_rng=True,
        use_gt=True,
        gt_modulus=256,
        use_obj_sig=True,
        obj_sig_kind="bbh_boos_plats",
        star_prereqs={"S2": ("S1",), "S3": ("S1",), "S4": ("S1",), "S5": ("S1",), "S6": ("S1",)},
        coin100_companions=("S2", "S4", "S3", "S5"),
        stars=("S1", "S2", "S3", "S4", "S5", "S6"),
        notes="V024 S4 pure GT moving platform; V026 S6 pure RNG Mr. I/Boo; S1 unlocks Act 2+.",
    ),
    "WF": CourseCouplingProfile(
        name="WF",
        level_id=24,
        course_num=2,
        coupling_mode="rng_and_gt",
        use_rng=True,
        use_gt=True,
        gt_modulus=180,
        use_obj_sig=True,
        obj_sig_kind="wf_thwomps_plats",
        star_prereqs={"S2": ("S1",)},
        coin100_companions=("S4", "S6", "S2", "S3"),
        stars=("S1", "S2", "S3", "S4", "S5", "S6"),
        notes="V014 100c+S4 needs BOTH RNG+GT (Piranha/Thwomp/coin scatter); S1 raises tower for S2.",
    ),
    "HMC": CourseCouplingProfile(
        name="HMC",
        level_id=7,
        course_num=6,
        coupling_mode="rng_and_gt",
        use_rng=True,
        use_gt=True,
        gt_modulus=240,
        use_obj_sig=True,
        obj_sig_kind="hmc_rocks_dorrie",
        star_prereqs={},
        coin100_companions=("S2", "S1", "S4", "S5"),
        stars=("S1", "S2", "S3", "S4", "S5", "S6"),
        notes="V041 100c+S2 needs BOTH RNG+GT (rolling rocks/Snufit/Eye coins); Dorrie S1 alt proven.",
    ),
    "JRB": CourseCouplingProfile(
        name="JRB",
        level_id=12,
        course_num=3,
        coupling_mode="rng_and_gt",
        use_rng=True,
        use_gt=True,
        gt_modulus=256,
        use_obj_sig=True,
        obj_sig_kind="jrb_clam_eel",
        star_prereqs={"S2": ("S1",), "S4": ("S1",), "S6": ("S1",)},
        coin100_companions=("S4", "S6", "S2", "S3"),
        stars=("S1", "S2", "S3", "S4", "S5", "S6"),
        notes="V062 100c+S4 needs BOTH RNG+GT (+4c slack, Clam/Unagi/ring coins); S1 raises ship.",
    ),
    "SSL": CourseCouplingProfile(
        name="SSL",
        level_id=8,
        course_num=8,
        coupling_mode="rng_only",
        use_rng=True,
        use_gt=False,
        gt_modulus=0,
        use_obj_sig=True,
        obj_sig_kind="ssl_pokey_flyguy",
        star_prereqs={},
        coin100_companions=("S6", "S3", "S5", "S4"),
        stars=("S1", "S2", "S3", "S4", "S5", "S6"),
        notes="V057 100c+S6 pure entry RNG (Pokey/FlyGuy coin scatter, 1,464 RNG ticks).",
    ),
    "SL": CourseCouplingProfile(
        name="SL",
        level_id=10,
        course_num=10,
        coupling_mode="rng_and_gt",
        use_rng=True,
        use_gt=True,
        gt_modulus=180,
        use_obj_sig=True,
        obj_sig_kind="sl_moneybag_bully",
        star_prereqs={},
        coin100_companions=("S5", "S6", "S2", "S3"),
        stars=("S1", "S2", "S3", "S4", "S5", "S6"),
        notes="V081 100c+S5 Moneybag dupe RNG (alt: S6 Igloo 38c); V082 S6 mild Bully/Igloo phase.",
    ),
    "WDW": CourseCouplingProfile(
        name="WDW",
        level_id=11,
        course_num=11,
        coupling_mode="rng_and_gt",
        use_rng=True,
        use_gt=True,
        gt_modulus=240,
        use_obj_sig=True,
        obj_sig_kind="wdw_heaveho_elev",
        star_prereqs={},
        coin100_companions=("S5", "S6", "S3", "S4"),
        stars=("S1", "S2", "S3", "S4", "S5", "S6"),
        notes="V091 100c+S5 pure entry RNG (Skeeter/Heave-Ho); V087 S3 mild elevator phase; entry Y sets water height.",
    ),
    "RR": CourseCouplingProfile(
        name="RR",
        level_id=15,
        course_num=15,
        coupling_mode="rng_only",
        use_rng=True,
        use_gt=False,
        gt_modulus=0,
        use_obj_sig=True,
        obj_sig_kind="rr_flyguy_carpet",
        star_prereqs={},
        coin100_companions=("S6", "S3", "S2", "S5"),
        stars=("S1", "S2", "S3", "S4", "S5", "S6"),
        notes="V094 100c+S6 pure entry RNG (FlyGuy/Lakitu coin scatter, 1,857 RNG ticks).",
    ),
}

LEVEL_ID_TO_PROFILE: Dict[int, CourseCouplingProfile] = {
    p.level_id: p for p in COURSE_PROFILES.values()
}


# ---------------------------------------------------------------------------
# Canonical StateHash
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class StateHash:
    """Canonical 64-bit deduplication key for cross-order / cross-entry state overlap.

    Canonical 64-bit hash (`hash_u64`): standard 64-bit FNV-1a over the fixed 20-byte LE tuple
    `struct.pack("<hhhhHHII", level, area, act, ttc_speed, rng_seed, 0, gt_phase, obj_sig_u32)`
    so Python (`tools/gpu_matrix`) and Rust (`venturi`) compute bit-for-bit identical 64-bit keys
    with zero external hashing crates.
    """

    course: str
    level: int
    area: int
    act: int
    ttc_speed: int
    rng_seed: int
    rng_idx: int
    gt_raw: int
    gt_phase: int
    obj_sig: str
    hash_key: str
    hash_u64: int = 0
    obj_sig_u32: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "StateHash":
        return cls(**d)


FNV1A_64_OFFSET = 0xCBF29CE484222325
FNV1A_64_PRIME = 0x100000001B3
FNV1A_32_OFFSET = 0x811C9DC5
FNV1A_32_PRIME = 0x01000193


def fnv1a_64(data: bytes) -> int:
    h = FNV1A_64_OFFSET
    for b in data:
        h = ((h ^ b) * FNV1A_64_PRIME) & 0xFFFFFFFFFFFFFFFF
    return h


def fnv1a_32(data: bytes) -> int:
    h = FNV1A_32_OFFSET
    for b in data:
        h = ((h ^ b) * FNV1A_32_PRIME) & 0xFFFFFFFF
    return h


def canonical_state_hash_u64(
    level: int,
    area: int,
    act: int,
    ttc_speed: int,
    rng_seed: int,
    gt_phase: int,
    obj_sig_u32: int,
) -> int:
    """Bit-exact 64-bit canonical StateHash shared between Python and Rust `venturi`."""
    buf = struct.pack(
        "<hhhhHHII",
        int(level),
        int(area),
        int(act),
        int(ttc_speed),
        int(rng_seed) & 0xFFFF,
        0,
        int(gt_phase) & 0xFFFFFFFF,
        int(obj_sig_u32) & 0xFFFFFFFF,
    )
    return fnv1a_64(buf)


def compute_state_hash(
    profile: CourseCouplingProfile,
    level: int,
    area: int,
    act: int,
    rng_seed: int,
    gt_raw: int,
    ttc_speed: int = 0,
    obj_sig: str = "00000000",
    canonical_act: Optional[int] = None,
    obj_sig_u32: Optional[int] = None,
) -> StateHash:
    """Construct a canonical `StateHash` according to `profile`'s coupling axes."""
    rng_s = (rng_seed & 0xFFFF) if profile.use_rng else 0
    rng_i = int(RNG_INDEX[rng_s]) if profile.use_rng else 0
    if profile.use_gt:
        gt_p = (gt_raw % profile.gt_modulus) if profile.gt_modulus > 0 else int(gt_raw)
    else:
        gt_p = 0
    ts = int(ttc_speed) if profile.use_ttc_speed else 0
    if not profile.use_obj_sig:
        osig_u32 = 0
        osig_str = "00000000"
    elif obj_sig_u32 is not None:
        osig_u32 = int(obj_sig_u32) & 0xFFFFFFFF
        osig_str = f"{osig_u32:08x}"
    else:
        try:
            osig_u32 = int(obj_sig, 16) & 0xFFFFFFFF
            osig_str = f"{osig_u32:08x}"
        except ValueError:
            osig_u32 = 0 if obj_sig in ("", "hub00000", "00000000") else fnv1a_32(obj_sig.encode("ascii"))
            osig_str = f"{osig_u32:08x}"
    eff_act = act if canonical_act is None else canonical_act

    h64 = canonical_state_hash_u64(level, area, eff_act, ts, rng_s, gt_p, osig_u32)
    return StateHash(
        course=profile.name,
        level=level,
        area=area,
        act=eff_act,
        ttc_speed=ts,
        rng_seed=rng_s,
        rng_idx=rng_i,
        gt_raw=int(gt_raw),
        gt_phase=gt_p,
        obj_sig=osig_str,
        hash_key=f"{profile.name}:{h64:016x}",
        hash_u64=h64,
        obj_sig_u32=osig_u32,
    )


# Object pool offsets matching SM64 decomp / `jp_core.py`
_OBJECT_SIZE = 608
_OBJ_ACTIVE_FLAGS = 116
_OBJ_POS_X = 160
_OBJ_POS_Y = 164
_OBJ_POS_Z = 168
_OBJ_FACE_ANGLE_PITCH = 208
_OBJ_FACE_ANGLE_YAW = 212
_OBJ_ACTION = 332
_OBJ_TIMER = 340
_OBJ_BEH_PARAMS = 392
_OBJ_BEHAVIOR = 524
_MAX_OBJECTS = 240


def extract_moving_obj_sig_u32(mem: bytes, layout: Dict[str, int], max_slots: int = _MAX_OBJECTS) -> int:
    """Compute a deterministic 32-bit FNV-1a signature over active moving objects in `gObjectPool`.

    Matches Rust `venturi` object signature hashing: iterates `slot in 0..240`, skips slots with
    `activeFlags == 0` or `(timer == 0 && action == 0 && yaw == 0)`, and feeds `<Iiiiiii`
    `(bhv, action, timer, round(px), round(py), round(pz), (yaw & 0xFFFF) >> 4)` into FNV-1a 32.
    """
    pool = layout["gObjectPool"]
    h = FNV1A_32_OFFSET
    for slot in range(max_slots):
        base = pool + slot * _OBJECT_SIZE
        active = struct.unpack_from("<H", mem, base + _OBJ_ACTIVE_FLAGS)[0]
        if active == 0:
            continue
        bhv = struct.unpack_from("<I", mem, base + _OBJ_BEHAVIOR)[0]
        act = struct.unpack_from("<i", mem, base + _OBJ_ACTION)[0]
        timer = struct.unpack_from("<i", mem, base + _OBJ_TIMER)[0]
        px, py, pz = struct.unpack_from("<3f", mem, base + _OBJ_POS_X)
        yaw = struct.unpack_from("<i", mem, base + _OBJ_FACE_ANGLE_YAW)[0]
        if timer == 0 and act == 0 and yaw == 0:
            continue
        rec = struct.pack(
            "<Iiiiiii",
            bhv,
            act,
            timer,
            int(round(px)),
            int(round(py)),
            int(round(pz)),
            (yaw & 0xFFFF) >> 4,
        )
        for b in rec:
            h = ((h ^ b) * FNV1A_32_PRIME) & 0xFFFFFFFF
    return h


def extract_moving_obj_sig(mem: bytes, layout: Dict[str, int], max_slots: int = _MAX_OBJECTS) -> str:
    return f"{extract_moving_obj_sig_u32(mem, layout, max_slots=max_slots):08x}"


def extract_state_hash(
    game: Any,
    layout: Dict[str, int],
    profile: CourseCouplingProfile,
    include_obj_sig: Optional[bool] = None,
    canonical_act: Optional[int] = None,
) -> StateHash:
    """Extract canonical `StateHash` directly from a live `sm64_binds.SM64Game`."""
    level = struct.unpack("<h", read_mem(game, layout["gCurrLevelNum"], 2))[0]
    area = struct.unpack("<h", read_mem(game, layout["gCurrAreaIndex"], 2))[0]
    act = struct.unpack("<h", read_mem(game, layout["gCurrActNum"], 2))[0]
    rng_seed = struct.unpack("<H", read_mem(game, layout["gRandomSeed16"], 2))[0]
    gt_raw = struct.unpack("<I", read_mem(game, layout["gGlobalTimer"], 4))[0]
    ttc_speed = struct.unpack("<h", read_mem(game, layout["gTTCSpeedSetting"], 2))[0]

    use_osig = profile.use_obj_sig if include_obj_sig is None else include_obj_sig
    # In hub (L6/L16/L26), moving course objects haven't spawned yet — hash only hub-persistent state
    if use_osig and level == profile.level_id:
        mem = read_mem(game, 0, game.memory.data_len(game.store))
        obj_sig = extract_moving_obj_sig(mem, layout)
    else:
        obj_sig = "hub00000"

    return compute_state_hash(
        profile=profile,
        level=level,
        area=area,
        act=act,
        rng_seed=rng_seed,
        gt_raw=gt_raw,
        ttc_speed=ttc_speed,
        obj_sig=obj_sig,
        canonical_act=canonical_act,
    )
