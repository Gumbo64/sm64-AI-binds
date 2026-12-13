"""Run with the WASM venv. No ROM, CUDA or sidecar needed."""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import auto_gate_cracker as gate


def edit(start, n):
    return dict(start_frame=start, replace_len=n, new_pads=[[0, 1, 2]] * n)


class GateTests(unittest.TestCase):
    def test_splice(self):
        ref = list(range(10))
        pads = gate.splice([77, 88], ref, 4, 6, 1)
        self.assertEqual(pads[:4], [77, 88, 4, 5])
        self.assertEqual(gate.jc.pads_to_tuples(pads[4:5]), [(0, 0, 0)])
        self.assertEqual(pads[5:], [6, 7, 8, 9])
        self.assertEqual(len(ref) - len(pads), 1)
        with self.assertRaises(ValueError):
            gate.splice([1], ref, 4, 3, 0)

    def test_only_in_place_nonoverlapping(self):
        self.assertTrue(gate.valid_edits([edit(7, 1), edit(5, 2)], 5, 8))
        for opts in ([edit(5, 2), edit(6, 1)], [edit(4, 1)], [edit(7, 2)],
                     [dict(edit(5, 2), replace_len=1)], [edit(i, 1) for i in range(5, 8)]):
            self.assertFalse(gate.valid_edits(opts, 5, 8))

    def test_slot_reuse(self):
        bag = ("0x7fac30", 2, (3, 4, 0))
        coin = ("0x7fa2f0", 0, (0, 0, 1))
        report = gate.evidence({1: bag, 2: bag}, {1: coin}, (0, 0, 0))
        self.assertEqual(report["bags"], [[1, 2], []])
        self.assertEqual(report["moving_coins"], [[], [1]])
        self.assertEqual(report["nearest"][0], (1, 1, bag, coin))

    def test_first_after_input_and_transient_cf(self):
        state = dict(level=10, area=1, pos=(0, 0, 0), vel=(0, 0, 0), stars=89,
                     mask="", action=1, coins=10, rng=1, cf=4)
        trace = [state] * 4
        actual = [dict(state, cf=5, rng=2), dict(state, cf=7, coins=9),
                  dict(state, cf=1), state]
        s = SimpleNamespace(game=Mock())
        with patch.object(gate, "state", side_effect=actual):
            row = gate.compare(s, trace, list(range(10)), 7)
        self.assertEqual(row["first"], dict(cf=7, rng=7, coins=8, cf_flip=9))
        self.assertEqual(gate.failure(row), 8)
        self.assertFalse(row["passed"])
        self.assertEqual([x.args[0] for x in s.game.step_game.call_args_list], [7, 8, 9])

    def test_rng_and_small_position_drift_are_diagnostic(self):
        self.assertIsNone(gate.failure({"first": {"rng": 7, "pos": 8, "gt": 7}}))
        self.assertEqual(gate.failure({"first": {"drift": 12, "action": 11}}), 11)

    def test_verify_uses_grand_star(self):
        payload = {"checks": {"expect_grand_star": {"first_hit": {"frame": 128777}},
                              "expect_stars": {"first_hit": {"frame": 127489}}}}
        proc = SimpleNamespace(returncode=0, stdout=json.dumps(payload))
        with patch.object(gate.subprocess, "run", return_value=proc) as call:
            self.assertEqual(gate.verify(Mock()), 128777)
            self.assertIn("--expect-grand-star", call.call_args.args[0])
            proc.returncode = 1
            with self.assertRaises(RuntimeError):
                gate.verify(Mock())


if __name__ == "__main__":
    unittest.main()
