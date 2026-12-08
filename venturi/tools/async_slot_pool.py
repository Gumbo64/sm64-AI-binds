#!/usr/bin/env python3
"""Run independent Venturi worker queues.

JSON format: {"slots": [{"slot_id": "sol1", "model": "gpt-6.2-sol",
"effort": "high", "mode": "ro", "task_queue": ["prompt.txt"],
"timeout_secs": 900, "max_runs": 3}]}.
TSV uses those field names as its header (optional in that order) and a
JSON array or one prompt path in task_queue. Prompt paths are relative to
the config file, with the repository root as a fallback.
After the queue is consumed, the final prompt becomes the standing prompt.
Quota retry attempts do not consume max_runs. A full pool starts 2 Claude,
4 Codex and 1 OpenCode Go slots. A failover can change a slot's provider.
"""

import argparse
import asyncio
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import fcntl
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import sys
import tempfile

TOOLS = Path(__file__).resolve().parent
ROOT = Path(str(TOOLS.parent).partition("/runs/ds_swarm/")[0])
FLASH = "opencode-go/deepseek-v4.1-flash"
FAILOVER = ("fable", "opus", "gpt-6.2-astra", "gpt-6.2-sol", FLASH)
LIMITS = {"claude": 2, "codex": 4, "ds": 1}
WINDOWS = ("rolling", "weekly", "monthly")
SLACK = (90, 92, 92)
FIELDS = ("slot_id", "model", "effort", "mode", "task_queue", "timeout_secs", "max_runs")
LEDGER_FIELDS = (
    "utc", "slot_id", "run", "attempt", "worker_id", "model", "prompt", "worker_rc",
    "quota", "merge_rc", "verified", "failed_verification", "bundle",
) + tuple(f"{window}_{field}" for window in WINDOWS for field in ("before", "after", "delta"))
IDENTIFIER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}")
QUOTA = re.compile(
    r"\b(?:rate_limit_exceeded|rate_limit_error|insufficient_quota|usage_limit_reached|"
    r"resource_exhausted|too many requests|quota (?:exceeded|exhausted)|"
    r"(?:rate|usage|spending|session|daily|weekly|monthly|rolling) limit (?:reached|exceeded|resets?)|"
    r"hit (?:your |the )?(?:(?:model|usage|rate|daily|weekly|session|\d+-hour|OAuth session expired|Failed to authenticate) )?limit|"
    r"out of (?:credits|quota)|(?:status(?: code)?|api error|http)\s*[:=]?\s*429)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Slot:
    slot_id: str
    model: str
    effort: str
    mode: str
    task_queue: tuple[Path, ...]
    timeout_secs: int
    max_runs: int

    def prompt(self, run):
        return self.task_queue[min(run, len(self.task_queue)) - 1]


def provider(model):
    if model.startswith("opencode-go/") and model != "opencode-go/":
        return "ds"
    if model.startswith(("fable", "opus", "claude-fable", "claude-opus")):
        return "claude"
    if model in FAILOVER[2:4]:
        return "codex"
    raise ValueError(f"unsupported slot model {model!r}")


def fallback(model):
    skip_codex = os.environ.get("VENTURI_SKIP_CODEX_FALLBACK", "").lower() in ("1", "true", "yes")
    if provider(model) == "claude":
        if "fable" in model:
            return "opus"
        return FLASH if skip_codex else "gpt-6.2-astra"
    if model in FAILOVER:
        i = FAILOVER.index(model) + 1
        while i < len(FAILOVER):
            cand = FAILOVER[i]
            if skip_codex and provider(cand) == "codex":
                i += 1
                continue
            return cand
        return None
    return FLASH


def quota_error(path):
    try:
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 65536))
            return bool(QUOTA.search(stream.read().decode("utf-8", errors="replace")))
    except FileNotFoundError:
        return False


def parse_usage(stdout):
    data = json.loads(stdout, parse_float=Decimal)
    usage = tuple(Decimal(str(data["usage"][window]["percent"])) for window in WINDOWS)
    if any(not percent.is_finite() or percent < 0 for percent in usage):
        raise ValueError("invalid OpenCode Go usage percent")
    return usage


def slack_reached(usage):
    return usage is not None and any(percent >= limit for percent, limit in zip(usage, SLACK))


def usage_fields(before, after):
    result = {}
    for i, window in enumerate(WINDOWS):
        b, a = before[i] if before else None, after[i] if after else None
        result.update({f"{window}_before": b, f"{window}_after": a,
                       f"{window}_delta": a - b if a is not None and b is not None else None})
    return result


def load_slots(path, root=ROOT):
    if path.suffix.lower() == ".tsv":
        with path.open(newline="") as stream:
            rows = csv.reader((line for line in stream if line.strip() and not line.lstrip().startswith("#")),
                              delimiter="\t", quoting=csv.QUOTE_NONE)
            specs = []
            for row in rows:
                if tuple(row) == FIELDS:
                    continue
                specs.append(dict(zip(FIELDS, row, strict=True)))
    else:
        specs = json.loads(path.read_text())["slots"]
    if not isinstance(specs, list) or not 1 <= len(specs) <= sum(LIMITS.values()):
        raise ValueError("the pool must contain 1 to 7 slots")
    slots = []
    counts = dict.fromkeys(LIMITS, 0)
    for spec in specs:
        slot_id, model, effort, mode, queue, timeout, max_runs = (spec[key] for key in FIELDS)
        if not IDENTIFIER.fullmatch(slot_id) or any(s.slot_id == slot_id for s in slots):
            raise ValueError(f"invalid or duplicate slot_id {slot_id!r}")
        if mode not in ("ro", "worktree") or not isinstance(effort, str) or not effort:
            raise ValueError(f"{slot_id}: expected mode ro/worktree and a nonempty effort")
        counts[provider(model)] += 1
        if isinstance(queue, str):
            queue = json.loads(queue) if queue.lstrip().startswith("[") else [queue]
        if not isinstance(queue, list) or not queue:
            raise ValueError(f"{slot_id}: task_queue needs at least one prompt")
        prompts = []
        for prompt in queue:
            candidate = path.parent / prompt
            if not candidate.is_file():
                candidate = root / prompt
            if not candidate.is_file():
                raise ValueError(f"{slot_id}: prompt file missing: {prompt}")
            prompts.append(candidate.resolve())
        for key, value in (("timeout_secs", timeout), ("max_runs", max_runs)):
            if not re.fullmatch(r"[1-9][0-9]*", str(value)):
                raise ValueError(f"{slot_id}: {key} must be a positive integer")
        if int(max_runs) < len(prompts):
            raise ValueError(f"{slot_id}: max_runs is smaller than task_queue")
        slots.append(Slot(slot_id, model, effort, mode, tuple(prompts), int(timeout), int(max_runs)))
    for name, cap in LIMITS.items():
        if counts[name] > cap:
            raise ValueError(f"at most {cap} {name} slots may be configured")
    return slots


def worker_command(tools, slot, model, worker_id, timeout, prompt):
    name = provider(model)
    cmd = [str(tools / f"{name}_sandbox_worker.sh"), worker_id, str(timeout), str(prompt), model]
    if name != "ds":
        cmd.append("high" if slot.effort == "-" else slot.effort)
    if slot.mode == "worktree":
        cmd.append("--worktree")
    return cmd


def artifacts(worker_dir, pattern):
    for path, directories, files in os.walk(worker_dir):
        directories[:] = sorted(name for name in directories if name not in (".git", "worker.git", "target", "run", ".claude"))
        for name in sorted(files):
            file = Path(path, name)
            if file.match(pattern) and file.is_file() and not file.is_symlink():
                yield file


def copy_bundle(source, target):
    """Publish the complete file in a single rename for the coordinator."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as temp:
        tmp_path = Path(temp.name)
    try:
        shutil.copy2(source, tmp_path)
        tmp_path.replace(target)
    finally:
        tmp_path.unlink(missing_ok=True)


class Pool:
    def __init__(self, root, tools, atlas, pool_id, max_minutes):
        self.root = root
        self.tools = tools
        self.swarm = root / "runs/ds_swarm"
        self.atlas = atlas
        self.shared = self.swarm / "shared_archive" / atlas.stem
        self.pool_id = pool_id
        self.max_minutes = max_minutes
        self.deadline = math.inf
        self.flash_only = False
        self._claude_spawn_lock = asyncio.Lock()
        self._claude_launched = 0

    def worker_id(self, slot, run, attempt):
        return f"{self.pool_id}_{slot.slot_id}_{run:03d}_{attempt:02d}"

    @staticmethod
    def log(message):
        print(f"[slot_pool] {message}", flush=True)

    async def command(self, cmd, *, env=None, capture=False):
        """Own a process group. Sandbox wrappers also trap and reap their inner group."""
        spawn = asyncio.create_task(asyncio.create_subprocess_exec(
            *cmd, cwd=self.root, env=env, start_new_session=True, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE if capture else None,
            stderr=asyncio.subprocess.STDOUT if capture else None,
        ))
        result = None
        try:
            proc = await asyncio.shield(spawn)
            result = asyncio.create_task(proc.communicate())
            out, _ = await asyncio.shield(result)
        except asyncio.CancelledError:
            proc = await spawn
            if result is None:
                result = asyncio.create_task(proc.communicate())
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(proc.pid, sig)
                except ProcessLookupError:
                    pass
                if sig == signal.SIGTERM:
                    # Keep the grace period even if the group leader has already exited.
                    await asyncio.sleep(2)
            await result
            raise
        return proc.returncode, out or b""

    async def usage(self):
        try:
            rc, out = await self.command([sys.executable, str(self.tools / "opencode_go_usage.py")], capture=True)
            if rc:
                raise ValueError(f"usage helper exited with code {rc}")
            value = parse_usage(out)
        except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
            self.log(f"OpenCode Go usage unavailable ({exc})")
            return None
        self.flash_only |= slack_reached(value)
        return value

    def ledger(self, row):
        path = self.swarm / "slot_ledger.tsv"
        # Short synchronous write plus flock also protects independent pool invocations.
        self.swarm.mkdir(parents=True, exist_ok=True)
        with path.open("a", newline="") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            writer = csv.DictWriter(stream, LEDGER_FIELDS, delimiter="\t")
            if stream.seek(0, os.SEEK_END) == 0:
                writer.writeheader()
            writer.writerow({"utc": datetime.now(timezone.utc).isoformat(), **row})
            stream.flush()

    def slot_archive_dir(self, slot_id):
        return self.swarm / "slot_archives" / slot_id

    @staticmethod
    def _preserve_slot_archive(worker_dir, slot_archive):
        """Keep the slot's most recent compact (<80MB) run/ archive before shared merge prunes it."""
        best_run = None
        best_mtime = -1
        for root_str, dirs, files in os.walk(worker_dir):
            dirs[:] = [d for d in dirs if d not in (".git", "worker.git", "target", "wt")]
            if Path(root_str).name == "run" and "tree.bin" in files:
                run_path = Path(root_str)
                size_bytes = sum(f.stat().st_size for f in run_path.rglob("*") if f.is_file())
                if size_bytes < 80 * 1024 * 1024:
                    mtime = (run_path / "tree.bin").stat().st_mtime_ns
                    if mtime > best_mtime:
                        best_mtime = mtime
                        best_run = run_path
        if best_run is None:
            return
        slot_archive.mkdir(parents=True, exist_ok=True)
        staging = slot_archive / "run.staging"
        target = slot_archive / "run"
        backup = slot_archive / "run.previous"
        shutil.rmtree(staging, ignore_errors=True)
        shutil.copytree(best_run, staging)
        shutil.rmtree(backup, ignore_errors=True)
        if target.exists():
            target.rename(backup)
        staging.rename(target)
        shutil.rmtree(backup, ignore_errors=True)

    async def finish(self, worker_dir, mode):
        env = dict(os.environ, VENTURI_MERGE_NO_REBUILD="1")
        merge_rc, _ = await self.command(
            [str(self.tools / "merge_wave_buckets.sh"), str(self.atlas), str(self.shared), str(worker_dir)], env=env)
        if merge_rc:
            self.log(f"{worker_dir.name}: merge failed ({merge_rc}), worker archives retained")
        verified, failed = 0, 0
        for movie in artifacts(worker_dir, "master*.m64"):
            rc, _ = await self.command([sys.executable, str(self.tools / "venturi_cli.py"), "verify", str(movie),
                                        "--rom", "jp", "--expect-stars", "120", "--expect-grand-star"])
            verified += rc == 0
            failed += rc != 0

        bundle = None
        if mode == "worktree":
            exports = sorted(artifacts(worker_dir, "*.bundle"), key=lambda p: (p.stat().st_mtime_ns, p), reverse=True)
            for export in exports:
                rc, _ = await self.command(["git", "bundle", "verify", str(export)], capture=True)
                if rc:
                    self.log(f"{worker_dir.name}: invalid bundle {export}")
                    continue
                bundle = self.swarm / "ready_bundles" / f"{worker_dir.name}.bundle"
                copy_bundle(export, bundle)
                self.log(f"{worker_dir.name}: staged {export.name} as {bundle}")
                break
        return {"merge_rc": merge_rc, "verified": verified, "failed_verification": failed, "bundle": bundle}

    def remaining(self):
        return self.deadline - asyncio.get_running_loop().time()

    async def run_slot(self, slot):
        model = slot.model
        ok = True
        prev_worker_dir = None
        slot_archive = self.slot_archive_dir(slot.slot_id)
        for run in range(1, slot.max_runs + 1):
            prompt = slot.prompt(run)
            for attempt in range(1, len(FAILOVER) + 1):
                if self.remaining() < 1:
                    return ok
                before = await self.usage() if provider(model) == "ds" else None
                if provider(model) == "ds" and self.flash_only:
                    model = FLASH
                grace = min(300, max(0, int(self.remaining() - slot.timeout_secs))) if math.isfinite(self.remaining()) else 300
                remaining = min(slot.timeout_secs, self.remaining())
                if remaining < 1:
                    return ok
                worker_id = self.worker_id(slot, run, attempt)
                worker_dir = self.swarm / worker_id
                # Refuse to reuse an ID because the wrappers recreate their worktrees.
                worker_dir.mkdir(parents=True, exist_ok=False)
                cmd = worker_command(self.tools, slot, model, worker_id, int(remaining), prompt)
                if provider(model) == "claude":
                    async with self._claude_spawn_lock:
                        if self._claude_launched > 0:
                            await asyncio.sleep(5)
                        self._claude_launched += 1
                self.log(f"{worker_id}: {model} ({slot.mode}) <- {prompt}")
                run_env = dict(
                    os.environ,
                    KEEP_RUN="1",
                    VENTURI_SLOT_POOL_WORKTREE="1",
                    VENTURI_SLOT_ARCHIVE_DIR=str(slot_archive),
                    VENTURI_SOFT_GRACE_SECS=str(grace),
                )
                if prev_worker_dir is not None:
                    run_env["VENTURI_PREV_WORKER_DIR"] = str(prev_worker_dir)
                rc, _ = await self.command(cmd, env=run_env)
                quota = quota_error(worker_dir / "worker.log")
                self._preserve_slot_archive(worker_dir, slot_archive)
                after = None
                if provider(model) == "ds":
                    async with asyncio.TaskGroup() as group:
                        usage_task = group.create_task(self.usage())
                        finish_task = group.create_task(self.finish(worker_dir, slot.mode))
                    after, summary = usage_task.result(), finish_task.result()
                else:
                    summary = await self.finish(worker_dir, slot.mode)
                self.ledger({"slot_id": slot.slot_id, "run": run, "attempt": attempt, "worker_id": worker_id,
                             "model": model, "prompt": prompt, "worker_rc": rc, "quota": quota,
                             **summary, **usage_fields(before, after)})
                ok &= not summary["merge_rc"] and not summary["failed_verification"]
                if quota and (next_model := fallback(model)):
                    self.log(f"{worker_id}: provider quota, retrying with {next_model}")
                    model = next_model
                    continue
                if quota:
                    self.log(f"{worker_id}: provider quota, fallback chain exhausted")
                    return False
                prev_worker_dir = worker_dir
                ok &= rc == 0
                break
        return ok

    async def run(self, slots):
        loop = asyncio.get_running_loop()
        if self.max_minutes is not None:
            self.deadline = loop.time() + 60 * self.max_minutes
        tasks = [asyncio.create_task(self.run_slot(slot)) for slot in slots]
        received = None

        def stop(sig):
            nonlocal received
            if received is None:
                received = sig
                self.log(f"received {sig.name}, stopping slot process groups")
                for task in tasks:
                    task.cancel()

        signals = (signal.SIGINT, signal.SIGTERM)
        for sig in signals:
            loop.add_signal_handler(sig, stop, sig)
        try:
            results = await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            for sig in signals:
                loop.remove_signal_handler(sig)
        if received is not None:
            return 128 + received
        for slot, result in zip(slots, results):
            if isinstance(result, BaseException):
                self.log(f"{slot.slot_id}: {result}")
        return 0 if all(result is True for result in results) else 1

    def dry_run(self, slots):
        for slot in slots:
            for run in range(1, slot.max_runs + 1):
                worker_id = self.worker_id(slot, run, 1)
                cmd = worker_command(self.tools, slot, slot.model, worker_id, slot.timeout_secs, slot.prompt(run))
                print(f"KEEP_RUN=1 {shlex.join(cmd)}")
        print(f"Shared archive: {self.shared} (serialized by merge_wave_buckets.sh)")
        print(f"Ledger: {self.swarm / 'slot_ledger.tsv'}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("config", type=Path, help="JSON or TSV slot pool configuration")
    parser.add_argument("--atlas", type=Path, default=ROOT / "engine/atlases/star120_jp.json",
                        help="atlas for shared archive merges")
    parser.add_argument("--pool-id", default=f"pool{datetime.now(timezone.utc):%Y%m%dT%H%M%S}_{os.getpid()}",
                        help="unique prefix for this invocation's worker directories")
    parser.add_argument("--max-minutes", type=float, help="elapsed launch budget, including processing between runs")
    parser.add_argument("--dry-run", action="store_true", help="print queue without launching or writing files")
    args = parser.parse_args(argv)
    try:
        if not IDENTIFIER.fullmatch(args.pool_id):
            raise ValueError("invalid --pool-id")
        if args.max_minutes is not None and (not math.isfinite(args.max_minutes) or args.max_minutes <= 0):
            raise ValueError("--max-minutes must be finite and positive")
        atlas = args.atlas.resolve()
        if not atlas.is_file():
            raise ValueError(f"merge atlas missing: {atlas}")
        slots = load_slots(args.config.resolve(), ROOT)
        pool = Pool(ROOT, TOOLS, atlas, args.pool_id, args.max_minutes)
        if args.dry_run:
            pool.dry_run(slots)
            return 0
        return asyncio.run(pool.run(slots))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
