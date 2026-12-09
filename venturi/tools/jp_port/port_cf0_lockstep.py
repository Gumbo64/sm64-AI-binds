#!/usr/bin/env python3
"""Exact SM64 Δcam_yaw Width-24 Lockstep Porter for cf=0x0 (Lakitu Cam) -> cf=0x4 parity.

Reads SM64's exact `gArctanTable` directly from US WASM memory for bit-exact
`adjust_analog_stick` + `atan2s(-ay, ax)` inversion, syncs `C_UP` (`0x0008`) and
`CAM_MOVE_ZOOMED_OUT` (`gCameraMovementFlags & 2`), and walks a tight width-B
exact-lockstep frontier over `(pos, vel, fvel, fyaw, act, coins, stars)` to
close `V93 TTC:100c+S6` and `V94 TTC:S4` under `cf=0x0` at `+0f` (`128,804f`, -4f US WR!).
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
TOOLS_DIR = os.path.dirname(THIS_DIR)
BASE_DIR = os.path.dirname(TOOLS_DIR)

if THIS_DIR not in sys.path:
    sys.path.insert(0, THIS_DIR)

import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

ROM_LAYOUT = {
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
G_MARIO_STATES_US = 0xB0A010
G_CAMERA_US = 0xB098D4
G_CAMERA_MOVEMENT_FLAGS_US = 0xB098CE
G_ARCTAN_TABLE_US = 0x7B9890
ACT_FIRST_PERSON = 0x0C000220
# Actions where SM64 reads RAW (stick_x, stick_y) directly, NOT camera->yaw!
# (ACT_FLYING, ACT_IN_CANNON, ACT_HOLDING_BOWSER, and all POLE climbing actions!)
RAW_STICK_ACTS = {
    0x10880899, 0x00001371, 0x00000391, 0x00000392, 0x00000393, ACT_FIRST_PERSON,
    0x08100340, 0x00100341, 0x00100342, 0x00100343, 0x00100344, 0x00100345,
}
CAM_BTN_MASK = 0x001F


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


class ExactStickInverter:
    """Bit-exact inverse of SM64's `adjust_analog_stick` + `atan2s(-ay, ax)`."""

    def __init__(self, g, rom: str = "us") -> None:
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

    def invert(self, target_iyaw: int, target_imag: float, cur_cam_yaw: int) -> Tuple[int, int]:
        if target_imag <= 1e-6:
            return 0, 0
        rel = _s16(target_iyaw - cur_cam_yaw)
        if target_imag >= 31.999:
            return self._best_full(rel)
        mb = int(round(target_imag * 4.0))
        best = None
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

    def small_lattice(self, target_iyaw: int, target_imag: float, cur_cam_yaw: int, limit: int = 12) -> List[Tuple[int, int]]:
        ref_mag = math.sqrt(max(0.0, target_imag) / 32.0) * 64.0
        r_hi = int(math.ceil(ref_mag + 3.0))
        rel_t = _s16(target_iyaw - cur_cam_yaw)
        cands = []
        for ax in range(-r_hi, r_hi + 1):
            for ay in range(-r_hi, r_hi + 1):
                if ax == 0 and ay == 0:
                    continue
                m = math.hypot(ax, ay)
                if abs(m - ref_mag) <= 3.0:
                    da = abs(_angle_diff(self.atan2s(-ay, ax), rel_t))
                    if da <= 8192:
                        sx = ax + 6 if ax > 0 else (ax - 6 if ax < 0 else 0)
                        sy = ay + 6 if ay > 0 else (ay - 6 if ay < 0 else 0)
                        cands.append((da + abs(m - ref_mag) * 400.0, sx, sy))
        cands.sort()
        return [(sx, sy) for _, sx, sy in cands[:limit]]


def read_ms_full(g, st: jc.FastState, rom: str = "us") -> Dict[str, Any]:
    lay = ROM_LAYOUT[rom]
    raw = bytes(g.read_memory(lay["gMarioStates"], 0x5C))
    act = struct.unpack_from("<I", raw, 0x0C)[0]
    act_state, act_timer = struct.unpack_from("<HH", raw, 0x18)
    imag, iyaw = struct.unpack_from("<fh", raw, 0x20)
    fpitch, fyaw = struct.unpack_from("<hh", raw, 0x2C)
    pos = struct.unpack_from("<3f", raw, 0x3C)
    vel = struct.unpack_from("<3f", raw, 0x48)
    fvel = struct.unpack_from("<f", raw, 0x54)[0]
    cam_ptr = struct.unpack("<I", bytes(g.read_memory(lay["gCamera"], 4)))[0]
    cyaw = struct.unpack("<h", bytes(g.read_memory(cam_ptr + 2, 2)))[0] if cam_ptr else 0
    cmf = struct.unpack("<H", bytes(g.read_memory(lay["gCameraMovementFlags"], 2)))[0]
    return {
        "act": act, "act_state": act_state, "act_timer": act_timer,
        "imag": imag, "iyaw": iyaw, "fpitch": fpitch, "fyaw": fyaw,
        "pos": pos, "vel": vel, "fvel": fvel,
        "cyaw": cyaw, "cmf": cmf,
        "level": st.level, "area": st.area, "coins": st.coins, "stars": st.stars,
        "rng": int(st.rng), "gt": int(st.gt), "cf": int(st.camera_selection_flags),
    }


def record_ref_segment(rom_path: str, ref_pads: List[GamePad], f_start: int, f_end: int, rom: str = "us") -> List[Dict[str, Any]]:
    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    st = jc.FastState(g, ROM_LAYOUT[rom]["addr"])
    for f in range(f_start):
        g.step_game(ref_pads[f])
    trace = []
    for f in range(f_start, f_end):
        pre = read_ms_full(g, st, rom=rom)
        p = ref_pads[f]
        g.step_game(p)
        post = read_ms_full(g, st, rom=rom)
        trace.append({"f": f, "pad": p, "pre": pre, "post": post})
    return trace


def state_cost(cur: Dict[str, Any], ref: Dict[str, Any], min_coins_req: int) -> float:
    dp_xz = math.hypot(cur["pos"][0] - ref["pos"][0], cur["pos"][2] - ref["pos"][2])
    dp_y = abs(cur["pos"][1] - ref["pos"][1])
    dv_xz = math.hypot(cur["vel"][0] - ref["vel"][0], cur["vel"][2] - ref["vel"][2])
    dv_y = abs(cur["vel"][1] - ref["vel"][1])
    dfv = abs(cur["fvel"] - ref["fvel"])
    dy = abs(_angle_diff(cur["fyaw"], ref["fyaw"])) / 80.0
    pen = 0.0
    if cur["act"] != ref["act"]:
        pen += 350.0
    if cur["coins"] < min_coins_req:
        pen += 800.0 * (min_coins_req - cur["coins"])
    elif cur["coins"] < ref["coins"]:
        pen += 1.5 * (ref["coins"] - cur["coins"])
    if cur["stars"] < ref["stars"]:
        pen += 10000.0 * (ref["stars"] - cur["stars"])
    if cur["level"] != ref["level"]:
        pen += 25000.0
    if (cur["cmf"] & 0x2000) != (ref["cmf"] & 0x2000):
        pen += 500.0
    return dp_xz + 3.0 * dp_y + 4.0 * dv_xz + 4.0 * dv_y + 10.0 * dfv + dy + pen


def _raw_stick_imag(p: GamePad) -> float:
    """Compute unscaled SM64 stick intendedMag (0..32) directly from raw pad (immune to 0.4x hold-action scaling!)."""
    sx, sy = int(p.stick_x), int(p.stick_y)
    ax = sx + 6 if sx <= -8 else (sx - 6 if sx >= 8 else 0)
    ay = sy + 6 if sy <= -8 else (sy - 6 if sy >= 8 else 0)
    if ax == 0 and ay == 0:
        return 0.0
    mag = min(64.0, math.hypot(ax, ay))
    return ((mag / 64.0) ** 2) * 32.0


def _exact_pad(inv: ExactStickInverter, r: Dict[str, Any], pre: Dict[str, Any], strip_cam: bool) -> GamePad:
    rp = r["pad"]
    rpost = r["post"]
    raw_act = (r["pre"]["act"] in RAW_STICK_ACTS or rpost["act"] in RAW_STICK_ACTS)
    in_course = (r["pre"]["level"] != 1 and not raw_act and not (0x1300 <= (rpost["act"] & 0xFFFF) <= 0x1999))
    if strip_cam and in_course:
        btn = rp.button & ~CAM_BTN_MASK
        cur_z = pre["cmf"] & 2
        if rp.button & 0x0008:
            # Only press C_UP if ref actually entered C_UP mode (post cmf & 0x2000) OR we are zoomed out (cur_z).
            # If ref was zoomed out (cmf & 2) and pressed C_UP just to un-zoom while we are already un-zoomed,
            # pressing C_UP would erroneously enter CAM_MOVE_C_UP_MODE (0x2000) -> ACT_FIRST_PERSON!
            if (rpost["cmf"] & 0x2000) or cur_z:
                btn |= 0x0008
        elif cur_z and (pre["act"] & 0x00000800):
            # Always clear CAM_MOVE_ZOOMED_OUT while airborne so ground C_UP double-jump cancels ALWAYS fire!
            btn |= 0x0008
    else:
        btn = rp.button
    if in_course:
        raw_im = _raw_stick_imag(rp)
        if raw_im > 1e-6:
            # Compute exact target world yaw from ref pad + ref pre_cyaw (works even when Mario ignores stick or scales imag!)
            ax = rp.stick_x + 6 if rp.stick_x <= -8 else (rp.stick_x - 6 if rp.stick_x >= 8 else 0)
            ay = rp.stick_y + 6 if rp.stick_y <= -8 else (rp.stick_y - 6 if rp.stick_y >= 8 else 0)
            target_wyaw = _s16(inv.atan2s(-ay, ax) + r["pre"]["cyaw"])
            sx, sy = inv.invert(target_wyaw, raw_im, pre["cyaw"])
        else:
            sx, sy = 0, 0
    else:
        sx, sy = rp.stick_x, rp.stick_y
    return GamePad(btn, sx, sy)


def _state_exact_match(cur: Dict[str, Any], ref: Dict[str, Any]) -> bool:
    """True iff Mario & camera state match ref bit-identically (dp == 0.0 and cam_yaw/flags aligned)."""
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


def port_segment_beam(
    g,
    st: jc.FastState,
    inv: ExactStickInverter,
    ref_trace: List[Dict[str, Any]],
    *,
    width: int = 24,
    strip_cam_buttons: bool = True,
    label: str = "seg",
    rom: str = "us",
) -> Tuple[List[GamePad], Dict[str, Any]]:
    """Width-B exact Δcam_yaw lockstep beam over `(pos, vel, fvel, fyaw, act, coins, stars)`.

    Fast-path verbatim freewheel: whenever `dp == 0.0` and `cam_yaw`/camera flags match ref
    (and there is no `R_TRIG`/`cf` conflict), steps reference inputs directly in-place with
    zero beam/lattice overhead, dropping back to width-B lockstep only at actual divergence frames.
    """
    n = len(ref_trace)
    beam: List[Tuple[float, Any, List[GamePad], Dict[str, Any]]] = [
        (0.0, _save_snap(g), [], read_ms_full(g, st, rom=rom))
    ]
    max_best_dp = 0.0
    freewheel_frames = 0
    fw_live = False
    fw_ckpt_snap: Any = None
    fw_ckpt_pads: List[GamePad] = []
    fw_path: List[GamePad] = []
    fw_cur: Optional[Dict[str, Any]] = None

    for i, r in enumerate(ref_trace):
        rp = r["post"]

        # Fast-path verbatim freewheel when bit-identically locked on ref (`dp == 0.0` & `cam_yaw` matched).
        cur_pre = fw_cur if fw_live else beam[0][3]
        no_r_conflict = (cur_pre["cf"] == r["pre"]["cf"]) or ((r["pad"].button & 0x0010) == 0)
        if no_r_conflict and _state_exact_match(cur_pre, r["pre"]):
            if not fw_live:
                _load_snap(g, beam[0][1])
                fw_ckpt_snap = beam[0][1]
                fw_ckpt_pads = []
                fw_path = list(beam[0][2])
                fw_cur = cur_pre
                fw_live = True
            p_verb = r["pad"]
            g.step_game(p_verb)
            post_verb = read_ms_full(g, st, rom=rom)
            if _state_exact_match(post_verb, rp):
                fw_path.append(p_verb)
                fw_ckpt_pads.append(p_verb)
                fw_cur = post_verb
                freewheel_frames += 1
                if len(fw_ckpt_pads) >= 64:
                    fw_ckpt_snap = _save_snap(g)
                    fw_ckpt_pads.clear()
                if i > 0 and i % 100 == 0:
                    print(
                        f"  [{label}] prog i={i:4d}/{n} (rf={r['f']}): dp=  0.00u fv={post_verb['fvel']:6.2f}/{rp['fvel']:6.2f} c={post_verb['coins']:3d}/{rp['coins']:3d} s={post_verb['stars']}/{rp['stars']} (freewheel fw={freewheel_frames})",
                        flush=True,
                    )
                continue
            # Speculative verbatim step diverged: rewind <= 63 frames to exact pre-step state and enter lockstep.
            _load_snap(g, fw_ckpt_snap)
            for prev_p in fw_ckpt_pads:
                g.step_game(prev_p)
            beam = [(0.0, _save_snap(g), list(fw_path), fw_cur)]
            fw_live = False
        elif fw_live:
            # Materialize live verbatim state into beam before running lockstep at an R/cf seam.
            beam = [(0.0, _save_snap(g), list(fw_path), fw_cur)]
            fw_live = False
        min_c_req = min(rp["coins"], ref_trace[max(0, i - 3)]["post"]["coins"])
        raw_act = (r["pre"]["act"] in RAW_STICK_ACTS or rp["act"] in RAW_STICK_ACTS)
        is_pole = (r["pre"]["act"] in (0x08100340, 0x00100341, 0x00100342, 0x00100343) or rp["act"] in (0x08100340, 0x00100343))
        is_flying = (r["pre"]["act"] == 0x10880899 or rp["act"] == 0x10880899)
        in_course = (r["pre"]["level"] != 1 and (not raw_act or is_pole or is_flying) and not (0x1300 <= (rp["act"] & 0xFFFF) <= 0x1999))
        is_cutscene = not in_course

        # Fast-path on hub/cutscene frames: advance all active states with exact ref pad!
        if is_cutscene:
            next_beam = []
            for sc, snap, path, _ in beam[:4]:
                _load_snap(g, snap)
                pre = read_ms_full(g, st, rom=rom)
                p = _exact_pad(inv, r, pre, strip_cam_buttons)
                g.step_game(p)
                cur = read_ms_full(g, st, rom=rom)
                next_beam.append((state_cost(cur, rp, min_c_req), _save_snap(g), path + [p], cur))
            next_beam.sort(key=lambda x: x[0])
            beam = next_beam[:4]
            if i > 0 and i % 100 == 0:
                bc = beam[0][3]
                print(f"  [{label}] prog i={i:4d}/{n} (rf={r['f']}): dp={math.dist(bc['pos'], rp['pos']):6.2f}u fv={bc['fvel']:6.2f}/{rp['fvel']:6.2f} c={bc['coins']:3d}/{rp['coins']:3d} s={bc['stars']}/{rp['stars']} (cutscene)", flush=True)
            continue

        is_blj = (
            rp["act"] in (0x00000479, 0x03000888, 0x0100088C, 0x010208B0, 0x0188088A, 0x0C400201)
            and (rp["fvel"] < -2.0 or abs(rp["fvel"]) > 80.0)
        )
        raw_im = _raw_stick_imag(r["pad"])
        if raw_im > 1e-6:
            _ax = r["pad"].stick_x + 6 if r["pad"].stick_x <= -8 else (r["pad"].stick_x - 6 if r["pad"].stick_x >= 8 else 0)
            _ay = r["pad"].stick_y + 6 if r["pad"].stick_y <= -8 else (r["pad"].stick_y - 6 if r["pad"].stick_y >= 8 else 0)
            ref_wyaw = _s16(inv.atan2s(-_ay, _ax) + r["pre"]["cyaw"])
        else:
            ref_wyaw = rp["iyaw"]

        # BLJ hot-zone: widen to 80 with fine dedup when BLJ is active!
        eff_width = max(width, 80) if is_blj else width
        next_cands: List[Tuple[float, Any, List[GamePad], Dict[str, Any]]] = []
        seen_bk = set()

        for b_idx, (b_sc, snap, path, b_cur) in enumerate(beam):
            _load_snap(g, snap)
            pre = read_ms_full(g, st, rom=rom)
            p_ex = _exact_pad(inv, r, pre, strip_cam_buttons)
            btn = p_ex.button
            tries: List[GamePad] = [p_ex]

            if is_pole:
                # On pole: stick_y climbs (keep ref stick_y), stick_x rotates faceAngle[1] directly!
                ry = int(r["pad"].stick_y)
                tries.append(GamePad(btn, int(r["pad"].stick_x), ry))
                for sx_p in (-127, -96, -64, -40, -24, -12, 0, 12, 24, 40, 64, 96, 127):
                    tries.append(GamePad(btn, sx_p, ry))
            elif is_flying:
                # ACT_FLYING uses raw camera-independent stick_x (yaw/roll) and stick_y (pitch).
                rx, ry = int(r["pad"].stick_x), int(r["pad"].stick_y)
                tries.append(GamePad(btn, rx, ry))
                dxs = (-2, 2, -6, 6, -16, 16, -40, 40) if b_idx < 10 else (-3, 3, -12, 12)
                dys = (-2, 2, -6, 6, -16, 16, -40, 40) if b_idx < 10 else (-3, 3, -12, 12)
                for dx in (0, *dxs):
                    for dy in (0, *dys):
                        if dx == 0 and dy == 0:
                            continue
                        if b_idx >= 6 and abs(dx) > 6 and abs(dy) > 6 and abs(dx) != abs(dy):
                            continue
                        sx_f = max(-128, min(127, rx + dx))
                        sy_f = max(-128, min(127, ry + dy))
                        tries.append(GamePad(btn, sx_f, sy_f))
                if b_idx < 6:
                    for dy in (-128, 127):
                        tries.append(GamePad(btn, rx, dy))
            elif is_blj:
                if rp["act"] in (0x00000479, 0x03000888) and abs(rp["fvel"]) < 650.0:
                    for m in (32.0, 24.0, 16.0, 10.0, 6.0, 3.0, 1.5, 0.6, 0.2, 0.0):
                        for dy in (0, -32768):
                            sx, sy = inv.invert(_s16(rp["fyaw"] + dy), m, pre["cyaw"]) if m > 0 else (0, 0)
                            tries.append(GamePad(btn, sx, sy))
                else:
                    for dy in (-16, 16, -64, 64, -256, 256, -1024, 1024, -4096, 4096, -16384, 16384):
                        sx, sy = inv.invert(_s16(ref_wyaw + dy), max(8.0, raw_im), pre["cyaw"]) if raw_im > 1e-6 else (0, 0)
                        tries.append(GamePad(btn, sx, sy))
                    if b_idx < 16:
                        for m in (32.0, 16.0, 8.0, 2.0, 0.0):
                            sx, sy = inv.invert(ref_wyaw, m, pre["cyaw"]) if m > 0 else (0, 0)
                            tries.append(GamePad(btn, sx, sy))
            elif 0.0 < raw_im < 12.0:
                # Partial-stick launch frames (unscaled raw_im! immune to 0.4x hold scaling!)
                for dm in (0.0, -0.4, 0.4, -1.0, 1.0, -2.0, 2.0, 4.0):
                    m_t = max(0.05, min(32.0, raw_im + dm))
                    for dy in (0, -128, 128, -512, 512):
                        sx, sy = inv.invert(_s16(ref_wyaw + dy), m_t, pre["cyaw"])
                        tries.append(GamePad(btn, sx, sy))
                if raw_im < 4.0:
                    for sx, sy in inv.small_lattice(ref_wyaw, raw_im, pre["cyaw"], limit=8):
                        tries.append(GamePad(btn, sx, sy))
                for m_hi in (16.0, 32.0):
                    sx, sy = inv.invert(ref_wyaw, m_hi, pre["cyaw"])
                    tries.append(GamePad(btn, sx, sy))
                tries.append(GamePad(btn, 0, 0))
            else:
                yoffs = (
                    [-16, 16, -64, 64, -256, 256, -1024, 1024, -4096, 4096, -16384, 16384, -32768]
                    if b_idx < 12 else
                    [-32, 32, -256, 256, -2048, 2048, -16384, 16384]
                )
                target_m = 32.0 if raw_im >= 31.999 else max(8.0, raw_im)
                if raw_im > 1e-6:
                    for dy in yoffs:
                        sx, sy = inv.invert(_s16(ref_wyaw + dy), target_m, pre["cyaw"])
                        tries.append(GamePad(btn, sx, sy))
                    if b_idx < 10 and (b_sc > 0.3 or raw_im < 31.999):
                        tries.append(GamePad(btn, 0, 0))
                        for m_p in (24.0, 16.0, 8.0):
                            sx, sy = inv.invert(ref_wyaw, m_p, pre["cyaw"])
                            tries.append(GamePad(btn, sx, sy))
                elif b_sc > 1.5 and b_idx < 6:
                    for dy in (0, 8192, 16384, -8192, -16384, -32768):
                        sx, sy = inv.invert(_s16(rp["fyaw"] + dy), 16.0, pre["cyaw"])
                        tries.append(GamePad(btn, sx, sy))

            # Button flexibility if top lane had action mismatch or high cost or near high-speed wall-kick/ground-pound!
            if b_idx < 10 and (b_cur["act"] != r["pre"]["act"] or b_sc > 3.0 or abs(rp["fvel"]) > 100.0):
                for b_alt in (btn ^ 0x8000, btn ^ 0x4000, btn ^ 0x2000):
                    tries.append(GamePad(b_alt, p_ex.stick_x, p_ex.stick_y))
            # If zoomed out (cmf & 2) while airborne and ref presses C_UP in next 1..3 frames, also try pre-zoom-in (C_UP)!
            if (pre["cmf"] & 2) and (pre["act"] & 0x00000800):
                if any((ref_trace[i + d]["pad"].button & 0x0008) for d in (1, 2, 3) if i + d < n):
                    tries.append(GamePad(btn | 0x0008, p_ex.stick_x, p_ex.stick_y))

            seen_t = set()
            for p_try in tries:
                tk = (p_try.button, p_try.stick_x, p_try.stick_y)
                if tk in seen_t:
                    continue
                seen_t.add(tk)
                _load_snap(g, snap)
                g.step_game(p_try)
                cur = read_ms_full(g, st, rom=rom)
                sc = state_cost(cur, rp, min_c_req)
                if is_blj:
                    bk = (cur["act"], cur["cmf"] & 2, int(round(cur["pos"][0] * 20)), int(round(cur["pos"][2] * 20)), int(round(cur["fvel"] * 50)))
                elif is_flying:
                    bk = (cur["act"], cur["coins"], cur["stars"], int(round(cur["pos"][0] * 4)), int(round(cur["pos"][1] * 4)), int(round(cur["pos"][2] * 4)), cur["fyaw"] >> 4)
                else:
                    bk = (cur["act"], cur["cmf"] & 2, cur["coins"], cur["stars"], int(round(cur["pos"][0] * 4)), int(round(cur["pos"][1] * 4)), int(round(cur["pos"][2] * 4)), int(round(cur["fvel"] * 8)), cur["fyaw"] >> 3)
                if bk in seen_bk:
                    continue
                seen_bk.add(bk)
                next_cands.append((sc, _save_snap(g), path + [p_try], cur))

        next_cands.sort(key=lambda x: x[0])
        # Action-boundary rescue: if top candidate missed ref action (e.g. ACT_SIDE_FLIP vs ACT_JUMP_LAND
        # across a C_UP/camera-yaw seam), probe a 16-dir stick ring + neutral on top-4 parents!
        if next_cands and next_cands[0][3]["act"] != rp["act"]:
            ring_tries = [(0, 0)]
            for mag in (120, 64):
                for a_idx in range(16):
                    ang = 2.0 * math.pi * a_idx / 16.0
                    ring_tries.append((int(round(mag * math.cos(ang))), int(round(mag * math.sin(ang)))))
            for _, snap, path, b_cur in beam[:4]:
                btn = r["pad"].button & ~0x0010
                if (b_cur["cmf"] & 2) and (b_cur["act"] & 0x00000800):
                    btn |= 0x0008
                for b_try in (btn, btn & ~0x0008):
                    for sx, sy in ring_tries:
                        p_try = GamePad(b_try, sx, sy)
                        _load_snap(g, snap)
                        g.step_game(p_try)
                        cur = read_ms_full(g, st, rom=rom)
                        if cur["act"] == rp["act"]:
                            sc = state_cost(cur, rp, min_c_req)
                            next_cands.append((sc, _save_snap(g), path + [p_try], cur))
            next_cands.sort(key=lambda x: x[0])
        beam = next_cands[:eff_width]
        bc = beam[0][3]
        bdp = math.dist(bc["pos"], rp["pos"])
        if bdp > max_best_dp:
            max_best_dp = bdp

        if i > 0 and i % 100 == 0:
            print(f"  [{label}] prog i={i:4d}/{n} (rf={r['f']}): dp={bdp:6.2f}u max_dp={max_best_dp:6.2f}u fv={bc['fvel']:6.2f}/{rp['fvel']:6.2f} act={hex(bc['act'])}/{hex(rp['act'])} c={bc['coins']:3d}/{rp['coins']:3d} s={bc['stars']}/{rp['stars']} rng=0x{bc['rng']:04x}/0x{rp['rng']:04x}", flush=True)
        if bdp > 1000.0:
            print(f"  [{label}] EARLY ABORT at i={i}/{n} (rf={r['f']}): best_dp={bdp:.2f}u act={hex(bc['act'])}/{hex(rp['act'])} c={bc['coins']}/{rp['coins']} s={bc['stars']}/{rp['stars']}", flush=True)
            break

    if fw_live and fw_cur is not None:
        best_path = fw_path
        final_cur = fw_cur
    else:
        best_sc, best_snap, best_path, final_cur = beam[0]
        _load_snap(g, best_snap)
    final_ref = ref_trace[len(best_path) - 1]["post"] if best_path else read_ms_full(g, st, rom=rom)
    return best_path, {
        "label": label,
        "frames_done": len(best_path),
        "frames_total": n,
        "freewheel_frames": freewheel_frames,
        "max_dp": round(max_best_dp, 3),
        "end_dp": round(math.dist(final_cur["pos"], final_ref["pos"]), 3),
        "end_level": final_cur["level"],
        "end_stars": final_cur["stars"],
        "ref_stars": final_ref["stars"],
        "end_coins": final_cur["coins"],
        "ref_coins": final_ref["coins"],
        "end_rng": f"0x{final_cur['rng']:04x}",
        "ref_rng": f"0x{final_ref['rng']:04x}",
        "end_cf": hex(final_cur["cf"]),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Width-B Exact Δcam_yaw cf=0x0 Lockstep Porter (V93 + V94)")
    ap.add_argument("--seed", default="runs/ds_swarm/us_wr_v77/v93_cf0_m4f_k570_120605.m64")
    ap.add_argument("--out-dir", default="runs/ds_swarm/us_wr_v81")
    ap.add_argument("--width", type=int, default=24)
    ap.add_argument("--v94-only", action="store_true", help="Diagnostic standalone V94 test (with cf=0x0 poked at 121777)")
    args = ap.parse_args()

    t0 = time.perf_counter()
    hdr, ref_pads = jc.load_m64(jc.US_M64)
    f_v93_end = 121777
    f_v94_end = 122490
    gen = SM64GameGenerator.from_file(jc.US_ROM)

    if args.v94_only:
        print(f"=== Standalone V94 TTC:S4 Width-{args.width} Lockstep Test ===", flush=True)
        ref_v94 = record_ref_segment(jc.US_ROM, ref_pads, f_v93_end, f_v94_end)
        g = gen.create_game()
        st = jc.FastState(g, jc.US)
        for p in ref_pads[:f_v93_end]:
            g.step_game(p)
        base = _mem_base(g)
        ctypes.memmove(base + jc.US["sSelectionFlags"], struct.pack("<H", 0), 2)
        ctypes.memmove(base + jc.US["gGlobalTimer"], struct.pack("<I", int(st.gt) - 4), 4)
        inv = ExactStickInverter(g)
        v94_pads, s94 = port_segment_beam(g, st, inv, ref_v94, width=args.width, label="V94_BEAM")
        print(f"  [V94 RESULT] {s94} ({time.perf_counter()-t0:.1f}s)", flush=True)
        return

    _, seed_pads = jc.load_m64(args.seed)
    f_start_ref = len(seed_pads) + 4  # 120610
    print(f"=== Exact Δcam_yaw Width-{args.width} Lockstep cf=0x0 Porter ===", flush=True)
    print(f"  Seed: {args.seed} ({len(seed_pads)}f) -> Ref {f_start_ref}..{f_v93_end} (V93) .. {f_v94_end} (V94)", flush=True)

    ref_all = record_ref_segment(jc.US_ROM, ref_pads, f_start_ref, f_v94_end)
    ref_v93 = ref_all[: f_v93_end - f_start_ref]
    ref_v94 = ref_all[f_v93_end - f_start_ref :]
    print(f"  Recorded 7310M trace in {time.perf_counter()-t0:.1f}s", flush=True)

    g = gen.create_game()
    st = jc.FastState(g, jc.US)
    for p in seed_pads:
        g.step_game(p)
    inv = ExactStickInverter(g)
    print(f"  Built bit-exact inverter in {time.perf_counter()-t0:.1f}s", flush=True)

    v93_pads, s93 = port_segment_beam(g, st, inv, ref_v93, width=args.width, label="V93_BEAM")
    print(f"  [V93 RESULT] {s93} ({time.perf_counter()-t0:.1f}s)", flush=True)
    os.makedirs(args.out_dir, exist_ok=True)
    v93_m64 = os.path.join(args.out_dir, f"v93_beam_{len(seed_pads)+len(v93_pads)}.m64")
    jc.save_m64(v93_m64, hdr, list(seed_pads) + v93_pads, rom="us")

    if s93["frames_done"] == s93["frames_total"] and s93["end_stars"] == s93["ref_stars"]:
        v94_pads, s94 = port_segment_beam(g, st, inv, ref_v94, width=args.width, label="V94_BEAM")
        print(f"  [V94 RESULT] {s94} ({time.perf_counter()-t0:.1f}s)", flush=True)
        if s94["frames_done"] == s94["frames_total"] and s94["end_stars"] == s94["ref_stars"]:
            full_pads = list(seed_pads) + v93_pads + v94_pads + list(ref_pads[f_v94_end:])
            cand_m64 = os.path.join(args.out_dir, f"us_120star_mvp_wr_{len(full_pads)}.m64")
            jc.save_m64(cand_m64, hdr, full_pads, rom="us")
            for p in ref_pads[f_v94_end:]:
                g.step_game(p)
            print(f"  [FULL TAIL CHECK] {cand_m64} ({len(full_pads)}f, {len(full_pads)-len(ref_pads):+d}f vs 7310M) -> L{st.level}A{st.area} stars={st.stars} act=0x{st.action:08x}", flush=True)


if __name__ == "__main__":
    main()
