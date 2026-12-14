#!/usr/bin/env python3
"""Zero-reference, zero-RAM-edit, 0-A-press closed-loop forward solver for Trial 23:
Ascent22 (Y=9087) -> Sprint SOUTH toward the 4-hole Monty Mole square (-7044/-7244, 9087, -1599/-1799) ->
Dive SOUTH + Rollout at Z ~ -1560 -> IMMEDIATELY air-brake NORTH to drop fv < 8.0f over the 4 holes ->
Because bp2=0 (MONTY_MOLE_BP_NO_ROCK) & fv < 8.0f, stomped moles immediately respawn in
MONTY_MOLE_ACT_JUMP_OUT_OF_HOLE (oVelY=50 -> Y=9375..9399!) ->
Chain zero-damage (hp=640) rollout bounces up to Y >= 9540 -> Pull SOUTH across Z=-1899 (Y+50 > 9577) ->
Grounded on Ascent23 (Y=9577.0)!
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

T22_M64 = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t22_0xa.m64")
OUT_T23_M64 = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t23_0xa.m64")
MOLE_SLOTS = (117, 127)
HOLE_CENTER = (-7144.0, -1699.0)


def read_tangible_moles(g) -> list[dict]:
    out = []
    for s in MOLE_SLOTS:
        o = ins.read_obj(g, s)
        if o is not None and o["bhv"] == "0x7fbed0" and o["act"] != 0:
            o["slot"] = s
            out.append(o)
    return out


def solve_t23_mole_ladder(
    gen: SM64GameGenerator,
    g,
    t22_snap,
    f_start: int,
    wait_f: int = 0,
    aim_x: float = -7144.0,
    dive_z: float = -1080.0,
    roll_delay: int = 2,
    hover_z: float = -1700.0,
    verbose: bool = True,
) -> tuple[bool, list[tuple[int, int, int]], dict]:
    jc.restore_mutable(gen, g, t22_snap)
    new_pads: list[tuple[int, int, int]] = []

    def step(pad: GamePad):
        assert (pad.button & jc.A_BTN) == 0, "FORBIDDEN A PRESS!"
        g.step_game(pad)
        new_pads.append((pad.button, pad.stick_x, pad.stick_y))
        return ins.read_mario_ext(g)

    m = ins.read_mario_ext(g)
    dived = False
    slide_f = 0
    rolled = False
    bounces = 0
    prev_vy = 0.0
    max_y = 9087.0

    for t in range(320):
        f = f_start + t
        x, y, z = m["pos"]
        vy = m["vel"][1]
        max_y = max(max_y, y)

        if y < 8900.0 or m["health"] < 640:
            return False, new_pads, {"reason": "fell_or_hurt", "max_y": max_y, "bounces": bounces, "hp": m["health"]}

        if rolled and prev_vy < 10.0 and vy >= 25.0 and y > 9140.0 and m["act"] == 0x010008A6:
            bounces += 1
            if verbose:
                moles = read_tangible_moles(g)
                ms = [(mo["slot"], round(mo["pos"][0]), round(mo["pos"][1]), round(mo["pos"][2]), mo["act"]) for mo in moles]
                print(
                    f"  [T23] f{f} *** CLEAN BOUNCE #{bounces}!! *** M=({x:.1f},{y:.1f},{z:.1f}) "
                    f"vy={vy:.1f} fv={m['fvel']:.1f} hp={m['health']} | moles={ms}"
                )
        prev_vy = vy

        # Ledge climb onto Ascent23 (Z = -1899, Y >= 9440)
        if y >= 9440.0 and m["act"] in (0x0800034B, 0x0000054C, 0x0000054D):
            if verbose and m["act"] == 0x0800034B:
                print(f"  [T23] f{f} *** LEDGE GRAB ON ASCENT23!! *** M=({x:.1f},{y:.1f},{z:.1f})")
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.0, -1.0, 127)
            m = step(GamePad(0, sx, sy))
            continue

        # Grounded on Ascent23 (Y = 9577.0, Z <= -1899.0)!
        if z <= -1899.0 and m["floor_h"] == 9577.0 and abs(y - 9577.0) < 0.5 and m["act"] in (
            0x0C400201,
            0x0C400205,
            0x04000440,
            0x0C000232,
        ):
            if verbose:
                print(
                    f"  [T23] f{f} *** GROUNDED ON ASCENT23 (Y=9577.0)!! *** "
                    f"M=({x:.1f},{y:.1f},{z:.1f}) hp={m['health']} bounces={bounces} max_y={max_y:.1f}"
                )
            return True, new_pads, {
                "end_frame": f,
                "pos": m["pos"],
                "max_y": max_y,
                "bounces": bounces,
                "hp": m["health"],
            }

        if t < wait_f:
            m = step(GamePad(0, 0, 0))
            continue

        if not dived:
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], aim_x - x, -1699.0 - z, 127)
            btn = 0
            if m["act"] == 0x04000440 and m["fvel"] >= 29.0 and z <= dive_z:
                btn = jc.B_BTN
                dived = True
                if verbose:
                    print(f"  [T23] f{f} DIVE SOUTH! M=({x:.1f},{z:.1f}) fv={m['fvel']:.1f}")
            m = step(GamePad(btn, sx, sy))
            continue

        if not rolled:
            # Brake NORTH during slide so Mario rolls out at moderate fv (~24-30) over the north holes!
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], (aim_x - x) / 300.0, 1.0, 127)
            btn = 0
            if m["act"] == 0x00880456:
                slide_f += 1
                if slide_f >= roll_delay:
                    btn = jc.B_BTN
                    rolled = True
                    if verbose:
                        print(f"  [T23] f{f} ROLLOUT! M=({x:.1f},{z:.1f}) fv={m['fvel']:.1f}")
            m = step(GamePad(btn, sx, sy))
            continue

        if rolled and y <= 9088.0 and m["floor_h"] == 9087.0 and m["act"] not in (0x010008A6, 0x00880456):
            return False, new_pads, {"reason": "landed_a22", "max_y": max_y, "bounces": bounces}

        # Airborne in rollout/bounce chain!
        # Once reachable peak >= 9538 (Y+50 > 9577 snaps directly onto Ascent23 at Z=-1899!), pull FULL SOUTH!
        peak_est = y + (vy * vy / 8.0 if vy > 0 else 0.0)
        if peak_est >= 9538.0:
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.0, -1.0, 127)
            m = step(GamePad(0, sx, sy))
            continue

        # Anti-wall-bonk guard: if Mario is rushing south toward Z=-1899 with fv > 6 while still too low,
        # brake HARD NORTH so we stay hovering over the 4-hole cluster with fv < 8.0f (triggering act=7 jumps!).
        if z < -1810.0 and m["vel"][2] < -4.0:
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], (HOLE_CENTER[0] - x) / 250.0, 1.0, 127)
            m = step(GamePad(0, sx, sy))
            continue

        # Select best reachable Monty Mole whose Y is STRICTLY below Mario's reachable apex (ZERO DAMAGE!)
        moles = read_tangible_moles(g)
        target = None
        best_score = -1e9
        for mo in moles:
            mx, my, mz = mo["pos"]
            mvy = mo["vel"][1]
            pred_y = my + mvy * 3.0 - 18.0 if mo["act"] in (5, 7) else my
            dh = math.hypot(mx - x, mz - z)
            if dh > 320.0:
                continue
            # Never fly head-first into a mole higher than Mario!
            if my > peak_est - 6.0 and not (vy < 0 and y > my):
                continue
            # Prefer high JUMP_OUT_OF_HOLE (act=7) moles we can stomp cleanly on the descent!
            score = pred_y - dh * 0.65 + (140.0 if mo["act"] == 7 else 0.0)
            if score > best_score:
                best_score = score
                target = (mx, my, mz)

        if target is not None:
            tx, ty, tz = target
            # PD velocity controller: match target (tx, tz) while braking forwardVel down below 8.0f!
            des_vx = max(-14.0, min(14.0, (tx - x) * 0.14))
            des_vz = max(-14.0, min(14.0, (tz - z) * 0.14))
            evx = des_vx - m["vel"][0]
            evz = des_vz - m["vel"][2]
            emag = math.hypot(evx, evz)
            if emag > 1.5:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], evx, evz, min(127, int(emag * 18.0)))
            else:
                sx, sy = 0, 0
        else:
            # Hover calmly over (HOLE_CENTER[0], hover_z) with |v| < 6 so moles select JUMP_OUT_OF_HOLE!
            des_vx = max(-10.0, min(10.0, (HOLE_CENTER[0] - x) * 0.10))
            des_vz = max(-10.0, min(10.0, (hover_z - z) * 0.10))
            evx = des_vx - m["vel"][0]
            evz = des_vz - m["vel"][2]
            emag = math.hypot(evx, evz)
            if emag > 1.5:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], evx, evz, min(127, int(emag * 18.0)))
            else:
                sx, sy = 0, 0
        m = step(GamePad(0, sx, sy))

    return False, new_pads, {"reason": "timeout", "max_y": max_y, "bounces": bounces}


def main():
    raw_t22 = T22_M64.read_bytes()[1024:]
    pads_t22 = list(struct.iter_unpack(">Hbb", raw_t22))
    gen = SM64GameGenerator(ins.WASM.read_bytes())
    g = gen.create_game()
    for p in pads_t22:
        g.step_game(GamePad(*p))
    t22_snap = jc.dump_mutable(gen, g)
    print(f"Loaded verified T22 prefix ({len(pads_t22)} inputs)")

    best = (0.0, None)
    for wait_f in range(0, 70, 2):
        for aim_x in (-7244.0, -7144.0, -7044.0):
            for dive_z in (-1040.0, -1100.0, -1160.0):
                for rd in (1, 3, 5):
                    ok, p23, info = solve_t23_mole_ladder(
                        gen, g, t22_snap, len(pads_t22),
                        wait_f=wait_f, aim_x=aim_x, dive_z=dive_z, roll_delay=rd, verbose=False,
                    )
                    if ok:
                        print(f"\n*** [T23 PASS!!] wait={wait_f} ax={aim_x} dz={dive_z} rd={rd} info={info} ***")
                        ok, p23, info = solve_t23_mole_ladder(
                            gen, g, t22_snap, len(pads_t22),
                            wait_f=wait_f, aim_x=aim_x, dive_z=dive_z, roll_delay=rd, verbose=True,
                        )
                        settle = []
                        for _ in range(35):
                            m = ins.read_mario_ext(g)
                            if m["act"] in (0x0C400201, 0x0C400205) and m["floor_h"] == 9577.0 and m["pos"][2] <= -1980.0:
                                break
                            if m["pos"][2] > -1980.0:
                                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.0, -1.0, 90)
                                pad = GamePad(0, sx, sy)
                            else:
                                pad = GamePad(0, 0, 0)
                            g.step_game(pad)
                            settle.append((pad.button, pad.stick_x, pad.stick_y))
                        full_t23 = pads_t22 + p23 + settle
                        print(f"\n*** SUCCESS!! CONTINUOUS FRAME-0 -> ASCENT23 (Y=9577) IN {len(full_t23)} INPUTS!! ***")
                        sf.export_and_dual_verify(gen, full_t23, OUT_T23_M64, raw_t22)
                        return
                    if info.get("max_y", 0) > best[0]:
                        best = (info.get("max_y", 0), (wait_f, aim_x, dive_z, rd, info))
    print(f"Best T23 attempt: max_y={best[0]:.1f} params={best[1]}")
    if best[1]:
        wf, ax, dz, rd, _ = best[1]
        solve_t23_mole_ladder(gen, g, t22_snap, len(pads_t22), wait_f=wf, aim_x=ax, dive_z=dz, roll_delay=rd, verbose=True)


if __name__ == "__main__":
    main()
