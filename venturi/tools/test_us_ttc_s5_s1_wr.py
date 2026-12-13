#!/usr/bin/env python3
"""Unit tests for venturi/tools/us_ttc_s5_s1_wr.py (PedroLaunch port + S5/S1 near-T=122 seeds)."""

from __future__ import annotations

import os
import sys
import unittest

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if THIS_DIR not in sys.path:
    sys.path.insert(0, THIS_DIR)
MAIN_TOOLS = "/workspaces/sm64-combined/sm64-AI-binds/venturi/tools"
if MAIN_TOOLS not in sys.path:
    sys.path.insert(0, MAIN_TOOLS)

import midlevel_0f as mid  # noqa: E402
import us_ttc_s5_s1_wr as w  # noqa: E402
import venturi_cli as vc  # noqa: E402
from us_ttc_t122_hub_bank import DEFAULT_WR, VISIT_META, eval_approach_from_k, load_il_approaches  # noqa: E402


class TestPedroMathPure(unittest.TestCase):
    def test_sins_coss_quantization(self):
        # SM64 4096-entry table quantizes angle by (a & 0xFFFF) >> 4
        self.assertEqual(w._sins(0), w._sins(15))
        self.assertEqual(w._coss(0), w._coss(15))
        self.assertAlmostEqual(w._sins(0x4000), 1.0, places=5)
        self.assertAlmostEqual(w._coss(0x4000), 0.0, places=5)

    def test_ladder_schedule_matches_pedro_physics(self):
        # From -1.46 landed with 26..28 frames remaining, ladder must find valid share & schedule
        for rem in (26, 27, 28):
            sched = w._schedule(-1.46, True, rem)
            self.assertIsNotNone(sched, f"rem={rem}")
            n, wait = sched
            back = w._ladder_back(-1.46, True, n - wait)
            self.assertIsNotNone(back)
            end_v = w._ladder_end(-1.46, True, n - wait, back)
            self.assertAlmostEqual(end_v, w.LAUNCH_SPEED, delta=0.6)


class TestLiveWasmPedroAndSeeds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.has_wr = os.path.isfile(DEFAULT_WR)
        if cls.has_wr:
            _, cls.pads = vc.read_m64(DEFAULT_WR)

    def test_pedro_launch_live_on_v135_s2_and_s5(self):
        if not self.has_wr:
            self.skipTest("US WR movie not present")
        for nm, c_rel, p_rel in [("S2", 96, 123), ("S5", 95, 123)]:
            a1 = VISIT_META[nm]["a1"]
            e = vc.Emu("us")
            e.run_to(self.pads, a1 + c_rel)
            lp = w.pedro_launch_from_corner(e, a1, p_rel, prev_button=self.pads[a1 + c_rel - 1][0])
            self.assertIsNotNone(lp, f"{nm} launch failed")
            self.assertEqual(e.frame - a1, p_rel + 4)
            self.assertEqual(int(e.st.action), w.IDLE)
            self.assertAlmostEqual(float(e.st.fvel), 598.0, delta=0.15)
            self.assertEqual(mid._read_cf(e.game, e.A) & 4, 4)

    def test_s5_2c35_l6a2_30_live_k_and_opening(self):
        if not self.has_wr:
            self.skipTest("US WR movie not present")
        m5 = VISIT_META["S5"]
        l6_52 = w.build_s5_2c35_m1fnet_l6a2_30(self.pads)
        self.assertEqual(len(l6_52), 30)
        ils = load_il_approaches(length=17 + 105)
        pre = list(self.pads[: m5["hub_start"]]) + l6_52 + list(self.pads[m5["hub_end"] : m5["K"]])
        e = vc.Emu("us")
        e.run_to(pre, m5["K"] + 2)
        self.assertEqual((e.st.level, e.st.area), (14, 2))
        self.assertEqual(int(e.st.rng), 0x2C35)
        self.assertEqual(mid._read_cf(e.game, e.A) & 4, 4)
        ks = e.snapshot()
        obs = eval_approach_from_k(e, ks, ils["S5"][: 17 + 100], m5["a1"] + 2, seed=None, until_rel=100)
        self.assertTrue(obs["ttc_speed_ok"])
        self.assertTrue(obs["cf_ok"])
        self.assertEqual(obs["redraws"][0], (63, 42, 0))
        self.assertEqual(obs["first_corner"][0], 93)


if __name__ == "__main__":
    unittest.main()
