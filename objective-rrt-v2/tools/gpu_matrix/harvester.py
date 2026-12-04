"""Entry-State Harvester & Deduplicated StateHash Bank.

Harvests reachable `(level, area, act, gRandomSeed16, gGlobalTimer, moving_obj_sig)`
entry snapshots from a hub anchor across:
  1. Hub frame waits (`0..max_wait` neutral frames shifting `gGlobalTimer` & TTC clock hand)
  2. Hub dust / movement perturbations (small stick flicks, jumps, rolls advancing `gRandomSeed16`)
  3. Cross-order star-exit return states (re-inserting every observed `end_hash` back into the bank!)

Deduplicates strictly by canonical `StateHash`, exploiting cross-order overlap so each unique
`(start_hash, target)` matrix cell is searched at most once.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from typing import Any, Dict, List, Optional, Sequence, Tuple
import numpy as np

from .state_hash import (
    CourseCouplingProfile,
    StateHash,
    extract_state_hash,
    load_snapshot,
    save_snapshot,
)


@dataclass
class HarvestedEntry:
    """A canonical deduplicated entry state with its shortest known hub perturbation."""

    state_hash: StateHash
    hub_cost_frames: int
    wait_frames: int
    perturb_tag: str
    # Compact (button, stick_x, stick_y) tuples applied from the hub anchor to reach entry
    hub_pads: List[Tuple[int, int, int]] = field(default_factory=list)
    gpu_score: float = 0.0
    occurrences: int = 1  # How many raw routes/orders collapsed into this StateHash!

    def to_dict(self) -> Dict[str, Any]:
        return {
            "state_hash": self.state_hash.to_dict(),
            "hub_cost_frames": self.hub_cost_frames,
            "wait_frames": self.wait_frames,
            "perturb_tag": self.perturb_tag,
            "hub_pads_len": len(self.hub_pads),
            "gpu_score": self.gpu_score,
            "occurrences": self.occurrences,
        }


class StateHashBank:
    """Deduplicated bank of canonical `StateHash` entry states."""

    def __init__(self, profile: CourseCouplingProfile):
        self.profile = profile
        self.entries: Dict[str, HarvestedEntry] = {}
        self.raw_attempts: int = 0
        self.dedup_hits: int = 0

    def add(self, entry: HarvestedEntry) -> bool:
        """Insert or merge by `hash_key`, keeping the lowest `hub_cost_frames`.

        Returns True if this introduced a NEW unique `StateHash`.
        """
        self.raw_attempts += 1
        k = entry.state_hash.hash_key
        prev = self.entries.get(k)
        if prev is None:
            self.entries[k] = entry
            return True
        self.dedup_hits += 1
        prev.occurrences += 1
        if entry.hub_cost_frames < prev.hub_cost_frames:
            entry.occurrences = prev.occurrences
            self.entries[k] = entry
        return False

    @property
    def overlap_ratio(self) -> float:
        if not self.entries:
            return 1.0
        return self.raw_attempts / float(len(self.entries))

    def keys(self) -> List[str]:
        return list(self.entries.keys())

    def top_by_gpu_score(self, k: int) -> List[HarvestedEntry]:
        return sorted(self.entries.values(), key=lambda e: (-e.gpu_score, e.hub_cost_frames))[:k]

    def summary(self) -> Dict[str, Any]:
        return {
            "course": self.profile.name,
            "unique_hashes": len(self.entries),
            "raw_attempts": self.raw_attempts,
            "dedup_hits": self.dedup_hits,
            "overlap_ratio": round(self.overlap_ratio, 3),
        }

    def save_json(self, path: str) -> None:
        payload = {
            "summary": self.summary(),
            "entries": {k: v.to_dict() for k, v in self.entries.items()},
        }
        with open(path, "w") as f:
            json.dump(payload, f, indent=2)


# Hub dust/RNG micro-perturbation macros (button, stick_x, stick_y)
HUB_PERTURB_MACROS: Dict[str, List[Tuple[int, int, int]]] = {
    "neutral": [],
    "flick_r2": [(0, 64, 0), (0, 64, 0)],
    "flick_l2": [(0, -64, 0), (0, -64, 0)],
    "flick_b2": [(0, 0, -64), (0, 0, -64)],
    "hop_a": [(0x8000, 0, 0), (0, 0, 0), (0, 0, 0)],
    "crouch_z": [(0x2000, 0, 0), (0x2000, 0, 0)],
    "turn_dust4": [(0, 80, 0), (0, -80, 0), (0, 80, 0), (0, -80, 0)],
}


class EntryStateHarvester:
    """Harvests reachable course entry `StateHash`es from a hub checkpoint via `sm64_binds`."""

    def __init__(self, profile: CourseCouplingProfile, layout: Dict[str, int]):
        self.profile = profile
        self.layout = layout

    def harvest_wait_and_dust(
        self,
        game: Any,
        anchor_state: Any,
        entry_pads: Sequence[Any],
        gamepad_cls: Any,
        wait_range: Sequence[int] = range(0, 24),
        macros: Optional[Sequence[str]] = None,
        canonical_act: int = 1,
        capture_after_course_load: bool = True,
    ) -> Tuple[StateHashBank, Dict[str, Any]]:
        """Sweep hub waits + dust macros from `anchor_state`, enter course via `entry_pads`,
        and deduplicate all reachable course-entry states into a `StateHashBank`.

        Returns `(bank, saved_entry_states_by_hash)` where `saved_entry_states_by_hash`
        maps each unique `hash_key` to a ready-to-load `SaveState` right at course entry.
        """
        bank = StateHashBank(self.profile)
        entry_saves: Dict[str, Any] = {}
        macro_names = list(macros) if macros is not None else ["neutral"]
        neutral_pad = gamepad_cls(0, 0, 0)

        for w in wait_range:
            for mname in macro_names:
                macro = HUB_PERTURB_MACROS[mname]
                load_snapshot(game, anchor_state)

                applied: List[Tuple[int, int, int]] = []
                for _ in range(w):
                    game.step_game(neutral_pad)
                    applied.append((0, 0, 0))
                for btn, sx, sy in macro:
                    game.step_game(gamepad_cls(btn, sx, sy))
                    applied.append((btn, sx, sy))

                # Step entry sequence into the course painting / clock
                entered = False
                for p in entry_pads:
                    game.step_game(p)
                    if capture_after_course_load:
                        sh_now = extract_state_hash(
                            game, self.layout, self.profile,
                            include_obj_sig=False, canonical_act=canonical_act,
                        )
                        if sh_now.level == self.profile.level_id:
                            entered = True
                            break

                if capture_after_course_load and not entered:
                    continue

                sh = extract_state_hash(
                    game,
                    self.layout,
                    self.profile,
                    include_obj_sig=self.profile.use_obj_sig,
                    canonical_act=canonical_act,
                )
                entry = HarvestedEntry(
                    state_hash=sh,
                    hub_cost_frames=len(applied),
                    wait_frames=int(w),
                    perturb_tag=f"w{w}_{mname}",
                    hub_pads=applied,
                )
                is_new = bank.add(entry)
                if is_new or entry.hub_cost_frames <= bank.entries[sh.hash_key].hub_cost_frames:
                    entry_saves[sh.hash_key] = save_snapshot(game)

        return bank, entry_saves
