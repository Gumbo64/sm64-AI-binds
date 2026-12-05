"""Placement and endpoint checks shared by the live RNG tools."""

from dataclasses import dataclass
from math import dist

CAMERA_BUTTONS = 0x001F
CAMERA_COOLDOWN = 30
Pad = tuple[int, int, int]


@dataclass(frozen=True)
class Endpoint:
    level: int
    area: int
    save_mask: tuple[int, bytes]
    stars: int
    pos: tuple[float, float, float]

    @classmethod
    def read(cls, state):
        return cls(state.level, state.area, (state.save_flags, state.course_stars),
                   state.stars, state.pos)

    def matches(self, other, delta_frames=0, tolerance=0.0):
        return (delta_frames == 0 and self.level == other.level and self.area == other.area
                and self.save_mask == other.save_mask and self.stars == other.stars
                and dist(self.pos, other.pos) <= tolerance)


@dataclass(frozen=True)
class InputEdit:
    frame: int
    length: int
    pads: tuple[Pad, ...]
    base_pads: tuple[Pad, ...] | None = None
    camera: bool = False
    penalty: int = 0


def camera_space(pads, frame):
    """Require quiet baseline inputs around a new single-frame tap."""
    return all(not (pad[0] & CAMERA_BUTTONS)
               for pad in pads[max(0, frame - CAMERA_COOLDOWN + 1):frame + CAMERA_COOLDOWN])


def apply_edits(pads, offset, edits, trailing=()):
    """Apply input-coordinate edits, rejecting stale, overlapping or noisy placements."""
    ordered = sorted(edits, key=lambda edit: edit.frame)
    context = list(pads) + list(trailing)
    result = []
    end = 0
    previous_camera = -CAMERA_COOLDOWN
    for edit in ordered:
        start = edit.frame - offset
        stop = start + edit.length
        if start < end or start >= len(pads) or edit.length < 0 or stop > len(pads):
            raise ValueError("overlapping edit or edit outside the replay window")
        if edit.base_pads is not None and tuple(pads[start:stop]) != edit.base_pads:
            raise ValueError("edit does not match the baseline inputs")
        changes_camera = any((before[0] ^ after[0]) & CAMERA_BUTTONS
                             for before, after in zip(pads[start:stop], edit.pads))
        if changes_camera and not edit.camera:
            raise ValueError("unlabelled camera edit")
        if edit.camera:
            changed = pads[start][0] ^ edit.pads[0][0] if len(edit.pads) == 1 else 0
            if (edit.length != 1 or changed not in (0x0001, 0x0002, 0x0010)
                    or edit.pads[0][1:] != pads[start][1:]
                    or start - previous_camera < CAMERA_COOLDOWN
                    or not camera_space(context, start)):
                raise ValueError("camera edit violates tap placement or cooldown")
            previous_camera = start
        result.extend(pads[end:start])
        result.extend(edit.pads)
        end = stop
    result.extend(pads[end:])
    return result
