"""Synthetic boundary tests, runnable without ROMs, movies or the GPU sidecar."""
import unittest

if __package__:
    from . import snow_rng_model as snow
else:
    import snow_rng_model as snow


class SnowTests(unittest.TestCase):
    def test_cylinder(self):
        for sign in (-1, 1):
            self.assertTrue(snow.alive(sign*300, sign*201, 0, 0, 0, 0))
            self.assertFalse(snow.alive(sign*300, 0, 1, 0, 0, 0))
            self.assertFalse(snow.alive(0, sign*202, 0, 0, 0, 0))

    def test_count(self):
        self.assertEqual(snow.next_count(1, 55, 140, 63), 55)
        self.assertEqual(snow.next_count(1, 55, 140, 64), 60)
        self.assertEqual(snow.next_count(1, 140, 140, 64), 140)

    def test_gpu(self):
        try:
            import torch
        except ImportError:
            self.skipTest("requires GPU environment")
        if not torch.cuda.is_available():
            self.skipTest("requires CUDA")
        import numpy as np
        if __package__:
            from .snow_rng_kernel import Snow
        else:
            from snow_rng_kernel import Snow
        particles = [(300, 201, 0), (300, 0, 1), (0, -202, 0),
                     (-300, -201, 0), (0, 0, 0)] * 13
        initial = dict(mode=1, last=[0, 0, 0], particles=particles)
        # Cross warp boundaries, grow the active range and move both ways.
        frames = [[0, 0, 0, 0, 55], [7, -11, -6, 7, 60], [2, 250, 119, -301, 65]]
        _, cycle = snow.rng_cycle()
        seeds = [0, 1, 0xbce3, 65535] + [s for s in range(65536) if s not in cycle]
        gpu = Snow(initial, np.array([frames]*len(seeds)), seeds, trace=True)
        result = gpu.run().cpu().tolist()
        history = gpu.history.cpu().tolist()
        for row, seed in enumerate(seeds):
            last, points = initial["last"], particles
            for f, (pre, x, y, z, count) in enumerate(frames):
                cyl = (x, y, z)
                points, seed, calls = snow.snow_update(
                    1, points, count, last, cyl, snow.rng_advance(seed, pre))
                if not f:
                    self.assertEqual(calls, 2*55 + 22)
                self.assertEqual(result[row][f], seed)
                self.assertEqual(history[row][f], [list(p) for p in points])
                last = cyl


if __name__ == "__main__":
    unittest.main()
