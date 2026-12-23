"""Strict camera parity, independent of the emulator and local ROMs."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixed_cam_audit as audit


class CameraParity(unittest.TestCase):
    def setUp(self):
        visits = [dict(visit=f"V{i:03d}", levels=["DDD"], stars=[i + 1], cf4_in=4,
                       cf4_entry=4, cf4_out=4, switches=[], fixed_offsets=[]) for i in range(100)]
        # A Fixed-Cam window entirely between pickups.
        visits[29].update(fixed_offsets=[[20, 39]], cf4_entry=0, switches=[
            dict(frame=1020, offset=20, level=18, area=1, stars=33, cf4=0),
            dict(frame=1040, offset=40, level=23, area=1, stars=33, cf4=4),
        ])
        stars = [dict(number=i + 1, visit=f"V{min(i, 99):03d}", course="DDD", bit=1,
                      level=23, area=1, cf4=4) for i in range(120)]
        self.ref = dict(sha256=audit.REFERENCE_SHA256, visits=visits, stars=stars, boot_zero=[0, 169],
                        fixed_windows=[[1020, 1039]], fixed_input_sha256=["ref"], grand_star_cf4=4)
        self.movie = copy.deepcopy(self.ref)

    def compare(self):
        return audit.compare(self.ref, self.movie)

    def test_earlier_arrival_preserves_visit_parity(self):
        self.movie["fixed_windows"] = [[1010, 1029]]
        for s in self.movie["visits"][29]["switches"]:
            s["frame"] -= 10
        result = self.compare()
        self.assertTrue(result["pass"])
        self.assertFalse(result["identical_absolute_windows"])
        strict = audit.compare(self.ref, self.movie, exact_windows=True)
        self.assertFalse(strict["pass"])
        self.assertFalse(strict["checks"]["absolute_windows"])
        self.assertEqual(result["matched_fixed_frames"], 20)
        self.assertEqual(result["matched_fixed_visits"], 1)

    def test_absolute_check_compares_the_grand_star_mode(self):
        self.assertTrue(audit.compare(self.ref, self.movie, exact_windows=True)["pass"])
        self.movie["grand_star_cf4"] = 0
        self.assertFalse(audit.compare(self.ref, self.movie, exact_windows=True)["pass"])

    def test_one_frame_gap_between_matching_pickups(self):
        self.movie["visits"][29]["fixed_offsets"] = [[20, 25], [27, 39]]
        result = self.compare()
        self.assertFalse(result["pass"])
        self.assertEqual(result["matched_fixed_frames"], 19)
        self.assertEqual(result["mismatched_visits"], ["V029"])
        self.assertFalse(result["mismatched_stars"])

    def test_missing_visit_extra_window_or_different_star_fails(self):
        for change in (lambda m: m["visits"].pop(), lambda m: m["stars"].pop(),
                       lambda m: m["visits"][28].update(fixed_offsets=[[1, 2]]),
                       lambda m: m["stars"][10].update(bit=5), lambda m: m["stars"][10].update(cf4=0)):
            with self.subTest(change=change):
                self.movie = copy.deepcopy(self.ref)
                change(self.movie)
                self.assertFalse(self.compare()["pass"])


if __name__ == "__main__":
    unittest.main()
