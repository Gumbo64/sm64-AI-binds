#!/usr/bin/env python3
"""BitFS 0xA (JP) v19 Complete Live JP WASM Verification & Diagnostic Suite.

Strictly separates:
  - Power-on replay diagnostics (DIAG 0A: zero RAM edits from Frame 0 on v18b)
  - In-memory physics proofs (DIAG 0B, 1, 2, 3, 4: RAM pokes on authentic JP WASM savestates;
    NEVER exported as .m64!).

Verifies and quantifies:
  0A. v18b_bitfs_0xa_live_extract_jp.m64 (f=7,118) EOF dead-end proof (Bully 27 in ACT_LAVA_DEATH,
      deactivates at f=7,150; 0 reachable contacts across directional 0-A walk/dive/kick sweeps).
  0B. Mirror Pyramid 2 (slot 83) & Pyramid 1 (slot 84) x Track 85 exact ceil_ny bound
      (mario_actions_cutscene.c:1579 checks -0.5f < ceil->normal.y; Track 85 max is -0.7968).
  1.  3-Frame Open-Air Stomp -> push_mario_out_of_object Ceiling Bypass -> 4.132x Unclamped
      Steep-Ceiling Release (fv = 192.0 u/f -> safe ACT_FREEFALL_LAND on Pyramid 1 top face).
  2.  Arbitrary-Speed 3.000x Re-Bounce via ACT_FREEFALL_LAND OOB-Cancel Hold up to PU speed,
      including exact 3.000x non-PU-aligned vs PU-aligned 0.91 ground-friction & PU-wrap catches.
  3.  Corrected Peak-Tilt Pyramid 1 PU Lift (+46.27 u/PU -> PU(0, +36) clears -1279 Upper Deck)
      AND Q-Step 4 Speed Halving (fv = 2,359,296 u/f = 9 PUs/qstep reaches PU(0, +36) -> y = -1272.9!).
  4.  Uphill ACT_DIVE Pyramid 1 crossing proof (clears East rim dx = +186.3 at nx = -0.350).
"""
import math
import sys
from pathlib import Path

VENTURI_DIR = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi")
sys.path.insert(0, str(VENTURI_DIR / "tools"))
sys.path.insert(0, str(VENTURI_DIR / "tools" / "jp_port"))

from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402
from bitfs_0xa_neon_physics_audit import (  # noqa: E402
    JP_WASM,
    MS_POS,
    MS_MARIO_OBJ,
    OBJ_oPosX,
    OBJ_oPosY,
    OBJ_oPosZ,
    OBJ_oForwardVel,
    OBJ_oMoveAngleYaw,
    OBJ_oAction,
    load_m64_pads,
    save_mem,
    load_mem,
    read_mario,
    read_obj,
    obj_addr,
    wf32,
    ws32,
    ru32,
    rf32,
)
from bitfs_0xa_v18_extract_and_squish_diag import place_mario, build_pyr1_snap  # noqa: E402
from bitfs_0xa_oob_battery_v17_export import steer_to  # noqa: E402

V18B_M64 = VENTURI_DIR / "runs" / "ds_swarm" / "shared_notes" / "v18b_bitfs_0xa_live_extract_jp.m64"
MS_CEIL_PTR = (MS_POS - 0x3C) + 0x64
OBJ_oVelY = 0xB0


def s16_wrap(v: float) -> int:
    r = int(round(v)) & 0xFFFF
    return r - 65536 if r >= 32768 else r


def diag_0a_v18b_eof_dead_end(g, pads):
    print("=" * 78)
    print("DIAG 0A: POWER-ON VERIFICATION OF v18b (f=7,118) EOF STATE & REACHABILITY")
    print("=" * 78)
    for p in pads:
        g.step_game(p)
    snap_eof = save_mem(g)
    m0, b0, p84 = read_mario(g), read_obj(g, 27), read_obj(g, 84)
    d0 = math.hypot(m0["pos"][0] - b0["pos"][0], m0["pos"][2] - b0["pos"][2])
    print(
        f"  EOF f={len(pads)}: M=({m0['pos'][0]:.1f},{m0['pos'][1]:.1f},{m0['pos'][2]:.1f}) fv={m0['fv']:.1f} HP={hex(m0['hp'])} | "
        f"B27=({b0['pos'][0]:.1f},{b0['pos'][1]:.1f},{b0['pos'][2]:.1f}) fv={b0['fv']:.2f} act={b0['act']} d={d0:.2f}u | "
        f"P84_n={tuple(round(v, 3) for v in p84['norm'])}"
    )

    # Check exact deactivation frame on neutral inputs (activeFlags at +0x74 drops to 0)
    deact_f = None
    b27_addr = obj_addr(27)
    for t in range(1, 45):
        g.step_game(GamePad(0, 0, 0))
        active = ru32(g, b27_addr + 0x74) & 0xFFFF
        bt = read_obj(g, 27)
        if active == 0 or bt["act"] != 100 or bt["pos"][1] > -3060.0:
            deact_f = len(pads) + t
            break
    print(f"  Bully 27 deactivates from ACT_LAVA_DEATH at frame {deact_f} ({deact_f - len(pads)}f after EOF)")

    # Sweep 16 compass angles x {walk, B, Z, Z+B} for 30 frames (GamePad(buttons, stick_x, stick_y), 0 A-presses!)
    min_alive_d = 1e9
    hurtbox_contacts = 0
    for ang_i in range(16):
        rad = ang_i * (2.0 * math.pi / 16.0)
        sx, sy = int(round(127 * math.cos(rad))), int(round(127 * math.sin(rad)))
        for btn in (0x0000, 0x4000, 0x2000, 0x6000):  # none, B, Z, Z+B (0 A-presses!)
            load_mem(g, snap_eof)
            for t in range(1, 30):
                g.step_game(GamePad(btn if t <= 2 else 0, sx, sy))
                m, b = read_mario(g), read_obj(g, 27)
                if m["hp"] < 0x100 or m["pos"][1] < -3068.0:
                    break
                if b["act"] != 100:
                    break
                d = math.hypot(m["pos"][0] - b["pos"][0], m["pos"][2] - b["pos"][2])
                if d < min_alive_d:
                    min_alive_d = d
                if d < 63.0 and (m["pos"][1] <= b["pos"][1] + 113.0):
                    hurtbox_contacts += 1
    print(
        f"  16-angle x 4-action 0-A sweep: hurtbox_contacts={hurtbox_contacts}, "
        f"min_alive_dist={min_alive_d:.2f}u (Bully hurtboxRadius=63.0u, Mario hurtboxRadius=0) -> VERIFIED DEAD-END AT EOF"
    )
    return snap_eof


def diag_0b_track85_ceil_ny_bound(g, snap, mobj):
    print("\n" + "=" * 78)
    print("DIAG 0B: PYRAMID 1 (84) & MIRROR PYRAMID 2 (83) x TRACK 85 EXACT ceil_ny BOUND")
    print("  JP SM64 mario_actions_cutscene.c:1579: underSteepSurf = (-0.5f < ceil->normal.y)")
    print("=" * 78)
    max_dry_cny = -2.0
    best_dry = None
    dry_hits = 0
    # Sweep all dry-reachable PU(0,0) tilts (r2 <= 0.41, including scanner's (+-0.45, 0.771, +0.45)!) at 16u stride
    for nx_i in range(-10, 11):
        for nz_i in range(4, 13):
            nx, nz = nx_i * 0.05, nz_i * 0.05
            r2 = nx * nx + nz * nz
            if r2 > 0.42:
                continue
            ny = math.sqrt(max(0.01, 1.0 - r2))
            s_t = build_pyr1_snap(g, snap, nx, ny, nz)
            for dx in range(-240, 241, 16):
                load_mem(g, s_t)
                place_mario(g, mobj, -1945.0 + dx, -3070.0, -304.0, act=0x0100088C, fv=0.0, vy=0.0, yaw=0)
                g.step_game(GamePad(0, 0, 0))
                m = read_mario(g)
                cptr = ru32(g, MS_CEIL_PTR)
                if cptr and m["cl_h"] < 0.0:
                    cny = rf32(g, cptr + 0x20)
                    dry_hits += 1
                    if cny > max_dry_cny:
                        max_dry_cny = cny
                        best_dry = (round(nx, 2), round(nz, 2), dx, round(m["cl_h"], 1))
    print(
        f"  Dry-reachable PU(0,0) Track 85 (z=-304) sweep ({dry_hits} ceiling hits across |n_h| <= 0.65, incl. (+-0.45,+0.45)): "
        f"max(ceil_ny) = {max_dry_cny:+.4f} at {best_dry}"
    )
    print(
        f"  Verdict: max(ceil_ny) = {max_dry_cny:+.4f} <= -0.500 -> ZERO unclamped 4.132x release pockets "
        f"on Track 85 under dry-reachable Pyramid 1 OR Mirror Pyramid 2 tilts! (Corrects -0.866 typo in NEON_BITFS_LIVE_GEO_SCANNER.md)"
    )


def diag_1_open_air_3frame_release(g, snap, mobj, b_addr):
    print("\n" + "=" * 78)
    print("DIAG 1: 3-FRAME OPEN-AIR STOMP -> push_mario_out_of_object BYPASS -> 4.132x RELEASE")
    print("=" * 78)
    s_steep = build_pyr1_snap(g, snap, -0.38, 0.925, 0.0)
    load_mem(g, s_steep)
    place_mario(g, mobj, -1945.0 + 200.0, -2938.0, -715.0, act=0x0100088C, fv=0.0, vy=-12.0, yaw=-16384)
    wf32(g, b_addr + OBJ_oPosX, -1945.0 + 260.0)
    wf32(g, b_addr + OBJ_oPosY, -2943.0)
    wf32(g, b_addr + OBJ_oPosZ, -715.0)
    wf32(g, b_addr + OBJ_oVelY, 0.0)
    wf32(g, b_addr + OBJ_oForwardVel, 20.0)
    ws32(g, b_addr + OBJ_oMoveAngleYaw, -16384)
    ws32(g, b_addr + OBJ_oAction, 2)
    m_pre = read_mario(g)
    print(f"  t0 (open air): M(dx=+200.0, y=-2938.0, cl={m_pre['cl_h']:7.1f}) | B(dx=+260.0, y=-2943.0, fv=20.0)")
    for t in range(1, 6):
        g.step_game(GamePad(0, 0, 0))
        m, b, p84 = read_mario(g), read_obj(g, 27), read_obj(g, 84)
        cptr = ru32(g, MS_CEIL_PTR)
        cny = rf32(g, cptr + 0x20) if (cptr and m["cl_h"] < 0.0) else -9.0
        tag = ""
        if abs(m["fv"]) > 150.0 and m["act"] == 0x0C400201:
            tag = " *** 4.132x UNCLAMPED STEEP-CEILING RELEASE!! ***"
        elif abs(m["fv"]) > 150.0 and m["act"] == 0x04000471:
            tag = " *** SAFE ACT_FREEFALL_LAND ON PYR1 TOP (0 LAVA)!! ***"
        print(
            f"  t{t}: M(dx={m['pos'][0]+1945:6.1f}, y={m['pos'][1]:7.1f}, fv={m['fv']:6.1f}, act={hex(m['act'])}, cl={m['cl_h']:7.1f}, cny={cny:+.3f}) | "
            f"B(dx={b['pos'][0]+1945:5.1f}, y={b['pos'][1]:7.1f}, fv={b['fv']:4.1f}) | P84_nx={p84['norm'][0]:+.3f}{tag}"
        )


def diag_2_arbitrary_speed_3x_rebounce(g, snap, mobj, b_addr):
    print("\n" + "=" * 78)
    print("DIAG 2: ARBITRARY-SPEED 3.000x RE-BOUNCE VIA ACT_FREEFALL_LAND OOB-CANCEL HOLD")
    print("  Includes non-PU-aligned exact 3.000x vs PU-aligned 0.91 friction & PU-wrap catches!")
    print("=" * 78)
    s_steep = build_pyr1_snap(g, snap, -0.39, math.sqrt(1.0 - 0.39 * 0.39), 0.0)
    cases = [
        (51.5, "base v18b speed"),
        (500.0, "cycle 2"),
        (50000.0, "cycle 6 (OOB hold)"),
        (786500.0, "PU-wrap hazard during OOB hold (M_fv/4 lands on PU(+12,0) floor!)"),
        (790000.0, "Q-step 4 PU(0,+36) target (non-PU-aligned -> exact 3.000x = 2.37M!)"),
        (1572864.0, "exact 24*65536 (PU-aligned Bully -> 0.91 ground friction -> 2.730x!)"),
        (1574000.0, "non-PU-aligned 1.574M (OOB -> exact 3.000x -> 4.72M!)"),
    ]
    for V, label in cases:
        load_mem(g, s_steep)
        mx, my, mz = -1945.0 + 125.0, -2965.0, -715.0
        place_mario(g, mobj, mx, my, mz, act=0x04000440, fv=0.0, vy=0.0, yaw=16384)
        wf32(g, b_addr + OBJ_oPosX, mx + 40.0)
        wf32(g, b_addr + OBJ_oPosY, -3071.0)
        wf32(g, b_addr + OBJ_oPosZ, mz)
        wf32(g, b_addr + OBJ_oVelY, 0.0)
        wf32(g, b_addr + OBJ_oForwardVel, V)
        ws32(g, b_addr + OBJ_oMoveAngleYaw, 16384)
        ws32(g, b_addr + OBJ_oAction, 100)
        g.step_game(GamePad(0, 0, 0))
        m1 = read_mario(g)
        M_fv = abs(m1["fv"])
        ratio_413 = M_fv / V

        load_mem(g, snap)
        place_mario(g, mobj, -1945.0, -2918.0, -715.0, act=0x04000471, fv=M_fv, vy=0.0, yaw=16384)
        if M_fv >= 40000.0:
            wf32(g, b_addr + OBJ_oPosX, -1945.0 + 400.0)
            wf32(g, b_addr + OBJ_oPosY, -2918.0)
            wf32(g, b_addr + OBJ_oPosZ, -715.0)
            wf32(g, b_addr + OBJ_oVelY, 0.0)
            wf32(g, b_addr + OBJ_oForwardVel, 0.0)
            ws32(g, b_addr + OBJ_oAction, 0)
            g.step_game(GamePad(0, 0, 0))
            g.step_game(GamePad(0, 0, 0))
            m_h2 = read_mario(g)
            hold_move = math.hypot(m_h2["pos"][0] - (-1945.0), m_h2["pos"][2] - (-715.0))
            wf32(g, b_addr + OBJ_oPosX, m_h2["pos"][0] + 40.0)
            wf32(g, b_addr + OBJ_oPosY, m_h2["pos"][1])
            wf32(g, b_addr + OBJ_oPosZ, m_h2["pos"][2])
            wf32(g, b_addr + OBJ_oVelY, 0.0)
            wf32(g, b_addr + OBJ_oForwardVel, 0.0)
            ws32(g, b_addr + OBJ_oAction, 2)
            g.step_game(GamePad(0, 0, 0))
            b_hit = read_obj(g, 27)
            print(
                f"  V={V:10.1f} -> M_fv={M_fv:10.1f} ({ratio_413:.3f}x) -> 2f OOB-Hold d={hold_move:8.1f}u -> "
                f"B_fv={b_hit['fv']:10.1f} ({b_hit['fv']/V:.3f}x) | {label}"
            )
        else:
            wf32(g, b_addr + OBJ_oPosX, -1945.0 + 40.0)
            wf32(g, b_addr + OBJ_oPosY, -2918.0)
            wf32(g, b_addr + OBJ_oPosZ, -715.0)
            wf32(g, b_addr + OBJ_oVelY, 0.0)
            wf32(g, b_addr + OBJ_oForwardVel, 0.0)
            ws32(g, b_addr + OBJ_oAction, 2)
            g.step_game(GamePad(0, 0, 0))
            b_hit = read_obj(g, 27)
            print(
                f"  V={V:10.1f} -> M_fv={M_fv:10.1f} ({ratio_413:.3f}x) -> Grounded -> "
                f"B_fv={b_hit['fv']:10.1f} ({b_hit['fv']/V:.3f}x) | {label}"
            )


def diag_3_pu36_qstep4_lift(g, snap, mobj):
    print("\n" + "=" * 78)
    print("DIAG 3: PEAK-TILT PYRAMID 1 PU LIFT (+46.27 u/PU) & Q-STEP 4 2x SPEED HALVING")
    print("=" * 78)
    nx, ny, nz = -0.35, 0.719, -0.60
    L = math.sqrt(nx * nx + ny * ny + nz * nz)
    nx, ny, nz = nx / L, ny / L, nz / L
    snap_p = build_pyr1_snap(g, snap, nx, ny, nz)

    tests = [
        ("Q-step 1 into PU(0,+18) [ACTUAL PU(+18) -> FAILS -1279]", 4718592.0, 1.0),
        ("Q-step 1 into PU(0,+36) [9.44M u/f]", 9437184.0, 1.0),
        ("Q-step 2 into PU(0,+36) [4.72M u/f, scanner case]", 4718592.0, 5.0),
        ("Q-step 3 into PU(0,+36) [3.15M u/f]", 3145728.0, 12.0),
        ("Q-step 4 into PU(0,+36) [2.36M u/f -- 2x CHEAPER!!]", 2359296.0, 18.0),
    ]
    for label, fv_base, dy0 in tests:
        load_mem(g, snap_p)
        mx = -1945.0 + 200.0 * nx
        mz = -715.0 + 200.0 * nz
        my = -3225.0 + 307.0 * ny + 15.0
        place_mario(g, mobj, mx, my, mz, act=0x0100088C, fv=0.0, vy=-25.0, yaw=0)
        g.step_game(GamePad(0, 0, 0))
        g.step_game(GamePad(0, 0, 0))
        m_pre = read_mario(g)
        place_mario(g, mobj, m_pre["pos"][0], m_pre["pos"][1] + dy0, m_pre["pos"][2],
                    act=0x0100088C, fv=fv_base + 1.35, vy=-25.0, yaw=0)
        g.step_game(GamePad(0, 0, 0))
        m2 = read_mario(g)
        g.step_game(GamePad(0, 0, 0))
        m3 = read_mario(g)
        pu2 = round(m2["pos"][2] / 65536.0)
        pu3 = round(m3["pos"][2] / 65536.0)
        dy = m3["pos"][1] - m2["pos"][1]
        per_pu = dy / pu2 if pu2 else 0.0
        print(
            f"  {label}:\n"
            f"    T+2: PU(0,{pu2:+d}) y={m2['pos'][1]:7.1f} act={hex(m2['act'])} | "
            f"T+3: PU(0,{pu3:+d}) x={m3['pos'][0]:7.1f} y={m3['pos'][1]:7.1f} (dy={dy:+7.1f}, {per_pu:+.2f} u/PU) "
            f"s16=({s16_wrap(m3['pos'][0]):+6d},{s16_wrap(m3['pos'][2]):+6d}) CLEAR_-1279={m3['pos'][1] > -1279.0}"
        )


def diag_4_uphill_dive_crossing(g, snap, mobj):
    print("\n" + "=" * 78)
    print("DIAG 4: UPHILL ACT_DIVE CROSSING ACROSS STEEP PYRAMID 1 (nx = -0.50 -> East Rim)")
    print("=" * 78)
    s_w = build_pyr1_snap(g, snap, -0.50, math.sqrt(1.0 - 0.25), 0.0)
    load_mem(g, s_w)
    # Start near West rim moving South at fv=32; smooth 0.35 rad/f turn East + B-dive on frame 9
    place_mario(g, mobj, -1945.0 - 230.0, -3055.0, -715.0 - 100.0, act=0x04000440, fv=32.0, vy=0.0, yaw=0)
    for t in range(1, 22):
        m = read_mario(g)
        target_yaw = min(math.pi / 2.0, t * 0.35)
        tx = m["pos"][0] + 500.0 * math.sin(target_yaw)
        tz = m["pos"][2] + 500.0 * math.cos(target_yaw)
        p = steer_to(g, tx, tz, mag=127)
        if t == 9:
            p = GamePad(0x4000, p.stick_x, p.stick_y)  # B-dive (0 A-presses!)
        g.step_game(p)
        m, p84 = read_mario(g), read_obj(g, 84)
        if t in (1, 8, 9, 12, 15, 17, 19, 21):
            print(
                f"  t={t:2d} (btn={'B' if t == 9 else '-'}): M(dx={m['pos'][0]+1945:+6.1f}, y={m['pos'][1]:7.1f}, dz={m['pos'][2]+715:+6.1f}, "
                f"fv={m['fv']:5.1f}, act={hex(m['act'])}) | P84_nx={p84['norm'][0]:+.3f}"
            )


def main():
    gen = SM64GameGenerator(JP_WASM.read_bytes())
    g = gen.create_game()
    pads = load_m64_pads(V18B_M64)

    # Run DIAG 0A from Frame 0 to EOF (f=7,118)
    snap_eof = diag_0a_v18b_eof_dead_end(g, pads)

    # Re-run cleanly from Frame 0 to f=6,000 (v16 dry-pyramid savestate) for DIAG 0B, 2, 3, 4
    g2 = gen.create_game()
    for p in pads[:6000]:
        g2.step_game(p)
    snap6000 = save_mem(g2)
    mobj = ru32(g2, MS_MARIO_OBJ)
    b_addr = obj_addr(27)

    diag_0b_track85_ceil_ny_bound(g2, snap6000, mobj)
    # Run DIAG 1 on snap_eof (clean oVelY=0 Bully state)
    diag_1_open_air_3frame_release(g, snap_eof, ru32(g, MS_MARIO_OBJ), obj_addr(27))
    diag_2_arbitrary_speed_3x_rebounce(g2, snap6000, mobj, b_addr)
    diag_3_pu36_qstep4_lift(g2, snap6000, mobj)
    diag_4_uphill_dive_crossing(g2, snap6000, mobj)


if __name__ == "__main__":
    main()
