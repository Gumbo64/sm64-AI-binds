#!/usr/bin/env python3
"""Zero-reference, zero-RAM-edit, 0-A-press closed-loop controller for Trial 19:
Ascent18 (Y=6588) -> Chuckya 130 wake-up dip + ledge-grab -> dive-rollout grab -> throw onto Ascent19 (Y=6876).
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

OUT_T19_M64 = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t19_0xa.m64")
CHUCKYA_HOME = (-5898.0, 6876.0, 6801.0)


def solve_t19_chuckya_ascent19(
    gen: SM64GameGenerator,
    prefix_pads: list[tuple[int, int, int]],
    dive_z_offset: float = 420.0,
    cx_go: float = -4600.0,
    lip_mag: int = 56,
    verbose: bool = True,
) -> tuple[bool, list[tuple[int, int, int]], dict]:
    g = gen.create_game()
    for fields in prefix_pads:
        g.step_game(GamePad(*fields))

    new_pads: list[tuple[int, int, int]] = []
    f_start = len(prefix_pads)

    def step(pad: GamePad):
        assert (pad.button & jc.A_BTN) == 0, "FORBIDDEN A PRESS!"
        g.step_game(pad)
        new_pads.append((pad.button, pad.stick_x, pad.stick_y))
        return ins.read_mario_ext(g)

    m = ins.read_mario_ext(g)
    phase = "APPROACH_LIP"
    woke_chuckya = False
    grabbed = False
    thrown = False
    rolled = False
    dip_frames = 0

    for t in range(550):
        f = f_start + t
        x, y, z = m["pos"]
        c130 = ins.read_obj(g, 130)
        if y < 6300.0:
            if verbose:
                print(f"  [T19] FAIL fell at f{f} phase={phase} M=({x:.1f},{y:.1f},{z:.1f}) act={hex(m['act'])}")
            return False, new_pads, {"reason": "fell", "phase": phase, "f": f}

        # Success: grounded & standing on Ascent19 (Y=6876, X<=-3934)!
        if thrown and x <= -3950.0 and y >= 6876.0 and abs(y - m["floor_h"]) < 0.1 and m["floor_h"] == 6876.0 and m["act"] in (0x0C400201, 0x0C400205, 0x04000440, 0x0C00023D, 0x0C000232):
            if verbose:
                print(f"  [T19] f{f} *** LANDED GROUNDED ON ASCENT19 (Y=6876)!! *** M=({x:.1f},{y:.1f},{z:.1f}) hp={m['health']} act={hex(m['act'])}")
            return True, new_pads, {"end_frame": f, "pos": m["pos"], "hp": m["health"], "act": hex(m["act"])}

        if phase == "APPROACH_LIP":
            tx, tz = -3922.0, 6460.0
            if x <= -3880.0 and z >= 6420.0:
                if verbose:
                    print(f"  [T19] f{f} Reached X=-3934 lip! M=({x:.1f},{y:.1f},{z:.1f}) yaw={m['yaw']} fv={m['fvel']:.1f}")
                phase = "SLIP_AND_WAKE"
                continue
            if x > -3750.0:
                dx, dz = -3840.0 - x, 6350.0 - z
            else:
                dx, dz = tx - x, tz - z
            mag = lip_mag if x < -3600.0 else 127
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, dz, mag)
            m = step(GamePad(0, sx, sy))
            continue

        if phase == "SLIP_AND_WAKE":
            if m["act"] == 0x0800034B:  # ACT_LEDGE_GRAB!
                if verbose:
                    print(f"  [T19] f{f} LEDGE GRAB! M=({x:.1f},{y:.1f},{z:.1f}) woke={woke_chuckya} c130.sub={c130['sub']} c130.x={c130['pos'][0]:.1f}")
                phase = "CLIMB_LEDGE"
                continue
            ldist = math.hypot(x - CHUCKYA_HOME[0], z - CHUCKYA_HOME[2])
            if c130["sub"] != 3 or ldist < 1899.5:
                woke_chuckya = True
            if m["floor_h"] == 6588.0:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -0.18, 1.0, lip_mag)
                m = step(GamePad(0, sx, sy))
            else:
                dip_frames += 1
                if not woke_chuckya and dip_frames < 8:
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.35, 127)
                else:
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, 0.15, 127)
                m = step(GamePad(0, sx, sy))
            continue

        if phase == "CLIMB_LEDGE":
            if m["act"] in (0x0800034B, 0x0000054C):
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, 0.0, 127)
                m = step(GamePad(0, sx, sy))
            elif m["act"] == 0x0000054D:
                # Neutral during ACT_LEDGE_CLIMB_SLOW_2 so Mario stands up at X=-3908.8 (lateral_dist=1989 < 2000!)
                m = step(GamePad(0, 0, 0))
            else:
                if verbose:
                    print(f"  [T19] f{f} CLIMBED BACK ONTO ASCENT18! M=({x:.1f},{y:.1f},{z:.1f}) c130=({c130['pos'][0]:.1f},{c130['pos'][2]:.1f}) sub={c130['sub']}")
                phase = "LURE_AND_ROLLOUT_GRAB"
            continue

        if phase == "LURE_AND_ROLLOUT_GRAB":
            if m["act"] == 0x00020370:  # ACT_GRABBED!
                grabbed = True
                if verbose:
                    print(f"  [T19] f{f} GRABBED BY CHUCKYA 130!! M=({x:.1f},{y:.1f},{z:.1f}) c130=({c130['pos'][0]:.1f},{c130['pos'][2]:.1f})")
                phase = "RIDE_THROW"
                continue
            cx, cy, cz = c130["pos"]
            # Wait neutral at (-3910, Z=6740) while Chuckya charges to the lip!
            if cx < cx_go:
                m = step(GamePad(0, 0, 0))
                continue

            # Chuckya is approaching (-3936.4, 6876.0, 7337.7)!
            # Hug X=-3934 running north; at cz - z <= dive_z_offset, step 1u off X=-3934 into FREEFALL -> air-dive (B, vy=-4) -> pull +X to land in 1f (ACT_DIVE_SLIDE) -> B rollout straight into Chuckya's grab!
            if m["act"] == 0x0100088C:  # ACT_FREEFALL (1 frame off lip!) -> press B to air-dive (vy=-4)!
                if verbose:
                    print(f"  [T19] f{f} AIR-DIVE OFF LIP! M=({x:.1f},{z:.1f}) fv={m['fvel']:.1f} yaw={m['yaw']} c130=({cx:.1f},{cz:.1f})")
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -0.10, 1.0, 127)
                m = step(GamePad(jc.B_BTN, sx, sy))
                continue
            if m["act"] == 0x0188088A:  # ACT_DIVE -> pull +X slightly back onto Y=6588 for instant 1-frame landing!
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.45, 1.0, 127)
                m = step(GamePad(0, sx, sy))
                continue
            if m["act"] == 0x00880456:  # ACT_DIVE_SLIDE -> press B with mild +X so Mario enters rollout on EAST face of X=-3934 wall!
                rolled = True
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.40, 1.0, 127)
                m = step(GamePad(jc.B_BTN, sx, sy))
                continue
            if m["act"] == 0x010008A6:  # ACT_FORWARD_ROLLOUT -> stay on EAST face (X=-3884) hugging the wall right under Chuckya!
                dx_r = 1.0 if x < -3910.0 else (-0.85 if x > -3882.0 else 0.0)
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx_r, 0.6, 127)
                m = step(GamePad(0, sx, sy))
                continue

            # Ground sprint north along X=-3933, then step gently (dx=-0.10 -> yaw~65100!) 1u off X=-3934 into FREEFALL!
            if (cz - z) <= dive_z_offset and m["fvel"] >= 18.0:
                dx = -0.10
            else:
                dx = max(-0.14, min(0.12, (-3933.2 - x) * 0.02))
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, 1.0, 127)
            m = step(GamePad(0, sx, sy))
            continue

        if phase == "RIDE_THROW":
            if m["act"] == 0x010208BD:  # ACT_THROWN_FORWARD!
                if not thrown and verbose:
                    print(f"  [T19] f{f} THROWN BY CHUCKYA 130!! M=({x:.1f},{y:.1f},{z:.1f}) yaw={m['yaw']} vy={m['vel'][1]:.1f}")
                thrown = True
            m = step(GamePad(0, 0, 0))
            if thrown and m["floor_h"] == 6588.0 and abs(y - 6588.0) < 0.1:
                if verbose:
                    print(f"  [T19] f{f} Thrown back onto Ascent18 (wrong yaw?): M=({x:.1f},{y:.1f},{z:.1f}) yaw={m['yaw']}")
                return False, new_pads, {"reason": "thrown_wrong_dir", "pos": m["pos"], "yaw": m["yaw"]}
            continue

    return False, new_pads, {"reason": "timeout", "phase": phase}


def main():
    gen = SM64GameGenerator(ins.WASM.read_bytes())
    raw_t18 = sf.OUT_T18_M64.read_bytes()[1024:]
    prefix_t18 = list(struct.iter_unpack(">Hbb", raw_t18))
    raw_t17 = ins.T17_M64.read_bytes()[1024:]
    print(f"Loaded verified Ascent18 prefix: {len(prefix_t18)} inputs")

    for lm in (60,):
        for cx_go in (-4550.0, -4750.0, -4350.0):
            for dz_off in (480.0, 440.0, 400.0, 360.0, 320.0):
                ok, pads_t19, info = solve_t19_chuckya_ascent19(
                    gen, prefix_t18, dive_z_offset=dz_off, cx_go=cx_go, lip_mag=lm, verbose=(dz_off == 440.0)
                )
                if ok:
                    print(f"[T19 RESULT lm={lm} cx_go={cx_go} dz_off={dz_off}] ok={ok} len={len(pads_t19)} info={info}")
                    full_t19 = prefix_t18 + pads_t19
                    g = gen.create_game()
                    for p in full_t19:
                        g.step_game(GamePad(*p))
                    settle = []
                    for _ in range(30):
                        m = ins.read_mario_ext(g)
                        if m["act"] in (0x0C400201, 0x0C400205) and m["floor_h"] == 6876.0:
                            break
                        pad = GamePad(0, 0, 0)
                        g.step_game(pad)
                        settle.append((0, 0, 0))
                    full_t19 = full_t19 + settle
                    print(f"\n*** SUCCESS!! CONTINUOUS FRAME-0 -> ASCENT19 (Y=6876) IN {len(full_t19)} INPUTS!! ***")
                    sf.export_and_dual_verify(gen, full_t19, OUT_T19_M64, raw_t17)
                    return
                elif dz_off == 440.0:
                    print(f"[T19 RESULT lm={lm} cx_go={cx_go} dz_off={dz_off}] ok={ok} len={len(pads_t19)} info={info}")


if __name__ == "__main__":
    main()
