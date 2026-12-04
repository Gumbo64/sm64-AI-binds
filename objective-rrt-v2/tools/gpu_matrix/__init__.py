"""Generalized GPU-Accelerated (State Hash x Target) Matrix & DP Combinatorial Optimizer for SM64.

Generalizes the SM64 TTC `TTC_SPEED_RANDOM` `(State Hash x Target Star) -> (frames, end_hash)`
scattershot + combinatorial start/end optimization strategy to ANY RNG / `gGlobalTimer` /
object-state-coupled SM64 course (`TTC`, `LLL`, `BBH`, `WF`, `HMC`, `JRB`, `SSL`, `SL`, `WDW`, `RR`).
"""

import os
import sys

SM64_BINDS_SRC = "/workspaces/sm64-combined/sm64-binds/python/src"
WASMTIME_CACHE = "/home/vscode/.cache/uv/archive-v0/hx7flOuq9ZWS1pOn"
JP_PORT_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port"


def ensure_paths() -> None:
    """Ensure `sm64_binds`, `wasmtime`, and read-only `jp_core` helpers are importable."""
    for p in (SM64_BINDS_SRC, WASMTIME_CACHE, JP_PORT_DIR):
        if os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)


from .state_hash import (  # noqa: E402
    COURSE_PROFILES,
    RNG_CYCLE_LEN,
    RNG_INDEX,
    RNG_NEXT,
    CourseCouplingProfile,
    StateHash,
    canonical_state_hash_u64,
    extract_state_hash,
    random_u16_step,
    rng_distance,
)
from .dp_stitcher import DPPlan, DPStep, ExactMatrixDP, solve_from_atlas_jsonl  # noqa: E402
from .matrix_runner import MatrixCell, MatrixRunner, StateTargetMatrix  # noqa: E402
from .harvester import EntryStateHarvester, HarvestedEntry, StateHashBank  # noqa: E402

__all__ = [
    "ensure_paths",
    "COURSE_PROFILES",
    "CourseCouplingProfile",
    "StateHash",
    "extract_state_hash",
    "random_u16_step",
    "rng_distance",
    "RNG_CYCLE_LEN",
    "RNG_NEXT",
    "RNG_INDEX",
    "StateHashBank",
    "HarvestedEntry",
    "EntryStateHarvester",
    "MatrixCell",
    "StateTargetMatrix",
    "MatrixRunner",
    "DPStep",
    "DPPlan",
    "ExactMatrixDP",
]
