#!/usr/bin/env python3
"""Unit tests for tools/gpu_vi_proxy.py and the v91 vi_scorer backend/CLI wiring (no emulator needed)."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

try:
    import gpu_vi_proxy as gp
    import numpy as np
except SystemExit as e:  # numpy unavailable for this interpreter
    gp = None
    _SKIP = str(e)
else:
    _SKIP = ""

import vi_scorer as vs


@unittest.skipIf(gp is None, _SKIP)
class TestFrustum(unittest.TestCase):
    def test_in_view(self):
        P = np.array([[0, 0, -1000.0], [0, 0, 1000.0], [5000, 0, -1000.0], [0, 0, -30000.0], [0, 0, -50.0]])
        self.assertEqual(gp.in_view_mask(P, (0, 0, 0), (0, 0, -1)).tolist(), [True, False, False, False, True])

    def test_culling_radius_admits_edge(self):
        # x just beyond the frustum edge at z=-1000 but within the 300u culling radius
        edge = 1000 * np.tan(np.radians(gp.FOV_DEG / 2 + 1))
        P = np.array([[edge + 250, 0, -1000.0], [edge + 350, 0, -1000.0]])
        self.assertEqual(gp.in_view_mask(P, (0, 0, 0), (0, 0, -1)).tolist(), [True, False])

    def test_empty(self):
        self.assertEqual(len(gp.in_view_mask(np.zeros((0, 3)), (0, 0, 0), (0, 0, -1))), 0)


@unittest.skipIf(gp is None, _SKIP)
class TestModel(unittest.TestCase):
    def test_ridge_recovers_linear(self):
        rng = np.random.default_rng(1)
        X = rng.normal(size=(500, len(gp.FEATURES)))
        y = 2 * X[:, 0] - X[:, 2] + 0.5
        m = gp.ridge_fit(X, y, 1e-6)
        self.assertGreater(gp.r2(y, gp.ridge_predict(m, X)), 0.999)

    def test_spearman_ties(self):
        self.assertAlmostEqual(gp.spearman(np.array([1, 2, 2, 3.0]), np.array([1, 2, 2, 3.0])), 1.0)

    def test_lag_targets_lead(self):
        tr = {"vi": [0, 2, 4, 7, 9, 11], "lead": 1}
        self.assertEqual(gp.lag_targets(tr, 0, 4).tolist(), [0.0, 1.0, 0.0, 0.0])
        self.assertEqual(gp.lag_targets(tr, 0, 4, lead=0).tolist(), [0.0, 0.0, 1.0, 0.0])

    def _feats(self, levels):
        n = len(levels)
        X = np.zeros((n, len(gp.FEATURES)), dtype=np.float32)
        X[:, gp.FEATURES.index("visible")] = np.arange(n)
        return {"X": X, "level": np.asarray(levels, dtype=np.int16), "centroid": np.tile([500.0, 2000.0], (n, 1)),
                "f_from": 100, "f_to": 100 + n}

    def test_suggest_skips_snow(self):
        r = gp.suggest_lag_edits(self._feats([10] * 60 + [23] * 60), None, top=5, window=30)
        self.assertTrue(r)
        self.assertTrue(all(w["level"] != 10 for w in r))
        self.assertEqual(r[0]["course"], "DDD")
        self.assertGreaterEqual(r[0]["f_start"], 160)

    def test_suggest_non_overlapping(self):
        r = gp.suggest_lag_edits(self._feats([23] * 200), None, top=4, window=30)
        for a in r:
            for b in r:
                if a is not b:
                    self.assertTrue(a["f_end"] < b["f_start"] or a["f_start"] > b["f_end"])

    def test_steer_away(self):
        self.assertEqual(gp.steer_suggestion(800, 2000, 40, 0.0, 1)[0]["edit"], "C_LEFT")
        self.assertEqual(gp.steer_suggestion(-800, 2000, 40, 0.0, 1)[0]["edit"], "C_RIGHT")

    def test_cli_self_test(self):
        self.assertEqual(gp.main(["self-test"]), 0)


class TestViScorerBackend(unittest.TestCase):
    def test_default_lead(self):
        self.assertEqual(vs.DEFAULT_LEAD, {"mupen": 1, "ares": 0, "ares-gpu": 0})

    def test_current_backend_env(self):
        with mock.patch.dict(os.environ, {"VIS_BACKEND": "ares-gpu"}):
            self.assertEqual(vs.current_backend(), "ares-gpu")
        with mock.patch.dict(os.environ, {"VIS_BACKEND": "bogus"}):
            with self.assertRaises(ValueError):
                vs.current_backend()

    def test_ares_cmd(self):
        cmd = vs.ares_cmd("x.m64", "jp", "/t/tr.bin", lead=0, extra=10, stats="/t/s.bin", binary="/bin/vis_ares")
        self.assertEqual(cmd[0], "/bin/vis_ares")
        self.assertIn("--rdp", cmd); self.assertEqual(cmd[cmd.index("--rdp") + 1], "vulkan")
        self.assertEqual(cmd[cmd.index("--region") + 1], "NTSC")
        self.assertEqual(cmd[cmd.index("--a-gt") + 1], hex(vs.N64["jp"]["gGlobalTimer"]))
        self.assertEqual(cmd[cmd.index("--stats") + 1], "/t/s.bin")

    def test_vulkan_icd(self):
        with mock.patch.dict(os.environ, {"VK_ICD_FILENAMES": "/x.json"}):
            self.assertEqual(vs.vulkan_icd_env("ares-gpu"), {})
        env = dict(os.environ); env.pop("VK_ICD_FILENAMES", None)
        with mock.patch.dict(os.environ, env, clear=True), mock.patch("os.path.exists", lambda p: p in (vs.LVP_ICD,)):
            self.assertEqual(vs.vulkan_icd_env("ares-gpu"), {"VK_ICD_FILENAMES": vs.LVP_ICD})
        with mock.patch.dict(os.environ, env, clear=True), mock.patch("os.path.exists", lambda p: True):
            self.assertEqual(vs.vulkan_icd_env("ares-gpu"), {"VK_ICD_FILENAMES": vs.NVIDIA_ICD})
            self.assertEqual(vs.vulkan_icd_env("ares"), {"VK_ICD_FILENAMES": vs.LVP_ICD})

    def test_trace_dispatch(self):
        with mock.patch.object(vs, "mupen_trace", return_value={"m": 1}) as mt, \
             mock.patch.object(vs, "ares_trace", return_value={"a": 1}) as at:
            self.assertEqual(vs.trace_movie("x.m64", "us", backend="mupen"), {"m": 1})
            self.assertEqual(mt.call_args.kwargs["lead"], 1)
            self.assertEqual(vs.trace_movie("x.m64", "us", backend="ares-gpu"), {"a": 1})
            self.assertEqual(at.call_args.kwargs["lead"], 0)
            self.assertEqual(at.call_args.kwargs["backend"], "ares-gpu")

    def test_cli_backend_parsing(self):
        seen = {}

        def fake_score(m64, rom, lead=1, **kw):
            seen.update(lead=lead, backend=os.environ.get("VIS_BACKEND"))
            return {"total_frames": 0, "total_vis": 0, "total_lag_vis": 0, "gt_alignment_ok": True, "visits": []}
        with mock.patch.object(vs, "score_movie", fake_score), mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VIS_BACKEND", None)
            self.assertEqual(vs.main(["score", "--m64", "x.m64", "--rom", "us", "--backend", "ares"]), 0)
            self.assertEqual(seen, {"lead": 0, "backend": "ares"})
            self.assertEqual(vs.main(["score", "--m64", "x.m64", "--rom", "us", "--backend", "ares", "--lead", "1"]), 0)
            self.assertEqual(seen["lead"], 1)
            os.environ.pop("VIS_BACKEND", None)
            self.assertEqual(vs.main(["score", "--m64", "x.m64", "--rom", "us"]), 0)
            self.assertEqual(seen, {"lead": 1, "backend": None})

    def test_find_vis_ares_missing(self):
        with mock.patch.dict(os.environ, {"VIS_ARES": "/nonexistent/vis_ares"}):
            with self.assertRaises(FileNotFoundError):
                vs.find_vis_ares()


if __name__ == "__main__":
    unittest.main()
