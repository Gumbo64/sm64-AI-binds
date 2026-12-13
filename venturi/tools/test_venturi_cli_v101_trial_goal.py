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
            self.assertEqual(tg["gt64"], 0)

    def test_rejects_malformed_rng(self):
        bad = [
            "zone:4.2&rng=",
            "zone:4.2&rng=0x",
            "zone:4.2&rng=zzzz",
            "zone:4.2&rng=" + ",".join(hex(i) for i in range(1, 18)),  # >16 seeds (v103 cap)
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


class _GtSt:
    rng = 0x3F3E
    gt = 64 * 500 + 40
    stars = 92
    level = 10
    area = 2
    pos = (0.0, 0.0, 0.0)
    action = 0x00001535
    coins = 0
    play_mode = 4
    act_select = False
    def in_save_menu(self): return False
    def in_blocking_dialog(self): return False


class _GtEmu:
    def __init__(self):
        self.st = _GtSt()
        self.frame = 1
    def course_masks(self): return {}


class V103TrialGoalGt64Tests(unittest.TestCase):
    def test_rng_cap_16_accepted_17_rejected(self):
        self.assertEqual(venturi_cli.RNG_REQS_CAP, 16)
        sixteen = ",".join(hex(i) for i in range(1, 17))
        tg = venturi_cli._parse_trial_goal(f"entry:26.1&rng={sixteen}")
        self.assertEqual(tg["rng"], list(range(1, 17)))
        # duplicates collapse before the cap check
        tg = venturi_cli._parse_trial_goal(f"entry:26.1&rng={sixteen},0x1")
        self.assertEqual(len(tg["rng"]), 16)
        seventeen = ",".join(hex(i) for i in range(1, 18))
        with self.assertRaises(venturi_cli.CliError):
            venturi_cli._parse_trial_goal(f"entry:26.1&rng={seventeen}")

    def test_gt64_parses_in_either_order(self):
        a = venturi_cli._parse_trial_goal("entry:10.2&rng=0x3f3e&gt64=41")
        b = venturi_cli._parse_trial_goal("entry:10.2&gt64=41&rng=0x3f3e")
        self.assertEqual(a, b)
        self.assertEqual(a["kind"], "entry")
        self.assertEqual(a["rng"], [0x3F3E])
        self.assertEqual(a["gt64"], 1 << 41)
        s = venturi_cli._parse_trial_goal("stars:92@10.2&gt64=41")
        self.assertEqual((s["kind"], s["n"], s["zone"], s["rng"], s["gt64"]), ("stars", 92, (10, 2), [], 1 << 41))
        m = venturi_cli._parse_trial_goal("stars:92@10.2+SL:7&gt64=0,63,41,41")
        self.assertEqual(m["gt64"], (1 << 0) | (1 << 41) | (1 << 63))
        self.assertEqual(venturi_cli._parse_trial_goal("grandstar&gt64=7")["gt64"], 1 << 7)

    def test_gt64_rejects_malformed(self):
        for spec in [
            "entry:10.2&gt64=",
            "entry:10.2&gt64=64",
            "entry:10.2&gt64=-1",
            "entry:10.2&gt64=0x29",
            "entry:10.2&gt64=41,",
            "entry:10.2&gt64=41&gt64=43",
            "entry:10.2&rng=0x1&rng=0x2",
            "entry:10.2&foo=1",
            "entry:10.2&",
        ]:
            with self.assertRaises(venturi_cli.CliError, msg=spec):
                venturi_cli._parse_trial_goal(spec)

    def test_gt64_gates_trial_goal_met(self):
        emu = _GtEmu()
        tg = venturi_cli._parse_trial_goal("entry:10.2&rng=0x3f3e&gt64=41,43")
        self.assertFalse(venturi_cli._trial_goal_met(emu, tg, busy=True))  # gt%64 = 40
        emu.st.gt = 64 * 500 + 41
        self.assertTrue(venturi_cli._trial_goal_met(emu, tg, busy=True))
        emu.st.gt = 64 * 900 + 43
        self.assertTrue(venturi_cli._trial_goal_met(emu, tg, busy=True))
        emu.st.rng = 0x7167  # right phase, wrong seed
        self.assertFalse(venturi_cli._trial_goal_met(emu, tg, busy=True))
        only_gt = venturi_cli._parse_trial_goal("entry:10.2&gt64=43")
        self.assertTrue(venturi_cli._trial_goal_met(emu, only_gt, busy=True))
        plain = venturi_cli._parse_trial_goal("entry:10.2")
        for g in range(64):
            emu.st.gt = g
            self.assertTrue(venturi_cli._trial_goal_met(emu, plain, busy=True))

    def test_coins_range_is_an_exact_count(self):
        tg = venturi_cli._parse_trial_goal("coins:95..95@10.1+box:-574,900,-5374,-484,1150,-5284")
        self.assertEqual((tg["kind"], tg["n"], tg["max"], tg["zone"]), ("coins", 95, 95, (10, 1)))
        self.assertEqual(tg["bbox"], [-574, 900, -5374, -484, 1150, -5284])
        self.assertIsNone(venturi_cli._parse_trial_goal("coins:95@10.1")["max"])
        with self.assertRaises(venturi_cli.CliError):
            venturi_cli._parse_trial_goal("coins:96..95")


if __name__ == "__main__":
    unittest.main()
