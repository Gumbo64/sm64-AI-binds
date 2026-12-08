"""Deterministic tests for the zero-frame RNG replay tools."""

from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from gpu_matrix import rng_composer as composer
from rng_edits import CAMERA_COOLDOWN, Endpoint, InputEdit, apply_edits
from rng_reorder import (
    Rejected, Visit, _after_progress, _select_act, _trace_visit, _tuned_prefixes,
    selectable_acts, validate_intervals,
)
from tas120_explore.rng_toggles.mine_toggle_bank import camera_probe_allowed, gen_variants, rng_distance, viewer_penalty


N = (0, 0, 0)
SAVE_MASK = (1, bytes(25))
HUB = Endpoint(6, 1, SAVE_MASK, 0, (1.0, 2.0, 3.0))


class ReorderTests(unittest.TestCase):
    def test_retail_jp_clamps_even_if_higher_owned_acts_are_visible(self):
        self.assertEqual(selectable_acts(0b00100101), (2, (1, 2, 3, 6)))
        self.assertEqual(selectable_acts(0b01111111), (6, (1, 2, 3, 4, 5, 6)))
        emu = SimpleNamespace(st=SimpleNamespace(course_stars=b"\0\0\x25"))
        with self.assertRaisesRegex(Rejected, "Act 2 clamp"):
            _select_act(emu, 3, 12, 11, lambda _: self.fail("an illegal act must not step"))

    def test_dynamic_selector_uses_live_cursor_and_confirmation(self):
        state = SimpleNamespace(course_stars=b"\0\0\x05", act_select=True)
        emu = SimpleNamespace(st=state)
        live = {"sSelectableStarIndex": 1, "sActSelectorMenuTimer": 1,
                "sInitSelectedActNum": 2, "sLoadedActNum": 0}
        seen = []

        def step(pad):
            seen.append(pad)
            live["sActSelectorMenuTimer"] += 1
            if pad[1] < -60:
                live["sSelectableStarIndex"] -= 1
            if pad[0] and live["sActSelectorMenuTimer"] > 11:
                state.act_select = False
                live["sLoadedActNum"] = 1

        with patch("rng_reorder._read", side_effect=lambda _, name, __: live[name]):
            _select_act(emu, 1, 12, 11, step)
        self.assertEqual(len(seen), 11)
        self.assertEqual([p[1] for p in seen if p[1]], [-127])
        self.assertEqual(live["sLoadedActNum"], 1)

    def test_contiguous_visits_reject_gaps_and_other_courses(self):
        validate_intervals([Visit("a", 3, 8), Visit("b", 8, 15)], 15)
        with self.assertRaisesRegex(ValueError, "contiguous"):
            validate_intervals([Visit("a", 3, 8), Visit("b", 9, 15)], 15)
        emu = SimpleNamespace(frame=0, st=SimpleNamespace(
            level=6, area=1, save_flags=1, course_stars=bytes(25), stars=0,
            action=0, pos=HUB.pos, time_stop=0, busy=lambda: True))
        def step(_):
            emu.st.level = 22  # LLL, inside a proposed HMC visit
            emu.frame += 1
        emu.step = step
        with patch("rng_reorder._warp", return_value=(0, 0, 0, 0)):
            with self.assertRaisesRegex(Rejected, "left the shared painting"):
                _trace_visit(emu, [N, N], Visit("HMC", 0, 2), 7, (6, 1), 0xC400201)

    def test_visit_progress_applies_only_unowned_course_bits(self):
        masks = bytes([0, 0, 4]) + bytes(22)
        source = SimpleNamespace(start_state=HUB, endpoint=replace(HUB, stars=1, save_mask=(1, masks)))
        reordered = replace(HUB, stars=1, save_mask=(1, bytes([0, 0, 1]) + bytes(22)))
        expected = _after_progress(reordered, source, 12)
        self.assertEqual(expected.stars, 2)
        self.assertEqual(expected.save_mask[1][2], 5)
        with self.assertRaisesRegex(Rejected, "distinct new stars"):
            _after_progress(expected, source, 12)

    def test_endpoint_requires_exact_position_frames_area_and_mask(self):
        self.assertTrue(HUB.matches(HUB))
        self.assertFalse(HUB.matches(HUB, delta_frames=1))
        shifted = replace(HUB, pos=(1.001, 2.0, 3.0))
        self.assertFalse(HUB.matches(shifted))
        self.assertTrue(HUB.matches(shifted, tolerance=1.0))
        self.assertFalse(HUB.matches(replace(HUB, area=2), tolerance=1.0))
        self.assertFalse(HUB.matches(replace(HUB, save_mask=(1, b"\x01" + bytes(24)))))


class ToggleTests(unittest.TestCase):
    def test_rng_cycle_matches_retail_deterministic_vector(self):
        self.assertEqual(composer.RNG_CYCLE_LEN, 65114)
        self.assertEqual(composer.RNG_FROM_INDEX[:5], (0, 0xE074, 0xDA4A, 0xC576, 0x452F))
        self.assertEqual(rng_distance(0x452F, 0xE074), 65111)

    def test_camera_probe_requires_snow_dance_and_quiet_surroundings(self):
        pads = [N] * 80
        for level in (5, 10):
            self.assertTrue(camera_probe_allowed(level, 1, 0x1302, pads, 40))
            self.assertFalse(camera_probe_allowed(level, 2, 0x1302, pads, 40))
            self.assertFalse(camera_probe_allowed(level, 1, 0x1320, pads, 40))
        self.assertFalse(camera_probe_allowed(12, 1, 0x1302, pads, 40))
        pads[40 - CAMERA_COOLDOWN + 1] = (1, 0, 0)
        self.assertFalse(camera_probe_allowed(5, 1, 0x1302, pads, 40))
        clean = gen_variants(N, N, include_delay=False)
        snow = gen_variants(N, N, include_delay=False, camera=True)
        self.assertEqual([v[4][0][0] for v in snow if v[1] == "cam_toggle"], [2, 1, 16])
        self.assertTrue(all(v[1] != "cam_toggle" for v in clean))
        self.assertLess(viewer_penalty("stick_wiggle"), viewer_penalty("cam_toggle"))

    def test_edit_placement_rejects_stale_inputs_overlap_and_camera_spam(self):
        pads = [N] * 90
        tap = InputEdit(110, 1, ((2, 0, 0),), (N,), True, 1000)
        counter_tap = replace(tap, frame=139, pads=((1, 0, 0),))
        stick = InputEdit(115, 1, ((0, 20, 0),), (N,))
        self.assertEqual(apply_edits(pads, 100, [tap, stick])[15], (0, 20, 0))
        with self.assertRaisesRegex(ValueError, "cooldown"):
            apply_edits(pads, 100, [tap, counter_tap])
        self.assertEqual(len(apply_edits(pads, 100, [tap, replace(counter_tap, frame=140)])), 90)
        with self.assertRaisesRegex(ValueError, "baseline"):
            apply_edits(pads, 100, [replace(stick, base_pads=((0, 10, 0),))])
        with self.assertRaisesRegex(ValueError, "overlapping"):
            apply_edits(pads, 100, [stick, stick])
        with self.assertRaisesRegex(ValueError, "unlabelled"):
            apply_edits(pads, 100, [replace(tap, camera=False)])
        with self.assertRaisesRegex(ValueError, "cooldown"):
            apply_edits(pads[:12], 100, [tap], [(1, 0, 0)])

    def test_bank_options_cannot_escape_scope(self):
        options = [
            {"delta_rng": 10, "start_frame": 3, "replace_len": 1, "new_pads": [[0, 5, 0]]},
            {"delta_rng": 20, "start_frame": 12, "replace_len": 2, "new_pads": [[0, 7, 0]] * 2},
            {"delta_rng": 30, "start_frame": 10, "replace_len": 1, "new_pads": [[0, 7, 0]]},
        ]
        with TemporaryDirectory() as directory:
            bank = Path(directory) / "bank.json"
            bank.write_text(json.dumps({"sites": [{"frame": 10, "options": options}]}))
            sites, _ = composer.load_toggle_bank(bank, min_frame=5, max_edit_frame=13)
        self.assertEqual([o.delta_rng for o in sites[0].options], [0, 30])

    def test_reorder_consumes_exact_hits_from_a_scoped_bank(self):
        option = composer.ToggleOption("stick", 0, 10, 3, 1, [(0, 5, 0)],
                                       base_pads=(N,))
        site = composer.ToggleSite("s", -1, 3, "stick_wiggle", [None, option])
        args = SimpleNamespace(lookback=5, step=4, workers=1, samples=10)
        with TemporaryDirectory() as directory, \
             patch("rng_reorder._movie"), patch("rng_reorder.mine_bank") as mine, \
             patch("rng_reorder.load_toggle_bank", return_value=([site], {})), \
             patch("rng_reorder.compose_live_checkpointed", return_value={
                 "exact_hits": [{"choices": {"s": 1}}],
                 "nearest_proposals": [{"choices": {}}],
             }) as compose:
            choices = list(_tuned_prefixes(Path(directory), b"", [N] * 6, 3, {42, 73}, args, None))
        self.assertEqual(mine.call_args.args[2:4], (6, 3))
        self.assertEqual(compose.call_args.kwargs["min_frame"], 3)
        self.assertEqual(compose.call_args.args[2], {42, 73})
        self.assertEqual(len(choices), 1)
        self.assertEqual(choices[0][0][3], (0, 5, 0))

    def test_checkpointed_pairs_and_triples_use_live_rng_and_endpoint(self):
        # A and B give +1 individually; together they give +3 from the live
        # game. C simulates an RNG-compatible but incorrect endpoint area.
        n = list(composer.RNG_FROM_INDEX[:5])
        sites = []
        for frame in range(3):
            options = [composer.ToggleOption("base", 0, 0),
                       composer.ToggleOption("stick", 0, 1, frame, 1, [(0, 5, 0)])]
            sites.append(composer.ToggleSite(str(frame), -1, frame, "stick_wiggle", options))

        class Game:
            def __init__(self):
                self.level, self.area, self.save_flags, self.course_stars = 6, 1, *SAVE_MASK
                self.pos, self.stars, self.rng, self.gt, self.ttc_speed = HUB.pos, 0, 0, 0, 0

            def step_game(self, pad):
                if pad[1]:
                    if self.gt == 2:
                        self.area = 2
                    self.rng = n[3] if self.rng else n[1]
                self.gt += 1

            def refresh_base(self):
                pass

        def restore(_, game, __):
            game.__init__()

        gen = SimpleNamespace(create_game=Game)
        bindings = SimpleNamespace(from_file=lambda _: gen)
        jc = SimpleNamespace(JP_ROM="mock", JP="mock", FastState=lambda game, _: game,
                             tuples_to_pads=list, restore_mutable=restore)
        items = composer._candidate_edits(sites, [N] * 3, 0, [], 8)
        with patch.object(composer, "_core", return_value=(jc, bindings)):
            results = composer._compose_worker_eval(
                ("jp", None, HUB, {n[3], n[4]}, 1.0, 0, [N] * 3, [], items))
        hits = [result for result in results if result["hit_target"]]
        self.assertEqual([result["choices"] for result in hits], [{"0": 1, "1": 1}])
        triple = next(result for result in results if result["n_flips"] == 3)
        self.assertFalse(triple["endpoint_preserved"])
        self.assertEqual(triple["end_rng"], n[3])
        self.assertTrue(any(result["endpoint_preserved"] and not result["hit_target"] for result in results))
        self.assertFalse(composer.assess_endpoint(HUB, HUB, 1, n[3], {n[3]}, 1.0)["hit_target"])


if __name__ == "__main__":
    unittest.main()
