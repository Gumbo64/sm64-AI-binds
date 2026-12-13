import struct

import pytest

import jp_wdw_downtown as town
from midlevel_0f import absorb_rank, build_parser


@pytest.mark.parametrize("delay", [0, 1, 2])
def test_extend_preserves_shifted_suffix_and_boot_counts(delay):
    at = 1024 + 4 * town.DELAY
    prefix = bytearray(1024 + 4 * town.ENTRY)
    prefix[at:at + 4] = struct.pack(">Hbb", 0, -23, 52)
    base = bytes(1024) + bytes(range(4)) * 129176
    result = town.extend(base, bytes(prefix), delay)
    assert result[at:at + 4 * delay] == bytes(4 * delay)
    assert result[at + 4 * delay:len(prefix) + 4 * delay] == prefix[at:]
    assert result[len(prefix) + 4 * delay:] == base[len(prefix) + 32:]
    assert struct.unpack_from("<I", result, 24)[0] == 129168 + delay
    assert struct.unpack_from("<I", result, 12)[0] == 2 * (129168 + delay)


def test_group_filters_sparkles_and_unrelated_coins():
    coin = dict(slot=10, parent_slot=75, bhv="0x007f5380", coin_value=1)
    objects = [coin, dict(coin, slot=51, parent_slot=2), dict(coin, slot=11, bhv="0x007f5460")]
    assert town.group(objects, {74, 75}) == {10: 75}


def test_coin_priority_is_opt_in_and_respects_tolerance():
    args = build_parser().parse_args(["absorb", "trial", "--ref", "base", "--rom", "jp", "--at", "12"])
    assert not args.coin_first
    miss = dict(same_stars=True, same_zone=True, end_dist=0, furthest_ok=20, coins=95)
    grab = dict(miss, end_dist=1, coins=100)
    assert absorb_rank(miss, False, 2) < absorb_rank(grab, False, 2)
    assert absorb_rank(grab, True, 2) < absorb_rank(miss, True, 2)
    for other in (dict(grab, end_dist=3), dict(grab, same_zone=False), dict(grab, same_stars=False)):
        assert absorb_rank(miss, True, 2) < absorb_rank(other, True, 2)


def test_diagnostic_filters_other_phases_and_rejects_wrong_window():
    from jp_wdw_probe import entry_seeds
    report = {"rom": "jp", "from": 110730, "to": 111635,
              "passing": [{"seed": 7, "dgt": -8}, {"seed": 8, "dgt": -7}]}
    assert entry_seeds(report) == [7]
    with pytest.raises(ValueError):
        entry_seeds(dict(report, to=111300))


def test_absorb_success_rejects_exact_position_with_five_missing_coins():
    from midlevel_0f import absorb_success
    miss = dict(same_stars=True, same_zone=True, end_dist=0, coin_diff=-5)
    assert absorb_success(miss, 0, 25, False)
    assert not absorb_success(miss, 0, 25, True)
    assert not absorb_success(None, 0, 25, True)
    assert absorb_success(dict(miss, coin_diff=0), 0, 25, True)
    assert not absorb_success(dict(miss, coin_diff=0, end_dist=26), 0, 25, True)
