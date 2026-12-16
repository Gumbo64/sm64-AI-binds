#!/usr/bin/env python3
"""DAG-Optimized Content-Addressed Replay Cache (`tools/gpu_matrix/replay_dag.py`).

Replaces flat per-slice file scanning with an indexed SQLite DAG + append-only
content-addressed per-visit packfiles (`runs/gpu_gates/packs/{jp,us}/Vxxx.pack`)
synced cleanly to `gdrive:sm64_rclone/`:

  - Metadata / Index (tiny, instant `< 1 ms` queries, ZERO replay bytes):
      `runs/gpu_gates/dag_{jp,us}.sqlite`
      -> `gdrive:sm64_rclone/hashmaps/dag_{jp,us}.sqlite`
  - Content-Addressed Packfiles (deduplicated prefix/suffix raw 4B/frame pads):
      `runs/gpu_gates/packs/{jp,us}/Vxxx.pack`
      -> `gdrive:sm64_rclone/replays/packs/{jp,us}/Vxxx.pack`

Key properties:
  1. Unified `edges` table handles concrete boundary transitions, sub-segment
     prefix/divergent/suffix edges, AND parametric invariant edges
     (`is_parametric_inv=1`, carrying `delta_rng`, `delta_gt_mod64`, `frame_time`).
  2. Actionable visits share whole chunks by SHA-256. Legacy partitions
     also deduplicate common prefixes and suffixes of at least 16 frames.
  3. On-demand byte-exact `.m64` reconstruction: fetches ONLY the needed
     `(pack_id, byte_offset, byte_len)` slices (locally or on-demand from
     `gdrive:sm64_rclone/replays/packs/{rom}/` via `rclone`).

Subcommands:
  - `bootstrap --rom jp|us`
  - `query --rom jp|us [--visit Vxxx] [--zone L.A] [--in-rng 0x....] [--in-gt N]`
  - `reconstruct --rom jp|us (--edges e1,e2,... | --sols s1,s2,... | --master) --out FILE.m64`
  - `stats --rom jp|us [--json]`
  - `sync --rom jp|us|both`
  - `self-test`
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(THIS_DIR)
BASE_DIR = os.path.dirname(TOOLS_DIR)
GATES_DIR = os.path.join(BASE_DIR, "runs", "gpu_gates")
PACKS_ROOT = os.path.join(GATES_DIR, "packs")

GDRIVE_REMOTE_ROOT = "gdrive:sm64_rclone"
MIN_SPLIT_FRAMES = 16
FRAME_BYTES = 4
SCHEMA_VERSION = "venturi_replay_dag_v1"

# Canonical M64 CRC32 + Country codes (mirrors tools/jp_port/jp_core.py)
ROM_HEADER_META = {
    "jp": (0x4EAA3D0E, 0x004A),
    "us": (0x635A2BFF, 0x0045),
}


# ---------------------------------------------------------------------------
# Path & Formatting Helpers
# ---------------------------------------------------------------------------

def dag_db_path(rom: str, gates_dir: str = GATES_DIR) -> str:
    return os.path.join(gates_dir, f"dag_{rom}.sqlite")


def seg_db_path(rom: str, gates_dir: str = GATES_DIR) -> str:
    return os.path.join(gates_dir, f"segment_db_{rom}.json")


def packs_dir(rom: str, packs_root: str = PACKS_ROOT) -> str:
    return os.path.join(packs_root, rom)


def fmt_rng_hex(val: int) -> str:
    return f"0x{int(val) & 0xFFFF:04x}"


def parse_rng_hex(text: str) -> str:
    s = str(text).strip().lower()
    val = int(s, 16) if s.startswith("0x") else int(s, 0)
    return fmt_rng_hex(val)


def pose_hash_of(pos: Sequence[float], sf: int = 0, cs: str = "") -> str:
    payload = f"{[round(float(x), 2) for x in pos]}|{int(sf)}|{cs}".encode("ascii")
    return hashlib.sha256(payload).hexdigest()[:16]


def chunk_sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def resolve_local_path(rel_or_abs: str, base_dir: str = BASE_DIR) -> str:
    if os.path.isabs(rel_or_abs):
        return rel_or_abs
    return os.path.normpath(os.path.join(base_dir, rel_or_abs))


def longest_common_prefix_frames(a: bytes, b: bytes) -> int:
    """Exact longest common prefix length in 4-byte frame units."""
    n = min(len(a), len(b)) // FRAME_BYTES
    # Fast binary-search over 4-byte frame boundaries (O(log N) C-level memcmp!)
    lo, hi = 0, n
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if a[: mid * FRAME_BYTES] == b[: mid * FRAME_BYTES]:
            lo = mid
        else:
            hi = mid - 1
    return lo


def longest_common_suffix_frames(a: bytes, b: bytes, max_frames: int) -> int:
    """Exact longest common suffix length in 4-byte frame units, capped at `max_frames`."""
    n = min(max_frames, len(a) // FRAME_BYTES, len(b) // FRAME_BYTES)
    if n <= 0:
        return 0
    la, lb = len(a), len(b)
    lo, hi = 0, n
    while lo < hi:
        mid = (lo + hi + 1) // 2
        span = mid * FRAME_BYTES
        if a[la - span :] == b[lb - span :]:
            lo = mid
        else:
            hi = mid - 1
    return lo


# ---------------------------------------------------------------------------
# SQLite Schema Initialization & Connection
# ---------------------------------------------------------------------------

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS nodes (
    node_id       TEXT PRIMARY KEY,
    rom           TEXT NOT NULL,
    visit_id      TEXT NOT NULL,
    checkpoint_id TEXT NOT NULL,
    zone_level    INTEGER NOT NULL,
    zone_area     INTEGER NOT NULL,
    stars         INTEGER NOT NULL,
    rng_hex       TEXT NOT NULL,
    gt_mod64      INTEGER NOT NULL,
    cf            INTEGER NOT NULL,
    pose_hash     TEXT NOT NULL,
    is_canonical  INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_nodes_lookup
    ON nodes (visit_id, checkpoint_id, rng_hex, gt_mod64, cf);
CREATE INDEX IF NOT EXISTS idx_nodes_zone
    ON nodes (zone_level, zone_area, visit_id);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_hash  TEXT PRIMARY KEY,
    rom         TEXT NOT NULL,
    visit_id    TEXT NOT NULL,
    pack_id     TEXT NOT NULL,
    byte_offset INTEGER NOT NULL,
    byte_len    INTEGER NOT NULL,
    num_frames  INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chunks_visit
    ON chunks (visit_id, pack_id);

CREATE TABLE IF NOT EXISTS edges (
    edge_id           TEXT PRIMARY KEY,
    rom               TEXT NOT NULL,
    visit_id          TEXT NOT NULL,
    from_node         TEXT NOT NULL,
    to_node           TEXT NOT NULL,
    chunk_hash        TEXT NOT NULL,
    frame_time        INTEGER NOT NULL,
    delta_vs_base     INTEGER NOT NULL DEFAULT 0,
    is_parametric_inv INTEGER NOT NULL DEFAULT 0,
    delta_rng         INTEGER NOT NULL DEFAULT 0,
    delta_gt_mod64    INTEGER NOT NULL DEFAULT 0,
    sol_id            TEXT NOT NULL,
    source_m64        TEXT NOT NULL,
    dur_vis           INTEGER,
    lag_vis           INTEGER,
    vi_measured       INTEGER DEFAULT 0,
    FOREIGN KEY (from_node) REFERENCES nodes(node_id),
    FOREIGN KEY (to_node) REFERENCES nodes(node_id),
    FOREIGN KEY (chunk_hash) REFERENCES chunks(chunk_hash)
);

CREATE INDEX IF NOT EXISTS idx_edges_from ON edges (visit_id, from_node);
CREATE INDEX IF NOT EXISTS idx_edges_to   ON edges (visit_id, to_node);
CREATE INDEX IF NOT EXISTS idx_edges_time ON edges (visit_id, frame_time);
CREATE INDEX IF NOT EXISTS idx_edges_sol  ON edges (sol_id);

CREATE TABLE IF NOT EXISTS solution_paths (
    sol_id     TEXT NOT NULL,
    seq_idx    INTEGER NOT NULL,
    edge_id    TEXT NOT NULL,
    visit_id   TEXT NOT NULL,
    span_start INTEGER NOT NULL,
    span_end   INTEGER NOT NULL,
    is_base    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (sol_id, seq_idx),
    FOREIGN KEY (edge_id) REFERENCES edges(edge_id)
);

CREATE INDEX IF NOT EXISTS idx_sol_paths_visit
    ON solution_paths (visit_id, is_base, sol_id);
"""

# Non-breaking add-on table (created on demand in existing DBs by `ensure_census_table`).
CENSUS_SQL = """
CREATE TABLE IF NOT EXISTS seed_censuses (
    rom                TEXT NOT NULL,
    visit_id           TEXT NOT NULL,
    gt_mod64           INTEGER NOT NULL,
    ref_chunk_hash     TEXT NOT NULL,
    dgt                INTEGER NOT NULL DEFAULT 0,
    win_from           INTEGER NOT NULL,
    win_to             INTEGER NOT NULL,
    exit_tol           INTEGER NOT NULL DEFAULT 0,
    seeds_tested       INTEGER NOT NULL,
    pass_count         INTEGER NOT NULL,
    pass_rate          REAL NOT NULL,
    top_div_frame      INTEGER,
    top_div_json       TEXT NOT NULL,
    passing_seeds_json TEXT NOT NULL,
    edges_added        INTEGER NOT NULL DEFAULT 0,
    source_m64         TEXT NOT NULL,
    created_at         TEXT NOT NULL,
    entry_mode         INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (rom, visit_id, gt_mod64, ref_chunk_hash)
);
CREATE INDEX IF NOT EXISTS idx_seed_censuses_visit ON seed_censuses (visit_id, pass_rate);
"""
CENSUS_SOL_PREFIX = "census:"


def ensure_census_table(conn: sqlite3.Connection) -> None:
    conn.executescript(CENSUS_SQL)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(seed_censuses)")}
    if "entry_mode" not in cols:  # v112: TTC gTTCSpeedSetting / WDW water tier is part of the seed key
        conn.execute("ALTER TABLE seed_censuses ADD COLUMN entry_mode INTEGER NOT NULL DEFAULT 0")


def open_dag(db_path: str, *, create: bool = False) -> sqlite3.Connection:
    if create:
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    elif not os.path.isfile(db_path):
        raise FileNotFoundError(f"DAG SQLite DB not found: {db_path}")
    read_only = False
    if not create and not os.access(db_path, os.W_OK):
        conn = sqlite3.connect(
            f"file:{os.path.abspath(db_path)}?mode=ro&immutable=1", uri=True
        )
        read_only = True
    else:
        try:
            conn = sqlite3.connect(db_path)
        except sqlite3.OperationalError:
            if create:
                raise
            conn = sqlite3.connect(
                f"file:{os.path.abspath(db_path)}?mode=ro&immutable=1", uri=True
            )
            read_only = True
    conn.row_factory = sqlite3.Row
    if create:
        conn.executescript(SCHEMA_SQL)
    if not read_only:
        ensure_vi_columns(conn)
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='edges'").fetchone():
            ensure_census_table(conn)
    return conn


# ---------------------------------------------------------------------------
# Packfile Store (Append-Only Content-Addressed Per-Visit `.pack`)
# ---------------------------------------------------------------------------

class PackStore:
    """Atomic, content-addressed append-only per-visit packfile manager.

    Guarantees crash & exception atomicity across `.pack` files and the SQLite
    `chunks` table:
    - On init, truncates any orphaned trailing bytes in `{visit_id}.pack` past
      the highest committed `byte_offset + byte_len` in SQLite (recovering cleanly
      from a prior hard `SIGKILL`).
    - `with pstore.transaction():` snapshots pre-transaction `.pack` sizes and
      in-memory index entries, flushes + `os.fsync`s every modified `.pack` file
      BEFORE `conn.commit()`, and on any exception rolls back SQLite and
      truncates/unlinks every uncommitted `.pack` append.
    """

    def __init__(self, conn: sqlite3.Connection, rom: str, pdir: str):
        self.conn = conn
        self.rom = rom
        self.pdir = pdir
        os.makedirs(self.pdir, exist_ok=True)
        self._known: Dict[str, Tuple[str, int, int, int]] = {}
        self._pack_sizes: Dict[str, int] = {}
        for row in conn.execute(
            "SELECT chunk_hash, pack_id, byte_offset, byte_len, num_frames FROM chunks WHERE rom = ?",
            (rom,),
        ):
            self._known[row["chunk_hash"]] = (
                row["pack_id"],
                int(row["byte_offset"]),
                int(row["byte_len"]),
                int(row["num_frames"]),
            )
            end = int(row["byte_offset"]) + int(row["byte_len"])
            if end > self._pack_sizes.get(row["pack_id"], 0):
                self._pack_sizes[row["pack_id"]] = end
        # Crash recovery: trim any uncommitted trailing bytes from a prior hard kill.
        if os.path.isdir(self.pdir):
            for fname in os.listdir(self.pdir):
                if not fname.endswith(".pack"):
                    continue
                ppath = os.path.join(self.pdir, fname)
                if not os.path.isfile(ppath):
                    continue
                committed = self._pack_sizes.get(fname, 0)
                actual = os.path.getsize(ppath)
                if actual > committed:
                    if committed == 0:
                        os.remove(ppath)
                    else:
                        with open(ppath, "r+b") as fp:
                            fp.truncate(committed)
                            fp.flush()
                            os.fsync(fp.fileno())
        self._tx_orig_sizes: Optional[Dict[str, Optional[int]]] = None
        self._tx_added_hashes: Optional[List[str]] = None
        self._tx_touched_packs: Optional[Set[str]] = None
        self.raw_bytes_submitted = 0
        self.new_bytes_written = 0
        self.dedup_hits = 0

    def transaction(self):
        """Atomic context manager spanning `.pack` appends and SQLite rows."""
        store = self

        class _PackTx:
            def __enter__(self_tx):
                if store._tx_orig_sizes is not None:
                    raise RuntimeError("Nested PackStore.transaction() is not supported")
                store._tx_orig_sizes = {}
                store._tx_added_hashes = []
                store._tx_touched_packs = set()
                if not store.conn.in_transaction:
                    store.conn.execute("BEGIN IMMEDIATE")
                return store

            def __exit__(self_tx, exc_type, exc, tb):
                orig_sizes = store._tx_orig_sizes or {}
                added_hashes = store._tx_added_hashes or []
                touched = store._tx_touched_packs or set()
                store._tx_orig_sizes = None
                store._tx_added_hashes = None
                store._tx_touched_packs = None
                if exc_type is None:
                    try:
                        # Durable ordering: fsync every touched pack BEFORE committing SQLite!
                        for pid in touched:
                            ppath = os.path.join(store.pdir, pid)
                            if os.path.isfile(ppath):
                                with open(ppath, "r+b") as fp:
                                    fp.flush()
                                    os.fsync(fp.fileno())
                        store.conn.commit()
                        return False
                    except BaseException:
                        exc_type = RuntimeError
                        # Fall through to rollback below and re-raise!
                        store._rollback_tx(orig_sizes, added_hashes)
                        raise
                store._rollback_tx(orig_sizes, added_hashes)
                return False

        return _PackTx()

    def _rollback_tx(self, orig_sizes: Dict[str, Optional[int]], added_hashes: List[str]) -> None:
        try:
            self.conn.rollback()
        except Exception:
            pass
        for h in added_hashes:
            self._known.pop(h, None)
        for pid, prev_sz in orig_sizes.items():
            ppath = os.path.join(self.pdir, pid)
            if prev_sz is None or prev_sz == 0:
                self._pack_sizes.pop(pid, None)
                if os.path.exists(ppath):
                    try:
                        os.remove(ppath)
                    except OSError:
                        pass
            else:
                self._pack_sizes[pid] = prev_sz
                if os.path.isfile(ppath):
                    with open(ppath, "r+b") as fp:
                        fp.truncate(prev_sz)
                        fp.flush()
                        os.fsync(fp.fileno())

    def put(self, visit_id: str, raw: bytes) -> str:
        """Store `raw` once (deduped by sha256) in `{visit_id}.pack` and return `chunk_hash`."""
        if len(raw) % FRAME_BYTES != 0:
            raise ValueError(f"Chunk length {len(raw)} for {visit_id} is not a multiple of {FRAME_BYTES}")
        h = chunk_sha256(raw)
        self.raw_bytes_submitted += len(raw)
        if h in self._known:
            self.dedup_hits += 1
            return h
        pack_id = f"{visit_id}.pack"
        pack_path = os.path.join(self.pdir, pack_id)
        offset = self._pack_sizes.get(pack_id)
        if offset is None:
            offset = os.path.getsize(pack_path) if os.path.isfile(pack_path) else 0
        if self._tx_orig_sizes is not None and pack_id not in self._tx_orig_sizes:
            self._tx_orig_sizes[pack_id] = offset if os.path.isfile(pack_path) else None
        with open(pack_path, "ab") as fp:
            fp.write(raw)
            fp.flush()
            if self._tx_touched_packs is None:
                os.fsync(fp.fileno())
        nframes = len(raw) // FRAME_BYTES
        self._pack_sizes[pack_id] = offset + len(raw)
        self._known[h] = (pack_id, offset, len(raw), nframes)
        if self._tx_added_hashes is not None:
            self._tx_added_hashes.append(h)
        if self._tx_touched_packs is not None:
            self._tx_touched_packs.add(pack_id)
        self.new_bytes_written += len(raw)
        self.conn.execute(
            """
            INSERT INTO chunks (chunk_hash, rom, visit_id, pack_id, byte_offset, byte_len, num_frames)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (h, self.rom, visit_id, pack_id, offset, len(raw), nframes),
        )
        return h


# ---------------------------------------------------------------------------
# Node & Edge Builders
# ---------------------------------------------------------------------------

def boundary_node_id(b_idx: int, rng: int, gt_mod64: int, cf: int) -> str:
    return f"B{b_idx:03d}:{fmt_rng_hex(rng)}:gt{int(gt_mod64) % 64:02d}:cf{int(cf) & 4}"


def split_node_id(visit_id: str, frame_off: int) -> str:
    return f"S:{visit_id}:f{frame_off:05d}"


def upsert_node(
    conn: sqlite3.Connection,
    *,
    node_id: str,
    rom: str,
    visit_id: str,
    checkpoint_id: str,
    zone_level: int,
    zone_area: int,
    stars: int,
    rng_hex: str,
    gt_mod64: int,
    cf: int,
    pose_hash: str,
    is_canonical: int,
) -> None:
    conn.execute(
        """
        INSERT INTO nodes (
            node_id, rom, visit_id, checkpoint_id, zone_level, zone_area,
            stars, rng_hex, gt_mod64, cf, pose_hash, is_canonical
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(node_id) DO UPDATE SET
            is_canonical = MAX(nodes.is_canonical, excluded.is_canonical)
        """,
        (
            node_id,
            rom,
            visit_id,
            checkpoint_id,
            int(zone_level),
            int(zone_area),
            int(stars),
            rng_hex,
            int(gt_mod64) % 64,
            int(cf),
            pose_hash,
            int(is_canonical),
        ),
    )


def insert_edge(
    conn: sqlite3.Connection,
    *,
    edge_id: str,
    rom: str,
    visit_id: str,
    from_node: str,
    to_node: str,
    chunk_hash: str,
    frame_time: int,
    delta_vs_base: int,
    is_parametric_inv: int,
    delta_rng: int,
    delta_gt_mod64: int,
    sol_id: str,
    source_m64: str,
    dur_vis: Optional[int] = None,
    lag_vis: Optional[int] = None,
    vi_measured: int = 0,
) -> None:
    """Insert an edge; unmeasured edges get `dur_vis = 2 * frame_time`, `lag_vis = 0`."""
    conn.execute(
        """
        INSERT OR REPLACE INTO edges (
            edge_id, rom, visit_id, from_node, to_node, chunk_hash,
            frame_time, delta_vs_base, is_parametric_inv, delta_rng,
            delta_gt_mod64, sol_id, source_m64, dur_vis, lag_vis, vi_measured
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            edge_id,
            rom,
            visit_id,
            from_node,
            to_node,
            chunk_hash,
            int(frame_time),
            int(delta_vs_base),
            int(is_parametric_inv),
            int(delta_rng),
            int(delta_gt_mod64) % 64,
            sol_id,
            source_m64,
            int(dur_vis) if dur_vis is not None else 2 * int(frame_time),
            int(lag_vis) if lag_vis is not None else 0,
            int(vi_measured),
        ),
    )


# ---------------------------------------------------------------------------
# Dual-Objective Costs: frames vs real-N64 VIs (`dur_vis`, `lag_vis`)
# ---------------------------------------------------------------------------
#
# Every edge carries `frame_time` (input frames, = dur_frames) plus
# `dur_vis` / `lag_vis` / `vi_measured`. Real N64 hardware renders at 30 fps
# (2 VIs per input frame) when no lag occurs, so an UNMEASURED edge has the
# effective cost `dur_vis = 2 * frame_time`, `lag_vis = 0`. Queries always use
# `COALESCE(...)` so legacy rows with NULLs still resolve correctly.
#
# `update-vi` (alias `score-vi`) MATCH KEY (most robust key for this schema):
#   A VI measurement is per *visit* of a concrete movie, while DAG edges may be
#   prefix/divergent/suffix sub-chunks shared between solutions. We therefore
#   match measurements to *solutions* (`solution_paths.sol_id`), not raw edges:
#     key = (span visit indices `span_start..span_end` (from `Vxxx` ids),
#            SUM(measured dur_frames over the span) == SUM(edge frame_time of the sol),
#            sol `source_m64` == measured `movie` (realpath OR basename match))
#   `--loose` drops the source_m64 requirement (prefers `{Vxxx}_base`, else
#   requires a UNIQUE same-duration candidate). The solution's measured VIs are
#   written onto its OWNED edges (`edges.sol_id == sol_id`) after subtracting
#   the effective VIs of edges it borrows from other solutions (shared
#   prefix/suffix); owned edges split the remainder proportionally to frames
#   (cumulative rounding => exact sum). Unsplit whole-visit edges get the exact
#   measured values. Only legacy DAGs propagate these to probe transfers.

OBJECTIVES = ("frames", "vi")
VIS_EXPR = "COALESCE(e.dur_vis, 2 * e.frame_time)"
LAG_EXPR = "COALESCE(e.lag_vis, 0)"
VI_COLUMNS: Tuple[Tuple[str, str], ...] = (
    ("dur_vis", "INTEGER"),
    ("lag_vis", "INTEGER"),
    ("vi_measured", "INTEGER DEFAULT 0"),
)


def ensure_vi_columns(conn: sqlite3.Connection) -> List[str]:
    """Backward-compatible migration: add missing `dur_vis/lag_vis/vi_measured` columns to `edges`."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='edges'").fetchone():
        return []
    have = {r[1] for r in conn.execute("PRAGMA table_info(edges)")}
    added: List[str] = []
    for name, decl in VI_COLUMNS:
        if name not in have:
            conn.execute(f"ALTER TABLE edges ADD COLUMN {name} {decl}")
            added.append(name)
    if added:
        conn.execute("UPDATE edges SET dur_vis = 2 * frame_time WHERE dur_vis IS NULL")
        conn.execute("UPDATE edges SET lag_vis = 0 WHERE lag_vis IS NULL")
        conn.execute("UPDATE edges SET vi_measured = 0 WHERE vi_measured IS NULL")
        conn.commit()
    return added


def objective_cost(row: Dict[str, Any], objective: str) -> int:
    if objective == "frames":
        return int(row["frame_time"])
    if objective == "vi":
        dv = row.get("dur_vis")
        return int(dv) if dv is not None else 2 * int(row["frame_time"])
    raise ValueError(f"Unknown objective `{objective}` (expected one of {OBJECTIVES})")


def _set_edge_vi(conn: sqlite3.Connection, edge_id: str, dur_vis: int, lag_vis: int) -> None:
    conn.execute(
        "UPDATE edges SET dur_vis = ?, lag_vis = ?, vi_measured = 1 WHERE edge_id = ?",
        (int(dur_vis), max(0, int(lag_vis)), edge_id),
    )


def _apportion(total: int, weights: Sequence[int]) -> List[int]:
    """Split integer `total` across `weights` with cumulative rounding (exact sum)."""
    wsum = sum(weights)
    if not weights:
        return []
    if wsum <= 0:
        out = [0] * len(weights)
        out[-1] = total
        return out
    out: List[int] = []
    acc_w = 0
    acc_v = 0
    for w in weights:
        acc_w += w
        tgt = (total * acc_w + wsum // 2) // wsum
        out.append(tgt - acc_v)
        acc_v = tgt
    return out


def _actionable_dag(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT value FROM meta WHERE key='boundary_mode'").fetchone()
    return row is not None and row[0] == "castle_actionable"


def apply_vi_to_solution(
    conn: sqlite3.Connection,
    sol_id: str,
    dur_vis: int,
    lag_vis: int,
    *,
    dur_frames: Optional[int] = None,
) -> List[str]:
    """Write a whole-solution VI measurement onto its DAG edges (see MATCH KEY notes). Returns updated edge ids."""
    rows = [
        dict(r)
        for r in conn.execute(
            f"""
            SELECT sp.edge_id, e.sol_id AS owner, e.frame_time,
                   {VIS_EXPR} AS dur_vis, {LAG_EXPR} AS lag_vis
            FROM solution_paths sp JOIN edges e ON e.edge_id = sp.edge_id
            WHERE sp.sol_id = ? ORDER BY sp.seq_idx ASC
            """,
            (sol_id,),
        )
    ]
    if not rows:
        # No solution path: fall back to whole-solution edges owned by sol_id with matching frame_time
        rows = [
            dict(r)
            for r in conn.execute(
                f"SELECT e.edge_id, e.sol_id AS owner, e.frame_time, {VIS_EXPR} AS dur_vis, {LAG_EXPR} AS lag_vis "
                "FROM edges e WHERE e.sol_id = ? ORDER BY e.edge_id",
                (sol_id,),
            )
        ]
        if dur_frames is not None:
            rows = [r for r in rows if int(r["frame_time"]) == int(dur_frames)]
        if not rows:
            raise KeyError(f"Solution `{sol_id}` not found in DAG")
        for r in rows:
            _set_edge_vi(conn, r["edge_id"], dur_vis, lag_vis)
        return [r["edge_id"] for r in rows]

    total_f = sum(int(r["frame_time"]) for r in rows)
    if dur_frames is not None and int(dur_frames) != total_f:
        raise ValueError(f"Solution `{sol_id}` spans {total_f}f but measurement has dur_frames={dur_frames}")
    owned = [r for r in rows if r["owner"] == sol_id]
    borrowed = [r for r in rows if r["owner"] != sol_id]
    rem_vis = int(dur_vis) - sum(int(r["dur_vis"]) for r in borrowed)
    rem_lag = int(lag_vis) - sum(int(r["lag_vis"]) for r in borrowed)
    if not owned or rem_vis < 0 or rem_lag < 0:
        owned, rem_vis, rem_lag = rows, int(dur_vis), int(lag_vis)
    weights = [int(r["frame_time"]) for r in owned]
    vis_parts = _apportion(rem_vis, weights)
    lag_parts = _apportion(rem_lag, weights)
    updated: List[str] = []
    for r, dv, lv in zip(owned, vis_parts, lag_parts):
        _set_edge_vi(conn, r["edge_id"], dv, lv)
        updated.append(r["edge_id"])
    # Probe transfers use different entry states. A VI trace measures only
    # the played run, even when a probe used identical controller inputs.
    if _actionable_dag(conn):
        return updated
    # Whole-solution sibling edges (e.g. `@t` transfer-map edges) with identical frame_time
    in_path = {r["edge_id"] for r in rows}
    for r in conn.execute("SELECT edge_id FROM edges WHERE sol_id = ? AND frame_time = ?", (sol_id, total_f)):
        if r["edge_id"] not in in_path:
            _set_edge_vi(conn, r["edge_id"], dur_vis, lag_vis)
            updated.append(r["edge_id"])
    return updated


def update_edge_vi(conn: sqlite3.Connection, edge_id_or_key: str, dur_vis: int, lag_vis: int) -> List[str]:
    """Set measured VIs on a single edge (by `edge_id`) or on a whole solution (by `sol_id`)."""
    if conn.execute("SELECT 1 FROM edges WHERE edge_id = ?", (edge_id_or_key,)).fetchone():
        _set_edge_vi(conn, edge_id_or_key, dur_vis, lag_vis)
        return [edge_id_or_key]
    return apply_vi_to_solution(conn, edge_id_or_key, dur_vis, lag_vis)


def _visit_index(vid: Any, fallback: int) -> int:
    s = str(vid).strip()
    if s[:1] in ("V", "v") and s[1:].isdigit():
        return int(s[1:])
    if s.isdigit():
        return int(s)
    return fallback


def _same_movie(a: str, b: str) -> bool:
    if not a or not b:
        return False
    ra = os.path.realpath(resolve_local_path(a))
    rb = os.path.realpath(resolve_local_path(b))
    return ra == rb or os.path.basename(a) == os.path.basename(b)


def _solution_table(conn: sqlite3.Connection, rom: str) -> List[Dict[str, Any]]:
    return [
        dict(r)
        for r in conn.execute(
            """
            SELECT sp.sol_id AS sol_id, MIN(sp.span_start) AS span_start, MAX(sp.span_end) AS span_end,
                   SUM(e.frame_time) AS dur_frames,
                   (SELECT e2.source_m64 FROM edges e2 WHERE e2.sol_id = sp.sol_id LIMIT 1) AS source_m64
            FROM solution_paths sp JOIN edges e ON e.edge_id = sp.edge_id
            WHERE e.rom = ?
            GROUP BY sp.sol_id
            """,
            (rom,),
        )
    ]


def load_vi_measurements(
    conn: sqlite3.Connection,
    rom: str,
    meas: Dict[str, Any],
    *,
    movie: Optional[str] = None,
    loose: bool = False,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Bulk-apply a VI-scorer JSON (`{"rom","movie","visits":[{visit,dur_frames,dur_vis,lag_vis}]}`)."""
    if meas.get("rom") and str(meas["rom"]).lower() != rom:
        raise ValueError(f"Measurement ROM `{meas.get('rom')}` != DAG ROM `{rom}`")
    if meas.get("deterministic") is False:
        raise ValueError("Refusing non-deterministic VI measurements")
    movie = movie or meas.get("movie") or ""
    by_idx: Dict[int, Dict[str, Any]] = {}
    for k, mv in enumerate(meas.get("visits", [])):
        if mv.get("dur_vis") is None:
            continue
        by_idx[_visit_index(mv.get("visit", k), k)] = mv

    solutions = _solution_table(conn, rom)
    if _actionable_dag(conn):
        # Legacy scorer files often have *some* matching durations. Reject
        # stale partitions as a unit, even with --loose, before writing any VI.
        for sol in solutions:
            i = sol["span_start"]
            if i == sol["span_end"] and i in by_idx and _same_movie(sol["source_m64"], movie):
                if by_idx[i].get("dur_frames", sol["dur_frames"]) != sol["dur_frames"]:
                    raise ValueError(f"VI boundaries differ at V{i:03d}. Re-score the movie with vi_scorer.")
    groups: Dict[Tuple[int, int], List[Dict[str, Any]]] = {}
    for sol in solutions:
        s0, s1 = int(sol["span_start"]), int(sol["span_end"])
        span = [by_idx.get(i) for i in range(s0, s1 + 1)]
        if any(m is None for m in span):
            continue
        m_frames = sum(int(m.get("dur_frames", int(m.get("end_frame", 0)) - int(m.get("start_frame", 0)))) for m in span)
        if m_frames != int(sol["dur_frames"]):
            continue
        sol["m_dur_vis"] = sum(int(m["dur_vis"]) for m in span)
        sol["m_lag_vis"] = sum(int(m.get("lag_vis", 0) or 0) for m in span)
        sol["m_dur_frames"] = m_frames
        groups.setdefault((s0, s1), []).append(sol)

    applied: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    for (s0, s1), cands in sorted(groups.items()):
        chosen = [c for c in cands if _same_movie(c.get("source_m64") or "", movie)]
        how = "source_m64"
        if not chosen and loose:
            base = [c for c in cands if c["sol_id"] == f"V{s0:03d}_base" and s0 == s1]
            chosen = base or (cands if len(cands) == 1 else [])
            how = "loose_base" if base else "loose_unique"
        if not chosen:
            skipped.append({"span": f"V{s0:03d}..V{s1:03d}", "candidates": [c["sol_id"] for c in cands],
                            "reason": "no source_m64 match (use --loose)" if not loose else "ambiguous"})
            continue
        for c in chosen:
            eids = [] if dry_run else apply_vi_to_solution(
                conn, c["sol_id"], c["m_dur_vis"], c["m_lag_vis"], dur_frames=c["m_dur_frames"]
            )
            applied.append({
                "sol_id": c["sol_id"], "span": f"V{s0:03d}..V{s1:03d}", "match": how,
                "dur_frames": c["m_dur_frames"], "dur_vis": c["m_dur_vis"], "lag_vis": c["m_lag_vis"],
                "edges_updated": eids,
            })
    if not dry_run:
        conn.commit()
    return {
        "rom": rom, "movie": movie, "measured_visits": len(by_idx),
        "applied": applied, "skipped": skipped, "dry_run": dry_run,
    }


def patch_segment_db_vi(seg_db_file: str, applied: Sequence[Dict[str, Any]]) -> int:
    """Write `dur_vis`/`lag_vis`/`vi_measured` onto matching solutions of an EXPLICIT segment_db JSON path."""
    sdb = json.load(open(seg_db_file, "r", encoding="utf-8"))
    by_sol = {a["sol_id"]: a for a in applied}
    n = 0
    for v in sdb.get("visits", []):
        for sol in v.get("solutions", []):
            a = by_sol.get(sol.get("sol_id"))
            if a and int(sol.get("dur", a["dur_frames"])) == int(a["dur_frames"]):
                sol["dur_vis"] = int(a["dur_vis"])
                sol["lag_vis"] = int(a["lag_vis"])
                sol["vi_measured"] = True
                n += 1
    tmp = seg_db_file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fp:
        json.dump(sdb, fp, indent=1)
    os.replace(tmp, seg_db_file)
    return n


def apply_segment_db_vi(conn: sqlite3.Connection, sdb: Dict[str, Any]) -> int:
    """Re-apply persisted solution `dur_vis`/`lag_vis` from segment_db after a (re)bootstrap."""
    n = 0
    for v in sdb.get("visits", []):
        for sol in v.get("solutions", []):
            if sol.get("dur_vis") is None:
                continue
            try:
                apply_vi_to_solution(
                    conn, sol["sol_id"], int(sol["dur_vis"]), int(sol.get("lag_vis", 0) or 0),
                    dur_frames=sol.get("dur"),
                )
                n += 1
            except (KeyError, ValueError):
                continue
    return n


def _default_endpoints(conn: sqlite3.Connection, rom: str) -> Tuple[Optional[str], Optional[str]]:
    meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta")}
    src = meta.get("start_node")
    dst = meta.get("end_node")
    if not src:
        r = conn.execute(
            "SELECT node_id FROM nodes WHERE rom = ? AND checkpoint_id = 'boundary' AND node_id LIKE 'B000:%' "
            "ORDER BY is_canonical DESC, node_id ASC LIMIT 1",
            (rom,),
        ).fetchone()
        src = r["node_id"] if r else None
    if not dst:
        r = conn.execute(
            "SELECT node_id FROM nodes WHERE rom = ? AND visit_id = 'V_END' ORDER BY is_canonical DESC, node_id ASC LIMIT 1",
            (rom,),
        ).fetchone()
        dst = r["node_id"] if r else None
    return src, dst


def edge_cost_rows(conn: sqlite3.Connection, edge_ids: Sequence[str]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for eid in edge_ids:
        r = conn.execute(
            f"SELECT e.edge_id, e.visit_id, e.sol_id, e.frame_time, {VIS_EXPR} AS dur_vis, {LAG_EXPR} AS lag_vis, "
            "COALESCE(e.vi_measured, 0) AS vi_measured FROM edges e WHERE e.edge_id = ?",
            (eid,),
        ).fetchone()
        if r is None:
            raise KeyError(f"Edge `{eid}` not found")
        out.append(dict(r))
    return out


def cost_totals(rows: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    return {
        "total_frames": sum(int(r["frame_time"]) for r in rows),
        "total_vis": sum(objective_cost(r, "vi") for r in rows),
        "total_lag_vis": sum(int(r.get("lag_vis") or 0) for r in rows),
        "measured_edges": sum(int(r.get("vi_measured") or 0) for r in rows),
    }


def shortest_path_dag(
    conn: sqlite3.Connection,
    rom: str,
    *,
    objective: str = "frames",
    src: Optional[str] = None,
    dst: Optional[str] = None,
) -> Dict[str, Any]:
    """Dijkstra over matched states. Prefer measured VI costs and minimize splices on ties."""
    import heapq

    if objective not in OBJECTIVES:
        raise ValueError(f"Unknown objective `{objective}`")
    other = "vi" if objective == "frames" else "frames"
    d_src, d_dst = _default_endpoints(conn, rom)
    # A Grand Star is terminal regardless of its final RNG, camera or timer.
    # Do not include diagnostic transfers, whose final pose may be incomplete.
    actionable = _actionable_dag(conn)
    targets = {dst or d_dst}
    if actionable and dst is None:
        targets.update(r[0] for r in conn.execute(
            "SELECT e.to_node FROM edges e JOIN nodes n ON n.node_id=e.to_node "
            "JOIN solution_paths p ON p.edge_id=e.edge_id WHERE n.visit_id='V_END' AND e.rom=?", (rom,)
        ))
    src = src or d_src
    dst = dst or d_dst
    if not src or not dst:
        raise ValueError("Could not determine DAG start/end nodes (pass src/dst)")
    adj: Dict[str, List[Dict[str, Any]]] = {}
    for r in conn.execute(
        f"SELECT e.edge_id, e.visit_id, e.sol_id, e.source_m64, e.from_node, e.to_node, e.frame_time, {VIS_EXPR} AS dur_vis, "
        f"{LAG_EXPR} AS lag_vis, COALESCE(e.vi_measured, 0) AS vi_measured FROM edges e WHERE e.rom = ?",
        (rom,),
    ):
        adj.setdefault(r["from_node"], []).append(dict(r))
    # An unscored edge's 2*f estimate has zero lag. Prefer measured paths
    # for VI, or as a tiebreaker for equal-length paths, when available.
    # Include the incoming movie so an equal-cost intact recording wins
    # over an unnecessary splice between movies with equal visit costs.
    start = (src, "")
    best = {start: (0, 0, 0, 0)}
    prev = {}
    pq = [(best[start], start)]
    while pq:
        cost, state = heapq.heappop(pq)
        if best.get(state) != cost:
            continue
        u, source = state
        if u in targets:
            dst = u
            break
        for e in sorted(adj.get(u, []), key=lambda x: x["edge_id"]):
            missing = int(bool(actionable) and not e["vi_measured"])
            primary = objective_cost(e, objective)
            a, b = (missing, primary) if objective == "vi" else (primary, missing)
            switch = int(bool(source) and source != e["source_m64"])
            nk = (cost[0] + a, cost[1] + b, cost[2] + objective_cost(e, other), cost[3] + switch)
            v = (e["to_node"], e["source_m64"])
            if v not in best or nk < best[v]:
                best[v] = nk
                prev[v] = state, e
                heapq.heappush(pq, (nk, v))
    else:
        return {"feasible": False, "objective": objective, "src": src, "dst": dst, "edges": []}
    path: List[Dict[str, Any]] = []
    while state != start:
        state, e = prev[state]
        path.append(e)
    path.reverse()
    res: Dict[str, Any] = {"feasible": True, "objective": objective, "src": src, "dst": dst, "edges": path}
    res.update(cost_totals(path))
    res["cost"] = res["total_frames"] if objective == "frames" else res["total_vis"]
    return res


# ---------------------------------------------------------------------------
# Bootstrap from `segment_db_{jp,us}.json` + `slices/{jp,us}/*.bin`
# ---------------------------------------------------------------------------

def _locate_cut_in_span(
    base_lens: Sequence[int], span_start: int, span_end: int, offset_frames: int
) -> Tuple[int, int]:
    """Map a frame offset inside `concat(base[span_start..=span_end])` to `(visit_idx, local_off)`."""
    rem = offset_frames
    for idx in range(span_start, span_end + 1):
        blen = base_lens[idx]
        if rem < blen:
            return idx, rem
        rem -= blen
    return span_end, base_lens[span_end]


def bootstrap_dag(
    rom: str,
    *,
    gates_dir: str = GATES_DIR,
    packs_root: str = PACKS_ROOT,
    base_dir: str = BASE_DIR,
    min_split_frames: int = MIN_SPLIT_FRAMES,
    verify_roundtrip: bool = True,
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    sdb_path = seg_db_path(rom, gates_dir)
    if not os.path.isfile(sdb_path):
        raise FileNotFoundError(f"segment_db not found: {sdb_path}")
    sdb = json.load(open(sdb_path, "r", encoding="utf-8"))
    mode = sdb.get("boundary_mode", "castle_landing")
    visits: List[Dict[str, Any]] = sdb["visits"]
    n_visits = len(visits)

    # Fresh DB + fresh per-visit packs directory (clean atomic rebuild)
    dbp = dag_db_path(rom, gates_dir)
    pdir = packs_dir(rom, packs_root)
    if os.path.exists(dbp):
        os.remove(dbp)
    for wal_sfx in ("-wal", "-shm"):
        if os.path.exists(dbp + wal_sfx):
            os.remove(dbp + wal_sfx)
    if os.path.isdir(pdir):
        shutil.rmtree(pdir)
    os.makedirs(pdir, exist_ok=True)

    conn = open_dag(dbp, create=True)
    pstore = PackStore(conn, rom, pdir)

    # Load master `.m64` 1024-byte header + sha256 if available
    master_rel = sdb.get("master_m64", "")
    master_abs = resolve_local_path(master_rel, base_dir)
    master_hdr = b""
    master_sha256 = ""
    if os.path.isfile(master_abs):
        mraw = open(master_abs, "rb").read()
        master_hdr = mraw[:1024]
        master_sha256 = hashlib.sha256(mraw).hexdigest()

    # Pass 1: Load all base slices and all variant slices, and compute exact prefix/suffix cut points
    base_sols: List[Dict[str, Any]] = []
    base_raws: List[bytes] = []
    base_lens: List[int] = []
    variant_records: List[Tuple[int, Dict[str, Any], bytes]] = []

    for i, v in enumerate(visits):
        sols = v.get("solutions", [])
        if not sols:
            raise ValueError(f"Visit {v['visit_id']} has no solutions")
        bsol = next((s for s in sols if s.get("sol_id") == f"{v['visit_id']}_base"), sols[0])
        bpath = resolve_local_path(bsol["slice_path"], base_dir)
        braw = open(bpath, "rb").read()
        base_sols.append(bsol)
        base_raws.append(braw)
        base_lens.append(len(braw) // FRAME_BYTES)
        for s in sols:
            if s is bsol:
                continue
            spath = resolve_local_path(s["slice_path"], base_dir)
            if not os.path.isfile(spath):
                continue
            sraw = open(spath, "rb").read()
            variant_records.append((i, s, sraw))

    # Cut points on each base visit `i` (sorted unique frame offsets strictly inside `0..base_lens[i]`)
    cut_sets: List[set] = [{0, base_lens[i]} for i in range(n_visits)]
    variant_splits: List[Dict[str, Any]] = []

    for v_idx, sol, sraw in variant_records:
        sp_s = int(sol.get("span_start", v_idx))
        sp_e = int(sol.get("span_end", v_idx))
        ref_raw = b"".join(base_raws[k] for k in range(sp_s, sp_e + 1))
        ref_frames = len(ref_raw) // FRAME_BYTES
        sol_frames = len(sraw) // FRAME_BYTES

        # Actionable visits are the atomic unit of composition, VI scoring and
        # seed censuses. Equal pad prefixes/suffixes don't imply equal state.
        # PackStore still deduplicates identical whole visits by SHA-256.
        atomic = mode == "castle_actionable"
        lcp = 0 if atomic else longest_common_prefix_frames(ref_raw, sraw)
        if lcp < min_split_frames:
            lcp = 0
        lcs = 0 if atomic else longest_common_suffix_frames(ref_raw, sraw, min(ref_frames - lcp, sol_frames - lcp))
        if lcs < min_split_frames:
            lcs = 0

        # Ensure non-overlapping valid split and register boundary cuts on base visits
        if lcp > 0 and lcp < ref_frames:
            ci, coff = _locate_cut_in_span(base_lens, sp_s, sp_e, lcp)
            if 0 < coff < base_lens[ci]:
                cut_sets[ci].add(coff)
        if lcs > 0 and lcs < ref_frames:
            suf_start_in_ref = ref_frames - lcs
            ci, coff = _locate_cut_in_span(base_lens, sp_s, sp_e, suf_start_in_ref)
            if 0 < coff < base_lens[ci]:
                cut_sets[ci].add(coff)

        variant_splits.append({
            "v_idx": v_idx,
            "sol": sol,
            "sraw": sraw,
            "span_start": sp_s,
            "span_end": sp_e,
            "ref_frames": ref_frames,
            "sol_frames": sol_frames,
            "lcp": lcp,
            "lcs": lcs,
        })

    # Pass 2: Create all canonical boundary nodes `B000 .. B{n_visits}`
    canon_bnode: List[str] = []
    for i in range(n_visits):
        v = visits[i]
        es = v["entry_state"]
        nid = boundary_node_id(i, es["rng"], es["gt"] % 64, es["cf"])
        upsert_node(
            conn,
            node_id=nid,
            rom=rom,
            visit_id=v["visit_id"],
            checkpoint_id="boundary",
            zone_level=es["level"],
            zone_area=es["area"],
            stars=es["stars"],
            rng_hex=fmt_rng_hex(es["rng"]),
            gt_mod64=es["gt"] % 64,
            cf=es["cf"],
            pose_hash=pose_hash_of(es.get("pos", [0, 0, 0]), es.get("sf", 0), es.get("cs", "")),
            is_canonical=1,
        )
        canon_bnode.append(nid)

    # Terminal boundary node `B{n_visits}` (exit of final visit)
    v_last = visits[-1]
    xs_last = v_last["exit_state"]
    end_nid = boundary_node_id(n_visits, xs_last["rng"], xs_last["gt"] % 64, xs_last["cf"])
    upsert_node(
        conn,
        node_id=end_nid,
        rom=rom,
        visit_id="V_END",
        checkpoint_id="boundary",
        zone_level=xs_last["level"],
        zone_area=xs_last["area"],
        stars=xs_last["stars"],
        rng_hex=fmt_rng_hex(xs_last["rng"]),
        gt_mod64=xs_last["gt"] % 64,
        cf=xs_last["cf"],
        pose_hash=pose_hash_of(xs_last.get("pos", [0, 0, 0]), xs_last.get("sf", 0), xs_last.get("cs", "")),
        is_canonical=1,
    )
    canon_bnode.append(end_nid)

    # Pass 3: Store base visit sub-chunks & base DAG edges (plus parametric & transfer_map edges)
    # base_segments[i] = list of (off0, off1, from_nid, to_nid, chunk_hash, edge_id)
    base_segments: List[List[Tuple[int, int, str, str, str, str]]] = []
    master_edge_ids: List[str] = []
    raw_bytes_logical = 0

    for i, v in enumerate(visits):
        vid = v["visit_id"]
        bsol = base_sols[i]
        braw = base_raws[i]
        raw_bytes_logical += len(braw)
        cuts = sorted(cut_sets[i])
        segs: List[Tuple[int, int, str, str, str, str]] = []
        src_m64 = bsol.get("source_m64", master_rel)
        is_param = int(bool(bsol.get("is_rng_invariant")) or int(bsol.get("gt_mod", 64)) == 1)
        d_rng = int(bsol.get("base_delta_rng", 0))
        d_gt = int(bsol.get("dur", base_lens[i])) % 64

        for k in range(len(cuts) - 1):
            c0, c1 = cuts[k], cuts[k + 1]
            sub_raw = braw[c0 * FRAME_BYTES : c1 * FRAME_BYTES]
            ch = pstore.put(vid, sub_raw)
            from_nid = canon_bnode[i] if k == 0 else split_node_id(vid, c0)
            to_nid = canon_bnode[i + 1] if (k == len(cuts) - 2) else split_node_id(vid, c1)
            if k > 0:
                upsert_node(
                    conn,
                    node_id=from_nid,
                    rom=rom,
                    visit_id=vid,
                    checkpoint_id="split",
                    zone_level=v["course_level"],
                    zone_area=1,
                    stars=v["stars_in"],
                    rng_hex=fmt_rng_hex(v["entry_state"]["rng"]),
                    gt_mod64=(v["entry_state"]["gt"] + c0) % 64,
                    cf=v["entry_state"]["cf"],
                    pose_hash=ch[:16],
                    is_canonical=1,
                )
            if k < len(cuts) - 2:
                upsert_node(
                    conn,
                    node_id=to_nid,
                    rom=rom,
                    visit_id=vid,
                    checkpoint_id="split",
                    zone_level=v["course_level"],
                    zone_area=1,
                    stars=v["stars_in"],
                    rng_hex=fmt_rng_hex(v["entry_state"]["rng"]),
                    gt_mod64=(v["entry_state"]["gt"] + c1) % 64,
                    cf=v["entry_state"]["cf"],
                    pose_hash=ch[:16],
                    is_canonical=1,
                )

            eid = f"{bsol['sol_id']}" if len(cuts) == 2 else f"{bsol['sol_id']}#s{k}"
            insert_edge(
                conn,
                edge_id=eid,
                rom=rom,
                visit_id=vid,
                from_node=from_nid,
                to_node=to_nid,
                chunk_hash=ch,
                frame_time=c1 - c0,
                delta_vs_base=0,
                is_parametric_inv=is_param if len(cuts) == 2 else 0,
                delta_rng=d_rng if len(cuts) == 2 else 0,
                delta_gt_mod64=(c1 - c0) % 64,
                sol_id=bsol["sol_id"],
                source_m64=src_m64,
            )
            conn.execute(
                """
                INSERT INTO solution_paths (sol_id, seq_idx, edge_id, visit_id, span_start, span_end, is_base)
                VALUES (?, ?, ?, ?, ?, ?, 1)
                """,
                (bsol["sol_id"], k, eid, vid, i, i),
            )
            segs.append((c0, c1, from_nid, to_nid, ch, eid))
            master_edge_ids.append(eid)

        base_segments.append(segs)

        # If this base visit is parametric-invariant AND was split into multiple sub-chunks,
        # also record a parametric summary edge on the first sub-chunk? Even better: mark
        # every sub-edge of a parametric-invariant visit with `is_parametric_inv=1` when
        # the whole visit is invariant, OR add a unified parametric edge when unsplit (already
        # set above!). For split invariant visits, mark the middle/divergent or full-chain edges:
        if is_param and len(segs) > 1:
            # Mark all sub-edges of this invariant base visit as parametric invariant
            for _, _, _, _, _, sub_eid in segs:
                conn.execute(
                    "UPDATE edges SET is_parametric_inv = 1, delta_rng = ? WHERE edge_id = ?",
                    (d_rng, sub_eid),
                )

        # Index observed transfer_map transitions (non-canonical `(in_rng, in_gt_mod64) -> (out_rng, out_gt_mod64, out_cf)`)
        # reusing the EXACT same `chunk_hash` (ZERO extra bytes in `.pack`!)
        tmap = bsol.get("transfer_map", [])
        if len(segs) == 1:
            ch_full = segs[0][4]
            dur_full = segs[0][1] - segs[0][0]
            seen_pairs = {(canon_bnode[i], canon_bnode[i + 1])}
            for tidx, tm in enumerate(tmap):
                in_nid = boundary_node_id(i, tm["in_rng"], tm["in_gt_mod64"], bsol.get("entry_cf", v["entry_state"]["cf"]))
                out_nid = boundary_node_id(i + 1, tm["out_rng"], tm["out_gt_mod64"], tm.get("out_cf", v["exit_state"]["cf"]))
                if (in_nid, out_nid) in seen_pairs:
                    continue
                seen_pairs.add((in_nid, out_nid))
                es, xs = v["entry_state"], v["exit_state"]
                upsert_node(
                    conn,
                    node_id=in_nid, rom=rom, visit_id=vid, checkpoint_id="boundary",
                    zone_level=es["level"], zone_area=es["area"], stars=es["stars"],
                    rng_hex=fmt_rng_hex(tm["in_rng"]), gt_mod64=tm["in_gt_mod64"],
                    cf=bsol.get("entry_cf", es["cf"]),
                    pose_hash=pose_hash_of(es.get("pos", [0, 0, 0]), es.get("sf", 0), es.get("cs", "")),
                    is_canonical=0,
                )
                upsert_node(
                    conn,
                    node_id=out_nid, rom=rom, visit_id=visits[i + 1]["visit_id"] if i + 1 < n_visits else "V_END",
                    checkpoint_id="boundary",
                    zone_level=xs["level"], zone_area=xs["area"], stars=xs["stars"],
                    rng_hex=fmt_rng_hex(tm["out_rng"]), gt_mod64=tm["out_gt_mod64"],
                    cf=tm.get("out_cf", xs["cf"]),
                    pose_hash=pose_hash_of(xs.get("pos", [0, 0, 0]), xs.get("sf", 0), xs.get("cs", "")),
                    is_canonical=0,
                )
                insert_edge(
                    conn,
                    edge_id=f"{bsol['sol_id']}@t{tidx}",
                    rom=rom, visit_id=vid, from_node=in_nid, to_node=out_nid,
                    chunk_hash=ch_full, frame_time=int(tm.get("dur", dur_full)),
                    delta_vs_base=0, is_parametric_inv=is_param,
                    delta_rng=d_rng, delta_gt_mod64=int(tm.get("dur", dur_full)) % 64,
                    sol_id=bsol["sol_id"], source_m64=src_m64,
                )

    # Pass 4: Emit all variant solutions (single-visit AND multi-visit super-edges) with prefix/suffix dedup!
    dedup_reports: List[Dict[str, Any]] = []
    for rec in variant_splits:
        v_idx = rec["v_idx"]
        sol = rec["sol"]
        sraw = rec["sraw"]
        sp_s = rec["span_start"]
        sp_e = rec["span_end"]
        ref_frames = rec["ref_frames"]
        sol_frames = rec["sol_frames"]
        lcp = rec["lcp"]
        lcs = rec["lcs"]
        vid = visits[sp_s]["visit_id"]
        sol_id = sol["sol_id"]
        src_m64 = sol.get("source_m64", "")
        delta_base = int(sol.get("delta_vs_base", sol_frames - ref_frames))
        is_param = int(bool(sol.get("is_rng_invariant")) or int(sol.get("gt_mod", 64)) == 1)
        d_rng = int(sol.get("base_delta_rng", 0))
        raw_bytes_logical += len(sraw)

        # Resolve variant's entry & exit boundary nodes
        v_start = visits[sp_s]
        v_end = visits[sp_e]
        es = v_start["entry_state"]
        xs = v_end["exit_state"]
        in_rng = int(sol.get("base_in_rng", es["rng"]))
        in_gt64 = int(sol.get("base_in_gt", es["gt"])) % 64
        in_cf = int(sol.get("entry_cf", es["cf"]))
        out_rng = int(sol.get("base_out_rng", xs["rng"]))
        out_gt64 = int(sol.get("base_out_gt", xs["gt"])) % 64
        out_cf = int(sol.get("exit_cf", xs["cf"]))

        var_from = boundary_node_id(sp_s, in_rng, in_gt64, in_cf)
        var_to = boundary_node_id(sp_e + 1, out_rng, out_gt64, out_cf)
        upsert_node(
            conn,
            node_id=var_from, rom=rom, visit_id=v_start["visit_id"], checkpoint_id="boundary",
            zone_level=es["level"], zone_area=es["area"], stars=es["stars"],
            rng_hex=fmt_rng_hex(in_rng), gt_mod64=in_gt64, cf=in_cf,
            pose_hash=pose_hash_of(es.get("pos", [0, 0, 0]), es.get("sf", 0), es.get("cs", "")),
            is_canonical=int(var_from == canon_bnode[sp_s]),
        )
        upsert_node(
            conn,
            node_id=var_to, rom=rom,
            visit_id=visits[sp_e + 1]["visit_id"] if sp_e + 1 < n_visits else "V_END",
            checkpoint_id="boundary",
            zone_level=xs["level"], zone_area=xs["area"], stars=xs["stars"],
            rng_hex=fmt_rng_hex(out_rng), gt_mod64=out_gt64, cf=out_cf,
            pose_hash=pose_hash_of(xs.get("pos", [0, 0, 0]), xs.get("sf", 0), xs.get("cs", "")),
            is_canonical=int(var_to == canon_bnode[sp_e + 1]),
        )

        # Build the exact sequence of sub-chunks covering `sraw`:
        #   [shared prefix base sub-chunks] + [divergent middle chunk] + [shared suffix base sub-chunks]
        path_edges: List[str] = []
        seq_idx = 0
        cur_node = var_from

        # Helper to walk base sub-segments spanning `[start_ref_f .. end_ref_f)` inside `sp_s..=sp_e`
        def collect_base_subsegs(start_ref_f: int, end_ref_f: int) -> List[Tuple[str, str, str, str, int, str]]:
            """Returns list of (sub_vid, orig_from, orig_to, chunk_hash, nframes, orig_eid)."""
            out: List[Tuple[str, str, str, str, int, str]] = []
            acc = 0
            for idx in range(sp_s, sp_e + 1):
                svid = visits[idx]["visit_id"]
                for (c0, c1, fn, tn, ch, oeid) in base_segments[idx]:
                    g0, g1 = acc + c0, acc + c1
                    if g0 >= start_ref_f and g1 <= end_ref_f:
                        out.append((svid, fn, tn, ch, c1 - c0, oeid))
                acc += base_lens[idx]
            return out

        prefix_segs = collect_base_subsegs(0, lcp) if lcp > 0 else []
        suffix_segs = collect_base_subsegs(ref_frames - lcs, ref_frames) if lcs > 0 else []

        # Sanity check exact frame match of collected base segments
        if sum(x[4] for x in prefix_segs) != lcp:
            prefix_segs = []
            lcp = 0
        if sum(x[4] for x in suffix_segs) != lcs:
            suffix_segs = []
            lcs = 0

        # 1) Shared prefix edges (reusing existing base chunks -> 0 extra pack bytes!)
        for pidx, (svid, ofn, otn, ch, nf, oeid) in enumerate(prefix_segs):
            if cur_node == ofn:
                # Exact canonical base edge reuse!
                path_edges.append(oeid)
                cur_node = otn
            else:
                eid = f"{sol_id}#p{pidx}"
                insert_edge(
                    conn,
                    edge_id=eid, rom=rom, visit_id=svid, from_node=cur_node, to_node=otn,
                    chunk_hash=ch, frame_time=nf, delta_vs_base=0,
                    is_parametric_inv=is_param, delta_rng=0, delta_gt_mod64=nf % 64,
                    sol_id=sol_id, source_m64=src_m64,
                )
                path_edges.append(eid)
                cur_node = otn

        # 2) Divergent middle chunk (ONLY non-shared bytes stored in `{vid}.pack`!)
        mid_start = lcp
        mid_end = sol_frames - lcs
        mid_frames = mid_end - mid_start
        if mid_frames > 0:
            mid_raw = sraw[mid_start * FRAME_BYTES : mid_end * FRAME_BYTES]
            mid_ch = pstore.put(vid, mid_raw)
            mid_to = suffix_segs[0][1] if suffix_segs else var_to
            mid_eid = f"{sol_id}#mid" if (prefix_segs or suffix_segs) else sol_id
            insert_edge(
                conn,
                edge_id=mid_eid, rom=rom, visit_id=vid, from_node=cur_node, to_node=mid_to,
                chunk_hash=mid_ch, frame_time=mid_frames, delta_vs_base=delta_base,
                is_parametric_inv=is_param, delta_rng=d_rng, delta_gt_mod64=mid_frames % 64,
                sol_id=sol_id, source_m64=src_m64,
            )
            path_edges.append(mid_eid)
            cur_node = mid_to

        # 3) Shared suffix edges (reusing existing base chunks -> 0 extra pack bytes!)
        for sidx, (svid, ofn, otn, ch, nf, oeid) in enumerate(suffix_segs):
            is_last = sidx == len(suffix_segs) - 1
            target_node = var_to if is_last else otn
            if cur_node == ofn and target_node == otn:
                path_edges.append(oeid)
                cur_node = otn
            else:
                eid = f"{sol_id}#x{sidx}"
                insert_edge(
                    conn,
                    edge_id=eid, rom=rom, visit_id=svid, from_node=cur_node, to_node=target_node,
                    chunk_hash=ch, frame_time=nf, delta_vs_base=0 if mid_frames > 0 else delta_base,
                    is_parametric_inv=is_param, delta_rng=0, delta_gt_mod64=nf % 64,
                    sol_id=sol_id, source_m64=src_m64,
                )
                path_edges.append(eid)
                cur_node = target_node

        for seq_idx, eid in enumerate(path_edges):
            conn.execute(
                """
                INSERT INTO solution_paths (sol_id, seq_idx, edge_id, visit_id, span_start, span_end, is_base)
                VALUES (?, ?, ?, ?, ?, ?, 0)
                """,
                (sol_id, seq_idx, eid, vid, sp_s, sp_e),
            )

        dedup_reports.append({
            "sol_id": sol_id,
            "visit_id": vid,
            "span": f"V{sp_s:03d}..V{sp_e:03d}",
            "sol_frames": sol_frames,
            "shared_prefix_f": lcp,
            "divergent_f": mid_frames,
            "shared_suffix_f": lcs,
            "dedup_pct": round(100.0 * (lcp + lcs) / max(1, sol_frames), 2),
        })

    # Record DAG metadata
    total_pack_bytes = sum(
        os.path.getsize(os.path.join(pdir, fn))
        for fn in os.listdir(pdir)
        if fn.endswith(".pack")
    )
    meta_items = {
        "schema": SCHEMA_VERSION,
        "rom": rom,
        "boundary_mode": mode,
        "master_m64": master_rel,
        "master_frames": str(sum(base_lens)),
        "master_sha256": master_sha256,
        "m64_header_b64": base64.b64encode(master_hdr).decode("ascii"),
        "raw_bytes_logical": str(raw_bytes_logical),
        "pack_bytes_total": str(total_pack_bytes),
        "n_visits": str(n_visits),
        "n_variants": str(len(variant_splits)),
        "start_node": canon_bnode[0],
        "end_node": end_nid,
        "built_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    for k, val in meta_items.items():
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (k, val))
    vi_reapplied = apply_segment_db_vi(conn, sdb)
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")

    # Verify byte-for-byte round-trip reconstruction of BOTH master `.m64` AND every variant slice!
    roundtrip_ok = True
    master_match = None
    variants_verified = 0
    if verify_roundtrip:
        reconstructed_body, _ = read_edge_bytes(conn, rom, master_edge_ids, pdir=pdir, allow_remote=False)
        expected_body = b"".join(base_raws)
        if reconstructed_body != expected_body:
            raise RuntimeError("Master body round-trip mismatch!")
        if master_hdr:
            full_reconstructed = build_m64_bytes(
                reconstructed_body, rom=rom, template_hdr=master_hdr, master_frames=sum(base_lens)
            )
            got_sha = hashlib.sha256(full_reconstructed).hexdigest()
            master_match = got_sha == master_sha256
            if not master_match:
                raise RuntimeError(f"Master .m64 SHA-256 mismatch: got {got_sha} != expected {master_sha256}")
        # Verify EVERY variant slice round-trips bit-for-bit!
        for rec in variant_splits:
            sol_id = rec["sol"]["sol_id"]
            eids = [
                r["edge_id"]
                for r in conn.execute(
                    "SELECT edge_id FROM solution_paths WHERE sol_id = ? ORDER BY seq_idx",
                    (sol_id,),
                )
            ]
            got_var, _ = read_edge_bytes(conn, rom, eids, pdir=pdir, allow_remote=False)
            if got_var != rec["sraw"]:
                raise RuntimeError(f"Variant {sol_id} round-trip mismatch! got {len(got_var)}B != {len(rec['sraw'])}B")
            variants_verified += 1

    stats = collect_stats(conn, rom, dbp, pdir)
    stats["elapsed_s"] = round(time.perf_counter() - t0, 3)
    stats["master_roundtrip_sha256_exact"] = master_match
    stats["variants_verified"] = variants_verified
    stats["variant_dedup"] = dedup_reports
    stats["vi_solutions_reapplied"] = vi_reapplied
    conn.close()
    return stats


# ---------------------------------------------------------------------------
# Fast Indexed Query Engine (< 1 ms, Zero Pack I/O)
# ---------------------------------------------------------------------------

def query_dag(
    rom: str,
    *,
    visit_id: Optional[str] = None,
    zone: Optional[str] = None,
    in_rng: Optional[str] = None,
    in_gt: Optional[int] = None,
    in_cf: Optional[int] = None,
    parametric_only: bool = False,
    limit: int = 50,
    objective: str = "frames",
    best_path: bool = False,
    gates_dir: str = GATES_DIR,
) -> Dict[str, Any]:
    if objective not in OBJECTIVES:
        raise ValueError(f"Unknown objective `{objective}` (expected one of {OBJECTIVES})")
    dbp = dag_db_path(rom, gates_dir)
    conn = open_dag(dbp, create=False)
    t0 = time.perf_counter()

    where: List[str] = ["e.rom = ?"]
    params: List[Any] = [rom]
    if visit_id:
        where.append("e.visit_id = ?")
        params.append(visit_id)
    if zone:
        parts = zone.split(".")
        if len(parts) != 2:
            raise ValueError(f"Invalid --zone `{zone}` (expected L.A, e.g. 6.1)")
        lv, ar = int(parts[0]), int(parts[1])
        where.append("nf.zone_level = ? AND nf.zone_area = ?")
        params.extend([lv, ar])
    if in_rng is not None:
        where.append("(nf.rng_hex = ? OR e.is_parametric_inv = 1)")
        params.append(parse_rng_hex(in_rng))
    if in_gt is not None:
        where.append("(nf.gt_mod64 = ? OR e.is_parametric_inv = 1)")
        params.append(int(in_gt) % 64)
    if in_cf is not None:
        where.append("(nf.cf & 4) = ?")
        params.append(int(in_cf) & 4)
    if parametric_only:
        where.append("e.is_parametric_inv = 1")

    sql = f"""
        SELECT
            e.edge_id, e.visit_id, e.from_node, e.to_node, e.sol_id,
            e.frame_time, e.delta_vs_base, e.is_parametric_inv,
            e.delta_rng, e.delta_gt_mod64, e.source_m64,
            {VIS_EXPR} AS dur_vis, {LAG_EXPR} AS lag_vis, COALESCE(e.vi_measured, 0) AS vi_measured,
            nf.zone_level AS from_level, nf.zone_area AS from_area,
            nf.stars AS from_stars, nf.rng_hex AS in_rng, nf.gt_mod64 AS in_gt, nf.cf AS in_cf,
            nt.rng_hex AS out_rng, nt.gt_mod64 AS out_gt, nt.cf AS out_cf,
            c.chunk_hash, c.pack_id, c.byte_offset, c.byte_len, c.num_frames
        FROM edges e
        JOIN nodes nf ON nf.node_id = e.from_node
        JOIN nodes nt ON nt.node_id = e.to_node
        JOIN chunks c ON c.chunk_hash = e.chunk_hash
        WHERE {' AND '.join(where)}
        ORDER BY e.visit_id ASC, {"e.frame_time" if objective == "frames" else VIS_EXPR} ASC, e.edge_id ASC
        LIMIT ?
    """
    params.append(int(limit))
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    sp = shortest_path_dag(conn, rom, objective=objective) if best_path else None
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    conn.close()
    res = {
        "rom": rom,
        "objective": objective,
        "count": len(rows),
        "elapsed_ms": elapsed_ms,
        "edges": rows,
    }
    res.update(cost_totals(rows))
    if sp is not None:
        res["best_path"] = sp
    return res


# ---------------------------------------------------------------------------
# On-Demand Slice Reconstruction (Local Packfile or Remote `rclone`)
# ---------------------------------------------------------------------------

def _ensure_pack_local(
    rom: str, pack_id: str, pdir: str, *, allow_remote: bool = True
) -> str:
    local_path = os.path.join(pdir, pack_id)
    if os.path.isfile(local_path):
        return local_path
    if not allow_remote:
        raise FileNotFoundError(f"Packfile missing locally (and --no-remote set): {local_path}")
    rc_bin = shutil.which("rclone")
    if not rc_bin:
        raise FileNotFoundError(f"Packfile missing locally and rclone not installed: {local_path}")
    os.makedirs(pdir, exist_ok=True)
    remote = f"{GDRIVE_REMOTE_ROOT}/replays/packs/{rom}/{pack_id}"
    tmp_path = os.path.join(pdir, f".dl_{os.getpid()}_{pack_id}")
    r = subprocess.run([rc_bin, "copyto", remote, tmp_path], capture_output=True, text=True)
    if r.returncode != 0 or not os.path.isfile(tmp_path):
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise RuntimeError(f"Failed to fetch pack {remote}: {r.stderr.strip()}")
    os.replace(tmp_path, local_path)
    return local_path


def read_edge_bytes(
    conn: sqlite3.Connection,
    rom: str,
    edge_ids: Sequence[str],
    *,
    pdir: str,
    allow_remote: bool = True,
) -> Tuple[bytes, List[Dict[str, Any]]]:
    """Fetch ONLY the needed `(pack_id, byte_offset, byte_len)` slices for `edge_ids`."""
    out_chunks: List[bytes] = []
    fetches: List[Dict[str, Any]] = []
    open_files: Dict[str, Any] = {}
    try:
        for eid in edge_ids:
            row = conn.execute(
                """
                SELECT e.edge_id, e.visit_id, e.frame_time,
                       c.chunk_hash, c.pack_id, c.byte_offset, c.byte_len
                FROM edges e
                JOIN chunks c ON c.chunk_hash = e.chunk_hash
                WHERE e.edge_id = ? AND e.rom = ?
                """,
                (eid, rom),
            ).fetchone()
            if row is None:
                raise KeyError(f"Edge `{eid}` not found in {rom} DAG")
            pack_id = row["pack_id"]
            if pack_id not in open_files:
                ppath = _ensure_pack_local(rom, pack_id, pdir, allow_remote=allow_remote)
                open_files[pack_id] = open(ppath, "rb")
            fp = open_files[pack_id]
            fp.seek(int(row["byte_offset"]))
            raw = fp.read(int(row["byte_len"]))
            if len(raw) != int(row["byte_len"]):
                raise IOError(f"Short read in {pack_id} @ {row['byte_offset']}: got {len(raw)} != {row['byte_len']}")
            if chunk_sha256(raw) != row["chunk_hash"]:
                raise IOError(f"SHA-256 mismatch on chunk {row['chunk_hash']} in {pack_id}!")
            out_chunks.append(raw)
            fetches.append({
                "edge_id": eid,
                "pack_id": pack_id,
                "byte_offset": int(row["byte_offset"]),
                "byte_len": int(row["byte_len"]),
            })
    finally:
        for fp in open_files.values():
            fp.close()
    return b"".join(out_chunks), fetches


def build_m64_bytes(
    body_raw: bytes,
    *,
    rom: str,
    template_hdr: bytes = b"",
    master_frames: Optional[int] = None,
) -> bytes:
    """Wrap raw 4B/frame pad bytes in a canonical 0x400-byte `.m64` header."""
    n_frames = len(body_raw) // FRAME_BYTES
    if template_hdr and len(template_hdr) >= 1024:
        hdr = bytearray(template_hdr[:1024])
        if master_frames is None or n_frames != master_frames:
            struct.pack_into("<I", hdr, 0x0C, n_frames * 2)
            struct.pack_into("<I", hdr, 0x18, n_frames)
    else:
        hdr = bytearray(1024)
        hdr[0:4] = b"M64\x1a"
        struct.pack_into("<I", hdr, 4, 3)
        hdr[0x15] = 1
        hdr[0x1C] = 2
        struct.pack_into("<I", hdr, 0x20, 1)
        hdr[0xC4 : 0xC4 + 14] = b"SUPER MARIO 64"
        struct.pack_into("<I", hdr, 0x0C, n_frames * 2)
        struct.pack_into("<I", hdr, 0x18, n_frames)
        crc, country = ROM_HEADER_META[rom]
        struct.pack_into("<I", hdr, 0xE4, crc)
        struct.pack_into("<H", hdr, 0xE8, country)
    return bytes(hdr) + body_raw


def reconstruct_m64(
    rom: str,
    *,
    edge_ids: Optional[Sequence[str]] = None,
    sol_ids: Optional[Sequence[str]] = None,
    use_master: bool = False,
    use_best: bool = False,
    objective: str = "frames",
    out_path: str,
    allow_remote: bool = True,
    gates_dir: str = GATES_DIR,
    packs_root: str = PACKS_ROOT,
) -> Dict[str, Any]:
    dbp = dag_db_path(rom, gates_dir)
    pdir = packs_dir(rom, packs_root)
    conn = open_dag(dbp, create=False)
    t0 = time.perf_counter()

    if objective not in OBJECTIVES:
        raise ValueError(f"Unknown objective `{objective}` (expected one of {OBJECTIVES})")
    resolved_edges: List[str] = []
    if use_best:
        sp = shortest_path_dag(conn, rom, objective=objective)
        if not sp["feasible"]:
            raise RuntimeError(f"No {objective}-optimal path from {sp['src']} to {sp['dst']} in {rom} DAG")
        resolved_edges = [e["edge_id"] for e in sp["edges"]]
    elif use_master:
        rows = conn.execute(
            """
            SELECT edge_id FROM solution_paths
            WHERE is_base = 1
            ORDER BY span_start ASC, seq_idx ASC
            """
        ).fetchall()
        resolved_edges = [r["edge_id"] for r in rows]
    elif sol_ids:
        for sid in sol_ids:
            rows = conn.execute(
                "SELECT edge_id FROM solution_paths WHERE sol_id = ? ORDER BY seq_idx ASC",
                (sid,),
            ).fetchall()
            if not rows:
                raise KeyError(f"Solution `{sid}` not found in {rom} DAG")
            resolved_edges.extend(r["edge_id"] for r in rows)
    elif edge_ids:
        resolved_edges = list(edge_ids)
    else:
        raise ValueError("Specify one of --edges, --sols, --master, or --best")
    edge_rows = edge_cost_rows(conn, resolved_edges)

    body_raw, fetches = read_edge_bytes(
        conn, rom, resolved_edges, pdir=pdir, allow_remote=allow_remote
    )
    meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta")}
    template_hdr = base64.b64decode(meta["m64_header_b64"]) if meta.get("m64_header_b64") else b""
    master_frames = int(meta["master_frames"]) if meta.get("master_frames") else None
    full_m64 = build_m64_bytes(
        body_raw, rom=rom, template_hdr=template_hdr, master_frames=master_frames
    )

    out_abs = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    with open(out_abs, "wb") as fp:
        fp.write(full_m64)

    sha = hashlib.sha256(full_m64).hexdigest()
    packs_used = sorted({f["pack_id"] for f in fetches})
    conn.close()
    return {
        "rom": rom,
        "out": out_abs,
        "objective": objective,
        "edges": edge_rows,
        **cost_totals(edge_rows),
        "edges_count": len(resolved_edges),
        "packs_touched": len(packs_used),
        "frames": len(body_raw) // FRAME_BYTES,
        "bytes": len(full_m64),
        "sha256": sha,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
    }


# ---------------------------------------------------------------------------
# Stats & Cloud Sync
# ---------------------------------------------------------------------------

def collect_stats(conn: sqlite3.Connection, rom: str, dbp: str, pdir: str) -> Dict[str, Any]:
    meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta")}
    n_nodes = conn.execute("SELECT COUNT(*) FROM nodes WHERE rom = ?", (rom,)).fetchone()[0]
    n_canon = conn.execute("SELECT COUNT(*) FROM nodes WHERE rom = ? AND is_canonical = 1", (rom,)).fetchone()[0]
    n_split = conn.execute("SELECT COUNT(*) FROM nodes WHERE rom = ? AND checkpoint_id = 'split'", (rom,)).fetchone()[0]
    n_edges = conn.execute("SELECT COUNT(*) FROM edges WHERE rom = ?", (rom,)).fetchone()[0]
    n_param = conn.execute("SELECT COUNT(*) FROM edges WHERE rom = ? AND is_parametric_inv = 1", (rom,)).fetchone()[0]
    n_chunks = conn.execute("SELECT COUNT(*) FROM chunks WHERE rom = ?", (rom,)).fetchone()[0]
    chunk_bytes = conn.execute("SELECT COALESCE(SUM(byte_len), 0) FROM chunks WHERE rom = ?", (rom,)).fetchone()[0]
    n_sols = conn.execute("SELECT COUNT(DISTINCT sol_id) FROM solution_paths").fetchone()[0]
    has_census = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='seed_censuses'").fetchone()
    n_census = conn.execute("SELECT COUNT(*) FROM seed_censuses WHERE rom = ?", (rom,)).fetchone()[0] if has_census else 0
    n_census_visits = (conn.execute("SELECT COUNT(DISTINCT visit_id) FROM seed_censuses WHERE rom = ?", (rom,))
                       .fetchone()[0] if has_census else 0)
    n_census_edges = conn.execute("SELECT COUNT(*) FROM edges WHERE rom = ? AND sol_id LIKE ?",
                                  (rom, CENSUS_SOL_PREFIX + "%")).fetchone()[0]
    raw_logical = int(meta.get("raw_bytes_logical", chunk_bytes))
    pack_files = [fn for fn in os.listdir(pdir) if fn.endswith(".pack")] if os.path.isdir(pdir) else []
    pack_bytes = sum(os.path.getsize(os.path.join(pdir, fn)) for fn in pack_files)
    db_bytes = os.path.getsize(dbp) if os.path.isfile(dbp) else 0
    saved_bytes = max(0, raw_logical - pack_bytes)
    ratio = round(raw_logical / max(1, pack_bytes), 3)
    return {
        "rom": rom,
        "schema": meta.get("schema", SCHEMA_VERSION),
        "boundary_mode": meta.get("boundary_mode", "castle_landing"),
        "db_path": dbp,
        "db_bytes": db_bytes,
        "packs_dir": pdir,
        "pack_files": len(pack_files),
        "nodes": n_nodes,
        "canonical_nodes": n_canon,
        "split_nodes": n_split,
        "edges": n_edges,
        "parametric_inv_edges": n_param,
        "solutions": n_sols,
        "unique_chunks": n_chunks,
        "raw_bytes": raw_logical,
        "pack_bytes": pack_bytes,
        "dedup_saved_bytes": saved_bytes,
        "dedup_ratio": ratio,
        "master_frames": int(meta.get("master_frames", 0)),
        "master_sha256": meta.get("master_sha256", ""),
        "seed_censuses": n_census,
        "seed_census_visits": n_census_visits,
        "census_edges": n_census_edges,
    }


# ---------------------------------------------------------------------------
# Seed-Census Ingestion (`venturi_cli.py seed-census --ingest-dag`)
# ---------------------------------------------------------------------------

def _census_chunk(conn: sqlite3.Connection, rom: str, cen: Dict[str, Any]) -> Tuple[Optional[str], Optional[str], str]:
    """Return (chunk_hash, visit_id, note) for the census window, reusing an EXISTING chunk only."""
    h = cen["ref_chunk_hash"]
    row = conn.execute("SELECT visit_id, num_frames FROM chunks WHERE chunk_hash = ? AND rom = ?", (h, rom)).fetchone()
    if row is not None and int(row["num_frames"]) == int(cen["frames"]):
        return h, row["visit_id"], "exact window chunk"
    return None, cen.get("visit_id"), (
        "census window inputs are not a stored chunk (movie differs from the DAG master or window is not a "
        "visit/split chunk): census row stored, no edges added (bootstrap/db-ingest the movie first)")


def ingest_census(conn: sqlite3.Connection, rom: str, cen: Dict[str, Any]) -> Dict[str, Any]:
    """Insert census summary rows + every verified passing `(rng_in, gt_mod64) -> (rng_out, gt_out)` edge.

    Edges reference the visit's EXISTING `chunk_hash` (zero new `.pack` bytes).  Census edges carry
    `sol_id = 'census:<visit>:<chunk8>'`, `is_parametric_inv = 1` and are idempotent (INSERT OR REPLACE)."""
    if cen.get("schema") != "venturi_seed_census_v1":
        raise ValueError(f"not a seed-census JSON (schema={cen.get('schema')})")
    if cen.get("rom") != rom:
        raise ValueError(f"census rom={cen.get('rom')} != --rom {rom}")
    ensure_census_table(conn)
    ch, vid, note = _census_chunk(conn, rom, cen)
    vid = vid or cen.get("visit_id") or f"F{cen['from']}-{cen['to']}"
    e, r = cen["entry"], cen["ref"]
    frames = int(cen["frames"])
    full_visit = bool(cen.get("is_full_visit")) and cen.get("visit_idx") is not None and vid == cen.get("visit_id")
    idx = int(cen["visit_idx"]) if full_visit else None
    if not full_visit and ch is not None and len(vid) == 4 and vid[0] == "V" and vid[1:].isdigit():
        # --from/--to window that IS a whole canonical visit chunk -> attach to the B### boundary nodes.
        if conn.execute("SELECT 1 FROM edges WHERE chunk_hash = ? AND visit_id = ? AND from_node LIKE 'B%' "
                        "AND to_node LIKE 'B%'", (ch, vid)).fetchone():
            full_visit, idx = True, int(vid[1:])

    def from_id(seed: int, gm: int) -> str:
        if full_visit:
            return boundary_node_id(idx, seed, gm, e["cf"])
        return f"C:{vid}:f{cen['from']}:{fmt_rng_hex(seed)}:gt{gm % 64:02d}:cf{int(e['cf']) & 4}"

    def to_id(rng: int, gt: int, cf: int) -> str:
        if full_visit:
            return boundary_node_id(idx + 1, rng, gt % 64, cf)
        return f"C:{vid}:f{cen['to']}:{fmt_rng_hex(rng)}:gt{gt % 64:02d}:cf{int(cf) & 4}"

    def pose_for(prefix: str, fallback: str) -> str:
        row = conn.execute("SELECT pose_hash FROM nodes WHERE node_id LIKE ? AND rom = ? LIMIT 1",
                           (prefix + "%", rom)).fetchone()
        return row["pose_hash"] if row is not None else fallback

    added = skipped_dup = 0
    added_by_gt: Dict[int, int] = {}
    sol_id = f"{CENSUS_SOL_PREFIX}{vid}:{cen['ref_chunk_hash'][:8]}"
    if ch is not None:
        exact = full_visit and _actionable_dag(conn)
        pin = pose_for(f"B{idx:03d}:" if full_visit else f"C:{vid}:f{cen['from']}:", ch[:16])
        pout = pose_for(f"B{idx + 1:03d}:" if full_visit else f"C:{vid}:f{cen['to']}:", ch[16:32])
        for p in cen.get("passing", []):
            # A tolerated early/late arrival is useful diagnostic evidence,
            # but does not describe the fixed-length chunk's exact exit.
            if exact and p.get("exit_frame") != r["exit_frame"]:
                continue
            gm_in = int(p["gt_mod64"]) % 64
            fn_, tn_ = from_id(int(p["seed"]), gm_in), to_id(int(p["rng_out"]), int(p["gt_out"]), int(p["cf_out"]))
            if conn.execute("SELECT 1 FROM edges WHERE from_node = ? AND to_node = ? AND chunk_hash = ? "
                            "AND sol_id NOT LIKE ?", (fn_, tn_, ch, CENSUS_SOL_PREFIX + "%")).fetchone():
                skipped_dup += 1  # identical canonical/parametric edge already present
                continue
            upsert_node(conn, node_id=fn_, rom=rom, visit_id=vid, checkpoint_id="boundary" if full_visit else "census",
                        zone_level=e.get("level", 0), zone_area=e.get("area", 0), stars=e.get("stars", 0),
                        rng_hex=fmt_rng_hex(p["seed"]), gt_mod64=gm_in, cf=e["cf"], pose_hash=pin, is_canonical=0)
            nxt = f"V{idx + 1:03d}" if full_visit else vid
            upsert_node(conn, node_id=tn_, rom=rom, visit_id=nxt, checkpoint_id="boundary" if full_visit else "census",
                        zone_level=r["exit_level"], zone_area=r["exit_area"], stars=r["stars"],
                        rng_hex=fmt_rng_hex(p["rng_out"]), gt_mod64=int(p["gt_out"]) % 64, cf=p["cf_out"],
                        pose_hash=pout, is_canonical=0)
            insert_edge(conn, edge_id=f"{vid}_census:{int(p['seed']) & 0xFFFF:04x}:gt{gm_in:02d}", rom=rom,
                        visit_id=vid, from_node=fn_, to_node=tn_, chunk_hash=ch, frame_time=frames,
                        delta_vs_base=0, is_parametric_inv=1, delta_rng=0,
                        delta_gt_mod64=(int(p["gt_out"]) - (int(e["gt"]) + int(p["dgt"]))) % 64,
                        sol_id=sol_id, source_m64=str(cen.get("m64", "")))
            added += 1
            added_by_gt[gm_in] = added_by_gt.get(gm_in, 0) + 1

    pass_by_gt: Dict[int, List[Dict[str, Any]]] = {}
    for p in cen.get("passing", []):
        pass_by_gt.setdefault(int(p["gt_mod64"]) % 64, []).append(
            {"seed": int(p["seed"]), "rng_out": int(p["rng_out"]), "gt_out": int(p["gt_out"]),
             "entry_mode": int(p.get("entry_mode", 0))})
    par = cen.get("pareto") or []
    top = [{k: q.get(k) for k in ("fdiv", "rel", "count", "pct_fails", "cum_pct", "div_kind", "top_object")}
           for q in par[:10]]
    top_frame = next((q["fdiv"] for q in par if q.get("fdiv") is not None), None)
    for b in cen.get("by_gt", []):
        gm = int(b["gt_mod64"]) % 64
        conn.execute(
            """
            INSERT OR REPLACE INTO seed_censuses (
                rom, visit_id, gt_mod64, ref_chunk_hash, dgt, win_from, win_to, exit_tol, seeds_tested,
                pass_count, pass_rate, top_div_frame, top_div_json, passing_seeds_json, edges_added,
                source_m64, created_at, entry_mode
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (rom, vid, gm, cen["ref_chunk_hash"], int(b["dgt"]), int(cen["from"]), int(cen["to"]),
             int(cen.get("exit_tol", 0)), int(b["tested"]), int(b["pass"]), float(b["pass_rate"]), top_frame,
             json.dumps(top, separators=(",", ":")), json.dumps(pass_by_gt.get(gm, []), separators=(",", ":")),
             added_by_gt.get(gm, 0),
             str(cen.get("m64", "")), cen.get("created_at") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
             int((cen.get("entry") or {}).get("entry_mode", 0))),
        )
    conn.commit()
    return {"rom": rom, "visit_id": vid, "chunk_hash": ch, "note": note, "full_visit": full_visit,
            "census_rows": len(cen.get("by_gt", [])), "edges_added": added, "skipped_existing": skipped_dup,
            "sol_id": sol_id, "new_pack_bytes": 0}


def sync_dag_to_gdrive(
    roms: Sequence[str],
    *,
    gates_dir: str = GATES_DIR,
    packs_root: str = PACKS_ROOT,
) -> Dict[str, Any]:
    rc_bin = shutil.which("rclone")
    if not rc_bin:
        raise RuntimeError("rclone not installed")
    results: List[Dict[str, Any]] = []
    for rom in roms:
        dbp = dag_db_path(rom, gates_dir)
        pdir = packs_dir(rom, packs_root)
        if not os.path.isfile(dbp):
            raise FileNotFoundError(f"DAG DB missing: {dbp} (run `bootstrap --rom {rom}` first)")
        # Checkpoint WAL cleanly before uploading single `.sqlite` file!
        conn = sqlite3.connect(dbp)
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        conn.close()
        remote_db = f"{GDRIVE_REMOTE_ROOT}/hashmaps/dag_{rom}.sqlite"
        r1 = subprocess.run([rc_bin, "copyto", dbp, remote_db], capture_output=True, text=True)
        if r1.returncode != 0:
            raise RuntimeError(f"rclone copyto {remote_db} failed: {r1.stderr.strip()}")
        local_db_sz = os.path.getsize(dbp)
        chk = subprocess.run([rc_bin, "lsf", "--format", "s", remote_db], capture_output=True, text=True)
        rem_db_sz = int(chk.stdout.strip().splitlines()[0]) if (chk.returncode == 0 and chk.stdout.strip()) else -1
        if rem_db_sz != local_db_sz:
            raise RuntimeError(f"Remote size mismatch for {remote_db}: local={local_db_sz} remote={rem_db_sz}")

        remote_packs = f"{GDRIVE_REMOTE_ROOT}/replays/packs/{rom}"
        r2 = subprocess.run(
            [rc_bin, "copy", "--transfers", "8", "--checkers", "16", pdir, remote_packs],
            capture_output=True,
            text=True,
        )
        if r2.returncode != 0:
            raise RuntimeError(f"rclone copy {remote_packs} failed: {r2.stderr.strip()}")
        n_local_packs = len([f for f in os.listdir(pdir) if f.endswith(".pack")])
        chk2 = subprocess.run([rc_bin, "lsf", remote_packs], capture_output=True, text=True)
        n_rem_packs = len([l for l in chk2.stdout.splitlines() if l.strip().endswith(".pack")])
        results.append({
            "rom": rom,
            "remote_db": remote_db,
            "db_bytes": local_db_sz,
            "remote_packs": remote_packs,
            "local_packs": n_local_packs,
            "remote_pack_count": n_rem_packs,
        })
    return {"ok": True, "synced": results}


# ---------------------------------------------------------------------------
# Self-Test Suite (Round-Trip, Prefix/Suffix Dedup, <1 ms Query)
# ---------------------------------------------------------------------------

def run_self_test() -> Dict[str, Any]:
    report: Dict[str, Any] = {"ok": True, "checks": []}

    # 1. Synthetic prefix/suffix dedup + parametric edge + <1 ms query test in temp dir
    with tempfile.TemporaryDirectory(prefix="venturi_dag_test_") as td:
        gates = os.path.join(td, "gates")
        packs = os.path.join(td, "packs")
        slices = os.path.join(gates, "slices", "us")
        os.makedirs(slices, exist_ok=True)

        # Build 2 base visits (100f each) + 1 variant on V000 differing ONLY on 2 frames in the middle!
        base0 = b"".join(struct.pack(">Hbb", i & 0xFFFF, (i % 127) - 63, 10) for i in range(100))
        base1 = b"".join(struct.pack(">Hbb", (i + 500) & 0xFFFF, 20, -10) for i in range(100))
        # Variant shares 40f prefix + 58f suffix, differs on frames 40..42 (2f = 8 bytes!)
        var0 = base0[: 40 * 4] + struct.pack(">Hbb", 0x8000, 1, 1) + struct.pack(">Hbb", 0x8000, -1, -1) + base0[42 * 4 :]

        open(os.path.join(slices, "V000_base.bin"), "wb").write(base0)
        open(os.path.join(slices, "V001_base.bin"), "wb").write(base1)
        open(os.path.join(slices, "V000_classc.bin"), "wb").write(var0)

        master_path = os.path.join(td, "master.m64")
        master_bytes = build_m64_bytes(base0 + base1, rom="us")
        open(master_path, "wb").write(master_bytes)

        synth_db = {
            "schema": "venturi_segment_db_v1",
            "rom": "us",
            "master_m64": master_path,
            "master_frames": 200,
            "n_visits": 2,
            "visits": [
                {
                    "visit_id": "V000", "idx": 0, "course": "HMC", "course_level": 7, "is_100c": True,
                    "stars_in": 44, "stars_out": 46, "start_f": 0, "end_f": 100, "dur": 100,
                    "entry_state": {"level": 6, "area": 3, "stars": 44, "sf": 0, "cs": "00", "rng": 0x1234, "gt": 10, "cf": 4, "pos": [0, 0, 0]},
                    "exit_state": {"level": 6, "area": 3, "stars": 46, "sf": 0, "cs": "01", "rng": 0x5678, "gt": 46, "cf": 4, "pos": [1, 0, 0]},
                    "solutions": [
                        {
                            "sol_id": "V000_base", "span_start": 0, "span_end": 0,
                            "slice_path": os.path.join(slices, "V000_base.bin"), "dur": 100, "delta_vs_base": 0,
                            "entry_cf": 4, "exit_cf": 4, "gt_mod": 1, "is_rng_invariant": True,
                            "base_in_rng": 0x1234, "base_out_rng": 0x5678, "base_in_gt": 10, "base_out_gt": 110,
                            "base_delta_rng": 123, "transfer_map": [], "source_m64": master_path,
                        },
                        {
                            "sol_id": "V000_classc", "span_start": 0, "span_end": 0,
                            "slice_path": os.path.join(slices, "V000_classc.bin"), "dur": 100, "delta_vs_base": 0,
                            "entry_cf": 4, "exit_cf": 4, "gt_mod": 1, "is_rng_invariant": False,
                            "base_in_rng": 0x1234, "base_out_rng": 0x9999, "base_in_gt": 10, "base_out_gt": 110,
                            "base_delta_rng": 456, "transfer_map": [], "source_m64": "classc.m64",
                        },
                    ],
                },
                {
                    "visit_id": "V001", "idx": 1, "course": "LLL", "course_level": 22, "is_100c": False,
                    "stars_in": 46, "stars_out": 47, "start_f": 100, "end_f": 200, "dur": 100,
                    "entry_state": {"level": 6, "area": 3, "stars": 46, "sf": 0, "cs": "01", "rng": 0x5678, "gt": 46, "cf": 4, "pos": [1, 0, 0]},
                    "exit_state": {"level": 6, "area": 3, "stars": 47, "sf": 0, "cs": "02", "rng": 0xABCD, "gt": 18, "cf": 4, "pos": [2, 0, 0]},
                    "solutions": [
                        {
                            "sol_id": "V001_base", "span_start": 1, "span_end": 1,
                            "slice_path": os.path.join(slices, "V001_base.bin"), "dur": 100, "delta_vs_base": 0,
                            "entry_cf": 4, "exit_cf": 4, "gt_mod": 64, "is_rng_invariant": False,
                            "base_in_rng": 0x5678, "base_out_rng": 0xABCD, "base_in_gt": 110, "base_out_gt": 210,
                            "base_delta_rng": 77, "transfer_map": [], "source_m64": master_path,
                        }
                    ],
                },
            ],
        }
        open(seg_db_path("us", gates), "w").write(json.dumps(synth_db))
        st = bootstrap_dag("us", gates_dir=gates, packs_root=packs, base_dir=td, verify_roundtrip=True)
        assert st["master_roundtrip_sha256_exact"] is True
        # Raw logical = 400 + 400 + 400 = 1200B; pack bytes = 400 (V000 base) + 8 (2f diff!) + 400 (V001) = 808B!
        assert st["raw_bytes"] == 1200, f"raw={st['raw_bytes']}"
        assert st["pack_bytes"] == 808, f"expected 808B after prefix/suffix dedup, got {st['pack_bytes']}"
        assert st["parametric_inv_edges"] >= 3
        q = query_dag("us", visit_id="V000", in_rng="0x1234", gates_dir=gates)
        assert q["count"] >= 1
        out_m64 = os.path.join(td, "out_master.m64")
        rec = reconstruct_m64("us", use_master=True, out_path=out_m64, allow_remote=False, gates_dir=gates, packs_root=packs)
        assert rec["sha256"] == hashlib.sha256(master_bytes).hexdigest()
        # Reconstruct variant path V000_classc + V001_base!
        out_var = os.path.join(td, "out_var.m64")
        rec_v = reconstruct_m64("us", sol_ids=["V000_classc", "V001_base"], out_path=out_var, allow_remote=False, gates_dir=gates, packs_root=packs)
        assert open(out_var, "rb").read()[1024:] == var0 + base1
        report["checks"].append({
            "name": "synthetic_prefix_suffix_dedup_and_reconstruct",
            "pass": True,
            "raw_bytes": st["raw_bytes"],
            "pack_bytes": st["pack_bytes"],
            "query_ms": q["elapsed_ms"],
        })

        # 1b. VI-scorer JSON bulk load: match by (visit span, dur_frames, source_m64), distribute over
        #     split sub-edges, leave the non-matching Class-C variant unmeasured, patch segment_db, and
        #     verify the measurements survive a full re-bootstrap.
        meas = {
            "rom": "us", "movie": master_path,
            "visits": [
                {"visit": "V000", "start_frame": 0, "end_frame": 100, "dur_frames": 100, "dur_vis": 215, "lag_vis": 15},
                {"visit": "V001", "start_frame": 100, "end_frame": 200, "dur_frames": 100, "dur_vis": 200, "lag_vis": 0},
            ],
        }
        conn = open_dag(dag_db_path("us", gates), create=False)
        lr = load_vi_measurements(conn, "us", meas)
        applied_ids = sorted(a["sol_id"] for a in lr["applied"])
        assert applied_ids == ["V000_base", "V001_base"], applied_ids
        skipped_spans = [sk["span"] for sk in lr["skipped"]]
        assert skipped_spans == [], skipped_spans  # V000 group had a source match (classc not chosen)
        n_patched = patch_segment_db_vi(seg_db_path("us", gates), lr["applied"])
        assert n_patched == 2, n_patched
        master_eids = [r["edge_id"] for r in conn.execute(
            "SELECT edge_id FROM solution_paths WHERE is_base = 1 ORDER BY span_start, seq_idx")]
        mt = cost_totals(edge_cost_rows(conn, master_eids))
        assert (mt["total_frames"], mt["total_vis"], mt["total_lag_vis"]) == (200, 415, 15), mt
        cc_eids = [r["edge_id"] for r in conn.execute(
            "SELECT edge_id FROM solution_paths WHERE sol_id = 'V000_classc' ORDER BY seq_idx")]
        cc_owned = [r for r in edge_cost_rows(conn, cc_eids) if r["sol_id"] == "V000_classc"]
        assert cc_owned and all(r["vi_measured"] == 0 and r["dur_vis"] == 2 * r["frame_time"] for r in cc_owned)
        conn.close()
        st2 = bootstrap_dag("us", gates_dir=gates, packs_root=packs, base_dir=td, verify_roundtrip=True)
        assert st2["vi_solutions_reapplied"] == 2, st2["vi_solutions_reapplied"]
        conn = open_dag(dag_db_path("us", gates), create=False)
        mt2 = cost_totals(edge_cost_rows(conn, master_eids))
        conn.close()
        assert mt2 == mt, (mt2, mt)
        report["checks"].append({
            "name": "vi_json_bulk_load_split_edges_segment_db_persist",
            "pass": True, "master_frames": mt["total_frames"], "master_vis": mt["total_vis"],
            "master_lag_vis": mt["total_lag_vis"], "measured_edges": mt["measured_edges"],
        })

    # 1c. Dual-objective shortest path: 2 parallel edges A->B
    #     e1: 100f / 230 VIs (lag 30)  vs  e2: 105f / 212 VIs (lag 2)
    with tempfile.TemporaryDirectory(prefix="venturi_dag_vi_") as td:
        packs = os.path.join(td, "packs")
        conn = open_dag(dag_db_path("us", td), create=True)
        nid_a = boundary_node_id(0, 0x1111, 0, 4)
        nid_b = boundary_node_id(1, 0x2222, 0, 4)
        for nid, vid in ((nid_a, "V000"), (nid_b, "V_END")):
            upsert_node(conn, node_id=nid, rom="us", visit_id=vid, checkpoint_id="boundary", zone_level=6,
                        zone_area=1, stars=0, rng_hex="0x0000", gt_mod64=0, cf=4, pose_hash="0", is_canonical=1)
        raw1 = b"".join(struct.pack(">Hbb", 0x0001, 1, 1) for _ in range(100))
        raw2 = b"".join(struct.pack(">Hbb", 0x0002, 2, 2) for _ in range(105))
        ps = PackStore(conn, "us", packs_dir("us", packs))
        ch1, ch2 = ps.put("V000", raw1), ps.put("V000", raw2)
        for eid, ch, ft in (("E1_fast_frames", ch1, 100), ("E2_fast_vis", ch2, 105)):
            insert_edge(conn, edge_id=eid, rom="us", visit_id="V000", from_node=nid_a, to_node=nid_b,
                        chunk_hash=ch, frame_time=ft, delta_vs_base=0, is_parametric_inv=0, delta_rng=0,
                        delta_gt_mod64=ft % 64, sol_id=eid, source_m64="synthetic.m64")
        # Unmeasured => vi objective mirrors frames (2x)
        pre = shortest_path_dag(conn, "us", objective="vi")
        assert [e["edge_id"] for e in pre["edges"]] == ["E1_fast_frames"] and pre["total_vis"] == 200, pre
        update_edge_vi(conn, "E1_fast_frames", 230, 30)
        update_edge_vi(conn, "E2_fast_vis", 212, 2)
        conn.commit()
        spf = shortest_path_dag(conn, "us", objective="frames")
        spv = shortest_path_dag(conn, "us", objective="vi")
        assert [e["edge_id"] for e in spf["edges"]] == ["E1_fast_frames"], spf
        assert [e["edge_id"] for e in spv["edges"]] == ["E2_fast_vis"], spv
        assert (spf["total_frames"], spf["total_vis"], spf["total_lag_vis"]) == (100, 230, 30)
        assert (spv["total_frames"], spv["total_vis"], spv["total_lag_vis"]) == (105, 212, 2)
        conn.close()
        qv = query_dag("us", objective="vi", best_path=True, gates_dir=td)
        assert qv["edges"][0]["edge_id"] == "E2_fast_vis" and qv["best_path"]["edges"][0]["edge_id"] == "E2_fast_vis"
        recs = {}
        for obj, raw in (("frames", raw1), ("vi", raw2)):
            outp = os.path.join(td, f"best_{obj}.m64")
            rr = reconstruct_m64("us", use_best=True, objective=obj, out_path=outp, allow_remote=False,
                                 gates_dir=td, packs_root=packs)
            assert open(outp, "rb").read()[1024:] == raw, obj
            recs[obj] = (rr["total_frames"], rr["total_vis"], rr["total_lag_vis"])
        assert recs == {"frames": (100, 230, 30), "vi": (105, 212, 2)}, recs
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["query", "--rom", "us", "--gates-dir", td, "--objective", "vi", "--best-path", "--json"])
        cli = json.loads(buf.getvalue())
        assert rc == 0 and cli["best_path"]["edges"][0]["edge_id"] == "E2_fast_vis", cli
        report["checks"].append({
            "name": "dual_objective_frames_vs_vi_parallel_edges",
            "pass": True, "frames_pick": "E1_fast_frames", "vi_pick": "E2_fast_vis",
            "reconstruct_totals": recs,
        })

    # 1d. Backward-compatible migration of an OLD-schema DB (edges without VI columns)
    with tempfile.TemporaryDirectory(prefix="venturi_dag_mig_") as td:
        old_db = os.path.join(td, "dag_us.sqlite")
        legacy_sql = SCHEMA_SQL.replace(
            "    dur_vis           INTEGER,\n    lag_vis           INTEGER,\n    vi_measured       INTEGER DEFAULT 0,\n", ""
        )
        assert "dur_vis" not in legacy_sql
        c0 = sqlite3.connect(old_db)
        c0.executescript(legacy_sql)
        c0.execute("INSERT INTO nodes VALUES ('A','us','V000','boundary',6,1,0,'0x0000',0,4,'0',1)")
        c0.execute("INSERT INTO nodes VALUES ('B','us','V_END','boundary',6,1,0,'0x0000',0,4,'0',1)")
        c0.execute("INSERT INTO chunks VALUES ('h','us','V000','V000.pack',0,40,10)")
        c0.execute("INSERT INTO edges (edge_id, rom, visit_id, from_node, to_node, chunk_hash, frame_time, sol_id, source_m64) "
                   "VALUES ('old_e','us','V000','A','B','h',10,'old_e','x.m64')")
        c0.commit()
        c0.close()
        conn = open_dag(old_db, create=False)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(edges)")}
        assert {"dur_vis", "lag_vis", "vi_measured"} <= cols, cols
        row = dict(conn.execute("SELECT frame_time, dur_vis, lag_vis, vi_measured FROM edges").fetchone())
        assert row == {"frame_time": 10, "dur_vis": 20, "lag_vis": 0, "vi_measured": 0}, row
        assert ensure_vi_columns(conn) == []  # idempotent
        sp = shortest_path_dag(conn, "us", objective="vi", src="A", dst="B")
        assert sp["feasible"] and sp["total_vis"] == 20
        conn.close()
        report["checks"].append({"name": "old_schema_migration_adds_vi_columns", "pass": True, "row": row})

    # 2. Live JP + US DAG verification (if segment_db exists locally)
    for rom in ("jp", "us"):
        if not os.path.isfile(seg_db_path(rom)):
            continue
        # Never erase live seed censuses or rewrite packs during a self-test.
        with tempfile.TemporaryDirectory(prefix=f"venturi_dag_rt_{rom}_") as td:
            shutil.copyfile(seg_db_path(rom), seg_db_path(rom, td))
            packs = os.path.join(td, "packs")
            st = bootstrap_dag(rom, gates_dir=td, packs_root=packs, verify_roundtrip=True)
            q1 = query_dag(rom, gates_dir=td, visit_id="V037")
            q2 = query_dag(rom, gates_dir=td, zone="6.3", in_gt=10)
            out_m64 = os.path.join(td, f"reconstructed_{rom}.m64")
            rec = reconstruct_m64(rom, use_master=True, out_path=out_m64, allow_remote=False,
                                  gates_dir=td, packs_root=packs)
            assert rec["sha256"] == st["master_sha256"], f"{rom} master SHA-256 mismatch!"
        report["checks"].append({
            "name": f"live_{rom}_bootstrap_and_roundtrip",
            "pass": True,
            "nodes": st["nodes"],
            "edges": st["edges"],
            "unique_chunks": st["unique_chunks"],
            "raw_bytes": st["raw_bytes"],
            "pack_bytes": st["pack_bytes"],
            "dedup_ratio": st["dedup_ratio"],
            "query_visit_ms": q1["elapsed_ms"],
            "query_zone_ms": q2["elapsed_ms"],
            "variant_dedup": st["variant_dedup"],
        })

    return report


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def _print_path(res: Dict[str, Any], title: str) -> None:
    if res.get("feasible") is False:
        print(f"  {title}: INFEASIBLE ({res.get('src')} -> {res.get('dst')})")
        return
    print(f"  {title}:")
    for e in res.get("edges", []):
        print(
            f"    {e['edge_id']:44s} {e['visit_id']:6s} frames={int(e['frame_time']):6d}f "
            f"vis={objective_cost(e, 'vi'):7d} lag_vis={int(e.get('lag_vis') or 0):5d}"
            f"{' (measured)' if e.get('vi_measured') else ''}"
        )
    print(
        f"    TOTAL frames={res['total_frames']:,}f | vis={res['total_vis']:,} | "
        f"lag_vis={res['total_lag_vis']:,} | measured_edges={res['measured_edges']}/{len(res.get('edges', []))}"
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        prog="replay_dag.py",
        description="DAG-Optimized Content-Addressed Replay Cache (SQLite + per-visit .pack + gdrive sync).",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--gates-dir", default=GATES_DIR, help="dir holding dag_{rom}.sqlite (default runs/gpu_gates)")
    common.add_argument("--packs-root", default=None, help="packs root (default <gates-dir>/packs)")

    p_boot = sub.add_parser("bootstrap", help="Import segment_db_{rom}.json + slices into dag_{rom}.sqlite + packs/{rom}/")
    p_boot.add_argument("--rom", choices=["jp", "us"], required=True)
    p_boot.add_argument("--no-verify", action="store_true", help="skip byte-exact round-trip verification")
    p_boot.add_argument("--json", action="store_true")

    p_q = sub.add_parser("query", parents=[common], help="Instant <1ms indexed DAG query (zero pack I/O)")
    p_q.add_argument("--rom", choices=["jp", "us"], required=True)
    p_q.add_argument("--visit", dest="visit_id", help="filter by visit_id (e.g. V037)")
    p_q.add_argument("--zone", help="filter by from_node zone L.A (e.g. 6.3)")
    p_q.add_argument("--in-rng", help="filter by input gRandomSeed16 hex (e.g. 0x6c64)")
    p_q.add_argument("--in-gt", type=int, help="filter by input gt_mod64 (0..63)")
    p_q.add_argument("--in-cf", type=int, help="filter by persistent camera mode bit (0=Lakitu, 4=Mario)")
    p_q.add_argument("--parametric-only", action="store_true", help="only return parametric invariant edges")
    p_q.add_argument("--limit", type=int, default=40)
    p_q.add_argument("--objective", choices=OBJECTIVES, default="frames",
                     help="minimize frames or VI (actionable VI paths prefer fully measured runs)")
    p_q.add_argument("--best-path", action="store_true",
                     help="also print the objective-optimal start->end path through the DAG")
    p_q.add_argument("--json", action="store_true")

    p_rec = sub.add_parser("reconstruct", parents=[common], help="Reconstruct canonical .m64 by fetching only needed pack slices")
    p_rec.add_argument("--rom", choices=["jp", "us"], required=True)
    p_rec.add_argument("--edges", help="comma-separated edge_id list")
    p_rec.add_argument("--sols", help="comma-separated sol_id list")
    p_rec.add_argument("--master", action="store_true", help="reconstruct the full canonical master .m64")
    p_rec.add_argument("--best", action="store_true", help="reconstruct the --objective-optimal start->end DAG path")
    p_rec.add_argument("--objective", choices=OBJECTIVES, default="frames",
                       help="path objective for --best: frames or effective real-N64 VIs")
    p_rec.add_argument("--out", required=True, help="output .m64 file path")
    p_rec.add_argument("--no-remote", action="store_true", help="do not fetch missing .pack files from gdrive")
    p_rec.add_argument("--json", action="store_true")

    p_vi = sub.add_parser(
        "update-vi", aliases=["score-vi"], parents=[common],
        help="Load real-N64 VI measurements (VI-scorer JSON) or set one edge/solution's dur_vis/lag_vis",
    )
    p_vi.add_argument("--rom", choices=["jp", "us"], required=True)
    p_vi.add_argument("measurements", nargs="?", help="VI-scorer JSON {rom, movie, visits:[{visit,dur_frames,dur_vis,lag_vis}]}")
    p_vi.add_argument("--edge", help="single edge_id OR sol_id to set manually (with --dur-vis/--lag-vis)")
    p_vi.add_argument("--dur-vis", type=int)
    p_vi.add_argument("--lag-vis", type=int, default=0)
    p_vi.add_argument("--movie", help="override the measured movie path used for source_m64 matching")
    p_vi.add_argument("--loose", action="store_true",
                      help="if no source_m64 match: fall back to {Vxxx}_base, else a unique same-duration solution")
    p_vi.add_argument("--segment-db", help="ALSO patch dur_vis/lag_vis into this explicit segment_db JSON path")
    p_vi.add_argument("--dry-run", action="store_true")
    p_vi.add_argument("--json", action="store_true")

    p_st = sub.add_parser("stats", parents=[common], help="Print DAG node/edge/chunk counts, dedup ratio, and pack/DB sizes")
    p_st.add_argument("--rom", choices=["jp", "us"], required=True)
    p_st.add_argument("--json", action="store_true")

    p_ic = sub.add_parser("ingest-census", parents=[common],
                          help="Ingest a `venturi_cli.py seed-census --out` JSON: census rows + passing seed edges (0 new pack bytes)")
    p_ic.add_argument("--rom", choices=["jp", "us"], required=True)
    p_ic.add_argument("--json", dest="census_json", required=True, help="seed-census JSON report")
    p_ic.add_argument("--print-json", action="store_true", help="print the ingest result as JSON")

    p_sy = sub.add_parser("sync", help="Sync dag_{rom}.sqlite -> hashmaps/ and packs/{rom}/ -> replays/packs/{rom}/")
    p_sy.add_argument("--rom", choices=["jp", "us", "both"], default="both")
    p_sy.add_argument("--json", action="store_true")

    p_t = sub.add_parser("self-test", help="Run synthetic + live JP/US round-trip, prefix/suffix dedup & query tests")
    p_t.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "bootstrap":
        res = bootstrap_dag(args.rom, verify_roundtrip=not args.no_verify)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(
                f"BOOTSTRAPPED {args.rom.upper()} DAG ({res['elapsed_s']}s): "
                f"nodes={res['nodes']} (split={res['split_nodes']}) | edges={res['edges']} "
                f"(param_inv={res['parametric_inv_edges']}) | chunks={res['unique_chunks']} | "
                f"packs={res['pack_files']}"
            )
            print(
                f"  Storage: raw={res['raw_bytes']:,}B -> packs={res['pack_bytes']:,}B "
                f"(saved {res['dedup_saved_bytes']:,}B, {res['dedup_ratio']:.3f}x) | "
                f"sqlite={res['db_bytes'] / 1024:.1f} KiB"
            )
            print(
                f"  Verified: master_sha256_exact={res['master_roundtrip_sha256_exact']} | "
                f"variants_verified={res['variants_verified']}"
            )
            for vd in res.get("variant_dedup", []):
                print(
                    f"    dedup {vd['sol_id']:48s} ({vd['span']}) "
                    f"pre={vd['shared_prefix_f']:5d}f div={vd['divergent_f']:5d}f suf={vd['shared_suffix_f']:5d}f "
                    f"({vd['dedup_pct']:5.1f}% shared)"
                )
        return 0

    if args.cmd == "query":
        res = query_dag(
            args.rom,
            visit_id=args.visit_id,
            zone=args.zone,
            in_rng=args.in_rng,
            in_gt=args.in_gt,
            in_cf=args.in_cf,
            parametric_only=args.parametric_only,
            limit=args.limit,
            objective=args.objective,
            best_path=args.best_path,
            gates_dir=args.gates_dir,
        )
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(f"DAG QUERY ({args.rom.upper()}, {res['count']} edge(s) in {res['elapsed_ms']:.3f} ms):")
            for e in res["edges"]:
                tag = "INV" if e["is_parametric_inv"] else "EX "
                print(
                    f"  [{tag}] {e['edge_id']:42s} {e['visit_id']} "
                    f"L{e['from_level']}A{e['from_area']} {e['in_rng']}:gt{e['in_gt']:02d}:cf{e['in_cf'] & 4}->{e['out_rng']}:gt{e['out_gt']:02d}:cf{e['out_cf'] & 4} "
                    f"t={e['frame_time']:5d}f vis={e['dur_vis']:6d} lag={e['lag_vis']:4d}{'*' if e['vi_measured'] else ' '} "
                    f"(d={e['delta_vs_base']:+4d}f) "
                    f"pack={e['pack_id']}@{e['byte_offset']}+{e['byte_len']}"
                )
            print(
                f"  TOTAL (listed): frames={res['total_frames']:,}f vis={res['total_vis']:,} "
                f"lag_vis={res['total_lag_vis']:,} (measured edges={res['measured_edges']}; * = VI-measured)"
            )
            sp = res.get("best_path")
            if sp is not None:
                _print_path(sp, f"BEST PATH (--objective {args.objective})")
        return 0

    if args.cmd == "reconstruct":
        eids = [s.strip() for s in args.edges.split(",") if s.strip()] if args.edges else None
        sids = [s.strip() for s in args.sols.split(",") if s.strip()] if args.sols else None
        res = reconstruct_m64(
            args.rom,
            edge_ids=eids,
            sol_ids=sids,
            use_master=args.master,
            use_best=args.best,
            objective=args.objective,
            out_path=args.out,
            allow_remote=not args.no_remote,
            gates_dir=args.gates_dir,
            packs_root=args.packs_root or os.path.join(args.gates_dir, "packs"),
        )
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(
                f"RECONSTRUCTED {args.rom.upper()} -> {res['out']} "
                f"({res['frames']:,}f, {res['bytes']:,}B, {res['edges_count']} edges, "
                f"{res['packs_touched']} packs, {res['elapsed_ms']:.2f} ms, sha256={res['sha256'][:16]}...)"
            )
            _print_path(res, f"EDGES (--objective {args.objective})")
        return 0

    if args.cmd in ("update-vi", "score-vi"):
        conn = open_dag(dag_db_path(args.rom, args.gates_dir), create=False)
        if args.edge:
            if args.dur_vis is None:
                ap.error("--edge requires --dur-vis")
            eids = [] if args.dry_run else update_edge_vi(conn, args.edge, args.dur_vis, args.lag_vis)
            conn.commit()
            res: Dict[str, Any] = {"rom": args.rom, "applied": [{"key": args.edge, "dur_vis": args.dur_vis,
                                                                 "lag_vis": args.lag_vis, "edges_updated": eids}],
                                   "skipped": [], "dry_run": args.dry_run}
        elif args.measurements:
            meas = json.load(open(args.measurements, "r", encoding="utf-8"))
            res = load_vi_measurements(conn, args.rom, meas, movie=args.movie, loose=args.loose, dry_run=args.dry_run)
            if args.segment_db and not args.dry_run:
                res["segment_db_patched"] = patch_segment_db_vi(args.segment_db, res["applied"])
                # archive sync-db uses mtimes to decide whether to re-bootstrap.
                # Checkpoint after writing the JSON so a VI update alone cannot
                # trigger a destructive rebuild of the seed-census tables.
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        else:
            ap.error("update-vi needs a measurements JSON or --edge/--dur-vis")
        conn.close()
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(f"UPDATE-VI {args.rom.upper()}: applied={len(res['applied'])} skipped={len(res['skipped'])}"
                  f"{' (dry-run)' if res.get('dry_run') else ''}")
            for a in res["applied"]:
                print(f"  [OK]   {a.get('sol_id', a.get('key'))} {a.get('span', '')} frames={a.get('dur_frames', '-')} "
                      f"vis={a['dur_vis']} lag={a['lag_vis']} match={a.get('match', 'manual')} edges={len(a['edges_updated'])}")
            for sk in res["skipped"]:
                print(f"  [SKIP] {sk['span']} candidates={sk['candidates']} ({sk['reason']})")
            if "segment_db_patched" in res:
                print(f"  segment_db patched solutions: {res['segment_db_patched']} -> {args.segment_db}")
        return 0

    if args.cmd == "stats":
        dbp = dag_db_path(args.rom, args.gates_dir)
        pdir = packs_dir(args.rom, args.packs_root or os.path.join(args.gates_dir, "packs"))
        conn = open_dag(dbp, create=False)
        res = collect_stats(conn, args.rom, dbp, pdir)
        conn.close()
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(f"=== REPLAY DAG STATS ({args.rom.upper()}) ===")
            print(f"  SQLite DB:       {res['db_path']} ({res['db_bytes'] / 1024:.1f} KiB)")
            print(f"  Nodes:           {res['nodes']} (canonical={res['canonical_nodes']}, split={res['split_nodes']})")
            print(f"  Edges:           {res['edges']} (parametric_inv={res['parametric_inv_edges']}, solutions={res['solutions']})")
            print(f"  Unique chunks:   {res['unique_chunks']} across {res['pack_files']} packfile(s)")
            print(
                f"  Pack storage:    {res['pack_bytes']:,}B vs raw {res['raw_bytes']:,}B "
                f"(saved {res['dedup_saved_bytes']:,}B | dedup ratio {res['dedup_ratio']:.3f}x)"
            )
            print(f"  Master .m64:     {res['master_frames']:,}f (sha256={res['master_sha256'][:16]}...)")
            print(f"  Seed censuses:   {res['seed_censuses']} (visits={res['seed_census_visits']}, "
                  f"census-expanded edges={res['census_edges']})")
        return 0

    if args.cmd == "ingest-census":
        dbp = dag_db_path(args.rom, args.gates_dir)
        with open(args.census_json) as fp:
            cen = json.load(fp)
        if not os.path.isfile(dbp):
            sys.stderr.write(f"ERROR: DAG DB not found: {dbp} (run `gpu dag -- bootstrap --rom {args.rom}` first)\n")
            return 2
        conn = open_dag(dbp, create=False)
        try:
            res = ingest_census(conn, args.rom, cen)
        finally:
            conn.close()
        if args.print_json:
            print(json.dumps(res, indent=2))
        else:
            print(f"[ingest-census] {res['visit_id']} ({args.rom}) -> {dbp}: {res['census_rows']} census row(s), "
                  f"+{res['edges_added']} edge(s) (skipped {res['skipped_existing']} already present), "
                  f"chunk={str(res['chunk_hash'])[:12]} new_pack_bytes=0")
            if res["chunk_hash"] is None:
                print(f"  NOTE: {res['note']}")
        return 0

    if args.cmd == "sync":
        roms = ["jp", "us"] if args.rom == "both" else [args.rom]
        res = sync_dag_to_gdrive(roms)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            for item in res["synced"]:
                print(
                    f"SYNCED {item['rom'].upper()}: "
                    f"{item['remote_db']} ({item['db_bytes'] / 1024:.1f} KiB) + "
                    f"{item['remote_packs']} ({item['remote_pack_count']} packs)"
                )
        return 0

    if args.cmd == "self-test":
        res = run_self_test()
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            for c in res["checks"]:
                print(f"[PASS] {c['name']}: {json.dumps({k: v for k, v in c.items() if k not in ('name', 'pass', 'variant_dedup')})}")
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
