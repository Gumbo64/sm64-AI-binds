import sys
from types import SimpleNamespace

import pytest

import midlevel_0f as mid
from jp_wdw_banks import coverage, signed


def test_coverage_counts_collisions_and_skips():
    assert coverage([[65110, -4], [4], [15]], {-4, 0, 15, 20}) == dict(
        choices=8, distinct=6, low=-4, high=19, matches=[-4, 0, 15])
    assert signed(65114 + 3) == 3


@pytest.mark.parametrize("floor, expected", [(None, []), (58, ["pickup"]), (59, None)])
def test_coin_floor_precedes_seed_dedup(monkeypatch, floor, expected):
    state = SimpleNamespace(level=11, area=2, stars=100, pos=(0, 0, 0), rng=42, coins=0)
    game = SimpleNamespace(step_game=lambda pad: setattr(state, "coins", 57 + pad))
    monkeypatch.setitem(sys.modules, "sm64_binds", SimpleNamespace(GamePad=lambda b, x, y: b))
    monkeypatch.setitem(sys.modules, "port_cf0_lockstep", SimpleNamespace(
        _load_snap=lambda *args: None, _save_snap=lambda g: None))
    monkeypatch.setattr(mid, "_read_cf", lambda *args: 4)
    bank = dict(f_start=0, target_frame=1, base_pos=state.pos, base_level=11, base_area=2,
                base_stars=100, base_cf=4,
                transfer=[dict(start_frame=0, label="pickup", new_pads=[[1, 0, 0]], replace_len=1)])
    if floor is not None:
        bank["min_coins"] = floor
    result = mid.compose_replay(game, state, {}, [(0, 0, 0)], [bank], None, 0, {42})
    assert result["layers"][0]["coins_before_filter"] == {57: 1, 58: 1}
    if expected is None:
        assert not result["hits"]
    else:
        assert [e["label"] for e in result["hits"][0]["edits"]] == expected


def test_merge_same_checkpoint_only():
    from jp_wdw_banks import merge_transfers
    row = dict(entry_rng=12, exit_rng=99, delta_rng=2, frame=21, end_dist=0, label="x")
    bank = dict(rom="jp", seed_m64="trial", target_frame=30, base_rng=44, base_pos=[1, 2, 3],
                base_stars=100, base_level=11, base_area=2, base_cf=4, preserve_cf=True,
                max_dist=0, f_start=20, f_end=23, transfer=[row])
    other = dict(bank, f_start=10, f_end=15, transfer=[dict(row, frame=12, entry_rng=32)])
    result = merge_transfers([bank, other])
    assert (result["f_start"], result["f_end"]) == (10, 23)
    assert [r["frame"] for r in result["transfer"]] == [12]
    assert "entry_rng" not in result["transfer"][0]
    with pytest.raises(ValueError):
        merge_transfers([bank, dict(other, base_rng=45)])


def test_compare_rejects_truncated_seeds():
    from jp_wdw_banks import compare
    census = dict(rom="jp", **{"from": 110730, "to": 111635},
                  passing=[dict(seed=s, dgt=-8) for s in
                           [0x2e8b, 0xebc7, 0xc1f5, 0x0c75, 0xfd59, 0x27d1,
                            0xdc50, 0xd143, 0xc1fe, 0xc9f8, 0xbd57]])
    banks = [dict(_path="c", target_frame=110722, base_rng=0x1237, transfer=[dict(delta_rng=15)])]
    result = dict(check_at=None, target_count=11, banks=["c"], final_seeds_hex=["0x1237"],
                  final_distinct_seeds=1)
    report = compare(banks, census, result)
    assert report["targets"][0] == 1937
    assert report["observed"] == [0] and report["observed_hits"] == []
    with pytest.raises(ValueError, match="truncated"):
        compare(banks, census, dict(result, final_distinct_seeds=2))
