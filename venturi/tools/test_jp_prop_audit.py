"""Regression tests for the JP inventory, partial VI ledger and exact WDW bank."""
import json
import struct
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import jp_prop_audit as audit
import midlevel_0f as mid


def test_inventory_checks_header_and_payload(tmp_path):
    data = bytearray(1028)
    data[:4] = b"M64\x1a"
    struct.pack_into("<IH", data, 228, 0x4eaa3d0e, 74)
    (tmp_path / "us_name.m64").write_bytes(data)
    (tmp_path / "chunks").mkdir()
    struct.pack_into("<I", data, 24, 1)
    (tmp_path / "chunks/alt.m64").write_bytes(data)
    data[232] = 69
    (tmp_path / "jp_name.m64").write_bytes(data)
    a, b = audit.inventory(tmp_path, data)
    assert a["samples_match"] and not b["samples_match"]
    assert a["input_sha256"] == b["input_sha256"]
    assert a["sha256"] != b["sha256"]


def score(n, frames):
    visits = [dict(visit=f"V{i:03}", course="WDW", stars_in=0, stars_out=0,
                   in_rng=0, start_frame=i, end_frame=i+1, dur_frames=1, dur_vis=2)
              for i in range(n)]
    visits[-1].update(end_frame=frames, dur_frames=frames-n+1)
    return dict(rom="jp", deterministic=True, fresh_eeprom=True, randomize_interrupt=False,
                gt_alignment_ok=True, total_frames=frames, lead_polls=1, visits=visits,
                total_vis=2*n)


def test_unfinished_visit_is_excluded():
    rows = list(audit.splits(score(100, 129176), score(85, 109892)))
    assert len(rows) == 84 and rows[-1][0] == "V083"


@pytest.mark.parametrize("field", ["deterministic", "gt_alignment_ok", "fresh_eeprom", "total_vis"])
def test_reject_bad_scores(field):
    trial = score(85, 109892)
    trial[field] = False
    with pytest.raises(ValueError):
        list(audit.splits(score(100, 129176), trial))


def test_zero_tolerance_bank_keeps_wasm_coordinates(monkeypatch, tmp_path):
    pos = (123.123046875, -56.8125, 17.0)
    state = SimpleNamespace(pos=pos, rng=1, level=11, area=1, stars=100)
    core = SimpleNamespace(FastState=lambda *_: state)
    pad = SimpleNamespace(button=0, stick_x=0, stick_y=0)
    monkeypatch.setattr(mid, "_load_rom_and_pads", lambda *_: (core, MagicMock(), {}, [pad]))
    monkeypatch.setattr(mid, "_read_cf", lambda *_: 4)
    monkeypatch.setitem(sys.modules, "port_cf0_lockstep", MagicMock())
    monkeypatch.setattr(mid.mp, "get_context", MagicMock())
    path = tmp_path / "bank.json"
    assert mid.main(["mine", "fixture.m64", "--rom", "jp", "--from", "0", "--to", "1",
                     "--max-dist", "0", "--out", str(path)]) == 0
    assert tuple(json.loads(path.read_text())["base_pos"]) == pos


def test_failed_full_goal_is_kept_as_a_prefix(monkeypatch):
    result = dict(end_state=dict(stars=100, cameraSelectionFlags=5),
                  checks=dict(expect_grand_star=dict(first_hit=None)))
    result["pass"] = False
    proc = SimpleNamespace(returncode=1, stdout=json.dumps(result))
    monkeypatch.setattr(audit.subprocess, "run", lambda *args, **kwargs: proc)
    assert audit.replay("trial.m64") == dict(stars=100, end_cf=5, full=False, first_hit=None)


def test_downtown_changes_only_sticks_and_rejects_reapplication():
    movie = bytearray(1024 + 4 * 109007)
    struct.pack_into(">Hbb", movie, 1024 + 4 * 105184, 8192, -8, -93)
    struct.pack_into(">Hbb", movie, len(movie) - 4, 0, -30, 71)
    trial = audit.downtown(movie)
    assert struct.unpack_from(">Hbb", trial, 1024 + 4 * 105184) == (8192, -8, -65)
    assert struct.unpack_from(">Hbb", trial, len(movie) - 4) == (0, -26, 61)
    assert sum(a != b for a, b in zip(movie, trial, strict=True)) == 3
    with pytest.raises(ValueError):
        audit.downtown(trial)


def test_skip_preserves_b_and_frame_count():
    data = bytes(1024 + 4 * 105157) + struct.pack(">Hbb", 0x4000, 0, 0)
    result = audit.skip_dialog(data)
    assert result == data[:-2] + bytes([127, 0])
    with pytest.raises(ValueError):
        audit.skip_dialog(result)
