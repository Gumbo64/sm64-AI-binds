"""Unit tests for tools/console_check.py and venturi_cli.py console-check / verify --console-check."""
from __future__ import annotations

import io
import json
import os
import struct
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

THIS = os.path.dirname(os.path.abspath(__file__))
if THIS not in sys.path:
    sys.path.insert(0, THIS)
os.environ.setdefault("VENTURI_CLI_REEXEC", "1")

import console_check as cc  # noqa: E402
from venturi_lib import commands  # noqa: E402
from venturi_lib.m64 import M64_DATA_OFFSET, build_header, encode_inputs  # noqa: E402


def _make_clean_hdr(n_inputs: int, rom: str = "us", *, fps: int = 60, plugins: bool = True) -> bytes:
    hdr = bytearray(build_header(None, n_inputs, rom))
    hdr[0x14] = fps
    if plugins:
        for off, label in (
            (0x122, b"TAS Video 1.4.0-5"),
            (0x162, b"TAS Audio 1.4.0-5"),
            (0x1A2, b"TAS Input 1.4.0-5"),
            (0x1E2, b"TAS RSP 1.4.0-5"),
        ):
            hdr[off : off + len(label)] = label
    return bytes(hdr)


def _fake_state(
    *,
    level: int = 16,
    area: int = 1,
    stars: int = 0,
    cf: int = 4,
    pos=(0.0, 0.0, 0.0),
    vel=(0.0, 0.0, 0.0),
    fvel: float = 0.0,
    action: int = 0x0C400201,
):
    return types.SimpleNamespace(
        level=level,
        area=area,
        stars=stars,
        camera_selection_flags=cf,
        pos=pos,
        vel=vel,
        fvel=fvel,
        action=action,
    )


class HeaderAndProtocolTests(unittest.TestCase):
    def test_clean_power_on_movie_passes(self):
        pads = [(0, 0, 0), (cc.BTN_A, 60, -40), (cc.BTN_R, -80, 0)]
        hdr = _make_clean_hdr(len(pads), "us")
        res = cc.audit_header_and_inputs(hdr, pads, file_size=M64_DATA_OFFSET + 4 * len(pads))
        self.assertTrue(res["pass"])
        self.assertEqual(res["failures"], [])
        self.assertEqual(res["warnings"], [])
        self.assertEqual(res["rom"], "us")

    def test_header_hard_failures(self):
        pads = [(0, 0, 0)] * 4
        base_hdr = _make_clean_hdr(len(pads), "us")
        size = M64_DATA_OFFSET + 4 * len(pads)

        # start_type = 1 (savestate)
        h = bytearray(base_hdr)
        h[0x1C] = 1
        r = cc.audit_header_and_inputs(bytes(h), pads, file_size=size)
        self.assertFalse(r["pass"])
        self.assertTrue(any("start_type=1" in f for f in r["failures"]))

        # controllers = 2
        h = bytearray(base_hdr)
        h[0x15] = 2
        r = cc.audit_header_and_inputs(bytes(h), pads, file_size=size)
        self.assertFalse(r["pass"])
        self.assertTrue(any("controllers=2" in f for f in r["failures"]))

        # controller_flags = 0x00000011 (mempak enabled)
        h = bytearray(base_hdr)
        struct.pack_into("<I", h, 0x20, 0x11)
        r = cc.audit_header_and_inputs(bytes(h), pads, file_size=size)
        self.assertFalse(r["pass"])
        self.assertTrue(any("controller_flags" in f for f in r["failures"]))

        # trailing bytes
        r = cc.audit_header_and_inputs(base_hdr, pads, file_size=size + 2)
        self.assertFalse(r["pass"])
        self.assertTrue(any("file_size=" in f for f in r["failures"]))

    def test_fps_zero_and_empty_plugins_warn_and_strict_fails(self):
        pads = [(0, 0, 0)] * 4
        hdr = _make_clean_hdr(len(pads), "jp", fps=0, plugins=False)
        size = M64_DATA_OFFSET + 4 * len(pads)
        res = cc.audit_header_and_inputs(hdr, pads, file_size=size, strict=False)
        self.assertTrue(res["pass"])
        self.assertEqual(len(res["warnings"]), 2)
        strict_res = cc.audit_header_and_inputs(hdr, pads, file_size=size, strict=True)
        self.assertFalse(strict_res["pass"])
        self.assertTrue(any("fps=0" in f for f in strict_res["failures"]))

    def test_protocol_violations_fail(self):
        cases = [
            ("U+D", (cc.BTN_D_UP | cc.BTN_D_DOWN, 0, 0), "Up+Down"),
            ("L+R", (cc.BTN_D_LEFT | cc.BTN_D_RIGHT, 0, 0), "Left+Right"),
            ("L+R+START", (cc.BTN_L | cc.BTN_R | cc.BTN_START, 0, 0), "L+R+Start"),
            ("RESERVED", (cc.BTN_RESERVED, 0, 0), "reserved/RST"),
            ("RST", (cc.BTN_RST, 0, 0), "reserved/RST"),
        ]
        for label, bad_pad, needle in cases:
            with self.subTest(label=label):
                pads = [(0, 0, 0), bad_pad]
                hdr = _make_clean_hdr(len(pads), "us")
                res = cc.audit_header_and_inputs(hdr, pads, file_size=M64_DATA_OFFSET + 4 * len(pads))
                self.assertFalse(res["pass"])
                self.assertTrue(any(needle in f for f in res["failures"]))

    def test_non_neutral_boot_poll_fails(self):
        pads = [(cc.BTN_A, 0, 0), (0, 0, 0)]
        hdr = _make_clean_hdr(len(pads), "us")
        res = cc.audit_header_and_inputs(hdr, pads, file_size=M64_DATA_OFFSET + 4 * len(pads), boot_polls=1)
        self.assertFalse(res["pass"])
        self.assertTrue(any("boot poll" in f for f in res["failures"]))

    def test_oem_stick_warns_by_default_and_fails_only_under_strict_oem(self):
        pads = [(0, 127, 127), (0, -128, 0), (0, 75, 70)]  # 75+70=145 > 140 octagon
        hdr = _make_clean_hdr(len(pads), "us")
        size = M64_DATA_OFFSET + 4 * len(pads)
        res = cc.audit_header_and_inputs(hdr, pads, file_size=size, strict=True, strict_oem_stick=False)
        self.assertTrue(res["pass"])
        self.assertEqual(res["stick"]["outside_oem_oct85_frames"], 3)
        self.assertEqual(res["stick"]["corner_127_frames"], 1)
        self.assertEqual(res["stick"]["neg128_frames"], 1)
        self.assertTrue(any("OEM octagonal" in w for w in res["warnings"]))

        strict_oem = cc.audit_header_and_inputs(hdr, pads, file_size=size, strict_oem_stick=True)
        self.assertFalse(strict_oem["pass"])
        self.assertTrue(any("OEM octagonal" in f for f in strict_oem["failures"]))


class ReplayMonitorTests(unittest.TestCase):
    def test_pu_fixed_cam_with_r_passes(self):
        mon = cc.ReplayConsoleMonitor(initial_cf=0)
        mon.observe(1, (0, 0, 0), _fake_state(cf=4, pos=(0, 0, 0)), {16: "GROUNDS", 18: "VCUTM"})
        mon.observe(2, (0, 0, 0), _fake_state(level=18, cf=0, pos=(100, 0, 100)), {18: "VCUTM"})
        mon.observe(3, (cc.BTN_R, 127, 0), _fake_state(level=18, cf=0, pos=(787840.0, 0, 780049.0)), {18: "VCUTM"})
        mon.observe(4, (0, 0, 0), _fake_state(level=18, cf=4, pos=(0, 0, 0)), {18: "VCUTM"})
        s = mon.summarize()
        self.assertTrue(s["pass"])
        self.assertEqual(s["pu"]["pu_frames"], 1)
        self.assertEqual(s["pu"]["fixed_cam_frames"], 1)
        self.assertEqual(s["pu"]["mario_selected_frames"], 0)
        self.assertEqual(s["pu"]["without_r_frames"], 0)
        self.assertEqual(s["camera"]["fixed_windows"], [[2, 3]])

    def test_pu_mario_cam_fails(self):
        mon = cc.ReplayConsoleMonitor(initial_cf=4)
        mon.observe(1, (cc.BTN_R, 0, 0), _fake_state(level=11, cf=5, pos=(-62810.0, 1371.0, -919810.0)), {11: "WDW"})
        s = mon.summarize()
        self.assertFalse(s["pass"])
        self.assertEqual(s["pu"]["mario_selected_frames"], 1)
        self.assertEqual(s["pu"]["mario_active_frames"], 1)
        self.assertEqual(s["pu"]["first_cam_violation"]["level"], "WDW")

    def test_pu_without_r_warns_and_strict_fails(self):
        mon = cc.ReplayConsoleMonitor(initial_cf=0)
        mon.observe(1, (0, 0, 0), _fake_state(level=11, cf=0, pos=(65536.0, 0.0, 0.0)), {11: "WDW"})
        s = mon.summarize(strict=False)
        self.assertTrue(s["pass"])
        self.assertEqual(s["pu"]["without_r_frames"], 1)
        self.assertTrue(any("R_TRIG" in w for w in s["warnings"]))
        self.assertFalse(mon.summarize(strict=True)["pass"])

    def test_vr4300_fpu_nan_cvt_and_extreme_bounds(self):
        mon_nan = cc.ReplayConsoleMonitor(initial_cf=0)
        mon_nan.observe(1, (0, 0, 0), _fake_state(cf=0, pos=(float("nan"), 0.0, 0.0)))
        self.assertFalse(mon_nan.summarize()["pass"])

        mon_cvt = cc.ReplayConsoleMonitor(initial_cf=0)
        mon_cvt.observe(1, (cc.BTN_R, 0, 0), _fake_state(cf=0, pos=(float(1 << 31), 0.0, 0.0)))
        s_cvt = mon_cvt.summarize()
        self.assertFalse(s_cvt["pass"])
        self.assertEqual(s_cvt["fpu"]["cvt_overflow_2p31_frames"], 1)

        # BitFS 0xA 48.8M speed: warns (< 2^31), fails only under strict
        mon_bitfs = cc.ReplayConsoleMonitor(initial_cf=0)
        mon_bitfs.observe(1, (cc.BTN_R, 0, 0), _fake_state(level=19, cf=0, pos=(65536.0, 0.0, 0.0), fvel=48_800_000.0))
        self.assertTrue(mon_bitfs.summarize(strict=False)["pass"])
        self.assertEqual(mon_bitfs.summarize(strict=False)["fpu"]["extreme_1e7_frames"], 1)
        self.assertFalse(mon_bitfs.summarize(strict=True)["pass"])

    def test_raw_stick_actions_tracked(self):
        mon = cc.ReplayConsoleMonitor(initial_cf=4)
        mon.observe(1, (0, 127, 0), _fake_state(cf=4, action=0x10880899))
        mon.observe(2, (0, -128, 0), _fake_state(cf=4, action=0x00000391))
        s = mon.summarize()
        self.assertEqual(s["raw_stick_actions"]["ACT_FLYING"]["max_axis"], 127)
        self.assertEqual(s["raw_stick_actions"]["ACT_HOLDING_BOWSER"]["max_axis"], 128)


class CliWiringTests(unittest.TestCase):
    def test_console_check_alias_and_no_replay_cli(self):
        self.assertEqual(commands.normalize_argv(["console-check", "a.m64", "--json"]),
                         ["m64", "console-check", "a.m64", "--json"])
        import venturi_cli as vc

        with tempfile.TemporaryDirectory() as td:
            m64_ok = Path(td) / "ok.m64"
            pads = [(0, 0, 0), (cc.BTN_A, 40, 20)]
            m64_ok.write_bytes(_make_clean_hdr(len(pads), "us") + encode_inputs(pads))

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = vc.main(["console-check", str(m64_ok), "--no-replay", "--json"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["pass"])
            self.assertIsNone(payload["replay"])

            m64_bad = Path(td) / "bad.m64"
            bad_pads = [(cc.BTN_L | cc.BTN_R | cc.BTN_START, 0, 0)]
            m64_bad.write_bytes(_make_clean_hdr(len(bad_pads), "us") + encode_inputs(bad_pads))
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = vc.main(["m64", "console-check", str(m64_bad), "--no-replay", "--json"])
            self.assertEqual(rc2, 1)
            payload2 = json.loads(buf2.getvalue())
            self.assertFalse(payload2["pass"])

    def test_verify_with_console_check_flag_parses_and_dispatches(self):
        import venturi_cli as vc

        with patch.object(vc, "cmd_verify", return_value=0) as fn:
            rc = vc.main(["verify", "movie.m64", "--console-check", "--strict-oem-stick", "--match-7310m"])
            self.assertEqual(rc, 0)
            ns = fn.call_args.args[0]
            self.assertTrue(ns.console_check)
            self.assertTrue(ns.strict_oem_stick)
            self.assertTrue(ns.match_7310m)


if __name__ == "__main__":
    unittest.main()
