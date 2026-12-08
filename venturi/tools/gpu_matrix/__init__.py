"""Generalized GPU-Accelerated (State Hash x Target) Matrix & DP Combinatorial Optimizer for SM64.

Generalizes the SM64 TTC `TTC_SPEED_RANDOM` `(State Hash x Target Star) -> (frames, end_hash)`
scattershot + combinatorial start/end optimization strategy to ANY RNG / `gGlobalTimer` /
object-state-coupled SM64 course (`TTC`, `LLL`, `BBH`, `WF`, `HMC`, `JRB`, `SSL`, `SL`, `WDW`, `RR`).
"""

import os
import sys

SM64_BINDS_SRC = "/workspaces/sm64-combined/sm64-binds/python/src"
WASMTIME_CACHE = "/home/vscode/.cache/uv/archive-v0/hx7flOuq9ZWS1pOn"
JP_PORT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "jp_port")


def ensure_paths() -> None:
    """Ensure `sm64_binds`, `wasmtime`, and read-only `jp_core` helpers are importable."""
    for p in (SM64_BINDS_SRC, WASMTIME_CACHE, JP_PORT_DIR):
        if os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)


# Import GPU/matrix dependencies only when their public names are used.
from importlib import import_module

_EXPORT_MODULES = {
    "state_hash": ("COURSE_PROFILES", "RNG_CYCLE_LEN", "RNG_INDEX", "RNG_NEXT",
                   "CourseCouplingProfile", "StateHash", "canonical_state_hash_u64",
                   "extract_state_hash", "random_u16_step", "rng_distance"),
    "dp_stitcher": ("DPPlan", "DPStep", "ExactMatrixDP", "solve_from_atlas_jsonl"),
    "matrix_runner": ("MatrixCell", "MatrixRunner", "StateTargetMatrix"),
    "harvester": ("EntryStateHarvester", "HarvestedEntry", "StateHashBank"),
}


def __getattr__(name):
    for module, names in _EXPORT_MODULES.items():
        if name in names:
            value = getattr(import_module(f".{module}", __name__), name)
            globals()[name] = value
            return value
    raise AttributeError(name)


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
