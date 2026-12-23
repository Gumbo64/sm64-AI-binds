"""Tests for tools/publish_viewer.py role resolution (`venturi_cli.py publish`).

Partial-flag publishes (e.g. only `--us-vi`) must keep every unspecified role at the run currently
published in runs_manifest.json (path + sha256), never fall back to the hardcoded DEFAULTS.
No emulator / ROM needed: only fake .m64 bytes in a temp dir.
"""
import argparse
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

THIS = os.path.dirname(os.path.abspath(__file__))
if THIS not in sys.path:
    sys.path.insert(0, THIS)

import publish_viewer as pv  # noqa: E402


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


class PartialPublishPreservesRoles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.venturi = root / "venturi"
        self.replays = root / "viewer" / "public" / "replays"
        (self.venturi / "runs").mkdir(parents=True)
        (self.replays / "obrrt2").mkdir(parents=True)
        self.manifest = self.replays / "runs_manifest.json"

        def mk(path: Path, data: bytes) -> Path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            return path

        self.us_pub = mk(self.venturi / "runs" / "us_published.m64", b"US-PUBLISHED")
        self.jp_pub = mk(self.venturi / "runs" / "jp_published.m64", b"JP-PUBLISHED")
        self.us_new = mk(root / "us_new_vi.m64", b"US-NEW-VI")
        self.us_default = mk(root / "us_v88_vi_267189.m64", b"US-STALE-DEFAULT")
        self.jp_default = mk(root / "jp_default.m64", b"JP-STALE-DEFAULT")
        self.ref = mk(root / "ref.m64", b"REF")
        # Hosted copy of the JP run (the source file was since overwritten in place, e.g. master_live).
        self.jp_hosted = mk(self.replays / "obrrt2" / "jp120-live.m64", b"JP-PUBLISHED")
        self.manifest.write_text(json.dumps({
            "matrix": {"us": {"frames": "us_vi", "vi": "us_vi"}, "jp": {"frames": "jp_vi", "vi": "jp_vi"}},
            "runs": [
                {"id": "us_vi", "rom": "us", "roles": ["frames", "vi"], "sha256": _sha(self.us_pub),
                 "source": os.path.relpath(self.us_pub, self.venturi), "file": "obrrt2/missing.m64"},
                {"id": "jp_vi", "rom": "jp", "roles": ["frames", "vi"], "sha256": _sha(self.jp_pub),
                 "source": os.path.relpath(self.jp_pub, self.venturi), "file": "obrrt2/jp120-live.m64"},
            ],
        }), encoding="utf-8")
        defaults = {"us_frames": self.us_default, "us_vi": self.us_default,
                    "jp_frames": self.jp_default, "jp_vi": self.jp_default}
        ref = {**pv.REFERENCE, "path": self.ref}
        for patch in (mock.patch.object(pv, "VENTURI", self.venturi), mock.patch.object(pv, "MANIFEST", self.manifest),
                      mock.patch.object(pv, "DEFAULTS", defaults), mock.patch.object(pv, "REFERENCE", ref)):
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def args(**kw):
        return argparse.Namespace(**{r: kw.get(r) for r in pv.ROLE_ORDER})

    def test_optional_console_is_preserved_after_first_publish(self):
        parser = argparse.ArgumentParser()
        pv.add_publish_args(parser)
        self.assertNotIn("console", pv.resolve_runs(parser.parse_args([]))[1]["us"])
        args = parser.parse_args(["--us-console", str(self.us_new), "--no-commit", "--no-push"])
        runs, matrix, aliases = pv.resolve_runs(args)
        self.assertEqual(matrix["us"]["console"], "us_console")
        self.assertNotIn("console", matrix["jp"])
        self.assertEqual(runs["us_console"]["roles"], ["console"])
        self.assertEqual(aliases["us_frames"], "us_vi")
        self.assertIn(("us_console", "us_7310m"), pv.pair_list(runs))
        doc = json.loads(self.manifest.read_text())
        doc["matrix"] = matrix
        doc["runs"].append({"id": "us_console", "source": str(self.us_new), "sha256": _sha(self.us_new)})
        self.manifest.write_text(json.dumps(doc))
        again, _, _ = pv.resolve_runs(self.args(jp_frames=str(self.jp_pub)))
        self.assertEqual(again["us_console"]["path"], self.us_new)
        self.us_new.write_bytes(b"changed since publication")
        with self.assertRaises(pv.PublishError):
            pv.resolve_runs(self.args())

    def test_console_requires_a_full_camera_audit(self):
        runs, matrix, _ = pv.resolve_runs(self.args(us_console=str(self.us_new)))
        runs["us_console"]["verify"] = {"cf": 4}
        failure = {"pass": False, "checks": {"stars": True, "visits": False},
                   "mismatched_visits": ["V029"], "mismatched_stars": []}
        with mock.patch("fixed_cam_audit.audit", return_value=failure) as audit:
            with self.assertRaisesRegex(pv.PublishError, "V029"):
                pv.verify_console(runs, matrix)
        audit.assert_called_once_with(self.ref, self.us_new)

    def test_recut_cached_visits_preserves_sparse_costs_and_half_open_edges(self):
        doc = dict(total_frames=6, total_vis=18, total_lag_vis=6,
                   lag=dict(enc="gap", default=2, f=[0, 2, 3], d=[3, 5, 4]))
        bounds = [dict(idx=i, visit_id=f"V{i:03}", start_f=a, end_f=b, course="DDD",
                       is_100c=False, stars_in=i, stars_out=i + 1)
                  for i, (a, b) in enumerate([(0, 2), (2, 6)])]
        rows = pv.regroup_vi(doc, bounds)
        self.assertEqual([(v["dur_vis"], v["lag_vis"]) for v in rows], [(5, 1), (13, 5)])
        with self.assertRaises(pv.PublishError):
            pv.regroup_vi({**doc, "total_vis": 19}, bounds)
        with self.assertRaises(pv.PublishError):
            pv.regroup_vi(doc, bounds[:1])

    def test_incomplete_or_nondeterministic_vi_scores_rejected(self):
        valid = dict(deterministic=True, lead_polls=1, fresh_eeprom=True, gt_alignment_ok=True)
        for field in valid:
            with self.subTest(field=field), self.assertRaises(pv.PublishError):
                pv.compact_vi({"id": "us_console"}, {"doc": {**valid, field: False}})
        with self.assertRaises(pv.PublishError):
            pv.compact_vi({"id": "us_console"}, {"doc": {}})

    def test_vi_cache_miss_after_camera_replay_uses_fresh_workers(self):
        run = dict(id="us_console", path=self.us_new, rom="us", sha256=_sha(self.us_new))
        result = {"elapsed_s": 1}
        compact = {"lag": {"f": []}, "total_vis": 200, "total_lag_vis": 0}
        with mock.patch.object(pv, "DELTA", self.venturi), mock.patch.object(pv, "log"), \
                mock.patch.object(pv, "find_vi_sidecar", return_value=None), \
                mock.patch.object(pv, "compact_vi", return_value=compact), \
                mock.patch.object(pv, "align_vi_cache"), \
                mock.patch.object(pv, "ProcessPoolExecutor") as pool:
            worker = pool.return_value.__enter__.return_value
            worker.submit.return_value.result.return_value = result
            pv.ensure_vi({"us_console": run}, dry=False)
        self.assertEqual(pool.call_args.kwargs["mp_context"].get_start_method(), "spawn")
        self.assertEqual(run["vi"], compact)

    def test_console_manifest_table_and_links(self):
        runs, matrix, aliases = pv.resolve_runs(self.args(us_console=str(self.us_new)))
        stamp = "2026-12-20T10:00:00Z"
        for rid, run in runs.items():
            frames = 1000 if rid == "us_7310m" else 980
            run.update(verify=dict(cf=4, frames=frames, inputs=frames + 5, star_120_frame=900,
                                   grand_star_frame=frames - 1),
                       vi=dict(total_vis=frames * 2), file=f"obrrt2/{rid}.m64", timestamp=stamp)
            pv.run_labels(run, matrix)
        runs["us_console"]["fixed_cam"] = {"fixed_frames": 1234}
        doc = pv.build_manifest(runs, matrix, aliases, [], [])
        self.assertEqual(doc["matrix"]["us"]["console"], "us_console")
        by_id = {r["id"]: r for r in doc["runs"]}
        self.assertEqual(by_id["us_console"]["track"], "console")
        self.assertTrue(by_id["us_console"]["cf_safe"])
        self.assertFalse(by_id["us_vi"]["cf_safe"])
        block = pv.readme_block(runs, matrix, stamp)
        header, _, us, jp = [line for line in block.splitlines() if line.startswith("|")]
        self.assertIn("| Console-Safe Fixed-Cam (vs. US 7310M) |", header)
        self.assertTrue(jp.endswith("| — |"))
        cell = us.split("|")[-2]
        for token in ("980f", "-20f", "1,960 VIs", "-40 VIs", "us_console.m64&version=us",
                      "?compare=us_console,us_7310m&metric=frames"):
            self.assertIn(token, cell)
        self.assertIn("Emulator (Mario-Cam cf=0x4)", block)
        self.assertIn("Console-Safe Fixed-Cam (matches 7310M cf&4)", block)
        self.assertNotIn("Console/VI-Safe", block)
        self.assertEqual(block.count("replays/obrrt2/us_console.m64)"), 1)

    def test_only_us_vi_keeps_published_us_frames_and_jp(self):
        runs, matrix, _ = pv.resolve_runs(self.args(us_vi=str(self.us_new)))
        by_track = {(r["rom"], t): r for r in runs.values() for t in r["roles"]}
        self.assertEqual(by_track[("us", "vi")]["path"], self.us_new.resolve())
        self.assertEqual(by_track[("us", "frames")]["path"], self.us_pub.resolve())
        self.assertEqual(by_track[("us", "frames")]["sha256"], _sha(self.us_pub))
        self.assertEqual(by_track[("jp", "vi")]["sha256"], _sha(self.jp_pub))
        self.assertEqual(by_track[("jp", "frames")]["sha256"], _sha(self.jp_pub))
        shas = {r["sha256"] for r in runs.values()}
        self.assertNotIn(_sha(self.us_default), shas)
        self.assertNotIn(_sha(self.jp_default), shas)
        self.assertEqual(matrix["us"]["vi"], "us_vi")
        self.assertEqual(matrix["us"]["frames"], "us_frames")

    def test_overwritten_source_falls_back_to_hosted_copy_by_sha(self):
        self.jp_pub.write_bytes(b"JP-MASTER-LIVE-MOVED-ON")
        self.assertEqual(pv.published_role_path("jp_vi", self.manifest), self.jp_hosted.resolve())

    def test_missing_published_bytes_is_an_error_not_a_default(self):
        self.us_pub.unlink()
        with self.assertRaises(pv.PublishError):
            pv.resolve_runs(self.args(jp_vi=str(self.jp_pub)))

    def test_no_manifest_uses_defaults(self):
        self.manifest.unlink()
        runs, _, _ = pv.resolve_runs(self.args())
        self.assertEqual({r["sha256"] for r in runs.values() if r["id"] != pv.REFERENCE["id"]},
                         {_sha(self.us_default), _sha(self.jp_default)})

    def test_explicit_flags_override_manifest(self):
        runs, _, _ = pv.resolve_runs(self.args(us_vi=str(self.us_new), us_frames=str(self.us_new)))
        us = [r for r in runs.values() if r["rom"] == "us" and r["id"] != pv.REFERENCE["id"]]
        self.assertEqual([r["sha256"] for r in us], [_sha(self.us_new)])


if __name__ == "__main__":
    unittest.main()
