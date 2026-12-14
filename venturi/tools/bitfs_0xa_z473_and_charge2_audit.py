#!/usr/bin/env python3
"""Deep live JP WASM audit of:
  1. v17 OOB Bully 27 oscillation geometry + attempt live power-on 2nd
     Pythagorean charge bump (46.4658 -> >50 u/f) from v17 or y=-3151.
  2. Steep-ceiling squish cancel at z = -473, |nx| > 0.4 (BOTH signs of nx)
     on Pyramid 1 (slot 84) & Pyramid 2 (slot 83), verifying whether Mario can
     EVER snap onto Pyramid top unclamped vs freefall, AND testing squish
     cancel directly from an OOB Bully (y = -3151, fv = 46.4658 -> ~192 u/f!).
"""
import math
import sys
from pathlib import Path

VENTURI_DIR = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi")
sys.path.insert(0, str(VENTURI_DIR / "tools"))
sys.path.insert(0, str(VENTURI_DIR / "tools" / "jp_port"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402
from bitfs_0xa_neon_physics_audit import (  # noqa: E402
    JP_WASM,
    V16_M64,
    BTN_B,
    MS_POS,
    MS_ACTION,
    MS_FORWARD_VEL,
    MS_FACE_YAW,
    MS_MARIO_OBJ,
    MS_INVINC_TIMER,
    OBJ_oPosX,
    OBJ_oPosY,
    OBJ_oPosZ,
    OBJ_oForwardVel,
    OBJ_oMoveAngleYaw,
    OBJ_oAction,
    OBJ_oTiltingPyramidNormalX,
    OBJ_oTiltingPyramidNormalY,
    OBJ_oTiltingPyramidNormalZ,
    OBJ_oTiltingPyramidMarioOnPlatform,
    load_m64_pads,
    save_mem,
    load_mem,
    read_mario,
    read_obj,
    obj_addr,
    wf32,
    ws32,
    wu32,
    ws16,
    ru32,
)
from bitfs_0xa_oob_battery_v17_export import (  # noqa: E402
    OUT_M64,
    steer_to,
    verify_safe_settle,
    write_m64_from_base,
)

V17_CHARGED_M64 = VENTURI_DIR / "runs" / "ds_swarm" / "shared_notes" / "v17b_bitfs_0xa_oob_battery_charged_jp.m64"


def audit_1_v17_osc_and_charge2(gen):
    print("=" * 78)
    print("AUDIT 1: v17 OOB BULLY OSCILLATION + LIVE POWER-ON 2ND PYTHAGOREAN CHARGE")
    print("=" * 78)
    g = gen.create_game()
    pads17 = load_m64_pads(OUT_M64)
    for p in pads17:
        g.step_game(p)
    snap17 = save_mem(g)
    print("v17 oscillation endpoints over 4 neutral ticks:")
    for t in range(4):
        b = read_obj(g, 27)
        print(f"  +{t}f: B=({b['pos'][0]:.3f}, {b['pos'][1]:.3f}, {b['pos'][2]:.3f}) fv={b['fv']:.4f} yaw={b['yaw']} act={b['act']}")
        g.step_game(GamePad(0, 0, 0))

    # Notice Bully oscillates north-south (+Z / -Z) at x=-1710.6, z=-379.0 <-> -332.5!
    # For a PERPENDICULAR (east-west) Pythagorean charge, Mario should approach along +X
    # from the west along the south rim (z ~ -445, x = -1900 -> -1680) while rim is tilted
    # below y = -3058!
    # Also test finding a shallower y = -3151 OOB activation first so hitbox top is -3028!
    print("\nScanning for shallower y = -3151..-3161 safe OOB activation (hitbox top = -3028..-3038):")
    g2 = gen.create_game()
    for p in load_m64_pads(V16_M64):
        g2.step_game(p)
    snap16 = save_mem(g2)

    shallow = None
    for tx in (-1800, -1765, -1730, -1695, -1835):
        for tz in (-545, -495, -470, -445, -595):
            load_mem(g2, snap16)
            rec1 = []
            lava = False
            for t in range(1, 90):
                m = read_mario(g2)
                b = read_obj(g2, 27)
                if m["act"] == 0x010208B7 or m["hp"] < 0x100:
                    break
                if b["act"] == 100:
                    if (m["act"] & 0x00020000) == 0 and m["fl_h"] > -3070.5:
                        lava = True
                    break
                dm = math.hypot(tx - m["pos"][0], tz - m["pos"][2])
                p = steer_to(g2, tx, tz, mag=(80 if dm > 35 else 25 if dm > 12 else 0))
                g2.step_game(p)
                rec1.append(p)
            if not lava:
                continue
            snap_l = save_mem(g2)
            for punch_rel in range(4, 12):
                for mag in (80, 65):
                    load_mem(g2, snap_l)
                    rec2 = []
                    for t2 in range(14):
                        m = read_mario(g2)
                        b = read_obj(g2, 27)
                        if b["act"] == 2 and b["pos"][1] <= -3149.5:
                            if m["hp"] >= 0x100 and m["act"] != 0x010208B7:
                                snap_h = save_mem(g2)
                                res = verify_safe_settle(g2, snap_h, rec1 + rec2)
                                if res is not None:
                                    frec, ms, bs, yaws, xs = res
                                    if shallow is None or bs["pos"][1] > shallow[0]:
                                        shallow = (bs["pos"][1], bs["fv"], (tx, tz, punch_rel, mag), frec, ms, bs)
                                        print(f"  SHALLOW SAFE OOB: y={bs['pos'][1]:.1f} (top={bs['pos'][1]+123:.1f}) fv={bs['fv']:.4f} params={(tx,tz,punch_rel,mag)} B=({bs['pos'][0]:.1f},{bs['pos'][2]:.1f}) len={6000+len(frec)}")
                            break
                        if m["act"] == 0x010208B7 or m["hp"] < 0x100:
                            break
                        btn = BTN_B if t2 == punch_rel else 0
                        p = steer_to(g2, b["pos"][0], b["pos"][2], mag=mag, btn=btn)
                        g2.step_game(p)
                        rec2.append(p)

    # Now test live 2nd Pythagorean bump from the best shallow state (or v17)!
    if shallow is not None:
        load_mem(g2, snap16)
        for p in shallow[3]:
            g2.step_game(p)
        base_rec = shallow[3]
        snap_start = save_mem(g2)
    else:
        load_mem(g2, snap17)
        g2 = g
        base_rec = pads17[6000:]
        snap_start = snap17

    b_st = read_obj(g2, 27)
    v1 = b_st["fv"]
    bx0, by0, bz0 = b_st["pos"]
    print(f"\nAttempting live 2nd Pythagorean charge from B=({bx0:.1f},{by0:.1f},{bz0:.1f}) fv={v1:.4f} (top={by0+123:.1f}):")
    # Walk west to (-1920, -455), wait to tilt south edge down, then walk EAST (+X, perpendicular to Z osc!)
    # passing near (bx0, bz0 - 70) so Mario's velocity is +X when colliding with Bully!
    best_c2 = None
    for z_lane in (-475, -460, -445, -430, -418):
        for x_start in (-1960, -1900, -1840):
            for tilt_wait in (0, 8, 16, 24):
                for pass_off in (0, 1):
                    load_mem(g2, snap_start)
                    rc = []
                    for _ in range(pass_off):
                        p = GamePad(0, 0, 0)
                        g2.step_game(p)
                        rc.append(p)
                    phase = 0
                    tw = 0
                    for t in range(130):
                        m = read_mario(g2)
                        b = read_obj(g2, 27)
                        if m["act"] == 0x010208B7 or m["hp"] < 0x100:
                            break
                        if b["fv"] > v1 + 0.5:
                            snap_h2 = save_mem(g2)
                            r2 = verify_safe_settle(g2, snap_h2, base_rec + rc)
                            if r2 is not None:
                                rec2_all, ms2, bs2, _, _ = r2
                                if best_c2 is None or bs2["fv"] > best_c2[0]:
                                    best_c2 = (bs2["fv"], (z_lane, x_start, tilt_wait, pass_off), rec2_all, ms2, bs2)
                                    print(f"  *** LIVE POWER-ON 2ND PYTHAGOREAN CHARGE! fv: {v1:.4f} -> {bs2['fv']:.4f} (+{bs2['fv']-v1:.4f}) at {best_c2[1]} M_hp={hex(ms2['hp'])} len={6000+len(rec2_all)} ***")
                            else:
                                print(f"  (2nd charge fv {v1:.2f} -> {b['fv']:.2f} hit, Mario fell in recovery at {(z_lane, x_start, tilt_wait, pass_off)})")
                            break
                        if phase == 0:
                            if math.hypot(x_start - m["pos"][0], z_lane - m["pos"][2]) < 35.0:
                                phase = 1
                            p = steer_to(g2, x_start, z_lane, mag=80)
                        elif phase == 1:
                            tw += 1
                            if tw >= tilt_wait:
                                phase = 2
                            p = steer_to(g2, x_start, z_lane, mag=20)
                        else:
                            # Run +X across the south rim past Bully!
                            p = steer_to(g2, bx0 + 120.0, z_lane, mag=80)
                        g2.step_game(p)
                        rc.append(p)

    if best_c2 is not None:
        n_tot = write_m64_from_base(V16_M64, best_c2[2], V17_CHARGED_M64)
        print(f"  EXPORTED 2-HIT CHARGED OOB BATTERY -> {V17_CHARGED_M64} ({n_tot} inputs)!")
    elif shallow is not None and shallow[0] > -3181.0:
        n_tot = write_m64_from_base(V16_M64, shallow[3], OUT_M64)
        print(f"  UPDATED {OUT_M64} with shallower y={shallow[0]:.1f} OOB battery ({n_tot} inputs)!")


def audit_2_z473_both_signs_and_oob_fst(gen):
    print("\n" + "=" * 78)
    print("AUDIT 2: STEEP-CEILING SQUISH AT z=-473 (BOTH +-nx) + OOB BULLY FST (192 u/f!)")
    print("=" * 78)
    g = gen.create_game()
    for p in load_m64_pads(V16_M64):
        g.step_game(p)
    snap16 = save_mem(g)
    mobj = ru32(g, MS_MARIO_OBJ)

    # 2A: Test BOTH nx in (-0.42, -0.36, +0.36, +0.42) on Pyramid 1 (slot 84) around z=-473
    # with Bully at BOTH normal height and OOB height (y=-3151, fv=46.4658)!
    for label, b_y, b_fv in [("Normal Bully (18.2 u/f)", None, 18.2), ("OOB Battery Bully (y=-3151, 46.47 u/f)", -3151.0, 46.46575)]:
        unclamped = []
        landed_pyr_unclamped = 0
        landed_pyr_zeroed = 0
        for sgn in (-1, +1):
            nx = sgn * 0.42
            ny = 0.90
            nz = 0.0
            for z in (-500, -473, -450):
                for dx_abs in (90, 110, 125, 140, 155):
                    dx = -sgn * dx_abs  # under the RAISED side! (nx<0 raises +X side; nx>0 raises -X side!)
                    for y in (-3045, -3035, -2980, -2965):
                        if b_y is not None and y > b_y + 122.0:
                            continue
                        load_mem(g, snap16)
                        p84 = obj_addr(84)
                        wf32(g, p84 + OBJ_oTiltingPyramidNormalX, nx)
                        wf32(g, p84 + OBJ_oTiltingPyramidNormalY, ny)
                        wf32(g, p84 + OBJ_oTiltingPyramidNormalZ, nz)
                        ws32(g, p84 + OBJ_oTiltingPyramidMarioOnPlatform, 0)
                        wu32(g, mobj + 0x228, 0)
                        mx = -1945.0 + dx
                        wf32(g, MS_POS, mx)
                        wf32(g, MS_POS + 4, y)
                        wf32(g, MS_POS + 8, z)
                        wf32(g, mobj + OBJ_oPosX, mx)
                        wf32(g, mobj + OBJ_oPosY, y)
                        wf32(g, mobj + OBJ_oPosZ, z)
                        wu32(g, MS_ACTION, 0x04000440)
                        wf32(g, MS_FORWARD_VEL, 0.0)
                        ws16(g, MS_INVINC_TIMER, 0)
                        b = obj_addr(27)
                        # Put Bully slightly inward from Mario moving outward toward Mario
                        by_use = y if b_y is None else b_y
                        wf32(g, b + OBJ_oPosX, mx + sgn * 45.0)
                        wf32(g, b + OBJ_oPosY, by_use)
                        wf32(g, b + OBJ_oPosZ, z)
                        wf32(g, b + OBJ_oForwardVel, b_fv)
                        ws32(g, b + OBJ_oMoveAngleYaw, -16384 if sgn > 0 else 16384)
                        ws32(g, b + OBJ_oAction, 2 if b_y is not None else 0)
                        g.step_game(GamePad(0, 0, 0))
                        ma = read_mario(g)
                        if ma["prev_act"] == 0x00020339 or ma["act"] == 0x00020339:
                            on_pyr = ma["fl_h"] > -3070.0
                            if abs(ma["fv"]) > 32.0:
                                unclamped.append((nx, z, dx, y, round(ma["fv"], 2), hex(ma["act"]), round(ma["fl_h"], 1), round(ma["pos"][1], 1)))
                                if on_pyr:
                                    landed_pyr_unclamped += 1
                            elif on_pyr:
                                landed_pyr_zeroed += 1
        print(f"  {label}:")
        print(f"    unclamped(|fv|>32)={len(unclamped)}, landed_on_pyr_unclamped={landed_pyr_unclamped}, landed_on_pyr_zeroed={landed_pyr_zeroed}")
        for u in unclamped[:4]:
            print("    sample (nx,z,dx,y,fv,act,fl_h,y1):", u)


if __name__ == "__main__":
    gen = SM64GameGenerator(JP_WASM.read_bytes())
    audit_1_v17_osc_and_charge2(gen)
    audit_2_z473_both_signs_and_oob_fst(gen)
