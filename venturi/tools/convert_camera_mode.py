#!/usr/bin/env python3
"""Bidirectional SM64 Camera-Mode Input Converter (Lakitu cf=0x0 <-> Mario/Fixed cf=0x4).

Pure deterministic analytical converter (NO search / NO beam search):
  1. Replays the source `.m64` from Frame 0 on WASM (US or JP) and records each frame's
     exact pre-frame `gCamera->yaw`, `gCameraMovementFlags`, `sSelectionFlags`, Mario state,
     and world-space stick intent `(target_world_yaw, raw_intended_mag)` using SM64's exact
     in-ROM `gArctanTable` (`adjust_analog_stick` + `atan2s(-ay, ax)`).
  2. Transitions the target replay to the requested camera mode with ZERO RAM edits via one of:
       - `--inject-pause-toggle --at F`: inserts SM64's canonical 4-frame pause-menu R-cam
         toggle (`START`, stick down, stick down, `START + stick left/right`) at frame `F`
         to switch `cf=0x0 -> 0x4` (`mario`) or `cf=0x4 -> 0x0` (`lakitu`).
       - `--remove-pause-toggle --at F`: strips the pause-menu R-cam toggle opened by START at
         `F`. Frame `F` is a LIVE tick, so it is kept with START cleared; only the frozen frames
         (pre-step `sCurrPlayMode != 0`, e.g. WDW 109071..109075 = -5f, RR 117231..117234 = -4f)
         are dropped, keeping the pre-pause camera mode.
       - `--prefix PREFIX.m64 [--ref-from F]`: starts from a Frame-0 prefix `.m64` that is
         already in the target camera mode and remaps `--in[ref_from:ref_to]` onto it.
  3. Remaps every controllable camera-relative frame's `(stick_x, stick_y)` analytically
     against the live `gCamera->yaw` (`ExactStickInverter`), preserving raw sticks verbatim
     on camera-independent actions (`ACT_FLYING`, `ACT_IN_CANNON`, `ACT_HOLDING_BOWSER`,
     `ACT_FIRST_PERSON`, pole climbing, cutscenes/menus) and translating `C_UP`/`R_TRIG`
     camera buttons cleanly.
  4. Optionally performs 1-frame analytical discrete-grid rounding (`--grid-round`, default on,
     width-1 / depth-1 over the 3x3 integer `(sx, sy)` neighborhood) to minimize integer
     stick quantization drift across `Δcam_yaw` rotations.
  5. Writes a canonical `0x400`-header `.m64` (and optional `+1f` Mupen64Plus neutral-boot
     copy via `--mupen64plus-out`) and runs a full Frame-0 verification pass.

Examples:
  # Switch a cf=0x0 (Lakitu) run BACK to cf=0x4 (Mario/Fixed) at f=117230 (+4f pause toggle):
  python3 tools/convert_camera_mode.py \\
      --in us-120star-wr-2026-12-09-128804.m64 --rom us \\
      --inject-pause-toggle --at 117230 --target-mode mario \\
      --to 117732 --out /tmp/rr_s1_cf4.m64

  # Remove a 4f pause toggle at f=117230 in 7310M (cf=0x4 -> cf=0x0, -4f):
  python3 tools/convert_camera_mode.py \\
      --in tasvideos-7310M-120star.m64 --rom us \\
      --remove-pause-toggle --at 117230 \\
      --to 117736 --out /tmp/rr_s1_cf0.m64

  # Port a segment from a cf=0x4 movie onto an existing cf=0x0 prefix:
  python3 tools/convert_camera_mode.py \\
      --in master_us_120star_wr_128787.m64 --rom us \\
      --prefix prefix_cf0.m64 --ref-from 124582 --to 125671 \\
      --out /tmp/wmotr_cf0.m64
"""

from __future__ import annotations

import argparse
import bisect
import ctypes
import math
import os
import struct
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
JP_PORT_DIR = os.path.join(THIS_DIR, "jp_port")
BASE_DIR = os.path.dirname(THIS_DIR)

if JP_PORT_DIR not in sys.path:
    sys.path.insert(0, JP_PORT_DIR)

# Re-exec into the project venv if sm64_binds is not importable from system python.
try:
    from sm64_binds import GamePad, SM64GameGenerator  # type: ignore
except ImportError:
    venv_py = "/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python"
    if os.path.exists(venv_py) and os.path.abspath(sys.executable) != os.path.abspath(venv_py):
        os.execv(venv_py, [venv_py, os.path.abspath(__file__), *sys.argv[1:]])
    raise

import jp_core as jc  # noqa: E402

ROM_LAYOUT: Dict[str, Dict[str, Any]] = {
    "us": {
        "gMarioStates": 0xB0A010,
        "gCamera": 0xB098D4,
        "gCameraMovementFlags": 0xB098CE,
        "gArctanTable": 0x7B9890,
        "rom_path": jc.US_ROM,
        "addr": jc.US,
    },
    "jp": {
        "gMarioStates": 0xA9ED50,
        "gCamera": 0xA9E614,
        "gCameraMovementFlags": 0xA9E60E,
        "gArctanTable": 0x7B76D0,
        "rom_path": jc.JP_ROM,
        "addr": jc.JP,
    },
}

# N64 button bitmasks
BTN_A = 0x8000
BTN_B = 0x4000
BTN_Z = 0x2000
BTN_START = 0x1000
BTN_R = 0x0010
BTN_C_UP = 0x0008
BTN_C_DOWN = 0x0004
BTN_C_LEFT = 0x0002
BTN_C_RIGHT = 0x0001
CAM_BTN_MASK = BTN_R | BTN_C_UP | BTN_C_DOWN | BTN_C_LEFT | BTN_C_RIGHT

ACT_FIRST_PERSON = 0x0C000220
# Actions where SM64 reads raw (stick_x, stick_y) directly instead of rotating by gCamera->yaw.
RAW_STICK_ACTS = {
    0x10880899,  # ACT_FLYING
    0x00001371,  # ACT_IN_CANNON
    0x00000391,  # ACT_HOLDING_BOWSER
    0x00000392,  # ACT_RELEASING_BOWSER
    0x00000393,
    ACT_FIRST_PERSON,
    0x08100340,  # ACT_HOLDING_POLE
    0x00100341,  # ACT_GRAB_POLE_SLOW
    0x00100342,  # ACT_GRAB_POLE_FAST
    0x00100343,  # ACT_CLIMBING_POLE
    0x00100344,  # ACT_TOP_OF_POLE_TRANSITION
    0x00100345,  # ACT_TOP_OF_POLE
}


def _s16(v: int) -> int:
    v &= 0xFFFF
    return v - 0x10000 if v >= 0x8000 else v


def _angle_diff(a: int, b: int) -> int:
    return _s16(a - b)


def _mem_base(game: Any) -> int:
    return int(ctypes.cast(game.memory.data_ptr(game.store), ctypes.c_void_p).value)


def _save_snap(game: Any) -> Tuple[bytes, bytes, int]:
    ro = game.read_only
    total = game.memory.data_len(game.store)
    base = _mem_base(game)
    sl = ro.start if ro.stop > ro.start else 0
    hs = ro.stop if ro.stop > ro.start else 0
    hl = total - hs
    return (ctypes.string_at(base, sl) if sl > 0 else b"", ctypes.string_at(base + hs, hl), hs)


def _load_snap(game: Any, snap: Tuple[bytes, bytes, int]) -> None:
    st_b, hp_b, hs = snap
    base = _mem_base(game)
    if st_b:
        ctypes.memmove(base, st_b, len(st_b))
    if hp_b:
        ctypes.memmove(base + hs, hp_b, len(hp_b))


def _raw_stick_adjusted(sx: int, sy: int) -> Tuple[int, int]:
    """Exact SM64 `adjust_analog_stick` deadzone adjustment."""
    ax = sx + 6 if sx <= -8 else (sx - 6 if sx >= 8 else 0)
    ay = sy + 6 if sy <= -8 else (sy - 6 if sy >= 8 else 0)
    return ax, ay


def _raw_stick_imag(p: GamePad) -> float:
    """Exact unscaled SM64 stick intendedMag (0..32) before action-specific scaling."""
    ax, ay = _raw_stick_adjusted(int(p.stick_x), int(p.stick_y))
    if ax == 0 and ay == 0:
        return 0.0
    mag = min(64.0, math.hypot(ax, ay))
    return ((mag / 64.0) ** 2) * 32.0


class ExactStickInverter:
    """Bit-exact inverse of SM64's `adjust_analog_stick` + `atan2s(-ay, ax)`."""

    def __init__(self, g: Any, rom: str = "us") -> None:
        atan_addr = ROM_LAYOUT[rom]["gArctanTable"]
        raw_atan = bytes(g.read_memory(atan_addr, 1025 * 2))
        self.atan_tbl = struct.unpack("<1025H", raw_atan)
        full_by_yaw: Dict[int, Tuple[int, int, float]] = {}
        partial_by_mag: Dict[int, List[Tuple[int, float, int, int]]] = {}

        for sx in range(-128, 128):
            ax = sx + 6 if sx <= -8 else (sx - 6 if sx >= 8 else 0)
            for sy in range(-128, 128):
                ay = sy + 6 if sy <= -8 else (sy - 6 if sy >= 8 else 0)
                if ax == 0 and ay == 0:
                    continue
                mag = math.hypot(ax, ay)
                yaw = self.atan2s(-ay, ax)
                if mag >= 64.0:
                    prev = full_by_yaw.get(yaw)
                    score = abs(mag - 104.0)
                    if prev is None or score < prev[2]:
                        full_by_yaw[yaw] = (sx, sy, score)
                else:
                    imag = ((mag / 64.0) ** 2) * 32.0
                    mb = int(round(imag * 4.0))
                    partial_by_mag.setdefault(mb, []).append((yaw, imag, sx, sy))

        self.full_yaws = sorted(full_by_yaw.keys())
        self.full_sticks = [(full_by_yaw[y][0], full_by_yaw[y][1]) for y in self.full_yaws]
        self.partial_by_mag = partial_by_mag
        # Full (rel_yaw, imag, sx, sy) table of every distinct-intent integer stick for
        # sub-quantum forwardVel / sideways-speed matching (`intent_candidates`).
        seen: Dict[Tuple[int, int], Tuple[int, float, int, int]] = {}
        for sx in range(-128, 128):
            ax = sx + 6 if sx <= -8 else (sx - 6 if sx >= 8 else 0)
            for sy in range(-128, 128):
                ay = sy + 6 if sy <= -8 else (sy - 6 if sy >= 8 else 0)
                if ax == 0 and ay == 0:
                    continue
                mag = min(64.0, math.hypot(ax, ay))
                imag = ((mag / 64.0) ** 2) * 32.0
                yaw = self.atan2s(-ay, ax)
                key = (yaw, int(round(imag * 65536.0)))
                if key not in seen:
                    seen[key] = (yaw, imag, sx, sy)
        self.all_intents = list(seen.values())
        by_yaw: Dict[int, List[Tuple[float, int, int]]] = {}
        for yaw, imag, sx, sy in self.all_intents:
            by_yaw.setdefault(yaw, []).append((imag, sx, sy))
        self.by_yaw = by_yaw
        self.yaw_keys = sorted(by_yaw.keys())

    def yaw_candidates(self, target_wyaw: int, target_imag: float, cur_cam_yaw: int, k: int = 12, nbr: int = 2) -> List[Tuple[int, int]]:
        """Sticks whose world intendedYaw (under `cur_cam_yaw`) equals `target_wyaw` exactly (or the
        `nbr` nearest atan2 quanta on each side), best-`k` by |imag - target_imag| per yaw. Exact
        intendedYaw is what PU/high-speed walking needs (faceYaw error of 3u breaks a PU walk)."""
        rel = _s16(target_wyaw - cur_cam_yaw)
        arr = self.yaw_keys
        n = len(arr)
        i = bisect.bisect_left(arr, rel)
        idxs = sorted({(i + d) % n for d in range(-nbr, nbr + 1)}, key=lambda j: abs(_angle_diff(arr[j], rel)))
        out: List[Tuple[int, int]] = []
        for j in idxs:
            lst = sorted(self.by_yaw[arr[j]], key=lambda t: abs(t[0] - target_imag))
            out.extend((sx, sy) for _, sx, sy in lst[:k])
        return out

    def intent_candidates(self, ref_rel_wyaw: int, ref_imag: float, fyaw: int, cur_cam_yaw: int, k: int = 24) -> List[Tuple[int, int]]:
        """Top-`k` sticks (under `cur_cam_yaw`) whose (imag*cos(dYaw), imag*sin(dYaw)) w.r.t. Mario's
        faceYaw best reproduce the reference intent's forward/sideways components (SM64 coss/sins
        4096-entry quantization). Used for exact BLJ / air / slide forwardVel matching."""
        def cs(d: int) -> Tuple[float, float]:
            a = ((d & 0xFFFF) >> 4) * (2.0 * math.pi / 4096.0)
            return math.cos(a), math.sin(a)
        rc, rs = cs(ref_rel_wyaw - fyaw)
        tf = ref_imag * rc
        ts = ref_imag * rs
        scored = []
        for yaw, imag, sx, sy in self.all_intents:
            c, sn = cs(yaw + cur_cam_yaw - fyaw)
            scored.append((abs(imag * c - tf) * 8.0 + abs(imag * sn - ts), sx, sy))
        scored.sort()
        return [(sx, sy) for _, sx, sy in scored[:k]]

    def _atan2_lookup(self, y: float, x: float) -> int:
        if x == 0.0:
            return self.atan_tbl[0]
        idx = int(y / x * 1024.0 + 0.5)
        return self.atan_tbl[0 if idx < 0 else (1024 if idx > 1024 else idx)]

    def atan2s(self, y: float, x: float) -> int:
        if x >= 0.0:
            if y >= 0.0:
                r = self._atan2_lookup(x, y) if y >= x else (0x4000 - self._atan2_lookup(y, x))
            else:
                ny = -y
                r = (0x4000 + self._atan2_lookup(ny, x)) if ny < x else (0x8000 - self._atan2_lookup(x, ny))
        else:
            nx = -x
            if y < 0.0:
                ny = -y
                r = (0x8000 + self._atan2_lookup(nx, ny)) if ny >= nx else (0xC000 - self._atan2_lookup(ny, nx))
            else:
                r = (0xC000 + self._atan2_lookup(y, nx)) if y < nx else (0x10000 - self._atan2_lookup(nx, y))
        return _s16(r)

    def _best_full(self, rel: int) -> Tuple[int, int]:
        arr = self.full_yaws
        n = len(arr)
        i = bisect.bisect_left(arr, rel)
        cands = [i % n, (i - 1) % n, (i + 1) % n]
        best_idx = min(cands, key=lambda idx: abs(_angle_diff(arr[idx], rel)))
        return self.full_sticks[best_idx]

    def invert(self, target_wyaw: int, target_imag: float, cur_cam_yaw: int) -> Tuple[int, int]:
        if target_imag <= 1e-6:
            return 0, 0
        rel = _s16(target_wyaw - cur_cam_yaw)
        if target_imag >= 31.999:
            return self._best_full(rel)
        mb = int(round(target_imag * 4.0))
        best: Optional[Tuple[int, int]] = None
        best_cost = 1e18
        for dm in (0, -1, 1, -2, 2, -3, 3):
            bucket = self.partial_by_mag.get(mb + dm)
            if not bucket:
                continue
            for yaw, imag, sx, sy in bucket:
                cost = abs(imag - target_imag) * 400.0 + abs(_angle_diff(yaw, rel))
                if cost < best_cost:
                    best_cost = cost
                    best = (sx, sy)
        return best if best is not None else self._best_full(rel)


def read_state(g: Any, st: jc.FastState, rom: str) -> Dict[str, Any]:
    lay = ROM_LAYOUT[rom]
    raw = bytes(g.read_memory(lay["gMarioStates"], 0x5C))
    act = struct.unpack_from("<I", raw, 0x0C)[0]
    imag, iyaw = struct.unpack_from("<fh", raw, 0x20)
    fpitch, fyaw = struct.unpack_from("<hh", raw, 0x2C)
    pos = struct.unpack_from("<3f", raw, 0x3C)
    vel = struct.unpack_from("<3f", raw, 0x48)
    fvel = struct.unpack_from("<f", raw, 0x54)[0]
    cam_ptr = struct.unpack("<I", bytes(g.read_memory(lay["gCamera"], 4)))[0]
    cyaw = struct.unpack("<h", bytes(g.read_memory(cam_ptr + 2, 2)))[0] if cam_ptr else 0
    cmf = struct.unpack("<H", bytes(g.read_memory(lay["gCameraMovementFlags"], 2)))[0]
    return {
        "act": act,
        "imag": imag,
        "iyaw": iyaw,
        "fpitch": fpitch,
        "fyaw": fyaw,
        "pos": pos,
        "vel": vel,
        "fvel": fvel,
        "cyaw": cyaw,
        "cmf": cmf,
        "level": int(st.level),
        "area": int(st.area),
        "coins": int(st.coins),
        "stars": int(st.stars),
        "rng": int(st.rng),
        "gt": int(st.gt),
        "cf": int(st.camera_selection_flags),
        # v112: sCurrPlayMode (0 = normal, 2 = paused, 3/4 = area/level change fade).
        "play_mode": int(getattr(st, "play_mode", 0)),
    }


def _state_exact_match(cur: Dict[str, Any], ref: Dict[str, Any]) -> bool:
    return (
        cur["pos"] == ref["pos"]
        and cur["vel"] == ref["vel"]
        and cur["fvel"] == ref["fvel"]
        and cur["fyaw"] == ref["fyaw"]
        and cur["act"] == ref["act"]
        and cur["cyaw"] == ref["cyaw"]
        and (cur["cmf"] & 0x2002) == (ref["cmf"] & 0x2002)
        and cur["level"] == ref["level"]
        and cur["area"] == ref["area"]
        and cur["coins"] == ref["coins"]
        and cur["stars"] == ref["stars"]
    )


def _mario_exact(cur: Dict[str, Any], ref: Dict[str, Any]) -> bool:
    return (
        cur["pos"] == ref["pos"]
        and cur["vel"] == ref["vel"]
        and cur["fvel"] == ref["fvel"]
        and cur["fyaw"] == ref["fyaw"]
        and cur["act"] == ref["act"]
        and cur["level"] == ref["level"]
        and cur["coins"] == ref["coins"]
        and cur["stars"] == ref["stars"]
    )


def _precise_residual(cur: Dict[str, Any], ref: Dict[str, Any], hot: bool) -> float:
    """Sub-quantum residual: forwardVel dominates on hot (BLJ/air/slide/high-speed) frames because a
    0.005 fv error compounds over BLJ/PU chains."""
    base = _step_residual(cur, ref)
    dfv = abs(cur["fvel"] - ref["fvel"])
    dv = math.dist(cur["vel"], ref["vel"])
    dp = math.dist(cur["pos"], ref["pos"])
    dyaw = abs(_angle_diff(cur["fyaw"], ref["fyaw"]))
    return base + (2000.0 * dfv + 200.0 * dv + 20.0 * dp + 50.0 * dyaw if hot else 50.0 * dfv + 5.0 * dv + 2.0 * dyaw)


HOT_ACTS = {0x00000479}  # extra explicit BLJ/PU actions (hex act ids from reference notes)


def _is_hot(ref_pre: Dict[str, Any], ref_post: Dict[str, Any]) -> bool:
    if ref_pre["act"] in HOT_ACTS or ref_post["act"] in HOT_ACTS:
        return True
    if abs(ref_pre["fvel"]) > 40.0 or abs(ref_post["fvel"]) > 40.0:
        return True
    a = ref_post["act"]
    # ACT_FLAG_AIR (0x800) / ACT_FLAG_BUTT_OR_STOMACH_SLIDE (0x40000) / ACT_FLAG_DIVING (0x80000)
    return bool(a & (0x00000800 | 0x00040000 | 0x00080000))


def _step_residual(cur: Dict[str, Any], ref: Dict[str, Any]) -> float:
    dp_xz = math.hypot(cur["pos"][0] - ref["pos"][0], cur["pos"][2] - ref["pos"][2])
    dp_y = abs(cur["pos"][1] - ref["pos"][1])
    dv_xz = math.hypot(cur["vel"][0] - ref["vel"][0], cur["vel"][2] - ref["vel"][2])
    dv_y = abs(cur["vel"][1] - ref["vel"][1])
    dfv = abs(cur["fvel"] - ref["fvel"])
    dy = abs(_angle_diff(cur["fyaw"], ref["fyaw"])) / 80.0
    pen = 0.0
    if cur["act"] != ref["act"]:
        pen += 350.0
    if cur["coins"] < ref["coins"]:
        pen += 50.0 * (ref["coins"] - cur["coins"])
    if cur["stars"] < ref["stars"]:
        pen += 10000.0 * (ref["stars"] - cur["stars"])
    if cur["level"] != ref["level"]:
        pen += 25000.0
    if (cur["cmf"] & 0x2000) != (ref["cmf"] & 0x2000):
        pen += 500.0
    return dp_xz + 3.0 * dp_y + 4.0 * dv_xz + 4.0 * dv_y + 10.0 * dfv + dy + pen


def _is_cutscene_or_menu(pre: Dict[str, Any], post: Dict[str, Any]) -> bool:
    if pre["level"] == 1:
        return True
    if 0x1300 <= (post["act"] & 0xFFFF) <= 0x1999:
        return True
    if 0x1300 <= (pre["act"] & 0xFFFF) <= 0x1999:
        return True
    return False


RAW_SWIM = True  # --no-raw-swim restores the old (camera-relative) swimming remap


def _is_swimming(act: int) -> bool:
    """ACT_GROUP_SUBMERGED (0x0C0) + ACT_FLAG_SWIMMING (0x2000): `update_swimming_yaw/pitch`
    steer from RAW `controller->stickX/stickY` (camera-independent). Metal-water walking
    (no ACT_FLAG_SWIMMING) still uses intendedYaw and is NOT matched here. v87: fixes the
    DDD V029 swim-section divergence after any camera tap (stick_y pitch was being re-rotated)."""
    return (act & 0x1C0) == 0x0C0 and bool(act & 0x2000)


def _is_raw_stick(pre: Dict[str, Any], post: Dict[str, Any]) -> bool:
    if RAW_SWIM and (_is_swimming(pre["act"]) or _is_swimming(post["act"])):
        return True
    return pre["act"] in RAW_STICK_ACTS


def _is_pause_or_fade(pre: Dict[str, Any], post: Dict[str, Any], rp: GamePad) -> bool:
    """v112: frames where Mario is frozen by the game loop rather than by ignoring input:
    pause menu / area-level fades (`sCurrPlayMode != 0` before or after the step) and
    the live START frame that opens a pause (e.g. an `AZS` pause-buffered BLJ)."""
    return (
        int(pre.get("play_mode", 0)) != 0
        or int(post.get("play_mode", 0)) != 0
        or bool(int(rp.button) & BTN_START)
    )


def _dead_input_pad(rp: GamePad, ref_pre: Dict[str, Any], ref_post: Dict[str, Any], r_policy: str) -> GamePad:
    """Neutral-stick candidate pad for a reference frame whose Mario state does not change.

    v112 fix: on pause/fade frames the reference's raw NON-camera buttons (A/B/Z/START/L/
    D-pad) are preserved instead of zeroed, so e.g. `Z` held through a pause-buffered BLJ
    (and START itself) survive; only camera buttons (C, plus R unless `r_policy ==
    "preserve"`) are stripped. Ordinary dead-input frames (e.g. the RR 117235 post-unpause
    lockout where the reference ignores A+B) keep the old neutral pad.
    """
    btn = int(rp.button)
    if _is_pause_or_fade(ref_pre, ref_post, rp):
        keep = btn & ~CAM_BTN_MASK
        if r_policy == "preserve":
            keep |= btn & BTN_R
        return GamePad(keep, 0, 0)
    return GamePad(btn & (BTN_R | BTN_START) if r_policy == "preserve" else 0, 0, 0)


def _translate_buttons(
    rp: GamePad,
    ref_pre: Dict[str, Any],
    ref_post: Dict[str, Any],
    cur_pre: Dict[str, Any],
    cam_buttons: str,
    r_policy: str,
) -> int:
    if _is_cutscene_or_menu(ref_pre, ref_post):
        return int(rp.button)
    btn = int(rp.button)
    if cam_buttons == "preserve":
        if r_policy == "strip" and (cur_pre["cf"] != ref_pre["cf"]):
            btn &= ~BTN_R
        return btn

    if cam_buttons == "strip":
        btn &= ~CAM_BTN_MASK
    else:
        # smart: clear C-left/right/down and handle C_UP & R_TRIG carefully
        btn &= ~(BTN_C_LEFT | BTN_C_RIGHT | BTN_C_DOWN | BTN_C_UP)
        cur_zoomed = (cur_pre["cmf"] & 2) != 0
        if rp.button & BTN_C_UP:
            # Only press C_UP if ref actually entered C_UP mode (post cmf & 0x2000)
            # or target is currently zoomed out (so C_UP unzooms rather than entering ACT_FIRST_PERSON).
            if (ref_post["cmf"] & 0x2000) or cur_zoomed:
                btn |= BTN_C_UP
        elif cur_zoomed and (cur_pre["act"] & 0x00000800):
            # Clear zoom-out while airborne so ground C_UP cancels behave identically.
            btn |= BTN_C_UP

    # R_TRIG handling across cf=0x0 vs cf=0x4
    if r_policy == "strip":
        btn &= ~BTN_R
    elif r_policy == "auto":
        # Strip R_TRIG when pause-menu camera selection differs (otherwise R switches to the wrong mode).
        if (cur_pre["cf"] & 4) != (ref_pre["cf"] & 4):
            btn &= ~BTN_R
    return btn


def remap_frame_pad(
    inv: ExactStickInverter,
    rp: GamePad,
    ref_pre: Dict[str, Any],
    ref_post: Dict[str, Any],
    cur_pre: Dict[str, Any],
    cam_buttons: str,
    r_policy: str,
) -> GamePad:
    btn = _translate_buttons(rp, ref_pre, ref_post, cur_pre, cam_buttons, r_policy)
    if _is_cutscene_or_menu(ref_pre, ref_post) or _is_raw_stick(ref_pre, ref_post):
        return GamePad(btn, int(rp.stick_x), int(rp.stick_y))

    raw_im = _raw_stick_imag(rp)
    if raw_im <= 1e-6:
        return GamePad(btn, 0, 0)

    ax, ay = _raw_stick_adjusted(int(rp.stick_x), int(rp.stick_y))
    target_wyaw = _s16(inv.atan2s(-ay, ax) + ref_pre["cyaw"])
    sx, sy = inv.invert(target_wyaw, raw_im, cur_pre["cyaw"])
    return GamePad(btn, sx, sy)


def build_pause_toggle_pads(target_mode: str) -> List[GamePad]:
    """Return SM64's canonical 4-frame pause-menu R-camera mode switch sequence.

    Pause menu order (course pause):
      Row 0: CONTINUE
      Row 1: EXIT COURSE
      Row 2: SET CAMERA ANGLE WITH R  (LEFT = Fixed/Mario cf|=4, RIGHT = Lakitu cf&=~4)
    """
    if target_mode == "mario":
        sx = -127  # LEFT -> Mario / Fixed cam (sSelectionFlags |= 0x4)
    elif target_mode == "lakitu":
        sx = 127   # RIGHT -> Lakitu cam (sSelectionFlags &= ~0x4)
    else:
        raise ValueError(f"Unsupported target_mode: {target_mode}")
    return [
        GamePad(BTN_START, 0, 0),
        GamePad(0, 0, -128),
        GamePad(0, 0, -128),
        GamePad(BTN_START, sx, -128),
    ]


def detect_pause_toggle(pads: List[GamePad], at: int) -> Optional[int]:
    """Heuristic (button-only) length of a pause toggle whose START press is at `at`.

    Returns the number of FROZEN frames after the live opening START frame `at`
    (i.e. frames at+1 .. at+L are dropped, frame `at` is kept with START cleared).
    Prefer `detect_pause_frozen` (emulator `sCurrPlayMode`), which is exact.
    """
    if at + 3 >= len(pads):
        return None
    if not (pads[at].button & BTN_START):
        return None
    for length in range(2, 12):
        if at + length < len(pads) and (pads[at + length].button & BTN_START):
            # closing START press is frozen; the frame after it is normally still frozen (menu close)
            return length + 1
    return None


def detect_pause_frozen(g: Any, st: jc.FastState, pads: List[GamePad], at: int, max_len: int = 40) -> Optional[int]:
    """Exact frozen-frame count of the pause opened by START at `at` (emulator must be at pre-`at`).

    Frame `at` itself is a LIVE gameplay tick (sCurrPlayMode==0 before stepping, START only
    requests the pause), so it is kept with START cleared. Every following frame whose
    pre-step `sCurrPlayMode != 0` is frozen menu time and is dropped. Restores the emulator.
    """
    if not (pads[at].button & BTN_START) or int(st.play_mode) != 0:
        return None
    snap = _save_snap(g)
    try:
        g.step_game(pads[at])
        n = 0
        f = at + 1
        while f < len(pads) and n < max_len and int(st.play_mode) != 0:
            g.step_game(pads[f])
            n += 1
            f += 1
        return n if n > 0 else None
    finally:
        _load_snap(g, snap)


def record_reference(
    gen: SM64GameGenerator,
    pads: List[GamePad],
    f_start: int,
    f_end: int,
    rom: str,
) -> Tuple[List[Dict[str, Any]], ExactStickInverter]:
    g = gen.create_game()
    st = jc.FastState(g, ROM_LAYOUT[rom]["addr"])
    for f in range(f_start):
        g.step_game(pads[f])
    inv = ExactStickInverter(g, rom=rom)
    trace: List[Dict[str, Any]] = []
    for f in range(f_start, f_end):
        pre = read_state(g, st, rom)
        p = pads[f]
        g.step_game(p)
        post = read_state(g, st, rom)
        trace.append({"f": f, "pad": p, "pre": pre, "post": post})
    return trace, inv


def convert_stream(
    g: Any,
    st: jc.FastState,
    inv: ExactStickInverter,
    ref_trace: List[Dict[str, Any]],
    *,
    rom: str,
    cam_buttons: str = "smart",
    r_policy: str = "auto",
    grid_round: bool = True,
    div_tol: float = 25.0,
    verbose: bool = True,
    precise_radius: int = 3,
    precise_k: int = 24,
) -> Tuple[List[GamePad], Dict[str, Any]]:
    """Deterministically convert `ref_trace` to the live emulator camera state."""
    out_pads: List[GamePad] = []
    freewheel_frames = 0
    remapped_frames = 0
    raw_preserved_frames = 0
    max_dp = 0.0
    max_dp_frame = -1
    first_div: Optional[Dict[str, Any]] = None
    act_mismatches = 0
    exact_inverse_frames = 0
    precise_frames = 0
    precise_exact_frames = 0
    dead_input_frames = 0
    n = len(ref_trace)

    for i, r in enumerate(ref_trace):
        ref_pre = r["pre"]
        ref_post = r["post"]
        rp = r["pad"]
        cur_pre = read_state(g, st, rom)

        # Fast-path verbatim freewheel when bit-identically aligned and no R/cf mismatch.
        no_r_conflict = ((cur_pre["cf"] & 4) == (ref_pre["cf"] & 4)) or ((rp.button & BTN_R) == 0)
        if no_r_conflict and _state_exact_match(cur_pre, ref_pre):
            snap = _save_snap(g)
            g.step_game(rp)
            cur_post = read_state(g, st, rom)
            if _state_exact_match(cur_post, ref_post):
                out_pads.append(rp)
                freewheel_frames += 1
                if verbose and i > 0 and i % 500 == 0:
                    print(
                        f"  [conv] i={i:5d}/{n} (rf={r['f']}): dp=  0.00u cf={cur_post['cf']:#x}/{ref_post['cf']:#x} "
                        f"cyaw={cur_post['cyaw']:6d}/{ref_post['cyaw']:6d} st={cur_post['stars']}/{ref_post['stars']} (freewheel)",
                        flush=True,
                    )
                continue
            _load_snap(g, snap)

        # Dead-input frames: if the reference Mario state does not change at all this frame (e.g. the
        # post-unpause idle lockout at RR 117235+ where ref ignores A+B), but our live stream would
        # react to the pad, feed a neutral pad when that reproduces the reference bit-exactly.
        if (
            not _is_cutscene_or_menu(ref_pre, ref_post)
            and (int(rp.button) or int(rp.stick_x) or int(rp.stick_y))
            and _mario_exact(ref_pre, ref_post)
            and _mario_exact(cur_pre, ref_pre)
        ):
            snap = _save_snap(g)
            p_n = _dead_input_pad(rp, ref_pre, ref_post, r_policy)
            g.step_game(p_n)
            post_n = read_state(g, st, rom)
            if _mario_exact(post_n, ref_post):
                out_pads.append(p_n)
                dead_input_frames += 1
                continue
            _load_snap(g, snap)

        p_exact = remap_frame_pad(inv, rp, ref_pre, ref_post, cur_pre, cam_buttons, r_policy)
        is_pole = cur_pre["act"] in (0x08100340, 0x00100341, 0x00100342, 0x00100343)
        is_cam_rel = not _is_cutscene_or_menu(ref_pre, ref_post) and not _is_raw_stick(ref_pre, ref_post)

        if grid_round and is_pole and not _is_cutscene_or_menu(ref_pre, ref_post):
            # 1-frame analytical pole-yaw inverse: keep ref stick_y (climb rate) and solve stick_x
            # so Mario's pole facing angle matches ref_post["fyaw"] even when gCamera->yaw differs!
            snap = _save_snap(g)
            ry = int(rp.stick_y)
            best_pad = p_exact
            best_res = float("inf")
            best_snap = None
            best_post = None
            cand_sxs = sorted({int(rp.stick_x), 0, -127, -96, -64, -32, -16, 16, 32, 64, 96, 127})
            for sx in cand_sxs:
                p_try = GamePad(p_exact.button, sx, ry)
                _load_snap(g, snap)
                g.step_game(p_try)
                post_try = read_state(g, st, rom)
                res = _step_residual(post_try, ref_post) + abs(_angle_diff(post_try["fyaw"], ref_post["fyaw"])) * 0.2
                if res < best_res:
                    best_res = res
                    best_pad = p_try
                    best_post = post_try
                    best_snap = _save_snap(g)
            # Fine ±8 refinement around best coarse stick_x
            cx = int(best_pad.stick_x)
            for sx in range(max(-128, cx - 8), min(127, cx + 8) + 1):
                if sx in cand_sxs:
                    continue
                p_try = GamePad(p_exact.button, sx, ry)
                _load_snap(g, snap)
                g.step_game(p_try)
                post_try = read_state(g, st, rom)
                res = _step_residual(post_try, ref_post) + abs(_angle_diff(post_try["fyaw"], ref_post["fyaw"])) * 0.2
                if res < best_res:
                    best_res = res
                    best_pad = p_try
                    best_post = post_try
                    best_snap = _save_snap(g)
            assert best_snap is not None and best_post is not None
            _load_snap(g, best_snap)
            chosen_pad = best_pad
            cur_post = best_post
            remapped_frames += 1
        elif grid_round and is_cam_rel and (p_exact.stick_x != 0 or p_exact.stick_y != 0):
            # Exact-first: keep the analytical inverse if it reproduces ref Mario state bit-exactly.
            snap = _save_snap(g)
            g.step_game(p_exact)
            post0 = read_state(g, st, rom)
            if _mario_exact(post0, ref_post):
                chosen_pad = p_exact
                cur_post = post0
                exact_inverse_frames += 1
            else:
                # Sub-quantum stick selection: +-R integer grid around the inverse PLUS the top-k
                # intent-isometric sticks (imag*cos/sin(dYaw) vs faceYaw), scored by exact
                # next-frame (act, fv, vel, pos, yaw) residual (closed-loop on accumulated drift).
                hot = _is_hot(ref_pre, ref_post)
                rad = precise_radius if hot else 1
                best_pad = p_exact
                best_post = post0
                best_res = _precise_residual(post0, ref_post, hot)
                best_snap = _save_snap(g)
                seen_xy = {(int(p_exact.stick_x), int(p_exact.stick_y))}
                cands: List[Tuple[int, int]] = []
                for dx in range(-rad, rad + 1):
                    for dy in range(-rad, rad + 1):
                        cands.append((max(-128, min(127, int(p_exact.stick_x) + dx)), max(-128, min(127, int(p_exact.stick_y) + dy))))
                if precise_k > 0:
                    rax, ray = _raw_stick_adjusted(int(rp.stick_x), int(rp.stick_y))
                    ref_w = _s16(inv.atan2s(-ray, rax) + ref_pre["cyaw"])
                    rim = _raw_stick_imag(rp)
                    cands.extend(inv.yaw_candidates(ref_w, rim, cur_pre["cyaw"], k=max(4, precise_k // 2)))
                    if hot:
                        cands.extend(inv.intent_candidates(ref_w, rim, cur_pre["fyaw"], cur_pre["cyaw"], k=precise_k))
                for sx, sy in cands:
                    if (sx, sy) in seen_xy:
                        continue
                    seen_xy.add((sx, sy))
                    p_try = GamePad(p_exact.button, sx, sy)
                    _load_snap(g, snap)
                    g.step_game(p_try)
                    post_try = read_state(g, st, rom)
                    if _mario_exact(post_try, ref_post):
                        best_res, best_pad, best_post, best_snap = -1.0, p_try, post_try, _save_snap(g)
                        break
                    res = _precise_residual(post_try, ref_post, hot)
                    if res < best_res:
                        best_res = res
                        best_pad = p_try
                        best_post = post_try
                        best_snap = _save_snap(g)
                _load_snap(g, best_snap)
                chosen_pad = best_pad
                cur_post = best_post
                if best_res < 0:
                    precise_exact_frames += 1
                precise_frames += 1
            remapped_frames += 1
        else:
            g.step_game(p_exact)
            chosen_pad = p_exact
            cur_post = read_state(g, st, rom)
            if is_cam_rel:
                remapped_frames += 1
            else:
                raw_preserved_frames += 1

        out_pads.append(chosen_pad)
        dp = math.dist(cur_post["pos"], ref_post["pos"])
        if dp > max_dp:
            max_dp = dp
            max_dp_frame = r["f"]
        if cur_post["act"] != ref_post["act"]:
            act_mismatches += 1
        if first_div is None and (dp > div_tol or cur_post["level"] != ref_post["level"]):
            first_div = {
                "i": i,
                "ref_frame": r["f"],
                "dp": round(dp, 3),
                "cur_act": hex(cur_post["act"]),
                "ref_act": hex(ref_post["act"]),
                "cur_pos": [round(v, 2) for v in cur_post["pos"]],
                "ref_pos": [round(v, 2) for v in ref_post["pos"]],
                "cur_cyaw": cur_post["cyaw"],
                "ref_cyaw": ref_post["cyaw"],
                "cur_cf": hex(cur_post["cf"]),
                "ref_cf": hex(ref_post["cf"]),
            }

        if verbose and i > 0 and i % 500 == 0:
            print(
                f"  [conv] i={i:5d}/{n} (rf={r['f']}): dp={dp:6.2f}u max_dp={max_dp:6.2f}u "
                f"cf={cur_post['cf']:#x}/{ref_post['cf']:#x} cyaw={cur_post['cyaw']:6d}/{ref_post['cyaw']:6d} "
                f"act={cur_post['act']:#010x}/{ref_post['act']:#010x} c={cur_post['coins']}/{ref_post['coins']} st={cur_post['stars']}/{ref_post['stars']}",
                flush=True,
            )

    end_cur = read_state(g, st, rom)
    end_ref = ref_trace[-1]["post"] if ref_trace else end_cur
    stats = {
        "frames_converted": len(out_pads),
        "freewheel_frames": freewheel_frames,
        "remapped_frames": remapped_frames,
        "raw_preserved_frames": raw_preserved_frames,
        "max_dp": round(max_dp, 3),
        "max_dp_frame": max_dp_frame,
        "end_dp": round(math.dist(end_cur["pos"], end_ref["pos"]), 3),
        "act_mismatches": act_mismatches,
        "exact_inverse_frames": exact_inverse_frames,
        "precise_frames": precise_frames,
        "precise_exact_frames": precise_exact_frames,
        "dead_input_frames": dead_input_frames,
        "first_div": first_div,
        "end_level": end_cur["level"],
        "end_area": end_cur["area"],
        "end_stars": end_cur["stars"],
        "ref_stars": end_ref["stars"],
        "end_coins": end_cur["coins"],
        "ref_coins": end_ref["coins"],
        "end_cf": hex(end_cur["cf"]),
        "ref_cf": hex(end_ref["cf"]),
        "end_rng": f"0x{end_cur['rng']:04x}",
        "ref_rng": f"0x{end_ref['rng']:04x}",
        "end_gt": end_cur["gt"],
        "ref_gt": end_ref["gt"],
    }
    return out_pads, stats


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Bidirectional SM64 Camera-Mode Input Converter (Lakitu cf=0x0 <-> Mario cf=0x4)",
    )
    ap.add_argument("--in", dest="in_m64", required=True, help="Source .m64 replay")
    ap.add_argument("--rom", choices=("us", "jp"), default="us", help="ROM version (default: us)")
    ap.add_argument("--out", required=True, help="Output canonical .m64 path")
    ap.add_argument("--mupen64plus-out", default=None, help="Optional +1f neutral-boot Mupen64Plus .m64 path")

    mode_g = ap.add_mutually_exclusive_group(required=True)
    mode_g.add_argument(
        "--inject-pause-toggle",
        action="store_true",
        help="Insert canonical 4f pause-menu R-cam toggle at --at (zero RAM edits)",
    )
    mode_g.add_argument(
        "--remove-pause-toggle",
        action="store_true",
        help="Remove pause-menu R-cam toggle whose START is at --at: keep live START frame (START cleared), drop frozen frames (sCurrPlayMode!=0), zero RAM edits",
    )
    mode_g.add_argument(
        "--prefix",
        default=None,
        help="Existing Frame-0 prefix .m64 already in the target camera mode",
    )

    ap.add_argument("--at", type=int, default=None, help="Frame index for --inject-pause-toggle or --remove-pause-toggle")
    ap.add_argument(
        "--target-mode",
        choices=("mario", "lakitu", "toggle"),
        default="toggle",
        help="Target camera mode for --inject-pause-toggle (default: toggle opposite of current)",
    )
    ap.add_argument("--pause-len", type=int, default=None, help="Override number of FROZEN frames dropped after the live START frame for --remove-pause-toggle")
    ap.add_argument("--held-edge-fix", action="store_true", help="--remove-pause-toggle: clear buttons still held from the last frozen frame (opt-in; RR 117235 needs A kept)")
    ap.add_argument("--ref-from", type=int, default=None, help="Source start frame when using --prefix (default: len(prefix))")
    ap.add_argument("--to", dest="ref_to", type=int, default=None, help="Source end frame exclusive (default: end of --in)")
    ap.add_argument("--append-tail", action="store_true", help="Append source pads[ref_to:] verbatim after converted range")
    ap.add_argument(
        "--cam-buttons",
        choices=("smart", "preserve", "strip"),
        default="smart",
        help="Camera button handling (default: smart)",
    )
    ap.add_argument(
        "--r-policy",
        choices=("auto", "preserve", "strip"),
        default="auto",
        help="R_TRIG policy across camera modes (default: auto = strip when cf bit 2 differs)",
    )
    ap.add_argument("--no-grid-round", action="store_true", help="Disable 1-frame 3x3 discrete stick rounding")
    ap.add_argument("--precise-radius", type=int, default=3, help="+-R stick grid on hot (BLJ/air/slide/|fv|>40) frames when the inverse is not bit-exact (default 3)")
    ap.add_argument("--precise-k", type=int, default=24, help="Extra intent-isometric (imag*cos/sin dYaw) stick candidates on hot frames (default 24, 0=off)")
    ap.add_argument("--tol", type=float, default=25.0, help="Position divergence report threshold in units (default: 25.0)")
    ap.add_argument("--quiet", action="store_true", help="Suppress periodic progress lines")
    ap.add_argument("--no-raw-swim", action="store_true", help="Treat swimming (ACT_GROUP_SUBMERGED+ACT_FLAG_SWIMMING) sticks as camera-relative (pre-v87 behaviour)")
    args = ap.parse_args()
    global RAW_SWIM
    RAW_SWIM = not args.no_raw_swim

    t0 = time.perf_counter()
    rom = args.rom
    lay = ROM_LAYOUT[rom]
    hdr, ref_pads = jc.load_m64(args.in_m64)
    ref_to = len(ref_pads) if args.ref_to is None else min(args.ref_to, len(ref_pads))

    gen = SM64GameGenerator.from_file(lay["rom_path"])
    g = gen.create_game()
    st = jc.FastState(g, lay["addr"])

    held_clear: Dict[int, int] = {}
    if args.prefix is not None:
        _, prefix_pads = jc.load_m64(args.prefix)
        ref_from = len(prefix_pads) if args.ref_from is None else args.ref_from
        for p in prefix_pads:
            g.step_game(p)
        prefix_out = list(prefix_pads)
        mode_desc = f"prefix={args.prefix} ({len(prefix_pads)}f) -> ref[{ref_from}:{ref_to}]"
    elif args.inject_pause_toggle:
        if args.at is None:
            ap.error("--inject-pause-toggle requires --at <frame>")
        f_at = args.at
        for p in ref_pads[:f_at]:
            g.step_game(p)
        cur_cf = int(st.camera_selection_flags)
        t_mode = args.target_mode
        if t_mode == "toggle":
            t_mode = "lakitu" if (cur_cf & 4) else "mario"
        toggle_pads = build_pause_toggle_pads(t_mode)
        for p in toggle_pads:
            g.step_game(p)
        new_cf = int(st.camera_selection_flags)
        if ((new_cf & 4) == (cur_cf & 4)) and args.target_mode == "toggle":
            print(
                f"WARNING: pause toggle at f={f_at} did not flip sSelectionFlags bit 2 (still {new_cf:#x}); "
                f"frame {f_at} may not be a pauseable frame (act={st.action:#010x}).",
                file=sys.stderr,
            )
        prefix_out = list(ref_pads[:f_at]) + toggle_pads
        ref_from = f_at
        mode_desc = f"inject 4f pause toggle -> {t_mode} at f={f_at} (cf {cur_cf:#x} -> {new_cf:#x}), convert ref[{ref_from}:{ref_to}]"
    else:
        # --remove-pause-toggle
        if args.at is None:
            ap.error("--remove-pause-toggle requires --at <frame>")
        f_at = args.at
        for p in ref_pads[:f_at]:
            g.step_game(p)
        if args.pause_len is not None:
            plen = args.pause_len
        else:
            plen = detect_pause_frozen(g, st, ref_pads, f_at)
            if plen is None:
                plen = detect_pause_toggle(ref_pads, f_at)
        if plen is None:
            ap.error(f"Could not auto-detect pause toggle starting at f={f_at}; pass --pause-len N explicitly.")
        cur_cf = int(st.camera_selection_flags)
        # Opening START frame is a LIVE gameplay tick: keep its stick/buttons with START cleared.
        open_p = ref_pads[f_at]
        keep_p = GamePad(int(open_p.button) & ~BTN_START, int(open_p.stick_x), int(open_p.stick_y))
        # Held-button carry: buttons down on the last frozen frame AND the first live frame are
        # HELD (no press edge) in the reference (RR 117234 A -> 117235 A+B = idle->walk->move-punch->
        # A_DOWN jump-kick). Carry them onto the kept live frame when that frame ignores them, so the
        # first live frame sees the same A_DOWN-without-A_PRESSED edge. Chosen by a short verbatim
        # lookahead against the reference Mario states (no RAM edits).
        if plen > 0 and not args.held_edge_fix and f_at + plen + 1 < len(ref_pads):
            carry = int(ref_pads[f_at + plen].button) & int(ref_pads[f_at + plen + 1].button) & ~BTN_START & 0xFFFF
            carry &= ~int(keep_p.button)
            if carry:
                cand_keep = GamePad(int(keep_p.button) | carry, int(keep_p.stick_x), int(keep_p.stick_y))
                base_snap = _save_snap(g)
                g_ref = gen.create_game()
                st_ref = jc.FastState(g_ref, lay["addr"])
                for p in ref_pads[: f_at + 1]:
                    g_ref.step_game(p)
                ref_keep_post = read_state(g_ref, st_ref, rom)
                for p in ref_pads[f_at + 1 : f_at + 1 + plen]:
                    g_ref.step_game(p)
                ref_seq = []
                for p in ref_pads[f_at + 1 + plen : f_at + 1 + plen + 8]:
                    g_ref.step_game(p)
                    ref_seq.append(read_state(g_ref, st_ref, rom))

                def _score(kp: GamePad) -> int:
                    _load_snap(g, base_snap)
                    g.step_game(kp)
                    if not _mario_exact(read_state(g, st, rom), ref_keep_post):
                        return -1
                    n_ok = 0
                    for p, rs in zip(ref_pads[f_at + 1 + plen : f_at + 1 + plen + 8], ref_seq):
                        g.step_game(p)
                        if not _mario_exact(read_state(g, st, rom), rs):
                            break
                        n_ok += 1
                    return n_ok

                s_base = _score(keep_p)
                s_carry = _score(cand_keep)
                _load_snap(g, base_snap)
                if s_carry > s_base:
                    print(f"  Held-button carry: keep f={f_at} buttons {int(keep_p.button):#06x} -> {int(cand_keep.button):#06x} "
                          f"(lookahead exact {s_base} -> {s_carry} frames)", flush=True)
                    keep_p = cand_keep
        g.step_game(keep_p)
        prefix_out = list(ref_pads[:f_at]) + [keep_p]
        ref_from = f_at + 1 + plen
        # Button-edge continuity: buttons held on the last frozen frame and still held on the first
        # live frame(s) are HELD (not newly pressed) in the reference. After dropping the frozen
        # frames they would become fresh press edges (e.g. RR 117234 A held -> 117235 A+B), so clear
        # them from the converted stream for as long as the reference keeps them continuously held.
        held_mask = (int(ref_pads[f_at + plen].button) & ~int(keep_p.button) & ~BTN_START & 0xFFFF) if (plen > 0 and args.held_edge_fix) else 0
        held_clear: Dict[int, int] = {}
        f_h = ref_from
        while held_mask and f_h < ref_to:
            held_mask &= int(ref_pads[f_h].button)
            if held_mask:
                held_clear[f_h] = held_mask
            f_h += 1
        mode_desc = (
            f"remove pause at f={f_at} (keep live f={f_at} START-cleared, drop {plen} frozen "
            f"f={f_at + 1}..{f_at + plen}, -{plen}f, keep cf={cur_cf:#x}), convert ref[{ref_from}:{ref_to}]"
        )

    if ref_from >= ref_to:
        ap.error(f"Empty conversion range: ref_from={ref_from} >= ref_to={ref_to}")

    print(f"=== SM64 Camera-Mode Converter ({rom.upper()}) ===", flush=True)
    print(f"  Source: {args.in_m64} ({len(ref_pads)}f)", flush=True)
    print(f"  Action: {mode_desc}", flush=True)

    ref_trace, inv = record_reference(gen, ref_pads, ref_from, ref_to, rom=rom)
    if held_clear:
        for r in ref_trace:
            m = held_clear.get(r["f"])
            if m:
                p0 = r["pad"]
                r["pad"] = GamePad(int(p0.button) & ~m, int(p0.stick_x), int(p0.stick_y))
        print(f"  Held-button edge fix: cleared {{f: mask}} = { {k: hex(v) for k, v in held_clear.items()} }", flush=True)
    print(
        f"  Recorded {len(ref_trace)} reference frames "
        f"(ref cf {ref_trace[0]['pre']['cf']:#x} -> {ref_trace[-1]['post']['cf']:#x}) in {time.perf_counter() - t0:.2f}s",
        flush=True,
    )

    conv_pads, stats = convert_stream(
        g,
        st,
        inv,
        ref_trace,
        rom=rom,
        cam_buttons=args.cam_buttons,
        r_policy=args.r_policy,
        grid_round=not args.no_grid_round,
        div_tol=args.tol,
        verbose=not args.quiet,
        precise_radius=args.precise_radius,
        precise_k=args.precise_k,
    )

    full_pads = prefix_out + conv_pads
    if args.append_tail and ref_to < len(ref_pads):
        full_pads.extend(ref_pads[ref_to:])

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    jc.save_m64(args.out, hdr, full_pads, rom=rom)
    if args.mupen64plus_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.mupen64plus_out)), exist_ok=True)
        jc.save_m64(args.mupen64plus_out, hdr, [GamePad(0, 0, 0)] + full_pads, rom=rom)

    # Independent Frame-0 verification of written .m64 (zero RAM edits).
    _, v_pads = jc.load_m64(args.out)
    gv = gen.create_game()
    stv = jc.FastState(gv, lay["addr"])
    for p in v_pads:
        gv.step_game(p)
    v_end = read_state(gv, stv, rom)

    dt = time.perf_counter() - t0
    print(f"\n=== RESULT ({dt:.2f}s) ===", flush=True)
    print(f"  Wrote:     {args.out} ({len(full_pads)}f, {len(full_pads) - len(ref_pads):+d}f vs source)", flush=True)
    if args.mupen64plus_out:
        print(f"  Mupen64+:  {args.mupen64plus_out} ({len(full_pads) + 1}f, +1f neutral boot)", flush=True)
    print(
        f"  Frames:    converted={stats['frames_converted']} freewheel={stats['freewheel_frames']} "
        f"remapped={stats['remapped_frames']} raw={stats['raw_preserved_frames']} "
        f"exact_inverse={stats['exact_inverse_frames']} precise={stats['precise_frames']} "
        f"precise_exact={stats['precise_exact_frames']} dead_input={stats['dead_input_frames']}",
        flush=True,
    )
    print(
        f"  Accuracy:  max_dp={stats['max_dp']:.3f}u (@rf={stats['max_dp_frame']}) end_dp={stats['end_dp']:.3f}u "
        f"act_mismatches={stats['act_mismatches']}",
        flush=True,
    )
    print(
        f"  End State: L{v_end['level']}A{v_end['area']} stars={v_end['stars']}/{stats['ref_stars']} "
        f"coins={v_end['coins']}/{stats['ref_coins']} cf={v_end['cf']:#x} (ref {stats['ref_cf']}) "
        f"rng={v_end['rng']:#06x} gt={v_end['gt']}",
        flush=True,
    )
    if stats["first_div"] is not None:
        fd = stats["first_div"]
        print(f"  First Div: {fd}", flush=True)
        atlas = "engine/atlases/star120_us.json" if rom == "us" else "engine/atlases/star120_jp.json"
        print(
            f"  HINT:      If a sub-pixel trick diverged at rf={fd['ref_frame']}, bridge it with Venturi:\n"
            f"             python3 tools/venturi_cli.py run {atlas} 5 --rom {rom} --threads 16 "
            f"--seed {args.out} --out runs/cam_bridge -- --guide-m64 {args.in_m64} "
            f"--guide-from {max(0, fd['ref_frame'] - 30)} --guide-to {min(len(ref_pads), fd['ref_frame'] + 200)}",
            flush=True,
        )


if __name__ == "__main__":
    main()
