"""Run from venturi with the backbone interpreter."""

import unittest

import torch

if __package__:
    from . import bitfs_inverse_squish as sq
    from . import bitfs_inverse_upperdeck as up
else:
    import bitfs_inverse_squish as sq
    import bitfs_inverse_upperdeck as up


class Contact(unittest.TestCase):
    def test_strip(self):
        self.assertFalse(sq.overlap(-461, -306, 50))
        self.assertTrue(sq.overlap(-356, -306, 50))

    def test_priorities_and_truncation(self):
        def floor(owner, y):
            return [owner, 0, 0, 0, y, 0, 0, y, 10, 10, y, 0, 0.0, 1.0, 0.0, -float(y)]

        rows = [floor("static", -100), floor("track", -90), floor("pyramid", -80)]
        x = torch.tensor([0.0, 1.0, 2.0, 12.0])
        h, owner, _, _ = sq.probe(
            rows, x, torch.tensor([-168.9, -169.0, -178.0, -100.0]), x
        )
        self.assertEqual(h.tolist(), [-90.0, -100.0, -100.0, -11000.0])
        self.assertEqual(owner.tolist(), [2, 0, 0, 0])

    @unittest.skipUnless(sq.LEVEL.exists(), "Requires JP collision macros")
    def test_jp_lip(self):
        for device in ["cpu", "cuda"] if torch.cuda.is_available() else ["cpu"]:
            raw = torch.tensor([[-0.5, 0.7, 0.42]], device=device)
            step = torch.tensor([[0.01, 0.01, -0.01]], device=device)
            x, z = torch.tensor([-1838, -306], device=device)
            gap, ok = sq.track_gap(raw + step, x, z, -3052)
            self.assertTrue(ok.item())
            self.assertEqual(gap.item(), 77.339111328125)
            gap, ok = sq.track_gap(raw + step + step, x + 8, z, -3046, -3052)
            self.assertTrue(ok.item() and gap.item() > 160)

    @unittest.skipUnless(sq.LEVEL.exists(), "Requires JP collision macros")
    def test_observed_mesh(self):
        tri = sq.transformed(torch.tensor([[0.4461796582, 0.8239744902, 0.1806551963]]))
        self.assertEqual(
            tri[0, 0].tolist(),
            [[-1503, -3055, -957], [-2042, -2763, -957], [-2098, -2865, -355]],
        )


class Deck(unittest.TestCase):
    def test_shaft_and_elevator(self):
        self.assertFalse(up.target_mask(3890, 266))
        self.assertTrue(up.target_mask(3738, 266))
        self.assertTrue(up.target_mask(4045, 461))
        self.assertTrue(up.target_mask(2663, 103, True))
        self.assertFalse(up.target_mask(2662, 103, True))

    def test_landing_boundaries(self):
        y = torch.tensor([-1358.0, -1357.9, -1279.0, -1278.9])
        self.assertEqual(
            up.landing(y, -1279, -1118).tolist(), [False, True, True, False]
        )
        self.assertFalse(up.landing(y, -1279, -1119).any())

    def test_quarter_height(self):
        starts = torch.tensor([-3071.0, -1486.0, -1485.5, -1279.0])
        first, _, peak = up.inverse_y(starts, -1279, 30, 4, 75, 20)
        self.assertEqual((first > 0).tolist(), [False, False, True, True])
        torch.testing.assert_close(peak, starts + 128)
        first, _, peak = up.inverse_y(starts[:1], -1279, 84, 3.2, 65, 56)
        self.assertEqual(first.item(), 0)
        self.assertEqual(peak.item(), -1926.20068359375)

    def test_horizontal_truncation(self):
        speed = torch.tensor([[444.0], [445.0]])
        result = up.quarter_preimage(
            3890.0, torch.tensor(-1324.0), 266.0, torch.tensor([0.0, -1.0]), 1.0, speed
        )
        self.assertEqual(result.tolist(), [False, True])

    @unittest.skipUnless(sq.LEVEL.exists(), "Requires JP trig tables")
    def test_pole(self):
        radii, y = up.pole_release(up.table("cpu"))
        self.assertLess(radii.max().item(), 62.0)
        self.assertLess(y, -1279 - 78)

    def test_bully_exchange(self):
        outputs = torch.tensor([[219.0, 7.0], [53.0, -3.0]])
        torch.testing.assert_close(
            up.inverse_bully(outputs, torch.tensor([5.0, 0.0])),
            torch.tensor([[73.0, 7.0], [53.0, -3.0]]),
        )
        with self.assertRaises(ValueError):
            up.inverse_bully(outputs, torch.zeros(2))

    def test_pin_clipping(self):
        faces = [
            ("floor", [(0, 0, 0), (0, 0, 200), (200, 0, 0)]),
            ("wall", [(0, 0, 0), (0, 200, 0), (0, 0, 200)]),
        ]
        count, intervals, _ = up.pin_intervals(faces, "cpu")
        self.assertEqual(count, 1)
        self.assertEqual(
            intervals.tolist(),
            [[0, 1, 50, 50, 0, 0, 50, 0, 140], [0, 1, 24, 24, 0, 0, 24, 0, 170]],
        )


if __name__ == "__main__":
    unittest.main()
