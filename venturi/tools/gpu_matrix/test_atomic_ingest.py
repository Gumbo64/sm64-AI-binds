"""Unit tests for strictly atomic disk/SQLite/pack ingestion in replay_dag & segment_db."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

GPU_MATRIX_DIR = Path(__file__).resolve().parent
if str(GPU_MATRIX_DIR) not in sys.path:
    sys.path.insert(0, str(GPU_MATRIX_DIR))

import replay_dag  # noqa: E402
import segment_db  # noqa: E402


def test_packstore_transaction_commit_and_rollback(tmp_path: Path) -> None:
    db_path = str(tmp_path / "dag_us.sqlite")
    pdir = str(tmp_path / "packs")
    conn = replay_dag.open_dag(db_path, create=True)
    ps = replay_dag.PackStore(conn, "us", pdir)

    chunk_a = b"\x00\x01\x02\x03" * 10  # 40 bytes = 10 frames
    chunk_b = b"\x04\x05\x06\x07" * 15  # 60 bytes = 15 frames
    chunk_c = b"\x08\x09\x0a\x0b" * 12  # 48 bytes = 12 frames

    # 1. Clean atomic commit
    with ps.transaction():
        ha = ps.put("V001", chunk_a)
    pack1 = tmp_path / "packs" / "V001.pack"
    assert pack1.exists() and pack1.stat().st_size == len(chunk_a)
    assert conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == 1

    # 2. Failed transaction touching existing V001.pack AND new V002.pack must roll back BOTH!
    with pytest.raises(RuntimeError, match="boom"):
        with ps.transaction():
            hb = ps.put("V001", chunk_b)
            hc = ps.put("V002", chunk_c)
            assert hb in ps._known and hc in ps._known
            raise RuntimeError("boom")

    # Existing pack truncated back to exact committed size; new pack unlinked; SQLite untouched!
    assert pack1.stat().st_size == len(chunk_a)
    assert not (tmp_path / "packs" / "V002.pack").exists()
    assert conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == 1
    assert ha in ps._known
    assert replay_dag.chunk_sha256(chunk_b) not in ps._known
    assert replay_dag.chunk_sha256(chunk_c) not in ps._known

    # 3. Crash recovery on re-open: orphaned trailing bytes appended by a simulated SIGKILL
    #    and a completely orphaned pack file must be cleaned up automatically!
    with open(pack1, "ab") as fp:
        fp.write(b"\xff\xee\xdd\xcc" * 5)
    orphan = tmp_path / "packs" / "V099.pack"
    orphan.write_bytes(b"\xaa\xbb\xcc\xdd" * 4)
    assert pack1.stat().st_size == len(chunk_a) + 20

    ps2 = replay_dag.PackStore(conn, "us", pdir)
    assert pack1.stat().st_size == len(chunk_a)
    assert not orphan.exists()
    assert ps2._pack_sizes["V001.pack"] == len(chunk_a)
    conn.close()


def test_segment_db_atomic_write_preserves_file_on_error(tmp_path: Path) -> None:
    target = tmp_path / "segment_db_us.json"
    segment_db._atomic_write_json(str(target), {"ok": True, "version": 1}, indent=2)
    assert json.loads(target.read_text()) == {"ok": True, "version": 1}

    # Unserializable payload must raise BEFORE touching `target` and leave zero .tmp files!
    with pytest.raises(TypeError):
        segment_db._atomic_write_json(str(target), {"bad": object()}, indent=2)

    assert json.loads(target.read_text()) == {"ok": True, "version": 1}
    assert list(tmp_path.glob("*.tmp")) == []
