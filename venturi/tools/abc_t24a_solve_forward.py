#!/usr/bin/env python3
"""Zero-reference, zero-RAM-edit, 0-A-press closed-loop forward solver for Trial 24A:
Ascent23 North (Y=9577, f11604) -> Swoop Pit (Y=8945) -> Ascent23 South (Y=9577, Z <= -5499, hp=640).

3-Shot Deterministic Billiard Elevation Herding + Smooth U-Turn High-fv 3-Bounce Staircase:
  Shot 1: Drop gently onto Y=9144 (0x2e) Ice Ramp -> wake Swoop 109 alone -> 109 climbs 0x2e (Y=9144.0)
          and enters its deterministic wall-reflecting billiard orbit.
  Shot 2: Dismount Ice Ramp cleanly around 0x23 Instant Quicksand (staying >1500u from Swoop 108) ->
          wake Swoop 107 alone at wait_w=248 -> lure 107 onto 0x23 (Y=9343.0) so 109 & 107 align
          along the south-sprint corridor (109 @ Z=-5339 -> 107 @ Z=-5449, dt=7..8f).
  Shot 3: Wake Swoop 108 alone @ f12426 -> lure to Z=-5050 (locks @ f12510, reaches (-6202,8961,-5035) @ f12580)
          -> run NW + smooth 8-frame East->South U-turn arc (maintains fvel>=29 without ACT_TURNING_AROUND!)
          -> dive SOUTH @ f12556 -> rollout -> PD fv=16.0 3-Swoop staircase (108 -> 109 -> 107):
          Bounce #3 @ f12599 (Z=-5355.3, fv=16.1) -> 1-frame brake -> full SOUTH clears lowerWall (Y+30>9577)
          across the 3-frame apex Y=9549..9551 -> Grounded snap onto Ascent23 South (Y=9577.0, hp=640, 0 A-presses)!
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

T23_M64 = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t23_0xa.m64")
WASM_PATH = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/sm64_headless_abc_trials.wasm")
OUT_T24A_M64 = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t24a_0xa.m64")


def build_shots_1_and_2(
    gen: SM64GameGenerator,
    g,
    pads_t23: list[tuple[int, int, int]],
    aim_x: float = -7650.0,
    wait_w: int = 248,
    lx7: float = -6160.0,
):
    for p in pads_t23:
        g.step_game(GamePad(*p))
    f0 = len(pads_t23)
    new_pads: list[tuple[int, int, int]] = []

    def step(pad: GamePad):
        assert (pad.button & jc.A_BTN) == 0, "FORBIDDEN A PRESS!"
        g.step_game(pad)
        new_pads.append((pad.button, pad.stick_x, pad.stick_y))
        return ins.read_mario_ext(g)

    m = ins.read_mario_ext(g)
    ph = "TO_EDGE"
    lock9_f = None
    for t in range(360):
        f = f0 + t
        x, y, z = m["pos"]
        s9 = ins.read_obj(g, 109)
        if s9["act"] == 1 and s9["fvel"] >= 19.5 and s9["vel"][1] == 0.0:
            lock9_f = f
            break
        if ph == "TO_EDGE":
            if z > -3350:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], aim_x - x, -3420.0 - z, 127)
            elif y > 9575:
                if m["fvel"] > 8.0 and z > -3485:
                    sx, sy = 0, 0
                else:
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], aim_x - x, -3520.0 - z, 28)
            else:
                ph = "FALL_ICE"
                sx, sy = 0, 0
        elif ph == "FALL_ICE":
            if abs(y - 9144.0) < 2.0 and m["floor_h"] == 9144.0:
                ph = "HOLD_ICE"
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], aim_x - x, 1.0, 90) if m["vel"][2] < -1.0 else (0, 0)
        else:
            dx, dz = aim_x - x, -3660.0 - z
            if z < -3710:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, 1.0, 40)
            elif z > -3650:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, -1.0, 30)
            else:
                sx, sy = 0, 0
        m = step(GamePad(0, sx, sy))
    assert lock9_f is not None

    ph2 = "OFF_ICE"
    for t in range(700):
        f = lock9_f + t
        x, y, z = m["pos"]
        s7, s8, s9 = ins.read_obj(g, 107), ins.read_obj(g, 108), ins.read_obj(g, 109)
        assert s7 and s8 and s9 and s8["act"] == 0 and m["health"] == 640, f"Shot2 fail @ f{f}"
        if f >= 12340:
            break
        if ph2 == "OFF_ICE":
            if x < -7480.0:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, 0.0, 55)
            elif y > 8950.0 or m["vel"][0] > 8.0:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.0, 127)
            else:
                ph2 = "WP1"
                sx, sy = 0, 0
        elif ph2 == "WP1":
            if x < -6750.0:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -6620.0 - x, -3680.0 - z, 127)
            elif m["vel"][0] > 3.0:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.0, 127)
            else:
                ph2 = "WP2"
                sx, sy = 0, 0
        elif ph2 == "WP2":
            if z <= -4100.0:
                ph2 = "WP3"
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -6585.0 - x, -4160.0 - z, 90)
        elif ph2 == "WP3":
            tx, tz = -6180.0, -4200.0
            if math.hypot(tx - x, tz - z) < 55 and t >= wait_w:
                ph2 = "WAKE_107"
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], tx - x, tz - z, 127) if math.hypot(tx - x, tz - z) > 25 else (0, 0)
        elif ph2 == "WAKE_107":
            if s7["act"] == 1:
                ph2 = "LURE_107"
                continue
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -6190.0 - x, -4820.0 - z, 127)
        else:
            tx, tz = lx7, -4240.0
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], tx - x, tz - z, 127) if (math.hypot(tx - x, tz - z) > 25 and z <= -4190) else (0, 0)
        m = step(GamePad(0, sx, sy))

    return new_pads, jc.dump_mutable(gen, g)


def solve_shot3_and_climb(
    gen: SM64GameGenerator,
    g,
    snap_ready,
    f_ready: int,
    wake8_at: int = 12426,
    lure8_z: float = -5050.0,
    arc_f: int = 12538,
    div_f: int = 12556,
    fv_b1: float = 16.0,
    fv_b2: float = 16.0,
    brk_f: int = 1,
    verbose: bool = True,
) -> tuple[bool, list[tuple[int, int, int]], dict]:
    jc.restore_mutable(gen, g, snap_ready)
    m = ins.read_mario_ext(g)
    st = 0  # 0:wait8, 1:wake8, 2:lock8, 3:runNW, 4:arc+diveS, 5:slide->roll, 6:3-bounce
    sf_cnt = 0
    b = 0
    b3f = None
    prev_vy = 0.0
    max_y = 8945.0
    pads: list[tuple[int, int, int]] = []

    def step(pad: GamePad):
        assert (pad.button & jc.A_BTN) == 0, "FORBIDDEN A PRESS!"
        g.step_game(pad)
        pads.append((pad.button, pad.stick_x, pad.stick_y))
        return ins.read_mario_ext(g)

    for t in range(300):
        f = f_ready + t
        x, y, z = m["pos"]
        vy = m["vel"][1]
        fv = m["fvel"]
        max_y = max(max_y, y)
        s8 = ins.read_obj(g, 108)
        s9 = ins.read_obj(g, 109)
        s7 = ins.read_obj(g, 107)

        if m["health"] < 640 or y < 8800.0 or m["act"] == 0x00021312:
            return False, pads, {"b": b, "max_y": max_y, "reason": "hurt", "f": f}

        if z <= -5499.0 and m["floor_h"] == 9577.0 and abs(y - 9577.0) < 1.0:
            if verbose:
                print(
                    f"  [T24A] f{f} *** GROUNDED ON ASCENT23 SOUTH (Y=9577.0)!! *** "
                    f"M=({x:.1f},{y:.1f},{z:.1f}) act=0x{m['act']:x} hp={m['health']} b={b} max_y={max_y:.1f}"
                )
            return True, pads, {"b": b, "max_y": max_y, "end_frame": f, "pos": m["pos"], "hp": m["health"]}

        if st == 6 and prev_vy < 10.0 and vy >= 25.0 and y > 9010.0:
            b += 1
            if b == 3:
                b3f = f
            if verbose:
                print(f"  [T24A] f{f} *** BOUNCE #{b}!! *** M=({x:.1f},{y:.1f},{z:.1f}) vy={vy:.1f} fv={fv:.1f} hp={m['health']}")
        prev_vy = vy

        if st == 0:
            if f >= wake8_at:
                st = 1
            else:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -6120.0 - x, -4900.0 - z, 127)
                m = step(GamePad(0, sx, sy))
                continue
        if st == 1:
            if s8 and s8["act"] == 1:
                st = 2
            else:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -6450.0 - x, -5340.0 - z, 127)
                m = step(GamePad(0, sx, sy))
                continue
        if st == 2:
            if s8 and s8["fvel"] >= 19.5 and s8["vel"][1] == 0.0:
                st = 3
                if verbose:
                    print(f"  [T24A] f{f} Swoop 108 locked @ ({s8['pos'][0]:.1f},{s8['pos'][1]:.1f},{s8['pos'][2]:.1f})")
            else:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -6180.0 - x, lure8_z - z, 127)
                m = step(GamePad(0, sx, sy))
                continue
        if st == 3:
            if f >= arc_f:
                st = 4
            else:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], (-6520.0 - x) / 180.0, 1.0, 127)
                m = step(GamePad(0, sx, sy))
                continue
        if st == 4:
            if f < arc_f + 4:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, 0.2, 127)
            elif f < arc_f + 8:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.7, -0.7, 127)
            else:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], (-6200.0 - x) / 180.0, -1.0, 127)
            btn = 0
            if f >= div_f and m["act"] == 0x04000440 and fv >= 29.0 and m["vel"][2] <= -22.0:
                btn = jc.B_BTN
                st = 5
            m = step(GamePad(btn, sx, sy))
            continue
        if st == 5:
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], (-6200.0 - x) / 250.0, 1.0, 127)
            btn = 0
            if m["act"] == 0x00880456:
                sf_cnt += 1
                if sf_cnt >= 2:
                    btn = jc.B_BTN
                    st = 6
            m = step(GamePad(btn, sx, sy))
            continue
        if st == 6:
            if y <= 8946.0 and m["act"] not in (0x010008A6, 0x00880456):
                return False, pads, {"b": b, "max_y": max_y, "reason": "landed", "f": f}
            if b == 0 and s8:
                dz_c = -1.0 if fv < fv_b1 - 0.5 else (1.0 if fv > fv_b1 + 0.5 else 0.0)
                dx_c = max(-1.0, min(1.0, (s8["pos"][0] - x) / 30.0))
            elif b == 1 and s9:
                dz_c = -1.0 if fv < fv_b1 - 0.5 else (1.0 if fv > fv_b1 + 0.5 else 0.0)
                dx_c = max(-1.0, min(1.0, (s9["pos"][0] + 75.0 - x) / 30.0))
            elif b == 2 and s7:
                dz_c = -1.0 if fv < fv_b2 - 0.5 else (1.0 if fv > fv_b2 + 0.5 else 0.0)
                dx_c = max(-1.0, min(1.0, (s7["pos"][0] - x) / 30.0))
            else:
                dx_c = max(-1.0, min(1.0, (-6150.0 - x) / 80.0))
                dz_c = 1.0 if (b3f is not None and f < b3f + brk_f) else -1.0
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx_c, dz_c, 127)
            m = step(GamePad(0, sx, sy))

    return False, pads, {"b": b, "max_y": max_y, "reason": "timeout"}


def main():
    raw_t23 = T23_M64.read_bytes()[1024:]
    pads_t23 = list(struct.iter_unpack(">Hbb", raw_t23))
    wasm = WASM_PATH if WASM_PATH.exists() else ins.WASM
    gen = SM64GameGenerator(wasm.read_bytes())
    g = gen.create_game()

    pads_12, snap_ready = build_shots_1_and_2(gen, g, pads_t23)
    f_ready = len(pads_t23) + len(pads_12)
    print(f"[T24A] Shots 1+2 ready @ f{f_ready}")

    ok, p3, info = solve_shot3_and_climb(gen, g, snap_ready, f_ready, verbose=True)
    assert ok, f"Trial 24A failed: {info}"

    # Settle Mario cleanly inside Ascent23 South (Z <= -5600, idle/standing, hp=640)
    settle: list[tuple[int, int, int]] = []
    for _ in range(45):
        m = ins.read_mario_ext(g)
        if m["act"] in (0x0C400201, 0x0C400205) and m["floor_h"] == 9577.0 and m["pos"][2] <= -5600.0:
            break
        if m["pos"][2] > -5600.0:
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.2, -1.0, 90)
            pad = GamePad(0, sx, sy)
        else:
            pad = GamePad(0, 0, 0)
        assert (pad.button & jc.A_BTN) == 0
        g.step_game(pad)
        settle.append((pad.button, pad.stick_x, pad.stick_y))

    full = pads_t23 + pads_12 + p3 + settle
    m_end = ins.read_mario_ext(g)
    print(
        f"\n*** SUCCESS!! CONTINUOUS FRAME-0 -> ASCENT23 SOUTH (Y=9577.0) IN {len(full)} INPUTS "
        f"M=({m_end['pos'][0]:.1f},{m_end['pos'][1]:.1f},{m_end['pos'][2]:.1f}) act=0x{m_end['act']:x} hp={m_end['health']} ***"
    )
    sf.export_and_dual_verify(gen, full, OUT_T24A_M64, raw_t23)


if __name__ == "__main__":
    main()
