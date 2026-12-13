#!/usr/bin/env python3
"""Unit tests for venturi/tools/us_postsl_audit.py."""
from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import us_postsl_audit as upa  # noqa: E402
import venturi_cli as vc  # noqa: E402

SHARED_NOTES = Path(
    "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes"
)
US_WR = SHARED_NOTES / "us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64"


class TestUsPostSlAuditHelpers(unittest.TestCase):
    def test_apply_pad_edits_copies_and_replaces(self) -> None:
        base = [(0, 0, 0), (1, 2, 3), (4, -5, 6)]
        mod = upa.apply_pad_edits(base, [(1, (32768, -8, 67))])
        self.assertEqual(base[1], (1, 2, 3))
        self.assertEqual(mod, [(0, 0, 0), (32768, -8, 67), (4, -5, 6)])

    def test_apply_pad_edits_bounds_check(self) -> None:
        with self.assertRaises(IndexError):
            upa.apply_pad_edits([(0, 0, 0)], [(1, (0, 0, 0))])
        with self.assertRaises(IndexError):
            upa.apply_pad_edits([(0, 0, 0)], [(-1, (0, 0, 0))])

    def test_write_us_m64_header_and_roundtrip(self) -> None:
        hdr = bytearray(1024)
        hdr[0:4] = b"M64\x1a"
        struct.pack_into("<I", hdr, 0x04, 3)
        hdr[0xE8] = 0x45  # US country code
        pads = [(0, 0, 0), (32768, -128, 127), (4096, 10, -20)]
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "test.m64"
            upa.write_us_m64(out, pads, bytes(hdr))
            raw = out.read_bytes()
            self.assertEqual(len(raw), 1024 + 4 * len(pads))
            self.assertEqual(struct.unpack_from("<I", raw, 0x0C)[0], len(pads) * 2)
            self.assertEqual(struct.unpack_from("<I", raw, 0x18)[0], len(pads))
            _, read_pads = vc.read_m64(str(out))
            self.assertEqual(read_pads, pads)

    def test_ttc_fastdraw_seed_specs_consistent(self) -> None:
        for key in ("s4_9071", "s4_d218", "s2_34cf"):
            spec = upa.TTC_FASTDRAW_SEEDS[key]
            self.assertEqual(int(spec["seed_frames"]) - int(spec["a1_frame"]), 39)
            self.assertEqual(int(spec["a1_frame"]) - int(spec["k_frame"]), 17)
            self.assertEqual(int(spec["expected_il_launch"]), 117)
            self.assertTrue(spec["edits"])
            for f_edit, _ in spec["edits"]:
                self.assertLess(f_edit, int(spec["k_frame"]))

    def test_finalize_visit_arithmetic(self) -> None:
        v = upa._finalize_visit(
            {
                "start": 1000,
                "course_lvl": 14,
                "course_entry": 1267,
                "a1": 1311,
                "end": 1713,
                "grabs": [{"frame": 1598, "stars": 115, "action": "0x00001904", "level": 14, "area": 1}],
                "fall_star": 1,
                "idle_in_level": 2,
                "bonk": 1,
                "ledge": 0,
            }
        )
        self.assertEqual(v["total_frames"], 713)
        self.assertEqual(v["hub_frames"], 267)
        self.assertEqual(v["sel_frames"], 44)
        self.assertEqual(v["play_frames"], 402)
        self.assertEqual(v["exit_minus_grab"], 115)


@unittest.skipUnless(US_WR.exists(), "us_v135 FRAMES WR .m64 not present")
class TestUsPostSlAuditIntegration(unittest.TestCase):
    def test_build_s4_9071_seed_live_wasm(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "s4_9071.m64"
            res = upa.build_ttc_seed(US_WR, "s4_9071", out, verify_il_draw=True)
            self.assertEqual(res["k_rng"], "0x9071")
            self.assertEqual(res["a1_ttc_speed"], 2)
            self.assertEqual(res["il_launch"], 117)
            self.assertEqual(res["end_stars"], 114)
            self.assertEqual(int(res["end_cf"]) & 4, 4)


if __name__ == "__main__":
    unittest.main()
