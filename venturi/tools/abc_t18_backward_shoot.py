#!/usr/bin/env python3
"""Backward Diagnostic Shooting for ABC Trials 0xA Trial 18 (Bob-omb 131 + Goomba 120/Bob-omb 119).

Diagnostic probing ONLY (RAM pokes are used solely to sweep perturbations around
authentic savestates and measure empirical feasible entry boxes B_18A / B_18B).
Zero movies are exported by this script.
"""

from __future__ import annotations

import ctypes
import json
import math
import struct
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(TOOLS_DIR / "jp_port"))

import abc_t18_inspect as ins
import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

# Mario struct offsets (US)
MS = jc.US["gMarioStates"]
MARIO_FACE_YAW = MS + jc.MARIO_faceAngle + 2
MARIO_POS = MS + jc.MARIO_pos
MARIO_VEL = MS + jc.MARIO_vel
MARIO_FVEL = MS + jc.MARIO_forwardVel
MARIO_ACT = MS + jc.MARIO_action

# Object struct offsets (US)
OBJ_SCALE_X = 0x2C  # header.gfx.scale[0..2]
OBJ_HITBOX_R = 0x1F8  # wait: let's verify exact offset dynamically!


def poke_f32(game, addr: int, val: float):
    jc.write_bytes(game, addr, struct.pack("<f", val))


def poke_u16(game, addr: int, val: int):
    jc.write_bytes(game, addr, struct.pack("<H", val & 0xFFFF))


def poke_i16(game, addr: int, val: int):
    jc.write_bytes(game, addr, struct.pack("<h", val))


def poke_u32(game, addr: int, val: int):
    jc.write_bytes(game, addr, struct.pack("<I", val & 0xFFFFFFFF))


def poke_i32(game, addr: int, val: int):
    jc.write_bytes(game, addr, struct.pack("<i", val))


def read_f32(game, addr: int) -> float:
    return struct.unpack("<f", ins._read(game, addr, 4))[0]


def read_i32(game, addr: int) -> int:
    return struct.unpack("<i", ins._read(game, addr, 4))[0]


def find_bobomb_scale_and_fuse_offsets(gen: SM64GameGenerator):
    """Capture authentic savestates from reference for diagnostic probing ONLY and verify offsets."""
    raw = ins.REF_M64.read_bytes()[1024:]
    pads = list(struct.iter_unpack(">Hbb", raw))
    g = gen.create_game()
    snaps = {}
    targets = {5981, 5982, 5983, 5984, 5989, 5990, 5991, 6020, 6028, 6554, 6565}
    for i, fields in enumerate(pads[:6570]):
        g.step_game(GamePad(*fields))
        f = i + 1
        if f in targets:
            snaps[f] = jc.dump_mutable(gen, g)
            if f in (5981, 5989, 5991):
                base = jc.US["gObjectPool"] + 131 * jc.OBJECT_SIZE
                buf = ins._read(g, base, jc.OBJECT_SIZE)
                # Find scale floats (1.0 vs 1.8) and hitboxRadius (65 vs 117) and fuseTimer (150/151)
                fvals = [struct.unpack_from("<f", buf, off)[0] for off in range(0, jc.OBJECT_SIZE, 4)]
                ivals = [struct.unpack_from("<i", buf, off)[0] for off in range(0, jc.OBJECT_SIZE, 4)]
                scales = [(hex(off * 4), round(v, 3)) for off, v in enumerate(fvals) if abs(v - 1.8) < 0.05 or abs(v - 117.0) < 0.5 or abs(v - 65.0) < 0.5]
                fuses = [(hex(off * 4), v) for off, v in enumerate(ivals) if 145 <= v <= 165]
                print(f"[OFFSETS f{f}] scales/radii={scales} fuses={fuses}")
    return snaps, pads


def stick_for_world_dir(cam_yaw: int, dx: float, dz: float, mag: int = 127) -> tuple[int, int]:
    """Compute (sx, sy) N64 stick pointing in world (dx, dz) given Lakitu yaw."""
    # SM64: intendedYaw = atan2s(-stickY, stickX) + camYaw
    # where atan2s(z, x) gives yaw where forward = (sin(yaw), cos(yaw)).
    # Specifically: world_yaw = atan2(dx, dz) in SM64 angle units.
    world_ang = math.atan2(dx, dz)
    cam_rad = cam_yaw * (2.0 * math.pi / 65536.0)
    rel = world_ang - cam_rad
    # rel = atan2(stickX, -stickY) => stickX = mag * sin(rel), -stickY = mag * cos(rel)
    sx = int(round(mag * math.sin(rel)))
    sy = int(round(-mag * math.cos(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def probe_18a_cliff_terminal(gen: SM64GameGenerator, snap_6020):
    """Stage 1 (Backward from landing on X<=1266, Y=6359):
    Perturb Mario at cliff-crossing (f6020) and sweep (x, fv, yaw, z, gp_delay, scale, gt, rng)
    to measure the EXACT feasible cliff-exit box B_18A_cliff."""
    g = gen.create_game()
    b131 = jc.US["gObjectPool"] + 131 * jc.OBJECT_SIZE

    def sim_cliff(dx: float = 0.0, dfv: float = 0.0, dyaw: int = 0, dz: float = 0.0,
                  gp_delay: int = 8, scale: float | None = None, dgt: int = 0, rng_xor: int = 0) -> tuple[bool, float, float, int]:
        jc.restore_mutable(gen, g, snap_6020)
        m0 = ins.read_mario_ext(g)
        x0, y0, z0 = m0["pos"]
        yaw0 = m0["yaw"]
        fv0 = m0["fvel"]
        new_yaw = (yaw0 + dyaw) & 0xFFFF
        new_fv = fv0 + dfv
        ang = new_yaw * (2.0 * math.pi / 65536.0)
        # Note: in freefall, Mario's vel[0] = fv * sin(yaw), vel[2] = fv * cos(yaw) + lateral
        poke_f32(g, MARIO_POS, x0 + dx)
        poke_f32(g, MARIO_POS + 8, z0 + dz)
        poke_u16(g, MARIO_FACE_YAW, new_yaw)
        poke_f32(g, MARIO_FVEL, new_fv)
        poke_f32(g, MARIO_VEL, new_fv * math.sin(ang))
        poke_f32(g, MARIO_VEL + 8, new_fv * math.cos(ang))
        if scale is not None:
            # Update Bob-omb hitboxRadius directly (65 * scale)
            poke_f32(g, b131 + 0x1F8, 65.0 * scale)
        if dgt:
            poke_u32(g, jc.US["gGlobalTimer"], m0["gt"] + dgt)
        if rng_xor:
            poke_u16(g, jc.US["gRandomSeed16"], m0["rng"] ^ rng_xor)

        landed = False
        land_x = 9999.0
        land_y = -9999.0
        land_f = -1
        for step in range(40):
            m = ins.read_mario_ext(g)
            # Hold stick straight -X (slightly +Z to stay inside Z=[6001,7601])
            sx, sy = stick_for_world_dir(m["cam_yaw"], -1.0, 0.25, 127)
            btn = jc.Z_TRIG if step == gp_delay else 0
            g.step_game(GamePad(btn, sx, sy))
            m2 = ins.read_mario_ext(g)
            if m2["pos"][0] <= 1266.0 and m2["pos"][1] >= 6359.0 and abs(m2["pos"][1] - m2["floor_h"]) < 0.1 and m2["floor_h"] == 6359.0:
                landed = True
                land_x = m2["pos"][0]
                land_y = m2["pos"][1]
                land_f = step + 1
                break
        return landed, land_x, land_y, land_f

    print("\n=== STAGE 1 BACKWARD SHOOT: B_18A_cliff (from f6020 cliff exit -> land X<=1266, Y=6359) ===")
    base_ok = sim_cliff()
    print(f"  Baseline (dx=0, dfv=0, dyaw=0, gp_delay=8): ok={base_ok}")

    # Sweep gp_delay (frames of freefall after cliff exit before pressing Z)
    ok_gp = [d for d in range(1, 15) if sim_cliff(gp_delay=d)[0]]
    print(f"  Feasible gp_delay (at baseline fv=-15.96, X=2519): {ok_gp}")

    # Sweep (dx, gp_delay) -> what X_exit range works?
    x_pass = []
    for dx in range(-200, 301, 20):
        best_gp = [d for d in range(2, 13) if sim_cliff(dx=dx, gp_delay=d)[0]]
        if best_gp:
            x_pass.append((round(2519.4 + dx, 1), best_gp))
    print(f"  Feasible X_exit (with optimal gp_delay): min={x_pass[0][0] if x_pass else None}, max={x_pass[-1][0] if x_pass else None} (count={len(x_pass)})")
    if x_pass:
        print(f"    samples: {x_pass[0]}, {x_pass[len(x_pass)//2]}, {x_pass[-1]}")

    # Sweep fv_exit (from -16 up to +10, with best gp_delay)
    fv_pass = []
    for fv_target in range(-16, 5, 1):
        dfv = fv_target - (-15.96)
        best_gp = [d for d in range(2, 13) if sim_cliff(dfv=dfv, gp_delay=d)[0]]
        if best_gp:
            fv_pass.append((fv_target, best_gp))
    print(f"  Feasible fv_exit at X=2519 (with optimal gp_delay): {fv_pass}")

    # Sweep yaw_exit (16384 = exact +X -> push -X)
    yaw_pass = []
    for dyaw in range(-4000, 4001, 250):
        best_gp = [d for d in range(2, 13) if sim_cliff(dyaw=dyaw, gp_delay=d)[0]]
        if best_gp:
            yaw_pass.append((16211 + dyaw, best_gp))
    print(f"  Feasible yaw_exit (16384=+X): [{yaw_pass[0][0]}, {yaw_pass[-1][0]}] ({len(yaw_pass)} steps, +/-{(yaw_pass[-1][0]-yaw_pass[0][0])//2} au = +/-{(yaw_pass[-1][0]-yaw_pass[0][0])*180/65536:.1f} deg)")

    # Sweep Bob-omb scale (oTimer=0..4 => scale 1.0, 1.2, 1.4, 1.6, 1.8)
    for sc in (1.0, 1.2, 1.4, 1.6, 1.8):
        best_gp = [d for d in range(2, 14) if sim_cliff(scale=sc, gp_delay=d)[0]]
        print(f"  Bob-omb scale={sc:.1f} (radius={65*sc:.1f}, push={max(0, 65*sc+37-5-100):.1f}u/f): gp_ok={best_gp}")

    # Check GT and RNG invariance
    gt_ok = sum(1 for dgt in range(64) if sim_cliff(dgt=dgt)[0])
    rng_ok = sum(1 for k in range(32) if sim_cliff(rng_xor=k * 137 + 1)[0])
    print(f"  GT invariance: {gt_ok}/64 | RNG invariance: {rng_ok}/32")


def probe_18a_skim_and_regrab(gen: SM64GameGenerator, snap_5991, snap_5983):
    """Stage 2 (Backward from B_18A_cliff to post-regrab state f5991 and drop state f5983):
    Test general closed-loop edge-skim controller from perturbed post-regrab states,
    AND test flat-ground vs edge-dive regrab at f5983!"""
    g = gen.create_game()

    def run_skim_and_cross(x_start: float, z_start: float, yaw_start: int, max_steps: int = 80) -> tuple[bool, dict]:
        jc.restore_mutable(gen, g, snap_5991)
        poke_f32(g, MARIO_POS, x_start)
        poke_f32(g, MARIO_POS + 8, z_start)
        poke_u16(g, MARIO_FACE_YAW, yaw_start)
        # Closed-loop controller:
        # While X > 2544: skim near Z=6001 edge to build backward fv toward -16 without falling off.
        # Once X <= 2544: freefall until Y <= 6250 (or floor_h < 0 and 8 frames), then press Z (GP).
        cliff_frames = 0
        gp_pressed = False
        for step in range(max_steps):
            m = ins.read_mario_ext(g)
            x, y, z = m["pos"]
            if x <= 1266.0 and y >= 6359.0 and abs(y - m["floor_h"]) < 0.1 and m["floor_h"] == 6359.0:
                return True, {"steps": step, "land_x": round(x, 1), "land_z": round(z, 1), "fv": round(m["fvel"], 2)}
            if y < 6100.0 or m["held_slot"] != 131:
                return False, {"fail_step": step, "pos": [round(v, 1) for v in m["pos"]], "act": hex(m["act"]), "hold": m["held_slot"]}

            btn = 0
            if x > 2544.0:
                # Edge skim: if currently on floor (Z >= 6001), steer slightly -Z (and -X) to step off into freefall
                # If in air (Z < 6001 or Y < 6359), steer +Z (and -X) to snap back onto floor!
                if m["act"] == 0x00000385:  # ACT_DIVE_PICKING_UP
                    # Need to slide slightly off Z=6001 edge to enter hands-free!
                    sx, sy = stick_for_world_dir(m["cam_yaw"], -1.0, -0.2, 127)
                elif m["floor_h"] == 6359.0:
                    # Grounded on deck -> pull -X and slightly -Z to drop off edge next frame
                    sx, sy = stick_for_world_dir(m["cam_yaw"], -1.0, -0.35 if z > 6002.0 else -0.15, 127)
                else:
                    # Over void -> pull -X and +Z to snap back onto deck!
                    dz = 0.75 if (y < 6355.0 or z < 5999.5) else 0.35
                    sx, sy = stick_for_world_dir(m["cam_yaw"], -1.0, dz, 127)
            else:
                cliff_frames += 1
                sx, sy = stick_for_world_dir(m["cam_yaw"], -1.0, 0.35, 127)
                if not gp_pressed and (y <= 6252.0 or cliff_frames >= 8):
                    btn = jc.Z_TRIG
                    gp_pressed = True
            g.step_game(GamePad(btn, sx, sy))
        m = ins.read_mario_ext(g)
        return False, {"timeout_pos": [round(v, 1) for v in m["pos"]], "act": hex(m["act"])}

    print("\n=== STAGE 2 BACKWARD SHOOT: B_18A_post_regrab (closed-loop skim + cliff cross from f5991) ===")
    for x0 in (3300, 3500, 3700, 3900, 4125, 4400, 4800, 5200):
        ok, info = run_skim_and_cross(x0, 6002.1, 16211)
        print(f"  X_start={x0:4d} (runway={x0-2544:4d}u): ok={ok} {info}")

    # Sweep Z_start and yaw_start at X_start=4125
    z_ok = [z for z in range(5996, 6025, 2) if run_skim_and_cross(4125, float(z), 16211)[0]]
    yaw_ok = [y for y in range(15000, 17500, 100) if run_skim_and_cross(4125, 6002.1, y)[0]]
    print(f"  Feasible Z_start at X=4125: {z_ok}")
    print(f"  Feasible yaw_start at X=4125, Z=6002.1: [{yaw_ok[0] if yaw_ok else None}, {yaw_ok[-1] if yaw_ok else None}] ({len(yaw_ok)} values)")

    # Test Stage 3: From drop frame (f5983), can we regrab WITHOUT walking off edge (flat ground dive),
    # or what exact walk-off + dive timing works?
    print("\n=== STAGE 3 PROBE: Regrab at f5983 (drop frame) — flat-ground dive vs edge-dive ===")
    for mode in ("edge_dive", "flat_dive"):
        for dive_delay in range(2, 9):
            jc.restore_mutable(gen, g, snap_5983)
            if mode == "flat_dive":
                # Move Mario + b131 slightly inward to Z=6100 to test pure flat-ground dive regrab
                m0 = ins.read_mario_ext(g)
                o0 = ins.read_obj(g, 131)
                poke_f32(g, MARIO_POS + 8, m0["pos"][2] + 80.0)
                poke_f32(g, jc.US["gObjectPool"] + 131 * jc.OBJECT_SIZE + jc.OBJ_oPosZ, o0["pos"][2] + 80.0)
            grabbed = False
            grab_info = None
            for step in range(12):
                m = ins.read_mario_ext(g)
                o = ins.read_obj(g, 131)
                if o is None:
                    break
                dx = o["pos"][0] - m["pos"][0]
                dz = o["pos"][2] - m["pos"][2]
                if mode == "edge_dive" and step < dive_delay:
                    # Step off Z=6001 edge while moving +X
                    sx, sy = stick_for_world_dir(m["cam_yaw"], 1.0, -0.35 if step <= 3 else 0.6, 127)
                else:
                    sx, sy = stick_for_world_dir(m["cam_yaw"], dx, dz, 127)
                btn = jc.B_BTN if step == dive_delay else 0
                g.step_game(GamePad(btn, sx, sy))
                m2 = ins.read_mario_ext(g)
                o2 = ins.read_obj(g, 131)
                if m2["held_slot"] == 131:
                    r = read_f32(g, jc.US["gObjectPool"] + 131 * jc.OBJECT_SIZE + 0x1F8)
                    grabbed = True
                    grab_info = f"step={step} act={hex(m2['act'])} oT={o2['timer'] if o2 else None} hitR={r:.1f} pos=({m2['pos'][0]:.1f},{m2['pos'][1]:.1f},{m2['pos'][2]:.1f})"
                    break
            if grabbed:
                print(f"  mode={mode:10s} dive_delay={dive_delay}: GRABBED! {grab_info}")


def probe_18b_goomba_bounce(gen: SM64GameGenerator, snap_6554):
    """Backward shoot Trial 18B terminal bounce: Goomba 120 X/Z -> Ascent18 (Y=6588, X<=-2334)."""
    g = gen.create_game()
    g120 = jc.US["gObjectPool"] + 120 * jc.OBJECT_SIZE

    print("\n=== STAGE 4 BACKWARD SHOOT: B_18B_bounce (Goomba 120 pos -> Ascent18 Y=6588, X<=-2334) ===")
    # At f6554, Mario is at X=-837.3, Z=6453.7, fv=29.22, yaw=49152 (-X), Goomba 120 at (-1900.6, 6359, 6549.0)
    # Test sweeping Goomba X from -2300 to -1600 (adjusting Mario's dive X accordingly)
    gx_ok = []
    for gx in range(-2280, -1600, 40):
        # Try several dive distances behind Goomba (850..1200u east of Goomba)
        passed_dists = []
        for dist_east in range(850, 1251, 50):
            jc.restore_mutable(gen, g, snap_6554)
            poke_f32(g, g120 + jc.OBJ_oPosX, float(gx))
            poke_f32(g, g120 + jc.OBJ_oPosZ, 6549.0)
            poke_f32(g, MARIO_POS, float(gx + dist_east))
            poke_f32(g, MARIO_POS + 8, 6549.0)  # aligned in Z!
            # Execute Dive on step 0 -> Rollout on landing -> steer -X into Goomba -> land on Y=6588
            rolled = False
            ok = False
            for step in range(45):
                m = ins.read_mario_ext(g)
                if m["pos"][0] <= -2334.0 and m["pos"][1] >= 6588.0 and abs(m["pos"][1] - m["floor_h"]) < 0.1:
                    ok = True
                    break
                sx, sy = stick_for_world_dir(m["cam_yaw"], -1.0, 0.0, 127)
                btn = 0
                if step == 0:
                    btn = jc.B_BTN
                elif not rolled and m["act"] == 0x00880456:  # ACT_DIVE_SLIDE
                    btn = jc.B_BTN
                    rolled = True
                g.step_game(GamePad(btn, sx, sy))
            if ok:
                passed_dists.append(dist_east)
        if passed_dists:
            gx_ok.append((gx, min(passed_dists), max(passed_dists)))
    print(f"  Feasible Goomba 120 X for dive-rollout bounce onto Y=6588 (X<=-2334):")
    for row in gx_ok:
        print(f"    gX={row[0]:5d} (dist to X=-2334 lip = {row[0]+2334:3d}u): dive_dist_east in [{row[1]}, {row[2]}]")


def main():
    gen = SM64GameGenerator(ins.WASM.read_bytes())
    snaps, _ = find_bobomb_scale_and_fuse_offsets(gen)
    probe_18a_cliff_terminal(gen, snaps[6020])
    probe_18a_skim_and_regrab(gen, snaps[5991], snaps[5983])
    probe_18b_goomba_bounce(gen, snaps[6554])


if __name__ == "__main__":
    main()
