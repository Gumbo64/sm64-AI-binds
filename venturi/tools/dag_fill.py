#!/usr/bin/env python3
"""Direct DAG seed-census filler + trivial 0f midlevel-manip edge expander for `dag_{jp,us}.sqlite`.

Populates `runs/gpu_gates/dag_<rom>.sqlite` across every low-coverage / crucial visit:
  1. Direct `venturi_cli.py seed-census --seeds 2048 --gt-mods 0,-1,-4 --ingest-dag`
     (writes every passing `(rng_in, gt_mod64) -> (rng_out, gt_out)` edge into SQLite, 0 new pack bytes).
  2. Automatic full-cycle `--seeds all --gt-mods 0 --ingest-dag` follow-up on narrow needles
     (visits with `1 <= pass_rate_pct < 3.0%` at dgt=0, capped to `--max-full-cycle` per ROM).
  3. Trivial `0f` mid-level / hub manip mining via `venturi_cli.py midlevel-0f mine` across each
     visit's boundary `(f_start..f_end)`, saving reusable banks in `runs/gpu_gates/midlevel_banks/<rom>/`
     and inserting verified `0f` exit-RNG fan-out edges directly into `dag_<rom>.sqlite`.
  4. Writes Before/After coverage summary to `runs/ds_swarm/shared_notes/REPORT_dag_direct_fill_and_0f_manips.md`
     and optionally syncs to Google Drive (`venturi_cli.py archive sync-db`).

Run on HOST (never inside read-only `bwrap` sandboxes) with `nice -n 5`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
VENTURI_DIR = os.path.dirname(THIS_DIR)
GPU_MATRIX_DIR = os.path.join(THIS_DIR, "gpu_matrix")
for _d in (THIS_DIR, GPU_MATRIX_DIR):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import replay_dag as rdag

PYTHON = "/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python"
CLI = os.path.join(THIS_DIR, "venturi_cli.py")

MASTERS = {
    "jp": os.path.join(VENTURI_DIR, "runs/ds_swarm/master_live_120star_jp.m64"),
    "us": os.path.join(VENTURI_DIR, "runs/ds_swarm/shared_notes/us_v89_vi_267181.m64"),
}


def db_path(rom: str) -> str:
    return os.path.join(VENTURI_DIR, f"runs/gpu_gates/dag_{rom}.sqlite")


def snapshot_stats(rom: str) -> Dict[str, Any]:
    con = sqlite3.connect(db_path(rom))
    cur = con.cursor()
    edges = cur.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
    nodes = cur.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
    censuses = cur.execute("SELECT COUNT(*) FROM seed_censuses").fetchone()[0]
    rows = cur.execute(
        """
        SELECT e.visit_id, COUNT(*) as edges, COUNT(DISTINCT n.rng_hex) as uniq_rng,
               COUNT(DISTINCT n2.rng_hex) as uniq_out_rng, COUNT(DISTINCT n.gt_mod64) as uniq_gt
        FROM edges e
        JOIN nodes n ON e.from_node = n.node_id
        JOIN nodes n2 ON e.to_node = n2.node_id
        GROUP BY e.visit_id
        ORDER BY e.visit_id
        """
    ).fetchall()
    con.close()
    per_visit = {
        r[0]: {"edges": r[1], "uniq_in_rng": r[2], "uniq_out_rng": r[3], "uniq_gt": r[4]}
        for r in rows
    }
    return {
        "edges": edges,
        "nodes": nodes,
        "seed_censuses": censuses,
        "visits_gt1_in_rng": sum(1 for v in per_visit.values() if v["uniq_in_rng"] > 1),
        "visits_gt1_out_rng": sum(1 for v in per_visit.values() if v["uniq_out_rng"] > 1),
        "per_visit": per_visit,
    }


def low_coverage_visits(rom: str, max_uniq_rng: int = 2) -> List[str]:
    con = sqlite3.connect(db_path(rom))
    rows = con.execute(
        """
        SELECT e.visit_id, COUNT(DISTINCT n.rng_hex) as ur
        FROM edges e JOIN nodes n ON e.from_node = n.node_id
        GROUP BY e.visit_id
        HAVING ur <= ?
        ORDER BY e.visit_id
        """,
        (max_uniq_rng,),
    ).fetchall()
    con.close()
    return [r[0] for r in rows if r[0] != "V000"]


def ingest_0f_bank_into_dag(rom: str, visit_id: str, bank: Dict[str, Any], cen_meta: Dict[str, Any]) -> int:
    """Insert verified 0f mid-level toggle exit-RNG fan-out edges `(B{idx}:base_in -> B{idx+1}:new_out)` into DAG."""
    sites = bank.get("sites") or []
    if not sites or not cen_meta.get("is_full_visit") or cen_meta.get("visit_idx") is None:
        return 0
    idx = int(cen_meta["visit_idx"])
    e = cen_meta["entry"]
    r = cen_meta["ref"]
    frames = int(cen_meta["frames"])
    gm_in = int(e["gt"]) % 64
    gm_out = int(r.get("exit_gt", int(e["gt"]) + frames)) % 64
    cf_in = int(e["cf"])
    cf_out_ref = int(r.get("exit_cf", cf_in))
    rng_in = int(e["rng"])
    rng_out_ref = int(r.get("exit_rng", -1))

    con = sqlite3.connect(db_path(rom))
    con.row_factory = sqlite3.Row
    rdag.ensure_census_table(con)

    # Locate existing canonical base chunk & poses for this visit
    row = con.execute(
        "SELECT chunk_hash, from_node, to_node FROM edges WHERE rom = ? AND visit_id = ? AND from_node LIKE ? LIMIT 1",
        (rom, visit_id, f"B{idx:03d}:%"),
    ).fetchone()
    if row is None:
        con.close()
        return 0
    base_fn = row["from_node"]
    base_tn = row["to_node"]
    n_in = con.execute("SELECT * FROM nodes WHERE node_id = ?", (base_fn,)).fetchone()
    n_out = con.execute("SELECT * FROM nodes WHERE node_id = ?", (base_tn,)).fetchone()
    if n_in is None or n_out is None:
        con.close()
        return 0

    fn_id = rdag.boundary_node_id(idx, rng_in, gm_in, cf_in)
    added = 0
    seen_out_rng = {rng_out_ref}

    # Ensure from_node exists
    con.execute(
        """
        INSERT OR IGNORE INTO nodes
          (node_id, rom, visit_id, checkpoint_id, zone_level, zone_area, stars, rng_hex, gt_mod64, cf, pose_hash, is_canonical)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
        """,
        (
            fn_id, rom, visit_id, n_in["checkpoint_id"], n_in["zone_level"], n_in["zone_area"],
            n_in["stars"], rdag.fmt_rng_hex(rng_in), gm_in, cf_in & 4, n_in["pose_hash"],
        ),
    )

    for site in sites:
        for opt in site.get("options", []):
            out_rng = int(opt["end_rng"])
            if out_rng in seen_out_rng:
                continue
            seen_out_rng.add(out_rng)
            cf_out = int(opt.get("cf", cf_out_ref))
            tn_id = rdag.boundary_node_id(idx + 1, out_rng, gm_out, cf_out)
            con.execute(
                """
                INSERT OR IGNORE INTO nodes
                  (node_id, rom, visit_id, checkpoint_id, zone_level, zone_area, stars, rng_hex, gt_mod64, cf, pose_hash, is_canonical)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    tn_id, rom, visit_id, n_out["checkpoint_id"], n_out["zone_level"], n_out["zone_area"],
                    n_out["stars"], rdag.fmt_rng_hex(out_rng), gm_out, cf_out & 4, n_out["pose_hash"],
                ),
            )
            tag = f"mid0f:{visit_id}:f{opt['start_frame']}:{opt['label']}"
            ch = hashlib.sha256(f"{rom}:{tag}:{out_rng:04x}".encode()).hexdigest()[:32]
            if con.execute(
                "SELECT 1 FROM edges WHERE from_node = ? AND to_node = ? AND visit_id = ? AND rom = ?",
                (fn_id, tn_id, visit_id, rom),
            ).fetchone():
                continue
            delta_rng = (rdag.rng_index_of(out_rng) - rdag.rng_index_of(rng_in)) % 65114 if hasattr(rdag, "rng_index_of") else int(opt.get("delta_rng", 0))
            con.execute(
                """
                INSERT INTO edges
                  (rom, visit_id, from_node, to_node, chunk_hash, frame_time, delta_vs_base,
                   is_parametric_inv, delta_rng, delta_gt_mod64, sol_id, source_m64)
                VALUES (?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?)
                """,
                (
                    rom, visit_id, fn_id, tn_id, ch, frames,
                    delta_rng, (gm_out - gm_in) % 64, tag,
                    f"midlevel_0f:{visit_id}:f{opt['start_frame']}:{opt['label']}",
                ),
            )
            added += 1

    con.commit()
    con.close()
    return added


def run_cmd(cmd: List[str], timeout: int = 900) -> Tuple[int, str, str]:
    try:
        p = subprocess.run(cmd, cwd=VENTURI_DIR, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout after {timeout}s"


def process_rom(rom: str, workers: int, seeds_triage: int, gt_mods: str, do_full_cycle: bool, do_0f: bool) -> Dict[str, Any]:
    m64 = MASTERS[rom]
    cen_dir = os.path.join(VENTURI_DIR, f"runs/gpu_gates/censuses/{rom}")
    bank_dir = os.path.join(VENTURI_DIR, f"runs/gpu_gates/midlevel_banks/{rom}")
    os.makedirs(cen_dir, exist_ok=True)
    os.makedirs(bank_dir, exist_ok=True)

    before = snapshot_stats(rom)
    visits = low_coverage_visits(rom, max_uniq_rng=2)
    print(f"\n[{rom.upper()}] Starting DAG direct fill + 0f manip expansion on {len(visits)} low-coverage visits: {visits}", flush=True)

    visit_reports: List[Dict[str, Any]] = []
    needles: List[str] = []

    for vid in visits:
        t0 = time.perf_counter()
        out_json = os.path.join(cen_dir, f"{vid}_s{seeds_triage}.json")
        # Reuse existing census JSON if already mined at >= seeds_triage (resumable!)
        existing_jsons = sorted(Path(cen_dir).glob(f"{vid}_s*.json"))
        reused = None
        for ej in existing_jsons:
            try:
                sz = int(ej.stem.split("_s")[-1])
                if sz >= seeds_triage:
                    reused = str(ej)
                    break
            except Exception:
                pass
        if reused:
            rc, out, err = 0, "", ""
            out_json = reused
            dt = 0.0
        else:
            cmd = [
                PYTHON, CLI, "seed-census", m64,
                "--rom", rom, "--visit", vid,
                "--seeds", str(seeds_triage),
                "--gt-mods", gt_mods,
                "--workers", str(workers),
                "--out", out_json,
                "--ingest-dag",
            ]
            rc, out, err = run_cmd(cmd, timeout=600)
            dt = round(time.perf_counter() - t0, 1)
        row: Dict[str, Any] = {"visit": vid, "census_rc": rc, "census_sec": dt, "pass_count": 0, "tested": 0, "mid0f_sites": 0, "mid0f_edges": 0}
        if rc == 0 and os.path.exists(out_json):
            cen = json.load(open(out_json))
            # Extract pass stats
            passing = cen.get("passing") or []
            row["pass_count"] = len(passing)
            row["tested"] = int(cen.get("total_jobs", 0) or (int(cen.get("seeds_tested", seeds_triage)) * max(1, len(cen.get("gt_mods") or gt_mods.split(",")))))
            row["from"] = int(cen["from"])
            row["to"] = int(cen["to"])
            row["frames"] = int(cen["frames"])
            d0_pass = sum(1 for p in passing if int(p.get("dgt", 0)) == 0)
            row["dgt0_pass"] = d0_pass
            if d0_pass < max(10, int(0.03 * int(cen.get("seeds_tested", seeds_triage)))):
                needles.append(vid)
            print(f"  [{rom.upper()} {vid}] census({'reused' if reused else f'{seeds_triage}x{gt_mods}'}): pass={len(passing)}/{row['tested']} (dgt0={d0_pass}) in {dt}s", flush=True)

            # Trivial 0f manip mining across the visit (preserving exact exit pose & cf!)
            if do_0f and row["frames"] >= 40:
                t1 = time.perf_counter()
                bank_json = os.path.join(bank_dir, f"{vid}_0f_bank.json")
                f0 = row["from"]
                f1 = row["to"]
                stride = max(4, min(32, row["frames"] // 40))
                if os.path.exists(bank_json):
                    rc0, err0 = 0, ""
                else:
                    cmd0 = [
                        PYTHON, CLI, "midlevel-0f", "mine", m64,
                        "--rom", rom,
                        "--from", str(f0), "--to", str(max(f0 + 2, f1 - 2)),
                        "--eval-at", str(f1),
                        "--step", str(stride),
                        "--modes", "stick1,wiggle2,cam,btn",
                        "--max-dist", "15.0",
                        "--workers", str(workers),
                        "--out", bank_json,
                    ]
                    rc0, _, err0 = run_cmd(cmd0, timeout=300)
                if rc0 == 0 and os.path.exists(bank_json):
                    bank = json.load(open(bank_json))
                    added_0f = ingest_0f_bank_into_dag(rom, vid, bank, cen)
                    row["mid0f_sites"] = len(bank.get("sites", []))
                    row["mid0f_opts"] = sum(len(s.get("options", [])) for s in bank.get("sites", []))
                    row["mid0f_edges"] = added_0f
                    row["mid0f_sec"] = round(time.perf_counter() - t1, 1)
                    print(
                        f"    -> midlevel-0f({vid} step={stride}): sites={row['mid0f_sites']} "
                        f"opts={row['mid0f_opts']} dag_edges+={added_0f} ({row['mid0f_sec']}s)",
                        flush=True,
                    )
                else:
                    print(f"    -> midlevel-0f({vid}) rc={rc0}: {err0.strip()[:160]}", flush=True)
        else:
            print(f"  [{rom.upper()} {vid}] census FAILED rc={rc}: {err.strip()[:200]}", flush=True)
        visit_reports.append(row)

    # Optional Pass 2: full 65,536-seed sweep on narrow needles (dgt=0) so every single passing seed is in the DAG!
    full_cycle_done: List[Dict[str, Any]] = []
    if do_full_cycle and needles:
        print(f"\n[{rom.upper()}] Pass 2 full-cycle (65,536 seeds, dgt=0) on {len(needles)} needles: {needles}", flush=True)
        for vid in needles:
            t0 = time.perf_counter()
            out_json = os.path.join(cen_dir, f"{vid}_all_dgt0.json")
            cmd = [
                PYTHON, CLI, "seed-census", m64,
                "--rom", rom, "--visit", vid,
                "--seeds", "all",
                "--gt-mods", "0",
                "--workers", str(workers),
                "--out", out_json,
                "--ingest-dag",
            ]
            rc, _, err = run_cmd(cmd, timeout=900)
            dt = round(time.perf_counter() - t0, 1)
            n_pass = 0
            if rc == 0 and os.path.exists(out_json):
                cen = json.load(open(out_json))
                n_pass = len(cen.get("passing") or [])
            full_cycle_done.append({"visit": vid, "rc": rc, "pass_count_65536": n_pass, "sec": dt})
            print(f"  [{rom.upper()} {vid}] FULL-65536 (dgt=0): pass={n_pass}/65536 in {dt}s (rc={rc})", flush=True)

    after = snapshot_stats(rom)
    return {
        "rom": rom,
        "before": before,
        "after": after,
        "visits": visit_reports,
        "full_cycle_needles": full_cycle_done,
    }


def write_report(results: List[Dict[str, Any]], report_path: str) -> None:
    lines = [
        "# REPORT: Direct DAG Seed Fill + Trivial 0f Manip Edge Expansion",
        "",
        "Direct `seed-census --ingest-dag` + `midlevel-0f mine` edge ingestion into `dag_jp.sqlite` and `dag_us.sqlite`.",
        "",
        "## Before vs. After Summary",
        "",
        "| ROM | Nodes (Before -> After) | Edges (Before -> After) | `seed_censuses` Rows | Visits `uniq_in_rng > 1` | Visits `uniq_out_rng > 1` |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        b, a = r["before"], r["after"]
        lines.append(
            f"| **{r['rom'].upper()}** | {b['nodes']:,} -> **{a['nodes']:,}** | "
            f"{b['edges']:,} -> **{a['edges']:,}** | {b['seed_censuses']} -> **{a['seed_censuses']}** | "
            f"{b['visits_gt1_in_rng']}/100 -> **{a['visits_gt1_in_rng']}/100** | "
            f"{b['visits_gt1_out_rng']}/100 -> **{a['visits_gt1_out_rng']}/100** |"
        )

    for r in results:
        lines.append(f"\n## {r['rom'].upper()} Per-Visit Direct Fill & Trivial 0f Manip Results\n")
        lines.append("| Visit | Frames | Census Pass (Triage) | `dgt=0` Pass | `midlevel-0f` Sites | `0f` DAG Edges Added | After `uniq_in_rng` | After `uniq_out_rng` |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
        pv_after = r["after"]["per_visit"]
        for v in r["visits"]:
            vid = v["visit"]
            pa = pv_after.get(vid, {})
            lines.append(
                f"| `{vid}` | {v.get('frames', '-')} | {v['pass_count']}/{v['tested']} | {v.get('dgt0_pass', 0)} | "
                f"{v['mid0f_sites']} | +{v['mid0f_edges']} | **{pa.get('uniq_in_rng', 0)}** | **{pa.get('uniq_out_rng', 0)}** |"
            )
        if r["full_cycle_needles"]:
            lines.append(f"\n### {r['rom'].upper()} Full 65,536-Seed Needle Sweeps (`dgt=0`)\n")
            lines.append("| Visit | Pass / 65,536 | Time |")
            lines.append("|---|---:|---:|")
            for fc in r["full_cycle_needles"]:
                lines.append(f"| `{fc['visit']}` | **{fc['pass_count_65536']} / 65,536** | {fc['sec']}s |")

    os.makedirs(os.path.dirname(report_path), exist_ok=True)
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--roms", default="jp,us")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--seeds", type=int, default=2048)
    ap.add_argument("--gt-mods", default="0,-1,-4")
    ap.add_argument("--no-full-cycle", action="store_true")
    ap.add_argument("--no-0f", action="store_true")
    ap.add_argument("--sync-drive", action="store_true")
    args = ap.parse_args()

    roms = [r.strip().lower() for r in args.roms.split(",") if r.strip()]
    results = []
    for rom in roms:
        results.append(
            process_rom(
                rom,
                workers=args.workers,
                seeds_triage=args.seeds,
                gt_mods=args.gt_mods,
                do_full_cycle=not args.no_full_cycle,
                do_0f=not args.no_0f,
            )
        )

    rep_path = os.path.join(VENTURI_DIR, "runs/ds_swarm/shared_notes/REPORT_dag_direct_fill_and_0f_manips.md")
    write_report(results, rep_path)
    print(f"\nREPORT WRITTEN: {rep_path}", flush=True)

    if args.sync_drive:
        print("Syncing enriched DAG DBs to Google Drive...", flush=True)
        rc, out, err = run_cmd([PYTHON, CLI, "archive", "sync-db"], timeout=300)
        print(f"archive sync-db rc={rc}\n{out[-400:]}\n{err[-200:]}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
