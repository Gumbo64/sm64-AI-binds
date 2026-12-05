"""Deterministically rebalance neutral pads at observed act-select confirms."""

from dataclasses import dataclass

NEUTRAL = (0, 0, 0)
CONFIRM = 0xF000  # A, B, Start, or Z (US uses A/B/Start).
PHASE = 64


class RephaseError(ValueError):
    pass


@dataclass(frozen=True)
class Event:
    frame: int
    state: tuple[int, int, int, bool]
    rng: int


@dataclass(frozen=True)
class PadSite:
    start: int
    confirm: int


@dataclass(frozen=True)
class EditedPadSite:
    reference: PadSite
    start: int
    confirm: int


def event_state(st):
    grand = st.level == 34 and st.area == 1 and st.action == 0x1909
    return st.level, st.area, st.stars, grand


def trace(emu, pads):
    """Find real confirms and the consecutive neutral input window before each."""
    previous = event_state(emu.st)
    events, sites = [], []
    menu_start, last_input = None, -1
    for index, pad in enumerate(pads):
        emu.step(pad)
        st = emu.st
        current = event_state(st)
        if current != previous:
            events.append(Event(emu.frame, current, st.rng))
        active = st.act_select
        if active and menu_start is None:
            menu_start = emu.frame
        elif not active and menu_start is not None:
            if pad[0] & CONFIRM:
                sites.append(PadSite(max(menu_start, last_input + 1), index))
            menu_start = None
        if pad != NEUTRAL:
            last_input = index
        previous = current
    return events, sites


def edit_timeline(pads, deletes, inserts):
    """Apply half-open deletion ranges and neutral insertions in reference coordinates."""
    ordered = sorted(deletes)
    stop = 0
    for start, end in ordered:
        if not stop <= start < end <= len(pads):
            raise RephaseError(f"overlapping or out-of-range deletion {start}..{end}")
        stop = end
    insertion = {}
    for frame, count in inserts:
        if not 0 <= frame <= len(pads) or not 1 <= count <= PHASE:
            raise RephaseError(f"invalid insertion {frame}:{count} (use 1..{PHASE} inputs)")
        if any(start < frame < end for start, end in ordered):
            raise RephaseError(f"insertion {frame}:{count} is inside a deletion")
        insertion[frame] = insertion.get(frame, 0) + count
    ranges = iter(ordered)
    start, stop = next(ranges, (len(pads), len(pads)))
    edited, indices, deleted = [], [], set()
    for index in range(len(pads) + 1):
        edited.extend([NEUTRAL] * insertion.get(index, 0))
        indices.append(len(edited))
        if index == len(pads):
            break
        if index == stop:
            start, stop = next(ranges, (len(pads), len(pads)))
        if start <= index < stop:
            deleted.add(index)
        else:
            edited.append(pads[index])
    return edited, indices, deleted, insertion


def match_segment(emu, pads, events, pins, confirm=None):
    """Replay a bounded window, stopping at the first event that diverges."""
    previous = event_state(emu.st)
    hit = 0
    for index, pad in enumerate(pads):
        if index == confirm and not emu.st.act_select:
            return f"act select inactive at candidate f{emu.frame}"
        emu.step(pad)
        st = emu.st
        if index == confirm and st.act_select:
            return f"confirm input did not advance act select at candidate f{emu.frame}"
        current = event_state(st)
        if current == previous:
            continue
        if hit == len(events):
            return f"unexpected level/area/star event {current[:3]} at candidate f{emu.frame}"
        expected = events[hit]
        if current != expected.state:
            return f"event at reference f{expected.frame} was {expected.state[:3]}, got {current[:3]}"
        if (pins is None or expected.frame in pins) and st.rng != expected.rng:
            return f"RNG at reference f{expected.frame} expected {expected.rng:#06x}, got {st.rng:#06x}"
        previous = current
        hit += 1
    if hit < len(events):
        return f"missing event at reference f{events[hit].frame} ({events[hit].state[:3]})"
    return None


def balance_attempt(emu, edited, sites, events, pins, target_len, target_gt, preference):
    """Walk the reference visits once. Each replay starts at that visit's pad."""
    output, adjustments = [], []
    event_index = 0
    for i in range(len(sites) + 1):
        last = i == len(sites)
        ref_end = target_len if last else sites[i].reference.start
        edit_end = len(edited) if last else sites[i].start
        event_end = event_index
        while event_end < len(events) and events[event_end].frame <= ref_end:
            event_end += 1
        segment_events = events[event_index:event_end]
        event_index = event_end
        if i == 0:
            segment = edited[:edit_end]
            error = match_segment(emu, segment, segment_events, pins)
            if error:
                raise RephaseError(f"before the first usable confirm: {error}")
            output.extend(segment)
        else:
            site = sites[i - 1]
            current = site.confirm - site.start
            body = edited[site.confirm:edit_end]
            snap = emu.snapshot()
            # With all later pads unchanged, this count brings the total input
            # shift back to a multiple of 64. Replay checks the real timer too.
            projected = len(output) + len(edited) - site.start
            residue = (target_len - projected + current) % PHASE
            counts = range(PHASE + 1)
            balanced = list(range(residue, PHASE + 1, PHASE))
            # For a pad longer than the enumeration range, also try the
            # nearest phase-compatible count and the original if compatible.
            near = current - (current - residue) % PHASE
            balanced.extend(count for count in (near - PHASE, near) if count > PHASE)
            if last:
                order = balanced
            elif preference == "phase":
                order = [*balanced, current, *counts]
            elif preference == "trim":
                order = [*counts[:current], current, *balanced, *counts[current:]]
            else:
                order = [*(count for count in balanced if count < current), current, *counts]
            failure = None
            for count in dict.fromkeys(order):
                emu.restore(snap)
                segment = [NEUTRAL] * count + body
                failure = match_segment(emu, segment, segment_events, pins, confirm=count)
                if not failure and last and (emu.st.gt - target_gt) % PHASE:
                    failure = f"final global timer phase {emu.st.gt % PHASE} != {target_gt % PHASE}"
                if not failure:
                    if count != current:
                        adjustments.append({"reference_confirm": site.reference.confirm, "before": current, "after": count})
                    output.extend(segment)
                    break
            else:
                raise RephaseError(f"could not rebalance confirm f{site.reference.confirm}: {failure}")
    if (len(output) - target_len) % PHASE or (emu.st.gt - target_gt) % PHASE:
        raise RephaseError("final input shift and global timer phase must both align mod 64")
    return output, adjustments


def rebalance(emu, pads, deletes=(), inserts=(), pins=None):
    """Return edited inputs with verified event order, RNG pins, and final phase.

    The default compares RNG at every level/area/star event. Explicit pins
    compare RNG only at the selected reference event frames. In both cases we
    require the reference's full save flags and star masks.
    """
    edited, indices, deleted, insertion = edit_timeline(pads, deletes, inserts)
    initial = emu.snapshot()
    events, padsites = trace(emu, pads)
    if not any(event.state[2] >= 120 and event.state[3] for event in events):
        raise RephaseError("reference must reach the Grand Star with 120 stars")
    if pins is not None and (missing := set(pins).difference(event.frame for event in events)):
        raise RephaseError(f"RNG pin frames must be reference events: {sorted(missing)}")
    target_gt = emu.st.gt
    target_save = emu.course_masks(), emu.save_flags()
    first_edit = min((frame for frame, _ in (*deletes, *inserts)), default=0)
    sites = []
    for site in padsites:
        if site.confirm < first_edit or site.confirm in deleted:
            continue
        start = indices[site.start] - insertion.get(site.start, 0)
        confirm = indices[site.confirm]
        if all(pad == NEUTRAL for pad in edited[start:confirm]):
            sites.append(EditedPadSite(site, start, confirm))
    if not sites:
        preferences = ("keep",)
    elif deletes or inserts:
        preferences = ("keep", "phase", "trim")
    else:
        preferences = ("trim", "keep", "phase")
    for preference in preferences:
        emu.restore(initial)
        try:
            output, adjustments = balance_attempt(
                emu, edited, sites, events, pins, len(pads), target_gt, preference)
            if (emu.course_masks(), emu.save_flags()) != target_save:
                raise RephaseError("rebalanced replay changed the reference save flags or course star masks")
            return output, adjustments
        except RephaseError as exc:
            error = str(exc)
    raise RephaseError(error)
