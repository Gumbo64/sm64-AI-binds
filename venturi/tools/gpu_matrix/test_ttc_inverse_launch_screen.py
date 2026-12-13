"""Run under the backbone interpreter. No movies or GPU required."""
import unittest

import torch

if __package__:
    from . import ttc_inverse_launch_screen as screen
    from .ttc_random_gpu_screen import decision
else:
    import ttc_inverse_launch_screen as screen
    from ttc_random_gpu_screen import decision


class InverseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = screen.transitions("cpu")

    def test_full_cycle_against_scalar(self):
        seed = self.table[0]
        self.assertEqual(len(seed), 65114)
        for s, a, d, v, t in zip(*(x.tolist() for x in self.table)):
            self.assertEqual(decision("pendulum", s), [a, d])
            self.assertEqual(decision("cog", s), [v])
            self.assertEqual(decision("solid", s), [t])

    def test_launch_boundaries(self):
        for limit in (117, 120, 121):
            self.assertEqual(screen.factors(self.table, limit)["pairs"].tolist(), [[0, 0]])
        sets = screen.factors(self.table, 122)
        self.assertEqual(sets["pairs"].tolist(), [[0, 0], [0, 5], [5, 0]])
        for limit in (123, 124):
            pairs = screen.factors(self.table, limit)["pairs"].tolist()
            self.assertEqual(pairs, [[a, b] for a in (0, 5, 6, 7)
                                     for b in (0, 5, 6, 7) if 117 + a + b <= limit])
        with self.assertRaises(ValueError):
            screen.factors(self.table, 125)

    def test_s1_solid_redraws_at_105(self):
        # K=52526. Solids 1 and 5 each reset their timer on this frame.
        _, accel, delay, _, _ = self.table
        first, second = screen.pendulum_indices(
            self.table, torch.tensor([56386]), torch.tensor([55421]), torch.tensor([2]))
        self.assertEqual((accel[first].item(), delay[first].item()), (42, 6))
        self.assertEqual((accel[second].item(), delay[second].item()), (13, 0))

    def test_s5_il_call_order(self):
        _, accel, delay, _, _ = self.table
        first, second = screen.pendulum_indices(self.table, torch.tensor([39482]),
                                                 torch.tensor([20971]))
        self.assertEqual((first.item(), second.item()), (35450, 35621))
        self.assertEqual((accel[first].item(), delay[first].item()), (42, 0))
        self.assertEqual((accel[second].item(), delay[second].item()), (13, 5))

    def test_il_witnesses(self):
        sets = screen.factors(self.table, 122)
        for star, first, second, gate in (
            ("S5", 0x44dd, 0x939b, 0xe803),
            ("S2", 0x6ab9, 0xeeb7, 0x2ae0),
            ("S1", 0xd9f5, 0xb687, 0x193d),
            ("S4", 0x5271, 0xa0fd, 0x3ce2),
        ):
            self.assertIn(first, sets["first_0"])
            self.assertIn(second, sets["second_5"])
            self.assertIn(gate, sets[star])

    def test_yaw_quantization(self):
        yaw = torch.arange(0, 65536, 16)
        for star, count in (("S2", 1), ("S5", 276)):
            accepted = screen.yaw_pass(star, yaw)
            self.assertEqual(int(accepted.sum()), count)
            self.assertTrue(torch.equal(accepted, screen.yaw_pass(star, yaw - 65536)))
        self.assertEqual(screen.yaw_pass("S2", torch.tensor([21135, 21150, 21152])).tolist(),
                         [False, True, False])

    def test_final_redraw(self):
        targets = torch.arange(-1200, 1201, 200)
        for star, (yaw, speed, steps) in screen.COG_STATE.items():
            expected = []
            for target in targets.tolist():
                v, angle = speed, yaw
                for i in range(steps):
                    v += max(-50, min(50, target - v))
                    angle += v
                    if v == target:
                        break
                expected.append(i == steps - 1 and bool(screen.yaw_pass(star, torch.tensor(angle))))
            self.assertEqual(screen.cog_gate(star, targets).tolist(), expected)


if __name__ == "__main__":
    unittest.main()
