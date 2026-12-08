import asyncio
import csv
import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stdout
from unittest.mock import AsyncMock, patch

import async_slot_pool as pool


def slot(model="gpt-6.2-sol", *, slot_id="one", mode="ro", prompts=(Path("prompt"),), max_runs=1):
    return pool.Slot(slot_id, model, "high", mode, prompts, 60, max_runs)


def fake_tools(root, sources):
    tools = root / "tools"
    tools.mkdir(exist_ok=True)
    for name, source in sources.items():
        path = tools / name
        path.write_text(textwrap.dedent(source).lstrip())
        path.chmod(0o755)
    return tools


class SlotConfigTests(unittest.TestCase):
    def test_full_provider_mix_json_and_tsv(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "prompt with spaces.txt").touch()
            models = ["fable", "opus", "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.2-astra", "gpt-6.2-sol",
                      "opencode-go/qwen4-max"]
            rows = [dict(zip(pool.FIELDS, (f"slot{i}", model, "high", "ro",
                                          ["prompt with spaces.txt"], 30, 2)))
                    for i, model in enumerate(models)]
            config = root / "pool.json"
            config.write_text(json.dumps({"slots": rows}))
            expected = pool.load_slots(config, root)
            self.assertEqual([s.model for s in expected], models)
            self.assertEqual(expected[0].prompt(2), root / "prompt with spaces.txt")
            tsv = root / "pool.tsv"
            tsv.write_text("\t".join(pool.FIELDS) + "\n" +
                           "\n".join("\t".join(json.dumps(v) if isinstance(v, list) else str(v)
                                               for v in row.values()) for row in rows))
            self.assertEqual(pool.load_slots(tsv, root), expected)
            rows[-1]["model"] = "fable"
            config.write_text(json.dumps({"slots": rows}))
            with self.assertRaisesRegex(ValueError, "at most 2 claude"):
                pool.load_slots(config, root)

    def test_dry_run_quotes_commands_and_performs_no_io_beyond_reading_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "standing prompt").touch()
            atlas = root / "atlas.json"
            atlas.touch()
            config = root / "pool.json"
            config.write_text(json.dumps({"slots": [dict(zip(pool.FIELDS, (
                "engine", "fable", "high", "worktree", ["standing prompt"], 30, 2)))]}))
            existing = sorted(root.iterdir())
            with patch.object(pool, "ROOT", root), patch.object(pool, "TOOLS", root / "tools"), \
                    patch.object(pool.Pool, "command") as command, redirect_stdout(io.StringIO()) as stdout:
                self.assertEqual(pool.main([str(config), "--atlas", str(atlas), "--pool-id", "trial", "--dry-run"]), 0)
            command.assert_not_called()
            self.assertEqual(sorted(root.iterdir()), existing)
            self.assertIn("KEEP_RUN=1", stdout.getvalue())
            self.assertIn("trial_engine_002_01", stdout.getvalue())
            self.assertIn("' fable high --worktree", stdout.getvalue())

    def test_open_code_slack_thresholds_are_independent_and_inclusive(self):
        self.assertFalse(pool.slack_reached((89.99, 91.99, 91.99)))
        for value in [(90, 0, 0), (0, 92, 0), (0, 0, 92)]:
            self.assertTrue(pool.slack_reached(value))
        self.assertFalse(pool.slack_reached(None))

    def test_real_quota_messages_and_generic_response_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "worker.log")
            for line in ("API Error: 429", 'error: {"type":"rate_limit_error"}',
                         "You’ve hit your usage limit.", "provider quota exceeded",
                         "Error: session limit reached"):
                log.write_text(line)
                self.assertTrue(pool.quota_error(log), line)
            log.write_text("Please report progress and inspect logs for quota or rate-limit errors.")
            self.assertFalse(pool.quota_error(log))


class PoolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pool = pool.Pool(self.root, self.root / "tools", self.root / "test.json", "test", None)
        self.quiet = patch.object(self.pool, "log")
        self.quiet.start()
        self.addCleanup(self.quiet.stop)

    def ledger(self):
        with (self.pool.swarm / "slot_ledger.tsv").open(newline="") as stream:
            return list(csv.DictReader(stream, delimiter="\t"))

    async def test_quota_chain_retries_same_prompt_with_unique_worker_ids(self):
        launches = []

        async def command(cmd, **kwargs):
            if cmd[0] == sys.executable:
                return 1, b""
            launches.append(cmd)
            log = self.pool.swarm / cmd[1] / "worker.log"
            quota = cmd[4] != pool.FLASH
            log.write_text("Error: quota exhausted" if quota else "Success")
            self.assertEqual(kwargs["env"]["KEEP_RUN"], "1")
            return (1 if quota else 0), b""

        self.pool.command = AsyncMock(side_effect=command)
        self.pool.finish = AsyncMock(return_value={"merge_rc": 0, "failed_verification": 0})
        spec = slot("claude-fable", prompts=(Path("first"), Path("standing")), max_runs=3)
        self.assertTrue(await self.pool.run_slot(spec))
        self.assertEqual([cmd[4] for cmd in launches], ["claude-fable", *pool.FAILOVER[1:], pool.FLASH, pool.FLASH])
        self.assertEqual([cmd[3] for cmd in launches], ["first"] * 5 + ["standing"] * 2)
        self.assertEqual(len({cmd[1] for cmd in launches}), 7)
        self.assertEqual([row["run"] for row in self.ledger()], ["1"] * 5 + ["2", "3"])

    async def test_usage_delta_and_latched_downgrade(self):
        def usage(r, w, m):
            return ('{"usage":{"rolling":{"percent":%s},"weekly":{"percent":%s},'
                    '"monthly":{"percent":%s}}}' % (r, w, m)).encode()

        outputs = iter((usage("88.21", "91.85", "31.33"), usage("89.62", "92.25", "31.67"),
                        usage("82.01", "91.20", "31.67"), usage("82.10", "91.22", "31.68")))
        launches = []

        async def command(cmd, **_):
            if cmd[0] == sys.executable:
                return 0, next(outputs)
            launches.append(cmd[4])
            return 0, b""

        self.pool.command = AsyncMock(side_effect=command)
        self.pool.finish = AsyncMock(return_value={"merge_rc": 0, "failed_verification": 0})
        self.assertTrue(await self.pool.run_slot(slot("opencode-go/qwen4-max", max_runs=2)))
        self.assertEqual(launches, ["opencode-go/qwen4-max", pool.FLASH])
        self.assertEqual([self.ledger()[0][f"{window}_delta"] for window in pool.WINDOWS],
                         ["1.41", "0.40", "0.34"])

    async def test_fast_slot_refills_without_waiting_for_slow_slot(self):
        slow_started, release_slow = asyncio.Event(), asyncio.Event()
        finished = []

        async def command(cmd, **_):
            if "_slow_" in cmd[1]:
                slow_started.set()
                await release_slow.wait()
            else:
                await slow_started.wait()
            return 0, b""

        async def finish(directory, _):
            finished.append(directory.name)
            if "fast_002" in directory.name:
                release_slow.set()
            return {"merge_rc": 0, "failed_verification": 0}

        self.pool.command = AsyncMock(side_effect=command)
        self.pool.finish = AsyncMock(side_effect=finish)
        self.assertEqual(await asyncio.wait_for(self.pool.run(
            [slot(slot_id="slow"), slot(slot_id="fast", max_runs=2)]), timeout=3), 0)
        self.assertEqual(finished, ["test_fast_001_01", "test_fast_002_01", "test_slow_001_01"])

    async def test_pool_deadline_prevents_launch_and_keeps_dry_filesystem(self):
        self.pool.deadline = asyncio.get_running_loop().time()
        self.pool.command = AsyncMock()
        self.assertTrue(await self.pool.run_slot(slot("opencode-go/qwen4-max")))
        self.pool.command.assert_not_called()
        self.assertFalse(self.pool.swarm.exists())

    async def test_real_flock_serializes_merge_and_preserves_archive_on_failure(self):
        tools = fake_tools(self.root, {"venturi_cli.py": '''
            import os
            from pathlib import Path
            import sys
            import time

            flags = sys.argv[1:]
            assert '--no-rebuild' in flags
            claim = Path('merge-in-progress')
            with claim.open('x'):
                pass
            try:
                inputs = [Path(flags[i + 1]) for i, v in enumerate(flags) if v == '--load-run']
                assert len([p for p in inputs if p.parent.name.startswith('worker')]) == 1
                if inputs[-1].parent.name == 'worker-fail':
                    sys.exit(1)
                out = Path(flags[flags.index('--out') + 1], 'run')
                out.mkdir(parents=True)
                (out / 'tree.bin').write_bytes(b'stub')
                (out / 'ports.idx').write_bytes(b'stub')
                (out.parent / 'search.log').write_text('done: 1 iterations, ok' + chr(10))
                time.sleep(0.1)
                for src in inputs:
                    for item in src.iterdir():
                        (out / item.name).write_bytes(item.read_bytes())
            finally:
                claim.unlink()
        '''})
        source = pool.TOOLS / "merge_wave_buckets.sh"
        shutil.copy2(source, tools / source.name)
        directories = [self.pool.swarm / f"worker-{key}" for key in ("a", "b", "fail")]
        for directory in directories:
            (directory / "run").mkdir(parents=True)
            (directory / "run" / directory.name).touch()
            (directory / "run" / "tree.bin").write_bytes(b"stub")

        results = await asyncio.gather(*(self.pool.finish(directory, "ro") for directory in directories[:2]))
        self.assertEqual([r["merge_rc"] for r in results], [0, 0])
        self.assertEqual({p.name for p in (self.pool.shared / "run").iterdir()}, {"ports.idx", "tree.bin", "worker-a", "worker-b"})
        self.assertTrue(all(not (directory / "run").exists() for directory in directories[:2]))
        result = await self.pool.finish(directories[-1], "ro")
        self.assertEqual(result["merge_rc"], 1)
        self.assertTrue((directories[-1] / "run" / "worker-fail").exists())
        self.assertEqual({p.name for p in (self.pool.shared / "run").iterdir()}, {"ports.idx", "tree.bin", "worker-a", "worker-b"})

    async def test_worktree_commits_and_bundle_staging_leave_base_ref_untouched(self):
        def git(cwd, *args):
            return subprocess.check_output(["git", "-C", str(cwd), *args], text=True).strip()

        git(self.root, "init", "-q", "-b", "obrrt-v2")
        git(self.root, "config", "user.name", "Test")
        git(self.root, "config", "user.email", "test@example.invalid")
        git(self.root, "commit", "-qm", "base", "--allow-empty")
        orig = git(self.root, "rev-parse", "obrrt-v2")
        worker = self.pool.swarm / "engine"
        worker.mkdir(parents=True)
        subprocess.run(
            ["bash", "-c", 'source "$1"; REPO="$2"; WDIR="$3"; WORKER_ID=engine; setup_worker_worktree',
             "_", str(pool.TOOLS / "sandbox_worker_git.sh"), str(self.root), str(worker)],
            check=True, env=dict(os.environ, VENTURI_SLOT_POOL_WORKTREE="1"), capture_output=True)
        checkout = worker / "wt"
        self.assertEqual(git(checkout, "branch", "--show-current"), "worker/engine")
        git(checkout, "commit", "-qm", "engine changes", "--allow-empty")
        git(checkout, "bundle", "create", str(worker / "export.bundle"), "obrrt-v2..HEAD")
        bad_bundle = worker / "newest.bundle"
        bad_bundle.write_bytes(b"invalid bundle")
        later = (worker / "export.bundle").stat().st_mtime + 1
        os.utime(bad_bundle, (later, later))
        (worker / "master-test.m64").touch()
        fake_tools(self.root, {"merge_wave_buckets.sh": "#!/bin/sh\nexit 0\n", "venturi_cli.py": '''
            import sys
            assert sys.argv[1] == "verify"
            assert sys.argv[2].endswith("master-test.m64")
            assert sys.argv[3:] == ["--rom", "jp", "--expect-stars", "120", "--expect-grand-star"]
        '''})
        summary = await self.pool.finish(worker, "ro")
        self.assertIsNone(summary["bundle"])
        summary = await self.pool.finish(worker, "worktree")
        dest = self.pool.swarm / "ready_bundles/engine.bundle"
        self.assertEqual(summary["bundle"], dest)
        self.assertEqual(summary["verified"], 1)
        self.assertEqual(dest.read_bytes(), (worker / "export.bundle").read_bytes())
        self.assertEqual(git(self.root, "rev-parse", "obrrt-v2"), orig)
        self.assertEqual(git(self.root, "branch", "--list", "worker/engine"), "")

    async def test_cancel_terminates_process_group_and_reaps_leader(self):
        script = self.root / "child.py"
        script.write_text(textwrap.dedent('''
            import os
            from pathlib import Path
            import signal
            import sys

            def term(*_):
                Path('terminated').touch()
                sys.exit(0)

            signal.signal(signal.SIGTERM, term)
            Path('pid').write_text(str(os.getpid()))
            signal.pause()
        '''))
        task = asyncio.create_task(self.pool.command([sys.executable, str(script)]))
        try:
            async with asyncio.timeout(3):
                while not (self.root / "pid").exists():
                    await asyncio.sleep(0.01)
            pid = int((self.root / "pid").read_text())
        finally:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertTrue((self.root / "terminated").exists())
        with self.assertRaises(ProcessLookupError):
            os.killpg(pid, 0)


    async def test_soft_checkin_env_and_persistent_slot_buckets_carry_across_runs(self):
        seen_envs = []

        async def command(cmd, *, env=None, capture=False):
            seen_envs.append(dict(env or {}))
            worker_dir = self.pool.swarm / cmd[1]
            run_dir = worker_dir / "search" / "run"
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "tree.bin").write_bytes(f"buckets-{cmd[1]}".encode())
            return 0, b""

        async def finish(directory, mode):
            return {"merge_rc": 0, "verified": 0, "failed_verification": 0, "bundle": None}

        self.pool.command = AsyncMock(side_effect=command)
        self.pool.finish = AsyncMock(side_effect=finish)
        self.assertTrue(await self.pool.run_slot(slot("gpt-6.2-sol", slot_id="persist", max_runs=2)))
        self.assertEqual(len(seen_envs), 2)
        self.assertEqual(seen_envs[0]["VENTURI_SOFT_GRACE_SECS"], "300")
        self.assertNotIn("VENTURI_PREV_WORKER_DIR", seen_envs[0])
        self.assertTrue(seen_envs[1]["VENTURI_PREV_WORKER_DIR"].endswith("test_persist_001_01"))
        preserved = self.pool.slot_archive_dir("persist") / "run" / "tree.bin"
        self.assertEqual(preserved.read_bytes(), b"buckets-test_persist_002_01")


if __name__ == "__main__":
    unittest.main()
