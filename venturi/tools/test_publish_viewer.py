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
