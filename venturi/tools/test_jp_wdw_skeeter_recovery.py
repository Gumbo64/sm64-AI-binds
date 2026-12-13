"""Unit tests for jp_wdw_skeeter_recovery.py."""

from pathlib import Path
import pytest

from jp_wdw_skeeter_recovery import (
    ENTRY,
    REF_DOWNTOWN_ENTRY,
    REF_L6A2_EXIT,
    SEED_NAME,
    WDW_AREA2_COIN_SUPPLY,
    build_wdw_downtown_seed,
    format_atlas_search_cmd,
    probe_local_steering,
    total_area2_coins,
)

SWARM_DIR = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm")
PREFIX_PATH = SWARM_DIR / "astra_jp_120star_prop_wr" / "jp_v136_sl5_m8_100star_wdw58_110722_nosave_PREFIX.m64"
BASE_PATH = SWARM_DIR / "shared_notes" / "jp_v136_astra_cf4_120star_129176_268096vi.m64"


def test_wdw_area2_coin_supply_totals_45_and_103_max():
    assert total_area2_coins() == 45
    assert 58 + total_area2_coins() == 103
    assert WDW_AREA2_COIN_SUPPLY["skeeter_75"] + WDW_AREA2_COIN_SUPPLY["skeeter_74"] == 6


def test_format_atlas_search_cmd_enforces_guardrails():
    cmd = format_atlas_search_cmd(f"shared_notes/{SEED_NAME}", "shared_notes/base.m64")
    assert cmd[:4] == ["python3", "tools/venturi_cli.py", "run", "engine/atlases/star120_jp.json"]
    assert "5" in cmd
    assert "--rom" in cmd and cmd[cmd.index("--rom") + 1] == "jp"
    assert "--trial-from" in cmd and cmd[cmd.index("--trial-from") + 1] == str(ENTRY)
    goal = cmd[cmd.index("--trial-goal") + 1]
    assert goal == "stars:102@6.2+WDW:5+WDW:7"
    assert "0x" not in goal  # 1-based COURSE:BIT, never hex masks
    sep = cmd.index("--")
    extra = cmd[sep + 1 :]
    assert "--corridor" in extra and extra[extra.index("--corridor") + 1] == "off"
    assert "--ts-frontier" in extra
    assert "--ts-arrivals" in extra
    assert "--guide-from" in extra and extra[extra.index("--guide-from") + 1] == str(REF_DOWNTOWN_ENTRY)
    assert "--guide-to" in extra and extra[extra.index("--guide-to") + 1] == str(REF_L6A2_EXIT)


def test_build_wdw_downtown_seed_rejects_bad_length(tmp_path):
    bad = tmp_path / "bad.m64"
    bad.write_bytes(b"\x00" * 2048)
    with pytest.raises(ValueError):
        build_wdw_downtown_seed(bad, tmp_path / "out.m64")


@pytest.mark.skipif(not (PREFIX_PATH.exists() and BASE_PATH.exists()), reason="live swarm files absent")
def test_live_build_seed_and_local_steering_probes(tmp_path):
    out = tmp_path / SEED_NAME
    st = build_wdw_downtown_seed(PREFIX_PATH, out)
    assert out.exists() and out.stat().st_size == 1024 + 4 * ENTRY
    assert (st["level"], st["area"], st["stars"], st["coins"], st["rng"], st["gt"]) == (
        11,
        2,
        100,
        58,
        0x1237,
        110723,
    )
    assert st["cf4_preserved"] is True

    res = probe_local_steering(BASE_PATH, PREFIX_PATH)
    assert res["base_trial"]["sk75_kill_frame"] == 110912
    assert res["base_trial"]["sk74_kill_frame"] == 111095
    assert res["base_trial"]["coins_at_111368"] == 95
    assert res["base_trial"]["red_coins_at_111368"] == 8
    assert res["gazebo_drop_111287_4f"]["coins_at_111315"] == 94
    assert res["par54_steer_111036_15f"]["coins_at_111059"] == 74
