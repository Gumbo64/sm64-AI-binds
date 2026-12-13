"""Controller boundaries and regression checks for the V023 comparisons."""
import unittest

from jp_bbh_s1 import JP, USA, cuts


class TestBbhCuts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jp = list(range(40000))
        cls.us = list(range(50000, 90000))
        cls.v99 = list(range(100000, 131302))
        cls.v100 = list(range(200000, 234617))
        cls.movies = dict(cuts(cls.jp, cls.us, cls.v99, cls.v100))

    def test_ledger(self):
        def phases(bounds):
            return tuple(y-x for x, y in zip(bounds, bounds[1:]))
        self.assertEqual(phases(JP), (590, 1201, 116))
        self.assertEqual(phases(USA), (589, 1137, 116))

    def test_raw(self):
        raw = self.movies['raw']
        self.assertEqual(raw[29987:31124], self.us[29904:31041])
        self.assertEqual(raw[31124:], self.jp[31188:])
        self.assertEqual(len(self.jp)-len(raw), 64)

    def test_dialogue_edits(self):
        short = self.movies['short']
        self.assertEqual(short[30451], self.us[30377])
        self.assertEqual(short[30726], self.us[30661])
        self.assertEqual(short[31204:], self.jp[31304:])
        self.assertEqual(self.movies['pair_b'][30782:30829], self.jp[30782:30829])

    def test_courtyard(self):
        prefix = self.movies['prefix']
        self.assertEqual(len(prefix), 31303)
        self.assertEqual(prefix[:30962], self.jp[:30962])
        self.assertEqual(prefix[30962:], self.v99[30961:])
        self.assertEqual(self.movies['late'], prefix + self.jp[31304:])

    def test_matched_rng_control(self):
        early = self.movies['early']
        self.assertEqual(early[30944:34618], self.v100[30943:])
        self.assertEqual(early[34618:], self.jp[34619:])
        self.assertEqual(len(early), len(self.jp)-1)


if __name__ == '__main__':
    unittest.main()
