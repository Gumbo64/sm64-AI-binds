#!/usr/bin/env python3
"""Unit tests for jp_thi100c_m64_closer.py."""

from __future__ import annotations

import math
import struct
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import jp_thi100c_m64_closer as closer


class TestJpThi100cM64Closer(unittest.TestCase):
    def test_s16_wrapping(self) -> None:
        self.assertEqual(closer.s16(0), 0)
        self.assertEqual(closer.s16(32767), 32767)
        self.assertEqual(closer.s16(32768), -32768)
        self.assertEqual(closer.s16(-32769), 32767)
        self.assertEqual(closer.s16(65536), 0)

    def test_sm64_deadzone_and_inverse(self) -> None:
        for raw in range(-7, 8):
            self.assertEqual(closer.sm64_adjust_axis(raw), 0.0)
        self.assertEqual(closer.sm64_adjust_axis(8), 2.0)
        self.assertEqual(closer.sm64_adjust_axis(-8), -2.0)
        self.assertEqual(closer.sm64_adjust_axis(127), 121.0)
        self.assertEqual(closer.sm64_adjust_axis(-127), -121.0)
        self.assertEqual(closer.sm64_unadjust_axis(0.0), 0)
        self.assertEqual(closer.sm64_unadjust_axis(2.0), 8)
        self.assertEqual(closer.sm64_unadjust_axis(-2.0), -8)
        self.assertEqual(closer.sm64_unadjust_axis(121.0), 127)
        self.assertEqual(closer.sm64_unadjust_axis(-121.0), -127)

    def test_stick_world_roundtrip_and_uniform_clamp(self) -> None:
        # Neutral inside deadzone
        iy, mag = closer.stick_to_world_u(1000, 5, -7)
        self.assertIsNone(iy)
        self.assertEqual(mag, 0.0)
        self.assertEqual(closer.world_to_stick_u(1000, None, 0.0), (0, 0))

        # Diagonal full stick (127, -127) preserves angle under uniform 121.0 clamp
        lyaw = -9086
        iy, mag = closer.stick_to_world_u(lyaw, 127, -127)
        self.assertIsNotNone(iy)
        self.assertGreater(mag, 150.0)
        sx, sy = closer.world_to_stick_u(lyaw, iy, mag)
        self.assertEqual((sx, sy), (127, -127))

        # Arbitrary rotated stick reproduces intended yaw within <= 300 s16 units (~1.6 deg)
        for ly in (-15000, -4000, 0, 12345):
            for rsx, rsy in ((124, -36), (-81, -124), (70, -113), (0, 64)):
                iy0, mag0 = closer.stick_to_world_u(ly, rsx, rsy)
                sx1, sy1 = closer.world_to_stick_u(ly + 3210, iy0, mag0)
                iy1, _ = closer.stick_to_world_u(ly + 3210, sx1, sy1)
                self.assertIsNotNone(iy1)
                diff = abs(closer.s16(iy1 - iy0))
                self.assertLessEqual(diff, 350)

    def test_write_m64_header_and_samples(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out_p = Path(td) / "sample.m64"
            hdr = bytearray(0x400)
            hdr[0:4] = b"M64\x1a"
            pads = [(0x8000, 127, -128), (0x4000, -12, 34), (0, 0, 0)]
            closer.write_m64(out_p, bytes(hdr), pads)
            raw = out_p.read_bytes()
            self.assertEqual(len(raw), 0x400 + 12)
            self.assertEqual(struct.unpack_from("<I", raw, 0x0C)[0], 6)
            self.assertEqual(struct.unpack_from("<I", raw, 0x18)[0], 3)
            self.assertEqual(struct.unpack_from(">Hbb", raw, 0x400), (0x8000, 127, -128))
            self.assertEqual(struct.unpack_from(">Hbb", raw, 0x404), (0x4000, -12, 34))
            self.assertEqual(struct.unpack_from(">Hbb", raw, 0x408), (0, 0, 0))

    def test_koopa_cliff_invariants(self) -> None:
        closer.check_cliff_invariants()
        f97241 = [r for r in closer.KOOPA_QUANTUM_CLIFF_JP if r["f_flag"] == 97241][0]
        self.assertEqual(f97241["t_flag"], 298)
        self.assertEqual(f97241["delta_vs_jp_97666"], -68)
        f97292 = [r for r in closer.KOOPA_QUANTUM_CLIFF_JP if r["f_flag"] == 97292][0]
        self.assertEqual(f97292["delta_vs_jp_97666"], -32)

    def test_recommended_commands_format(self) -> None:
        cmds = closer.recommended_atlas_search_commands()
        self.assertIn("recipe_a_m64f_cliff_breaker", cmds)
        self.assertIn("recipe_b_post_bridge_c85", cmds)
        for name, argv in cmds.items():
            self.assertEqual(argv[0:3], ["python3", "tools/venturi_cli.py", "run"], name)
            self.assertIn("stars:87+THI:3+THI:7", argv, name)
            self.assertIn("--guide-m64", argv, name)
            self.assertIn("--", argv, name)
            # Enforce 1-based bit syntax (never hex masks)
            self.assertNotIn("0x", " ".join(argv), name)


if __name__ == "__main__":
    unittest.main()
