"""Unit and optional live-fixture tests for abc_trials_export_verify.py."""

import itertools
import json
import os
import struct
import tempfile
import unittest
from pathlib import Path

from abc_trials_export_verify import (
    ABC_ROM_CRC1_LE,
    ABC_ROM_NAME,
    JONGYON_MILESTONE_POLLS,
    TreeBin,
    build_abc_m64,
    build_milestone_table,
    build_seed_command,
    count_a_presses,
    export_and_verify,
    format_markdown_report,
    load_atlas_milestones,
    pick_best_evaluation,
    resolve_run_dir,
    scan_archive,
    select_candidate_cells,
    unpack_pos,
)
from abc_trials_verify import samples


def _pack_pos(qx: int, qy: int, qz: int) -> int:
    return ((qx & 0x3FF) << 20) | ((qy & 0x3FF) << 10) | (qz & 0x3FF)


def _make_tree_bin(nodes: list[tuple[int, bytes]]) -> bytes:
    parts = [struct.pack("<I", len(nodes))]
    for parent, payload in nodes:
        assert len(payload) % 4 == 0
        parts.append(struct.pack("<iI", parent, len(payload) // 4))
        parts.append(payload)
    return b"".join(parts)


class TestAbcTrialsExportVerify(unittest.TestCase):
    def test_unpack_pos_signed_10bit(self):
        cases = [
            (0, 0, 0),
            (-30, 8, 5),
            (-512, 511, -1),
            (511, -512, 123),
        ]
        for qx, qy, qz in cases:
            self.assertEqual(unpack_pos(_pack_pos(qx, qy, qz)), (qx, qy, qz))

    def test_count_a_presses_and_build_abc_m64(self):
        # B + Z + Start + negative stick bytes -> 0 A-presses
        clean = struct.pack(">Hbb", 0x7000, -128, 127) + struct.pack(">Hbb", 0x00FF, 64, -64)
        self.assertEqual(count_a_presses(clean), (0, []))
        movie = build_abc_m64(clean)
        self.assertEqual(len(movie), 1024 + 8)
        self.assertEqual(samples(movie), 2)
        self.assertEqual(movie[0xC4:0xE4], ABC_ROM_NAME)
        self.assertEqual(struct.unpack_from("<I", movie, 0xE4)[0], ABC_ROM_CRC1_LE)
        self.assertEqual(struct.unpack_from("<H", movie, 0xE8)[0], 0x0045)

        # A-press on second frame -> rejected
        dirty = clean[:4] + struct.pack(">Hbb", 0x8000, 0, 0)
        self.assertEqual(count_a_presses(dirty), (1, [1]))
        with self.assertRaisesRegex(ValueError, "A button held"):
            build_abc_m64(dirty)

        # Empty / misaligned rejected
        with self.assertRaises(ValueError):
            build_abc_m64(b"")
        with self.assertRaises(ValueError):
            build_abc_m64(b"\x00\x00\x00")

    def test_tree_bin_lineage_and_guards(self):
        f0 = struct.pack(">Hbb", 0x0000, 0, 0)
        f1 = struct.pack(">Hbb", 0x4000, 10, -20)
        f2 = struct.pack(">Hbb", 0x2000, -30, 40)
        raw = _make_tree_bin([(-1, f0), (0, f1), (1, f2), (0, f2 + f1)])
        tree = TreeBin(raw)
        self.assertEqual(tree.count, 4)
        self.assertEqual(tree.lineage(0), f0)
        self.assertEqual(tree.lineage(2), f0 + f1 + f2)
        self.assertEqual(tree.lineage(3), f0 + f2 + f1)

        with self.assertRaises(ValueError):
            tree.lineage(4)
        with self.assertRaises(ValueError):
            tree.lineage(-1)

        # Cycle detection
        cyc = _make_tree_bin([(1, f0), (0, f1)])
        with self.assertRaisesRegex(ValueError, "Cycle"):
            TreeBin(cyc).lineage(0)

        # Truncated payload detection
        with self.assertRaises(ValueError):
            TreeBin(raw[:-2])

    def test_scan_archive_and_candidate_selection(self):
        steps, grid = load_atlas_milestones()
        self.assertEqual(len(steps), 64)
        self.assertEqual(grid, {"grid_log2": 8, "y_grid_log2": 7})

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "run"
            run_dir.mkdir()
            (run_dir / "objectives.json").write_text(
                json.dumps(
                    [
                        {"id": 0, "kind": "Root", "name": "ABCTrials"},
                        {"id": 1, "kind": "Stage", "name": "Boot"},
                        {"id": 2, "kind": "Stage", "name": "Trials"},
                        {"id": 6, "kind": "Lens", "name": "Ascent04"},
                        {"id": 7, "kind": "Lens", "name": "Ascent05"},
                    ]
                )
            )
            (run_dir / "schema.json").write_text(
                json.dumps(
                    {
                        "atlas": {
                            "children": [
                                {"kind": "Stage", "name": "Trials", "params": {"grid_log2": 8, "y_grid_log2": 7}}
                            ]
                        }
                    }
                )
            )
            f0 = struct.pack(">Hbb", 0, 0, 0)
            (run_dir / "tree.bin").write_bytes(_make_tree_bin([(-1, f0), (0, f0), (1, f0), (2, f0)]))
            cells = [
                {"id": 0, "node": 0, "frames": 0, "key": [[0, 0, 256], [0, 2, 0]]},
                {
                    "id": 1,
                    "node": 1,
                    "frames": 200,
                    "key": [[0, 0, 2305], [2, 0, _pack_pos(-25, 7, 14)], [6, 0, 0]],
                },
                {
                    "id": 2,
                    "node": 2,
                    "frames": 280,
                    "key": [[0, 0, 2305], [2, 0, _pack_pos(-28, 8, 9)]],
                },
                {
                    "id": 3,
                    "node": 3,
                    "frames": 302,
                    "key": [[0, 0, 2305], [2, 0, _pack_pos(-30, 7, 5)], [7, 0, 0]],
                },
            ]
            (run_dir / "cells.jsonl").write_text("\n".join(json.dumps(c) for c in cells) + "\n")

            # resolve_run_dir works for both parent and nested run/
            self.assertEqual(resolve_run_dir(root), run_dir)
            self.assertEqual(resolve_run_dir(run_dir), run_dir)

            scan = scan_archive(root, steps, grid)
            self.assertEqual(scan["total_cells"], 4)
            self.assertEqual(scan["max_qy"], 8)
            self.assertEqual(scan["max_y_bin_upper"], 9 * 128)
            self.assertIn(5, scan["ascent_lens_stats"])
            self.assertEqual(scan["ascent_lens_stats"][5]["min_frames"], 302)

            cands = select_candidate_cells(scan, top_k=10)
            cand_nodes = {c["node"] for c in cands}
            self.assertTrue({1, 2, 3}.issubset(cand_nodes))

    def test_pick_best_evaluation_modes_and_0xa_filter(self):
        def mk(cell, node, frames, ms, max_y, end_y, act, grounded, a_presses=0, max_lens=4):
            return {
                "archive_cell": {"cell": cell, "node": node, "max_ascent_lens": max_lens},
                "wasm": {
                    "inputs": frames,
                    "a_presses": a_presses,
                    "max_y": max_y,
                    "milestone_reached": ms,
                    "milestones": [{"milestone": ms, "frame": frames}],
                    "grand_star": False,
                    "end_grounded": grounded,
                    "end_state": {"pos": (-7000.0, end_y, 2000.0), "action": hex(act)},
                },
            }

        ev = [
            mk(10, 100, 191, 4, 980.0, 980.0, 0x0800034B, False, max_lens=4),  # ledge grab
            mk(20, 200, 200, 4, 980.0, 980.0, 0x0C000232, True, max_lens=4),   # clean grounded
            mk(30, 300, 280, 4, 1108.0, 1108.0, 0x010008A6, False, max_lens=4),  # highest Y airborne
            mk(40, 400, 302, 4, 1108.0, 896.0, 0x0188088A, False, max_lens=5),   # Ascent05 lens falling
            mk(50, 500, 250, 5, 1300.0, 1300.0, 0x0C000232, True, a_presses=1, max_lens=5),  # illegal A press
        ]
        self.assertEqual(pick_best_evaluation(ev, "deepest")["archive_cell"]["cell"], 30)
        self.assertEqual(pick_best_evaluation(ev, "fastest-milestone")["archive_cell"]["cell"], 10)
        self.assertEqual(pick_best_evaluation(ev, "grounded")["archive_cell"]["cell"], 20)
        self.assertEqual(pick_best_evaluation(ev, "lens")["archive_cell"]["cell"], 40)

        with self.assertRaisesRegex(ValueError, "No 0xA-clean"):
            pick_best_evaluation([ev[-1]], "deepest", strict_0xa=True)

    def test_reference_polls_table_and_report_rendering(self):
        self.assertEqual(sorted(JONGYON_MILESTONE_POLLS.keys()), list(range(1, 65)))
        polls = [JONGYON_MILESTONE_POLLS[i] for i in range(1, 65)]
        self.assertTrue(all(a < b for a, b in itertools.pairwise(polls)))
        self.assertEqual((polls[0], polls[3], polls[4], polls[-1]), (22, 267, 464, 54512))

        ms_rows = build_milestone_table(
            [
                {
                    "milestone": 4,
                    "name": "Ascent04",
                    "min_y": 980,
                    "min_x": None,
                    "frame": 191,
                    "poll": 192,
                    "pos": (-6491.89, 980.0, 3690.0),
                    "action": "0x800034b",
                    "fv": 40.01,
                }
            ],
            JONGYON_MILESTONE_POLLS,
        )
        self.assertEqual(ms_rows[0]["delta_vs_jongyon"], -75)

        cmd = build_seed_command(
            out_m64=Path("/tmp/out.m64"),
            n_inputs=280,
            rom_path=Path("/tmp/abc_trials.z64"),
            wasm_path=Path("/tmp/sm64.wasm"),
        )
        self.assertIn("venturi_cli.py run", cmd)
        self.assertIn("--forbid-buttons A", cmd)
        self.assertIn("--trial-from 280", cmd)
        self.assertIn("--trial-goal zone:25.1", cmd)
        self.assertNotIn("target/release/atlas_search", cmd)

        md = format_markdown_report(
            {
                "archive": {"run_dir": "runs/demo/run", "total_cells": 10, "tree_nodes": 20},
                "select_mode": "deepest",
                "out_m64": "/tmp/out.m64",
                "out_sha256": "abc123",
                "selected": {
                    "archive_cell": {"cell": 5, "node": 12},
                    "wasm": {
                        "inputs": 280,
                        "a_presses": 0,
                        "milestone_reached": 4,
                        "grand_star": False,
                        "max_y": 1108.0,
                        "max_y_frame": 280,
                        "max_y_poll": 281,
                        "end_grounded": False,
                        "end_state": {
                            "level": 9,
                            "area": 1,
                            "pos": (-7303.7, 1108.0, 2467.0),
                            "vel": (-19.5, -2.0, -39.6),
                            "fv": 44.05,
                            "yaw": -28800,
                            "action": "0x10008a6",
                            "rng": 0x1E2D,
                            "gt": 281,
                        },
                    },
                },
                "milestone_table": ms_rows,
                "n64_verification": {"a_presses": 0},
                "parity": {"exact_match": True, "exact_xyz_action": 280, "inputs": 280, "first_differences": {}},
                "warnings": ["Demo warning"],
                "seed_command": cmd,
            }
        )
        self.assertIn("280/280 exact float32 XYZ", md)
        self.assertIn("Ascent04", md)
        self.assertIn("-75f", md)
        self.assertIn("Demo warning", md)

    @unittest.skipUnless(
        os.getenv("ABC_TRIALS_DIR") and os.getenv("ABC_TRIALS_V5_RUN"),
        "local ABC Trials ROM/WASM and v5 run archive required",
    )
    def test_live_v5_export_and_n64_parity(self):
        root = Path(os.environ["ABC_TRIALS_DIR"])
        v5_run = Path(os.environ["ABC_TRIALS_V5_RUN"])
        with tempfile.TemporaryDirectory() as tmp:
            out_m64 = Path(tmp) / "v5_test.m64"
            rep = export_and_verify(
                run_dir=v5_run,
                rom_path=root / "abc_trials.z64",
                wasm_path=root / "sm64_headless_abc_trials.wasm",
                out_m64=out_m64,
                select_mode="deepest",
                run_n64=True,
            )
            self.assertEqual(rep["selected"]["wasm"]["a_presses"], 0)
            self.assertEqual(rep["selected"]["wasm"]["milestone_reached"], 4)
            self.assertAlmostEqual(rep["selected"]["wasm"]["max_y"], 1108.0, places=3)
            self.assertTrue(rep["parity"]["exact_match"])
            self.assertEqual(rep["parity"]["first_differences"], {})
            self.assertEqual(rep["parity"]["exact_xyz_action"], rep["parity"]["inputs"])


if __name__ == "__main__":
    unittest.main()
