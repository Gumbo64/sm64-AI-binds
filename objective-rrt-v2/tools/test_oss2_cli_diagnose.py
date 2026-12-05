import io
import json
import shlex
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import oss2_cli


class DiagnoseDirectiveTests(unittest.TestCase):
    def test_verified_loaded_trial_keeps_only_actionable_warnings(self):
        for loaded, hit, group_frame, directive_level, stage_level, exit_code in [
            (True, 90, None, "INFO", "INFO", 0),
            (True, 90, 85, "INFO", "WARN", 1),
            (True, 100, None, "WARN", "WARN", 1),
            (True, 110, None, "WARN", "WARN", 2),
            (False, 90, None, "WARN", "WARN", 1),
        ]:
            with self.subTest(loaded=loaded, hit=hit, group_frame=group_frame), tempfile.TemporaryDirectory() as tmp:
                run_dir = Path(tmp)
                (run_dir / "best.m64").touch()
                (run_dir / "search.log").write_text("done: 1 iterations\n")
                (run_dir / "run").mkdir()
                (run_dir / "run" / "stats.json").write_text(json.dumps({
                    "ga": {"kinds": {"Mission::ReachStar": {"tried": 80, "met": 0}}},
                    "groups": [{"name": "Course_TTC", "visits": 2100, "succ": 0, "best_frames": group_frame}],
                }))
                flags = ["atlas_search", "--trial-goal", "stars:6+CCM:4"]
                if loaded:
                    flags.extend(["--load-m64", "incumbent.m64"])
                (run_dir / "cmd.txt").write_text(shlex.join(flags))
                (run_dir / "baseline.json").write_text(json.dumps({
                    "file": "incumbent.m64",
                    "mode": "trial",
                    "trial_first_hit": 100,
                    "trial_masks": {"CCM": 0x08},
                }))
                replay = {
                    "stars": 6,
                    "inputs": hit,
                    "trial_first_hit": hit,
                    "trial_masks": {"CCM": 0x08},
                }
                args = SimpleNamespace(run_dir=tmp, no_replay=False, json=True)
                output = io.StringIO()
                with patch.object(oss2_cli, "replay_summary", return_value=replay), redirect_stdout(output):
                    self.assertEqual(oss2_cli.cmd_diagnose(args), exit_code)
                findings = {f["code"]: f for f in json.loads(output.getvalue())["findings"]}
                self.assertEqual(findings["broken_directives"]["level"], directive_level)
                self.assertEqual(findings["stalled_stage"]["level"], stage_level)
                if hit < 100:
                    self.assertEqual(findings["improved"]["level"], "PASS")


    def test_inspection_hint_clamps_to_an_export_that_ends_before_the_trial(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            (run_dir / "best.m64").write_bytes(bytes(0x400 + 4 * 88))
            (run_dir / "search.log").write_text("trial (20): best=-\ndone: 1 iterations\n")
            (run_dir / "cmd.txt").write_text("atlas_search atlas.json --trial-from 120 --trial-goal stars:6")
            findings = {row["code"]: row for row in oss2_cli.diagnose_run(tmp, replay=False)}
            self.assertIn("before trial start f120", findings["inspect"]["msg"])
            self.assertIn("--frames 88,88", findings["inspect"]["next"])


if __name__ == "__main__":
    unittest.main()
