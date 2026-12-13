"""Run with the backbone interpreter. All seeds, including off-cycle states."""
import unittest

import numpy as np
import torch

if __package__:
    from .sl_moneybag_gpu_screen import rng_step
    from .ttc_random_gpu_screen import Screen, decision, locate, RNG_NEXT
else:
    from sl_moneybag_gpu_screen import rng_step
    from ttc_random_gpu_screen import Screen, decision, locate, RNG_NEXT


class Decisions(unittest.TestCase):
    def test_calibration(self):
        for kind in ("cog", "solid", "pendulum"):
            after = 0
            for _ in range(15):
                after = int(RNG_NEXT[after])
            event = dict(frame=10, before=0, after=after, slots={"8": [], "9": []},
                         calibration={})
            for i in range(12):
                seed = (i * 40503 + 1049) & 65535
                event["calibration"][str(seed)] = {"8": decision(kind, RNG_NEXT[seed]), "9": [-1]}
            self.assertEqual(locate(kind, event), (1, "8"))
            event["calibration"]["1049"]["8"] = [-1]
            with self.assertRaises(ValueError):
                locate(kind, event)

    def test_all_seeds(self):
        screen = Screen("cuda" if torch.cuda.is_available() else "cpu")
        torch.testing.assert_close(screen.jump[0], rng_step(screen.seeds))
        offsets = dict(pendulum=1023, cog=0, solid=511)
        draws = {}
        seeds = np.arange(65536)
        for i in range(1024):
            if i in offsets.values():
                draws[i] = seeds
            seeds = RNG_NEXT[seeds]
        expected = []
        for s in range(65536):
            p, d = decision("pendulum", draws[1023][s])
            c, = decision("cog", s)
            r, = decision("solid", draws[511][s])
            expected.append([s, p, d, c, r])
        expected.sort(key=lambda v: (-v[1], v[2], abs(v[3]+400), abs(v[4]-85), v[0]))
        np.testing.assert_array_equal(screen.run(offsets, -400, 85).numpy(), expected)
        with self.assertRaises(ValueError):
            screen.advance(-1)


if __name__ == "__main__":
    unittest.main()
