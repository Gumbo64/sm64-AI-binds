#!/usr/bin/env python3
"""Compile zero-frame permutations of consecutive retail JP painting visits.

The manifest names one power-on movie and consecutive visit intervals. Frames are
states after that many inputs. Each interval begins in the same castle area and
ends on the first castle return from the painting, e.g.:

    {"movie": "incumbent.m64", "course": 12,
     "visits": [{"id": "S1", "start": 8123, "end": 9000},
                {"id": "S2", "start": 9000, "end": 10234}],
     "target": {"visit": "S2", "seeds": ["0x1234", "0x5678"]},
     "rng_luts": {"S1": {"entry": "entry.json", "body": "body.json"}}}

The target is optional and is measured on the first course-area frame after
Act Select. Output includes the untouched movie suffix and a replay audit.
"""

import argparse
import ctypes
import hashlib
from dataclasses import dataclass
from itertools import islice, permutations
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile

from build_rng_lut import RngLut, content_key, pad_bytes
from gpu_matrix.rng_composer import compose_live_checkpointed, load_toggle_bank
from rng_edits import Endpoint, apply_edits
from tas120_explore.rng_toggles.mine_toggle_bank import mine_bank

COURSES = {9: 0, 24: 1, 12: 2, 5: 3, 4: 4, 7: 5, 22: 6, 8: 7,
           23: 8, 10: 9, 11: 10, 36: 11, 13: 12, 14: 13, 15: 14}
CASTLE_LEVELS = {6, 16, 26}
DOOR_ACTIONS = {0x1320, 0x1321, 0x1322, 0x132E, 0x132F, 0x1331}
NEUTRAL = (0, 0, 0)
CONFIRM = (0x8000, 0, 0)


class Rejected(ValueError):
    """The replay failed an interchangeability check."""


@dataclass(frozen=True)
class Visit:
    id: str
    start: int
    end: int


@dataclass(frozen=True)
class Trace:
    idle: int
    menu: int
    confirmed: int
    entry: int
    act: int
    painting: tuple[int, int, int]
    doors: tuple
    entry_state: Endpoint
    endpoint: Endpoint
    rng: int
    gt: int
    start_state: Endpoint


def selectable_acts(mask):
    """Retail cursor indices include owned acts and the first missing act."""
    missing = next((i for i in range(1, 7) if not mask & (1 << (i - 1))), 6)
    return missing, tuple(i for i in range(1, 7) if i == missing or mask & (1 << (i - 1)))


def validate_intervals(visits, movie_length):
    if not 2 <= len(visits) <= 7 or len({visit.id for visit in visits}) != len(visits):
        raise ValueError("expected two to seven distinct named visits")
    if any(not 0 <= visit.start < visit.end <= movie_length for visit in visits):
        raise ValueError("visit interval is outside the movie")
    if any(left.end != right.start for left, right in zip(visits, visits[1:])):
        raise ValueError("visit intervals must be contiguous")


def _core():
    from venturi_cli import CliError, Emu, detect_rom, jc, read_m64
    return CliError, Emu, detect_rom, jc, read_m64


def _read(emu, name, ctype):
    return ctype.from_address(emu.b + emu.A[name]).value


def _warp(emu):
    return tuple((ctypes.c_uint8 * 4).from_address(emu.b + emu.A["sWarpDest"]))


def _zone(emu):
    return emu.st.level, emu.st.area


def _idle(st, idle_action):
    return st.action == idle_action and not st.busy() and not st.in_blocking_dialog() and not st.time_stop & 8


def _trace_visit(emu, pads, visit, level, hub, idle_action, on_entry=None):
    start = Endpoint.read(emu.st)
    if _zone(emu) != hub or emu.frame != visit.start:
        raise Rejected(f"{visit.id}: visit must start in the shared castle area")
    idle = menu = confirmed = entry = None
    entry_state = act = rng = gt = None
    painting = None
    doors = []
    prior_action = None
    for frame in range(visit.start, visit.end + 1):
        st = emu.st
        zone = _zone(emu)
        if zone != hub and st.level != level:
            raise Rejected(f"{visit.id}: left the shared painting/castle area at frame {frame}")
        if zone == hub:
            if entry is not None and frame != visit.end:
                raise Rejected(f"{visit.id}: first castle return occurred at {frame}, before {visit.end}")
            if idle is None and _idle(st, idle_action):
                idle = frame
            action = st.action
            if action in DOOR_ACTIONS and action != prior_action and frame != visit.end:
                doors.append((action, st.pos))
            prior_action = action
            kind, dest, area, node = _warp(emu)
            if kind and dest == level:
                key = (dest, area, node)
                if painting is not None and key != painting:
                    raise Rejected(f"{visit.id}: changed painting warp destination")
                painting = key
        elif st.act_select:
            if confirmed is not None or entry is not None or st.level != level:
                raise Rejected(f"{visit.id}: unexpected Act Select at frame {frame}")
            if menu is None:
                menu = frame
        elif menu is not None:
            if confirmed is None:
                confirmed = frame
                act = _read(emu, "sLoadedActNum", ctypes.c_int8)
            if entry is None and painting is not None and st.area == painting[1] and _warp(emu)[0] == 0:
                entry = frame
                entry_state = Endpoint.read(st)
                rng, gt = st.rng, st.gt
                if on_entry is not None:
                    on_entry(emu.snapshot())
                if st.act != act:
                    raise Rejected(f"{visit.id}: live course act disagrees with Act Select")
        if frame < visit.end:
            emu.step(pads[frame])
    if (None in (idle, menu, confirmed, entry, painting) or zone != hub
            or not 1 <= act <= 6 or not idle <= menu < confirmed <= entry < visit.end):
        raise Rejected(f"{visit.id}: missing live idle, painting, Act Select, course entry or castle exit")
    return Trace(idle, menu, confirmed, entry, act, painting, tuple(doors),
                 entry_state, Endpoint.read(emu.st), rng, gt, start)


def _after_progress(before, original, level):
    """Apply exactly the source visit's star gains to the reordered save mask."""
    flags, masks = before.save_mask
    old_flags, old_masks = original.start_state.save_mask
    exit_flags, exit_masks = original.endpoint.save_mask
    index = COURSES[level]
    updates = bytes(a ^ b for a, b in zip(old_masks, exit_masks))
    gained = original.endpoint.stars - original.start_state.stars
    gain = updates[index]
    if (any(value for i, value in enumerate(updates) if i != index)
            or gain & (0x80 | old_masks[index] | masks[index])
            or gain.bit_count() != gained or not gain):
        raise Rejected("visit does not collect distinct new stars from the shared course")
    result = bytearray(masks)
    result[index] |= gain
    return Endpoint(original.endpoint.level, original.endpoint.area,
                    (flags ^ old_flags ^ exit_flags, bytes(result)),
                    before.stars + gained, original.endpoint.pos)


def _compatible_trace(candidate, original, slot, level):
    expected = _after_progress(candidate.start_state, original, level)
    expected_entry = Endpoint(original.entry_state.level, original.entry_state.area,
                              candidate.start_state.save_mask, candidate.start_state.stars,
                              original.entry_state.pos)
    if (candidate.act != original.act or candidate.painting != original.painting
            or candidate.doors != slot.doors
            or not expected_entry.matches(candidate.entry_state, tolerance=1.0)
            or not expected.matches(candidate.endpoint)):
        raise Rejected("entry, castle doors, exact exit position or save mask diverged")


def _select_act(emu, act, level, duration, step):
    st = emu.st
    clamp, acts = selectable_acts(st.course_stars[COURSES[level]])
    if act not in acts or act > clamp:
        raise Rejected(f"Act {act} is illegal under retail JP's Act {clamp} clamp")
    desired = acts.index(act)
    for i in range(duration - 1):
        if not st.act_select:
            raise Rejected("Act Select closed before the confirmation frame")
        current = _read(emu, "sSelectableStarIndex", ctypes.c_int8)
        # Neutral between stick pulses to release the horizontal menu latch.
        direction = (desired > current) - (desired < current) if i % 2 == 1 else 0
        step((0, direction * 127, 0))
    if (_read(emu, "sInitSelectedActNum", ctypes.c_uint8) != clamp
            or _read(emu, "sSelectableStarIndex", ctypes.c_int8) != desired
            or _read(emu, "sActSelectorMenuTimer", ctypes.c_int32) < 11):
        raise Rejected("live Act Select cursor did not align within the original menu budget")
    step(CONFIRM)
    if st.act_select or _read(emu, "sLoadedActNum", ctypes.c_int8) != act:
        raise Rejected(f"live Act Select failed to load Act {act}")


def _audit_visit(emu, pads, entry_snapshot, end, expected, trials):
    """#211 diagnostics. RAM perturbations are confined to discarded replays."""
    exit_snapshot = emu.snapshot()
    emu.restore(entry_snapshot)
    entry = emu.frame
    rng0, gt0 = emu.st.rng, emu.st.gt
    offsets = (1, 2, 3, 4, 5, 7, 8, 11, 13, 16, 29, 32, 53, 64, 97, 128, 149, 251, 509, 512)
    rnd = random.Random(211)
    seeds = [(rng0 + rnd.randrange(1, 0x10000)) & 0xFFFF for _ in range(trials)]
    counts = {}
    try:
        for mode in ("rng", "gt", "both"):
            counts[mode] = 0
            for i, seed in enumerate(seeds):
                emu.restore(entry_snapshot)
                if mode in ("rng", "both"):
                    ctypes.c_uint16.from_address(emu.b + emu.A["gRandomSeed16"]).value = seed
                if mode in ("gt", "both"):
                    ctypes.c_uint32.from_address(emu.b + emu.A["gGlobalTimer"]).value = (
                        gt0 + offsets[i % len(offsets)]) & 0xFFFFFFFF
                hub = expected.level, expected.area
                while emu.frame < end and _zone(emu) != hub:
                    emu.step(pads[emu.frame])
                counts[mode] += expected.matches(Endpoint.read(emu.st), emu.frame - end)
    finally:
        emu.restore(exit_snapshot)
    if any(count != trials for count in counts.values()):
        raise Rejected(f"#211 failed at entry {entry}: {counts}, required {trials} each")
    return counts


def _movie(path, hdr, pads, jc):
    jc.save_m64(path, hdr, jc.tuples_to_pads(pads))


def _tuned_prefixes(directory, hdr, pads, first, seeds, args, jc):
    seed_movie, bank = directory / "entry.m64", directory / "toggles.json"
    _movie(seed_movie, hdr, pads, jc)
    lookback = min(args.lookback, len(pads) - first)
    if not lookback:
        return
    mine_bank("jp", seed_movie, len(pads), lookback, -1, args.step, args.workers,
              bank, include_delay=False)
    result = compose_live_checkpointed(seed_movie, bank, seeds, target_frame=len(pads),
                                       min_frame=len(pads) - lookback, max_end_dist=1.0,
                                       n_nonlinear_samples=args.samples, max_workers=args.workers)
    if not result["exact_hits"] and result["nearest_proposals"]:
        nearest = result["nearest_proposals"][0]
        print(f"  nearest live seed 0x{nearest['end_rng']:04x}, "
              f"{nearest['min_residual']} RNG steps from a target", file=sys.stderr)
    sites, _ = load_toggle_bank(bank, min_frame=len(pads) - lookback, max_frame=len(pads),
                                max_end_dist=1.0, max_site_cost=0, max_edit_frame=len(pads))
    by_id = {site.site_id: site for site in sites}
    for hit in result["exact_hits"]:
        edits = [by_id[key].options[i].edit() for key, i in hit["choices"].items()]
        yield apply_edits(pads, 0, edits), edits


def _compile(order, reference, baselines, pads, hdr, level, hub, target, args, directory, emu, seed_snapshot, jc):
    first = reference[0].start

    def extend(slot_index, route, visits, edits, snapshot):
        if slot_index == len(order):
            yield route, visits, edits
            return
        slot, source = baselines[slot_index], baselines[order[slot_index]]
        original_visit = reference[order[slot_index]]
        start = len(route)
        emu.restore(snapshot)
        new_pads = list(route)

        def step(pad):
            emu.step(pad)
            new_pads.append(pad)

        try:
            # Walk inputs are authored for the current castle slot. Stop the
            # preamble on the actual controllable idle state of this replay.
            stock = pads[reference[slot_index].start:slot.idle]
            for i in range(len(stock) + 512):
                if _zone(emu) != hub:
                    raise Rejected("left the castle while waiting for idle")
                if _idle(emu.st, jc.ACT_IDLE):
                    break
                if i < len(stock):
                    step(stock[i])
                else:
                    last = new_pads[-1][0] if new_pads else 0
                    p = jc.dialog_mash_pad(emu.st, last)
                    step((p.button, p.stick_x, p.stick_y))
            else:
                raise Rejected("did not reach controllable idle after castle dialog")
            for pad in pads[slot.idle:slot.menu]:
                if emu.st.act_select:
                    raise Rejected("Act Select opened early during the painting walk")
                step(pad)
            if not emu.st.act_select or _zone(emu)[0] != level:
                raise Rejected("painting walk failed to reach live Act Select")
            _select_act(emu, source.act, level, source.confirmed - source.menu, step)
            for pad in pads[source.confirmed:source.entry]:
                step(pad)
            if (_zone(emu) != (source.entry_state.level, source.entry_state.area)
                    or emu.st.act_select or emu.st.act != source.act or _warp(emu)[0]):
                raise Rejected("dynamic selector failed to align the course-entry frame")
        except Rejected as exc:
            print(f"  {original_visit.id}: {exc}", file=sys.stderr)
            return

        is_target = target and target[0] == original_visit.id
        if is_target and emu.st.rng not in target[1]:
            choices = _tuned_prefixes(directory, hdr, new_pads, first, target[1], args, jc)
        else:
            choices = [(new_pads, [])]
        for entry_pads, new_edits in choices:
            body = pads[source.entry:original_visit.end]
            result = entry_pads + body
            new_visit = Visit(original_visit.id, start, len(result))
            if new_edits:
                # This edit may touch prior visits. Reconstruct its new prefix
                # from the unchanged block root before continuing.
                emu.restore(seed_snapshot)
                emu.run_to(result, start)
            else:
                emu.restore(snapshot)
            try:
                trace = _trace_visit(emu, result, new_visit, level, hub, jc.ACT_IDLE)
                _compatible_trace(trace, source, slot, level)
                if is_target and trace.rng not in target[1]:
                    raise Rejected("entry did not reproduce a passing seed")
            except Rejected as exc:
                print(f"  {original_visit.id}: {exc}", file=sys.stderr)
                continue
            yield from extend(slot_index + 1, result, visits + [new_visit],
                              edits + new_edits, emu.snapshot())

    yield from extend(0, pads[:first], [], [], seed_snapshot)


def _verify_candidate(order, original, baselines, candidate, movie, level, hub, target, trials, Emu, jc):
    emu, audit = Emu("jp"), []
    emu.run_to(movie, candidate[0].start)
    for slot, (index, visit) in enumerate(zip(order, candidate)):
        entry = []
        trace = _trace_visit(emu, movie, visit, level, hub, jc.ACT_IDLE,
                             on_entry=entry.append if index != slot else None)
        _compatible_trace(trace, baselines[index], baselines[slot], level)
        if target and visit.id == target[0] and trace.rng not in target[1]:
            raise Rejected("Frame-0 target entry seed differs from the passing set")
        row = {"visit": visit.id, "idle": trace.idle, "entry": trace.entry, "exit": visit.end,
               "act": trace.act, "rng": f"0x{trace.rng:04x}", "gt": trace.gt}
        if index != slot:
            row["invariance"] = _audit_visit(emu, movie, entry[0], visit.end, trace.endpoint, trials)
        audit.append(row)
    delta = candidate[-1].end - original[-1].end
    if not baselines[-1].endpoint.matches(Endpoint.read(emu.st), delta):
        raise Rejected("block exit does not have exact time, position and save mask")
    return emu, audit


def _visit_luts(paths, directory, visits, traces, pads):
    from venturi_cli import ROM_FILE

    known = {visit.id for visit in visits}
    if paths.keys() - known:
        raise ValueError("rng_luts names an unknown visit")
    with Path(ROM_FILE["jp"]).open("rb") as rom:
        rom_id = hashlib.file_digest(rom, "sha256").hexdigest()
    luts = []
    for visit, trace in zip(visits, traces, strict=True):
        spec = paths.get(visit.id, {})
        if spec.keys() - {"entry", "body"}:
            raise ValueError("rng_luts accepts only entry and body segments")

        def load(kind, start, end):
            if kind not in spec:
                return None
            anchor = hashlib.sha256(pad_bytes(pads[:start])).hexdigest()
            key = content_key(pad_bytes(pads[start:end]), rom_id, anchor)
            return RngLut.load(directory / spec[kind], key)

        luts.append((load("entry", visit.start, trace.entry),
                     load("body", trace.entry, visit.end)))
    return luts


def _predicted_entry(order, luts, seed, target_index):
    """Predict a target entry through successive slot entrances and visit bodies."""
    for slot, visit in enumerate(order):
        entry = luts[slot][0]
        if entry is None:
            return None
        seed = entry(seed)
        if visit == target_index:
            return seed
        body = luts[visit][1]
        if body is None:
            return None
        seed = body(seed)
    return None


def _rank_orders(orders, luts, seed, target_index, targets):
    def rank(order):
        predicted = _predicted_entry(order, luts, seed, target_index)
        return 0 if predicted in targets else 1 if predicted is None else 2

    # Context (e.g. GT, act select, save flags) can change under reordering.
    # Treat the anchored maps as priorities and keep the live replay decisive.
    return sorted(orders, key=rank)


def reorder(args):
    CliError, Emu, detect_rom, jc, read_m64 = _core()
    manifest = json.loads(args.manifest.read_text())
    movie_path = args.manifest.parent / manifest["movie"]
    if args.out.resolve() == movie_path.resolve():
        raise ValueError("output must be a different file from the input movie")
    try:
        hdr, pads = read_m64(movie_path)
        rom, _, problems = detect_rom(hdr, len(pads), "jp")
    except CliError as exc:
        raise ValueError(str(exc)) from exc
    if rom != "jp" or problems:
        raise ValueError(f"expected a retail JP power-on movie: {problems}")
    level = int(manifest["course"])
    if level not in COURSES:
        raise ValueError("course must be a main course level number")
    visits = [Visit(**visit) for visit in manifest["visits"]]
    validate_intervals(visits, len(pads))
    target = None
    if "target" in manifest:
        spec = manifest["target"]
        seeds = {int(str(seed), 0) for seed in spec["seeds"]}
        if spec["visit"] not in {v.id for v in visits} or not seeds or any(not 0 <= s <= 0xFFFF for s in seeds):
            raise ValueError("target must name a visit and contain a nonempty 16-bit seed set")
        target = (spec["visit"], seeds)
    base = Emu("jp")
    base.run_to(pads, visits[0].start)
    hub = _zone(base)
    if hub[0] not in CASTLE_LEVELS:
        raise ValueError("the visit block must start in a castle area")
    seed_snapshot = base.snapshot()
    seed_rng = base.st.rng
    baselines = [_trace_visit(base, pads, visit, level, hub, jc.ACT_IDLE) for visit in visits]
    if len({trace.painting for trace in baselines}) != 1:
        raise ValueError("visits use different painting warp destinations")
    for trace in baselines:
        _after_progress(trace.start_state, trace, level)
    grand = False
    while base.frame < len(pads):
        base.step(pads[base.frame])
        if base.st.level == 34 and base.st.action == 0x1909:
            grand = True
    final = Endpoint.read(base.st)
    final_action = base.st.action

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="rng-reorder-", dir=args.out.parent) as scratch:
        directory = Path(scratch)
        identity = tuple(range(len(visits)))
        orders = (order for order in permutations(identity) if order != identity)
        if target and manifest.get("rng_luts"):
            luts = _visit_luts(manifest["rng_luts"], args.manifest.parent, visits, baselines, pads)
            target_index = next(i for i, visit in enumerate(visits) if visit.id == target[0])
            orders = _rank_orders(orders, luts, seed_rng, target_index, target[1])
        for order in islice(orders, args.max_orders):
            print("Trying " + ", ".join(visits[i].id for i in order), file=sys.stderr)
            for prefix, actual, edits in _compile(
                    order, visits, baselines, pads, hdr, level, hub, target, args, directory, base, seed_snapshot, jc):
                movie = prefix + pads[visits[-1].end:]
                try:
                    live, audit = _verify_candidate(order, visits, baselines, actual, movie, level,
                                                    hub, target, args.invariance_trials, Emu, jc)
                    live.run_to(movie, len(movie))
                    if not final.matches(Endpoint.read(live.st)) or live.st.action != final_action:
                        raise Rejected("original suffix did not reproduce its final state")
                except Rejected as exc:
                    print(f"  {exc}", file=sys.stderr)
                    continue
                candidate = directory / "candidate.m64"
                _movie(candidate, hdr, movie, jc)
                verification = [sys.executable, str(Path(__file__).with_name("venturi_cli.py")),
                                "verify", str(candidate), "--rom", "jp", "--expect-stars",
                                str(final.stars)]
                if grand:
                    verification.append("--expect-grand-star")
                subprocess.run(verification, check=True, stdout=sys.stderr)
                candidate.replace(args.out)
                return {"out": str(args.out), "delta_frames": 0, "pos_diff": 0.0,
                        "painting": baselines[0].painting,
                        "viewer_penalty": sum(edit.penalty for edit in edits),
                        "toggles": [{"frame": edit.frame, "replace_len": edit.length,
                                     "pads": edit.pads, "camera": edit.camera} for edit in edits],
                        "invariance_trials_per_mode": args.invariance_trials, "visits": audit}
    raise Rejected("no evaluated permutation passed the live zero-frame checks")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("manifest", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--lookback", type=int, default=2400)
    ap.add_argument("--step", type=int, default=12)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--samples", type=int, default=400)
    ap.add_argument("--max-orders", type=int, default=None, help="Limit the number of non-incumbent permutations")
    ap.add_argument("--invariance-trials", type=int, default=20, choices=range(10, 21), metavar="10..20")
    args = ap.parse_args()
    if min(args.lookback, args.step, args.workers, args.samples) < 1 or (args.max_orders is not None and args.max_orders < 1):
        ap.error("lookback, step, workers, samples and max-orders must be positive")
    try:
        print(json.dumps(reorder(args), indent=2))
    except (ValueError, OSError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        ap.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
