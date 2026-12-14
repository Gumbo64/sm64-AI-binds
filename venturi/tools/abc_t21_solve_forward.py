#!/usr/bin/env python3
"""Zero-reference, zero-RAM-edit, 0-A-press closed-loop forward solver for:
- Trial 20C: Light-hold Chuckya 130 -> east-edge ACT_AIR_THROW -> grab-escape through Y=8022 wall -> Y=7322 Arena
- Trial 21:  Heave-Ho 129 lure -> dive+rollout fling (ACT_THROWN_BACKWARD) -> Ascent21 (Y=8612, clear of poison 1-Ups 145/146)
"""

from __future__ import annotations

import math
import struct
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(TOOLS_DIR / "jp_port"))

import abc_t18_backward_shoot as bs
import abc_t18_inspect as ins
import abc_t18_solve_forward as sf
import abc_t20_inspect as ins20
import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

OUT_T21_M64 = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t21_0xa.m64")
POISON_A21 = [(-6344.0, 8612.0, 1301.0), (-7944.0, 8612.0, 1301.0)]


def ang_diff(a: int, b: int) -> int:
    d = (a - b) & 0xFFFF
    return d if d < 32768 else 65536 - d


def solve_t20c_wall_bypass(
    gen: SM64GameGenerator,
    g,
    base_snap,
    f_start: int,
    z_turn: float = 5960.0,
    n_push: int = 5,
    push_mag: int = 44,
    punch_yaw_dx: float = 1.0,
    punch_yaw_dz: float = 0.24,
    esc_yaw: int = 32768,
    side_x: float = 0.24,
    verbose: bool = True,
) -> tuple[bool, list[tuple[int, int, int]], dict]:
    jc.restore_mutable(gen, g, base_snap)
    new_pads: list[tuple[int, int, int]] = []

    def step(pad: GamePad):
        assert (pad.button & jc.A_BTN) == 0, "FORBIDDEN A PRESS!"
        g.step_game(pad)
        new_pads.append((pad.button, pad.stick_x, pad.stick_y))
        return ins.read_mario_ext(g)

    m = ins.read_mario_ext(g)
    phase = "DETOUR_SW"
    push_done = 0
    pause_stage = 0
    threw_air = False
    grab_pulse_count = 0
    prev_stick_high = False

    for t in range(520):
        f = f_start + t
        x, y, z = m["pos"]
        c = ins.read_obj(g, 130)
        if y < 6500.0:
            if verbose:
                print(f"  [20C] FAIL fell at f{f} phase={phase} M=({x:.1f},{y:.1f},{z:.1f}) a={m['act']:#x}")
            return False, new_pads, {"reason": "fell", "phase": phase, "f": f}

        # Check Arena landing!
        if z < 4501.0 and m["floor_h"] == 7322.0 and abs(y - 7322.0) < 0.5 and m["act"] not in (0x00020370,):
            if verbose:
                print(f"  [20C] f{f} *** ARENA REACHED (Y=7322, Z<4501)!! *** M=({x:.1f},{y:.1f},{z:.1f}) a={m['act']:#x} hp={m['health']}")
            return True, new_pads, {"end_frame": f, "pos": m["pos"], "act": hex(m["act"])}

        if phase == "DETOUR_SW":
            if m["act"] == 0x00020463:
                m = step(GamePad(0, 0, 0))
                continue
            # Proven clean arc: WP1 (-7050, 5710) -> WP2 (-7430, 5780) -> north to z_turn braking before Z=6001!
            if x > -7295.0 and z > 5765.0:
                tx, tz = -7050.0, 5710.0
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], tx - x, tz - z, 127)
                m = step(GamePad(0, sx, sy))
                continue
            if x > -7395.0 and z < 5830.0:
                tx, tz = -7430.0, 5780.0
                dx_s, dz_s = tx - x, tz - z
                d = math.hypot(dx_s, dz_s)
                if d < (m["fvel"] * m["fvel"]) / 4.0 + 14.0 and m["fvel"] > 4.0:
                    m = step(GamePad(0, 0, 0))
                else:
                    mag = 55 if d < 100.0 else 127
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx_s, dz_s, mag)
                    m = step(GamePad(0, sx, sy))
                continue
            if z < z_turn:
                tx, tz = -7448.0, 5992.0
                dx_to, dz_to = tx - x, tz - z
                d_to = math.hypot(dx_to, dz_to)
                if d_to < (m["fvel"] * (m["fvel"] + 1.0)) / 2.0 + 4.0 and m["fvel"] > 1.5:
                    m = step(GamePad(0, 0, 0))
                else:
                    mag = 36 if d_to < 50.0 else (60 if d_to < 100.0 else 100)
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx_to, dz_to, mag)
                    m = step(GamePad(0, sx, sy))
                continue
            if m["act"] not in (0x0C400201, 0x0C400205):
                m = step(GamePad(0, 0, 0))
                continue
            phase = "LINEUP_ENE"
            continue

        if phase == "LINEUP_ENE":
            if push_done < n_push:
                push_done += 1
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], punch_yaw_dx, punch_yaw_dz, push_mag)
                m = step(GamePad(0, sx, sy))
                continue
            if m["act"] not in (0x0C400201, 0x0C400205):
                m = step(GamePad(0, 0, 0))
                continue
            if verbose:
                print(f"  [20C] f{f} LINED UP: M=({x:.1f},{z:.1f}) yaw={m['yaw']} C=({c['pos'][0]:.1f},{c['pos'][2]:.1f}) cact={c['act']} ctmr={c['timer']}")
            phase = "LIGHT_PICKUP"
            continue

        if phase == "LIGHT_PICKUP":
            if m["held_slot"] == 130 and m["floor_h"] == 7322.0 and m["act"] in (0x00000385, 0x00000442, 0x00000207):
                if verbose:
                    print(f"  [20C] f{f} *** LIGHT-HELD CHUCKYA ON Y=7322!! *** act={m['act']:#x} M=({x:.1f},{y:.1f},{z:.1f})")
                phase = "CARRY_TO_WALL"
                continue
            if c is None:
                return False, new_pads, {"reason": "c130_gone", "f": f}
            if pause_stage == 0:
                pause_stage = 1
                m = step(GamePad(jc.B_BTN | jc.START_BTN, 0, 0))
                continue
            if m["play_mode"] == 2:
                if pause_stage == 1:
                    pause_stage = 2
                    m = step(GamePad(0, 0, 0))
                else:
                    pause_stage = 3
                    m = step(GamePad(jc.START_BTN, 0, 0))
                continue
            if m["held_slot"] == 130:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.0, -1.0, 127)
                m = step(GamePad(0, sx, sy))
                continue
            btn = jc.B_BTN if m["act"] in (0x00800380, 0x0100088C) else 0
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.0, -1.0, 127) if btn == 0 else (0, 0)
            m = step(GamePad(btn, sx, sy))
            continue

        if phase == "CARRY_TO_WALL":
            if m["act"] == 0x00020370:
                if verbose:
                    print(f"  [20C] f{f} GRABBED BY CHUCKYA! M=({x:.1f},{y:.1f},{z:.1f}) C=({c['pos'][0]:.1f},{c['pos'][1]:.1f},{c['pos'][2]:.1f}) cyaw={c['myaw']}")
                phase = "GRAB_THROUGH_WALL"
                continue
            if m["held_slot"] != 130:
                if threw_air:
                    m = step(GamePad(0, 0, 0))
                    continue
                if verbose:
                    print(f"  [20C] Lost Chuckya at f{f} act={m['act']:#x} M=({x:.1f},{y:.1f},{z:.1f})")
                return False, new_pads, {"reason": "lost_chuckya", "f": f}
            if m["act"] == 0x010008A1:
                threw_air = True
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], side_x, -1.0, 127)
                if verbose:
                    print(f"  [20C] f{f} ACT_AIR_THROW OFF EAST LIP! M=({x:.1f},{y:.1f},{z:.1f}) yaw={m['yaw']} fv={m['fvel']:.1f}")
                m = step(GamePad(jc.B_BTN, sx, sy))
                continue
            if z > 5940.0:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.25, -1.0, 127)
            elif z > 4795.0:
                tx, tz = -6768.0, 4755.0
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], tx - x, tz - z, 127)
            else:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], side_x, -1.0, 127)
            m = step(GamePad(0, sx, sy))
            continue

        if phase == "GRAB_THROUGH_WALL":
            if m["act"] != 0x00020370:
                if m["act"] == 0x010208BD:
                    m = step(GamePad(0, 0, 0))
                else:
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -0.25, -1.0, 127)
                    m = step(GamePad(0, sx, sy))
                continue
            if c and c["act"] == 1 and c["sub"] == 1:
                if grab_pulse_count < 10:
                    if not prev_stick_high:
                        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.0, 127)
                        prev_stick_high = True
                        grab_pulse_count += 1
                        m = step(GamePad(0, sx, sy))
                    else:
                        prev_stick_high = False
                        m = step(GamePad(0, 0, 0))
                else:
                    if prev_stick_high:
                        prev_stick_high = False
                        m = step(GamePad(0, 0, 0))
                    elif c["pos"][1] <= 7330.0 and ang_diff(c["myaw"], esc_yaw) < 1024:
                        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.0, 127)
                        if verbose:
                            print(f"  [20C] f{f} 11TH ESCAPE PULSE! cyaw={c['myaw']} C=({c['pos'][0]:.1f},{c['pos'][1]:.1f},{c['pos'][2]:.1f})")
                        m = step(GamePad(0, sx, sy))
                    else:
                        m = step(GamePad(0, 0, 0))
            else:
                prev_stick_high = False
                m = step(GamePad(0, 0, 0))
            continue

    return False, new_pads, {"reason": "timeout", "phase": phase, "pos": m["pos"]}


HH_HOME = (-7641.0, 7322.0, 3696.0)


def solve_t21_heave_ho_ascent21(
    gen: SM64GameGenerator,
    g,
    arena_snap,
    f_start: int,
    lure_z_goal: float = 1900.0,
    dive_dz: float = 1100.0,
    steer_yaw_target: int = 32768,
    verbose: bool = True,
) -> tuple[bool, list[tuple[int, int, int]], dict]:
    """Closed-loop 0-A-press controller for Trial 21 using the SM64 Heave-Ho 1000u leash-circle
    bang-bang remote-control exploit:
      1. Lure Heave-Ho 129 south of home (-7641, 3696) to Z <= 3150 facing south (~32768).
      2. Move to the EAST 1000u leash boundary (-6641, 3700):
         - dist(M, home) < 1000 => HH turns toward Mario (NE -> yaw decreases -1024/f)
         - dist(M, home) > 1000 => HH turns toward home  (NW -> yaw increases +1024/f)
         Bang-bang toggling across dist=1000 locks HH.yaw ~ 32768 so HH marches straight south
         at 10 u/f all the way to Z <= lure_z_goal while Mario is already poised at Z ~ 3700!
      3. Sprint straight south from Z ~ 3700 -> ACT_DIVE -> ACT_DIVE_SLIDE -> ACT_FORWARD_ROLLOUT
         into Heave-Ho's scoop at Y ~ 7418 -> ACT_THROWN_BACKWARD -> Ascent21 (Y=8612)!
    """
    jc.restore_mutable(gen, g, arena_snap)
    new_pads: list[tuple[int, int, int]] = []

    def step(pad: GamePad):
        assert (pad.button & jc.A_BTN) == 0, "FORBIDDEN A PRESS!"
        g.step_game(pad)
        new_pads.append((pad.button, pad.stick_x, pad.stick_y))
        return ins.read_mario_ext(g)

    m = ins.read_mario_ext(g)
    phase = "INITIAL_LURE"
    prev_b = 0
    flung = False
    max_y = 7322.0
    hh_min_z = 9999.0

    for t in range(900):
        f = f_start + t
        x, y, z = m["pos"]
        max_y = max(max_y, y)
        hh = ins.read_obj(g, 129)
        if hh is None:
            return False, new_pads, {"reason": "hh_gone", "f": f}
        hx, hy, hz = hh["pos"]
        hh_min_z = min(hh_min_z, hz)

        # Guard poison 1-Ups on Ascent21 (slots 145, 146 at (-6344/-7944, 8612, 1301))
        for px, py, pz in POISON_A21:
            if abs(y - py) < 120.0 and math.hypot(x - px, z - pz) < 75.0:
                if verbose:
                    print(f"  [T21] ABORT near poison 1-Up ({px},{pz}) at f{f} M=({x:.1f},{y:.1f},{z:.1f})")
                return False, new_pads, {"reason": "poison_1up", "f": f}

        if y < 6500.0:
            if verbose:
                print(f"  [T21] FAIL fell at f{f} phase={phase} M=({x:.1f},{y:.1f},{z:.1f})")
            return False, new_pads, {"reason": "fell", "phase": phase, "f": f}

        # Check Ascent21 grounded landing!
        if z <= 1301.0 and m["floor_h"] == 8612.0 and abs(y - 8612.0) < 0.5 and m["act"] in (
            0x0C400201, 0x0C400205, 0x04000440, 0x00020463, 0x00020462, 0x00020460, 0x00020461,
        ):
            if verbose:
                print(f"  [T21] f{f} *** LANDED ON ASCENT21 (Y=8612.0)!! *** M=({x:.1f},{y:.1f},{z:.1f}) act={m['act']:#x} hp={m['health']} max_y={max_y:.1f}")
            return True, new_pads, {"end_frame": f, "pos": m["pos"], "max_y": max_y, "act": hex(m["act"])}

        if m["act"] == 0x010208BE:  # ACT_THROWN_BACKWARD!
            if not flung and verbose:
                print(f"  [T21] f{f} FLUNG BY HEAVE-HO 129!! M=({x:.1f},{y:.1f},{z:.1f}) vy={m['vel'][1]:.1f} fv={m['fvel']:.1f} HH=({hx:.1f},{hz:.1f})")
            flung = True
            prev_b = 0
            m = step(GamePad(0, 0, 0))
            continue

        if flung:
            if m["floor_h"] == 7322.0 and abs(y - 7322.0) < 0.5 and y < 7400.0:
                if verbose:
                    print(f"  [T21] f{f} Fling missed Ascent21 (max_y={max_y:.1f}, landed M=({x:.1f},{y:.1f},{z:.1f}))")
                return False, new_pads, {"reason": "fling_miss", "max_y": max_y, "pos": m["pos"]}
            prev_b = 0
            m = step(GamePad(0, 0, 0))
            continue

        if phase == "INITIAL_LURE":
            if m["act"] == 0x00020463:
                prev_b = 0
                m = step(GamePad(0, 0, 0))
                continue
            # Lure HH south-southwest of home so HH.yaw is in [34000, 44000] (slightly west of south, safe side of antipode!)
            # Stand at (-7520, 2750) [dist to (-7641, 3696) = hypot(121, -946) = 953 < 1000!]
            if hz <= 3160.0 and 33000 <= hh["myaw"] <= 46000:
                if verbose:
                    print(f"  [T21] f{f} HH primed south! HH=({hx:.1f},{hz:.1f}) yaw={hh['myaw']} a={hh['act']} tmr={hh['timer']}")
                phase = "GOTO_LEASH_CIRCLE"
                continue
            tx, tz = -7460.0, 2760.0
            d = math.hypot(tx - x, tz - z)
            if d < 25.0:
                m = step(GamePad(0, 0, 0))
            else:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], tx - x, tz - z, 127)
                m = step(GamePad(0, sx, sy))
            continue

        if phase == "GOTO_LEASH_CIRCLE":
            # Sprint to EAST side OUTSIDE 1000u circle (-6630, 3765) [d_home = 1013 > 1000]
            tx, tz = -6630.0, 3765.0
            d = math.hypot(tx - x, tz - z)
            if d <= 20.0 and m["fvel"] < 6.0:
                if verbose:
                    print(f"  [T21] f{f} ON LEASH CIRCLE! M=({x:.1f},{z:.1f}) d_home={math.hypot(x-HH_HOME[0], z-HH_HOME[2]):.1f} HH=({hx:.1f},{hz:.1f}) yaw={hh['myaw']}")
                phase = "REMOTE_STEER_SOUTH"
                continue
            if d < (m["fvel"] * (m["fvel"] + 1.0)) / 2.0 + 10.0 and m["fvel"] > 3.0:
                m = step(GamePad(0, 0, 0))
            else:
                mag = 40 if d < 60.0 else 127
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], tx - x, tz - z, mag)
                m = step(GamePad(0, sx, sy))
            continue

        if phase == "REMOTE_STEER_SOUTH":
            if hz <= lure_z_goal:
                if verbose:
                    print(f"  [T21] f{f} REMOTE-STEER COMPLETE!! HH=({hx:.1f},{hz:.1f}) yaw={hh['myaw']} a={hh['act']} M=({x:.1f},{z:.1f})")
                phase = "ALIGN_AND_CHARGE"
                continue
            # Exact s16 turn-direction check for inside (toward Mario) vs outside (toward home)
            # Dynamic stability midpoint lies dead center between the two antipodes so HH can NEVER flip!
            def s16(v):
                v &= 0xFFFF
                return v - 65536 if v >= 32768 else v
            ang_home = int(round(math.atan2(HH_HOME[0] - hx, HH_HOME[2] - hz) * 32768.0 / math.pi)) & 0xFFFF
            ang_mario = int(round(math.atan2(x - hx, z - hz) * 32768.0 / math.pi)) & 0xFFFF
            # Midpoint of the south-pointing wedge opposite (ang_home, ang_mario):
            mid_north = (ang_home + s16(ang_mario - ang_home) // 2) & 0xFFFF
            dyn_target = (mid_north + 32768) & 0xFFFF
            # Bias slightly toward 32768 (pure south) while staying >= 3500 inside both antipodes
            d_inside = 1 if s16(ang_mario - hh["myaw"]) > 0 else -1
            d_outside = 1 if s16(ang_home - hh["myaw"]) > 0 else -1
            err_yaw = s16(dyn_target - hh["myaw"])
            want_dir = 1 if err_yaw > 0 else -1
            want_inside = (d_inside == want_dir) if (d_inside != d_outside) else (hh["myaw"] > dyn_target)
            dx_h = x - HH_HOME[0]
            dz_h = z - HH_HOME[2]
            r_cur = math.hypot(dx_h, dz_h)
            on_right_side = (r_cur < 1000.0) if want_inside else (r_cur > 1000.0)
            if on_right_side or (abs(r_cur - 1000.0) < 4.0 and m["act"] not in (0x0C400201, 0x0C400205)):
                # 1 neutral frame resets ACT_WALKING -> ACT_IDLE so Mario snaps 180 deg in 1 frame (not 13 frames)!
                m = step(GamePad(0, 0, 0))
            else:
                ux = -1.0 if want_inside else 1.0
                gap = abs(r_cur - 1000.0)
                mag = 12 if gap < 2.0 else (18 if gap < 8.0 else 44)
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], ux, 0.0, mag)
                m = step(GamePad(0, sx, sy))
            continue

        if phase == "ALIGN_AND_CHARGE":
            # Align X with HH while up north (Z > hz + 1250), then charge straight south into HH's scoop!
            dx, dz = hx - x, hz - z
            if abs(dx) > 140.0 and z > hz + 1150.0:
                # Diagonal sprint toward (hx, hz + 1100)
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, (hz + 1100.0) - z, 127)
                prev_b = 0
                m = step(GamePad(0, sx, sy))
                continue
            attack = (
                m["act"] == 0x00880456  # ACT_DIVE_SLIDE -> B for ACT_FORWARD_ROLLOUT!
                or (m["act"] == 0x04000440 and m["fvel"] >= 29.1 and dz < 0.0 and -dz <= dive_dz)
            )
            btn = jc.B_BTN if (attack and prev_b == 0) else 0
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, dz, 127)
            prev_b = btn
            m = step(GamePad(btn, sx, sy))
            continue

    return False, new_pads, {"reason": "timeout", "phase": phase, "max_y": max_y, "hh_min_z": hh_min_z, "pos": m["pos"]}


def main():
    t20 = ins20.find_t20_m64()
    raw_t20 = t20.read_bytes()[1024:]
    pads_t20 = list(struct.iter_unpack(">Hbb", raw_t20))
    gen = SM64GameGenerator(ins.WASM.read_bytes())
    g = gen.create_game()
    for b, sx, sy in pads_t20:
        g.step_game(GamePad(b, sx, sy))
    base_snap = jc.dump_mutable(gen, g)
    print(f"Loaded T20 prefix & cached snap: {len(pads_t20)} inputs")

    ok20c, pads_20c, info20c = solve_t20c_wall_bypass(
        gen, g, base_snap, len(pads_t20),
        z_turn=5920.0, n_push=1, push_mag=56,
        punch_yaw_dx=1.0, punch_yaw_dz=0.34, esc_yaw=32768, verbose=True,
    )
    assert ok20c, f"20C failed: {info20c}"
    arena_snap = jc.dump_mutable(gen, g)
    f_arena = len(pads_t20) + len(pads_20c)
    print(f"Cached Arena snap at f={f_arena}")

    # Sweep Trial 21 (Heave-Ho 129 bang-bang leash-circle remote steer -> Ascent21 Y=8612)
    for lure_z in (2000.0, 1920.0, 1850.0, 1780.0, 1700.0, 2080.0):
        for dive_dz in (950.0, 1020.0, 1080.0, 1150.0, 1250.0, 1380.0, 1460.0):
            ok21, pads_21, info21 = solve_t21_heave_ho_ascent21(
                gen, g, arena_snap, f_arena,
                lure_z_goal=lure_z, dive_dz=dive_dz, verbose=False,
            )
            if ok21:
                print(f"\n*** [T21 PASS] lure_z={lure_z} dive_dz={dive_dz} len={len(pads_21)} info={info21} ***")
                ok21, pads_21, info21 = solve_t21_heave_ho_ascent21(
                    gen, g, arena_snap, f_arena,
                    lure_z_goal=lure_z, dive_dz=dive_dz, verbose=True,
                )
                settle = []
                for _ in range(45):
                    m = ins.read_mario_ext(g)
                    if m["act"] in (0x0C400201, 0x0C400205) and m["floor_h"] == 8612.0 and m["pos"][2] <= 1200.0:
                        break
                    if m["act"] in (0x0C400201, 0x0C400205, 0x04000440) and m["pos"][2] > 1200.0:
                        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.0, -1.0, 90)
                        pad = GamePad(0, sx, sy)
                    else:
                        pad = GamePad(0, 0, 0)
                    g.step_game(pad)
                    settle.append((pad.button, pad.stick_x, pad.stick_y))
                full_t21 = pads_t20 + pads_20c + pads_21 + settle
                print(f"\n*** SUCCESS!! CONTINUOUS FRAME-0 -> ASCENT21 (Y=8612) IN {len(full_t21)} INPUTS!! ***")
                sf.export_and_dual_verify(gen, full_t21, OUT_T21_M64, raw_t20)
                return
            elif info21.get("max_y", 0) >= 8450.0:
                print(f"  [T21 HIGH] lure_z={lure_z} dive_dz={dive_dz} info={info21}")
    print("No T21 pass yet; printing one verbose T21 attempt:")
    solve_t21_heave_ho_ascent21(gen, g, arena_snap, f_arena, lure_z_goal=1900.0, dive_dz=1100.0, verbose=True)


if __name__ == "__main__":
    main()
