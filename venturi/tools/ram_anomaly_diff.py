#!/usr/bin/env python3
"""Compact glitch and trick digest from every frame of a JP or US power-on replay.

Tracks semantic events and diffs every page of WASM linear memory, including
unused object slots and memory outside the known SM64 symbols. Use --raw-out
for an initial snapshot and exact forward byte patches in compressed JSONL.
"""
import argparse
from collections import Counter
from contextlib import ExitStack
import ctypes
from dataclasses import dataclass
import gzip
import heapq
import json
import math
from pathlib import Path
import struct

from venturi_cli import (ACT_NAMES, CliError, Emu, forward_rng_calls, jc, load_power_on_movie,
                      replay_window)


PAGE = 4096
BLOCK = 64 * 1024
RAM_COMPARE = ctypes.CDLL(None).memcmp
RAM_COMPARE.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t)
RAM_COMPARE.restype = ctypes.c_int
POINTER_FIELDS = {"interactObj": jc.MARIO_interactObj, "heldObj": jc.MARIO_heldObj,
                  "riddenObj": jc.MARIO_riddenObj, "usedObj": jc.MARIO_usedObj}
WARP_NAMES = {0: "none", 3: "door", 4: "object", 5: "teleport", 0x11: "star_exit",
              0x12: "death", 0x13: "floor", 0x14: "game_over", 0x17: "credits_start",
              0x18: "credits_next"}
S16 = struct.Struct("<h")
U32 = struct.Struct("<I")
I32 = struct.Struct("<i")
F32 = struct.Struct("<f")


class RamDiff:
    """Compare the live pointer to one previous snapshot, copying changed pages only."""

    def __init__(self, address, size):
        self.previous = ctypes.create_string_buffer(size)
        ctypes.memmove(self.previous, address, size)

    def changes(self, address, size, exact=False):
        prior = self.previous
        prior_address, prior_size = ctypes.addressof(prior), len(prior)
        common = min(prior_size, size)
        pages, patches = [], []
        for block in range(0, common, BLOCK):
            block_end = min(common, block + BLOCK)
            if RAM_COMPARE(prior_address + block, address + block, block_end - block) == 0:
                continue
            for page in range(block, block_end, PAGE):
                count = min(PAGE, common - page)
                if RAM_COMPARE(prior_address + page, address + page, count) == 0:
                    continue
                pages.append(page)
                if exact:
                    before = ctypes.string_at(prior_address + page, count)
                    after = ctypes.string_at(address + page, count)
                    patches.extend(byte_patches(before, after, page))
                ctypes.memmove(prior_address + page, address + page, count)
        if prior_size != size:
            if size > prior_size:
                if exact:
                    patches.append([prior_size, ctypes.string_at(address + prior_size, size - prior_size).hex()])
                pages.extend(range(prior_size // PAGE * PAGE, size, PAGE))
            self.previous = ctypes.create_string_buffer(size)
            ctypes.memmove(self.previous, address, size)
        return sorted(set(pages)), patches, prior_size


def byte_patches(before, after, offset):
    start = None
    for i, (a, b) in enumerate(zip(before, after)):
        if a != b and start is None:
            start = i
        elif a == b and start is not None:
            yield [offset + start, after[start:i].hex()]
            start = None
    if start is not None:
        yield [offset + start, after[start:].hex()]


@dataclass(frozen=True, slots=True)
class ObjectState:
    flags: int
    behavior: int
    parent: int
    interact: int
    action: int
    subaction: int
    timer: int
    intangible: int
    held: int
    status: int
    coin_value: int
    pos: tuple
    vel_y: float
    collision_count: int
    collisions: tuple

    @classmethod
    def read(cls, pool_bytes, offset):
        def field(fmt, member):
            return fmt.unpack_from(pool_bytes, offset + member)[0]
        flags = field(S16, jc.OBJ_activeFlags)
        if not flags:
            return None
        count = field(S16, jc.OBJ_numCollidedObjs)
        return cls(
            flags, field(U32, jc.OBJ_behavior), field(U32, jc.OBJ_parentObj),
            field(U32, jc.OBJ_oInteractType), field(I32, jc.OBJ_oAction), field(I32, jc.OBJ_oSubAction),
            field(I32, jc.OBJ_oTimer), field(I32, jc.OBJ_oIntangibleTimer), field(U32, jc.OBJ_oHeldState),
            field(U32, jc.OBJ_oInteractStatus), field(I32, jc.OBJ_oDamageOrCoinValue),
            struct.unpack_from("<3f", pool_bytes, offset + jc.OBJ_oPosX), field(F32, jc.OBJ_oVelY), count,
            struct.unpack_from("<4I", pool_bytes, offset + jc.OBJ_collidedObjs)[:max(0, min(count, 4))],
        )


@dataclass(frozen=True, slots=True)
class Frame:
    number: int
    zone: tuple
    mario_pointer: int
    action: int
    action_timer: int
    pos: tuple
    fv: float
    vy: float
    coins: int
    stars: int
    health: int
    rng: int
    time_stop: int
    warp_op: int
    warp_timer: int
    warp_dest: tuple
    object_pool: int
    mario_object: int
    refs: tuple
    objects: tuple


class StateReader:
    def __init__(self):
        self.last_objects = bytes(jc.OBJECT_SIZE * jc.OBJECT_COUNT)
        self.objects = (None,) * jc.OBJECT_COUNT

    def read(self, emu):
        st, base, addresses = emu.st, emu.b, emu.A
        pool = addresses["gObjectPool"]
        raw = ctypes.string_at(base + pool, len(self.last_objects))
        objects = []
        for slot, previous in enumerate(self.objects):
            off = slot * jc.OBJECT_SIZE
            stop = off + jc.OBJECT_SIZE
            if raw[off:stop] == self.last_objects[off:stop]:
                objects.append(previous)
            else:
                objects.append(ObjectState.read(raw, off))
        self.last_objects, self.objects = raw, tuple(objects)
        pointer = jc.read_u32(base, addresses["gMarioState"])
        mario = pointer if 0 < pointer <= emu.mlen - jc.MARIO_STATE_SIZE else addresses["gMarioStates"]
        refs = tuple(jc.read_u32(base, mario + off) for off in POINTER_FIELDS.values())
        dest = struct.unpack("<BBBBI", ctypes.string_at(base + addresses["sWarpDest"], 8))
        return Frame(
            emu.frame, (st.level, st.area), pointer, jc.read_u32(base, mario + jc.MARIO_action),
            jc.read_u16(base, mario + jc.MARIO_actionTimer),
            struct.unpack("<3f", ctypes.string_at(base + mario + jc.MARIO_pos, 12)),
            jc.read_f32(base, mario + jc.MARIO_forwardVel), jc.read_f32(base, mario + jc.MARIO_vel + 4),
            jc.read_i16(base, mario + jc.MARIO_numCoins), jc.read_i16(base, mario + jc.MARIO_numStars),
            jc.read_i16(base, mario + jc.MARIO_health), st.rng, st.time_stop,
            jc.read_i16(base, addresses["sDelayedWarpOp"]), jc.read_i16(base, addresses["sDelayedWarpTimer"]),
            dest, pool, jc.read_u32(base, mario + jc.MARIO_marioObj), refs, self.objects,
        )


def pointer_name(frame, pointer):
    if pointer == 0:
        return "-"
    slot = jc.object_slot(frame.object_pool, pointer)
    if slot is None:
        return f"ptr={pointer:#010x}"
    obj = frame.objects[slot]
    return f"obj[{slot}]/bhv={obj.behavior:#08x}" if obj else f"obj[{slot}]/inactive"


def action_name(action):
    return f"{ACT_NAMES.get(action, 'action')}({action:#010x})"


def mario_events(old, cur, rng_threshold):
    if old is None or old.action != cur.action:
        before = action_name(old.action) + " -> " if old else ""
        yield "action", 30, f"{before}{action_name(cur.action)} timer={cur.action_timer}"
    if cur.action and cur.action_timer == 0:
        yield "action_timer_zero", 38, f"{action_name(cur.action)} actionTimer=0"
    for kind, field, limit in (("forward_speed", "fv", 48), ("vertical_speed", "vy", 65)):
        speed = getattr(cur, field)
        if abs(speed) > limit:
            yield kind, 70 + min(25, 10 * (abs(speed) / limit - 1)), f"{field}={speed:+.3f}"
    if old is None:
        return
    if old.zone != cur.zone:
        yield "zone", 95, f"L{old.zone[0]}A{old.zone[1]} -> L{cur.zone[0]}A{cur.zone[1]}"
    delta = math.dist(old.pos, cur.pos)
    if delta > 100:
        context = " across area change" if old.zone != cur.zone else ""
        yield "position_jump", 92 if not context else 64, f"Δpos={delta:.1f}u{context} {old.pos} -> {cur.pos}"
    if old.coins != cur.coins:
        delta = cur.coins - old.coins
        priority = 96 if cur.coins >= 100 > old.coins or delta > 1 else 72 if delta > 0 else 52
        yield "coin_jump", priority, f"coins {old.coins} -> {cur.coins} ({delta:+d})"
    if old.stars != cur.stars:
        yield "stars", 100, f"stars {old.stars} -> {cur.stars}"
    if cur.health <= 0xFF < old.health:
        yield "health", 90, f"health {old.health:#x} -> {cur.health:#x}"
    if old.time_stop != cur.time_stop:
        yield "time_stop", 93, f"gTimeStopState {old.time_stop:#x} -> {cur.time_stop:#x}"
    changed = (old.warp_op, old.warp_dest) != (cur.warp_op, cur.warp_dest)
    unexpected_timer = cur.warp_timer != old.warp_timer and (
        cur.warp_timer == 0 or not cur.warp_op or cur.warp_timer != old.warp_timer - 1)
    if changed or unexpected_timer:
        op = WARP_NAMES.get(cur.warp_op, "unknown")
        kind, level, area, node, arg = cur.warp_dest
        yield "warp", 98, (f"warpOp {old.warp_op:#x}->{cur.warp_op:#x} ({op}) "
                           f"timer {old.warp_timer}->{cur.warp_timer} "
                           f"dest type={kind} L{level}A{area} node={node:#x} arg={arg:#x}")
    if old.rng != cur.rng:
        calls = forward_rng_calls(old.rng, cur.rng)
        if calls is None or calls >= rng_threshold:
            delta = "unreachable transition" if calls is None else f"{calls} forward calls"
            yield "rng_spike", 88, f"RNG {old.rng:#06x} -> {cur.rng:#06x} ({delta})"
    if old.mario_pointer != cur.mario_pointer:
        yield "mario_pointer", 98, f"gMarioState {old.mario_pointer:#x} -> {cur.mario_pointer:#x}"
    for field, prev, curr in zip(POINTER_FIELDS, old.refs, cur.refs):
        before, after = pointer_name(old, prev), pointer_name(cur, curr)
        if before != after:
            yield "mario_object_ref", 94 if field in ("heldObj", "riddenObj") else 83, f"{field} {before} -> {after}"


def object_events(old, cur):
    refs = set(cur.refs) | {cur.mario_object}
    if old:
        refs.update(old.refs)
        refs.add(old.mario_object)
    prior_objects = old.objects if old else (None,) * len(cur.objects)
    for slot, (before, after) in enumerate(zip(prior_objects, cur.objects)):
        if before is after and (before is None or not before.collision_count):
            continue
        ptr = cur.object_pool + slot * jc.OBJECT_SIZE
        priority = 88 if ptr in refs else 60 if (after or before).interact else 36
        label = pointer_name(cur if after else old, ptr)
        spawn = after and not before
        despawn = before and not after
        reuse = before and after and (
            before.behavior != after.behavior or before.parent != after.parent or
            (before.action, before.subaction) == (after.action, after.subaction)
            and after.timer <= 1 < before.timer)
        if old and (spawn or despawn or reuse):
            obj = after or before
            transition = "spawn" if spawn else "despawn" if despawn else f"possible slot reuse from {pointer_name(old, ptr)}"
            coin = f" coin_value={obj.coin_value}" if obj.interact & jc.INTERACT_COIN else ""
            yield "object_lifecycle", priority, (f"{label} {transition} parent={pointer_name(cur if after else old, obj.parent)} "
                                                   f"action={obj.action} timer={obj.timer} vy={obj.vel_y:.3f} "
                                                   f"intangible={obj.intangible} pos={obj.pos}{coin}")
        if before is not after and before and after and not reuse:
            changes = []
            for field in ("action", "subaction", "flags", "held", "status"):
                a, b = getattr(before, field), getattr(after, field)
                if a != b:
                    changes.append(f"{field} {a:#x}->{b:#x}")
            if (before.intangible == 0) != (after.intangible == 0):
                changes.append(f"intangible {before.intangible}->{after.intangible}")
            if after.timer < before.timer:
                changes.append(f"timer {before.timer}->{after.timer}")
            if changes:
                yield "object_state", priority - 4, f"{label} " + ", ".join(changes)
        if after and not 0 <= after.collision_count <= 4:
            yield "collision_count", 96, f"{label} numCollidedObjs={after.collision_count}"
        prev_hits = {pointer_name(old, p) for p in before.collisions} if before else set()
        hits = {pointer_name(cur, p) for p in after.collisions} if after else set()
        previous_count = before.collision_count if before else 0
        count = after.collision_count if after else 0
        if previous_count != count or prev_hits != hits or (reuse and hits):
            added = sorted(hits if reuse else hits - prev_hits)
            removed = sorted(prev_hits if reuse else prev_hits - hits)
            detail = " ".join([*(f"+{p}" for p in added), *(f"-{p}" for p in removed)])
            linked = ptr in refs or any(p in refs for obj in (after, before) if obj for p in obj.collisions)
            yield "object_collision", 90 if linked else 69, f"{label} numCollidedObjs={count} {detail}"


def ram_events(old, cur, pages, prior_size, size):
    if cur.warp_op and (old is None or cur.warp_timer != old.warp_timer):
        yield "warp_countdown", 25, f"warpOp={cur.warp_op:#x} timer={cur.warp_timer}"
    if prior_size != size:
        yield "ram_resize", 80, f"WASM memory {prior_size} -> {size} bytes"
    if pages:
        addresses = ", ".join(f"{p:#x}" for p in pages[:5])
        if len(pages) > 5:
            addresses += ", …"
        yield "ram_pages", 24 + min(55, len(pages) / 4), f"{len(pages)} changed RAM pages ({addresses})"


class Digest:
    def __init__(self, limit, keep_all=False):
        self.limit = limit
        self.counts = Counter()
        self.active = {}
        self.ranked = {}
        self.all_events = [] if keep_all else None
        self.serial = 0

    def add_frame(self, frame, events):
        current = {}
        for kind, score, message in events:
            # Sustained speed and actionTimer windows collapse into one ranked item.
            detail_key = None if kind in ("forward_speed", "vertical_speed", "warp_countdown") else message
            key = frame.zone, kind, detail_key
            row = current.get(key) or self.active.pop(key, None)
            if row is None:
                row = {"kind": kind, "score": score, "frame": frame.number, "start": frame.number,
                       "end": frame.number, "zone": frame.zone, "detail": message}
                self.counts[kind] += 1
            row["end"] = frame.number
            if score > row["score"]:
                row.update(score=score, frame=frame.number, detail=message)
            current[key] = row
        self.flush()
        self.active = current

    def flush(self):
        for row in self.active.values():
            self.serial += 1
            rank = row["score"], -row["frame"], self.serial
            entry = rank, row
            if self.all_events is not None:
                self.all_events.append(row)
            ranked = self.ranked.setdefault(row["kind"], [])
            if len(ranked) < self.limit:
                heapq.heappush(ranked, entry)
            else:
                heapq.heappushpop(ranked, entry)
        self.active = {}

    def rows(self):
        self.flush()
        by_kind = [sorted(entries, reverse=True) for entries in self.ranked.values()]
        chosen = []
        for index in range(max(map(len, by_kind), default=0)):
            tier = sorted((entries[index] for entries in by_kind if len(entries) > index), reverse=True)
            chosen.extend(tier[:self.limit - len(chosen)])
            if len(chosen) == self.limit:
                break
        return sorted((row for _, row in chosen), key=lambda row: (row["frame"], -row["score"]))


def format_digest(report):
    counts = " ".join(f"{key}={value}" for key, value in sorted(report["counts"].items()))
    lines = [
        "Full-RAM Glitch & Trick Digest",
        f"{report['file']} {report['rom'].upper()} f{report['from']}–{report['to']} "
        f"({report['ram_bytes']} RAM bytes, {jc.OBJECT_COUNT} object slots)",
        f"Showing {len(report['highlights'])}/{sum(report['counts'].values())} event windows; "
        f"RNG spike threshold {report['rng_spike_calls']} calls",
        counts,
    ]
    lines.extend(f"WARN {problem}" for problem in report["header_problems"])
    for row in report["highlights"]:
        start, end = row["start"], row["end"]
        window = f"f{start}" if start == end else f"f{start}–{end} (sample f{row['frame']})"
        level, area = row["zone"]
        lines.append(f"{window} L{level}A{area} {row['kind']} {row['detail']}")
    return "\n".join(lines)


def analyze(emu, pads, first, last, rng_threshold, limit, keep_all=False, raw=None):
    digest = Digest(limit, keep_all)
    reader = StateReader()
    ram, previous = None, None
    all_pages = [] if keep_all else None
    for live in replay_window(emu, pads, max(0, first - 1), last):
        live.st.refresh_base()
        live.mlen = live.game.memory.data_len(live.game.store)
        if ram is None:
            ram = RamDiff(live.b, live.mlen)
            if raw is not None:
                print(json.dumps({"baseline_frame": live.frame, "size": live.mlen,
                                  "bytes_hex": ram.previous.raw.hex()}), file=raw)
        cur = reader.read(live)
        if cur.number >= first:
            pages, patches, prior_size = ram.changes(live.b, live.mlen, exact=raw is not None)
            if raw is not None:
                print(json.dumps({"frame": cur.number, "size": live.mlen, "patches": patches}), file=raw)
            if all_pages is not None:
                all_pages.append({"frame": cur.number, "size": live.mlen, "pages": pages})
            events = (*mario_events(previous, cur, rng_threshold), *object_events(previous, cur),
                      *ram_events(previous, cur, pages, prior_size, live.mlen))
            digest.add_frame(cur, events)
        previous = cur
    report = {"ram_bytes": emu.mlen, "counts": dict(digest.counts), "highlights": digest.rows()}
    if keep_all:
        report.update(events=sorted(digest.all_events, key=lambda row: row["frame"]), changed_pages=all_pages)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("m64")
    parser.add_argument("--rom", choices=("jp", "us"), help="override the movie header ROM")
    parser.add_argument("--from", dest="first", type=int, required=True, help="first frame, inclusive")
    parser.add_argument("--to", dest="last", type=int, required=True, help="last frame, inclusive")
    parser.add_argument("--rng-spike", type=int, default=128, metavar="CALLS")
    parser.add_argument("--limit", type=int, default=36, help="maximum highlights in the digest")
    parser.add_argument("--out", type=Path, help="also write every event window and changed page address as JSON")
    parser.add_argument("--raw-out", type=Path, help="also write exact RAM changes in gzip-compressed JSONL")
    args = parser.parse_args(argv)
    try:
        rom, pads, problems = load_power_on_movie(args.m64, args.rom)
        if not 0 <= args.first <= args.last <= len(pads):
            raise CliError(f"window [{args.first}, {args.last}] is outside [0, {len(pads)}] or reversed")
        if args.rng_spike < 1 or args.limit < 1:
            raise CliError("--rng-spike and --limit must be positive")
        for target in (args.raw_out, args.out):
            if target and target.exists() and target.samefile(args.m64):
                raise CliError("output paths must differ from the input movie")
        if args.raw_out and args.out and args.raw_out.resolve() == args.out.resolve():
            raise CliError("--raw-out and --out need distinct paths")
        with ExitStack() as stack:
            raw = stack.enter_context(gzip.open(args.raw_out, "wt", compresslevel=1)) if args.raw_out else None
            findings = analyze(Emu(rom), pads, args.first, args.last, args.rng_spike,
                               args.limit, keep_all=args.out is not None, raw=raw)
        report = {"file": args.m64, "rom": rom, "from": args.first, "to": args.last,
                  "header_problems": problems, "rng_spike_calls": args.rng_spike, **findings}
        if args.out:
            args.out.write_text(json.dumps(report, indent=2) + "\n")
        print(format_digest(report))
    except (CliError, OSError, ValueError) as error:
        parser.exit(2, f"ERROR: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
