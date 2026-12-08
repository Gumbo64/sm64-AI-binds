import ctypes
from dataclasses import replace
import gzip
import io
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import ram_anomaly_diff as ram
from venturi_cli import jc
from tas120_explore.rng_toggles.mine_toggle_bank import RNG_INDEX


POOL = 0x1000


def ptr(slot):
    return POOL + slot * jc.OBJECT_SIZE


def obj(*, behavior=0x7F9890, parent=0, collisions=(), **fields):
    return replace(ram.ObjectState(1, behavior, parent, 0, 0, 0, 16, -1, 0, 0, 0,
                                   (100, 200, 300), 0, len(collisions), collisions), **fields)


def frame(number=10, objects=None, **fields):
    slots = [None] * jc.OBJECT_COUNT
    for slot, entity in (objects or {}).items():
        slots[slot] = entity
    return replace(ram.Frame(number, (13, 1), 0x200, 0x0440, 10, (0, 0, 0), 0, 0, 95, 90, 0x880, 0,
                             0, 0, 0, (0, 0, 0, 0, 0), POOL, ptr(0), (0, 0, 0, 0), tuple(slots)),
                   **fields)


class MarioEventsTests(unittest.TestCase):
    def test_flags_same_frame_coin_jump_warp_speed_and_rng(self):
        old = frame()
        current = frame(11, {239: obj()}, refs=(ptr(239), ptr(239), ptr(239), ptr(239)),
                        action=0x888, action_timer=0, fv=-49, vy=66, pos=(0, 0, 101), coins=100, stars=91,
                        rng=list(RNG_INDEX)[301], time_stop=0x4A, warp_op=0x12, warp_timer=20,
                        warp_dest=(2, 6, 1, 0xF1, 0x1234))
        rows = list(ram.mario_events(old, current, 128))
        by_kind = {kind: message for kind, _, message in rows}
        self.assertEqual(len([1 for kind, _, _ in rows if kind == "mario_object_ref"]), 4)
        self.assertIn("heldObj - -> obj[239]", " ".join(message for _, _, message in rows))
        self.assertEqual(by_kind["forward_speed"], "fv=-49.000")
        self.assertIn("vy=+66.000", by_kind["vertical_speed"])
        self.assertIn("101.0u", by_kind["position_jump"])
        self.assertEqual(by_kind["coin_jump"], "coins 95 -> 100 (+5)")
        self.assertEqual(by_kind["stars"], "stars 90 -> 91")
        self.assertIn("actionTimer=0", by_kind["action_timer_zero"])
        self.assertIn("0x0 -> 0x4a", by_kind["time_stop"])
        self.assertIn("0x0->0x12 (death) timer 0->20", by_kind["warp"])
        self.assertIn("node=0xf1 arg=0x1234", by_kind["warp"])
        self.assertIn("301 forward calls", by_kind["rng_spike"])

    def test_strict_speed_and_position_thresholds_and_warp_countdown(self):
        previous = frame(warp_op=0x12, warp_timer=20)
        current = frame(11, warp_op=0x12, warp_timer=19, pos=(100, 0, 0), fv=48, vy=-65)
        self.assertEqual(list(ram.mario_events(previous, current, 128)), [])
        self.assertIn("timer=19", dict((kind, msg) for kind, _, msg in
                                        ram.ram_events(previous, current, [], 0, 0))["warp_countdown"])
        self.assertIn("warp", {kind for kind, _, _ in
                               ram.mario_events(current, replace(current, warp_timer=0), 128)})


class ObjectsTests(unittest.TestCase):
    def test_object_edges_include_non_mario_collision_and_reused_target(self):
        source = obj(collisions=(ptr(239),))
        old = frame(objects={11: source, 239: obj(behavior=0x100)})
        current = frame(11, {11: source, 239: obj(behavior=0x200)})
        rows = list(ram.object_events(old, current))
        collisions = [msg for kind, _, msg in rows if kind == "object_collision"]
        self.assertEqual(len(collisions), 1)
        self.assertIn("obj[11]", collisions[0])
        self.assertIn("+obj[239]/bhv=0x000200", collisions[0])
        self.assertIn("-obj[239]/bhv=0x000100", collisions[0])
        self.assertTrue(any(kind == "object_lifecycle" and "possible slot reuse" in msg
                            for kind, _, msg in rows))

    def test_collision_decodes_declared_count_bounds_and_stale_entries(self):
        raw = bytearray(jc.OBJECT_SIZE)
        struct.pack_into("<hh4I", raw, jc.OBJ_activeFlags, 1, 1, ptr(3), ptr(239), ptr(12), 0)
        one = ram.ObjectState.read(raw, 0)
        self.assertEqual(one.collisions, (ptr(3),))
        struct.pack_into("<h", raw, jc.OBJ_numCollidedObjs, 7)
        overflow = ram.ObjectState.read(raw, 0)
        self.assertEqual(len(overflow.collisions), 4)
        rows = list(ram.object_events(frame(objects={2: one}), frame(11, {2: overflow})))
        self.assertTrue(any(kind == "collision_count" and "numCollidedObjs=7" in msg
                            for kind, _, msg in rows))

    def test_reader_scans_last_slot_and_mario_state_pointer(self):
        movie = FakeReplay()
        movie.set_slot(239, 0x7F92D0, collision=ptr(7))
        movie.put(movie.mario + jc.MARIO_riddenObj, "I", ptr(239))
        movie.put(movie.mario + jc.MARIO_numCoins, "h", 95)
        sampled = ram.StateReader().read(movie)
        self.assertEqual((len(sampled.objects), sampled.mario_pointer, sampled.coins), (240, movie.mario, 95))
        self.assertEqual(sampled.objects[239].collisions, (ptr(7),))
        self.assertEqual(sampled.refs[2], ptr(239))


class RawRamTests(unittest.TestCase):
    def test_full_ram_diff_patches_rebuild_out_of_symbol_changes_and_growth(self):
        size = ram.BLOCK * 2 + 3
        before = ctypes.create_string_buffer(size)
        after = ctypes.create_string_buffer(size + 4)
        tracker = ram.RamDiff(ctypes.addressof(before), size)
        offsets = (ram.PAGE - 1, ram.PAGE, ram.BLOCK, size - 1, size + 2)
        for address in offsets:
            after[address] = b"\xA5"
        pages, patches, previous_size = tracker.changes(ctypes.addressof(after), len(after), exact=True)
        self.assertEqual(previous_size, size)
        self.assertEqual(pages, [0, ram.PAGE, ram.BLOCK, ram.BLOCK * 2])
        reconstructed = bytearray(before.raw + bytes(4))
        for address, data in patches:
            values = bytes.fromhex(data)
            reconstructed[address:address + len(values)] = values
        self.assertEqual(reconstructed, after.raw)
        self.assertEqual(tracker.changes(ctypes.addressof(after), len(after), exact=True), ([], [], len(after)))

    def test_digest_limits_lines_and_preserves_event_diversity(self):
        digest = ram.Digest(limit=3, keep_all=True)
        for i in range(4):
            digest.add_frame(frame(i), [
                ("forward_speed", 75 + i, f"fv={50 + i}"),
                ("object_state", 89, f"slot {i}"),
                ("coin_jump", 81, "95 -> 100"),
            ])
        rows = digest.rows()
        self.assertEqual({r["kind"] for r in rows}, {"forward_speed", "object_state", "coin_jump"})
        speeds, = [r for r in rows if r["kind"] == "forward_speed"]
        self.assertEqual((speeds["start"], speeds["end"], speeds["frame"]), (0, 3, 3))
        self.assertEqual(digest.counts["object_state"], 4)


class FakeReplay:
    def __init__(self):
        self.mlen = 0x27000
        self.memory = ctypes.create_string_buffer(self.mlen)
        self.b = ctypes.addressof(self.memory)
        self.frame, self.mario = 0, 0x300
        self.A = {"gObjectPool": POOL, "gMarioState": 0x80, "gMarioStates": 0x200,
                  "sWarpDest": 0x84, "sDelayedWarpOp": 0x8C, "sDelayedWarpTimer": 0x8E}
        self.game = SimpleNamespace(memory=SimpleNamespace(data_len=lambda _: self.mlen), store=None)
        self.st = SimpleNamespace(refresh_base=lambda: None, level=13, area=1, rng=0, time_stop=0)
        self.put(self.A["gMarioState"], "I", self.mario)
        self.put(self.mario + jc.MARIO_action, "I", 0x0440)

    def put(self, address, fmt, *fields):
        struct.pack_into("<" + fmt, self.memory, address, *fields)

    def set_slot(self, slot, behavior, *, collision):
        address = ptr(slot)
        self.put(address + jc.OBJ_behavior, "I", behavior)
        self.put(address + jc.OBJ_activeFlags, "hhI", 1, 1, collision)

    def run_to(self, _pads, frame_number):
        while self.frame < frame_number:
            self.frame += 1
            self.put(self.mario + jc.MARIO_numCoins, "h", 95 if self.frame == 1 else 100)
            self.put(self.mlen - 3, "B", self.frame)
            if self.frame == 2:
                self.set_slot(239, 0x7F92D0, collision=ptr(7))
                self.put(self.mario + jc.MARIO_interactObj, "I", ptr(239))


class CommandTests(unittest.TestCase):
    def test_inclusive_single_frame_cli_has_previous_frame_and_raw_baseline(self):
        movie = FakeReplay()
        stdout = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            output, raw_path = Path(tmp, "events.json"), Path(tmp, "bytes.jsonl.gz")
            with (patch.object(ram, "load_power_on_movie", return_value=("jp", [None] * 3, [])),
                  patch.object(ram, "Emu", return_value=movie), redirect_stdout(stdout)):
                self.assertEqual(ram.main(["fake.m64", "--from", "2", "--to", "2", "--out", str(output),
                                           "--raw-out", str(raw_path)]), 0)
            report = json.loads(output.read_text())
            with gzip.open(raw_path, "rt") as file:
                baseline, delta = map(json.loads, file)
        self.assertIn("Full-RAM Glitch & Trick Digest", stdout.getvalue())
        self.assertIn("f2 L13A1 coin_jump coins 95 -> 100 (+5)", stdout.getvalue())
        self.assertIn("object_collision", report["counts"])
        self.assertIn(movie.mlen - ram.PAGE, report["changed_pages"][0]["pages"])
        self.assertEqual((baseline["baseline_frame"], delta["frame"]), (1, 2))
        reconstructed = bytearray.fromhex(baseline["bytes_hex"])
        for address, data in delta["patches"]:
            values = bytes.fromhex(data)
            reconstructed[address:address + len(values)] = values
        self.assertEqual(reconstructed, movie.memory.raw)


if __name__ == "__main__":
    unittest.main()
