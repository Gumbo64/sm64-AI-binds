"""ABC Trials regression tests. Set ABC_TRIALS_DIR for the local fixture tests."""

import itertools
import json
import os
import struct
import unittest
from pathlib import Path

from abc_trials_extract import BINDS, checked_rom, collision, extract
from abc_trials_verify import ATLAS, RECORD, milestones, records, samples, summarize


class Trials(unittest.TestCase):
    def test_signed_force_and_water(self):
        vals = [64, 1, -1, 0, 1, 4, 1, 0, 0, 0, -512, 65, 68, 1, 0, -5, -6, 7, 8, 9, 66]
        raw = struct.pack(f">{len(vals)}h", *vals)
        mesh = collision(raw)
        self.assertEqual(mesh["triangles"][0]["force"], -512)
        self.assertEqual(mesh["water"], [(0, -5, -6, 7, 8, 9)])
        self.assertEqual(mesh["end"], len(raw))
        vals[7] = 1
        with self.assertRaises(ValueError):
            collision(struct.pack(f">{len(vals)}h", *vals))

    def test_trailing_buttons(self):
        movie = bytearray(1032)
        movie[:5] = b"M64\x1a\x03"
        movie[21], movie[24], movie[28] = 1, 1, 2
        movie[-1] = 128
        self.assertEqual(samples(movie), 2)
        with self.assertRaises(ValueError):
            samples(movie[:-1])
        movie[-4] = 128
        with self.assertRaisesRegex(ValueError, "A held at input 1"):
            samples(movie)

    def test_finish_needs_warp(self):
        def poll(i, level, act):
            return RECORD.pack(
                i, 0, 0, act, 0, 0, level, 1, 1, 0, 0, 0, 1840, 28553, -6752, *([0] * 7)
            )

        raw = poll(0, 9, 0x1904) + poll(1, 9, 0)
        self.assertFalse(summarize(records(raw), [])["grand_star"])
        self.assertEqual(summarize(records(raw + poll(2, 25, 0)), [])["grand_star_poll"], 1)
        with self.assertRaises(ValueError):
            records(raw + poll(3, 25, 0))

    def test_atlas(self):
        steps = milestones()
        self.assertEqual([s["bonus"] for s in steps], list(range(1, 65)))
        self.assertEqual((steps[0]["min_y"], steps[-1]["min_y"]), (0, 28553))
        self.assertTrue(all(a["min_y"] < b["min_y"] for a, b in itertools.pairwise(steps)))

        def kinds(node):
            yield node["kind"]
            for child in node.get("children", []):
                yield from kinds(child)
            for directive in node["params"].get("bound_directives", []):
                yield directive["kind"]

        atlas = json.loads(ATLAS.read_text())["atlas"]
        trials = next(c for c in atlas["children"] if c["name"] == "Trials")
        compression = next(c for c in trials["children"] if c["name"] == "Compression")
        self.assertEqual(compression["kind"], "PhaseLens")
        self.assertLessEqual(compression["params"]["phase_bins"], 16)
        self.assertIn(
            {"kind": "Platform", "beh_hint": "Thwomp"},
            [d["target"] for d in compression["params"]["bound_directives"]],
        )
        actual = set(kinds(atlas))
        for name in [
            "HolpLens",
            "CloneHoldLens",
            "CorkBoxDupeLens",
            "ObjSlotLens",
            "PhaseLens",
        ]:
            self.assertIn(name, actual)
        for name in [
            "GoTo",
            "Arc",
            "EnemyLure",
            "PusherClip",
            "Wallclip",
            "SpeedBuild",
            "DynGeo",
            "RngSteer",
        ]:
            self.assertIn("Inverse::" + name, actual)

    @unittest.skipUnless(os.getenv("ABC_TRIALS_DIR"), "local ROM and replay required")
    def test_reference(self):
        from abc_trials_parity import compare
        from abc_trials_verify import first_crossings

        root = Path(os.environ["ABC_TRIALS_DIR"])
        data = extract(
            checked_rom(root / "abc_trials.z64"),
            (BINDS / "baserom.us.z64").read_bytes(),
            (BINDS / "rust/src/sm64/mupen/tables.rs").read_text(),
        )
        self.assertEqual(data["spawn_yaw_xyz"], (180, -7000, 0, 7750))
        self.assertEqual(len(data["objects"]), 184)
        self.assertEqual(len(data["behavior_changes"]), 74)
        self.assertEqual(len(data["terrain"]["vertices"]), 901)
        self.assertEqual(len(data["terrain"]["triangles"]), 1323)
        self.assertEqual(data["terrain"]["water"], [(0, 6165, 6321, 7365, 7521, 16108)])
        rows = records((root / "jongyon_trace.bin").read_bytes())
        steps = milestones()
        report = summarize(rows, steps)
        self.assertEqual((report["first_star_poll"], report["grand_star_poll"]), (54180, 54513))
        polls = [row[0] for _, row in first_crossings(rows, steps)]
        self.assertEqual(len(polls), 64)
        self.assertEqual(polls, sorted(set(polls)))
        result, _ = compare(
            root / "sm64_headless_abc_trials.wasm",
            root / "jongyon_iCantTurnBackTime61b_3rdEra_2.m64",
            rows,
        )
        self.assertEqual(result["first_differences"], {})
        self.assertEqual(result["exact_xyz_action"], 56607)
