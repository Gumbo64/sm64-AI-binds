#!/usr/bin/env python3
"""Unit and live-emulator regression tests for `us_ttc_s4_m1f_wr.py`."""

from __future__ import annotations

import math
import os
import sys
import unittest

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if THIS_DIR not in sys.path:
    sys.path.insert(0, THIS_DIR)

import us_ttc_s4_m1f_wr as mod  # noqa: E402


HAVE_LIVE_ASSETS = (
    os.path.exists(mod.DEFAULT_WR)
    and os.path.exists(mod.DEFAULT_M1F)
    and os.path.exists(mod.DEFAULT_S4_IL)
)


class TestPureHelpers(unittest.TestCase):
    def test_stick_for_yaw_cardinals(self):
        # dy = 0 -> forward (+Z -> sy = -127, sx = 0)
        self.assertEqual(mod.stick_for_yaw(0, 0, 127), (0, -127))
        # dy = +16384 (+90 deg) -> sx = +127, sy = 0
        self.assertEqual(mod.stick_for_yaw(0, 16384, 127), (127, 0))
        # dy = 32768 (180 deg) -> sx = 0, sy = +127
        self.assertEqual(mod.stick_for_yaw(0, 32768, 127), (0, 127))
        # dy = -16384 -> sx = -127, sy = 0
        self.assertEqual(mod.stick_for_yaw(0, -16384, 127), (-127, 0))
        # mag == 0 -> neutral
        self.assertEqual(mod.stick_for_yaw(12345, 54321, 0), (0, 0))

    def test_turned_pad_identity_and_quarter_turn(self):
        self.assertEqual(mod.turned_pad((0x8000, 50, -80), 1000, 1000), (0x8000, 50, -80))
        self.assertEqual(mod.turned_pad((0x2000, 0, 0), 1000, 9999), (0x2000, 0, 0))
        # Rotating camera by -16384 (cy_src - cy_dst = +16384) maps (0, -127) -> (127, 0)
        b, sx, sy = mod.turned_pad((0x8000, 0, -127), 16384, 0)
        self.assertEqual(b, 0x8000)
        self.assertAlmostEqual(sx, 127, delta=1)
        self.assertAlmostEqual(sy, 0, delta=1)

    def test_turned_pad_preserves_magnitude(self):
        for cy_src in (0, 4096, 17321, -8218):
            for cy_dst in (0, 9123, -15000, 32000):
                _, nx, ny = mod.turned_pad((0, 60, -80), cy_src, cy_dst)
                self.assertAlmostEqual(math.hypot(nx, ny), 100.0, delta=1.5)

    def test_signed_lfsr_delta(self):
        self.assertEqual(mod.signed_lfsr_delta(22282, 22282), 0)
        self.assertEqual(mod.signed_lfsr_delta(22282, 22327), 45)
        self.assertEqual(mod.signed_lfsr_delta(22282, 22270), -12)
        self.assertEqual(mod.signed_lfsr_delta(22282, 36581), 14299)
        # Wraparound across 0
        self.assertEqual(mod.signed_lfsr_delta(65110, 5), 9)
        self.assertEqual(mod.signed_lfsr_delta(5, 65110), -9)

    def test_classify_s5_roll(self):
        self.assertEqual(mod.classify_s5_roll(16384), "vertical_no_floor")
        self.assertEqual(mod.classify_s5_roll(-16384), "vertical_no_floor")
        self.assertEqual(mod.classify_s5_roll(-32768), "upside_down_no_floor")
        self.assertEqual(mod.classify_s5_roll(32768), "upside_down_no_floor")
        self.assertEqual(mod.classify_s5_roll(-29168), "wr_side_floor")
        self.assertEqual(mod.classify_s5_roll(22384), "il_side_floor_pause_required")
        self.assertEqual(mod.classify_s5_roll(24784), "il_side_floor_pause_required")
        self.assertEqual(mod.classify_s5_roll(0), "flat_top_floor")

    def test_build_s5_pause_sequence(self):
        seq = mod.build_s5_pause_sequence((90, 85), (10, -20))
        # Minimum 5-frame sequence: A+START -> 0 -> START -> 0 -> A (3 pause frames)
        self.assertEqual(len(seq), 5)
        self.assertEqual(seq[0], (0x9000, 90, 85))
        self.assertEqual(seq[1], (0, 0, 0))
        self.assertEqual(seq[2], (0x1000, 0, 0))
        self.assertEqual(seq[3], (0, 0, 0))
        self.assertEqual(seq[4], (0x8000, 10, -20))
        # No R-button bit (0x0010) in any frame (preserves cf&4==4)
        for b, _, _ in seq:
            self.assertEqual(b & 0x0010, 0)
        with self.assertRaises(ValueError):
            mod.build_s5_pause_sequence((0, 0), extra_pause_frames=-1)


@unittest.skipUnless(HAVE_LIVE_ASSETS, "Live US WR / M1F / IL assets not present")
class TestLiveEmulatorVerification(unittest.TestCase):
    def test_0x5774_s5_vertical_lock(self):
        res = mod.diagnose_5774()
        self.assertEqual(res["m1f_idle_frame"], 122207)
        self.assertEqual(res["m1f_idle_action"], "0x0c400201")
        self.assertEqual(res["m1f_idle_cf"] & 4, 4)
        self.assertTrue(res["s5_locked_vertical"])
        self.assertEqual(res["m1f_dt8"]["s5_roll"], 16384)
        self.assertEqual(res["m1f_dt8"]["action"], "0x03000886")
        self.assertEqual(res["wr_dt8"]["action"], "0x04000470")

    def test_wr_fast_d21_and_diagnostic_s35_gate(self):
        res = mod.verify_wr_fast_d21(diagnostic_s35_dyaw=-390)
        # Zero-RAM-edit -2f wallhit at f=122,251
        self.assertEqual(res["fast_d32_m2f"]["wall_frame"], 122251)
        self.assertEqual(res["fast_d32_m2f"]["wall_delta_vs_wr"], -2)
        self.assertEqual(res["fast_d32_m2f"]["wall_action"], "0x000008a7")
        # Zero-RAM-edit -1f wallhit at f=122,252
        self.assertEqual(res["fast_d33_m1f"]["wall_frame"], 122252)
        self.assertEqual(res["fast_d33_m1f"]["wall_delta_vs_wr"], -1)
        # Zero-RAM-edit -1f y=-19.0 landing at f=122,258 + immediate DJ at 122,259
        land = res["zero_ram_edit_s35_land_f122258"]
        self.assertEqual(land["action"], "0x04000470")
        self.assertEqual(land["dj_action"], "0x03000881")
        self.assertEqual(land["cf"] & 4, 4)
        # Diagnostic s35 gate completes WR upper ascent at f=122,366 (-1f)
        diag = res["diagnostic_s35_gate_only"]
        self.assertEqual(diag["exit_frame"], 122366)
        self.assertEqual(diag["delta_vs_wr"], -1)
        self.assertEqual(diag["stars"], 115)
        self.assertEqual(diag["cf"] & 4, 4)

    def test_s4_il_f926_m4f_and_cf4_restore(self):
        res = mod.verify_s4_il_diagnostic()
        self.assertEqual(res["seed_idx"], 36581)
        self.assertEqual(res["delta_idx_from_wr"], 14299)
        self.assertEqual(res["exit_frame"], 122363)
        self.assertEqual(res["exit_delta_vs_wr"], -4)
        self.assertEqual(res["l6a2_frame"], 122477)
        self.assertEqual(res["l6a2_delta_vs_wr"], -4)
        self.assertEqual(res["cf_at_l6a2"], 4)
        self.assertEqual(res["stars_at_l6a2"], 115)

    def test_v095_to_v099_dgt_invariance(self):
        res = mod.check_downstream_invariance(dgts=(0, -1, -4))
        self.assertTrue(res["all_passed"])
        self.assertEqual(res["v095_k_rng"], "0xea26")
        proj = {r["dgt"]: r["projected_total_first_hit"] for r in res["results"]}
        self.assertEqual(proj[0], 128777)
        self.assertEqual(proj[-1], 128776)
        self.assertEqual(proj[-4], 128773)


if __name__ == "__main__":
    unittest.main()
