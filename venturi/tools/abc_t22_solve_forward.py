#!/usr/bin/env python3
"""Zero-reference, zero-RAM-edit, 0-A-press closed-loop forward solver for Trial 22:
Ascent21 (Y=8612) -> Wake B128 then B118 (dt ~ 22..26f so B118 locks onto Mario's elevated rollout!)
-> Sprint EAST along Z ~ -260 to X ~ -6500 -> Turn WEST + dive & brake-slide to fv ~ 20..26 ->
Rollout at B128.tmr ~ 47..51 so Mario crests Y=8740 (vy < 0, m.y > B128.y) ->
Bounce #1 off B128 (Y=8943) -> Bounce #2 off B118 (Y=9118) ->
Direct grounded landing on Ascent22 (Y=9087.0, clear of poison 1-Ups 143/144).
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
import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

T21_M64 = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t21_0xa.m64")
OUT_T22_M64 = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t22_0xa.m64")
POISON_A22 = [(-6344.0, 9087.0, -299.0), (-7944.0, 9087.0, -299.0)]


def smooth_stick(m: dict, tx: float, tz: float, mag: int = 127, max_lead: int = 9500) -> tuple[int, int]:
    dx, dz = tx - m["pos"][0], tz - m["pos"][2]
    want_yaw = int(round(math.atan2(dx, dz) * 32768.0 / math.pi)) & 0xFFFF
    if m["fvel"] < 14.0:
        return bs.stick_for_world_dir(m["cam_yaw"], dx, dz, mag)
    diff = (want_yaw - m["yaw"]) & 0xFFFF
    if diff >= 32768:
        diff -= 65536
    if abs(diff) > max_lead:
        step_yaw = (m["yaw"] + (max_lead if diff > 0 else -max_lead)) & 0xFFFF
        rad = step_yaw * math.pi / 32768.0
        return bs.stick_for_world_dir(m["cam_yaw"], math.sin(rad), math.cos(rad), mag)
    return bs.stick_for_world_dir(m["cam_yaw"], dx, dz, mag)


def solve_t22_double_bounce(
    gen: SM64GameGenerator,
    g,
    t21_snap,
    f_start: int,
    b118_wake_wait: int = 12,
    east_x: float = -6580.0,
    corridor_z: float = -270.0,
    roll_tmr: int = 49,
    slide_brake_mag: int = 127,
    use_lip_dive: bool = True,
    verbose: bool = True,
) -> tuple[bool, list[tuple[int, int, int]], dict]:
    jc.restore_mutable(gen, g, t21_snap)
    new_pads: list[tuple[int, int, int]] = []

    def step(pad: GamePad):
        assert (pad.button & jc.A_BTN) == 0, "FORBIDDEN A PRESS!"
        g.step_game(pad)
        new_pads.append((pad.button, pad.stick_x, pad.stick_y))
        return ins.read_mario_ext(g)

    m = ins.read_mario_ext(g)
    phase = "WAKE_128"
    t_wake128 = -1
    b1_done = False
    b2_done = False
    dived = False
    rolled = False
    dived_east = False
    rolled_east = False
    max_y = 8612.0
    b1_y = 0.0
    b2_y = 0.0
    prev_b128_alive = True
    prev_b118_alive = True

    for t in range(320):
        f = f_start + t
        x, y, z = m["pos"]
        max_y = max(max_y, y)
        b128 = ins.read_obj(g, 128)
        b118 = ins.read_obj(g, 118)
        b128_alive = b128 is not None and b128["bhv"] == "0x7fc610"
        b118_alive = b118 is not None and b118["bhv"] == "0x7fc610"

        for px, py, pz in POISON_A22:
            if abs(y - py) < 120.0 and math.hypot(x - px, z - pz) < 75.0:
                return False, new_pads, {"reason": "poison_1up", "f": f}

        if y < 8450.0:
            return False, new_pads, {"reason": "fell", "phase": phase, "max_y": max_y, "b1": b1_y, "b2": b2_y}

        if prev_b128_alive and not b128_alive and y > 8780.0 and m["vel"][1] > 18.0:
            b1_done = True
            b1_y = y
            if verbose:
                print(
                    f"  [T22] f{f} *** BOUNCE #1 (B128)!! *** M=({x:.1f},{y:.1f},{z:.1f}) "
                    f"vy={m['vel'][1]:.1f} fv={m['fvel']:.1f} hp={m['health']} | "
                    f"B118={b118['pos'] if b118_alive else None}"
                )
        if b1_done and prev_b118_alive and not b118_alive and y > 8950.0 and m["vel"][1] > 18.0:
            b2_done = True
            b2_y = y
            if verbose:
                print(
                    f"  [T22] f{f} *** BOUNCE #2 (B118)!! *** M=({x:.1f},{y:.1f},{z:.1f}) "
                    f"vy={m['vel'][1]:.1f} fv={m['fvel']:.1f} hp={m['health']}"
                )
        prev_b128_alive = b128_alive
        prev_b118_alive = b118_alive

        # Ledge climb onto Ascent22 if we catch the Z=-299 lip at Y >= 8950!
        if y >= 8950.0 and m["act"] in (0x0800034B, 0x0000054C, 0x0000054D):
            if verbose and m["act"] == 0x0800034B:
                print(f"  [T22] f{f} *** LEDGE GRAB ON ASCENT22!! *** M=({x:.1f},{y:.1f},{z:.1f})")
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.0, -1.0, 127)
            m = step(GamePad(0, sx, sy))
            continue

        if z <= -299.0 and m["floor_h"] == 9087.0 and abs(y - 9087.0) < 0.5 and m["act"] in (
            0x0C400201,
            0x0C400205,
            0x04000440,
            0x0C000232,
        ):
            if verbose:
                print(
                    f"  [T22] f{f} *** GROUNDED ON ASCENT22 (Y=9087.0)!! *** "
                    f"M=({x:.1f},{y:.1f},{z:.1f}) hp={m['health']} max_y={max_y:.1f}"
                )
            return True, new_pads, {
                "end_frame": f,
                "pos": m["pos"],
                "max_y": max_y,
                "b1": b1_y,
                "b2": b2_y,
                "hp": m["health"],
            }

        if phase == "WAKE_128":
            if m["act"] in (0x00020460, 0x00020461, 0x00020462, 0x00020463):
                m = step(GamePad(0, 0, 0))
                continue
            if b128_alive and b128["act"] != 0:
                t_wake128 = t
                if verbose:
                    print(f"  [T22] f{f} B128 WOKE! M=({x:.1f},{z:.1f})")
                phase = "WAKE_118"
                continue
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -7710.0 - x, 301.0 - z, 127)
            m = step(GamePad(0, sx, sy))
            continue

        if phase == "WAKE_118":
            if b118_alive and b118["act"] != 0:
                if verbose:
                    print(f"  [T22] f{f} B118 WOKE! (dt={t - t_wake128}) M=({x:.1f},{z:.1f}) fv={m['fvel']:.1f}")
                phase = "RUN_EAST"
                continue
            # Pass BEHIND B118's +X facing cone (X = -7895 < -7844, 49u clear of X=-7944 edge) down to
            # z_turn, then curve CCW EAST across X = -7844 so B118 wakes at exact dt ~ 22..25 with Mario
            # ALREADY at fv=32 heading PURE EAST!
            z_turn = max(-185.0, -40.0 - b118_wake_wait * 10.0)
            if x > -7865.0 and z > 100.0:
                # Get BEHIND X=-7844 BEFORE entering B118's Z=[-292, +94] wake disk!
                sx, sy = smooth_stick(m, -7905.0, 220.0, 127, 9000)
            elif z > z_turn:
                sx, sy = smooth_stick(m, -7900.0, z_turn - 120.0, 127, 9000)
            else:
                sx, sy = smooth_stick(m, -7200.0, -230.0, 127, 9000)
            m = step(GamePad(0, sx, sy))
            continue

        if phase == "RUN_EAST":
            # Fast Dive + Rollout EAST along safe Z ~ -210 so Mario lands at X ~ -6600 by B128.tmr ~ 24!
            if (x >= east_x - 160.0 or rolled_east) and m["floor_h"] == 8612.0 and abs(y - 8612.0) < 0.5 and m["act"] in (
                0x04000440,
                0x0C000232,
                0x0C00023D,
                0x0C400201,
                0x0C400205,
                0x00000443,
            ):
                if verbose:
                    print(
                        f"  [T22] f{f} LANDED EAST! M=({x:.1f},{z:.1f}) fv={m['fvel']:.1f} "
                        f"B128.a={b128['act'] if b128_alive else -1} tmr={b128['timer'] if b128_alive else -1} "
                        f"B118.tmr={b118['timer'] if b118_alive else -1}"
                    )
                phase = "STAGE_ROLLOUT"
                continue
            if m["act"] == 0x010008A6:
                dx_t = -1.0 if x > east_x - 320.0 else 1.0
                dz_t = max(-0.4, min(0.4, (-250.0 - z) / 220.0))
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx_t, dz_t, 127)
                m = step(GamePad(0, sx, sy))
                continue
            btn = 0
            if m["vel"][0] < 20.0:
                # Smooth CCW turn from SOUTH to EAST while keeping Z safely near -210!
                sx, sy = smooth_stick(m, x + 300.0, -190.0 if z < -180.0 else z - 40.0, 127, 9000)
            else:
                sx, sy = smooth_stick(m, east_x + 200.0, -240.0, 127, 9000)
            if (
                not dived_east
                and x < -7050.0
                and m["act"] == 0x04000440
                and m["fvel"] >= 29.0
                and m["vel"][0] > 26.0
                and abs(m["vel"][2]) < 14.0
                and z > -265.0
            ):
                btn = jc.B_BTN
                dived_east = True
            elif dived_east and not rolled_east and m["act"] == 0x00880456:
                btn = jc.B_BTN
                rolled_east = True
            m = step(GamePad(btn, sx, sy))
            continue

        if phase == "STAGE_ROLLOUT":
            if not rolled:
                if use_lip_dive:
                    # Clean low-speed rollout setup at X ~ east_x, Z ~ -299:
                    # 1. Stage calmly at (east_x, -292) facing WEST well before B128.tmr = roll_tmr - 8.
                    # 2. At B128.tmr >= roll_tmr - 8, creep slowly WSW (mag=36 -> vz~-2 u/f) to Z=-299.5 ->
                    #    triggers 1f ACT_FREEFALL at Z=-299.5, fv~8 facing WEST!
                    # 3. Press B + stick WNW (-1.0, +0.65) -> instant ACT_DIVE_SLIDE back onto Ascent21
                    #    at fv ~ 25, Z = -298 -> -290!
                    # 4. Press B at B128.tmr >= roll_tmr -> ACT_FORWARD_ROLLOUT at fv ~ 20..24 ->
                    #    BOUNCE #1 (B128 -> Y=8943) -> BOUNCE #2 (B118 -> Y=9118) -> Ascent22 (Y=9087)!!
                    if not dived:
                        if m["act"] == 0x0100088C:
                            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.70, 127)
                            dived = True
                            if verbose:
                                print(f"  [T22] f{f} LIP AIR-DIVE! M=({x:.1f},{z:.1f}) fv={m['fvel']:.1f} tmr={b128['timer'] if b128_alive else -1}")
                            m = step(GamePad(jc.B_BTN, sx, sy))
                            continue
                        if b128_alive and b128["act"] == 2 and b128["timer"] >= 35:
                            # Already facing WEST? Creep gently WSW (mag=34) to brush Z=-299.5 without overshooting!
                            if m["vel"][0] < -1.0 or (abs(m["fvel"]) < 2.0 and z <= -290.0):
                                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, -0.45, 36)
                            else:
                                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.0, 48)
                            m = step(GamePad(0, sx, sy))
                            continue
                        else:
                            # Stage calmly at (east_x, -292) well inside Z=-299!
                            dx_h = east_x - x
                            dz_h = -292.0 - z
                            dist_h = math.hypot(dx_h, dz_h)
                            if z < -296.0:
                                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.0, 1.0, 45)
                            elif dist_h > 8.0:
                                mag_h = min(80, max(20, int(dist_h * 1.2)))
                                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx_h, dz_h, mag_h)
                            else:
                                # Already at staging spot — turn gently WEST so Mario is ready!
                                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.0, 12) if m["fvel"] < 1.0 else (0, 0)
                            m = step(GamePad(0, sx, sy))
                            continue
                    else:
                        # In ACT_DIVE_SLIDE: steer slightly NORTH-WEST (+0.18) and press B at B128.timer >= roll_tmr!
                        btn = 0
                        if m["act"] == 0x00880456 and b128_alive and b128["act"] == 2 and b128["timer"] >= roll_tmr:
                            btn = jc.B_BTN
                            rolled = True
                            if verbose:
                                print(
                                    f"  [T22] f{f} ROLLOUT! M=({x:.1f},{z:.1f}) fv={m['fvel']:.1f} "
                                    f"B128=({b128['pos'][0]:.0f},{b128['pos'][1]:.0f},{b128['pos'][2]:.0f}) tmr={b128['timer']} "
                                    f"B118.tmr={b118['timer'] if b118_alive else -1}"
                                )
                            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.15, 127)
                        else:
                            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.25 if z < -290.0 else 0.12, slide_brake_mag)
                        m = step(GamePad(btn, sx, sy))
                        continue
                else:
                    # Pure ground dive + slide-brake variant (zero lip drop!):
                    # Stage calmly at (east_x + 150, -255) until B128.tmr >= roll_tmr - 28,
                    # then sprint WEST, dive at tmr >= roll_tmr - 15, brake-slide to fv~24, rollout at roll_tmr!
                    if not dived:
                        if b128_alive and (b128["act"] < 2 or b128["timer"] < roll_tmr - 28):
                            dx_h = min(-6410.0, east_x + 160.0) - x
                            dz_h = -255.0 - z
                            dist_h = math.hypot(dx_h, dz_h)
                            if z < -280.0:
                                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.0, 1.0, 80)
                            elif dist_h > 15.0:
                                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx_h, dz_h, min(90, max(24, int(dist_h * 1.4))))
                            else:
                                sx, sy = 0, 0
                            m = step(GamePad(0, sx, sy))
                            continue
                        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, max(-0.2, min(0.35, (-255.0 - z) / 80.0)), 127)
                        btn = 0
                        if (
                            m["act"] == 0x04000440
                            and m["fvel"] >= 29.0
                            and m["vel"][0] < -20.0
                            and b128_alive
                            and b128["act"] == 2
                            and b128["timer"] >= roll_tmr - 15
                        ):
                            btn = jc.B_BTN
                            dived = True
                            if verbose:
                                print(f"  [T22] f{f} GROUND DIVE WEST! M=({x:.1f},{z:.1f}) fv={m['fvel']:.1f} tmr={b128['timer']}")
                        m = step(GamePad(btn, sx, sy))
                        continue
                    else:
                        btn = 0
                        if m["act"] == 0x00880456 and b128_alive and b128["act"] == 2 and b128["timer"] >= roll_tmr:
                            btn = jc.B_BTN
                            rolled = True
                            if verbose:
                                print(f"  [T22] f{f} ROLLOUT! M=({x:.1f},{z:.1f}) fv={m['fvel']:.1f} tmr={b128['timer']}")
                            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.10, 127)
                        else:
                            # Brake EAST during dive slide to drop fv to ~22-26!
                            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, 0.0, slide_brake_mag)
                        m = step(GamePad(btn, sx, sy))
                        continue

            # Airborne! Steer WEST into B128 (Bounce #1) -> WEST into B118 (Bounce #2) -> SOUTH-WEST onto Ascent22!
            if not b1_done and b128_alive:
                bx, by, bz = b128["pos"]
                vx, vy, vz = b128["vel"]
                tx, tz = bx + vx * 2.0, bz + vz * 2.0
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], tx - x, max(-270.0, tz) - z, 127)
            elif not b2_done and b118_alive:
                bx, by, bz = b118["pos"]
                vx, vy, vz = b118["vel"]
                tx, tz = bx + vx * 3.0, min(-220.0, bz + vz * 3.0)
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], tx - x, tz - z, 127)
            else:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -0.5, -1.0, 127)
            m = step(GamePad(0, sx, sy))
            continue

    return False, new_pads, {"reason": "timeout", "phase": phase, "max_y": max_y, "b1": b1_y, "b2": b2_y}


def main():
    raw_t21 = T21_M64.read_bytes()[1024:]
    pads_t21 = list(struct.iter_unpack(">Hbb", raw_t21))
    gen = SM64GameGenerator(ins.WASM.read_bytes())
    g = gen.create_game()
    for p in pads_t21:
        g.step_game(GamePad(*p))
    t21_snap = jc.dump_mutable(gen, g)
    print(f"Loaded verified T21 prefix ({len(pads_t21)} inputs)")

    best = (0.0, None)
    for use_lip in (True,):
        for b118_w in (5, 6, 7, 8, 9):
            for east_x in (-6740.0, -6720.0, -6680.0, -6620.0, -6560.0):
                for roll_tmr in (46, 47, 48, 49, 50, 51, 52, 53, 54):
                    ok, p22, info = solve_t22_double_bounce(
                        gen,
                        g,
                        t21_snap,
                        len(pads_t21),
                        b118_wake_wait=b118_w,
                        east_x=east_x,
                        corridor_z=-275.0,
                        roll_tmr=roll_tmr,
                        use_lip_dive=use_lip,
                        verbose=False,
                    )
                    if ok:
                        print(f"\n*** [T22 PASS!!] lip={use_lip} w={b118_w} ex={east_x} rt={roll_tmr} info={info} ***")
                        ok, p22, info = solve_t22_double_bounce(
                            gen,
                            g,
                            t21_snap,
                            len(pads_t21),
                            b118_wake_wait=b118_w,
                            east_x=east_x,
                            corridor_z=-275.0,
                            roll_tmr=roll_tmr,
                            use_lip_dive=use_lip,
                            verbose=True,
                        )
                        settle = []
                        for _ in range(35):
                            m = ins.read_mario_ext(g)
                            if m["act"] in (0x0C400201, 0x0C400205) and m["floor_h"] == 9087.0 and m["pos"][2] <= -380.0:
                                break
                            if m["pos"][2] > -380.0:
                                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.0, -1.0, 90)
                                pad = GamePad(0, sx, sy)
                            else:
                                pad = GamePad(0, 0, 0)
                            g.step_game(pad)
                            settle.append((pad.button, pad.stick_x, pad.stick_y))
                        full_t22 = pads_t21 + p22 + settle
                        print(f"\n*** SUCCESS!! CONTINUOUS FRAME-0 -> ASCENT22 (Y=9087) IN {len(full_t22)} INPUTS!! ***")
                        sf.export_and_dual_verify(gen, full_t22, OUT_T22_M64, raw_t21)
                        return
                    if info.get("max_y", 0) > best[0]:
                        best = (info.get("max_y", 0), (use_lip, b118_w, east_x, roll_tmr, info))
    print(f"Best T22 attempt: max_y={best[0]:.1f} params={best[1]}")
    if best[1]:
        ul, w, ex, rt, _ = best[1]
        solve_t22_double_bounce(
            gen, g, t21_snap, len(pads_t21),
            b118_wake_wait=w, east_x=ex, corridor_z=-275.0, roll_tmr=rt, use_lip_dive=ul, verbose=True
        )


if __name__ == "__main__":
    main()
