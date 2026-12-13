import unittest
from pathlib import Path

from jp_slack_inventory import locate
from jp_slack_ledger import CCM_ESTIMATE, FLOORS, Visit, align, groups, split
from jp_slack_trials import cuts


def visit(index, hub, star):
    return Visit(index, (("SL", star),), (hub, 44, 200, 113), 0, hub+44, hub+244, 1)


class LedgerTests(unittest.TestCase):
    def test_reordered_opening(self):
        jp = [visit(74, 351, 1), visit(78, 252, 7)]
        us = [visit(74, 342, 7), visit(78, 252, 1)]
        pairs = align(jp, us)
        self.assertEqual([u.index for _, u in pairs], [78, 74])
        self.assertEqual([g[0] for g in groups(pairs)], [9, 0])

    def test_reject_duplicate_or_missing(self):
        j = visit(1, 252, 1)
        with self.assertRaises(ValueError):
            align([j, j], [j, j])
        with self.assertRaises(ValueError):
            align([j], [visit(1, 252, 3)])

    def test_pool_floor_once(self):
        pairs = [(visit(i, 270, i), visit(i, 250, i)) for i in range(2, 7)]
        self.assertEqual(list(groups(pairs)), [(54, 2, 3135, 3035, 46, [100, 0, 0, 0])])
        self.assertEqual(sum(FLOORS.values()) + CCM_ESTIMATE, 221)

    def test_trailing_input_and_multistar(self):
        events = [dict(course="TTC", mask="0x40", star_frame=60),
                  dict(course="TTC", mask="0x20", star_frame=75)]
        trace = dict(visits=events, selectors=[dict(load_frame=10, len=44)])
        visits = [dict(idx=0, start_f=0, course_entry_f=10, end_f=128778,
                       stars_in=0, stars_out=2)]
        v, = split("us", trace, visits)
        self.assertEqual(v.stars, (("TTC", 7), ("TTC", 6)))
        self.assertEqual(v.phases, (10, 44, 21, 128702))

    def test_anchor_reject_ambiguous_and_unaligned(self):
        self.assertIsNone(locate(b'abcdabcd', b'abcd', 0))
        self.assertIsNone(locate(b'xabc', b'abc', 0))
        self.assertEqual(locate(b'abcdxyz', b'xyz', 2), -1)

    def test_published_ledger(self):
        report = Path(__file__).resolve().parents[1] / "docs/ASTRA_JP_SLACK_LEDGER_AND_WR.md"
        rows = [line.strip("|").split(" | ") for line in report.read_text().splitlines()
                if line.startswith("| V") and line[6:10] == " | V"]
        self.assertEqual(len(rows), 100)
        ids = [f"V{i:03}" for i in range(100)]
        self.assertEqual([row[0].strip() for row in rows], ids)
        self.assertEqual(sorted(row[1] for row in rows), ids)
        for row in rows:
            for duration, components in zip(row[3:5], row[7:9]):
                self.assertEqual(int(duration), sum(map(int, components.split("/"))))
            self.assertEqual(int(row[3])-int(row[4]), int(row[5]))
        self.assertEqual([sum(int(r[i]) for r in rows) for i in (3, 4)], [129176, 128777])
        self.assertEqual(sum(int(r[5])-int(r[6]) for r in rows[79:]), 6)

    def test_pad_lengths(self):
        trials = cuts(Path('.'), bytes(4*129176), b'')
        trims = [next(trials) for _ in range(8)]
        self.assertEqual(sum(b-a for _, a, b, _ in trims), 36)
        self.assertTrue(all(not part for _, _, _, part in trims))


if __name__ == "__main__":
    unittest.main()
