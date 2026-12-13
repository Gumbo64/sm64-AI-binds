"""CPU shell physics regressions, without ROM, movies or CUDA."""

import math
import sys
import unittest
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sl_shell_inverse_planner as sl
from sl_meadow_events import events


class ShellTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Generate mathematical tables for these fixtures only.
        cls.model = sl.Shell(
            {
                "sine": [math.sin(i * math.tau / 4096) for i in range(5120)],
                "atan": [
                    round(math.atan(i / 1024) * 65536 / math.tau) for i in range(1025)
                ],
                "floors": [
                    (
                        [-1217, 1119, -3205, -1599, 1244, -5055, -4965, 1024, -2303],
                        [
                            -0.008634726516902447,
                            0.9975663423538208,
                            0.06918608397245407,
                            -905.0437622070312,
                        ],
                    )
                ],
            },
            "cpu",
        )

    def step(self, state, target, power=1.0, pressed=False, held=False):
        values = tuple(torch.tensor([v]) for v in state)
        result, _, _ = self.model.step(
            values, *(torch.tensor([v]) for v in (target, power, pressed, held))
        )
        return tuple(t.item() for t in result)

    def test_red6_order_matches_live_replay(self):
        frames = torch.tensor([101813, 101814, 101810, 101836, 101813, 101809])
        coins = torch.tensor([77, 92, 94, 93, 93, 76])
        order = sl.exit_order(frames, coins).tolist()
        self.assertEqual(order, [4, 3, 2, 0, 5, 1])
        keys = [sl.exit_key(f, c) for f, c in zip(frames.tolist(), coins.tolist())]
        self.assertEqual(order, sorted(range(len(keys)), key=keys.__getitem__))

    def test_extended_deadline(self):
        frames = torch.tensor([101826, 101825, 101813, 101834])
        coins = torch.tensor([92, 86, 77, 93])
        self.assertEqual(sl.exit_order(frames, coins, 101825).tolist(), [3, 1, 2, 0])

    def test_later_burst_in_reused_slot(self):
        def row(x):
            coin = {"pos": [x, 0, 0], "timer": 1}
            return {"coins": {} if x is None else {"7": coin}}

        guide = dict(enumerate(map(row, [1, None, 3, 4])))
        coast = dict(enumerate(map(row, [1, 2, None, 9])))
        first, second = sl.meadow_tracks(guide, coast, 0, 4)
        self.assertEqual(first, {0: [1, 0, 0], 1: [2, 0, 0]})
        self.assertEqual(second, {2: [3, 0, 0], 3: [4, 0, 0]})

    def test_meadow_accounting(self):
        base = dict(cf=5, count=10, pos=[0, 0, 0], approach={}, bags={}, coins={})
        rows = [
            dict(base, f=1, bags={"3": {"pos": [0, 10, 0]}}),
            dict(base, f=2, coins={
                "1": {"parent": 3, "pos": [500, 0, 0]},
                "2": {"parent": 3, "pos": [100, 0, 0]},
            }),
            dict(base, f=3, count=11),
        ]
        records = list(events(rows))
        self.assertEqual([r[0] for r in records], ["burst", "spawn", "spawn", "loss", "pickup"])
        self.assertEqual(records[-1][1:5], (3, "2", 3, 2))
        rows[-1]["count"] = 12
        with self.assertRaises(ValueError):
            list(events(rows))
        rows[-1].update(cf=0, count=11)
        with self.assertRaises(ValueError):
            list(events(rows))

    def test_red6_identity(self):
        row = {"approach": {
            "5": {"behavior": sl.YELLOW, "pos": [-529, 1050, -5329]},
            "6": {"behavior": sl.RED, "pos": [416, 1050, -4522]},
            "7": {"behavior": sl.RED, "pos": [-529, 1050, -5329]},
        }}
        self.assertEqual(sl.red6_slot(row), 7)
        del row["approach"]["7"]
        with self.assertRaises(ValueError):
            sl.red6_slot(row)

    def test_exit_timing(self):
        self.assertEqual(sl.exit_heading(101944), (-12700, False))
        jumps = [f for f in range(101804, 101951) if sl.exit_heading(f)[1]]
        self.assertEqual(jumps, [101830, *range(101860, 101866)])
        with self.assertRaises(ValueError):
            sl.exit_heading(101803)
        with self.assertRaises(ValueError):
            sl.coverage({}, {}, 100, 110, "cpu", turns=True, aim=110)

    def test_deadzone_and_wrap(self):
        angle, power = self.model.stick(
            torch.tensor([7, 8, 127]),
            torch.tensor([-7, 0, 0]),
            24000,
            torch.tensor([1, 2, 3]),
        )
        self.assertEqual(angle.tolist(), [1, -25152, -25152])
        self.assertEqual(power.tolist(), [0.0, 4 / 4096, 1.0])
        self.assertEqual(sl.signed(32768), -32768)

    def test_first_ground_step_after_landing(self):
        result = self.step(
            (
                -2322.968994140625,
                1169.7740478515625,
                -4075.484130859375,
                2.12369966506958,
                3900,
                -57.19672393798828,
                False,
            ),
            -23919,
        )
        self.assertEqual(
            result,
            (
                -2322.411376953125,
                1169.5660400390625,
                -4072.354248046875,
                3.187084197998047,
                1852,
                0.0,
                False,
            ),
        )

    def test_takeoff_locks_yaw_and_brakes(self):
        result = self.step(
            (
                -2431.797119140625,
                1166.264404296875,
                -4038.804443359375,
                15.452461242675781,
                -14591,
                0.0,
                False,
            ),
            10639,
            pressed=True,
            held=True,
        )
        self.assertEqual(
            result,
            (
                -2444.437744140625,
                1212.127685546875,
                -4029.888427734375,
                13.978755950927734,
                -14591,
                41.86311340332031,
                True,
            ),
        )

    def test_release_quarters_vertical_velocity(self):
        state = (
            -2489.487548828125,
            1355.580810546875,
            -4015.067138671875,
            11.42055606842041,
            -14591,
            25.863113403320312,
            True,
        )
        self.assertEqual(
            self.step(state, -26298, 15.757811546325684 / 32)[5], state[5] / 4
        )
        self.assertEqual(self.step(state, -26298, held=True)[5], state[5] - 4)

    def test_touchdown_and_no_second_jump(self):
        result = self.step(
            (
                -2603.850830078125,
                1195.033935546875,
                -3906.689208984375,
                10.567119598388672,
                -14591,
                -41.53422164916992,
                True,
            ),
            3156,
            pressed=True,
            held=True,
        )
        self.assertEqual(
            result,
            (
                -2612.030517578125,
                1154.7799072265625,
                -3895.206787109375,
                10.022089958190918,
                -14591,
                -45.53422164916992,
                False,
            ),
        )


class PlannerTests(unittest.TestCase):
    def test_intercept_jump_schedule(self):
        held = [f for f in range(101808, 101951) if sl.intercept_heading(f)[1]]
        self.assertEqual(held, [101811, 101855, *range(101882, 101887)])
        self.assertEqual(sl.intercept_heading(101917), (22900, False))
        self.assertEqual(sl.intercept_heading(101918), (0, False))
        self.assertEqual(sl.intercept_heading(101929), (-16384, False))
        with self.assertRaises(ValueError):
            sl.intercept_heading(101807)

    def test_budget_requires_three_fresh_eastern_drops(self):
        enemy = dict(behavior=sl.SPINDRIFT, pos=[3802, 1054, -5196])
        drop = dict(behavior=sl.YELLOW, pos=[3806, 1100, -5196], timer=1)
        rows = [
            dict(f=101786, count=88, pos=[-2445, 1104, -3142], approach={}),
            dict(f=101906, pos=[3725, 1059, -5109], approach={9: enemy}),
            dict(f=101907, approach={9: drop, 10: drop, 11: dict(drop, timer=2)}),
        ]
        with self.assertRaises(ValueError):
            sl.intercept_budget(rows)
        rows[-1]["approach"][11] = drop
        budget = sl.intercept_budget(rows)
        self.assertEqual(budget["burst"], 101907)
        self.assertEqual(budget["earliest"], 101893)
        self.assertAlmostEqual(budget["reach"], 397.232, places=3)
        self.assertLess(budget["margin"], 0)
        self.assertGreater(sl.intercept_budget(rows, red_frame=101939)["margin"], 0)

    def test_four_tick_scatter_margin(self):
        self.assertEqual(sl.scatter_margin(3802, 101907, 101928), -164)
        self.assertEqual(sl.scatter_margin(3802, 101907, 101934), -104)
        self.assertGreater(sl.scatter_margin(3795, 101878, 101939), 0)
        with self.assertRaises(ValueError):
            sl.scatter_margin(3802, 101907, 101900)

    def test_nearest_yellow_excludes_red_and_enemy(self):
        approach = {
            1: dict(behavior=sl.SPINDRIFT, pos=[0, 0, 0]),
            2: dict(behavior=sl.RED, pos=[1, 0, 0]),
            3: dict(behavior=sl.YELLOW, pos=[3, 200, 4]),
        }
        self.assertEqual(sl.nearest_yellow_xz([0, 0, 0], approach, {}), 5)
        coins = {4: dict(pos=[0, 300, 2])}
        self.assertEqual(sl.nearest_yellow_xz([0, 0, 0], approach, coins), 2)
        self.assertIsNone(sl.nearest_yellow_xz([0, 0, 0], {}, {}))

    def test_reverse_heading_turn_and_clamp(self):
        self.assertEqual(sl.reverse_heading(101919), 26900)
        self.assertEqual(sl.reverse_heading(101920), 24852)
        self.assertEqual(sl.reverse_heading(101940), -16108)
        self.assertEqual(sl.reverse_heading(101941), -16384)

    def test_relative_turns_use_live_yaw_at_arc_boundary(self):
        plan = dict(start=100, rates=[2048, -512], cuts=[3])
        self.assertEqual(sl.steering_goal(plan, 102, 32000, 0), 34048)
        self.assertEqual(sl.steering_goal(plan, 103, -31000, 0), -31512)

    def test_tangent_uses_reference_yaw_and_original_cuts(self):
        plan = dict(start=101741, offsets=[-128, -128, 384, -128, 0, -512])
        self.assertEqual(sl.steering_goal(plan, 101751, 10, 800), 672)
        self.assertEqual(sl.steering_goal(plan, 101752, 10, 800), 1184)
        self.assertEqual(sl.steering_goal(plan, 101770, 10, 800), 288)

    def test_bad_grid_is_rejected_before_allocation(self):
        for options in (dict(tangent=0), dict(turns=True, tangent=128)):
            with self.assertRaises(ValueError):
                sl.coverage({}, {}, 0, 50, "cpu", **options)

    def test_direct_guide_alignment_repeats_one_observation(self):
        guide = {101843: dict(intended=-123, pad=[1, 2, 3])}
        for frame in (101870, 101871):
            self.assertEqual(sl.direct_heading(frame, guide), (-123, 1))

    def test_braking_and_last_red_jump(self):
        for frame, yaw, button in [
            (101890, 17400, 0x8000),
            (101891, 17400, 0),
            (101911, 50168, 0x8000),
            (101924, 50168, 0),
            (101925, 17400, 0),
            (101928, 17400, 0x8000),
        ]:
            self.assertEqual(sl.direct_heading(frame, {}), (yaw, button))


if __name__ == "__main__":
    unittest.main()
