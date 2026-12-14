#!/usr/bin/env python3
"""Exact empirical feasible entry box measurement for Trial 18A (Bob-omb 131) and 18B (Goomba 120 + Bob-omb 119)."""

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
import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator


def skim_and_cross_pad(m: dict, state: dict) -> GamePad:
    """Pure closed-loop controller (zero frame numbers, zero reference!) from ACT_DIVE_PICKING_UP
    holding 1.8x Bob-omb 131 -> skim Z=6001 -> grounded cliff exit -> freefall -> Ground Pound -> X<=1266."""
    x, y, z = m["pos"]
    btn = 0
    if m["act"] == 0x0188088a:  # still airborne diving onto deck after grab
        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.85, 1.0, 127)
        return GamePad(0, sx, sy)

    if x > 2544.0:
        # Approach-to-cliff phase: when within ~280u of X=2544, pull strongly +Z on air frames
        # so Mario lands solidly at Z >= 6008 on the LAST ground frame before X=2544 (giving vy=0.0 at cliff exit!).
        if m["act"] == 0x00000385:  # ACT_DIVE_PICKING_UP
            dz = 0.16 if z < 6002.0 else -0.10
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, dz, 127)
        elif x <= 2760.0:
            if m["floor_h"] == 6359.0:
                if x <= 2615.0:
                    # On last frame(s) before cliff X=2544: stay grounded (neutral or slight +Z) so we exit cliff with vy=0!
                    return GamePad(0, 0, 0)
                else:
                    # Drop off once more to keep resetting ACT_FREEFALL_LAND timer before final approach
                    dz = -0.25 if z > 6002.0 else 0.16
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, dz, 127)
            else:
                # Airborne near cliff: snap strongly +Z back onto deck!
                dz = 1.6 if z < 6003.0 else 0.65
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, dz, 127)
        elif m["floor_h"] == 6359.0:
            dz = -0.35 if z > 6002.5 else (-0.05 if z > 6001.6 else 0.16)
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, dz, 127)
        else:
            dz = 0.85 if (y <= 6347.0 or z < 5999.2) else (0.45 if z < 6000.0 else 0.16)
            sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, dz, 127)
        return GamePad(0, sx, sy)
    else:
        # Past X=2544 cliff!
        # Freefall until Y <= 6248 (8 frames from vy=0 at Y=6359 -> Y=6247!), while pulling (-X, +Z)
        # Wait: stick (-127, +34) in cam=16384 is dx=-0.27, dz=+0.96 -> keeps fv=-16 AND builds vz=+9.5!
        state["cliff_frames"] = state.get("cliff_frames", 0) + 1
        dz = 2.8 if z < 6065.0 else 0.20
        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -1.0, dz, 127)
        if not state.get("gp_pressed", False) and (y <= 6248.0 or state["cliff_frames"] >= 9):
            btn = jc.Z_TRIG
            state["gp_pressed"] = True
        return GamePad(btn, sx, sy)


def test_post_regrab_box(gen, g, snap_5991):
    print("\n=== B_18A_post_regrab (closed-loop skim + grounded cliff exit + GP -> land X<=1266, Y=6359) ===")
    def run_one(x0: float, z0: float, yaw0: int) -> tuple[bool, dict]:
        jc.restore_mutable(gen, g, snap_5991)
        bs.poke_f32(g, bs.MARIO_POS, x0)
        bs.poke_f32(g, bs.MARIO_POS + 8, z0)
        bs.poke_u16(g, bs.MARIO_FACE_YAW, yaw0)
        st = {}
        for s in range(130):
            m = ins.read_mario_ext(g)
            x, y, z = m["pos"]
            if x <= 1266.0 and y >= 6359.0 and abs(y - m["floor_h"]) < 0.1 and m["floor_h"] == 6359.0:
                return True, {"steps": s, "land_x": round(x, 1), "land_z": round(z, 1)}
            if y < 6050.0 or m["held_slot"] != 131:
                return False, {"fail_s": s, "pos": [round(v, 1) for v in m["pos"]], "act": hex(m["act"]), "hold": m["held_slot"]}
            pad = skim_and_cross_pad(m, st)
            g.step_game(pad)
        return False, {"timeout": True}

    x_ok = []
    for x0 in range(2900, 5501, 100):
        ok, info = run_one(float(x0), 6002.1, 16211)
        if ok:
            x_ok.append((x0, info["land_x"]))
    print(f"  X_start pass: {len(x_ok)}/27 | range=[{x_ok[0][0] if x_ok else None}, {x_ok[-1][0] if x_ok else None}]")
    print(f"    samples: {x_ok[:4]} ... {x_ok[-4:]}")

    z_ok = [z for z in range(5997, 6015) if run_one(4125.0, float(z), 16211)[0]]
    yaw_ok = [y for y in range(15400, 16801, 50) if run_one(4125.0, 6002.1, y)[0]]
    print(f"  Z_start pass @ X=4125, yaw=16211: {z_ok}")
    print(f"  yaw_start pass @ X=4125, Z=6002.1: [{yaw_ok[0] if yaw_ok else None}, {yaw_ok[-1] if yaw_ok else None}] ({len(yaw_ok)} vals)")


def test_drop_to_land_box(gen, g, snap_5982):
    print("\n=== B_18A_drop (from fuse=151 hold-idle -> auto-drop -> expanding-bomb edge push -> dive regrab -> skim -> GP -> LAND!) ===")
    b131_base = jc.US["gObjectPool"] + 131 * jc.OBJECT_SIZE

    def run_drop(x_drop: float, z_drop: float, yaw_drop: int, dive_step: int = 6, dgt: int = 0, rng_xor: int = 0) -> tuple[bool, str]:
        jc.restore_mutable(gen, g, snap_5982)
        m0 = ins.read_mario_ext(g)
        o0 = ins.read_obj(g, 131)
        dx = x_drop - m0["pos"][0]
        dz = z_drop - m0["pos"][2]
        bs.poke_f32(g, bs.MARIO_POS, x_drop)
        bs.poke_f32(g, bs.MARIO_POS + 8, z_drop)
        bs.poke_u16(g, bs.MARIO_FACE_YAW, yaw_drop)
        # Shift held Bob-omb consistently with Mario!
        ang = yaw_drop * (2.0 * math.pi / 65536.0)
        bs.poke_f32(g, b131_base + jc.OBJ_oPosX, x_drop + 100.0 * math.sin(ang))
        bs.poke_f32(g, b131_base + jc.OBJ_oPosZ, z_drop + 100.0 * math.cos(ang))
        bs.poke_i32(g, b131_base + ins.OBJ_oMoveAngleYaw, yaw_drop)
        if dgt:
            bs.poke_u32(g, jc.US["gGlobalTimer"], m0["gt"] + dgt)
        if rng_xor:
            bs.poke_u16(g, jc.US["gRandomSeed16"], m0["rng"] ^ rng_xor)

        grabbed = False
        st = {}
        for s in range(140):
            m = ins.read_mario_ext(g)
            x, y, z = m["pos"]
            if x <= 1266.0 and y >= 6359.0 and abs(y - m["floor_h"]) < 0.1 and m["floor_h"] == 6359.0:
                return True, f"LANDED s={s} X={x:.1f} Z={z:.1f}"
            if y < 6050.0:
                return False, f"FELL s={s} pos=({x:.1f},{y:.1f},{z:.1f}) act={hex(m['act'])} h={m['held_slot']}"

            if not grabbed:
                if s >= 2 and m["held_slot"] == 131:
                    grabbed = True
                    r = bs.read_f32(g, b131_base + 0x1F8)
                    if r < 116.0:
                        return False, f"EARLY_GRAB r={r:.1f} s={s}"
                else:
                    o = ins.read_obj(g, 131)
                    if o is None:
                        return False, f"EXPLODED s={s} pos=({x:.1f},{y:.1f},{z:.1f}) act={hex(m['act'])}"
                    if s <= 1:
                        pad = GamePad(0, 0, 0)
                    elif s < dive_step - 1:
                        # Walk almost straight +X (+0.06 Z) -> expanding Bob-omb pushes Mario cleanly off Z=6001!
                        # If Mario is still slightly north of Z=6002 on s=2, nudge tiny -Z to reach edge cleanly.
                        walk_dz = -0.15 if (s == 2 and z > 6002.5) else 0.06
                        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, walk_dz, 127)
                        pad = GamePad(0, sx, sy)
                    else:
                        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 0.85, 1.0, 127)
                        pad = GamePad(jc.B_BTN if s == dive_step else 0, sx, sy)
                    g.step_game(pad)
                    continue

            if m["held_slot"] != 131:
                return False, f"DROPPED s={s} pos=({x:.1f},{y:.1f},{z:.1f}) act={hex(m['act'])}"
            pad = skim_and_cross_pad(m, st)
            g.step_game(pad)
        return False, "TIMEOUT"

    for ds in (5, 6, 7):
        ok, msg = run_drop(4139.62, 6016.38, 16384, dive_step=ds)
        print(f"  baseline (4139.6, 6016.4, yaw=16384) dive_step={ds}: ok={ok} {msg}")

    x_ok = [xd for xd in range(3200, 5401, 50) if run_drop(float(xd), 6016.38, 16384)[0]]
    z_ok = [round(6005.0 + 1.0 * k, 1) for k in range(30) if run_drop(4139.62, 6005.0 + 1.0 * k, 16384)[0]]
    yaw_ok = [yd for yd in range(15000, 17501, 100) if run_drop(4139.62, 6016.38, yd)[0]]
    gt_ok = sum(1 for dgt in range(64) if run_drop(4139.62, 6016.38, 16384, dgt=dgt)[0])
    rng_ok = sum(1 for k in range(32) if run_drop(4139.62, 6016.38, 16384, rng_xor=k * 137 + 1)[0])
    print(f"  Feasible X_drop (Z=6016.4, yaw=16384): {len(x_ok)}/45 -> [{x_ok[0] if x_ok else None}, {x_ok[-1] if x_ok else None}]")
    print(f"    X_drop sample: {x_ok[:10]} ... {x_ok[-5:]}")
    print(f"  Feasible Z_drop (X=4139.6, yaw=16384): {len(z_ok)}/30 -> {z_ok}")
    print(f"  Feasible yaw_drop (X=4139.6, Z=6016.4): {len(yaw_ok)}/26 -> [{yaw_ok[0] if yaw_ok else None}, {yaw_ok[-1] if yaw_ok else None}]")
    print(f"  GT invariance: {gt_ok}/64 | RNG invariance: {rng_ok}/32")


def main():
    gen = SM64GameGenerator(ins.WASM.read_bytes())
    snaps, _ = bs.find_bobomb_scale_and_fuse_offsets(gen)
    g = gen.create_game()
    test_post_regrab_box(gen, g, snaps[5991])
    test_drop_to_land_box(gen, g, snaps[5982])


if __name__ == "__main__":
    main()
