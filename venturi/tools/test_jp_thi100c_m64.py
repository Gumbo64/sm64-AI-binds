#!/usr/bin/env python3
"""Unit tests for venturi/tools/jp_thi100c_m64.py."""

from __future__ import annotations

import io
import json
import math
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import jp_thi100c_m64 as mod


class TestAngleAndStickMath(unittest.TestCase):
    def test_s16_wrapping(self):
        self.assertEqual(mod.s16(0), 0)
        self.assertEqual(mod.s16(32767), 32767)
        self.assertEqual(mod.s16(32768), -32768)
        self.assertEqual(mod.s16(65535), -1)
        self.assertEqual(mod.s16(-65536), 0)

    def test_s16_diff_shortest_arc(self):
        self.assertEqual(mod.s16_diff(100, 50), 50)
        self.assertEqual(mod.s16_diff(-32700, 32700), 136)
        self.assertEqual(mod.s16_diff(32700, -32700), -136)

    def test_yaw_to_cardinals(self):
        self.assertEqual(mod.yaw_to(0, 0, 0, 100), 0)
        self.assertEqual(mod.yaw_to(0, 0, 100, 0), 16384)
        self.assertEqual(mod.yaw_to(0, 0, -100, 0), -16384)
        self.assertEqual(mod.yaw_to(0, 0, 0, -100), -32768)

    def test_stick_for_yaw_mag_cardinals_and_clamp(self):
        # target_yaw == lakitu_yaw + 0x8000 => straight UP (0, +127)
        self.assertEqual(mod.stick_for_yaw_mag(0, -32768, 127), (0, 127))
        # target_yaw == lakitu_yaw => straight DOWN (0, -127)
        self.assertEqual(mod.stick_for_yaw_mag(0, 0, 127), (0, -127))
        # target_yaw == lakitu_yaw + 16384 => RIGHT (+127, 0)
        self.assertEqual(mod.stick_for_yaw_mag(0, 16384, 127), (127, 0))
        # Clamp magnitude beyond 127
        sx, sy = mod.stick_for_yaw_mag(0, 16384, 200)
        self.assertEqual((sx, sy), (127, 0))


class TestSlackLedgerAndCensus(unittest.TestCase):
    def test_v071_slack_ledger_invariants(self):
        mod.check_slack_ledger_invariants()
        self.assertEqual(mod.V071_SLACK_LEDGER["raw_delta_frames"], 121)
        self.assertEqual(mod.V071_SLACK_LEDGER["rom_floor_frames"], 21)
        self.assertEqual(mod.V071_SLACK_LEDGER["playable_slack_frames"], 100)

    def test_v071_slack_ledger_detects_mismatch(self):
        bad = dict(mod.V071_SLACK_LEDGER)
        bad["raw_delta_frames"] = 999
        with self.assertRaises(AssertionError):
            mod.check_slack_ledger_invariants(bad)

    def test_v072_v078_census_structure(self):
        c = mod.V072_V078_CENSUS_M64
        for k in ("V074_SL_S1", "V075_SL_S3", "V076_SL_S4", "V077_SL_S2"):
            self.assertEqual(c[k]["pass"], 256)
            self.assertEqual(c[k]["pct"], 100.00)
        self.assertEqual(c["V072_THI_S6"]["pass"], 122)
        self.assertEqual(c["V073_THI_S5"]["pass"], 25)
        self.assertEqual(c["V078_SL_100c"]["pass"], 0)
        self.assertEqual(c["V078_SL_100c"]["needle_l10a2"], "0x3f3e")
        self.assertEqual(c["V078_SL_100c"]["needle_l10a1"], "0x8ffb")


class TestFlatGroundDashController(unittest.TestCase):
    def test_turn_phase_avoids_180_turnaround_and_triggers_dive1(self):
        # Facing opposite to target -> stays in "turn" and steers by +14500 (< 16384)
        btn, sx, sy, ph = mod.compute_flat_ground_dash_pad(
            phase="turn", step_idx=0, pos_x=-3670.0, pos_z=2730.0,
            yaw=-14272, lakitu_yaw=16771, action=mod.ACT_WALKING, r_at=49, brake_start=49,
        )
        self.assertEqual(ph, "turn")
        self.assertEqual(btn, 0)
        self.assertGreater(math.hypot(sx, sy), 120)

        # Aligned with target -> presses B and enters dive1
        ty = mod.yaw_to(-3670.0, 2730.0, mod.BLJ_STAGE_X, mod.BLJ_STAGE_Z)
        btn, sx, sy, ph = mod.compute_flat_ground_dash_pad(
            phase="turn", step_idx=8, pos_x=-3670.0, pos_z=2730.0,
            yaw=ty, lakitu_yaw=16771, action=mod.ACT_WALKING, r_at=49, brake_start=49,
        )
        self.assertEqual(ph, "dive1")
        self.assertEqual(btn, mod.BTN_B)

    def test_dive_rollout_and_r_button_and_airbrake(self):
        # Dive slide -> presses A -> roll1
        btn, _, _, ph = mod.compute_flat_ground_dash_pad(
            phase="dive1", step_idx=20, pos_x=-3300.0, pos_z=3400.0,
            yaw=6000, lakitu_yaw=20000, action=mod.ACT_DIVE_SLIDE, r_at=49, brake_start=49,
        )
        self.assertEqual(ph, "roll1")
        self.assertEqual(btn, mod.BTN_A)

        # roll1 lands in ACT_WALKING -> presses B -> dive2
        btn, _, _, ph = mod.compute_flat_ground_dash_pad(
            phase="roll1", step_idx=37, pos_x=-3180.0, pos_z=3930.0,
            yaw=6200, lakitu_yaw=28000, action=mod.ACT_WALKING, r_at=49, brake_start=49,
        )
        self.assertEqual(ph, "dive2")
        self.assertEqual(btn, mod.BTN_B)

        # At step_idx == r_at == brake_start, presses BTN_R and reverses stick
        btn_before, sx_b, sy_b, _ = mod.compute_flat_ground_dash_pad(
            phase="roll2", step_idx=48, pos_x=-2800.0, pos_z=4310.0,
            yaw=8256, lakitu_yaw=32000, action=0x010008A6, r_at=49, brake_start=49,
        )
        btn_at, sx_a, sy_a, _ = mod.compute_flat_ground_dash_pad(
            phase="roll2", step_idx=49, pos_x=-2800.0, pos_z=4310.0,
            yaw=8256, lakitu_yaw=32000, action=0x010008A6, r_at=49, brake_start=49,
        )
        self.assertEqual(btn_before, 0)
        self.assertEqual(btn_at, mod.BTN_R)
        # Dot product between forward-aim stick and airbrake stick must be strongly negative
        self.assertLess(sx_b * sx_a + sy_b * sy_a, -8000)


class TestRecommendedCommandsAndCLI(unittest.TestCase):
    def test_recommended_commands_follow_guardrails(self):
        cmds = mod.recommended_commands()
        self.assertIn("stage_a_full_us_guided_v071", cmds)
        self.assertIn("stage_b_blj_overhang_m78f_to_87star", cmds)
        for name, cmd in cmds.items():
            joined = " ".join(cmd)
            self.assertIn("tools/venturi_cli.py run", joined, name)
            self.assertIn("engine/atlases/star120_jp.json 10", joined, name)
            self.assertIn("--rom jp", joined, name)
            # 1-based COURSE:BIT (never hex mask!)
            self.assertIn("--trial-goal stars:87+THI:3+THI:7", joined, name)
            self.assertIn("--guide-to 96900", joined, name)
            self.assertIn("--max-save-mb 256", joined, name)

    def test_cli_dissect_and_print_commands(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = mod.main(["dissect"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["v071_slack_ledger"]["raw_delta_frames"], 121)
        self.assertEqual(data["v072_v078_census_m64"]["V074_SL_S1"]["pass"], 256)

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = mod.main(["print-commands"])
        self.assertEqual(rc2, 0)
        self.assertIn("stage_a_full_us_guided_v071", buf2.getvalue())
        self.assertIn("stage_b_blj_overhang_m78f_to_87star", buf2.getvalue())


class TestLivePrefixVerification(unittest.TestCase):
    """Live WASM check when run inside the venturi workspace with shared_notes present."""

    SHARED_NOTES = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes")
    PRE_M64 = SHARED_NOTES / "neon_jp_v137_thi_pregoomba_m16f_85star_96959_cf4_PREFIX.m64"
    DASH_M64 = SHARED_NOTES / "neon_jp_v137_thi_goomba_dash_m78f_85star_97110_cf4_PREFIX.m64"

    @unittest.skipUnless(
        PRE_M64.exists() and DASH_M64.exists(),
        "Generated shared_notes prefixes not present",
    )
    def test_saved_prefixes_have_expected_frame_counts(self):
        # Canonical .m64 header is 0x400 bytes + 4 bytes per input sample
        self.assertEqual(self.PRE_M64.stat().st_size, 0x400 + 96959 * 4)
        self.assertEqual(self.DASH_M64.stat().st_size, 0x400 + 97110 * 4)


if __name__ == "__main__":
    unittest.main()
