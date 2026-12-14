#!/usr/bin/env python3
"""Diagnostic empirical feasible entry box + RNG/GT invariance suite for ABC Trials 20C, 21, 22, 23.
Measures exact RNG invariance (32 seeds), gGlobalTimer invariance (all 64 mod-64 offsets),
and geometric perturbation tolerances (dX, dZ, dYaw) directly on authentic full savestates
from verified neon_continuous_t23_0xa.m64 (diagnostic RAM pokes ONLY; never exports inputs).
"""

from __future__ import annotations

import ctypes
import math
import struct
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(TOOLS_DIR / "jp_port"))

import abc_t18_inspect as ins
import abc_t23_solve_forward as t23
import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

T23_M64 = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t23_0xa.m64")

RNG_SEEDS_32 = [(i * 2049 + 0x1357) & 0xFFFF for i in range(32)]


def poke_rng_gt(g, rng: int | None = None, gt: int | None = None):
    base = jc._base_ptr(g)
    if rng is not None:
        ctypes.c_uint16.from_address(base + jc.US["gRandomSeed16"]).value = rng & 0xFFFF
    if gt is not None:
        ctypes.c_uint32.from_address(base + jc.US["gGlobalTimer"]).value = gt & 0xFFFFFFFF


def poke_mario_delta(g, dx: float = 0.0, dy: float = 0.0, dz: float = 0.0, dyaw: int = 0):
    base = jc._base_ptr(g) + jc.US["gMarioStates"]
    x, y, z = struct.unpack("<3f", ctypes.string_at(base + jc.MARIO_pos, 12))
    ctypes.memmove(base + jc.MARIO_pos, struct.pack("<3f", x + dx, y + dy, z + dz), 12)
    if dyaw != 0:
        yaw = struct.unpack("<h", ctypes.string_at(base + jc.MARIO_faceAngle + 2, 2))[0]
        ny = ((yaw + dyaw + 32768) % 65536) - 32768
        ctypes.memmove(base + jc.MARIO_faceAngle + 2, struct.pack("<h", ny), 2)


def replay_segment(gen, g, snap, seg_pads, goal_fn, rng=None, gt_delta=None, dx=0.0, dz=0.0, dyaw=0) -> bool:
    jc.restore_mutable(gen, g, snap)
    m0 = ins.read_mario_ext(g)
    if rng is not None:
        poke_rng_gt(g, rng=rng)
    if gt_delta is not None:
        poke_rng_gt(g, gt=(m0["gt"] + gt_delta) & 0xFFFFFFFF)
    if dx != 0.0 or dz != 0.0 or dyaw != 0:
        poke_mario_delta(g, dx=dx, dz=dz, dyaw=dyaw)
    for p in seg_pads:
        g.step_game(GamePad(*p))
        if goal_fn(ins.read_mario_ext(g)):
            return True
    return goal_fn(ins.read_mario_ext(g))


def measure_open_loop_segment(name: str, gen, g, snap, seg_pads, goal_fn):
    rng_pass = sum(1 for s in RNG_SEEDS_32 if replay_segment(gen, g, snap, seg_pads, goal_fn, rng=s))
    gt_pass = sum(1 for d in range(64) if replay_segment(gen, g, snap, seg_pads, goal_fn, gt_delta=d))
    gt_ok_mods = [d for d in range(64) if replay_segment(gen, g, snap, seg_pads, goal_fn, gt_delta=d)]
    # Geometric box sweeps (dX, dZ, dYaw)
    dx_ok = [d for d in (-40, -25, -15, -8, -4, 0, 4, 8, 15, 25, 40) if replay_segment(gen, g, snap, seg_pads, goal_fn, dx=float(d))]
    dz_ok = [d for d in (-40, -25, -15, -8, -4, 0, 4, 8, 15, 25, 40) if replay_segment(gen, g, snap, seg_pads, goal_fn, dz=float(d))]
    dyaw_ok = [d for d in (-4096, -2048, -1024, -512, 0, 512, 1024, 2048, 4096) if replay_segment(gen, g, snap, seg_pads, goal_fn, dyaw=d)]
    print(f"\n=== {name} (len={len(seg_pads)}f) ===")
    print(f"  Open-loop RNG invariance: {rng_pass}/32 ({100.0*rng_pass/32:.1f}%)")
    print(f"  Open-loop GT mod-64:      {gt_pass}/64 ({100.0*gt_pass/64:.1f}%)")
    if 0 < gt_pass < 64:
        print(f"    GT passing deltas (first 16): {gt_ok_mods[:16]}")
    print(f"  Open-loop dX pass:        {dx_ok}")
    print(f"  Open-loop dZ pass:        {dz_ok}")
    print(f"  Open-loop dYaw pass:      {dyaw_ok}")
    return {
        "rng_pass": rng_pass,
        "gt_pass": gt_pass,
        "dx_ok": dx_ok,
        "dz_ok": dz_ok,
        "dyaw_ok": dyaw_ok,
    }


def main():
    raw = T23_M64.read_bytes()[1024:]
    pads = list(struct.iter_unpack(">Hbb", raw))
    gen = SM64GameGenerator(ins.WASM.read_bytes())
    g = gen.create_game()

    # Capture authentic full savestates at each milestone boundary
    snaps = {}
    targets = {10252: "T20C_entry", 10675: "T21_entry", 11203: "T22_entry", 11415: "T23_entry"}
    for i, p in enumerate(pads):
        if i in targets:
            snaps[targets[i]] = jc.dump_mutable(gen, g)
            m = ins.read_mario_ext(g)
            print(f"Snapshot {targets[i]:10s} @ f{i}: pos=({m['pos'][0]:.1f},{m['pos'][1]:.1f},{m['pos'][2]:.1f}) act={m['act']:#x} rng={m['rng']:#06x} gt={m['gt']}")
        g.step_game(GamePad(*p))

    # Goal predicates (all require full hp=640 and exact target platform)
    goal_20c = lambda m: m["pos"][2] <= 4420.0 and m["floor_h"] == 7322.0 and abs(m["pos"][1] - 7322.0) < 1.0 and m["health"] >= 640
    goal_21  = lambda m: m["pos"][2] <= 1280.0 and m["floor_h"] == 8612.0 and abs(m["pos"][1] - 8612.0) < 1.0 and m["health"] >= 640
    goal_22  = lambda m: m["pos"][2] <= -310.0 and m["floor_h"] == 9087.0 and abs(m["pos"][1] - 9087.0) < 1.0 and m["health"] >= 640
    goal_23  = lambda m: m["pos"][2] <= -1899.0 and m["floor_h"] == 9577.0 and abs(m["pos"][1] - 9577.0) < 1.0 and m["health"] >= 640

    measure_open_loop_segment("B_20C (Chuckya Wall Bypass)", gen, g, snaps["T20C_entry"], pads[10252:10675], goal_20c)
    measure_open_loop_segment("B_21 (Heave-Ho Leash-Circle + Fling -> Ascent21)", gen, g, snaps["T21_entry"], pads[10675:11203], goal_21)
    measure_open_loop_segment("B_22 (Bookends 128+118 Double Bounce -> Ascent22)", gen, g, snaps["T22_entry"], pads[11203:11415], goal_22)
    measure_open_loop_segment("B_23 (Monty Moles Air-Ladder -> Ascent23)", gen, g, snaps["T23_entry"], pads[11415:11604], goal_23)

    # Also test CLOSED-LOOP RNG resilience for Trial 23 (since Monty Mole hole selection + jump-out uses RNG!)
    print("\n=== B_23 CLOSED-LOOP RNG RESILIENCE (16 seeds, wait_f in 0..24 step 4) ===")
    cl_pass = 0
    for s in RNG_SEEDS_32[:16]:
        jc.restore_mutable(gen, g, snaps["T23_entry"])
        poke_rng_gt(g, rng=s)
        s_snap = jc.dump_mutable(gen, g)
        hit = False
        for wf in (0, 4, 8, 12, 16, 20, 24):
            for rd in (1, 3):
                ok, _, info = t23.solve_t23_mole_ladder(
                    gen, g, s_snap, 11415, wait_f=wf, aim_x=-7144.0, dive_z=-1040.0, roll_delay=rd, verbose=False
                )
                if ok:
                    hit = True
                    break
            if hit:
                break
        if hit:
            cl_pass += 1
    print(f"  Closed-loop T23 RNG pass (w in 0..24, rd in 1,3): {cl_pass}/16 ({100.0*cl_pass/16:.1f}%)")


if __name__ == "__main__":
    main()
