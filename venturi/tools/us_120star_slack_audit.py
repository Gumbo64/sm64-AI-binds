#!/usr/bin/env python3
"""US 120-star full-run slack, castle-hub, pause, and -64f wrap-around audit tool.

Pure read-only Python/WASM/SQLite diagnostic helper (NO standalone searchers,
does NOT launch atlas_search, does NOT touch port 18099, ZERO RAM edits in any
exported .m64 — in-memory diagnostic pokes are strictly used for invariance checks
and never written to disk).
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import struct
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

VENTURI = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi")
SHARED = VENTURI / "runs/ds_swarm/shared_notes"
ROM_US = Path("/workspaces/sm64-combined/sm64-binds/baserom.us.z64")
ROM_JP = Path("/workspaces/sm64-combined/sm64-binds-jp/baserom.jp.z64")

US_V135 = SHARED / "us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64"
US_7310M = Path("/workspaces/sm64-combined/sm64-binds-jp/tas/tasvideos-7310M-120star.m64")
JP_V136 = SHARED / "jp_v136_astra_cf4_120star_129176_268096vi.m64"
US_K42 = SHARED / "seed_k42_30bags_101628.m64"
IL_CSV = VENTURI / "runs/ds_swarm/us_wr_v86/sheet_2026_comparison.csv"
DAG_US = VENTURI / "runs/gpu_gates/dag_us.sqlite"
SDB_US = VENTURI / "runs/gpu_gates/segment_db_us.json"

CASTLE_LEVELS = {6, 16, 26}
LVL_NAME = {
    4: "BBH", 5: "CCM", 6: "CASTLE", 7: "HMC", 8: "SSL", 9: "BoB",
    10: "SL", 11: "WDW", 12: "JRB", 13: "THI", 14: "TTC", 15: "RR",
    16: "GROUNDS", 17: "BitDW", 18: "VCutM", 19: "BitFS", 20: "SA",
    21: "BitS", 22: "LLL", 23: "DDD", 24: "WF", 25: "ENDING",
    26: "COURTYARD", 27: "PSS", 28: "CotMC", 29: "TotWC", 30: "B1",
    31: "WMotR", 33: "B2", 34: "B3", 36: "TTM",
}

sys.path.insert(0, str(VENTURI / "tools/jp_port"))
import jp_core as jc  # noqa: E402


def trace_movie(gen, cfg, m64_path: Path) -> Tuple[List[dict], Optional[int]]:
    """Replay a .m64 from Frame 0 and split into course-level visits."""
    g = gen.create_game()
    st = jc.FastState(g, cfg)
    _, pads = jc.load_m64(str(m64_path))
    n = len(pads)
    visits: List[dict] = []
    prev_lvl = -1
    prev_stars = 0
    cur_start = 0
    course_enter_f: Optional[int] = None
    course_lvl: Optional[int] = None
    in_course = False
    grand_star_f: Optional[int] = None
    start_stars = 0
    hub_ctrl = hub_idle = course_ctrl = course_idle = 0

    def flush(end_f: int):
        nonlocal cur_start, course_enter_f, course_lvl, in_course, start_stars
        nonlocal hub_ctrl, hub_idle, course_ctrl, course_idle
        visits.append({
            "idx": len(visits),
            "start_f": cur_start,
            "course_enter_f": course_enter_f,
            "end_f": end_f,
            "dur": end_f - cur_start,
            "hub_dur": (course_enter_f - cur_start) if course_enter_f is not None else (end_f - cur_start),
            "course_dur": (end_f - course_enter_f) if course_enter_f is not None else 0,
            "course_lvl": course_lvl,
            "course_name": LVL_NAME.get(course_lvl, str(course_lvl)),
            "stars_before": start_stars,
            "stars_after": st.stars,
            "hub_ctrl": hub_ctrl,
            "hub_idle": hub_idle,
            "course_ctrl": course_ctrl,
            "course_idle": course_idle,
            "end_cf": st.camera_selection_flags,
            "end_rng": st.rng,
            "end_gt": st.gt,
        })
        cur_start = end_f
        start_stars = st.stars
        course_enter_f = None
        course_lvl = None
        in_course = False
        hub_ctrl = hub_idle = course_ctrl = course_idle = 0

    for f in range(1, n + 1):
        g.step_game(pads[f - 1])
        lvl = st.level
        act = st.action
        if act == 0x00001909 and grand_star_f is None:
            grand_star_f = f
        if (prev_lvl in CASTLE_LEVELS or prev_lvl == -1) and lvl not in CASTLE_LEVELS and lvl > 0:
            if not in_course and f > 100:
                in_course = True
                course_enter_f = f
                course_lvl = lvl
        if in_course and lvl in CASTLE_LEVELS and prev_lvl not in CASTLE_LEVELS:
            flush(f)

        busy = st.busy()
        is_cut = (act & 0x1C0) == 0x100 or act == 0
        if not busy and not is_cut and st.dialog < 0:
            if not in_course:
                hub_ctrl += 1
                if act in (0x0C400201, 0x0C000203):
                    hub_idle += 1
            else:
                course_ctrl += 1
                if act in (0x0C400201, 0x0C000203):
                    course_idle += 1
        prev_lvl = lvl
        prev_stars = st.stars

    if n > cur_start:
        flush(n)
    return visits, grand_star_f


def probe_tail_invariance(gen, m64_path: Path, load_frame: int, dgts: List[int]) -> Dict[int, Tuple[int, int]]:
    """Diagnostic-only in-memory gt x RNG invariance check from a level load to Grand Star."""
    g = gen.create_game()
    st = jc.FastState(g, jc.US)
    _, pads = jc.load_m64(str(m64_path))
    for f in range(1, load_frame + 1):
        g.step_game(pads[f - 1])
    snap = jc.dump_mutable(gen, g)
    base_gt = st.gt
    base_rng = st.rng
    seeds = [base_rng, 0x0001, 0x1234, 0x4321, 0x7777, 0x9ABC, 0xCDEF, 0xFEDC]
    out: Dict[int, Tuple[int, int]] = {}
    for dgt in dgts:
        ok = 0
        for rs in seeds:
            jc.restore_mutable(gen, g, snap)
            st.refresh_base()
            jc.write_bytes(g, jc.US["gGlobalTimer"], struct.pack("<I", (base_gt + dgt) & 0xFFFFFFFF))
            jc.write_bytes(g, jc.US["gRandomSeed16"], struct.pack("<H", rs))
            gs_f = None
            for f in range(load_frame + 1, len(pads) + 1):
                g.step_game(pads[f - 1])
                if st.action == 0x00001909 and gs_f is None:
                    gs_f = f
                    break
            if gs_f == 128777 and st.stars == 120 and (st.camera_selection_flags & 4) == 4:
                ok += 1
        out[dgt] = (ok, len(seeds))
    return out


def parse_il_gaps(csv_path: Path) -> List[Tuple[str, int, int, int]]:
    """Return all stars where 2026 IL beats 7310M (diff < 0)."""
    gaps = []
    with csv_path.open(newline="") as fp:
        for row in csv.reader(fp):
            if len(row) >= 7:
                try:
                    il_f = int(row[2])
                    r26_f = int(row[4])
                    diff = int(row[6])
                    if diff < 0:
                        gaps.append((row[0], il_f, r26_f, diff))
                except ValueError:
                    continue
    return gaps


def main() -> int:
    ap = argparse.ArgumentParser(description="US 120-star full-run slack & hub audit")
    ap.add_argument("--summary", action="store_true", help="Run full US v135 vs 7310M vs k42 vs IL summary")
    ap.add_argument("--endgame-inv", action="store_true", help="Verify V098/V099 dgt x RNG invariance")
    args = ap.parse_args()
    if not (args.summary or args.endgame_inv):
        args.summary = True

    gen_us = jc.SM64GameGenerator.new(ROM_US.read_bytes())

    if args.summary:
        v135, gs135 = trace_movie(gen_us, jc.US, US_V135)
        v7310, gs7310 = trace_movie(gen_us, jc.US, US_7310M)
        vk42, _ = trace_movie(gen_us, jc.US, US_K42)
        print(f"US v135:  {len(v135)} course-entries, Grand Star first_hit@{gs135}")
        print(f"US 7310M: {len(v7310)} course-entries, Grand Star first_hit@{gs7310} (v135 delta={gs135 - gs7310:+d}f)")
        print("Visits changed in v135 vs 7310M:")
        for u, r in zip(v135, v7310):
            if u["dur"] != r["dur"]:
                print(f"  #{u['idx']:>3} {u['course_name']:<6} {u['start_f']}..{u['end_f']} delta={u['dur']-r['dur']:+d}f")
        print("Visits changed in k42 vs v135 (pre-SL):")
        tot = 0
        for u, k in zip(v135, vk42[:-1]):
            if k["dur"] != u["dur"]:
                d = k["dur"] - u["dur"]
                tot += d
                print(f"  #{u['idx']:>3} {u['course_name']:<6} {u['start_f']}..{u['end_f']} delta={d:+d}f (hub={k['hub_dur']-u['hub_dur']:+d}, crs={k['course_dur']-u['course_dur']:+d})")
        print(f"  Net k42 pre-SL delta: {tot:+d}f")
        if IL_CSV.exists():
            print("2026 IL gaps vs 7310M:")
            for name, il_f, r26_f, diff in parse_il_gaps(IL_CSV):
                print(f"  {name:<48} IL={il_f:>4} 7310M={r26_f:>4} diff={diff:+d}f")
        if DAG_US.exists():
            conn = sqlite3.connect(str(DAG_US))
            cur = conn.cursor()
            neg = cur.execute("SELECT visit_id, min(delta_vs_base), count(*) FROM edges WHERE delta_vs_base < 0 GROUP BY visit_id ORDER BY min(delta_vs_base)").fetchall()
            print("DAG US negative-delta edges (vs 7310M base):", neg)

    if args.endgame_inv:
        print("V098 WMotR+V099 BitS+B3 invariance from L31A1 load f=124,573:", probe_tail_invariance(gen_us, US_V135, 124573, [0, -1, -2, -3]))
        print("V099 BitS+B3 invariance from L21A1 load f=126,202:", probe_tail_invariance(gen_us, US_V135, 126202, [0, -1, -2, -3, -4, -5]))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
