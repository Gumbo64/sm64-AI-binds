"""Read-only projections of Segment DB's after-F-input boundary clock."""
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
import sys


@lru_cache(maxsize=1)
def _segment_db():
    # Keep the bare module identity used by standalone gpu_matrix scripts.
    directory = str(Path(__file__).resolve().parents[1] / "gpu_matrix")
    if directory not in sys.path:
        sys.path.insert(0, directory)
    import segment_db
    return segment_db


def boundaries(game, state, pads, stop_at=None, *, offset=0):
    # Delay the replay dependency until a caller actually has a game.
    if stop_at is not None:
        pads = pads[:max(0, stop_at)]
    for boundary in _segment_db().iter_boundaries(game, state, pads):
        # The iterator retains its last snapshot for comparisons in local time.
        boundary = boundary.copy()
        for key in ("frame", "course_entry_f", "grand_star_f"):
            if boundary[key] is not None:
                boundary[key] += offset
        yield boundary


def visits(game, state, pads):
    for i, (start, end) in enumerate(pairwise(boundaries(game, state, pads))):
        masks = zip(bytes.fromhex(start["cs"]), bytes.fromhex(end["cs"]))
        yield {"visit_id": f"V{i:03d}", "idx": i, "from": start["frame"], "to": end["frame"],
               "course_level": end["course_visited"] or end["level"],
               "course_entry_f": end["course_entry_f"],
               "gained": {n: b & ~a for n, (a, b) in enumerate(masks, 1) if b & ~a},
               "entry_state": start, "exit_state": end}


def joinable(boundary):
    # Older callers supplied only the save key.
    return boundary.get("kind", "castle_actionable") == "castle_actionable"


def mark_exit(ref, boundary):
    """Explicit frame windows retain zone arrival as their reference clock."""
    if boundary and boundary.get("kind") == "castle_actionable":
        ref.update(actionable=True, exit_frame=boundary["frame"])
    elif boundary and boundary.get("grand_star_f") is not None:
        ref.update(grand_star=True, exit_frame=boundary["grand_star_f"])


def arrival(ref, state, frame, entered, previous_zone, arrived):
    zone = (state.level, state.area)
    if zone != (ref["exit_level"], ref["exit_area"]):
        return None
    if previous_zone == zone and arrived is not None:
        return arrived
    if ref.get("actionable"):
        return frame if entered and _segment_db().is_hub_actionable(state) else None
    if ref.get("grand_star"):
        return frame if state.action == 0x1909 and zone == (34, 1) else None
    return frame
