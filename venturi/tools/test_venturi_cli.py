"""Unit tests for tools/venturi_cli.py helpers (v107: archive offload-old crash, --speed-from default)."""
import os
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

THIS = os.path.dirname(os.path.abspath(__file__))
if THIS not in sys.path:
    sys.path.insert(0, THIS)
os.environ.setdefault("VENTURI_CLI_REEXEC", "1")

import venturi_cli as vc  # noqa: E402


def _write(path, nbytes):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"x" * nbytes)


class AgentsDriftTest(unittest.TestCase):
    def test_main_and_external_worktree_check_the_same_docs(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "workspace"
            main = workspace / "repo"
            linked = Path(tmp) / "external"
            (main / ".git").mkdir(parents=True)
            for directory in (workspace, main):
                (directory / "AGENTS.md").write_text("same")
                (directory / "CLAUDE.md").symlink_to("AGENTS.md")
            for checkout, common in [(main, ".git"), (linked, str(main / ".git"))]:
                with patch.object(vc, "AI_BINDS_DIR", str(checkout)), patch.object(
                    vc.subprocess, "check_output", return_value=common + "\n"
                ) as git:
                    self.assertEqual(vc.agents_md_drift(), [])
                    self.assertEqual(git.call_args.kwargs["cwd"], checkout)
            (main / "AGENTS.md").write_text("changed")
            with patch.object(vc, "AI_BINDS_DIR", str(linked)), patch.object(
                vc.subprocess, "check_output", return_value=str(main / ".git")
            ):
                self.assertIn("DRIFT", vc.agents_md_drift()[0])


class RemoveLocalQuietTest(unittest.TestCase):
    def test_missing_path_is_noop(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertFalse(vc._remove_local_quiet(os.path.join(td, "gone", "run")))

    def test_dangling_symlink_is_unlinked_not_followed(self):
        with tempfile.TemporaryDirectory() as td:
            link = os.path.join(td, "run")
            os.symlink(os.path.join(td, "nowhere"), link)
            self.assertTrue(vc._remove_local_quiet(link))
            self.assertFalse(os.path.lexists(link))

    def test_symlink_to_dir_keeps_target(self):
        with tempfile.TemporaryDirectory() as td:
            target = os.path.join(td, "keep")
            _write(os.path.join(target, "a.bin"), 4)
            link = os.path.join(td, "run")
            os.symlink(target, link)
            self.assertTrue(vc._remove_local_quiet(link))
            self.assertTrue(os.path.isfile(os.path.join(target, "a.bin")))

    def test_dir_and_file(self):
        with tempfile.TemporaryDirectory() as td:
            d = os.path.join(td, "x", "run")
            _write(os.path.join(d, "sub", "f.bin"), 4)
            self.assertTrue(vc._remove_local_quiet(d))
            self.assertFalse(os.path.exists(d))
            f = os.path.join(td, "f.m64")
            _write(f, 2)
            self.assertTrue(vc._remove_local_quiet(f))
            self.assertFalse(vc._remove_local_quiet(f))


class OffloadOldCandidatesTest(unittest.TestCase):
    def _tree(self, td):
        runs = os.path.join(td, "runs")
        _write(os.path.join(runs, "a", "run", "big.bin"), 2048)
        # Nested run/ inside an already-picked parent must NOT be offered again
        # (it vanishes once the parent is offloaded -> old FileNotFoundError).
        _write(os.path.join(runs, "a", "run", "inner", "run", "big.bin"), 2048)
        _write(os.path.join(runs, "small", "run", "s.bin"), 10)
        _write(os.path.join(runs, "live", "run", "big.bin"), 2048)
        with open(os.path.join(runs, "live", "search.pid"), "w") as f:
            f.write("424242")
        os.makedirs(os.path.join(runs, "lnk"))
        os.symlink(os.path.join(runs, "a", "run"), os.path.join(runs, "lnk", "run"))
        # A dangling symlink inside a candidate must not break the size sum.
        os.symlink(os.path.join(td, "nowhere"), os.path.join(runs, "a", "run", "dangling"))
        return runs

    def test_candidates_skip_nested_symlinked_live_and_small(self):
        with tempfile.TemporaryDirectory() as td:
            runs = self._tree(td)
            got = vc._offload_old_candidates(runs, cutoff=time.time() + 60, min_bytes=1024, live_pids={424242})
            self.assertEqual(got, [os.path.join(runs, "a", "run")])

    def test_offload_old_survives_vanished_and_failing_pushes(self):
        with tempfile.TemporaryDirectory() as td:
            runs = self._tree(td)
            _write(os.path.join(runs, "b", "run", "big.bin"), 2048)
            calls = []

            def fake_push(src, *, subdir, tag, delete_local):
                calls.append(src)
                if src.endswith(os.path.join("b", "run")):
                    raise vc.CliError("remote size mismatch")
                if delete_local:
                    vc._remove_local_quiet(src)
                    vc._remove_local_quiet(src)  # double delete must be harmless
                return {"ok": True, "local": src, "remote": "r", "bytes": 1, "deleted_local": delete_local}

            orig = (vc.BASE_DIR, vc._archive_push_sync, vc._list_running_searches)
            vc.BASE_DIR = td
            vc._archive_push_sync = fake_push
            vc._list_running_searches = lambda: [{"pid": 424242}]
            try:
                args = types.SimpleNamespace(action="offload-old", min_age_min=-1.0, min_mb=0.001,
                                             dry_run=False, json=True)
                self.assertEqual(vc.cmd_archive(args), 0)
            finally:
                vc.BASE_DIR, vc._archive_push_sync, vc._list_running_searches = orig
            self.assertIn(os.path.join(runs, "a", "run"), calls)
            self.assertNotIn(os.path.join(runs, "a", "run", "inner", "run"), calls)
            self.assertFalse(os.path.exists(os.path.join(runs, "a", "run")))
            self.assertTrue(os.path.isdir(os.path.join(runs, "b", "run")))
            self.assertTrue(os.path.isdir(os.path.join(runs, "live", "run")))


class SpeedFromDefaultTest(unittest.TestCase):
    def test_trial_from_defaults_to_speed_from(self):
        a = types.SimpleNamespace(trial_from=None, speed_from=104626)
        self.assertTrue(vc._default_trial_from_to_speed_from(a))
        self.assertEqual(a.trial_from, 104626)

    def test_explicit_trial_from_wins(self):
        a = types.SimpleNamespace(trial_from=400, speed_from=500)
        self.assertFalse(vc._default_trial_from_to_speed_from(a))
        self.assertEqual(a.trial_from, 400)
        b = types.SimpleNamespace(trial_from=None, speed_from=None)
        self.assertFalse(vc._default_trial_from_to_speed_from(b))
        self.assertIsNone(b.trial_from)


if __name__ == "__main__":
    unittest.main()
