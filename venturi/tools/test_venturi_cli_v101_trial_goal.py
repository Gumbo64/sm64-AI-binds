import unittest

import venturi_cli


class V101TrialGoalRngTests(unittest.TestCase):
    def test_accepts_zone_rng_suffix(self):
        tg = venturi_cli._parse_trial_goal("zone:4.2&rng=0xba8d")
        self.assertEqual(tg["kind"], "zone")
        self.assertEqual((tg["level"], tg["area"]), (4, 2))
        self.assertEqual(tg["rng"], [0xBA8D])

    def test_accepts_stars_rng_suffix_multi(self):
        tg = venturi_cli._parse_trial_goal("stars:30@4.2&rng=0xba8d,0x3f3e")
        self.assertEqual(tg["kind"], "stars")
        self.assertEqual(tg["n"], 30)
        self.assertEqual(tg["zone"], (4, 2))
        self.assertEqual(tg["rng"], [0xBA8D, 0x3F3E])

    def test_accepts_zone_rng_without_0x_and_dedup(self):
        tg = venturi_cli._parse_trial_goal("zone:10.1&rng=ba8d,BA8D,0x3f3e")
        self.assertEqual(tg["kind"], "zone")
        self.assertEqual((tg["level"], tg["area"]), (10, 1))
        self.assertEqual(tg["rng"], [0xBA8D, 0x3F3E])

    def test_accepts_entry_goal_with_rng(self):
        tg = venturi_cli._parse_trial_goal("entry:4.2&rng=0xba8d")
        self.assertEqual(tg["kind"], "entry")
        self.assertEqual((tg["level"], tg["area"]), (4, 2))
        self.assertEqual(tg["rng"], [0xBA8D])

    def test_plain_goals_still_parse_with_empty_rng(self):
        for spec, kind in [
            ("zone:4.2", "zone"),
            ("entry:10.1", "entry"),
            ("stars:30@4.2+BBH:5", "stars"),
            ("grandstar", "grandstar"),
            ("ddd", "ddd"),
        ]:
            tg = venturi_cli._parse_trial_goal(spec)
            self.assertEqual(tg["kind"], kind)
            self.assertEqual(tg["rng"], [])

    def test_rejects_malformed_rng(self):
        bad = [
            "zone:4.2&rng=",
            "zone:4.2&rng=0x",
            "zone:4.2&rng=zzzz",
            "zone:4.2&rng=0x1,0x2,0x3,0x4,0x5",  # >4 seeds
            "zone:4.2&rng=0x12xz",
        ]
        for spec in bad:
            with self.assertRaises(venturi_cli.CliError, msg=spec):
                venturi_cli._parse_trial_goal(spec)

    def test_rng_filter_in_trial_goal_met(self):
        # Minimal fake emu with st.rng/stars/level/area/pos/action
        class St:
            rng = 0x1F67
            stars = 30
            level = 4
            area = 2
            pos = (0.0, 0.0, 0.0)
            action = 0
            coins = 0
            play_mode = 0
            act_select = False
            def in_save_menu(self): return False
            def in_blocking_dialog(self): return False
        class Emu:
            st = St()
            frame = 35176
            def course_masks(self): return {}

        tg = venturi_cli._parse_trial_goal("entry:4.2&rng=0xba8d")
        self.assertFalse(venturi_cli._trial_goal_met(Emu(), tg, busy=True, arrival=False))
        Emu.st.rng = 0xBA8D
        self.assertTrue(venturi_cli._trial_goal_met(Emu(), tg, busy=True, arrival=False))

    def test_entry_matches_busy_arrival_frame(self):
        class St:
            rng = 0x1F67
            stars = 30
            level = 4
            area = 2
            pos = (0.0, 0.0, 0.0)
            action = 0x00001535
            coins = 0
            play_mode = 4
            act_select = False
            def in_save_menu(self): return False
            def in_blocking_dialog(self): return False
        class Emu:
            st = St()
            frame = 35176
            def course_masks(self): return {}

        # entry:L.A matches even when busy (arrival semantics)
        tg = venturi_cli._parse_trial_goal("entry:4.2")
        self.assertTrue(venturi_cli._trial_goal_met(Emu(), tg, busy=True, arrival=False))
        # zone:L.A still requires controllable (busy blocks non-arrival)
        tz = venturi_cli._parse_trial_goal("zone:4.2")
        self.assertFalse(venturi_cli._trial_goal_met(Emu(), tz, busy=True, arrival=False))
        self.assertTrue(venturi_cli._trial_goal_met(Emu(), tz, busy=True, arrival=True))
        self.assertTrue(venturi_cli._trial_goal_met(Emu(), tz, busy=False, arrival=False))


if __name__ == "__main__":
    unittest.main()
