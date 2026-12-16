import ctypes
import io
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


if __name__ == "__main__":
    unittest.main()
