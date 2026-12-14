#!/usr/bin/env python3
"""Unit tests for venturi/tools/jp_wr_slack_audit.py."""

from __future__ import annotations

import struct
import sys
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
MAIN_TOOLS = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/tools")
if str(MAIN_TOOLS) not in sys.path:
    sys.path.insert(0, str(MAIN_TOOLS))

import jp_wr_slack_audit as mod  # noqa: E402


class TestJpWrSlackAudit(unittest.TestCase):
    def test_pack_m64_and_pad_roundtrip(self) -> None:
        hdr = bytes(1024)
        pads = [(0x8000, -12, 64), (0x0000, 0, -127), (0x2000, 127, 0)]
        body = mod.pads_to_body(pads)
        self.assertEqual(mod.body_to_pads(body), pads)
        blob = mod.pack_m64(hdr, body)
        self.assertEqual(len(blob), 1024 + 12)
        vi_count, = struct.unpack_from("<I", blob, 12)
        inp_count, = struct.unpack_from("<I", blob, 24)
        self.assertEqual(vi_count, 6)
        self.assertEqual(inp_count, 3)

    def test_v093_donor_frame_gains(self) -> None:
        if not mod.JP_BASE.exists():
            self.skipTest("jp_v136 base movie not present")
        base_body = mod.JP_BASE.read_bytes()[1024:]
        expected = {"v61b_m4": 4, "g74a_m3": 3, "m2f": 2, "v37_m1": 1}
        for name, exp_gain in expected.items():
            donor_body, gain = mod.build_v093_donor_body(base_body, name)
            self.assertEqual(gain, exp_gain)
            self.assertEqual(len(base_body) - len(donor_body), exp_gain * 4)

    def test_live_jp_v094_5774_m7f_idle_and_corner(self) -> None:
        if not mod.JP_BASE.exists():
            self.skipTest("jp_v136 base movie not present")
        import venturi_cli as cli

        built = mod.build_jp_v093_v61b_v094_5774_pads()
        idle_pads = built["idle_122579"]
        corner_pads = built["corner_122553"]
        self.assertEqual(len(idle_pads), 122579)
        self.assertEqual(len(corner_pads), 122553)

        emu = cli.Emu("jp")
        st = emu.st
        for i, p in enumerate(idle_pads):
            emu.step(p)
            if i == 122408:
                self.assertEqual(int(st.level), 14)
                self.assertEqual(int(st.area), 2)
                self.assertEqual(int(st.rng), 0x5774)
                self.assertEqual(int(st.camera_selection_flags) & 4, 4)
            if i == 122552:
                self.assertEqual(int(st.action), 0x03000888)
                self.assertEqual(int(st.rng), 0x3A7A)
        self.assertEqual(int(st.stars), 114)
        self.assertEqual(int(st.action), 0x0C400201)
        self.assertGreater(st.fvel, 597.9)
        self.assertEqual(int(st.camera_selection_flags) & 4, 4)
        self.assertEqual(int(st.rng), 0xC16C)

    def test_live_jp_v097_s5_2c35_and_c792_seeds(self) -> None:
        if not mod.JP_BASE.exists():
            self.skipTest("jp_v136 base movie not present")
        import venturi_cli as cli

        built = mod.build_jp_v097_s5_seeds()
        for key, exp_rng in [("s5_2c35_seed_124402", 0x7361), ("s5_c792_seed_124400", 0x39D4)]:
            pads = built[key]
            emu = cli.Emu("jp")
            st = emu.st
            for p in pads:
                emu.step(p)
            self.assertEqual(int(st.stars), 117)
            self.assertEqual(int(st.level), 14)
            self.assertEqual(int(st.area), 1)
            self.assertEqual(int(st.action), 0x0C400201)
            self.assertEqual(int(st.camera_selection_flags) & 4, 4)
            self.assertEqual(int(st.rng), exp_rng)


if __name__ == "__main__":
    unittest.main()
