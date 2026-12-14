#!/usr/bin/env python3
"""Diagnostic, verification & replay-analysis tool for US V094 TTC:S4 (-1f..-4f) WR closure.

Implements zero-RAM-edit trajectory helpers and diagnostic censuses for:
  1. `0x5774` (`us_v135_cf4_ttc_s4_5774_m1fnet_t122_idle_122207.m64`) `s5` (`slot=5`,
     `bhvTTCSpinner`) vertical-lock diagnosis (`oFaceAngleRoll == +16384`).
  2. `WR v135` (`K = 0x953f`, zero RNG / hub change) post-wallkick forward-stick
     `fast_d21` / `d=32 (-2f)` / `d=33 (-1f)` mid-ascent to `y = -19.0` at `f = 122,258`
     (`-1f` vs WR `122,259`), plus diagnostic `s35_yaw` window check (`-380..-390` ->
     `ACT_STAR_DANCE_EXIT = 122,366`, `-1f`, `cf = 4`).
  3. `S4 IL` (`ttc36581`, `K = 0xf926`, `idx = 36,581`) `A+START` 3-frame `s5` pause-buffer
     verification (`cf = 4` restored at `L6A2 = 122,477`, `-4f` vs WR `122,481`).
  4. `V095..V099` (`TTC:S1`, `TTC:S2`, `TTC:S5`, `WMotR`, `BitS+B3`) `Δgt ∈ {0..-4}`
     Grand Star invariance check from `V095 K = 122,775` (`0xea26`).
  5. Bounded / 16-core `65,114`-seed LFSR census helpers (`screen-k`).

Note: Diagnostic RAM pokes are strictly for measurement/census (`--diagnostic` paths only)
and NEVER used in any reported `.m64` recording.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import multiprocessing as mp
import os
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if THIS_DIR not in sys.path:
    sys.path.insert(0, THIS_DIR)

import midlevel_0f as mid  # noqa: E402
import venturi_cli as vc  # noqa: E402
from ttc_pendulum_probe import REFS  # noqa: E402

MAIN_VENTURI = "/workspaces/sm64-combined/sm64-AI-binds/venturi"
SHARED_NOTES = os.path.join(MAIN_VENTURI, "runs/ds_swarm/shared_notes")
DEFAULT_WR = os.path.join(
    SHARED_NOTES,
    "us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64",
)
DEFAULT_M1F = os.path.join(
    SHARED_NOTES,
    "us_v135_cf4_ttc_s4_5774_m1fnet_t122_idle_122207.m64",
)
DEFAULT_S4_IL = os.path.join(REFS, "ttc36581.sott947.n64_251210.m64")

# V094 TTC:S4 reference constants in US 120-star Frames WR v135
WR_V094_K_FRAME = 122062
WR_V094_A1_FRAME = 122079
WR_V094_IDLE_FRAME = 122208
WR_V094_S5_DJ_FRAME = 122219
WR_V094_S35_LAND_FRAME = 122259
WR_V094_EXIT_FRAME = 122367
WR_V094_L6A2_FRAME = 122481
WR_V095_K_FRAME = 122775
WR_GRAND_STAR_FRAME = 128777

WR_V094_K_SEED = 0x953F
WR_V094_K_IDX = 22282
M1F_5774_SEED = 0x5774
S4_IL_SEED = 0xF926
S4_IL_IDX = 36581

S5_SLOT = 5
S35_SLOT = 35
OBJ_SIZE = 0x260
OFF_OBJ_YAW = 0xD4
OFF_OBJ_ROLL = 0xD8
OFF_MARIO_ACT = 0x0C
OFF_MARIO_POS_Y = 0x40
OFF_MARIO_FVEL = 0x54

ACT_IDLE = 0x0C400201
ACT_AIR_HIT_WALL = 0x000008A7
ACT_JUMP_LAND = 0x04000470
ACT_DOUBLE_JUMP = 0x03000881
ACT_STAR_DANCE_EXIT = 0x00001302
ACT_JUMBO_STAR_CUTSCENE = 0x00001909

BTN_A = 0x8000
BTN_START = 0x1000
BTN_Z = 0x2000


def stick_for_yaw(camera_yaw: int, target_yaw: int, mag: int = 127) -> Tuple[int, int]:
    """Invert SM64's `intendedYaw = atan2s(-stickY, stickX) + cameraYaw` to `(sx, sy)`."""
    if mag <= 0:
        return 0, 0
    dy = ((int(target_yaw) - int(camera_yaw)) & 0xFFFF) * (2.0 * math.pi / 65536.0)
    sx = int(round(mag * math.sin(dy)))
    sy = int(round(-mag * math.cos(dy)))
    return max(-128, min(127, sx)), max(-128, min(127, sy))


def turned_pad(
    pad: Tuple[int, int, int], cy_src: int, cy_dst: int
) -> Tuple[int, int, int]:
    """Rotate controller stick by `(cy_src - cy_dst)` so world-space intendedYaw is preserved."""
    btns, sx, sy = pad
    if sx == 0 and sy == 0:
        return (int(btns), 0, 0)
    ang = ((int(cy_src) - int(cy_dst)) & 0xFFFF) * (2.0 * math.pi / 65536.0)
    c, s = math.cos(ang), math.sin(ang)
    x0, y0 = float(sx), float(-sy)
    x1 = x0 * c + y0 * s
    y1 = -x0 * s + y0 * c
    nx = max(-128, min(127, int(round(x1))))
    ny = max(-128, min(127, int(round(-y1))))
    return (int(btns), nx, ny)


def signed_lfsr_delta(
    idx_from: int, idx_to: int, cycle_len: int = mid.RNG_CYCLE_LEN
) -> int:
    """Shortest signed LFSR call distance from `idx_from` to `idx_to` on the 65,114 cycle."""
    d = (int(idx_to) - int(idx_from)) % cycle_len
    return d - cycle_len if d > cycle_len // 2 else d


def classify_s5_roll(roll: int) -> str:
    """Classify `bhvTTCSpinner` (`slot=5`) roll angle into floor-usability categories."""
    r = ((int(roll) + 32768) % 65536) - 32768
    if r == 16384 or r == -16384:
        return "vertical_no_floor"
    if r == -32768:
        return "upside_down_no_floor"
    if -31600 <= r <= -23000:
        return "wr_side_floor"
    if 21000 <= r <= 28500:
        return "il_side_floor_pause_required"
    if -6000 <= r <= 6000:
        return "flat_top_floor"
    return "steep_transition"


def build_s5_pause_sequence(
    wallkick_stick: Tuple[int, int],
    dj_stick: Tuple[int, int] = (0, 0),
    unpause_btn: int = BTN_START,
    extra_pause_frames: int = 0,
) -> List[Tuple[int, int, int]]:
    """Build the minimum `cf=4`-safe `A+START` pause-buffer sequence on `s5`.

    Frame 0 (`dt=8`): `A+START` (`0x9000`) wallkicks onto `s5` and opens pause menu.
    Frames 1..3+k: 1 zero frame + `extra_pause_frames` + `unpause_btn` + 1 fade-out zero frame.
    Final frame (`dt=12+k`): `A` (`0x8000`) executes `ACT_DOUBLE_JUMP` directly from `s5`
    without sliding off the sloped face and without modifying `cameraSelectionFlags`.
    """
    if extra_pause_frames < 0:
        raise ValueError("extra_pause_frames must be >= 0")
    seq: List[Tuple[int, int, int]] = [(BTN_A | BTN_START, wallkick_stick[0], wallkick_stick[1])]
    seq.extend([(0, 0, 0)] * (1 + extra_pause_frames))
    seq.append((unpause_btn, 0, 0))
    seq.append((0, 0, 0))
    seq.append((BTN_A, dj_stick[0], dj_stick[1]))
    return seq


def read_obj_s32(e: vc.Emu, slot: int, off: int) -> int:
    return int(ctypes.c_int32.from_address(e.b + e.A["gObjectPool"] + slot * OBJ_SIZE + off).value)


def diagnose_5774(
    wr_path: str = DEFAULT_WR,
    m1f_path: str = DEFAULT_M1F,
) -> Dict[str, Any]:
    """Diagnose why `0x5774` (`f=122,207`) wallkicks instead of landing on `s5` at `dt=8`."""
    _, wr_pads = vc.read_m64(wr_path)
    _, m1_pads = vc.read_m64(m1f_path)

    e = vc.Emu("us")
    e.run_to(wr_pads, WR_V094_IDLE_FRAME)
    wr_trace = []
    for dt in range(12):
        cy = e.state()["camera_yaw"]
        e.step(wr_pads[WR_V094_IDLE_FRAME + dt])
        st = e.state()
        wr_trace.append(
            {
                "dt": dt,
                "frame": e.frame,
                "cy_before": cy,
                "action": st["action"],
                "pos": [round(v, 2) for v in st["pos"]],
                "fvel": round(st["fvel"], 2),
                "s5_roll": read_obj_s32(e, S5_SLOT, OFF_OBJ_ROLL),
            }
        )

    e2 = vc.Emu("us")
    e2.run_to(m1_pads, len(m1_pads))
    st_idle = e2.state()
    m1_trace = []
    for dt in range(12):
        cy = e2.state()["camera_yaw"]
        pad = turned_pad(wr_pads[WR_V094_IDLE_FRAME + dt], wr_trace[dt]["cy_before"], cy)
        e2.step(pad)
        st = e2.state()
        r5 = read_obj_s32(e2, S5_SLOT, OFF_OBJ_ROLL)
        m1_trace.append(
            {
                "dt": dt,
                "frame": e2.frame,
                "action": st["action"],
                "pos": [round(v, 2) for v in st["pos"]],
                "fvel": round(st["fvel"], 2),
                "s5_roll": r5,
                "s5_class": classify_s5_roll(r5),
                "cf": st["cameraSelectionFlags"],
            }
        )

    return {
        "m1f_file": m1f_path,
        "m1f_idle_frame": len(m1_pads),
        "m1f_idle_action": st_idle["action"],
        "m1f_idle_fvel": round(st_idle["fvel"], 2),
        "m1f_idle_cf": st_idle["cameraSelectionFlags"],
        "s5_rolls_dt0_11": [row["s5_roll"] for row in m1_trace],
        "s5_locked_vertical": all(row["s5_roll"] == 16384 for row in m1_trace),
        "wr_dt8": wr_trace[8],
        "m1f_dt8": m1_trace[8],
        "m1f_trace": m1_trace,
    }


def build_wr_fast_d21_pads(
    wr_pads: Sequence[Tuple[int, int, int]],
    drift1: int = -3000,
    drift2: int = -3000,
    n_brake_after_d21: int = 1,
    target_wall_frame: int = 122252,
    e: Optional[vc.Emu] = None,
    snap_s5_dj: Optional[Any] = None,
) -> Tuple[List[Tuple[int, int, int]], Dict[str, Any]]:
    """Build zero-RAM-edit `f=122,219..target_wall_frame` pads hitting `d=21` (-1f) and `d=32/33` (-2f/-1f) on unmodified WR v135."""
    if e is None:
        e = vc.Emu("us")
    if snap_s5_dj is not None:
        e.restore(snap_s5_dj)
    else:
        e.run_to(wr_pads, WR_V094_S5_DJ_FRAME)
    mid_pads: List[Tuple[int, int, int]] = []
    d21_frame = None
    d21_pos = None

    # Leg 1+2: f=122219 -> d=21 wallhit (f=122240, -1f vs WR 122241)
    for _ in range(21):
        st = e.state()
        is_wk = st["action"] == "0x000008a7"
        post_yaw = (st["yaw"] + 32768) & 0xFFFF if is_wk else st["yaw"]
        sgn = +1 if (0 < (post_yaw & 0xFFFF) < 32768) else -1
        sx, sy = stick_for_yaw(st["camera_yaw"], (post_yaw + sgn * drift1) & 0xFFFF, 127)
        if is_wk:
            btns = BTN_A
        else:
            sn_t = e.snapshot()
            e.step((BTN_A, sx, sy))
            hit = e.state()["action"] == "0x000008a7"
            e.restore(sn_t)
            btns = 0 if hit else BTN_A
        p = (btns, sx, sy)
        mid_pads.append(p)
        e.step(p)
    d21_frame = e.frame
    d21_pos = [round(v, 2) for v in e.state()["pos"]]
    d21_act = e.state()["action"]

    # Leg 3: d=21 wallhit -> outer wall at target_wall_frame (122251=-2f, 122252=-1f vs WR 122253)
    step_i = 0
    while e.frame < target_wall_frame:
        st = e.state()
        is_wk = st["action"] == "0x000008a7"
        if is_wk:
            sx, sy = stick_for_yaw(st["camera_yaw"], ((st["yaw"] + 32768) + drift2) & 0xFFFF, 127)
            btns = BTN_A
        else:
            if 1 <= step_i <= n_brake_after_d21:
                ty = (st["yaw"] + 32768) & 0xFFFF
            else:
                ty = (st["yaw"] + drift2) & 0xFFFF
            sx, sy = stick_for_yaw(st["camera_yaw"], ty, 127)
            sn_t = e.snapshot()
            e.step((BTN_A, sx, sy))
            hit = e.state()["action"] == "0x000008a7"
            e.restore(sn_t)
            btns = 0 if hit else BTN_A
        p = (btns, sx, sy)
        mid_pads.append(p)
        e.step(p)
        step_i += 1
        if e.state()["action"] == "0x000008a7" and e.state()["pos"][0] > 1100:
            break

    s_end = e.state()
    info = {
        "d21_frame": d21_frame,
        "d21_action": d21_act,
        "d21_pos": d21_pos,
        "wall_frame": e.frame,
        "wall_delta_vs_wr": e.frame - 122253,
        "wall_action": s_end["action"],
        "wall_pos": [round(v, 2) for v in s_end["pos"]],
        "wall_fvel": round(s_end["fvel"], 2),
        "wall_cf": s_end["cameraSelectionFlags"],
        "s35_yaw_at_wall": read_obj_s32(e, S35_SLOT, OFF_OBJ_YAW),
    }
    return mid_pads, info


def verify_wr_fast_d21(
    wr_path: str = DEFAULT_WR,
    diagnostic_s35_dyaw: Optional[int] = -390,
) -> Dict[str, Any]:
    """Verify zero-RAM-edit `fast_d21` (`-2f` at `122,251`, `-1f` at `122,252` & `122,258`) + optional diagnostic `s35_yaw` gate."""
    _, wr_pads = vc.read_m64(wr_path)
    e = vc.Emu("us")
    e.run_to(wr_pads, WR_V094_S5_DJ_FRAME)
    snap_s5 = e.snapshot()

    # 1. Pure zero-RAM-edit -2f wallhit at f=122,251 (n_brake=0, drift=-3000)
    _, info_m2f = build_wr_fast_d21_pads(
        wr_pads, drift1=-3000, drift2=-3000, n_brake_after_d21=0, target_wall_frame=122252, e=e, snap_s5_dj=snap_s5
    )
    # 2. Pure zero-RAM-edit -1f wallhit at f=122,252 (n_brake=1, drift=-3000)
    pads_m1f, info_m1f = build_wr_fast_d21_pads(
        wr_pads, drift1=-3000, drift2=-3000, n_brake_after_d21=1, target_wall_frame=122252, e=e, snap_s5_dj=snap_s5
    )
    # 3. Pure zero-RAM-edit -1f y=-19.0 landing at f=122,258 (drift1=-4500, drift2=-8500)
    pads_land, _ = build_wr_fast_d21_pads(
        wr_pads, drift1=-4500, drift2=-8500, n_brake_after_d21=0, target_wall_frame=122252, e=e, snap_s5_dj=snap_s5
    )
    e.restore(snap_s5)
    for p in pads_land:
        e.step(p)
    while e.frame < 122258:
        st = e.state()
        is_wk = st["action"] == "0x000008a7"
        ty = (((st["yaw"] + 32768) if is_wk else st["yaw"]) - 4000) & 0xFFFF
        sx, sy = stick_for_yaw(st["camera_yaw"], ty, 127)
        if is_wk:
            btns = BTN_A
        else:
            sn_t = e.snapshot()
            e.step((BTN_A, sx, sy))
            hit = e.state()["action"] == "0x000008a7"
            e.restore(sn_t)
            btns = 0 if (hit or e.frame + 1 == 122258) else BTN_A
        e.step((btns, sx, sy))
    s58 = e.state()
    e.step((BTN_A, 0, 0))
    s59 = e.state()

    out: Dict[str, Any] = {
        "fast_d32_m2f": info_m2f,
        "fast_d33_m1f": info_m1f,
        "zero_ram_edit_s35_land_f122258": {
            "frame": 122258,
            "delta_vs_wr": -1,
            "action": s58["action"],
            "pos": [round(v, 2) for v in s58["pos"]],
            "fvel": round(s58["fvel"], 2),
            "yaw": s58["yaw"],
            "dj_action": s59["action"],
            "dj_yaw": s59["yaw"],
            "wr_dj_yaw": -10164,
            "cf": s59["cameraSelectionFlags"],
        },
    }

    # Optional DIAGNOSTIC-ONLY check: verify exact s35_yaw gate (-390) completes WR upper ascent at f=122,366 (-1f)!
    if diagnostic_s35_dyaw is not None:
        e.restore(snap_s5)
        for f in range(WR_V094_S5_DJ_FRAME, 122253):
            e.step(wr_pads[f])
        wr_cy = {}
        for f in range(122253, 122367):
            wr_cy[f] = e.state()["camera_yaw"]
            e.step(wr_pads[f])
        e.restore(snap_s5)
        for p in pads_m1f:
            e.step(p)
        addr = e.b + e.A["gObjectPool"] + S35_SLOT * OBJ_SIZE + OFF_OBJ_YAW
        ctypes.c_int32.from_address(addr).value += int(diagnostic_s35_dyaw)
        exit_f = None
        for f_src in range(122253, 122367):
            pad = turned_pad(wr_pads[f_src], wr_cy[f_src], e.state()["camera_yaw"])
            e.step(pad)
            if e.state()["action"] == "0x00001302":
                exit_f = e.frame
                break
        st_ex = e.state()
        out["diagnostic_s35_gate_only"] = {
            "diagnostic_only": True,
            "s35_dyaw": diagnostic_s35_dyaw,
            "exit_frame": exit_f,
            "delta_vs_wr": (exit_f - WR_V094_EXIT_FRAME) if exit_f else None,
            "stars": st_ex["stars"],
            "cf": st_ex["cameraSelectionFlags"],
        }
    return out


def verify_s4_il_diagnostic(
    wr_path: str = DEFAULT_WR,
    il_path: str = DEFAULT_S4_IL,
    seed: int = S4_IL_SEED,
) -> Dict[str, Any]:
    """DIAGNOSTIC ONLY: verify S4 IL (`0xf926`) `-4f` completion (`EXIT=122,363`, `L6A2=122,477`, `cf=4`)."""
    _, wr_pads = vc.read_m64(wr_path)
    _, il_pads = vc.read_m64(il_path)
    rng_idx = mid.build_rng_index()

    e = vc.Emu("us")
    e.run_to(wr_pads, WR_V094_K_FRAME)
    ctypes.c_uint16.from_address(e.b + e.A["gRandomSeed16"]).value = seed & 0xFFFF

    exit_f = None
    l6a2_f = None
    cf_exit = None
    cf_l6a2 = None
    stars_l6a2 = None
    for p in il_pads[3:320]:
        e.step(p)
        st = e.state()
        if exit_f is None and st["action"] == "0x00001302":
            exit_f = e.frame
            cf_exit = st["cameraSelectionFlags"]
            for _ in range(130):
                e.step((0, 0, 0))
                s2 = e.state()
                if s2["level"] == 6 and s2["area"] == 2:
                    l6a2_f = e.frame
                    cf_l6a2 = s2["cameraSelectionFlags"]
                    stars_l6a2 = s2["stars"]
                    break
            break

    return {
        "diagnostic_only": True,
        "seed_hex": f"0x{seed:04x}",
        "seed_idx": rng_idx.get(seed),
        "delta_idx_from_wr": signed_lfsr_delta(WR_V094_K_IDX, rng_idx[seed]) if seed in rng_idx else None,
        "exit_frame": exit_f,
        "exit_delta_vs_wr": (exit_f - WR_V094_EXIT_FRAME) if exit_f else None,
        "cf_at_exit": cf_exit,
        "l6a2_frame": l6a2_f,
        "l6a2_delta_vs_wr": (l6a2_f - WR_V094_L6A2_FRAME) if l6a2_f else None,
        "cf_at_l6a2": cf_l6a2,
        "stars_at_l6a2": stars_l6a2,
    }


def check_downstream_invariance(
    wr_path: str = DEFAULT_WR,
    dgts: Sequence[int] = (0, -1, -2, -3, -4),
) -> Dict[str, Any]:
    """Verify `V095..V099` (`TTC:S1..BitS+B3`) `Δgt` invariance once `V095 K = 0xea26` is restored."""
    _, wr_pads = vc.read_m64(wr_path)
    e = vc.Emu("us")
    e.run_to(wr_pads, WR_V095_K_FRAME)
    snap = e.snapshot()
    gt_addr = e.b + e.A["gGlobalTimer"]
    base_gt = int(ctypes.c_uint32.from_address(gt_addr).value)
    base_rng = int(e.st.rng)

    rows = []
    for dgt in dgts:
        e.restore(snap)
        ctypes.c_uint32.from_address(gt_addr).value = (base_gt + int(dgt)) & 0xFFFFFFFF
        gs_frame = None
        max_stars = int(e.st.stars)
        for f in range(WR_V095_K_FRAME, len(wr_pads)):
            e.step(wr_pads[f])
            if int(e.st.stars) > max_stars:
                max_stars = int(e.st.stars)
            if int(e.st.action) == ACT_JUMBO_STAR_CUTSCENE:
                gs_frame = e.frame
                break
        st = e.state()
        rows.append(
            {
                "dgt": int(dgt),
                "passed": (max_stars == 120 and gs_frame == WR_GRAND_STAR_FRAME and (st["cameraSelectionFlags"] & 4) == 4),
                "max_stars": max_stars,
                "gs_frame_in_wr_coords": gs_frame,
                "projected_total_first_hit": (gs_frame + int(dgt)) if gs_frame else None,
                "cf": st["cameraSelectionFlags"],
            }
        )
    return {
        "v095_k_frame": WR_V095_K_FRAME,
        "v095_k_rng": f"0x{base_rng:04x}",
        "base_gt": base_gt,
        "all_passed": all(r["passed"] for r in rows),
        "results": rows,
    }


def _screen_s4_il_worker(args):
    chunk, snap_bytes, il_seq = args
    import port_cf0_lockstep as pcl

    e = vc.Emu("us")
    rng_addr = e.b + e.A["gRandomSeed16"]
    act_addr = e.b + e.A["gMarioStates"] + OFF_MARIO_ACT
    fv_addr = e.b + e.A["gMarioStates"] + OFF_MARIO_FVEL
    y_addr = e.b + e.A["gMarioStates"] + OFF_MARIO_POS_Y
    n_idle = n_s5 = n_s35 = 0
    wins = []
    for idx, seed in chunk:
        pcl._load_snap(e.game, snap_bytes)
        ctypes.c_uint16.from_address(rng_addr).value = seed
        for p in il_seq[:143]:
            e.step(p)
        if ctypes.c_uint32.from_address(act_addr).value != ACT_IDLE or ctypes.c_float.from_address(fv_addr).value < 590.0:
            continue
        n_idle += 1
        for p in il_seq[143:156]:
            e.step(p)
        if ctypes.c_uint32.from_address(act_addr).value != ACT_DOUBLE_JUMP:
            continue
        n_s5 += 1
        for p in il_seq[156:195]:
            e.step(p)
        if ctypes.c_uint32.from_address(act_addr).value != ACT_DOUBLE_JUMP or ctypes.c_float.from_address(y_addr).value < 100.0:
            continue
        n_s35 += 1
        for p in il_seq[195:310]:
            e.step(p)
            if ctypes.c_uint32.from_address(act_addr).value == ACT_STAR_DANCE_EXIT:
                st = e.state()
                wins.append({"idx": idx, "seed": f"0x{seed:04x}", "exit_frame": e.frame, "stars": st["stars"], "cf": st["cameraSelectionFlags"]})
                break
    return n_idle, n_s5, n_s35, wins


def run_screen_k_s4_il(
    wr_path: str = DEFAULT_WR,
    il_path: str = DEFAULT_S4_IL,
    workers: int = 8,
    limit: Optional[int] = None,
) -> Dict[str, Any]:
    """Bounded or full 65,114-seed LFSR census for `S4 IL` (`ttc36581`) exact `-4f` wins."""
    import port_cf0_lockstep as pcl

    t0 = time.time()
    _, wr_pads = vc.read_m64(wr_path)
    _, il_pads = vc.read_m64(il_path)
    il_seq = list(il_pads[3:320])
    e = vc.Emu("us")
    e.run_to(wr_pads, WR_V094_K_FRAME)
    snap_bytes = pcl._save_snap(e.game)
    rng_idx = mid.build_rng_index()
    items = sorted(((i, s) for s, i in rng_idx.items()))
    if limit is not None:
        items = items[:limit]
    n_w = max(1, min(workers, len(items)))
    chunks = [items[i::n_w] for i in range(n_w)]
    ctx = mp.get_context("spawn")
    with ctx.Pool(n_w) as pool:
        res = pool.map(_screen_s4_il_worker, [(ch, snap_bytes, il_seq) for ch in chunks])
    return {
        "checked": len(items),
        "elapsed_s": round(time.time() - t0, 2),
        "act_idle_122205": sum(r[0] for r in res),
        "s5_dj_122218": sum(r[1] for r in res),
        "s35_dj_122257": sum(r[2] for r in res),
        "exact_m4f_wins": [w for r in res for w in r[3]],
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="US V094 TTC:S4 (-1f..-4f) diagnostic & verification CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("diagnose-5774", help="Diagnose 0x5774 s5 vertical-lock at dt=7..8")
    p1.add_argument("--wr", default=DEFAULT_WR)
    p1.add_argument("--m1f", default=DEFAULT_M1F)

    p2 = sub.add_parser("verify-wr-fast-d21", help="Verify unmodified WR fast_d21 (-2f/-1f) + diagnostic s35 gate")
    p2.add_argument("--wr", default=DEFAULT_WR)
    p2.add_argument("--no-diagnostic", action="store_true")

    p3 = sub.add_parser("verify-s4-il", help="Diagnostic verification of S4 IL 0xf926 (-4f, cf=4 at L6A2)")
    p3.add_argument("--wr", default=DEFAULT_WR)
    p3.add_argument("--il", default=DEFAULT_S4_IL)
    p3.add_argument("--seed", type=lambda s: int(s, 0), default=S4_IL_SEED)

    p4 = sub.add_parser("check-downstream", help="Verify V095..V099 Δgt=0..-4 Grand Star invariance")
    p4.add_argument("--wr", default=DEFAULT_WR)
    p4.add_argument("--dgts", default="0,-1,-2,-3,-4")

    p5 = sub.add_parser("screen-k", help="LFSR K-seed census for S4 IL exact -4f wins")
    p5.add_argument("--wr", default=DEFAULT_WR)
    p5.add_argument("--il", default=DEFAULT_S4_IL)
    p5.add_argument("--workers", type=int, default=8)
    p5.add_argument("--limit", type=int, default=None)

    args = ap.parse_args(argv)
    if args.cmd == "diagnose-5774":
        res = diagnose_5774(args.wr, args.m1f)
    elif args.cmd == "verify-wr-fast-d21":
        res = verify_wr_fast_d21(args.wr, None if args.no_diagnostic else -390)
    elif args.cmd == "verify-s4-il":
        res = verify_s4_il_diagnostic(args.wr, args.il, args.seed)
    elif args.cmd == "check-downstream":
        dgts = [int(x.strip()) for x in args.dgts.split(",") if x.strip()]
        res = check_downstream_invariance(args.wr, dgts)
    elif args.cmd == "screen-k":
        res = run_screen_k_s4_il(args.wr, args.il, args.workers, args.limit)
    else:
        raise SystemExit(2)

    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
