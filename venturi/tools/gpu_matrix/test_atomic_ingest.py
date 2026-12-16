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


def test_hub_actionable():
    from types import SimpleNamespace

    st = SimpleNamespace(level=6, action=0x0C400201, transition=0, dialog=-1, time_stop=0)
    for level in (6, 16, 26):
        st.level = level
        assert segment_db.is_hub_actionable(st)
    for key, value in (
        ("level", 8), ("transition", 1), ("dialog", 0), ("time_stop", 8),
        ("action", 0x1327),  # ACT_EXIT_LAND_SAVE_DIALOG
        ("action", 0x20467),  # ACT_DEATH_EXIT_LAND
        ("action", 0x20460),  # ACT_HARD_BACKWARD_GROUND_KB
    ):
        blocked = SimpleNamespace(**{**vars(st), key: value})
        assert not segment_db.is_hub_actionable(blocked)
    st.time_stop = 0x40
    assert segment_db.is_hub_actionable(st)


def test_death_exit_single_visit_splices(monkeypatch):
    """Exercise both cuts without requiring ROMs or a large movie fixture."""
    from types import SimpleNamespace

    class Game:
        def __init__(self):
            self.state = SimpleNamespace(level=16, area=1, stars=0, coins=0, gt=1, rng=0,
                                         camera_selection_flags=4, save_flags=0, course_stars=b"",
                                         pos=(0, 0, 0), transition=0, dialog=-1, time_stop=0, action=0x0C400201)

        def step_game(self, pad):
            self.state.gt += 1
            vars(self.state).update(pad)

    monkeypatch.setattr(segment_db.SM64GameGenerator, "from_file", lambda _: SimpleNamespace(create_game=Game))
    monkeypatch.setattr(segment_db.jc, "FastState", lambda g, _: g.state)
    monkeypatch.setattr(segment_db.jc, "load_m64", lambda pads: (None, pads))

    def movie(death):
        pads = []
        for stars, delta in enumerate((19, 28), 1):
            pads.append(dict(level=8, stars=stars, action=0x1302))
            pads.append(dict(level=6, action=0x1928 if death else 0x1904))
            if death:
                pads.extend([dict(action=0x20467), dict(action=0x20460)])
            else:
                pads.extend([dict(action=0x1327)] * (2 + delta))
            pads.append(dict(action=0x0C400201))
        return pads

    master, _ = segment_db.extract_visit_boundaries("us", movie(False))
    candidate, _ = segment_db.extract_visit_boundaries("us", movie(True))
    assert [(a, b) for a, b, _, _ in segment_db.aligned_spans(master, candidate)] == [(0, 0), (1, 1)]
    assert [v["dur"] - m["dur"] for v, m in zip(candidate, master)] == [-19, -28]
    assert candidate[0]["end_f"] == candidate[1]["start_f"] == 5
    truncated, _ = segment_db.extract_visit_boundaries("us", movie(True)[:-1])
    assert truncated[-1]["end_kind"] == "movie_end"
    assert len(list(segment_db.aligned_spans(master, truncated))) == 1
    interrupted, _ = segment_db.extract_visit_boundaries(
        "us", [dict(level=8, stars=1), dict(level=6, action=0x1327), dict(level=7)])
    assert [(v["end_f"], v["end_kind"]) for v in interrupted] == [(2, "course_exit"), (3, "movie_end")]
    final, _ = segment_db.extract_visit_boundaries("us", [dict(level=21), dict(level=34, action=0x1909), {}])
    assert len(final) == 1
    assert (final[0]["course"], final[0]["grand_star_f"], final[0]["end_f"]) == ("BitS", 2, 3)


def test_actionable_paths_and_vi_alignment(tmp_path):
    """A variant can finish with a different RNG. Never mix identical input chunks at split nodes."""
    gates = str(tmp_path)
    packs = str(tmp_path / "packs")
    state = dict(level=6, area=1, stars=120, rng=0, gt=1, cf=4, pos=[0, 0, 0])
    visits = []
    for i in range(2):
        vid = f"V{i:03d}"
        solutions = []
        for tag, rng, length in (("base", 0, 50), ("alt", 1, 48)):
            sid = f"{vid}_{tag}"
            path = tmp_path / (sid + ".bin")
            path.write_bytes(bytes(4 * length))
            solutions.append(dict(sol_id=sid, slice_path=str(path), dur=length, span_start=i, span_end=i,
                                  base_in_rng=rng if i else 0, base_out_rng=rng, source_m64=tag))
        visits.append(dict(visit_id=vid, idx=i, course_level=8, stars_in=120, entry_state=state,
                           exit_state=state, solutions=solutions))
    (tmp_path / "segment_db_us.json").write_text(json.dumps(dict(boundary_mode="castle_actionable", visits=visits)))
    stats = replay_dag.bootstrap_dag("us", gates_dir=gates, packs_root=packs)
    assert stats["split_nodes"] == 0 and stats["unique_chunks"] == 2
    conn = replay_dag.open_dag(stats["db_path"])
    assert replay_dag.shortest_path_dag(conn, "us")["total_frames"] == 96
    measurement = dict(movie="base", deterministic=True, visits=[
        dict(dur_frames=50, dur_vis=105), dict(dur_frames=49, dur_vis=110)])
    with pytest.raises(ValueError, match="boundaries"):
        replay_dag.load_vi_measurements(conn, "us", measurement, loose=True)
    assert not conn.execute("SELECT 1 FROM edges WHERE vi_measured").fetchone()
    measurement["visits"][1]["dur_frames"] = 50
    replay_dag.load_vi_measurements(conn, "us", measurement)
    assert replay_dag.shortest_path_dag(conn, "us", objective="vi")["total_vis"] == 215
    conn.close()


def test_live_ssl_actionable_boundaries():
    """Use the actual Death Exit and normal inputs when installed locally."""
    winner = (Path(segment_db.BASE_DIR) / "runs/ds_swarm/shared_notes"
              / "us_v136_dsg_cf4_120star_128714_m64f_viopt_astra34_VERIFIED.m64")
    ref = Path(segment_db.jc.US_M64)
    if not (winner.is_file() and ref.is_file() and Path(segment_db.jc.US_ROM).is_file()):
        pytest.skip("requires the US replay bank and ROM")
    base, _ = segment_db.extract_visit_boundaries("us", str(ref))
    candidate, _ = segment_db.extract_visit_boundaries("us", str(winner))
    spans = list(segment_db.aligned_spans(base, candidate))
    assert len(spans) == 100
    for idx, delta in [(17, -10), (49, -19), (53, -28)]:
        a, b, first, last = spans[idx]
        assert (a, b) == (idx, idx)
        assert last["end_f"] - first["start_f"] == base[idx]["dur"] + delta
        assert last["exit_state"]["pos"] == base[idx]["exit_state"]["pos"]
