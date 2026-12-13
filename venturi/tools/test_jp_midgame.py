"""Unit tests for jp_midgame_dissect, jp_mod64_bundler, and jp_midgame_splices."""
from __future__ import annotations

from pathlib import Path
import struct
import sys
import unittest

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from jp_midgame_dissect import FrameSnap, act_label, first_play_divergences, summarize_side
from jp_midgame_splices import SPECS, SpliceSpec, build_movie_bytes
from jp_mod64_bundler import (
    JP_PRESL_ITEMS,
    SlackItem,
    evaluate_gates,
    find_mod64_bundles,
    ssl_phase_ok,
)
from jp_slack_ledger import Visit


def _make_snap(
    rel: int,
    frame: int,
    *,
    action: int = 0x04000440,
    pos=(0.0, 0.0, 0.0),
    coins: int = 0,
    stars: int = 0,
    dialog: int = -1,
    time_stop: int = 0,
    cf: int = 4,
    pad=(0, 0, 0),
    area: int = 1,
    lakitu_yaw: int = 0,
) -> FrameSnap:
    return FrameSnap(
        rel=rel,
        frame=frame,
        level=22,
        area=area,
        action=action,
        pos=pos,
        fvel=32.0,
        yaw=0,
        lakitu_yaw=lakitu_yaw,
        coins=coins,
        red_coins=0,
        stars=stars,
        rng=0x1234,
        gt=frame,
        cf=cf,
        dialog=dialog,
        dialog_state=0,
        time_stop=time_stop,
        pad=pad,
    )


class TestMidgameDissect(unittest.TestCase):
    def test_act_label_known_and_hex(self):
        self.assertEqual(act_label(0x00001307), "STAR_DANCE_NO_EXIT")
        self.assertEqual(act_label(0x00001904), "FALL_AFTER_STAR_GRAB")
        self.assertEqual(act_label(0x20001306), "0x20001306")

    def test_summarize_side_and_divergences(self):
        v = Visit(
            index=48,
            stars=(("LLL", 7), ("LLL", 5)),
            phases=(2, 2, 6, 1),
            start=100,
            spawn=104,
            grab=110,
            count=59,
        )
        jp_snaps = [
            _make_snap(0, 100, stars=57),
            _make_snap(1, 101, stars=57),
            _make_snap(2, 102, stars=57),
            _make_snap(3, 103, stars=57, pad=(0x8000, 0, 0)),
            _make_snap(4, 104, stars=57, coins=10, pos=(1.0, 0.0, 0.0)),
            _make_snap(5, 105, stars=57, coins=100, pos=(2.0, 0.0, 0.0), pad=(0, 10, 20)),
            _make_snap(6, 106, stars=58, coins=100, action=0x00001307, dialog=13, time_stop=66),
            _make_snap(7, 107, stars=58, coins=100, action=0x00001307, dialog=13, time_stop=66),
            _make_snap(8, 108, stars=58, coins=100, area=2),
            _make_snap(9, 109, stars=58, coins=100, area=2),
            _make_snap(10, 110, stars=59, coins=100, area=2, action=0x00001904),
            _make_snap(11, 111, stars=59, coins=100, area=2),
        ]
        us_snaps = [
            _make_snap(0, 100, stars=57),
            _make_snap(1, 101, stars=57),
            _make_snap(2, 102, stars=57),
            _make_snap(3, 103, stars=57, pad=(0x8000, 0, 0)),
            _make_snap(4, 104, stars=57, coins=10, pos=(1.0, 0.0, 0.0)),
            _make_snap(5, 105, stars=57, coins=100, pos=(3.5, 0.0, 0.0), pad=(0, 15, 20)),
            _make_snap(6, 106, stars=58, coins=100, action=0x00001307, dialog=13, time_stop=66),
            _make_snap(7, 107, stars=58, coins=100, area=2),
            _make_snap(8, 108, stars=58, coins=100, area=2),
            _make_snap(9, 109, stars=58, coins=100, area=2),
            _make_snap(10, 110, stars=59, coins=100, area=2, action=0x00001904),
            _make_snap(11, 111, stars=59, coins=100, area=2),
        ]
        summary = summarize_side(jp_snaps, v, {0x1234: 42})
        self.assertEqual(summary["dialog_frames"], 2)
        self.assertEqual(summary["dance_no_exit_frames"], 2)
        self.assertEqual(summary["time_stop_frames"], 2)
        self.assertEqual(summary["cf0_count"], 0)
        self.assertEqual(len(summary["star_events"]), 2)
        self.assertEqual(summary["star_events"][0]["rel_spawn"], 2)
        self.assertEqual(summary["area_transitions"][0]["to_area"], 2)

        divs = first_play_divergences(jp_snaps, v, us_snaps, v)
        self.assertEqual(divs["first_pad_diff"]["rel_spawn"], 1)
        self.assertEqual(divs["first_pos_diff"]["rel_spawn"], 1)
        self.assertEqual(divs["first_act_diff"]["rel_spawn"], 3)


class TestMod64Bundler(unittest.TestCase):
    def test_ssl_phase_window_exact_20_of_32(self):
        passing = [saved for saved in range(32) if ssl_phase_ok(saved)]
        self.assertEqual(len(passing), 20)
        # Empirically verified on JP v136: 0, 16, 24 pass; 8 fails
        self.assertTrue(ssl_phase_ok(0))
        self.assertTrue(ssl_phase_ok(16))
        self.assertTrue(ssl_phase_ok(24))
        self.assertFalse(ssl_phase_ok(8))
        self.assertTrue(ssl_phase_ok(56))
        self.assertTrue(ssl_phase_ok(64))

    def test_evaluate_gates_passes_exact_64(self):
        chosen = [
            SlackItem("a", 37, 16, "verified_on_disk"),
            SlackItem("b", 48, 8, "verified_on_disk"),
            SlackItem("c", 2, 31, "verified_on_disk"),
            SlackItem("d", 19, 9, "search_target"),
        ]
        ev = evaluate_gates(chosen, thi_absorbable=False)
        self.assertTrue(ev["all_ok"])
        self.assertEqual(ev["total_saved"], 64)
        self.assertEqual(ev["gates"]["LLL8_V043"]["saved_before"], 56)
        self.assertEqual(ev["gates"]["SSL32_V052"]["saved_before"], 64)

    def test_evaluate_gates_rejects_bad_lll_mod8(self):
        chosen = [
            SlackItem("a", 2, 31, "verified_on_disk"),
            SlackItem("b", 74, 33, "search_target"),
        ]
        ev = evaluate_gates(chosen)
        self.assertFalse(ev["all_ok"])
        self.assertFalse(ev["gates"]["LLL8_V043"]["ok"])

    def test_find_mod64_bundles_disk_only_with_pad(self):
        bundles = find_mod64_bundles(
            items=JP_PRESL_ITEMS,
            target=64,
            allowed_statuses=("verified_on_disk", "selector_trim"),
            thi_absorbable=False,
            max_pad=8,
        )
        self.assertGreaterEqual(len(bundles), 1)
        top = bundles[0]
        self.assertEqual(top["search_items"], 0)
        self.assertEqual(top["total_saved"], 64)
        # No duplicate item tuples
        keys = [tuple(b["items"]) for b in bundles]
        self.assertEqual(len(keys), len(set(keys)))

    def test_find_mod64_bundles_conflict_and_prereq(self):
        bundles = find_mod64_bundles(items=JP_PRESL_ITEMS, target=64, max_pad=0)
        for b in bundles:
            ids = set(b["items"])
            # ccm_m31 conflicts with sel_v002/v004/v006
            if "v002_ccm_m31" in ids:
                self.assertFalse(ids & {"sel_v002_m9", "sel_v004_m4", "sel_v006_m8"})
            if "v048_lll_extra_m10" in ids:
                self.assertIn("v048_lll_v62b", ids)
            if "sel_v037_rem2" in ids:
                self.assertIn("m16_ddd_hmc", ids)


class TestMidgameSplices(unittest.TestCase):
    def test_build_movie_bytes_updates_header_and_slices(self):
        hdr = bytearray(1024)
        hdr[:4] = b"M64\x1a"
        a_pads = b"".join(struct.pack(">Hbb", i, 1, 2) for i in range(20))
        b_pads = b"".join(struct.pack(">Hbb", 100 + i, -1, -2) for i in range(10))
        loaded = {"a": bytes(hdr) + a_pads, "b": bytes(hdr) + b_pads}
        spec = SpliceSpec(
            name="tiny",
            out_filename="tiny.m64",
            header_source="a",
            segments=(("a", 0, 5), ("b", 2, 7), ("a", 12, None)),
            expect_stars=1,
            expected_first_hit=10,
            wr_first_hit=12,
            cf_check_from=0,
            description="unit test",
        )
        out = build_movie_bytes(spec, loaded)
        # 5 + 5 + 8 = 18 frames
        self.assertEqual(len(out), 1024 + 18 * 4)
        vi_cnt = struct.unpack_from("<I", out, 12)[0]
        smp_cnt = struct.unpack_from("<I", out, 24)[0]
        self.assertEqual(smp_cnt, 18)
        self.assertEqual(vi_cnt, 36)
        self.assertEqual(out[1024 + 5 * 4 : 1024 + 6 * 4], struct.pack(">Hbb", 102, -1, -2))
        self.assertEqual(spec.saved_frames, 2)

    def test_production_specs_sanity(self):
        self.assertEqual(SPECS["m29_93star"].saved_frames, 29)
        self.assertEqual(SPECS["m24_lll8_62star"].saved_frames, 24)
        self.assertEqual(SPECS["m8_lll8_62star"].saved_frames, 8)


if __name__ == "__main__":
    unittest.main()
