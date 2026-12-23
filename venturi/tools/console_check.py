#!/usr/bin/env python3
"""Deterministic N64 console-compatibility checker for SM64 .m64 replays.

Checks implemented (zero RAM edits, single-pass replay observer):
  1. M64 v3 header integrity: magic, version 3, start_type=2 (power-on), 1 controller,
     controller_flags=0x00000001 (no mempak/rumblepak), sample count & exact file length,
     ROM CRC1/country match, NTSC fps=60 warning, plugin metadata warning, boot-poll twin.
  2. Joybus / controller protocol validity: impossible D-Pad (Up+Down, Left+Right),
     L+R+Start hardware stick-origin reset, reserved/RST bits (0x00C0).
  3. Analog stick telemetry: Joybus s8 range [-128, 127], OEM octagonal gate (|x|,|y|<=85,
     |x|+|y|<=140) warning (hard fail only under --strict-oem-stick), direct rawStick actions
     (ACT_FLYING, ACT_IN_CANNON, ACT_HOLDING_BOWSER, ACT_RELEASING_BOWSER, ACT_FIRST_PERSON).
  4. Parallel Universe (|x|>32767 or |z|>32767) & Camera Mode safety: requires Fixed Cam
     (sSelectionFlags & 4 == 0 and & 1 == 0) on every PU frame, warns if R_TRIG is not held.
  5. VR4300 FPU safety: hard fail on NaN/Inf or |pos|/|vel|/|fvel| >= 2^31 (trunc.w.s/cvt.w.s
     Unimplemented Operation trap); warns on extreme speeds/coords >= 1e7 (e.g. BitFS 0xA).
  6. Optional 7310M Fixed-Cam parity via fixed_cam_audit.py (--match-7310m / --reference-7310m).
"""
from __future__ import annotations

import math
import struct
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from venturi_lib.m64 import M64_DATA_OFFSET, detect_rom

# Big-endian N64 OSContPad button bitmasks (as unpacked by venturi_lib.m64.read_m64 `>Hbb`)
BTN_A = 0x8000
BTN_B = 0x4000
BTN_Z = 0x2000
BTN_START = 0x1000
BTN_D_UP = 0x0800
BTN_D_DOWN = 0x0400
BTN_D_LEFT = 0x0200
BTN_D_RIGHT = 0x0100
BTN_RST = 0x0080
BTN_RESERVED = 0x0040
BTN_L = 0x0020
BTN_R = 0x0010
BTN_C_UP = 0x0008
BTN_C_DOWN = 0x0004
BTN_C_LEFT = 0x0002
BTN_C_RIGHT = 0x0001

BTN_DPAD_MASK = BTN_D_UP | BTN_D_DOWN | BTN_D_LEFT | BTN_D_RIGHT
BTN_DPAD_UD = BTN_D_UP | BTN_D_DOWN
BTN_DPAD_LR = BTN_D_LEFT | BTN_D_RIGHT
BTN_LRS = BTN_L | BTN_R | BTN_START
BTN_RESERVED_MASK = BTN_RST | BTN_RESERVED

PU_THRESHOLD = 32767.0
OOB_THRESHOLD = 8192.0
VR4300_CVT_LIMIT = float(1 << 31)  # 2,147,483,648.0 -> trunc.w.s/cvt.w.s Unimplemented Operation
EXTREME_FLOAT_WARN = 10_000_000.0  # 1e7 -> flag extreme PU-speed tracks (e.g. BitFS 0xA)
OEM_STICK_AXIS_MAX = 85
OEM_STICK_MANHATTAN_MAX = 140

RAW_STICK_ACTIONS = {
    0x10880899: "ACT_FLYING",
    0x00001371: "ACT_IN_CANNON",
    0x00000391: "ACT_HOLDING_BOWSER",
    0x00000392: "ACT_RELEASING_BOWSER",
    0x0C000220: "ACT_FIRST_PERSON",
}

DEFAULT_7310M_CANDIDATES = (
    Path("/workspaces/sm64-combined/sm64-viewer/frontend/public/replays/obrrt2/us120-7310m-128808.m64"),
    Path("/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"),
    Path("/workspaces/sm64-combined/sm64-binds-jp/tas/tasvideos-7310M-120star.m64"),
)


def find_default_7310m() -> Optional[Path]:
    for p in DEFAULT_7310M_CANDIDATES:
        if p.is_file():
            return p
    return None


def _is_outside_oem_octagon(sx: int, sy: int) -> bool:
    ax, ay = abs(sx), abs(sy)
    return ax > OEM_STICK_AXIS_MAX or ay > OEM_STICK_AXIS_MAX or (ax + ay) > OEM_STICK_MANHATTAN_MAX


def audit_header_and_inputs(
    hdr: bytes,
    pads: Sequence[Tuple[int, int, int]],
    *,
    file_size: Optional[int] = None,
    forced_rom: Optional[str] = None,
    boot_polls: int = 0,
    strict: bool = False,
    strict_oem_stick: bool = False,
) -> Dict[str, Any]:
    """Static (emulator-free) N64 console-compatibility audit of an .m64 header & input stream."""
    rom, info, hdr_problems = detect_rom(hdr, len(pads), forced_rom)
    fps = hdr[0x14]
    cflags = struct.unpack_from("<I", hdr, 0x20)[0]
    plugins = {
        "video": hdr[0x122:0x162].split(b"\0", 1)[0].decode("ascii", "replace"),
        "audio": hdr[0x162:0x1A2].split(b"\0", 1)[0].decode("ascii", "replace"),
        "input": hdr[0x1A2:0x1E2].split(b"\0", 1)[0].decode("ascii", "replace"),
        "rsp": hdr[0x1E2:0x222].split(b"\0", 1)[0].decode("ascii", "replace"),
    }

    failures: List[str] = []
    warnings: List[str] = []

    # --- Header checks ---
    if not info["magic_ok"]:
        failures.append("header magic != 'M64\\x1a'")
    if info["version"] != 3:
        failures.append(f"header version={info['version']} (expected 3)")
    if not info["start_from_power_on"]:
        failures.append(f"start_type={info['start_type']} (console verification requires power-on start_type=2)")
    if info["controllers"] != 1:
        failures.append(f"controllers={info['controllers']} (expected 1)")
    if cflags != 0x00000001:
        failures.append(f"controller_flags={cflags:#010x} (expected 0x00000001: Port 1 present, no mempak/rumblepak)")
    if not info["samples_match_file"]:
        failures.append(f"header input_samples={info['input_samples']} != actual inputs {len(pads)}")
    trailing_bytes = 0
    if file_size is not None:
        expected_size = M64_DATA_OFFSET + 4 * len(pads)
        trailing_bytes = file_size - expected_size
        if trailing_bytes != 0:
            failures.append(f"file_size={file_size} != 0x400 + 4*{len(pads)} ({expected_size}, diff={trailing_bytes}B)")
    for prob in hdr_problems:
        if prob not in failures and "input_samples=" not in prob and "start_type=" not in prob and "version " not in prob:
            warnings.append(f"header: {prob}")
    if fps != 60:
        warnings.append(f"header fps={fps} (expected 60 for NTSC {rom.upper()})")
    if not any(plugins.values()):
        warnings.append("header plugin strings are empty (video/audio/input/rsp)")
    if info["vi_count"] == 2 * len(pads) and len(pads) > 0:
        # Informational only (Venturi placeholder until real/emulated VI count is recorded).
        vi_placeholder = True
    else:
        vi_placeholder = False

    # --- Raw input & controller protocol scan ---
    ud_frames = 0
    lr_frames = 0
    lrs_frames = 0
    reserved_frames = 0
    first_ud: Optional[int] = None
    first_lr: Optional[int] = None
    first_lrs: Optional[int] = None
    first_reserved: Optional[Tuple[int, str]] = None
    l_trig_frames = 0
    dpad_frames = 0
    start_presses = 0
    prev_start = False
    first_nonempty: Optional[int] = None

    nonzero_stick = 0
    max_ax = 0
    max_ay = 0
    max_hypot = 0.0
    gt80_axis = 0
    gt85_axis = 0
    gt85_hypot = 0
    outside_oem_oct85 = 0
    corner127 = 0
    neg128 = 0

    for i, (btn, sx, sy) in enumerate(pads):
        if first_nonempty is None and (btn or sx or sy):
            first_nonempty = i
        if (btn & BTN_DPAD_UD) == BTN_DPAD_UD:
            ud_frames += 1
            if first_ud is None:
                first_ud = i
        if (btn & BTN_DPAD_LR) == BTN_DPAD_LR:
            lr_frames += 1
            if first_lr is None:
                first_lr = i
        if (btn & BTN_LRS) == BTN_LRS:
            lrs_frames += 1
            if first_lrs is None:
                first_lrs = i
        if btn & BTN_RESERVED_MASK:
            reserved_frames += 1
            if first_reserved is None:
                first_reserved = (i, f"{btn & BTN_RESERVED_MASK:#06x}")
        if btn & BTN_L:
            l_trig_frames += 1
        if btn & BTN_DPAD_MASK:
            dpad_frames += 1
        st_now = bool(btn & BTN_START)
        if st_now and not prev_start:
            start_presses += 1
        prev_start = st_now

        ax, ay = abs(sx), abs(sy)
        if ax or ay:
            nonzero_stick += 1
        if ax > max_ax:
            max_ax = ax
        if ay > max_ay:
            max_ay = ay
        h = math.hypot(sx, sy)
        if h > max_hypot:
            max_hypot = h
        if ax > 80 or ay > 80:
            gt80_axis += 1
        if ax > 85 or ay > 85:
            gt85_axis += 1
        if h > 85.0:
            gt85_hypot += 1
        if _is_outside_oem_octagon(sx, sy):
            outside_oem_oct85 += 1
        if ax == 127 and ay == 127:
            corner127 += 1
        if sx == -128 or sy == -128:
            neg128 += 1

    if boot_polls and pads and pads[0] != (0, 0, 0):
        failures.append(f"Mupen64Plus +1f boot poll at input 0 is non-neutral: {pads[0]}")
    if ud_frames:
        failures.append(f"impossible D-Pad Up+Down on {ud_frames} frame(s) (first at input {first_ud})")
    if lr_frames:
        failures.append(f"impossible D-Pad Left+Right on {lr_frames} frame(s) (first at input {first_lr})")
    if lrs_frames:
        failures.append(f"L+R+Start controller origin-reset chord on {lrs_frames} frame(s) (first at input {first_lrs})")
    if reserved_frames:
        failures.append(f"reserved/RST Joybus bits (0x00C0) set on {reserved_frames} frame(s) (first {first_reserved})")

    n = max(1, len(pads))
    if outside_oem_oct85:
        msg = (f"analog stick exceeds physical OEM octagonal gate (|x|,|y|<=85, |x|+|y|<=140) on "
               f"{outside_oem_oct85}/{len(pads)} frames ({100.0 * outside_oem_oct85 / n:.2f}%, "
               f"max=({max_ax},{max_ay}) hypot={max_hypot:.2f}; Joybus/TASBot wire-valid)")
        if strict_oem_stick:
            failures.append(msg)
        else:
            warnings.append(msg)

    if strict and warnings:
        for w in list(warnings):
            if not strict_oem_stick and w.startswith("analog stick exceeds physical OEM"):
                continue
            failures.append(f"[strict] {w}")

    return {
        "pass": len(failures) == 0,
        "rom": rom,
        "failures": failures,
        "warnings": warnings,
        "header": {
            **info,
            "fps": fps,
            "controller_flags": f"{cflags:#010x}",
            "trailing_bytes": trailing_bytes,
            "vi_placeholder_2x": vi_placeholder,
            "plugins": plugins,
            "boot_polls": boot_polls,
        },
        "protocol": {
            "dpad_up_down_frames": ud_frames,
            "dpad_left_right_frames": lr_frames,
            "l_r_start_frames": lrs_frames,
            "reserved_rst_frames": reserved_frames,
            "l_trig_frames": l_trig_frames,
            "dpad_frames": dpad_frames,
            "start_presses": start_presses,
            "first_nonempty_input": first_nonempty,
        },
        "stick": {
            "nonzero_frames": nonzero_stick,
            "max_abs_x": max_ax,
            "max_abs_y": max_ay,
            "max_hypot": round(max_hypot, 2),
            "gt80_axis_frames": gt80_axis,
            "gt85_axis_frames": gt85_axis,
            "gt85_hypot_frames": gt85_hypot,
            "outside_oem_oct85_frames": outside_oem_oct85,
            "outside_oem_oct85_pct": round(100.0 * outside_oem_oct85 / n, 2),
            "corner_127_frames": corner127,
            "neg128_frames": neg128,
        },
    }


class ReplayConsoleMonitor:
    """Single-pass replay observer for PU/Fixed-Cam safety, VR4300 FPU bounds, and raw-stick actions."""

    def __init__(self, initial_cf: int = 0):
        self.frames = 0
        self.prev_cf4 = initial_cf & 4
        self.cf4_switches: List[Dict[str, Any]] = []

        self.pu_frames = 0
        self.pu_by_level: Dict[str, int] = {}
        self.pu_fixed_cam_frames = 0
        self.pu_mario_selected_frames = 0
        self.pu_mario_active_frames = 0
        self.pu_without_r_frames = 0
        self.first_pu_cam_violation: Optional[Dict[str, Any]] = None
        self.first_pu_no_r: Optional[Dict[str, Any]] = None

        self.oob_frames = 0
        self.nan_inf_frames = 0
        self.first_nan_inf: Optional[Dict[str, Any]] = None
        self.cvt_overflow_frames = 0
        self.first_cvt_overflow: Optional[Dict[str, Any]] = None
        self.extreme_float_frames = 0
        self.first_extreme_float: Optional[Dict[str, Any]] = None

        self.max_abs_pos = [0.0, 0.0, 0.0]
        self.max_abs_fvel = 0.0
        self.max_abs_vy = 0.0
        self.max_pos_sample: Optional[Dict[str, Any]] = None
        self.max_spd_sample: Optional[Dict[str, Any]] = None
        self.raw_stick_actions: Dict[str, Dict[str, int]] = {}

    def observe(
        self,
        frame: int,
        pad: Tuple[int, int, int],
        st: Any,
        level_names: Optional[Dict[int, str]] = None,
    ) -> None:
        self.frames += 1
        btn, sx, sy = int(pad[0]), int(pad[1]), int(pad[2])
        cf = int(st.camera_selection_flags)
        cf4 = cf & 4
        lv = int(st.level)
        lv_name = (level_names or {}).get(lv, f"L{lv}")

        if cf4 != self.prev_cf4:
            self.cf4_switches.append({
                "frame": frame,
                "cf4": cf4,
                "level": lv,
                "level_name": lv_name,
                "area": int(st.area),
                "stars": int(st.stars),
            })
            self.prev_cf4 = cf4

        x, y, z = float(st.pos[0]), float(st.pos[1]), float(st.pos[2])
        vx, vy, vz = float(st.vel[0]), float(st.vel[1]), float(st.vel[2])
        fvel = float(st.fvel)

        vals = (x, y, z, vx, vy, vz, fvel)
        if not all(math.isfinite(v) for v in vals):
            self.nan_inf_frames += 1
            if self.first_nan_inf is None:
                self.first_nan_inf = {"frame": frame, "level": lv_name, "pos": [x, y, z], "fvel": fvel}
            return

        ax, ay, az = abs(x), abs(y), abs(z)
        peak_val = max(ax, ay, az, abs(vx), abs(vy), abs(vz), abs(fvel))
        if peak_val >= VR4300_CVT_LIMIT:
            self.cvt_overflow_frames += 1
            if self.first_cvt_overflow is None:
                self.first_cvt_overflow = {
                    "frame": frame, "level": lv_name, "pos": [round(x, 1), round(y, 1), round(z, 1)],
                    "fvel": round(fvel, 1), "peak": peak_val,
                }
        elif peak_val >= EXTREME_FLOAT_WARN:
            self.extreme_float_frames += 1
            if self.first_extreme_float is None:
                self.first_extreme_float = {
                    "frame": frame, "level": lv_name, "pos": [round(x, 1), round(y, 1), round(z, 1)],
                    "fvel": round(fvel, 1), "peak": peak_val,
                }

        if max(ax, az) > max(self.max_abs_pos[0], self.max_abs_pos[2]):
            self.max_pos_sample = {
                "frame": frame, "level": lv_name, "pos": [round(x, 1), round(y, 1), round(z, 1)], "cf": f"{cf:#x}",
            }
        if ax > self.max_abs_pos[0]:
            self.max_abs_pos[0] = ax
        if ay > self.max_abs_pos[1]:
            self.max_abs_pos[1] = ay
        if az > self.max_abs_pos[2]:
            self.max_abs_pos[2] = az
        if abs(fvel) > self.max_abs_fvel:
            self.max_abs_fvel = abs(fvel)
            self.max_spd_sample = {
                "frame": frame, "level": lv_name, "fvel": round(fvel, 1),
                "pos": [round(x, 1), round(y, 1), round(z, 1)], "cf": f"{cf:#x}",
            }
        if abs(vy) > self.max_abs_vy:
            self.max_abs_vy = abs(vy)

        if ax > OOB_THRESHOLD or az > OOB_THRESHOLD:
            self.oob_frames += 1

        if ax > PU_THRESHOLD or az > PU_THRESHOLD:
            self.pu_frames += 1
            self.pu_by_level[lv_name] = self.pu_by_level.get(lv_name, 0) + 1
            mario_sel = bool(cf & 4)
            mario_act = bool(cf & 1)
            r_held = bool(btn & BTN_R)
            if mario_sel:
                self.pu_mario_selected_frames += 1
            else:
                self.pu_fixed_cam_frames += 1
            if mario_act:
                self.pu_mario_active_frames += 1
            if (mario_sel or mario_act) and self.first_pu_cam_violation is None:
                self.first_pu_cam_violation = {
                    "frame": frame, "level": lv_name, "cf": f"{cf:#x}",
                    "pos": [round(x, 1), round(y, 1), round(z, 1)], "r_held": r_held,
                }
            if not r_held:
                self.pu_without_r_frames += 1
                if self.first_pu_no_r is None:
                    self.first_pu_no_r = {
                        "frame": frame, "level": lv_name, "cf": f"{cf:#x}",
                        "pos": [round(x, 1), round(y, 1), round(z, 1)],
                    }

        act = int(st.action)
        if act in RAW_STICK_ACTIONS:
            name = RAW_STICK_ACTIONS[act]
            entry = self.raw_stick_actions.setdefault(
                name, {"frames": 0, "max_axis": 0, "outside_oem_oct85": 0}
            )
            entry["frames"] += 1
            ma = max(abs(sx), abs(sy))
            if ma > entry["max_axis"]:
                entry["max_axis"] = ma
            if _is_outside_oem_octagon(sx, sy):
                entry["outside_oem_oct85"] += 1

    def fixed_windows(self) -> List[List[int]]:
        """Inclusive [start, end] post-input windows with cf & 4 == 0 after initial camera setup."""
        if not self.cf4_switches:
            return []
        edges = [s["frame"] for s in self.cf4_switches] + [self.frames + 1]
        windows = []
        for idx, (a, b) in enumerate(zip(edges, edges[1:])):
            if self.cf4_switches[idx]["cf4"] == 0 and a <= b - 1:
                windows.append([a, b - 1])
        return windows

    def summarize(self, *, strict: bool = False) -> Dict[str, Any]:
        failures: List[str] = []
        warnings: List[str] = []

        if self.nan_inf_frames:
            failures.append(
                f"non-finite float (NaN/Inf) on {self.nan_inf_frames} frame(s) -> VR4300 FPU crash "
                f"(first: {self.first_nan_inf})"
            )
        if self.cvt_overflow_frames:
            failures.append(
                f"float >= 2^31 (VR4300 trunc.w.s/cvt.w.s Unimplemented Operation crash) on "
                f"{self.cvt_overflow_frames} frame(s) (first: {self.first_cvt_overflow})"
            )
        if self.pu_mario_selected_frames or self.pu_mario_active_frames:
            failures.append(
                f"Mario Cam during Parallel Universe: {self.pu_mario_selected_frames}/{self.pu_frames} PU frames "
                f"had cf&4=4 (Mario selected) and {self.pu_mario_active_frames} had cf&1=1 (Mario active); "
                f"first={self.first_pu_cam_violation}"
            )
        if self.pu_without_r_frames:
            warnings.append(
                f"R_TRIG not held on {self.pu_without_r_frames}/{self.pu_frames} PU frames "
                f"(7310M holds R on 330/330 PU frames; first={self.first_pu_no_r})"
            )
        if self.extreme_float_frames:
            warnings.append(
                f"extreme speed/coord >= {EXTREME_FLOAT_WARN:.0f} on {self.extreme_float_frames} frame(s) "
                f"(safe below 2^31 but verify denormals & RSP Mtx on Ares/N64; first={self.first_extreme_float})"
            )

        if strict and warnings:
            for w in warnings:
                failures.append(f"[strict] {w}")

        return {
            "pass": len(failures) == 0,
            "frames_observed": self.frames,
            "failures": failures,
            "warnings": warnings,
            "camera": {
                "cf4_switches": self.cf4_switches,
                "fixed_windows": self.fixed_windows(),
            },
            "pu": {
                "pu_frames": self.pu_frames,
                "oob_8192_frames": self.oob_frames,
                "by_level": self.pu_by_level,
                "fixed_cam_frames": self.pu_fixed_cam_frames,
                "mario_selected_frames": self.pu_mario_selected_frames,
                "mario_active_frames": self.pu_mario_active_frames,
                "without_r_frames": self.pu_without_r_frames,
                "first_cam_violation": self.first_pu_cam_violation,
                "first_no_r": self.first_pu_no_r,
            },
            "fpu": {
                "nan_inf_frames": self.nan_inf_frames,
                "cvt_overflow_2p31_frames": self.cvt_overflow_frames,
                "extreme_1e7_frames": self.extreme_float_frames,
                "max_abs_pos": [round(v, 1) for v in self.max_abs_pos],
                "max_abs_fvel": round(self.max_abs_fvel, 1),
                "max_abs_vy": round(self.max_abs_vy, 1),
                "max_pos_sample": self.max_pos_sample,
                "max_spd_sample": self.max_spd_sample,
            },
            "raw_stick_actions": self.raw_stick_actions,
        }


def run_7310m_parity(candidate_path: Path, reference_path: Path, *, exact_windows: bool = False) -> Dict[str, Any]:
    """Reuse fixed_cam_audit.py for strict US 120-star camera parity against TASVideos 7310M."""
    import fixed_cam_audit

    raw = fixed_cam_audit.audit(reference_path, candidate_path, exact_windows=exact_windows)
    return {
        "pass": bool(raw["pass"]),
        "reference": str(reference_path),
        "checks": raw["checks"],
        "fixed_frames": raw["fixed_frames"],
        "matched_fixed_frames": raw["matched_fixed_frames"],
        "matched_fixed_visits": raw["matched_fixed_visits"],
        "total_fixed_visits": len(raw["fixed_visits"]),
        "matched_fixed_stars": raw["matched_fixed_stars"],
        "total_fixed_stars": len(raw["fixed_stars"]),
        "mismatched_visits": raw["mismatched_visits"],
        "mismatched_stars": raw["mismatched_stars"],
        "identical_absolute_windows": raw["identical_absolute_windows"],
    }


def combine_reports(
    static_res: Dict[str, Any],
    replay_res: Optional[Dict[str, Any]],
    *,
    fixed_cam_res: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    failures = list(static_res["failures"])
    warnings = list(static_res["warnings"])
    checks: Dict[str, bool] = {
        "header_and_protocol": bool(static_res["pass"]),
    }
    if replay_res is not None:
        failures.extend(replay_res["failures"])
        warnings.extend(replay_res["warnings"])
        checks["pu_fixed_cam"] = (
            replay_res["pu"]["mario_selected_frames"] == 0 and replay_res["pu"]["mario_active_frames"] == 0
        )
        checks["vr4300_fpu"] = (
            replay_res["fpu"]["nan_inf_frames"] == 0 and replay_res["fpu"]["cvt_overflow_2p31_frames"] == 0
        )
        checks["replay"] = bool(replay_res["pass"])
    if fixed_cam_res is not None:
        checks["fixed_cam_7310m"] = bool(fixed_cam_res["pass"])
        if not fixed_cam_res["pass"]:
            failures.append(
                f"7310M Fixed-Cam parity failed: matched {fixed_cam_res['matched_fixed_frames']}/"
                f"{fixed_cam_res['fixed_frames']} fixed frames, mismatched_visits={fixed_cam_res['mismatched_visits']}"
            )
    ok = all(checks.values()) and len(failures) == 0
    return {
        "pass": ok,
        "rom": static_res["rom"],
        "checks": checks,
        "failures": failures,
        "warnings": warnings,
        "static": static_res,
        "replay": replay_res,
        "fixed_cam_7310m": fixed_cam_res,
        "hardware_note": (
            "Deterministic software checks only; physical N64 hardware verification (TASBot/N64Replay + "
            "blank EEPROM) and cycle-accurate Ares (vis_ares) remain required for full RDP/lag sync."
        ),
    }


def format_report(report: Dict[str, Any]) -> List[str]:
    st = report["static"]
    hdr = st["header"]
    proto = st["protocol"]
    stk = st["stick"]
    lines = [
        f"CONSOLE header: rom={st['rom'].upper()} v{hdr['version']} start_type={hdr['start_type']} "
        f"nctrl={hdr['controllers']} cflags={hdr['controller_flags']} fps={hdr['fps']} "
        f"crc1={hdr['crc1']} samples={hdr['input_samples']} boot_polls={hdr['boot_polls']}",
        f"CONSOLE protocol: U+D={proto['dpad_up_down_frames']} L+R={proto['dpad_left_right_frames']} "
        f"L+R+START={proto['l_r_start_frames']} reserved={proto['reserved_rst_frames']} "
        f"start_presses={proto['start_presses']} L={proto['l_trig_frames']} dpad={proto['dpad_frames']}",
        f"CONSOLE stick: max=({stk['max_abs_x']},{stk['max_abs_y']}) hypot={stk['max_hypot']} "
        f"outside_oem_oct85={stk['outside_oem_oct85_frames']} ({stk['outside_oem_oct85_pct']}%) "
        f"(+-127)={stk['corner_127_frames']} (-128)={stk['neg128_frames']}",
    ]
    rep = report.get("replay")
    if rep is not None:
        pu = rep["pu"]
        fpu = rep["fpu"]
        lines.append(
            f"CONSOLE pu/cam: pu_frames={pu['pu_frames']} fixed={pu['fixed_cam_frames']} "
            f"mario_sel={pu['mario_selected_frames']} mario_act={pu['mario_active_frames']} "
            f"no_R={pu['without_r_frames']} fixed_windows={rep['camera']['fixed_windows']}"
        )
        lines.append(
            f"CONSOLE fpu: nan_inf={fpu['nan_inf_frames']} cvt_2p31={fpu['cvt_overflow_2p31_frames']} "
            f"extreme_1e7={fpu['extreme_1e7_frames']} max_pos={fpu['max_abs_pos']} max_fvel={fpu['max_abs_fvel']}"
        )
    fc = report.get("fixed_cam_7310m")
    if fc is not None:
        lines.append(
            f"CONSOLE 7310m: {'PASS' if fc['pass'] else 'FAIL'} "
            f"fixed_frames={fc['matched_fixed_frames']}/{fc['fixed_frames']} "
            f"visits={fc['matched_fixed_visits']}/{fc['total_fixed_visits']} "
            f"stars={fc['matched_fixed_stars']}/{fc['total_fixed_stars']} "
            f"exact_windows={fc['identical_absolute_windows']}"
        )
    for w in report["warnings"]:
        lines.append(f"  WARN  {w}")
    for f in report["failures"]:
        lines.append(f"  FAIL  {f}")
    lines.append(f"CONSOLE RESULT {'PASS' if report['pass'] else 'FAIL'}")
    return lines
