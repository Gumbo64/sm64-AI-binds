"""Unit tests for JP midgame slack dissection, exact -64f bundler, and splice builder."""
from __future__ import annotations

from pathlib import Path
import struct
import sys
import unittest

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from jp_midgame_dissect import FrameSnap, act_label, first_play_divergences, summarize_side
from jp_midgame_splices import PREFIX_SPECS, build_truecf4_m16_body
from jp_mod64_bundler import (
    HMC_DEAD_SAVED_MOD64,
    JP_PRESL_ITEMS,
    SSL_ALLOWED_SAVED_MOD32,
    SlackItem,
    evaluate_gates,
    find_mod64_bundles,
    hmc_phase_ok,
    ssl_phase_ok,
)
from jp_slack_ledger import Visit


def _snap(
    rel: int,
    frame: int,
    *,
    action: int = 0x04000440,
    pos=(0.0, 0.0, 0.0),
    coins: int = 0,
    stars: int = 0,
    rng: int = 0x0000,
    gt: int = 0,
    cf: int = 4,
    dialog: int = -1,
    time_stop: int = 0,
    pad=(0, 0, 0),
    area: int = 1,
) -> FrameSnap:
    return FrameSnap(
        rel=rel,
        frame=frame,
        level=22,
        area=area,
        action=action,
        pos=pos,
        fvel=0.0,
        yaw=0,
        lakitu_yaw=0,
        coins=coins,
        red_coins=0,
        stars=stars,
        rng=rng,
        gt=gt,
        cf=cf,
        dialog=dialog,
        dialog_state=0,
        time_stop=time_stop,
        pad=pad,
    )


class TestJpMod64Bundler(unittest.TestCase):
    def test_hmc_empirical_51_of_64_window(self) -> None:
        passing = [s for s in range(64) if hmc_phase_ok(s)]
        self.assertEqual(len(passing), 51)
        self.assertEqual(len(HMC_DEAD_SAVED_MOD64), 13)
        # Verified empirical points: 8 passes, 9 fails, 16 passes, 19 passes, 25 fails
        self.assertTrue(hmc_phase_ok(0))
        self.assertTrue(hmc_phase_ok(8))
        self.assertFalse(hmc_phase_ok(9))
        self.assertTrue(hmc_phase_ok(16))
        self.assertTrue(hmc_phase_ok(19))
        self.assertFalse(hmc_phase_ok(25))

    def test_ssl_empirical_20_of_32_window(self) -> None:
        passing = [s for s in range(32) if ssl_phase_ok(s)]
        self.assertEqual(len(passing), 20)
        self.assertEqual(set(passing), set(SSL_ALLOWED_SAVED_MOD32))
        self.assertTrue(ssl_phase_ok(0))
        self.assertTrue(ssl_phase_ok(1))
        self.assertFalse(ssl_phase_ok(2))
        self.assertFalse(ssl_phase_ok(8))
        self.assertFalse(ssl_phase_ok(13))
        self.assertTrue(ssl_phase_ok(14))
        self.assertTrue(ssl_phase_ok(16))
        self.assertTrue(ssl_phase_ok(24))
        self.assertTrue(ssl_phase_ok(56))

    def test_v011_excluded_as_rom_floor(self) -> None:
        visits = {it.visit for it in JP_PRESL_ITEMS}
        self.assertNotIn(11, visits)

    def test_disk_only_has_no_mod64_bundle(self) -> None:
        bundles = find_mod64_bundles(
            target=64,
            allowed_statuses=("verified_on_disk", "selector_trim"),
        )
        self.assertEqual(bundles, [])

    def test_v048_lll100c_enforces_mod8(self) -> None:
        # 4f before V048 (even, but != 0 mod 8) + 60f at V071 must FAIL LLL8_V048
        items = [
            SlackItem("early_m4", 44, 4, "search_target"),
            SlackItem("late_m60", 71, 60, "search_target"),
        ]
        ev = evaluate_gates(items)
        self.assertFalse(ev["all_ok"])
        self.assertTrue(ev["gates"]["LLL8_V043"]["ok"])
        self.assertFalse(ev["gates"]["LLL8_V048"]["ok"])

    def test_single_visit_thi_m64_passes_all_gates(self) -> None:
        thi = next(it for it in JP_PRESL_ITEMS if it.item_id == "v071_thi_100c_m64")
        ev = evaluate_gates([thi], thi_absorbable=False)
        self.assertTrue(ev["all_ok"])
        self.assertEqual(ev["total_saved"], 64)

    def test_one_search_bundles_valid_and_conflict_free(self) -> None:
        bundles = find_mod64_bundles(target=64, thi_absorbable=True)
        self.assertGreater(len(bundles), 0)
        by_id = {it.item_id: it for it in JP_PRESL_ITEMS}
        for b in bundles:
            self.assertEqual(b["total_saved"], 64)
            chosen = [by_id[iid] for iid in b["items"]]
            groups = [it.conflict_group for it in chosen if it.conflict_group is not None]
            self.assertEqual(len(groups), len(set(groups)))
            # Prerequisites respected
            ids = set(b["items"])
            if "v048_lll_extra_m10" in ids:
                self.assertIn("v048_lll_v62b", ids)
            if "v002_003_ccm_extra_m32" in ids:
                self.assertIn("v002_ccm_m31", ids)
            if "sel_v037_rem2" in ids:
                self.assertIn("m16_ddd_hmc", ids)
            ev = evaluate_gates(chosen, thi_absorbable=True)
            self.assertTrue(ev["all_ok"])

    def test_strict_thi_mod4_filter(self) -> None:
        loose = find_mod64_bundles(target=64, thi_absorbable=True)
        strict = find_mod64_bundles(target=64, thi_absorbable=False)
        self.assertGreaterEqual(len(loose), len(strict))
        for b in strict:
            self.assertEqual(b["gates"]["THI4_V071"]["saved_before"] % 4, 0)


class TestJpMidgameDissect(unittest.TestCase):
    def test_act_label(self) -> None:
        self.assertEqual(act_label(0x00001307), "STAR_DANCE_NO_EXIT")
        self.assertEqual(act_label(0xDEADBEEF), "0xdeadbeef")

    def test_summarize_side_counts_dance_dialog_and_cf0(self) -> None:
        # Visit: start=100, load=102, spawn=104, grab=109, end=110 (phases=2,2,5,1)
        visit = Visit(
            index=48,
            stars=(("LLL", 7), ("LLL", 5)),
            phases=(2, 2, 5, 1),
            start=100,
            spawn=104,
            grab=109,
            count=59,
        )
        snaps = [
            _snap(0, 100, gt=100, cf=4),
            _snap(1, 101, gt=101, cf=4),
            _snap(2, 102, gt=102, cf=4, pad=(0x1000, 0, 0)),
            _snap(3, 103, gt=103, cf=4),
            _snap(4, 104, gt=104, cf=4, coins=50),
            _snap(5, 105, gt=105, cf=4, coins=100, stars=1, action=0x00001904),
            _snap(6, 106, gt=106, cf=4, coins=100, stars=1, action=0x00001307, dialog=13, time_stop=66),
            _snap(7, 107, gt=107, cf=4, coins=100, stars=1, action=0x00001307, dialog=13, time_stop=66),
            _snap(8, 108, gt=108, cf=0, coins=100, stars=1, area=2),
            _snap(9, 109, gt=109, cf=4, coins=100, stars=2, action=0x00001904, area=2),
            _snap(10, 110, gt=110, cf=4, coins=100, stars=2, area=2),
        ]
        summary = summarize_side(snaps, visit, {0: 0})
        self.assertEqual(summary["dialog_frames"], 2)
        self.assertEqual(summary["dance_no_exit_frames"], 2)
        self.assertEqual(summary["time_stop_frames"], 2)
        self.assertEqual(summary["cf0_count"], 1)
        self.assertEqual(summary["cf0_first"], 108)
        self.assertEqual(len(summary["star_events"]), 2)
        self.assertEqual(len(summary["area_transitions"]), 1)
        self.assertEqual(summary["area_transitions"][0]["to_area"], 2)
        self.assertEqual(summary["coin_milestones"][100]["rel_spawn"], 1)

    def test_first_play_divergences(self) -> None:
        jv = Visit(11, (("WF", 1),), (0, 0, 3, 0), 10, 10, 13, 13)
        uv = Visit(11, (("WF", 1),), (0, 0, 3, 0), 20, 20, 23, 13)
        jp_s = [
            _snap(0, 10, pos=(0.0, 0.0, 0.0), pad=(0, 10, 0), coins=0),
            _snap(1, 11, pos=(1.0, 0.0, 0.0), pad=(0x8000, 10, 0), coins=1),
            _snap(2, 12, pos=(5.0, 0.0, 0.0), pad=(0, 10, 0), coins=1),
        ]
        us_s = [
            _snap(0, 20, pos=(0.0, 0.0, 0.0), pad=(0, 10, 0), coins=0),
            _snap(1, 21, pos=(1.0, 0.0, 0.0), pad=(0, 10, 0), coins=0),
            _snap(2, 22, pos=(2.0, 0.0, 0.0), pad=(0, 10, 0), coins=1),
        ]
        divs = first_play_divergences(jp_s, jv, us_s, uv)
        self.assertEqual(divs["first_pad_diff"]["rel_spawn"], 1)
        self.assertEqual(divs["first_coin_diff"]["rel_spawn"], 1)
        self.assertEqual(divs["first_pos_diff"]["rel_spawn"], 2)
        self.assertIsNone(divs["first_act_diff"])


class TestJpMidgameSplices(unittest.TestCase):
    def test_build_truecf4_m16_body_length_and_v038_confirm(self) -> None:
        m16 = b"\x01\x02\x03\x04" * 70000
        hl8 = b"\x05\x06\x07\x08" * 70000
        out = build_truecf4_m16_body(m16, hl8)
        self.assertEqual(len(out), len(m16))
        # Prefix before 57861 and suffix from 64129 remain untouched m16 bytes
        self.assertEqual(out[: 4 * 57861], m16[: 4 * 57861])
        self.assertEqual(out[4 * 64129 :], m16[4 * 64129 :])
        # V038 selector starts at 57861 + (58256 - 57874) = 58243, confirm (0x1000) at +32 = 58275
        sel_start = 57861 + (58256 - 57874)
        for i in range(49):
            btn, sx, sy = struct.unpack_from(">Hbb", out, 4 * (sel_start + i))
            expected_btn = 0x1000 if i == 32 else 0
            self.assertEqual((btn, sx, sy), (expected_btn, 0, 0))

    def test_prefix_specs_deltas_consistent(self) -> None:
        self.assertEqual(len(PREFIX_SPECS), 5)
        for spec in PREFIX_SPECS:
            self.assertEqual(spec.expected_first_hit - spec.ref_v136_hit, spec.delta_vs_v136)
            self.assertLess(spec.delta_vs_v136, 0)
            self.assertTrue(spec.filename.endswith("_PREFIX.m64"))


if __name__ == "__main__":
    unittest.main()
