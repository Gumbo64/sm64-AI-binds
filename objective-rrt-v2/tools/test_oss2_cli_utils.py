import ctypes
import io
import json
import struct
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import oss2_cli
from oss2_cli import jc


def mario(*, level=13, area=1, action=jc.ACT_IDLE, stars=89, save_menu=False, **fields):
    return SimpleNamespace(level=level, area=area, action=action, stars=stars,
                           pos=(7100.0, -1300.0, -6000.0), play_mode=0, act_select=False,
                           in_blocking_dialog=lambda: False, in_save_menu=lambda: save_menu, **fields)


class TrialReplayTests(unittest.TestCase):
    def test_zoned_trial_reports_pickups_arrival_and_controllable_endpoint(self):
        frames = [
            (mario(stars=88), {}),
            (mario(stars=89, action=jc.ACT_STAR_DANCE_NO_EXIT), {"THI": 0x40}),
            (mario(stars=90, action=jc.ACT_STAR_DANCE_EXIT), {"THI": 0x44}),
            (mario(level=6, area=2, stars=90, action=0x192B), {"THI": 0x44}),  # spawn airborne
            (mario(level=6, area=2, stars=90, save_menu=True), {"THI": 0x44}),
            (mario(level=6, area=2, stars=90), {"THI": 0x44}),
        ]

        class Replay:
            frame = 0
            st, masks = frames[0]

            def step(self, _):
                self.frame += 1
                self.st, self.masks = frames[self.frame - 1]

            def course_masks(self):
                return self.masks

        spec = "stars:90@6.2+THI:7+THI:3"
        with (
            patch.object(oss2_cli, "read_m64", return_value=(None, [None] * len(frames))),
            patch.object(oss2_cli, "detect_rom", return_value=("jp", None, [])),
            patch.object(oss2_cli, "Emu", side_effect=lambda _: Replay()),
            tempfile.TemporaryDirectory() as tmp,
        ):
            summary = oss2_cli.replay_summary("ref.m64", trial_goal=spec, trial_from=2)
            self.assertEqual(summary["trial_arrival_frame"], 4)
            self.assertEqual(summary["trial_controllable_frame"], 6)
            self.assertEqual(summary["trial_first_hit"], 6)
            self.assertEqual(summary["trial_masks"], {"THI": 0x44})
            self.assertEqual(summary["trial_milestones"]["THI:7"]["frame"], 2)
            self.assertEqual(summary["trial_milestones"]["THI:3"]["frame"], 3)
            self.assertEqual(summary["trial_milestones"]["progress"]["frame"], 3)
            atlas = Path(tmp, "bare.json")
            atlas.write_text('{"atlas":{"kind":"Root"}}')
            no_busy = oss2_cli.replay_summary("ref.m64", trial_goal=spec, trial_from=2, trial_atlas=atlas)
            self.assertEqual(no_busy["trial_first_hit"], 4)
            self.assertEqual(no_busy["trial_controllable_frame"], 6)

    def test_trial_gate_keeps_zoneless_pickup_and_cannon(self):
        st = mario(action=jc.ACT_STAR_DANCE_EXIT)
        emu = SimpleNamespace(st=st)
        self.assertTrue(oss2_cli._trial_goal_met(emu, oss2_cli._parse_trial_goal("stars:89")))
        self.assertFalse(oss2_cli._trial_goal_met(emu, oss2_cli._parse_trial_goal("zone:13.1")))
        st.action = 0x1371  # ACT_IN_CANNON
        self.assertTrue(oss2_cli._trial_goal_met(emu, oss2_cli._parse_trial_goal("zone:13.1")))

    def test_used_keys_and_peach_ending_match_engine(self):
        emu = SimpleNamespace(st=mario(level=16, action=0x1918), save_flags=lambda: 0xC0)
        emu.st.pos = (0.0, 8000.0, 0.0)
        self.assertTrue(oss2_cli._trial_goal_met(emu, oss2_cli._parse_trial_goal("keys:2")))
        self.assertFalse(oss2_cli._trial_goal_met(emu, oss2_cli._parse_trial_goal("keys:2@16.1")))
        self.assertTrue(oss2_cli._trial_goal_met(emu, oss2_cli._parse_trial_goal("ending")))
        self.assertTrue(oss2_cli._trial_goal_met(emu, oss2_cli._parse_trial_goal("stars:89@16.1")))
        emu.st.pos = (1000.0, 8000.0, 0.0)
        self.assertFalse(oss2_cli._trial_goal_met(emu, oss2_cli._parse_trial_goal("ending")))


class InspectionTests(unittest.TestCase):
    def test_object_scan_reports_coin_value_yaw_and_forward_velocity(self):
        pool = ctypes.create_string_buffer(jc.OBJECT_SIZE * 240)
        for slot, value, interact in [(4, 5, jc.INTERACT_COIN), (9, 2, jc.INTERACT_STAR_OR_KEY)]:
            off = slot * jc.OBJECT_SIZE
            struct.pack_into("<h", pool, off + jc.OBJ_activeFlags, 1)
            struct.pack_into("<I", pool, off + jc.OBJ_oInteractType, interact)
            struct.pack_into("<i", pool, off + jc.OBJ_oDamageOrCoinValue, value)
            struct.pack_into("<i", pool, off + jc.OBJ_oMoveAngleYaw, -16384)
            struct.pack_into("<f", pool, off + jc.OBJ_oForwardVel, 17.5)
        emu = SimpleNamespace(b=ctypes.addressof(pool), A={"gObjectPool": 0})
        coin, star = oss2_cli.Emu.objects(emu)
        self.assertEqual((coin["slot"], coin["coin_value"], coin["move_yaw"], coin["forward_vel"]),
                         (4, 5, -16384, 17.5))
        self.assertIsNone(star["coin_value"])

    def test_inspect_reports_raw_and_mario_time_stop_flags(self):
        st = mario(vel=(0, 0, 0), fvel=0, yaw=0, act=3, health=0x880, rng=0, gt=30, coins=95,
                   dialog=-1, busy=lambda: False, time_stop=0x4A)
        row = oss2_cli.Emu.state(SimpleNamespace(frame=29, st=st))
        self.assertEqual(row["time_stop"], 0x4A)
        self.assertTrue(row["mario_time_stop"])
        st.time_stop = 0x42
        self.assertFalse(oss2_cli.Emu.state(SimpleNamespace(frame=29, st=st))["mario_time_stop"])


class AuditWindowTests(unittest.TestCase):
    def test_audit_forwards_inclusive_frame_window_and_dump(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(oss2_cli, "read_m64", return_value=(None, [None] * 100)),
            patch.object(oss2_cli, "detect_rom", return_value=("jp", None, [])),
            patch.object(oss2_cli, "ATLAS_AUDIT", __file__),
            patch.object(oss2_cli.subprocess, "run", return_value=SimpleNamespace(
                stdout="ROOT FALLTHROUGH: 0f", stderr="", returncode=0)) as audit,
            redirect_stdout(io.StringIO()),
        ):
            atlas = Path(tmp, "atlas.json")
            atlas.write_text("{}")
            args = ["audit-atlas", str(atlas), "ref.m64", "--no-validate", "--from", "20", "--to", "31"]
            self.assertEqual(oss2_cli.main(args + ["--", "--dump", "22..25"]), 0)
            self.assertEqual(audit.call_args.args[0][-6:], ["--from", "20", "--to", "31", "--dump", "22..25"])

    def test_bad_frame_windows_fail_before_invoking_auditor(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(oss2_cli, "read_m64", return_value=(None, [None] * 100)),
            patch.object(oss2_cli, "detect_rom", return_value=("jp", None, [])),
            patch.object(oss2_cli.subprocess, "run") as audit,
            redirect_stdout(io.StringIO()) as out,
        ):
            atlas = Path(tmp, "atlas.json")
            atlas.write_text("{}")
            for first, last in [("-1", "5"), ("21", "20"), ("90", "101")]:
                self.assertEqual(oss2_cli.main(["audit-atlas", str(atlas), "ref.m64", "--json",
                                              "--from", first, "--to", last]), 2)
            self.assertIn("invalid audit window", json.loads(out.getvalue().splitlines()[0])["error"])
            audit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
