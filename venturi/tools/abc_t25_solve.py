#!/usr/bin/env python3
"""Zero-reference, zero-RAM-edit, 0-A-press closed-loop forward solver for Trial 25:
Ascent24 (Y=10,177) -> bhvTTCMovingBar staircase:
  slot 104 (top Y=10,327, Ascent25)
  -> slot 103 (top Y=10,477, Ascent26)
  -> slot 102 (top Y=10,627)
  -> Ascent27 (flat deck Y=10,777.0, X=[-935, 465], Z=[-7899, -5499]).

Core 0xA SM64 mechanics:
1. Air-braked dive + rollout from Ascent24 (Y=10,177) clears lowerWall (Y+30 > 10,327 at apex 10,305)
   onto slot 104 during its act==2 extension/bounce window.
2. 1-frame Moving-Edge Freefall Air-Dive Recapture:
   Stepping off a moving bar's south edge (Z_front = oPosZ + 10) right as the bar accelerates south
   (dZ >= +14 u/f during act==2 extension or bounce #1/#2) enters ACT_FREEFALL (vel[1] == 0).
   Pressing B in ACT_FREEFALL triggers an air-dive with vel[1] == 0 -> -4; on the very next frame,
   the southward-moving bar catches Mario cleanly in ACT_DIVE_SLIDE (zero runway required!).
3. North-curved ACT_DIVE_SLIDE + B rollout (ACT_FORWARD_ROLLOUT, peak +128u -> clears +150u lowerWall)
   transfers cleanly across each +150u vertical / +150u horizontal step:
   s104 (10,327) -> s103 (10,477) -> s102 (10,627) -> Ascent27 (10,777.0), 0 A-presses, 0 pauses, hp=640.
"""

from __future__ import annotations

import hashlib
import math
import struct
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(TOOLS_DIR / "jp_port"))

import abc_t18_backward_shoot as bs
import abc_t18_inspect as ins
import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

MAIN_VENTURI = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi")
T24B_M64 = MAIN_VENTURI / "runs/abc_trials/neon_continuous_t24b_0xa.m64"
WASM_PATH = MAIN_VENTURI / "runs/abc_trials/sm64_headless_abc_trials.wasm"
OUT_ABC = MAIN_VENTURI / "runs/abc_trials/neon_continuous_t25_0xa.m64"
OUT_SHARED = MAIN_VENTURI / "runs/ds_swarm/shared_notes/neon_continuous_t25_0xa.m64"

BTN_A = jc.A_BTN
BTN_B = jc.B_BTN
ACT_FREEFALL = 0x0100088C
ACT_DIVE = 0x0188088A
ACT_DIVE_SLIDE = 0x00880456


def write_m64(path: Path, header: bytes, pads: list[tuple[int, int, int]]) -> None:
    assert all((b & BTN_A) == 0 for b, _, _ in pads), "FORBIDDEN A-PRESS DETECTED!"
    hdr = bytearray(header[:1024])
    struct.pack_into("<I", hdr, 0x18, len(pads))
    struct.pack_into("<I", hdr, 0x0C, len(pads) * 2)
    body = b"".join(struct.pack(">Hbb", b, sx, sy) for b, sx, sy in pads)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(hdr) + body)


def step(g, pad: GamePad, pads: list[tuple[int, int, int]]) -> dict:
    assert (pad.button & BTN_A) == 0, "FORBIDDEN A-PRESS!"
    g.step_game(pad)
    pads.append((pad.button, pad.stick_x, pad.stick_y))
    return ins.read_mario_ext(g)


def hop_bar_flex(
    gen: SM64GameGenerator,
    g,
    snap_bar,
    bar_slot: int,
    next_y: float,
    next_x_min: float,
    next_bar_slot: int | None,
    max_yield: int = 12,
):
    """Transfer from grounded on `bar_slot` across +150u vertical / +150u horizontal gap to `next_y`."""
    jc.restore_mutable(gen, g, snap_bar)
    o_bar = ins.read_obj(g, bar_slot)
    cx = o_bar["pos"][0]
    tm0 = o_bar["timer"]
    trig_cands: list[int] = []
    if o_bar["act"] == 2 and tm0 <= 10:
        trig_cands += list(range(max(tm0, 3), 10))
    if o_bar["act"] == 2 and tm0 <= 24:
        trig_cands += [18, 19, 20, 21, 22, 23, 24]
    if o_bar["act"] == 2 and tm0 <= 33:
        trig_cands += [29, 30, 31, 32, 33]
    seen = set()
    yielded = 0
    for tm_trig in trig_cands:
        for tx_off in (-15.0, -40.0, -65.0):
            for s_dx, s_dz in ((0.55, 0.84), (0.75, 0.66), (0.88, 0.47)):
                for sd in (2, 3, 4, 5, 6):
                    for roll_dz in (-0.94, -0.5, 0.0):
                        jc.restore_mutable(gen, g, snap_bar)
                        m = ins.read_mario_ext(g)
                        pads: list[tuple[int, int, int]] = []
                        freefell = False
                        rolled = False
                        prev_b = 0
                        sf = 0
                        for _ in range(60):
                            x, y, z = m["pos"]
                            ob = ins.read_obj(g, bar_slot)
                            zf = ob["pos"][2] + 10.0
                            if y < next_y - 250.0 or m["health"] < 640:
                                break
                            if y >= next_y - 0.5 and m["floor_h"] >= next_y - 0.5 and x >= next_x_min - 5.0:
                                ok = True
                                if next_bar_slot is None:
                                    # Walk safely inward on Ascent27 and settle in ACT_IDLE
                                    for _ in range(15):
                                        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, 0.0, 127)
                                        m = step(g, GamePad(0, sx, sy), pads)
                                        if m["pos"][1] < next_y - 1.0:
                                            ok = False
                                            break
                                    for _ in range(15):
                                        m = step(g, GamePad(0, 0, 0), pads)
                                else:
                                    for _ in range(2):
                                        m = step(g, GamePad(0, 0, 0), pads)
                                        if m["pos"][1] < next_y - 1.0:
                                            ok = False
                                            break
                                if ok:
                                    onext = ins.read_obj(g, next_bar_slot) if next_bar_slot else None
                                    key = (len(pads), round(m["pos"][2], -1), onext["timer"] if onext else 0)
                                    if key not in seen:
                                        seen.add(key)
                                        yielded += 1
                                        yield pads, m, jc.dump_mutable(gen, g)
                                        if yielded >= max_yield:
                                            return
                                break
                            if not freefell:
                                if m["act"] == ACT_FREEFALL:
                                    freefell = True
                                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.0, -1.0, 127)
                                    pad = GamePad(BTN_B, sx, sy)
                                    prev_b = BTN_B
                                elif ob["act"] == 2 and ob["timer"] < tm_trig:
                                    tx = cx + tx_off
                                    tz = zf - 8.0
                                    dx, dz = tx - x, tz - z
                                    dist = math.hypot(dx, dz)
                                    sx, sy = (
                                        bs.stick_for_world_dir(
                                            m["cam_yaw"], dx, dz, min(127, max(40, int(dist * 6)))
                                        )
                                        if dist > 3
                                        else (0, 0)
                                    )
                                    pad = GamePad(0, sx, sy)
                                    prev_b = 0
                                else:
                                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], s_dx, s_dz, 127)
                                    pad = GamePad(0, sx, sy)
                                    prev_b = 0
                            elif not rolled:
                                if m["act"] == ACT_DIVE_SLIDE:
                                    sf += 1
                                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -0.25, -1.0, 127)
                                    btn = BTN_B if (sf >= sd and prev_b == 0) else 0
                                    if btn:
                                        rolled = True
                                    pad = GamePad(btn, sx, sy)
                                    prev_b = btn
                                else:
                                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.0, -1.0, 127)
                                    pad = GamePad(0, sx, sy)
                                    prev_b = 0
                            else:
                                sx, sy = bs.stick_for_world_dir(
                                    m["cam_yaw"], 0.35 if roll_dz < -0.7 else 1.0, roll_dz, 127
                                )
                                pad = GamePad(0, sx, sy)
                                prev_b = 0
                            m = step(g, pad, pads)


def solve_t25() -> None:
    raw = T24B_M64.read_bytes()
    header = raw[:1024]
    prefix_pads = list(struct.iter_unpack(">Hbb", raw[1024:]))
    wasm_path = WASM_PATH if WASM_PATH.exists() else ins.WASM
    gen = SM64GameGenerator(wasm_path.read_bytes())
    g = gen.create_game()
    for b, sx, sy in prefix_pads:
        g.step_game(GamePad(b, sx, sy))
    m0 = ins.read_mario_ext(g)
    print(f"Loaded T24B prefix ({len(prefix_pads)}f): pos={tuple(round(v, 2) for v in m0['pos'])}, hp={m0['health']}")

    # 1-punch RNG dial + 315f neutral wait aligns all 3 TTC Moving Bars (104 -> 103 -> 102) in act==2!
    pads_pre: list[tuple[int, int, int]] = []
    step(g, GamePad(BTN_B, 0, 0), pads_pre)
    for _ in range(10 + 315):
        step(g, GamePad(0, 0, 0), pads_pre)

    # Board s104 (Y=10,327, Ascent25) via air-braked dive + rollout from Ascent24
    m = ins.read_mario_ext(g)
    dived = False
    rolled = False
    for _ in range(72):
        x, y, z = m["pos"]
        if y >= 10326.5 and m["floor_h"] >= 10326.5:
            for _ in range(3):
                m = step(g, GamePad(0, 0, 0), pads_pre)
            break
        if not dived:
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -2144.0 - x, -6890.0 - z, 127)
            btn = BTN_B if (x >= -2660 and m["fvel"] >= 29.0) else 0
            if btn:
                dived = True
            pad = GamePad(btn, sx, sy)
        elif not rolled:
            if m["act"] == ACT_DIVE:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, 0.0, 127)
                pad = GamePad(0, sx, sy)
            else:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, -0.15, 127)
                btn = BTN_B if (m["act"] == ACT_DIVE_SLIDE and x >= -2200) else 0
                if btn:
                    rolled = True
                pad = GamePad(btn, sx, sy)
        else:
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, -0.15, 127)
            pad = GamePad(0, sx, sy)
        m = step(g, pad, pads_pre)

    assert m["pos"][1] >= 10326.5 and m["floor_h"] >= 10326.5, "Failed to land on s104!"
    snap4 = jc.dump_mutable(gen, g)
    print(f"  [Ascent25] s104 landed at f{len(prefix_pads)+len(pads_pre)} pos=({m['pos'][0]:.1f},{m['pos'][1]:.1f},{m['pos'][2]:.1f})")

    for p3, m3, snap3 in hop_bar_flex(gen, g, snap4, 104, 10477.0, -1641.0, 103, max_yield=12):
        for p2, m2, snap2 in hop_bar_flex(gen, g, snap3, 103, 10627.0, -1288.0, 102, max_yield=12):
            for p27, m27, _ in hop_bar_flex(gen, g, snap2, 102, 10777.0, -935.0, None, max_yield=1):
                new_pads = pads_pre + p3 + p2 + p27
                full_pads = prefix_pads + new_pads
                # Clean Frame-0 WASM verification
                g2 = gen.create_game()
                max_y = -1e9
                for b, sx, sy in full_pads:
                    assert (b & BTN_A) == 0, "FORBIDDEN A-PRESS!"
                    g2.step_game(GamePad(b, sx, sy))
                    max_y = max(max_y, ins.read_mario_ext(g2)["pos"][1])
                me = ins.read_mario_ext(g2)
                print("\n=== FRAME-0 WASM VERIFY (TRIAL 25 / ASCENT27) ===")
                print(f"  total_frames={len(full_pads)} (+{len(new_pads)}f from T24B)")
                print(
                    f"  end pos=({me['pos'][0]:.3f}, {me['pos'][1]:.3f}, {me['pos'][2]:.3f}) "
                    f"floor={me['floor_h']:.1f} max_y={max_y:.1f} act={me['act']:#010x} hp={me['health']}"
                )
                assert me["pos"][1] >= 10776.5 and me["floor_h"] >= 10776.5
                assert -935.0 <= me["pos"][0] <= 465.0 and -7899.0 <= me["pos"][2] <= -5499.0
                assert me["health"] == 640
                write_m64(OUT_ABC, header, full_pads)
                write_m64(OUT_SHARED, header, full_pads)
                sha = hashlib.sha256(OUT_ABC.read_bytes()).hexdigest()
                print(f"  Exported: {OUT_ABC}\n  Exported: {OUT_SHARED}\n  SHA-256: {sha}")
                return
    raise RuntimeError("Trial 25 solver failed to find a complete s104 -> s103 -> s102 -> Ascent27 chain")


if __name__ == "__main__":
    solve_t25()
