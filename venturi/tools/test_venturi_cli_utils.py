import ctypes
import hashlib
import io
import math
import os
import subprocess
import sys
import json
import struct
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import venturi_cli
from venturi_cli import jc
import rephase_master
from venturi_lib import commands, m64, review, rng, stick, visits
from venturi_lib.roms import WASM


def needs_jp_game(test):
    """Skip the rest of a test that replays the real game where it can't (GitHub has no ROM)."""
    if not os.path.exists(WASM["jp"]):
        test.skipTest("needs the JP game")


def mario(*, level=13, area=1, action=jc.ACT_IDLE, stars=89, save_menu=False, rng=0, **fields):
    return SimpleNamespace(level=level, area=area, action=action, stars=stars,
                           pos=(7100.0, -1300.0, -6000.0), play_mode=0, act_select=False, rng=rng,
                           in_blocking_dialog=lambda: False, in_save_menu=lambda: save_menu, **fields)


class BootPollTests(unittest.TestCase):
    def test_only_exact_paired_twin_skips_one_poll(self):
        from publish_viewer import mupen64plus_twin
        header = bytearray(0x400)
        header[:4] = b"M64\x1a"
        struct.pack_into("<I", header, 0x18, 2)
        struct.pack_into("<I", header, 0x0c, 4)
        raw = bytes(header) + bytes(4) + b"\x80\0\0\0"
        with tempfile.TemporaryDirectory() as tmp:
            canonical = Path(tmp) / "run.m64"
            twin = Path(tmp) / "run-mupen64plus.m64"
            transport = mupen64plus_twin(raw)
            twin.write_bytes(transport)
            self.assertEqual(venturi_cli._verified_boot_polls(twin), 0)
            canonical.write_bytes(raw)
            self.assertEqual(venturi_cli._verified_boot_polls(canonical), 0)
            self.assertEqual(venturi_cli._verified_boot_polls(twin), 1)
            for index in (12, 24, 1024, len(transport) - 1):
                changed = bytearray(transport)
                changed[index] ^= 1
                twin.write_bytes(changed)
                with self.assertRaises(venturi_cli.CliError):
                    venturi_cli._verified_boot_polls(twin)


class HandoffTests(unittest.TestCase):
    def replay_handoff(self, *, flags=4, clock=2, pickup=0x20, expected=None):
        class Replay:
            def __init__(self, _rom):
                self.frame = 0
                self.mask = 0
                self.st = mario(level=14, stars=112, rng=0x7316, camera_selection_flags=4,
                                ttc_speed=2, lakitu_yaw=100)

            def run_to(self, pads, frame):
                self.frame = frame
                self.candidate = pads[0] == "candidate"
                if self.candidate:
                    self.st.camera_selection_flags = flags
                    self.st.ttc_speed = clock

            def step(self, pad):
                self.frame += 1
                if flags != 4 and self.candidate:
                    self.st.lakitu_yaw = 101
                if pad == "pickup":
                    self.mask = pickup if self.candidate else 0x20
                    self.st.stars += bool(self.mask)

            def course_masks(self):
                return {"TTC": self.mask}

        with (
            patch.object(venturi_cli, "load_power_on_movie", side_effect=[
                ("jp", ["candidate"], []), ("jp", ["reference", "move", "pickup"], []),
            ]),
            patch.object(venturi_cli, "Emu", Replay),
        ):
            return venturi_cli.verify_handoff("cand.m64", "ref.m64", 1, 1, expected=expected)

    def test_reference_pickup_sets_exact_expected_bit(self):
        result = self.replay_handoff()
        self.assertTrue(result["pass"])
        self.assertEqual(result["expected_next_star"], {"course": "TTC", "mask": 0x20})
        self.assertEqual(result["candidate_pickup"]["frame"], 3)
        wrong = venturi_cli.parse_next_star("ttc:2")
        self.assertFalse(self.replay_handoff(expected=wrong)["pass"])
        self.assertFalse(self.replay_handoff(pickup=0x02)["pass"])
        self.assertFalse(self.replay_handoff(pickup=0)["pass"])

    def test_camera_selection_and_clock_are_required_and_yaw_is_traced(self):
        result = self.replay_handoff(flags=0, clock=3)
        self.assertFalse(result["pass"])
        self.assertEqual(result["differences"], {"cameraSelectionFlags": [0, 4], "ttc_speed": [3, 2]})
        self.assertEqual(result["first_camera_yaw_diff"], {"offset": 1, "candidate": 101, "reference": 100})

    def test_inspect_reads_camera_and_clock_and_annotates_next_bit(self):
        needs_jp_game(self)
        with tempfile.TemporaryDirectory() as tmp:
            movie = Path(tmp, "empty.m64")
            movie.write_bytes(venturi_cli.build_header(None, 1, "jp") + bytes(4))
            output = io.StringIO()
            with redirect_stdout(output):
                rc = venturi_cli.main(["inspect", str(movie), "--frames", "0", "--expect-next-star", "TTC:6", "--json"])
        self.assertEqual(rc, 0)
        row, = json.loads(output.getvalue())["frames"]
        self.assertIsInstance(row["cameraSelectionFlags"], int)
        self.assertIsInstance(row["ttc_speed"], int)
        self.assertEqual(row["expected_next_star"], {"course": "TTC", "mask": 0x20, "already_saved": False})

    def test_inspect_frames_negative_index_resolves_last_frame(self):
        self.assertEqual(venturi_cli.parse_frames(SimpleNamespace(frames="-1", range=None, every=1), 100), [100])
        self.assertEqual(venturi_cli.parse_frames(SimpleNamespace(frames="0,-1,-2", range=None, every=1), 10), [0, 9, 10])
        self.assertEqual(venturi_cli.parse_frames(SimpleNamespace(frames=None, range="-3:-1", every=1), 10), [8, 9, 10])
        with self.assertRaises(venturi_cli.CliError):
            venturi_cli.parse_frames(SimpleNamespace(frames="-12", range=None, every=1), 10)
        needs_jp_game(self)
        with tempfile.TemporaryDirectory() as tmp:
            movie = Path(tmp, "short.m64")
            movie.write_bytes(venturi_cli.build_header(None, 3, "jp") + bytes(12))
            output = io.StringIO()
            with redirect_stdout(output):
                rc = venturi_cli.main(["inspect", str(movie), "--frames", "-1", "--json"])
        self.assertEqual(rc, 0)
        row, = json.loads(output.getvalue())["frames"]
        self.assertEqual(row["frame"], 3)

    def test_export_propagates_handoff_failure_and_reports_next_bit(self):
        cell = {"cell": 0, "node": 42, "frames": 2, "level": 14, "area": 2,
                "stars": 112, "keys": 1, "busy": False}
        result = self.replay_handoff(flags=0)
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(venturi_cli, "load_cells", return_value=[cell]),
            patch.object(venturi_cli, "tree_lineage", return_value=bytes(8)),
            patch.object(venturi_cli, "verify_handoff", return_value=result) as guard,
        ):
            output = io.StringIO()
            movie = Path(tmp, "cell.m64")
            with redirect_stdout(output):
                rc = venturi_cli.main(["export", tmp, "--rom", "jp", "--out", str(movie), "--no-verify",
                                    "--handoff-reference", "donor.m64", "--handoff-at", "121450", "--json"])
            guard.assert_called_once_with(str(movie), "donor.m64", 2, 121450, "jp", None)
            self.assertEqual(rc, 1)
            self.assertEqual(json.loads(output.getvalue())["handoff"], result)
            self.assertEqual(movie.stat().st_size, 0x408)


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
            patch.object(venturi_cli, "read_m64", return_value=(None, [None] * len(frames))),
            patch.object(venturi_cli, "detect_rom", return_value=("jp", None, [])),
            patch.object(venturi_cli, "Emu", side_effect=lambda _: Replay()),
            tempfile.TemporaryDirectory() as tmp,
        ):
            summary = venturi_cli.replay_summary("ref.m64", trial_goal=spec, trial_from=2)
            self.assertEqual(summary["trial_arrival_frame"], 4)
            self.assertEqual(summary["trial_controllable_frame"], 6)
            self.assertEqual(summary["trial_first_hit"], 6)
            self.assertEqual(summary["trial_masks"], {"THI": 0x44})
            self.assertEqual(summary["trial_milestones"]["THI:7"]["frame"], 2)
            self.assertEqual(summary["trial_milestones"]["THI:3"]["frame"], 3)
            self.assertEqual(summary["trial_milestones"]["progress"]["frame"], 3)
            atlas = Path(tmp, "bare.json")
            atlas.write_text('{"atlas":{"kind":"Root"}}')
            no_busy = venturi_cli.replay_summary("ref.m64", trial_goal=spec, trial_from=2, trial_atlas=atlas)
            self.assertEqual(no_busy["trial_first_hit"], 4)
            self.assertEqual(no_busy["trial_controllable_frame"], 6)

    def test_grandstar_hits_grab_and_rejects_bowser_entry_or_wrong_area(self):
        goal = venturi_cli._parse_trial_goal("grandstar")
        self.assertEqual(venturi_cli._parse_trial_goal("grand-star"), goal)
        pre_grab = mario(level=34, stars=120)
        grab = mario(level=34, action=venturi_cli.ACT_GRAND_STAR, stars=120, rng=0xE074)
        later = mario(level=16, stars=120)
        emu = SimpleNamespace(st=pre_grab)
        self.assertFalse(venturi_cli._trial_goal_met(emu, goal, busy=True))
        emu.st = grab
        self.assertTrue(venturi_cli._trial_goal_met(emu, goal, busy=True))
        for fields in ({"area": 2}, {"level": 16}, {"stars": 119}):
            emu.st = SimpleNamespace(**{**vars(grab), **fields})
            self.assertFalse(venturi_cli._trial_goal_met(emu, goal, busy=True))

        class Replay:
            frame = 0
            st = pre_grab

            def step(self, state):
                self.frame += 1
                self.st = state

            def course_masks(self):
                return {"BOB": 0x7F}

        with (
            patch.object(venturi_cli, "read_m64", side_effect=lambda states: (None, states)),
            patch.object(venturi_cli, "detect_rom", return_value=("jp", None, [])),
            patch.object(venturi_cli, "Emu", side_effect=lambda _: Replay()),
        ):
            end_at_grab = venturi_cli.replay_summary([pre_grab, grab], trial_goal="grandstar", trial_from=1)
            padded = venturi_cli.replay_summary([pre_grab, grab, later], trial_goal="grandstar", trial_from=1)
            incomplete = venturi_cli.replay_summary([pre_grab], trial_goal="grandstar", trial_from=1)
        self.assertEqual(end_at_grab["trial_first_hit"], 2)
        self.assertEqual(padded["trial_first_hit"], 2)
        self.assertIsNone(incomplete["trial_first_hit"])
        self.assertEqual(padded["trial_rng"]["calls_mod_cycle"], 1)

    def test_trial_gate_keeps_zoneless_pickup_and_cannon(self):
        st = mario(action=jc.ACT_STAR_DANCE_EXIT)
        emu = SimpleNamespace(st=st)
        self.assertTrue(venturi_cli._trial_goal_met(emu, venturi_cli._parse_trial_goal("stars:89")))
        self.assertFalse(venturi_cli._trial_goal_met(emu, venturi_cli._parse_trial_goal("zone:13.1")))
        st.action = 0x1371  # ACT_IN_CANNON
        self.assertTrue(venturi_cli._trial_goal_met(emu, venturi_cli._parse_trial_goal("zone:13.1")))

    def test_used_keys_and_peach_ending_match_engine(self):
        emu = SimpleNamespace(st=mario(level=16, action=0x1918), save_flags=lambda: 0xC0)
        emu.st.pos = (0.0, 8000.0, 0.0)
        self.assertTrue(venturi_cli._trial_goal_met(emu, venturi_cli._parse_trial_goal("keys:2")))
        self.assertFalse(venturi_cli._trial_goal_met(emu, venturi_cli._parse_trial_goal("keys:2@16.1")))
        self.assertTrue(venturi_cli._trial_goal_met(emu, venturi_cli._parse_trial_goal("ending")))
        self.assertTrue(venturi_cli._trial_goal_met(emu, venturi_cli._parse_trial_goal("stars:89@16.1")))
        emu.st.pos = (1000.0, 8000.0, 0.0)
        self.assertFalse(venturi_cli._trial_goal_met(emu, venturi_cli._parse_trial_goal("ending")))


class InspectionTests(unittest.TestCase):
    def test_object_scan_reports_coin_launch_and_parent_metadata(self):
        pool = ctypes.create_string_buffer(jc.OBJECT_SIZE * jc.OBJECT_COUNT)
        for slot, value, interact in [(4, 5, jc.INTERACT_COIN), (9, 2, jc.INTERACT_STAR_OR_KEY)]:
            off = slot * jc.OBJECT_SIZE
            struct.pack_into("<h", pool, off + jc.OBJ_activeFlags, 1)
            struct.pack_into("<I", pool, off + jc.OBJ_oInteractType, interact)
            struct.pack_into("<i", pool, off + jc.OBJ_oDamageOrCoinValue, value)
            struct.pack_into("<i", pool, off + jc.OBJ_oMoveAngleYaw, -16384)
            struct.pack_into("<f", pool, off + jc.OBJ_oForwardVel, 17.5)
        coin_off, parent_off = (slot * jc.OBJECT_SIZE for slot in (4, 9))
        struct.pack_into("<I", pool, coin_off + jc.OBJ_parentObj, parent_off)
        struct.pack_into("<I", pool, parent_off + jc.OBJ_behavior, 0x7F9270)
        struct.pack_into("<i", pool, coin_off + jc.OBJ_oTimer, 24)
        struct.pack_into("<f", pool, coin_off + jc.OBJ_oVelY, -22.5)
        struct.pack_into("<i", pool, coin_off + jc.OBJ_oIntangibleTimer, -1)
        emu = SimpleNamespace(b=ctypes.addressof(pool), A={"gObjectPool": 0})
        coin, star = venturi_cli.Emu.objects(emu)
        self.assertEqual((coin["slot"], coin["coin_value"], coin["move_yaw"], coin["forward_vel"]),
                         (4, 5, -16384, 17.5))
        self.assertEqual((coin["parent_slot"], coin["parent_bhv"], coin["timer"], coin["vel_y"],
                          coin["intangible_timer"]), (9, "0x007f9270", 24, -22.5, -1))
        self.assertIsNone(star["coin_value"])
        self.assertIsNone(star["parent_slot"])

    def test_inspect_reports_raw_and_mario_time_stop_flags(self):
        st = mario(vel=(0, 0, 0), fvel=0, yaw=0, act=3, health=0x880, rng=0, gt=30, coins=95,
                   dialog=-1, busy=lambda: False, time_stop=0x4A,
                   camera_selection_flags=4, lakitu_yaw=0, ttc_speed=2)
        warp = (ctypes.c_int16 * 2)(3, 12)
        emu = SimpleNamespace(frame=29, st=st, b=ctypes.addressof(warp),
                              A={"sDelayedWarpOp": 0, "sDelayedWarpTimer": 2})
        row = venturi_cli.Emu.state(emu)
        self.assertEqual((row["delayed_warp_op"], row["delayed_warp_timer"]), (3, 12))
        self.assertEqual(row["time_stop"], 0x4A)
        self.assertTrue(row["mario_time_stop"])
        st.time_stop = 0x42
        self.assertFalse(venturi_cli.Emu.state(emu)["mario_time_stop"])


class RngBudgetTests(unittest.TestCase):
    def test_distance_wraps_forward_and_handles_off_cycle_seeds(self):
        from tas120_explore.rng_toggles.mine_toggle_bank import RNG_INDEX, _rng_step

        last = next(reversed(RNG_INDEX))
        self.assertEqual(venturi_cli.forward_rng_calls(last, 0), 1)
        self.assertEqual(venturi_cli.forward_rng_calls(0, last), 65113)
        self.assertEqual(venturi_cli.forward_rng_calls(22026, _rng_step(22026)), 1)
        self.assertEqual(venturi_cli.forward_rng_calls(22026, 22026), 0)
        self.assertIsNone(venturi_cli.forward_rng_calls(0, 22026))

    def test_cli_replays_distinct_checkpoints_and_rounds_dial_frames_up(self):
        from tas120_explore.rng_toggles.mine_toggle_bank import RNG_INDEX

        pads = [None] * 12
        candidate = SimpleNamespace(st=mario(rng=0, gt=10), run_to=Mock())
        reference = SimpleNamespace(st=mario(rng=list(RNG_INDEX)[9], gt=15), run_to=Mock())
        out = io.StringIO()
        with (patch.object(venturi_cli, "load_power_on_movie", side_effect=[("jp", pads, []), ("us", pads, [])]),
              patch.object(venturi_cli, "Emu", side_effect=[candidate, reference]) as make,
              redirect_stdout(out)):
            rc = venturi_cli.main(["rng-budget", "cand.m64", "ref.m64", "--at", "3", "--ref-at", "8",
                                "--calls-per-frame", "4", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual([c.args for c in make.call_args_list], [("jp",), ("us",)])
        candidate.run_to.assert_called_once_with(pads, 3)
        reference.run_to.assert_called_once_with(pads, 8)
        report = json.loads(out.getvalue())
        self.assertEqual((report["forward_calls"], report["estimated_dial_frames"],
                          report["estimated_dial_margin_frames"], report["gt_delta"]), (9, 3, 2, 5))

    def test_cli_rejects_nonpositive_rate_and_out_of_range_frame(self):
        for flags, expected in ((["--calls-per-frame", "nan"], "finite and positive"),
                                ([], "outside [0, 0]")):
            out = io.StringIO()
            with (patch.object(venturi_cli, "load_power_on_movie", return_value=("jp", [], [])),
                  patch.object(venturi_cli, "Emu") as make, redirect_stdout(out)):
                rc = venturi_cli.main(["rng-budget", "cand", "ref", "--at", "1", "--json", *flags])
            self.assertEqual(rc, 2)
            self.assertIn(expected, json.loads(out.getvalue())["error"])
            make.assert_not_called()


class CliErgonomicsTests(unittest.TestCase):
    def test_diff_rom_shorthand_defaults_both_sides_and_allows_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "empty.m64")
            path.write_bytes(venturi_cli.build_header(None, 0, "jp"))
            emu = SimpleNamespace(st=mario(vel=(0, 0, 0), fvel=0, yaw=0, coins=0, gt=0), run_to=Mock())
            cases = [([], ("jp", "jp")), (["--rom-b", "us"], ("jp", "us"))]
            for flags, expected in cases:
                with patch.object(venturi_cli, "Emu", return_value=emu) as make, redirect_stdout(io.StringIO()):
                    self.assertEqual(venturi_cli.main(["diff", str(path), str(path), "--rom", "jp", *flags]), 0)
                self.assertEqual(tuple(c.args[0] for c in make.call_args_list), expected)

    def test_status_finds_main_incumbents_from_swarm_worktree(self):
        with tempfile.TemporaryDirectory() as tmp:
            main = Path(tmp)
            worker = main / "runs/ds_swarm/test/wt/venturi"
            paths = [main / "runs/ds_swarm/master_live_120star_jp.m64",
                     main / "runs/pass2_compile/master_pass2_120star_jp_2fv7.m64"]
            for path in paths:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(venturi_cli.build_header(None, 1, "jp") + b"\0" * 4)
            with patch.object(venturi_cli, "BASE_DIR", str(worker)), \
                    patch.object(venturi_cli, "_list_running_searches", return_value=[]), \
                    patch.object(venturi_cli, "_gpu_sidecar_status", return_value={}), \
                    patch.object(venturi_cli, "_gdrive_status", return_value={}), \
                    redirect_stdout(io.StringIO()) as output:
                self.assertEqual(venturi_cli.main(["status", "--json"]), 0)
            live, baseline = json.loads(output.getvalue())["incumbents"][:2]
            self.assertIn("live incumbent", live["label"])
            for row, path in zip((live, baseline), paths):
                self.assertTrue(row["exists"])
                self.assertEqual(row["inputs"], 1)
                self.assertEqual(row["path"], str(path))

    def test_run_preflights_actual_cross_rom_guide_start_on_dry_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            atlas, seed, guide, us_rom = [root / f for f in ("atlas.json", "seed.m64", "guide.m64", "us.z64")]
            atlas.write_text("{}")
            for path, rom in ((seed, "jp"), (guide, "us")):
                path.write_bytes(venturi_cli.build_header(None, 3, rom) + bytes(12))
            us_rom.touch()
            for xpos, expected in ((2000, False), (2001, True)):
                jp = SimpleNamespace(st=SimpleNamespace(pos=(0, 0, 0), level=6, area=3), run_to=Mock())
                us = SimpleNamespace(st=SimpleNamespace(pos=(xpos, 0, 0), level=6, area=3), run_to=Mock())
                with (
                    patch.dict(venturi_cli.ROM_FILE, {"us": str(us_rom)}),
                    patch.object(venturi_cli, "Emu", side_effect=[jp, us]) as make,
                    patch.object(venturi_cli.shutil, "disk_usage", return_value=SimpleNamespace(free=100 * 1024**3)),
                    patch.object(venturi_cli, "check_binary_freshness", return_value={"stale": False}),
                    patch.object(venturi_cli.subprocess, "run", return_value=SimpleNamespace(returncode=0)),
                    patch.object(venturi_cli, "_list_running_searches", return_value=[]),
                    redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err,
                ):
                    rc = venturi_cli.main(["run", str(atlas), "1", "--seed", str(seed), "--trial-goal", "grandstar",
                                        "--out", tmp, "--dry-run", "--", "--guide-m64", str(guide), "--guide-from", "1"])
                    self.assertEqual(rc, 0)
                self.assertEqual([call.args[0] for call in make.call_args_list], ["jp", "us"])
                self.assertEqual(jp.run_to.call_args.args[1], 3)
                self.assertEqual(us.run_to.call_args.args[1], 2)
                self.assertEqual("from the seed endpoint" in err.getvalue(), expected)
                self.assertIn(f"--guide-rom {us_rom}", out.getvalue())

    def test_explicit_guide_rom_uses_the_header_even_when_renamed(self):
        with tempfile.TemporaryDirectory() as tmp:
            renamed = Path(tmp, "retail.z64")
            header = bytearray(0x40)
            header[:4] = bytes.fromhex("80371240")
            header[0x3E] = ord("J")
            renamed.write_bytes(header)
            self.assertEqual(venturi_cli._guide_replay_rom(renamed, "us"), "jp")

    def test_report_coins_reports_peak_distribution_and_first_shortfall(self):
        class Replay:
            def __init__(self, _):
                self.memory = ctypes.create_string_buffer(8)
                self.b = ctypes.addressof(self.memory)
                self.A = {"gRandomSeed16": 0, "gGlobalTimer": 4}
                self.st = mario(stars=0, coins=0, gt=0)
                self.frame = 0

            def run_to(self, _pads, _frame):
                pass

            def snapshot(self):
                return self.memory.raw

            def restore(self, snap):
                self.memory.raw = snap
                self.frame, self.st.stars, self.st.coins = 0, 0, 0

            def step(self, _):
                self.frame += 1
                base = self.memory.raw[:2] == bytes(2)
                self.st.coins = [0, 50, 100, 0][self.frame] if base else [0, 49, 90, 0][self.frame]
                self.st.stars = int(base and self.frame >= 2)

            def course_masks(self):
                return {"HMC": int(bool(self.st.stars))}

        with (
            patch.object(venturi_cli, "read_m64", return_value=(None, [None] * 3)),
            patch.object(venturi_cli, "detect_rom", return_value=("jp", None, [])),
            patch.object(venturi_cli, "Emu", Replay),
            redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err,
        ):
            self.assertEqual(venturi_cli.main(["invariance", "coins.m64", "--at", "0", "--mode", "rng",
                                          "--trials", "2", "--report-coins", "--json"]), 1)
        summary = json.loads(out.getvalue())
        self.assertEqual(summary["baseline"]["max_coins"], 100)
        self.assertEqual(summary["failed_max_coin_counts"], {"90": 2})
        self.assertEqual(summary["results"][0]["first_coin_shortfall"], {"frame": 1, "coins": 49, "baseline_coins": 50})
        self.assertEqual(summary["results"][0]["end_coins"], 0)
        self.assertIn("invariance 2/2: FAIL", err.getvalue())

    def test_report_first_hit_reports_exit_variance_in_passing_trials(self):
        class Replay:
            def __init__(self, _):
                self.memory = ctypes.create_string_buffer(2)
                self.b = ctypes.addressof(self.memory)
                self.A = {"gRandomSeed16": 0}
                self.st = mario(level=6, stars=99, gt=0)

            def run_to(self, _pads, frame):
                self.frame = frame

            def snapshot(self):
                return self.frame

            def restore(self, snap):
                self.frame = snap
                self.st.level, self.st.stars = 6, 99
                self.memory.raw = bytes(2)

            def step(self, _):
                self.frame += 1
                perturbed = self.memory.raw != bytes(2)
                grab, hub = (9, 33) if perturbed else (8, 12)
                self.st.stars = 99 + (self.frame >= grab)
                self.st.level = 14 if 7 <= self.frame < hub else 6

            def course_masks(self):
                return {"TTC": 4 if self.st.stars == 100 else 0}

        def run(*options):
            with (
                patch.object(venturi_cli, "read_m64", return_value=(None, [None] * 35)),
                patch.object(venturi_cli, "detect_rom", return_value=("jp", None, [])),
                patch.object(venturi_cli, "Emu", Replay),
                redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()),
            ):
                status = venturi_cli.main(["invariance", "ttc.m64", "--at", "5", "--mode", "rng",
                                        "--trials", "1", "--report-first-hit", *options])
                return status, out.getvalue()

        status, output = run("--json")
        self.assertEqual(status, 0)
        report = json.loads(output)
        self.assertEqual(report["baseline"]["first_star_grab"], 8)
        self.assertEqual(report["baseline"]["first_hub_return"], 12)
        trial, = report["results"]
        self.assertTrue(trial["pass"])
        self.assertEqual(trial["first_star_grab"], 9)
        self.assertEqual(trial["first_hub_return"], 33)
        self.assertIsNone(trial["first_hit"])
        self.assertIn("first_star_grab=9 first_hub_return=33", run()[1])

        status, output = run("--until", "8", "--json")
        self.assertEqual(status, 1)
        trial, = json.loads(output)["results"]
        self.assertIsNone(trial["first_star_grab"])
        self.assertIsNone(trial["first_hub_return"])


class RephaseTests(unittest.TestCase):
    NEUTRAL = (0, 0, 0)
    OPEN = (1, 0, 0)
    CONFIRM = (0x8000, 0, 0)
    GRAB = (2, 0, 0)

    class Replay:
        def __init__(self):
            self.frame = 0
            self.st = SimpleNamespace(level=6, area=1, stars=119, act_select=False, action=0, rng=0, gt=0)

        def step(self, pad):
            self.frame += 1
            self.st.gt += 1
            if pad == RephaseTests.OPEN:
                self.st.act_select = True
            elif self.st.act_select and pad == RephaseTests.NEUTRAL:
                self.st.rng = (self.st.rng + 1) % 64
            elif self.st.act_select and pad == RephaseTests.CONFIRM:
                self.st.act_select = False
                self.st.level = 34
            elif self.st.level == 34 and pad == RephaseTests.GRAB:
                self.st.action = 0x1909
                self.st.stars = 120

        def snapshot(self):
            return self.frame, vars(self.st).copy()

        def restore(self, snapshot):
            self.frame, fields = snapshot
            self.st = SimpleNamespace(**fields)

        def course_masks(self):
            return {"BOB": 0x7F}

        def save_flags(self):
            return 0xC0

    def test_rebalances_to_restore_event_seed_and_mod64(self):
        original = [self.OPEN, self.NEUTRAL, self.NEUTRAL, self.NEUTRAL, self.CONFIRM, self.GRAB]
        movie, pads = rephase_master.rebalance(self.Replay(), original, deletes=[(1, 2)])
        self.assertEqual(movie, original)
        self.assertEqual(pads, [{"reference_confirm": 4, "before": 2, "after": 3}])

    def test_removes_redundant_64_frame_act_select_pad(self):
        original = [self.OPEN] + [self.NEUTRAL] * 67 + [self.CONFIRM, self.GRAB]
        movie, pads = rephase_master.rebalance(self.Replay(), original)
        self.assertEqual(movie, [self.OPEN] + [self.NEUTRAL] * 3 + [self.CONFIRM, self.GRAB])
        self.assertEqual(pads[0]["after"], 3)

    def test_combines_smaller_pads_to_restore_phase_with_explicit_pins(self):
        menu = [self.OPEN] + [self.NEUTRAL] * 32 + [self.CONFIRM]
        original = menu + menu + [self.GRAB]
        movie, pads = rephase_master.rebalance(self.Replay(), original, pins=[len(original)])
        self.assertEqual(movie, [self.OPEN, self.CONFIRM, self.OPEN, self.CONFIRM, self.GRAB])
        self.assertEqual([row["before"] - row["after"] for row in pads], [32, 32])

    def test_rejects_bad_reference_events_and_overlapping_edits(self):
        original = [self.OPEN, self.NEUTRAL, self.CONFIRM, self.GRAB]
        with self.assertRaisesRegex(rephase_master.RephaseError, "missing event"):
            rephase_master.rebalance(self.Replay(), original, deletes=[(3, 4)])
        with self.assertRaisesRegex(rephase_master.RephaseError, "inside a deletion"):
            rephase_master.rebalance(self.Replay(), original, deletes=[(1, 3)], inserts=[(2, 1)])
        with self.assertRaisesRegex(rephase_master.RephaseError, "RNG pin frames"):
            rephase_master.rebalance(self.Replay(), original, pins=[1])


class AuditWindowTests(unittest.TestCase):
    def test_audit_forwards_inclusive_frame_window_and_dump(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(venturi_cli, "read_m64", return_value=(None, [None] * 100)),
            patch.object(venturi_cli, "detect_rom", return_value=("jp", None, [])),
            patch.object(venturi_cli, "ATLAS_AUDIT", __file__),
            patch.object(venturi_cli.subprocess, "run", return_value=SimpleNamespace(
                stdout="ROOT FALLTHROUGH: 0f", stderr="", returncode=0)) as audit,
            redirect_stdout(io.StringIO()),
        ):
            atlas = Path(tmp, "atlas.json")
            atlas.write_text("{}")
            args = ["audit-atlas", str(atlas), "ref.m64", "--no-validate", "--from", "20", "--to", "31"]
            self.assertEqual(venturi_cli.main(args + ["--", "--dump", "22..25"]), 0)
            self.assertEqual(audit.call_args.args[0][-6:], ["--from", "20", "--to", "31", "--dump", "22..25"])

    def test_bad_frame_windows_fail_before_invoking_auditor(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(venturi_cli, "read_m64", return_value=(None, [None] * 100)),
            patch.object(venturi_cli, "detect_rom", return_value=("jp", None, [])),
            patch.object(venturi_cli.subprocess, "run") as audit,
            redirect_stdout(io.StringIO()) as out,
        ):
            atlas = Path(tmp, "atlas.json")
            atlas.write_text("{}")
            for first, last in [("-1", "5"), ("21", "20"), ("90", "101")]:
                self.assertEqual(venturi_cli.main(["audit-atlas", str(atlas), "ref.m64", "--json",
                                              "--from", first, "--to", last]), 2)
            self.assertIn("invalid audit window", json.loads(out.getvalue().splitlines()[0])["error"])
            audit.assert_not_called()

    def test_audit_atlas_default_gates_and_rom_match(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(venturi_cli, "read_m64", return_value=(None, [None] * 100)),
            patch.object(venturi_cli, "detect_rom", return_value=("us", None, [])),
            patch.object(venturi_cli.os.path, "exists", return_value=True),
        ):
            jp_atlas = Path(tmp, "jp.json")
            jp_atlas.write_text(json.dumps({"version": "jp"}))
            us_atlas = Path(tmp, "us.json")
            us_atlas.write_text(json.dumps({"version": "us"}))

            # 1. ROM mismatch must fail even if metrics pass
            with (
                patch.object(venturi_cli.subprocess, "run", return_value=SimpleNamespace(
                    stdout="ROOT FALLTHROUGH: 0f\nCONTROLLABLE LOOPS: 10 (0.50%) FAIL\n", stderr="", returncode=0)),
                redirect_stdout(io.StringIO()) as out,
            ):
                self.assertEqual(venturi_cli.main(["audit-atlas", str(jp_atlas), "ref.m64", "--no-validate", "--json"]), 1)
                res = json.loads(out.getvalue())
                self.assertIs(res["gates"]["rom_match"], False)

            # 2. Default max_loop_pct=1.0 gate fails when loops > 1.0%
            with (
                patch.object(venturi_cli.subprocess, "run", return_value=SimpleNamespace(
                    stdout="ROOT FALLTHROUGH: 0f\nCONTROLLABLE LOOPS: 800 (1.05%) FAIL\n", stderr="", returncode=0)),
                redirect_stdout(io.StringIO()) as out,
            ):
                self.assertEqual(venturi_cli.main(["audit-atlas", str(us_atlas), "ref.m64", "--no-validate", "--json"]), 1)
                res = json.loads(out.getvalue())
                self.assertIs(res["gates"]["max_loop_pct"], False)

            # 3. Clean ROM-matched atlas <= 1.0% loops and 0 root fallthrough passes
            with (
                patch.object(venturi_cli.subprocess, "run", return_value=SimpleNamespace(
                    stdout="ROOT FALLTHROUGH: 0f\nCONTROLLABLE LOOPS: 700 (0.92%) FAIL\n", stderr="", returncode=0)),
                redirect_stdout(io.StringIO()) as out,
            ):
                self.assertEqual(venturi_cli.main(["audit-atlas", str(us_atlas), "ref.m64", "--no-validate", "--json"]), 0)
                res = json.loads(out.getvalue())
                self.assertTrue(res["pass"])


class CourseIndexAndButtonMaskTests(unittest.TestCase):
    def test_trial_goal_numeric_course_id_matches_sm64_one_based_pss(self):
        self.assertEqual(venturi_cli._parse_trial_goal("stars:2+19:1"),
                         venturi_cli._parse_trial_goal("stars:2+PSS:1"))
        self.assertEqual(venturi_cli._parse_trial_goal("stars:2+19:1")["req_masks"], {"PSS": 1})
        self.assertEqual(venturi_cli._parse_trial_goal("stars:5+0:2")["req_masks"], {"CASTLE": 2})
        self.assertEqual(venturi_cli._parse_trial_goal("stars:89+14:7")["req_masks"], {"TTC": 0x40})
        self.assertEqual(venturi_cli._parse_trial_goal("stars:1+1:1")["req_masks"], {"BOB": 1})
        with self.assertRaises(venturi_cli.CliError):
            venturi_cli._parse_trial_goal("stars:1+26:1")

    def test_parse_button_mask_names_hex_and_errors(self):
        self.assertEqual(venturi_cli._parse_button_mask("--forbid-buttons", "A"), 0x8000)
        self.assertEqual(venturi_cli._parse_button_mask("--forbid-buttons", "A,Z"), 0xA000)
        self.assertEqual(venturi_cli._parse_button_mask("--hold-buttons", "0x8000"), 0x8000)
        self.assertEqual(venturi_cli._parse_button_mask("--forbid-buttons", "B,C-UP,R"), 0x4018)
        self.assertEqual(venturi_cli._parse_button_mask("--forbid-buttons", "none"), 0)
        with self.assertRaises(venturi_cli.CliError):
            venturi_cli._parse_button_mask("--forbid-buttons", "BOGUS")


class CommandSurfaceTests(unittest.TestCase):
    def test_help(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit) as result:
            venturi_cli.main(["--help"])
        self.assertEqual(result.exception.code, 0)
        text = out.getvalue().split("options:")[0]
        self.assertEqual([line.split()[0] for line in text.splitlines() if line.startswith("  ")],
                         "doctor status run diagnose verify inspect diff audit-atlas m64 splice gate vi gpu "
                         "archive publish review-core install-hooks".split())
        self.assertIn("Maintenance", text)
        for name in ("seed-census", "gate-map", "splice-bench", "autosplice", "vi-score", "vi-proxy"):
            self.assertNotIn(name, text)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(venturi_cli.main([]), 2)

    def test_all_aliases_preserve_arguments(self):
        aliases = {
            "m64": "slice fix-header export phases viewer-url convert-cam",
            "splice": "handoff rephase autosplice:auto splice-bench:bench",
            "gate": "invariance rng-budget seed-census:census gate-map:map plan-route midlevel-0f",
            "vi": "vi-score:score vi-proxy:proxy lag-post",
        }
        tail = ["export", "--title", "invariance", "--out=plan-route", "--", "vi-score", "--", "slice"]
        for group, specs in aliases.items():
            for spec in specs.split():
                old, _, action = spec.partition(":")
                expected = [group, action or old, *tail]
                self.assertEqual(commands.normalize_argv([old, *tail]), expected)
                self.assertEqual(commands.normalize_argv(expected), expected)
        for root in "doctor status run diagnose verify inspect diff audit-atlas gpu archive publish".split():
            self.assertEqual(commands.normalize_argv([root, *tail]), [root, *tail])

    def test_original_parser_owners_and_defaults(self):
        samples = {
            "doctor": "--fix", "status": "--visit V019", "run": "a 1 --out runs/example -- --corridor off",
            "diagnose": "runs/example", "verify": "a --expect-stars 120", "inspect": "a --frames -1",
            "diff": "a b --rom-a us --rom-b jp", "audit-atlas": "a b -- --dump 1..2",
            "gpu": "dag -- stats --rom jp", "archive": "status", "publish": "--dry-run",
            "slice": "a --frames 12 --out b", "fix-header": "a --rom jp", "export": "a --stars 12",
            "phases": "a", "viewer-url": "a --title export", "convert-cam": "-- --in a --out b",
            "handoff": "a b --at 3 --ref-at 4", "rephase": "a --out b", "autosplice": "--into a --segment b",
            "splice-bench": "--m64 a --visit V001", "invariance": "a --at 1", "rng-budget": "a b --at 7",
            "seed-census": "a --visit V001 --json", "gate-map": "a --ref b --seeds all", "plan-route": "a",
            "midlevel-0f": "absorb a --offset -1", "vi-score": "-- score --m64 a --rom jp",
            "vi-proxy": "-- self-test", "lag-post": "-- --in a --out b",
        }
        for name, sample in samples.items():
            with self.subTest(name=name), patch.object(venturi_cli, "cmd_" + name.replace("-", "_"), return_value=0) as fn:
                tail = sample.split()
                legacy = [name, *tail]
                canonical = [*commands.ALIASES.get(name, (name,)), *tail]
                if name == "vi-score":
                    canonical = ["vi", *tail[1:]]
                for args in (legacy, canonical):
                    self.assertEqual(venturi_cli.main(args), 0)
                    self.assertEqual(fn.call_args.args[0].cmd, name)
                self.assertEqual(*[vars(call.args[0]) for call in fn.call_args_list])

    def test_routing_and_separator_ownership(self):
        tail = ["--json", "seed-census", "--", "fix-header", "--", "--help"]
        with patch.object(venturi_cli, "cmd_seed_census", return_value=1) as delegate:
            for prefix in (["seed-census", "--"], ["gate", "census", "--"]):
                self.assertEqual(venturi_cli.main([*prefix, *tail]), 1)
                self.assertEqual(delegate.call_args.args[0].extra, tail)
            venturi_cli.main(["seed-census", "export", "--", *tail])
            self.assertEqual(delegate.call_args.args[0].extra, ["export", *tail])
        with patch.object(venturi_cli.subprocess, "call", return_value=7) as child:
            for action in ("score", "bench", "self-test"):
                for prefix in (["vi", action], ["vi-score", "--", action]):
                    self.assertEqual(venturi_cli.main([*prefix, *tail]), 7)
                    self.assertEqual(child.call_args.args[0][2:], [action, *tail])
                    self.assertEqual(child.call_args.kwargs["cwd"], venturi_cli.BASE_DIR)
            for old, path in (("convert-cam", "m64 convert-cam"), ("vi-proxy", "vi proxy"),
                              ("lag-post", "vi lag-post")):
                for prefix in ([old, "--"], path.split()):
                    self.assertEqual(venturi_cli.main([*prefix, *tail]), 7)
                    self.assertEqual(child.call_args.args[0][2:], tail)
            child.reset_mock()
            with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                venturi_cli.main(["vi-score", "--help"])
            child.assert_not_called()
        for prefix in (["run", "a.json", "1", "--out-dir", "export"], ["audit-atlas", "a", "b"], ["gpu", "dag"]):
            with patch.object(venturi_cli, "cmd_" + prefix[0].replace("-", "_"), return_value=0) as handler:
                self.assertEqual(venturi_cli.main([*prefix, "--", *tail]), 0)
                self.assertEqual(handler.call_args.args[0].extra, tail)

    def test_native_leaf_and_flag_conflict(self):
        with patch.object(venturi_cli, "cmd_slice", return_value=0) as handler:
            for prefix, flag in ((["slice"], "--frames"), (["m64", "slice"], "--count")):
                venturi_cli.main([*prefix, "invariance", flag, "12", "--out", "gate-map", "--json"])
                a = handler.call_args.args[0]
                self.assertEqual((a.cmd, a.m64, a.frames, a.out, a.json), ("slice", "invariance", 12, "gate-map", True))
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                venturi_cli.main(["m64", "slice", "x", "--count", "1", "--frames", "2", "--out", "y"])


class SharedPrimitiveTests(unittest.TestCase):
    def test_m64_policies(self):
        import midlevel_0f
        self.assertIs(venturi_cli.read_m64, m64.read_m64)
        pads = [(0xffff, -128, 127), (0x8001, 0, -1)]
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp, "a.m64"), Path(tmp, "b.m64")
            for rom in ("jp", "us"):
                hdr = bytearray(m64.build_header(None, 2, rom))
                hdr[0x1c], hdr[500] = 1, 99  # deliberate savestate template
                struct.pack_into("<I", hdr, 0xe4, m64.HDR_ALT_CRC[rom])
                src.write_bytes(hdr + b"\xff\xff\x80\x7f\x80\x01\0\xff" + b"_")
                self.assertEqual(m64.read_m64(src), (bytes(hdr), pads))
                self.assertEqual(m64.detect_rom(hdr, 2)[0], rom)
                self.assertEqual(m64.detect_rom(hdr, 2, "jp")[0], "jp")
                with self.assertRaises(venturi_cli.CliError):
                    venturi_cli.load_power_on_movie(src)
                h, p = jc.load_m64(src)
                self.assertEqual(jc.pads_to_tuples(p), pads)
                jc.save_m64(dst, h, p, rom=rom)
                self.assertEqual(dst.read_bytes()[:1024], m64.update_header(hdr, 2, rom))
                midlevel_0f._write_m64_preserving_header(src, dst, pads[:1])
                struct.pack_into("<I", hdr, 0x18, 1)
                struct.pack_into("<I", hdr, 0x0c, 2)
                self.assertEqual(dst.read_bytes(), hdr + b"\xff\xff\x80\x7f")
            src.write_bytes(b"short")
            self.assertEqual(jc.load_m64(src), (b"short", []))
            with self.assertRaises(m64.CliError):
                m64.read_m64(src)

    def test_rng_all_steps_and_off_cycle(self):
        import autosplice
        import midlevel_0f
        # Frozen from the pre-extraction _random_u16 on all u16 values.
        steps = b"".join(struct.pack("<H", rng.random_u16(x)) for x in range(65536))
        self.assertEqual(hashlib.sha256(steps).hexdigest(),
                         "1cc7a6a8d0aab1ea17c78c4750983c64930bf533001c60f86828453d8986cac3")
        idx, seq = rng.rng_tables()
        self.assertIs(autosplice._init_rng()[1], seq)
        self.assertEqual(len(seq), 65114)
        self.assertEqual(midlevel_0f.build_rng_index(), {x: i for x, i in enumerate(idx) if i >= 0})
        self.assertEqual(rng.rng_signed_delta(0, seq[-1]), -1)
        self.assertIsNone(autosplice.rng_calls_between(22026, seq[1]))
        self.assertEqual(venturi_cli.forward_rng_calls(22026, seq[1]), 1)

    def test_exact_stick_tables_and_keyword_adapters(self):
        import convert_camera_mode as camera
        import port_cf0_lockstep as port
        table = struct.pack("<1025H", *(round(math.atan(i / 1024) * 32768 / math.pi) for i in range(1025)))
        for rom, address in (("jp", 0x7B76D0), ("us", 0x7B9890)):
            game = Mock()
            game.read_memory.return_value = table
            inv = camera.ExactStickInverter(game, rom)
            game.read_memory.assert_called_once_with(address, 2050)
            self.assertNotIn("all_intents", vars(inv))
            # Original converter's ordered tables for the synthetic atan fixture, all 65,536 sticks.
            tables = (inv.full_yaws, inv.full_sticks, inv.partial_by_mag, inv.all_intents)
            self.assertEqual(hashlib.sha256(repr(tables).encode()).hexdigest(),
                             "8e201cd8280135e3c6dc7ec1ec80b9904876ccc362bc21d33c535ca1316122ef")
            other = port.ExactStickInverter(game, rom)
            for yaw, mag, cam, expected in ((0, 0, 0, (0, 0)), (0, 32, 0, (-7, -110)),
                                             (32767, 31.999, -1, (-7, 110)), (-12345, 31.998, 800, (-67, -25))):
                self.assertEqual(inv.invert(target_wyaw=yaw, target_imag=mag, cur_cam_yaw=cam), expected)
                self.assertEqual(other.invert(target_iyaw=yaw, target_imag=mag, cur_cam_yaw=cam), expected)
            self.assertEqual(stick._angle_diff(-32768, 32767), 1)


class VisitClockTests(unittest.TestCase):
    @staticmethod
    def game(rom):
        state = SimpleNamespace(level=16, area=1, stars=0, save_flags=0, course_stars=b"\0", rng=0, gt=0,
                                camera_selection_flags=4, pos=(0, 1, 2), action=0, coins=0, transition=0,
                                dialog=-1, time_stop=0)

        def step(pad):
            state.gt += 1
            state.action = state.transition = 0
            vars(state).update(pad)
        return SimpleNamespace(step_game=step), state

    def test_delayed_preempted_and_terminal(self):
        import gate_map
        import seed_census
        import splice_bench
        pads = [dict(level=9), dict(level=6, action=0x20467),  # unchanged death return
                dict(level=9), dict(level=6, stars=1, course_stars=b"\x40", transition=1), {},
                dict(level=7), dict(level=6, stars=2, course_stars=b"\x41", transition=1),
                dict(level=21), dict(level=34, action=0x1909), {}]
        with patch.object(seed_census, "_new_game", self.game):
            bounds = gate_map._visit_bounds("jp", pads)
            self.assertEqual([(b["frame"], b["kind"]) for b in bounds],
                             [(0, "boot"), (5, "castle_actionable"), (7, "course_exit"), (10, "movie_end")])
            self.assertEqual(gate_map.find_seam(bounds, bounds), (1, 1))
            self.assertEqual(gate_map._visit_bounds("jp", pads, 4)[-1]["kind"], "movie_end")
            rows = splice_bench.list_visits("jp", pads)
            self.assertEqual(rows[0]["gained"], {1: 64})
            self.assertEqual(rows[2]["course_level"], 21)
            self.assertEqual(rows[2]["exit_state"]["grand_star_f"], 9)
            self.assertEqual(seed_census.resolve_visit("jp", pads, "V001"), rows[1])
            self.assertIsNone(gate_map.track_splice("jp", pads, bounds, 1, 0)["first_fail"])
            delayed = [*pads[:4], dict(transition=1), *pads[4:]]
            self.assertEqual(gate_map.track_splice("jp", delayed, bounds, 0, 0, slack=0)["first_fail"]["visit"], "V000")
            self.assertEqual(gate_map.track_splice("jp", pads[:-2], bounds, 1, 0)["first_fail"]["visit"], "V002")

    def test_reference_tolerance_and_exit_clock(self):
        import seed_census
        game, state = self.game("us")
        pads = [dict(level=9), dict(level=6, transition=1), {}, dict(level=7)]
        snapshots = (lambda g: vars(state).copy(), lambda g, saved: vars(state).update(saved))
        with patch.object(seed_census, "_snap_api", return_value=snapshots):
            payload = seed_census.reference_payload(game, state, pads, 0, 3, 5)
        self.assertEqual((state.gt, payload["tol"], len(payload["tr"])), (3, 1, 4))
        ref = payload["ref"]
        self.assertEqual(ref["exit_frame"], 2)
        visits.mark_exit(ref, {"kind": "castle_actionable", "frame": 3})
        self.assertEqual(ref["exit_frame"], 3)
        state.transition = 1
        self.assertIsNone(visits.arrival(ref, state, 2, True, None, None))
        state.transition = 0
        self.assertEqual(visits.arrival(ref, state, 3, True, (6, 1), None), 3)

    def test_seed_options_without_replay(self):
        from gate_map import parse_probe_seeds
        for spec, count in (("0", 0), ("32", 32), ("all", 65536), ("list:0,1", 2)):
            self.assertEqual(len(parse_probe_seeds(spec)), count)
        with self.assertRaises(ValueError):
            parse_probe_seeds("-1")


class LocalReviewTests(unittest.TestCase):
    """Synthetic Git objects only. No Rust files, cargo build, reviewer or push required."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cli = Path(venturi_cli.__file__).resolve()
        self.git("init", "-q", "-b", "master")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Test")
        self.git("config", "core.hooksPath", ".git/hooks")
        self.git("commit", "-qm", "baseline", "--allow-empty")
        self.base = self.git("rev-parse", "HEAD")
        self.git("switch", "-qc", "topic")

    def git(self, *args, data=None):
        return subprocess.check_output(["git", *args], input=data, cwd=self.root, text=True).strip()

    def stage(self, path):
        blob = self.git("hash-object", "-w", "--stdin", data="synthetic change\n")
        self.git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}")

    def cli_run(self, *args, code=0):
        result = subprocess.run([sys.executable, "-S", str(self.cli), *args],
                                cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stderr)
        return result.stdout.strip()

    def test_core_and_marketplace_ranges(self):
        self.stage("venturi/objectives/src/search.rs")
        self.git("commit", "-qm", "marketplace")
        success = "PASS: Marketplace-only diff (0 core engine files changed)"
        self.assertEqual(self.cli_run("review-core", "--dry-run"), success)
        for path in review.CORE:
            self.stage(path)
        self.assertEqual(self.cli_run("review-core"), success)
        self.assertIn("sampling.rs", self.cli_run("review-core", "--staged", "--dry-run"))
        self.git("commit", "-qm", "core")
        out = self.cli_run("review-core", "--dry-run", "--reviewer", "claude")
        self.assertIn("False holonomy", out)
        for path in review.CORE:
            self.assertIn(path, out)
        self.assertNotIn("objectives", out)
        self.assertEqual(self.cli_run("review-core", "HEAD"), success)
        # Index-only objects appear as unstaged deletions in this working tree.
        self.assertIn("m64.rs", self.cli_run("review-core", "--working", "--dry-run"))
        self.cli_run("review-core", "not-a-ref", "--dry-run", code=2)

    def test_verdict_bound_to_reviewer_and_digest(self):
        self.stage(review.CORE[0])
        self.git("commit", "-qm", "core")
        args = SimpleNamespace(reviewer="codex", staged=False, working=False, head="HEAD", base=None, dry_run=False)
        real_run = subprocess.run

        def fake_run(cmd, **kwargs):
            if cmd[0] == "git":
                return real_run(cmd, **kwargs)
            self.assertEqual(cmd[:4], ["codex", "exec", "-m", "gpt-6.3-astra"])
            self.assertIn("read-only", cmd)
            prompt = kwargs["input"]
            self.assertIn("+synthetic change", prompt)
            self.assertIn("False monotonicity", prompt)
            output = next((line for line in prompt.splitlines() if line.startswith(verdict + " codex ")), "PASS")
            return SimpleNamespace(returncode=0, stdout="1. a\n2. b\n3. c\n4. d\n" + output)

        with patch.object(subprocess, "run", fake_run), redirect_stdout(io.StringIO()):
            for verdict, code in (("PASS", 0), ("BLOCK", 1)):
                self.assertEqual(review.review(self.root, args), code)
            verdict = "INVALID"
            with self.assertRaises(ValueError):
                review.review(self.root, args)

    def test_hook_preview_install_and_pushed_refs(self):
        hook = self.root / ".git/hooks/pre-push"
        preview = self.cli_run("install-hooks", "--dry-run")
        self.assertIn("cargo test -p venturi --test core_purity -- --test-threads=2", preview)
        self.assertIn("review-core", preview)
        self.assertFalse(hook.exists())
        self.cli_run("install-hooks")
        self.assertTrue(os.access(hook, os.X_OK))
        self.assertIn("already installed", self.cli_run("install-hooks"))
        (self.root / "venturi").mkdir()
        # Record both commands without executing either one.
        for name in ("cargo", "python3"):
            fake = self.root / name
            fake.write_text(f"#!{sys.executable}\nimport sys\nwith open('calls', 'a') as f:\n"
                            "    print(*sys.argv[1:], file=f)\n")
            fake.chmod(0o755)
        self.git("commit", "-qm", "local", "--allow-empty")
        local = self.git("rev-parse", "HEAD")
        self.git("commit", "-qm", "other head", "--allow-empty")
        zero = "0" * len(local)
        refs = (f"(delete) {zero} refs/heads/old {self.base}\n"
                f"refs/heads/topic {local} refs/heads/topic {self.base}\n"
                f"refs/heads/topic {local} refs/heads/new {zero}\n")
        subprocess.run([hook, "origin"], cwd=self.root, text=True, input=refs, check=True,
                       env=dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}"))
        calls = (self.root / "venturi/calls").read_text().splitlines()
        self.assertEqual(calls[1:], [f"tools/venturi_cli.py review-core {self.base} --head {local}"] * 2)
        hook.write_text("owned by someone else")
        self.cli_run("install-hooks", code=2)
        self.assertEqual(hook.read_text(), "owned by someone else")


if __name__ == "__main__":
    unittest.main()
