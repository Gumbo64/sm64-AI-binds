#!/usr/bin/env python3
"""Unit and live-WASM integration tests for `us_ttc_t122_hub_bank.py`."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import us_ttc_t122_hub_bank as bank  # noqa: E402
import venturi_cli as vc  # noqa: E402

HAS_US_ASSETS = os.path.isfile(bank.DEFAULT_WR) and os.path.isfile(
    os.path.join(bank.REFS, bank.VISIT_META["S4"]["il_file"])
)


class TestUsTtcT122Unit(unittest.TestCase):
    def test_visit_meta_invariants(self) -> None:
        self.assertEqual(set(bank.VISIT_META.keys()), {"S4", "S1", "S2", "S5"})
        for name, meta in bank.VISIT_META.items():
            self.assertEqual(meta["a1"] - meta["K"], 17, name)
            self.assertEqual(meta["hub_end"] - meta["hub_start"], 28, name)
            self.assertEqual(meta["a1"] - meta["hub_start"], 149, name)
            self.assertEqual(meta["expect_stars_goal"], meta["expect_stars_seed"] + 1, name)
            self.assertGreater(meta["prev_star_frame"], meta["prev_ascent_start"], name)
            self.assertGreater(meta["hub_start"], meta["prev_star_frame"], name)

    def test_is_on_pedro_corner(self) -> None:
        self.assertTrue(bank.is_on_pedro_corner(bank.LONG_JUMP_LAND, (504.9, -4407.0, -720.9), -1.46))
        # Wrong action
        self.assertFalse(bank.is_on_pedro_corner(0x03000888, (504.9, -4407.0, -720.9), -1.46))
        # Wrong sign on forward velocity
        self.assertFalse(bank.is_on_pedro_corner(bank.LONG_JUMP_LAND, (504.9, -4407.0, -720.9), 1.46))
        # Truncates to 505 instead of 504
        self.assertFalse(bank.is_on_pedro_corner(bank.LONG_JUMP_LAND, (505.0, -4407.0, -720.9), -1.46))
        # Wrong Y
        self.assertFalse(bank.is_on_pedro_corner(bank.LONG_JUMP_LAND, (504.9, -4406.0, -720.9), -1.46))

    def test_build_s4_5774_l6a2_30_shape(self) -> None:
        fake_pads = [(0, 0, 0)] * 124000
        l6 = bank.build_s4_5774_m1fnet_l6a2_30(fake_pads)
        self.assertEqual(len(l6), 30)
        self.assertEqual(l6[0], (0, 52, 70))
        self.assertEqual(l6[16], (0, -33, -123))
        self.assertEqual(l6[26], (0x8000, -40, 127))
        for b, sx, sy in l6:
            self.assertGreaterEqual(sx, -128)
            self.assertLessEqual(sx, 127)
            self.assertGreaterEqual(sy, -128)
            self.assertLessEqual(sy, 127)


@unittest.skipUnless(HAS_US_ASSETS, "requires local US v135 WR and TTC IL assets")
class TestUsTtcT122LiveWasm(unittest.TestCase):
    def test_universal_l6a2_ladder_levels(self) -> None:
        _, mp_pads = vc.read_m64(bank.DEFAULT_WR)
        ladder = bank.build_universal_l6a2_ladder(mp_pads)
        self.assertGreaterEqual(len(ladder), 11)
        for required in (4, 8, 12, 16, 20, 24, 28, 32, 40, 44, 48):
            self.assertIn(required, ladder)
            self.assertEqual(len(ladder[required]), 28)

    def test_export_s4_5774_m1fnet_zero_ram_edit(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            res = bank.export_s4_5774_m1fnet(bank.DEFAULT_WR, out_dir=tmpdir)
            self.assertEqual(res["k_hex"], "0x5774")
            self.assertEqual(res["a1"], 122081)
            self.assertTrue(res["obs"]["ttc_speed_ok"])
            self.assertTrue(res["obs"]["cf_ok"])
            self.assertEqual(res["obs"]["redraws"][:2], [(63, 42, 0), (99, 13, 5)])
            self.assertEqual(res["obs"]["launch_rel"], 122)
            self.assertEqual(res["obs"]["first_corner"][0], 95)
            self.assertEqual(res["idle_frame"], 122207)
            self.assertEqual(res["idle_action"], "0xc400201")
            self.assertAlmostEqual(res["idle_fvel"], 598.0, delta=0.1)
            self.assertEqual(res["idle_cf"] & 4, 4)
            for path in res["files"].values():
                self.assertTrue(os.path.isfile(path))


if __name__ == "__main__":
    unittest.main()
