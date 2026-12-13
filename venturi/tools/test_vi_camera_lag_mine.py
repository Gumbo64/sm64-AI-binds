import unittest
from unittest.mock import Mock, patch

import vi_camera_lag_mine as mine


class CameraSweepTest(unittest.TestCase):
    def setUp(self):
        self.cache = dict(
            total_frames=400,
            lag=dict(enc="gap", default=2, f=[90, 100, 100, 100], d=[3, 3, 3, 3]),
            visits=[dict(visit=str(i), course=c, start_frame=100*i, end_frame=100*i+100,
                         dur_vis=201, dur_frames=100)
                    for i, c in enumerate(("SL", "CCM", "SSL", "DDD"))],
        )

    def test_gap_indices_and_snow(self):
        rows = list(mine.spikes(self.cache))
        self.assertEqual([polls for _, polls in rows], [{290: 3}, {390: 3}])
        self.assertEqual(mine.plan(rows, [290]), {"2": [280, 270, 250, 230, 210]})
        for f in (90, 190, 289):
            with self.assertRaises(ValueError):
                mine.plan(rows, [f])

    def test_trace_and_totals(self):
        frames = [dict(f=i, vi_delta=3 if i % 100 == 90 else 2) for i in range(400)]
        self.assertEqual(len(list(mine.spikes(self.cache, frames))), 2)
        frames[390]["vi_delta"] = 2
        with self.assertRaises(ValueError):
            list(mine.spikes(self.cache, frames))
        self.cache["visits"][2]["dur_vis"] += 1
        with self.assertRaises(ValueError):
            list(mine.spikes(self.cache))

    def test_camera_mode_and_snow_block_before_step(self):
        pads = [mine.GamePad(0, 1, 2)] * 2
        for level, cf in ((5, 4), (10, 4), (23, 0)):
            g = Mock()
            trace = {1: dict(level=level, cf=cf)}
            self.assertIsNone(mine.convert(g, None, None, trace, pads, 1, 2, "R"))
            g.step_game.assert_not_called()

    def test_prefix_alignment_and_spill(self):
        visits = [dict(visit=str(i), start_frame=i*2, end_frame=i*2+2, dur_vis=5)
                  for i in range(3)]
        stamps = [0, 128, 130, 133, 135, 137, 140, 142]
        with patch.object(mine.composite.skip, "_write_m64") as write, \
                patch.object(mine.composite.lag.vi_scorer, "mupen_trace",
                             return_value={"vi": stamps}) as trace:
            args = ("tmp", bytes(1024), [0]*6, visits, {"1"})
            self.assertEqual(mine.screen_prefix(*args), {"1": -1})
            self.assertEqual(len(write.call_args.args[2]), 4)
            trace.assert_called_once_with("tmp", "us", lead=1, extra=240, randomize_interrupt=False)
            stamps[3] += 1
            with self.assertRaises(ValueError):
                mine.screen_prefix(*args)

    def test_inverse_and_divergence(self):
        ref = dict(level=23, area=1, cf=4, rng=5, gt=10, cyaw=20, pos=(1, 2, 3),
                   vel=(0, 0, 0), fvel=0, fyaw=0, act=1, coins=1, stars=1)
        trace = {i: ref for i in range(1, 4)}
        pads = [mine.GamePad(0, 1, 2)] * 3
        for key in (None, "cf", "gt", "rng", "stars", "fyaw"):
            end = dict(ref)
            if key:
                end[key] += 1
            with patch.object(mine.camera, "read_state", side_effect=[dict(ref, cyaw=30), end]), \
                    patch.object(mine.camera, "remap_frame_pad", return_value=mine.GamePad(0, 2, 1)):
                var = mine.convert(Mock(), None, None, trace, pads, 1, 3, "C_LEFT")
            if key:
                self.assertIsNone(var)
            else:
                self.assertEqual(var["edits"], {1: (2, 1, 2), 2: (0, 2, 1)})


if __name__ == "__main__":
    unittest.main()
