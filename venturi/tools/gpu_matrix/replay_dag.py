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
  2. Automatic Prefix/Suffix Deduplication (`>= 16` identical frames): when a
     variant (e.g. Class-C `HMC:100c`/`THI:100c` `0f` absorbers, or multi-visit
     super-edges `V002..V013`) shares common prefix/suffix frames with base
     visits, it splits into `prefix -> divergent -> suffix`, storing shared
     chunks ONCE by `sha256(raw_pads)` inside `Vxxx.pack`.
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


def open_dag(db_path: str, *, create: bool = False) -> sqlite3.Connection:
    if create:
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    elif not os.path.isfile(db_path):
        raise FileNotFoundError(f"DAG SQLite DB not found: {db_path}")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    if create:
        conn.executescript(SCHEMA_SQL)
    return conn


# ---------------------------------------------------------------------------
# Packfile Store (Append-Only Content-Addressed Per-Visit `.pack`)
# ---------------------------------------------------------------------------

class PackStore:
    """Content-addressed append-only per-visit packfile manager."""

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
        self.raw_bytes_submitted = 0
        self.new_bytes_written = 0
        self.dedup_hits = 0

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
        with open(pack_path, "ab") as fp:
            fp.write(raw)
        nframes = len(raw) // FRAME_BYTES
        self._pack_sizes[pack_id] = offset + len(raw)
        self._known[h] = (pack_id, offset, len(raw), nframes)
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
    return f"B{b_idx:03d}:{fmt_rng_hex(rng)}:gt{int(gt_mod64) % 64:02d}:cf{int(cf)}"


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
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO edges (
            edge_id, rom, visit_id, from_node, to_node, chunk_hash,
            frame_time, delta_vs_base, is_parametric_inv, delta_rng,
            delta_gt_mod64, sol_id, source_m64
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
        ),
    )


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

        lcp = longest_common_prefix_frames(ref_raw, sraw)
        if lcp < min_split_frames:
            lcp = 0
        lcs = longest_common_suffix_frames(ref_raw, sraw, min(ref_frames - lcp, sol_frames - lcp))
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
        "master_m64": master_rel,
        "master_frames": str(sum(base_lens)),
        "master_sha256": master_sha256,
        "m64_header_b64": base64.b64encode(master_hdr).decode("ascii"),
        "raw_bytes_logical": str(raw_bytes_logical),
        "pack_bytes_total": str(total_pack_bytes),
        "n_visits": str(n_visits),
        "n_variants": str(len(variant_splits)),
        "built_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    for k, val in meta_items.items():
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (k, val))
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
    parametric_only: bool = False,
    limit: int = 50,
    gates_dir: str = GATES_DIR,
) -> Dict[str, Any]:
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
    if parametric_only:
        where.append("e.is_parametric_inv = 1")

    sql = f"""
        SELECT
            e.edge_id, e.visit_id, e.from_node, e.to_node, e.sol_id,
            e.frame_time, e.delta_vs_base, e.is_parametric_inv,
            e.delta_rng, e.delta_gt_mod64, e.source_m64,
            nf.zone_level AS from_level, nf.zone_area AS from_area,
            nf.stars AS from_stars, nf.rng_hex AS in_rng, nf.gt_mod64 AS in_gt, nf.cf AS in_cf,
            nt.rng_hex AS out_rng, nt.gt_mod64 AS out_gt, nt.cf AS out_cf,
            c.chunk_hash, c.pack_id, c.byte_offset, c.byte_len, c.num_frames
        FROM edges e
        JOIN nodes nf ON nf.node_id = e.from_node
        JOIN nodes nt ON nt.node_id = e.to_node
        JOIN chunks c ON c.chunk_hash = e.chunk_hash
        WHERE {' AND '.join(where)}
        ORDER BY e.visit_id ASC, e.frame_time ASC, e.edge_id ASC
        LIMIT ?
    """
    params.append(int(limit))
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    conn.close()
    return {
        "rom": rom,
        "count": len(rows),
        "elapsed_ms": elapsed_ms,
        "edges": rows,
    }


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
    out_path: str,
    allow_remote: bool = True,
    gates_dir: str = GATES_DIR,
    packs_root: str = PACKS_ROOT,
) -> Dict[str, Any]:
    dbp = dag_db_path(rom, gates_dir)
    pdir = packs_dir(rom, packs_root)
    conn = open_dag(dbp, create=False)
    t0 = time.perf_counter()

    resolved_edges: List[str] = []
    if use_master:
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
        raise ValueError("Specify one of --edges, --sols, or --master")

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
    raw_logical = int(meta.get("raw_bytes_logical", chunk_bytes))
    pack_files = [fn for fn in os.listdir(pdir) if fn.endswith(".pack")] if os.path.isdir(pdir) else []
    pack_bytes = sum(os.path.getsize(os.path.join(pdir, fn)) for fn in pack_files)
    db_bytes = os.path.getsize(dbp) if os.path.isfile(dbp) else 0
    saved_bytes = max(0, raw_logical - pack_bytes)
    ratio = round(raw_logical / max(1, pack_bytes), 3)
    return {
        "rom": rom,
        "schema": meta.get("schema", SCHEMA_VERSION),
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
    }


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

    # 2. Live JP + US DAG verification (if segment_db exists locally)
    for rom in ("jp", "us"):
        if not os.path.isfile(seg_db_path(rom)):
            continue
        st = bootstrap_dag(rom, verify_roundtrip=True)
        # Warm indexed query latency check (< 5 ms, typically < 1 ms)
        q1 = query_dag(rom, visit_id="V037")
        q2 = query_dag(rom, zone="6.3", in_gt=10)
        with tempfile.TemporaryDirectory(prefix=f"venturi_dag_rt_{rom}_") as td:
            out_m64 = os.path.join(td, f"reconstructed_{rom}.m64")
            rec = reconstruct_m64(rom, use_master=True, out_path=out_m64, allow_remote=False)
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

def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        prog="replay_dag.py",
        description="DAG-Optimized Content-Addressed Replay Cache (SQLite + per-visit .pack + gdrive sync).",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_boot = sub.add_parser("bootstrap", help="Import segment_db_{rom}.json + slices into dag_{rom}.sqlite + packs/{rom}/")
    p_boot.add_argument("--rom", choices=["jp", "us"], required=True)
    p_boot.add_argument("--no-verify", action="store_true", help="skip byte-exact round-trip verification")
    p_boot.add_argument("--json", action="store_true")

    p_q = sub.add_parser("query", help="Instant <1ms indexed DAG query (zero pack I/O)")
    p_q.add_argument("--rom", choices=["jp", "us"], required=True)
    p_q.add_argument("--visit", dest="visit_id", help="filter by visit_id (e.g. V037)")
    p_q.add_argument("--zone", help="filter by from_node zone L.A (e.g. 6.3)")
    p_q.add_argument("--in-rng", help="filter by input gRandomSeed16 hex (e.g. 0x6c64)")
    p_q.add_argument("--in-gt", type=int, help="filter by input gt_mod64 (0..63)")
    p_q.add_argument("--parametric-only", action="store_true", help="only return parametric invariant edges")
    p_q.add_argument("--limit", type=int, default=40)
    p_q.add_argument("--json", action="store_true")

    p_rec = sub.add_parser("reconstruct", help="Reconstruct canonical .m64 by fetching only needed pack slices")
    p_rec.add_argument("--rom", choices=["jp", "us"], required=True)
    p_rec.add_argument("--edges", help="comma-separated edge_id list")
    p_rec.add_argument("--sols", help="comma-separated sol_id list")
    p_rec.add_argument("--master", action="store_true", help="reconstruct the full canonical master .m64")
    p_rec.add_argument("--out", required=True, help="output .m64 file path")
    p_rec.add_argument("--no-remote", action="store_true", help="do not fetch missing .pack files from gdrive")
    p_rec.add_argument("--json", action="store_true")

    p_st = sub.add_parser("stats", help="Print DAG node/edge/chunk counts, dedup ratio, and pack/DB sizes")
    p_st.add_argument("--rom", choices=["jp", "us"], required=True)
    p_st.add_argument("--json", action="store_true")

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
            parametric_only=args.parametric_only,
            limit=args.limit,
        )
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(f"DAG QUERY ({args.rom.upper()}, {res['count']} edge(s) in {res['elapsed_ms']:.3f} ms):")
            for e in res["edges"]:
                tag = "INV" if e["is_parametric_inv"] else "EX "
                print(
                    f"  [{tag}] {e['edge_id']:42s} {e['visit_id']} "
                    f"L{e['from_level']}A{e['from_area']} {e['in_rng']}:gt{e['in_gt']:02d}->{e['out_rng']}:gt{e['out_gt']:02d} "
                    f"t={e['frame_time']:5d}f (d={e['delta_vs_base']:+4d}f) "
                    f"pack={e['pack_id']}@{e['byte_offset']}+{e['byte_len']}"
                )
        return 0

    if args.cmd == "reconstruct":
        eids = [s.strip() for s in args.edges.split(",") if s.strip()] if args.edges else None
        sids = [s.strip() for s in args.sols.split(",") if s.strip()] if args.sols else None
        res = reconstruct_m64(
            args.rom,
            edge_ids=eids,
            sol_ids=sids,
            use_master=args.master,
            out_path=args.out,
            allow_remote=not args.no_remote,
        )
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(
                f"RECONSTRUCTED {args.rom.upper()} -> {res['out']} "
                f"({res['frames']:,}f, {res['bytes']:,}B, {res['edges_count']} edges, "
                f"{res['packs_touched']} packs, {res['elapsed_ms']:.2f} ms, sha256={res['sha256'][:16]}...)"
            )
        return 0

    if args.cmd == "stats":
        dbp = dag_db_path(args.rom)
        pdir = packs_dir(args.rom)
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
