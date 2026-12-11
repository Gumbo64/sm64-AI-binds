"""v112: `convert_camera_mode.py` dead-input path must not zero held buttons on pause/fade frames."""

import os
import sys

import pytest

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

ccm = pytest.importorskip("convert_camera_mode")
GamePad = ccm.GamePad


def _st(play_mode: int = 0) -> dict:
    return {"play_mode": play_mode, "act": 0x0400_0440, "level": 16}


A, B, Z, START, R = ccm.BTN_A, ccm.BTN_B, ccm.BTN_Z, ccm.BTN_START, ccm.BTN_R
C_ALL = ccm.BTN_C_UP | ccm.BTN_C_DOWN | ccm.BTN_C_LEFT | ccm.BTN_C_RIGHT


def _btn(p) -> int:
    return int(p.button)


@pytest.mark.parametrize("policy", ["auto", "strip", "preserve"])
def test_v112_pause_frames_preserve_held_z_through_pause_buffered_blj(policy):
    # AZS pause-buffered BLJ: Z (+A) held through frozen pause frames (sCurrPlayMode == 2).
    rp = GamePad(Z | A, 37, -90)
    p = ccm._dead_input_pad(rp, _st(2), _st(2), policy)
    assert _btn(p) == Z | A, f"held Z/A must survive the pause ({policy})"
    assert (int(p.stick_x), int(p.stick_y)) == (0, 0)


def test_v112_pause_close_and_fade_frames_keep_start_and_strip_camera_buttons():
    # Closing START press on the last frozen frame (pre paused -> post live).
    p = ccm._dead_input_pad(GamePad(START | Z | C_ALL | R, 0, 0), _st(2), _st(0), "auto")
    assert _btn(p) == START | Z, "START/Z kept, C + R (camera) stripped"
    # Area/level-change fade (sCurrPlayMode 3/4) keeps A/B too.
    for pm in (3, 4):
        assert _btn(ccm._dead_input_pad(GamePad(A | B, 0, 0), _st(0), _st(pm), "auto")) == A | B
    # r_policy=preserve also keeps R on frozen frames.
    assert _btn(ccm._dead_input_pad(GamePad(Z | R | ccm.BTN_C_UP, 0, 0), _st(2), _st(2), "preserve")) == Z | R


def test_v112_ordinary_dead_input_frames_keep_the_neutral_pad():
    # RR 117235 post-unpause idle lockout: ref ignores A+B on a LIVE frame -> neutral pad (unchanged).
    rp = GamePad(A | B, 50, 50)
    assert _btn(ccm._dead_input_pad(rp, _st(0), _st(0), "auto")) == 0
    assert _btn(ccm._dead_input_pad(GamePad(A | R, 0, 0), _st(0), _st(0), "preserve")) == R


def test_v112_is_pause_or_fade_detection():
    assert ccm._is_pause_or_fade(_st(2), _st(2), GamePad(0, 0, 0))
    assert ccm._is_pause_or_fade(_st(0), _st(4), GamePad(0, 0, 0))
    assert ccm._is_pause_or_fade(_st(0), _st(0), GamePad(START, 0, 0))
    assert not ccm._is_pause_or_fade(_st(0), _st(0), GamePad(Z | A, 0, 0))
    # Old traces without play_mode default to live.
    assert not ccm._is_pause_or_fade({}, {}, GamePad(Z, 0, 0))
