import hashlib
import json
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from pathlib import Path

import vi_composite_mine as miner


class CompositeTest(unittest.TestCase):
    def setUp(self):
        self.raw = bytes(1024 + 4 * 6)
        rows = [dict(visit=str(i), course=c, start_frame=i, end_frame=i + 1,
                     dur_frames=1, dur_vis=10 + i, lag_vis=-1)
                for i, c in enumerate(["DDD", "SSL", "JRB", "BBH", "SL", "CCM"])]
        self.cache = dict(sha256=hashlib.sha256(self.raw).hexdigest(), deterministic=True,
                          lead_polls=1, rom="jp", boot_vis=128, visits=rows,
                          total_frames=6, total_vis=75)
        self.score = dict(self.cache, fresh_eeprom=True, randomize_interrupt=False,
                          gt_alignment_ok=True, visits=[dict(v) for v in rows])
        self.visits = miner.validate(self.cache, self.raw)

    def test_rank_recomputes_and_excludes_only_snow(self):
        self.assertEqual([v["lag_vis"] for v in miner.rank(self.cache)], [11, 10, 9, 8])

    def test_cache_binding_and_partition(self):
        with self.assertRaises(ValueError):
            miner.validate(self.cache, bytes(1047) + b"x")
        self.visits["2"]["start_frame"] = 1
        with self.assertRaises(ValueError):
            miner.validate(self.cache, self.raw)

    def test_reject_snow_before_conversion(self):
        with patch.object(miner.lag, "wasm_candidates") as camera:
            with self.assertRaises(ValueError):
                miner.compose(None, "jp", self.visits, [], ["4:4:C_UP"], None)
            camera.assert_not_called()

    def test_donor(self):
        pads = [(0, 0, 0)] * 6
        donor = [(0, 127, 0)] * 4 + pads[4:]
        with patch.object(miner.skip, "_load_pads", return_value=(None, donor)):
            def compose():
                return miner.compose(None, "jp", self.visits, pads, [], Path("donor"))
            self.assertEqual(set(compose()), set("0123"))
            donor[4] = (0, 0, 1)
            with self.assertRaises(ValueError):
                compose()
            donor[4] = pads[4]
            donor[0] = (16, 0, 0)
            with self.assertRaises(ValueError):
                compose()

    def test_signed_zero_and_state_fields(self):
        fp = bytes(208)
        for i in (12, 63, 75, 170, 196, 198, 206):
            changed = bytearray(fp)
            changed[i] = 128
            self.assertNotEqual(miner.gameplay(fp), miner.gameplay(changed))

    def test_guard_scores(self):
        for key in ("deterministic", "gt_alignment_ok", "fresh_eeprom", "randomize_interrupt"):
            with self.assertRaises(ValueError):
                miner.deltas(self.cache, dict(self.score, **{key: not self.score[key]}), ["0"])
        with self.assertRaises(ValueError):
            miner.deltas(self.cache, dict(self.score, total_vis=74), ["0"])
        with self.assertRaises(ValueError):
            miner.deltas(self.cache, self.score, ["4"])

    def test_attribution(self):
        self.score["visits"][0]["dur_vis"] -= 2
        self.score["visits"][1]["dur_vis"] += 1
        self.score["total_vis"] -= 1
        self.assertEqual(miner.deltas(self.cache, self.score, "0123"),
                         {"0": -2, "1": 1, "2": 0, "3": 0})
        with self.assertRaisesRegex(ValueError, "unedited"):
            miner.deltas(self.cache, self.score, "023")

    def test_hotspots(self):
        cache = dict(self.cache, lag=dict(enc="gap", default=2, f=[6, 1, 2, 5, 2], d=[3, 4, 40, 3, 3]))
        for i, v in enumerate(cache["visits"]):
            v.update(start_frame=10*i, end_frame=10*i+10)
        self.assertEqual([(n, v["visit"], f) for n, v, f in miner.hotspots(cache, 4)],
                         [(2, "0", 3), (1, "1", 12)])

    def test_clear_keeps_other_inputs(self):
        for i, v in enumerate(self.visits.values()):
            v.update(start_frame=4*i, end_frame=4*i+4)
        pads = [(0x8006, 17, -3)] * 24
        taps = [f"{i}:{4*i+1}:-C_DOWN" for i in range(4)]
        edits = miner.compose(None, "jp", self.visits, pads, taps, None)
        for part in edits.values():
            self.assertEqual(part, [pads[0], (0x8002, 17, -3), pads[0], pads[0]])

    def test_live_mode_and_level(self):
        def fp(level, cf):
            return bytes(202) + struct.pack("<hhH", level, 1, cf)
        ok = fp(9, 5)
        miner.check_edits({"fp": [ok, ok]}, [0, 0], [0, 1])
        for bad in (fp(5, 4), fp(10, 4), fp(9, 1)):
            for frames in ([bad, ok], [ok, bad]):
                with self.assertRaises(ValueError):
                    miner.check_edits({"fp": frames}, [0, 0], [0, 1])

    def test_menu_window(self):
        v = dict(course="THI", start_frame=2, end_frame=24)
        pads = [(i, 0, 0) for i in range(24)]
        for back in (3, 4):
            patch = miner.menu_patch(pads, v, 9, 21, back)
            self.assertEqual([p[0] for p in patch], list(range(2, 24)))
            self.assertEqual([p[0] for p in patch if p[2] == -127], [9-back, 11-back])
            self.assertEqual(patch[7][2], 0)
            self.assertEqual(patch[14][1], 127)
        with self.assertRaises(ValueError):
            miner.menu_patch(pads, v, 9, 26, 3)

    def test_rescore_subset_before_writing(self):
        first = dict(self.score, total_vis=74, visits=[dict(v) for v in self.score["visits"]])
        first["visits"][1]["dur_vis"] -= 2
        first["visits"][2]["dur_vis"] += 1
        second = dict(self.score, total_vis=73)
        second["visits"][1]["dur_vis"] -= 2
        edits = {vid: [(0, 127, 0)] for vid in "1234"}
        # Four non-snow visits after boot for this mock.
        self.visits["4"]["course"] = second["visits"][4]["course"] = first["visits"][4]["course"] = "RR"
        replay = dict(events=[], fp=[bytes(206) + bytes([4, 0])] * 6, end=dict(cf=4, stars=120))
        with tempfile.TemporaryDirectory() as tmp:
            movie = Path(tmp) / "base.m64"
            movie.write_bytes(self.raw)
            args = SimpleNamespace(movie=movie, out=Path(tmp) / "win.m64", auto=None,
                                   tap=[], donor=None, menu=[])
            with (patch("builtins.print"), patch.object(miner, "verify", return_value=6),
                  patch.object(miner, "compose", return_value=edits),
                  patch.object(miner, "measure", side_effect=[first, second]) as measure,
                  patch.object(miner.skip, "_load_pads", return_value=(bytes(1024), [(0, 0, 0)]*6)),
                  patch.object(miner.skip, "replay", return_value=replay)):
                miner.mine(args, self.cache)
            self.assertEqual(measure.call_count, 2)
            self.assertEqual(json.loads(args.out.with_suffix(".json").read_text())["delta_vis"], {"1": -2})
            self.assertEqual(args.out.read_bytes()[1024:], bytes(6) + bytes([127]) + bytes(17))

    def test_boot(self):
        data = bytearray(self.raw)
        struct.pack_into("<I", data, 12, 12)
        struct.pack_into("<I", data, 24, 6)
        data[1024] = 16
        twin = miner.twin(data)
        self.assertEqual(struct.unpack_from("<I", twin, 12)[0], 14)
        self.assertEqual(struct.unpack_from("<I", twin, 24)[0], 7)
        self.assertEqual(twin[1024:], bytes(4) + data[1024:])


if __name__ == "__main__":
    unittest.main()
