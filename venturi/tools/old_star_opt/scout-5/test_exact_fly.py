#!/usr/bin/env python3
"""1) Find exact micro-nudge in rel=992..1011 to hit SW Pokey head (slot=186 -> act=101) without losing NW Pokey.
2) Build & verify exact mario_actions_airborne.c:280-360 predictive ACT_FLYING steering controller
   that flies razor-smooth at 355 u/f without ever touching the sand!
"""
import ctypes, math, os, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def clamp(v, lo, hi): return lo if v < lo else (hi if v > hi else v)

def raw_to_stick(raw):
    """Exact SM64 adjust_analog_stick: raw in [-127..127] -> stickX/Y in [-64..64] (single-axis approx)."""
    if raw <= -8:
        v = raw + 6
    elif raw >= 8:
        v = raw - 6
    else:
        return 0.0
    if v > 64: v = 64.0
    if v < -64: v = -64.0
    return float(v)

def stick_to_raw(s):
    """Inverse of raw_to_stick for target stick in [-64..64]."""
    if abs(s) < 1.0:
        return 0
    if s > 0:
        return int(clamp(round(s + 6.0), 8, 80))
    return int(clamp(round(s - 6.0), -80, -8))

def approach_s32(cur, tgt, inc, dec):
    if cur < tgt:
        cur += inc
        if cur > tgt: cur = tgt
    else:
        cur -= dec
        if cur < tgt: cur = tgt
    return cur

def sim_fly_step(fv, fa0, fa1, av0, av1, raw_sx, raw_sy):
    """Exact single-frame step of update_flying() from mario_actions_airborne.c:280-360."""
    # Exact SM64 2D stick normalization!
    sx = raw_sx + 6 if raw_sx <= -8 else (raw_sx - 6 if raw_sx >= 8 else 0)
    sy = raw_sy + 6 if raw_sy <= -8 else (raw_sy - 6 if raw_sy >= 8 else 0)
    mag = math.hypot(sx, sy)
    if mag > 64.0:
        sx = sx * (64.0 / mag)
        sy = sy * (64.0 / mag)

    # Pitch vel
    tpv = -int(sy * (fv / 5.0))
    if tpv > 0:
        if av0 < 0:
            av0 += 0x40
            if av0 > 0x20: av0 = 0x20
        else:
            av0 = approach_s32(av0, tpv, 0x20, 0x40)
    elif tpv < 0:
        if av0 > 0:
            av0 -= 0x40
            if av0 < -0x20: av0 = -0x20
        else:
            av0 = approach_s32(av0, tpv, 0x40, 0x20)
    else:
        av0 = approach_s32(av0, 0, 0x40, 0x40)

    # Yaw vel
    tyv = -int(sx * (fv / 4.0))
    if tyv > 0:
        if av1 < 0:
            av1 += 0x40
            if av1 > 0x10: av1 = 0x10
        else:
            av1 = approach_s32(av1, tyv, 0x10, 0x20)
    elif tyv < 0:
        if av1 > 0:
            av1 -= 0x40
            if av1 < -0x10: av1 = -0x10
        else:
            av1 = approach_s32(av1, tyv, 0x20, 0x10)
    else:
        av1 = approach_s32(av1, 0, 0x40, 0x40)

    fa1 = ((fa1 + av1 + 32768) % 65536) - 32768
    fv = max(0.0, fv - (2.0 * (fa0 / 16384.0) + 0.1) - 0.5 * (1.0 - math.cos(av1 * math.pi / 32768.0)))
    if fv > 16.0:
        fa0 = fa0 + int((fv - 32.0) * 6.0)
    fa0 = max(-0x2AAA, min(0x2AAA, fa0 + av0))
    return fv, fa0, fa1, av0, av1

def exact_fly_pad(sj, tx, ty, tz, min_y=55.0):
    """Exact slew-aware predictive controller for ACT_FLYING using mario_actions_airborne.c!"""
    b = sj.base; m = sj.A["gMarioStates"]
    fv = jc.read_f32(b, m + jc.MARIO_forwardVel)
    fa0 = jc.read_i16(b, m + jc.MARIO_faceAngle)
    fa1 = jc.read_i16(b, m + jc.MARIO_faceAngle + 2)
    av0 = jc.read_i16(b, m + 50)
    av1 = jc.read_i16(b, m + 52)
    mx, my, mz = sj.pos

    dx, dy, dz = tx - mx, ty - my, tz - mz
    dh = math.hypot(dx, dz)
    frames_left = max(1.0, dh / max(fv, 50.0))

    # --- YAW (slew-rate braking!) ---
    des_yaw = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
    err_yaw = ((des_yaw - fa1 + 32768) % 65536) - 32768
    # Stopping distance if we reverse av1 at 0x40/frame: ~ av1^2 / (2 * 64)
    stop_yaw = (av1 * abs(av1)) / 128.0
    # Desired angular velocity to close err_yaw in min(frames_left, 8) frames, accounting for braking!
    eff_err = err_yaw - stop_yaw * 0.85
    want_av1 = clamp(eff_err / max(1.5, min(frames_left, 5.0)), -1800.0, 1800.0)
    # Push av1 aggressively toward want_av1
    if abs(want_av1 - av1) > 48:
        need_tyv = want_av1 + (want_av1 - av1) * 4.0
    else:
        need_tyv = want_av1
    sx_f = clamp(-need_tyv / max(fv / 4.0, 1.0), -64.0, 64.0)

    # --- PITCH (exact equilibrium + slew-rate braking!) ---
    # Clamp target y above min_y if still far away so we never skim sand early
    eff_ty = max(ty, min_y) if dh > 600.0 else ty
    des_pitch = int(round(math.atan2(eff_ty - my, max(dh, 1.0)) * 32768.0 / math.pi))
    des_pitch = clamp(des_pitch, -9000, 9000)

    # Equilibrium av0 where d_fa0 == 0: eq_av0 = -(fv - 32)*6
    eq_av0 = -(fv - 32.0) * 6.0
    cur_dfa0 = (fv - 32.0) * 6.0 + av0 # current pitch rate (positive = pitching UP)
    # Stopping pitch change if we brake cur_dfa0 at 0x20..0x40/frame (~48/f average):
    stop_pitch = (cur_dfa0 * abs(cur_dfa0)) / 96.0
    eff_perr = (des_pitch - fa0) - stop_pitch * 0.9
    want_dfa0 = clamp(eff_perr / max(1.5, min(frames_left, 4.0)), -1200.0, 1200.0)
    # Safety floor: if my < min_y + 40 and fa0 < 0, force upward pitch!
    if my < min_y + 50.0 and fa0 < -200 and dh > 450.0:
        want_dfa0 = max(want_dfa0, 600.0)
    want_av0 = eq_av0 + want_dfa0
    # Since av0 steps by 32..64/f toward tpv, push tpv slightly beyond want_av0 ONLY if far
    if abs(want_av0 - av0) > 64:
        need_tpv = want_av0 + (want_av0 - av0) * 3.0
    else:
        need_tpv = want_av0
    sy_f = clamp(-need_tpv / max(fv / 5.0, 1.0), -64.0, 64.0)

    # Scale (sx_f, sy_f) to stay inside circle radius 64 while preserving pitch priority!
    mag = math.hypot(sx_f, sy_f)
    if mag > 63.0:
        # Keep sy_f accurate so we never crash into sand, trim sx_f to fit circle
        sy_f = clamp(sy_f, -60.0, 60.0)
        max_sx = math.sqrt(max(0.0, 63.0*63.0 - sy_f*sy_f))
        sx_f = clamp(sx_f, -max_sx, max_sx)

    return GamePad(0, stick_to_raw(sx_f), stick_to_raw(sy_f))

def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v56 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(71022): g_us.step_game(us_pads[f])
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in jp_v56: g_jp.step_game(p)

    sess = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=list(jp_v56), prev_jp_btn=0, jp_gen=jp_gen)
    snap_1195 = None
    snap_992 = None
    while sess.u_idx < 72225:
        sess.step_once()
        rel = sess.u_idx - 71022
        if rel == 992:
            snap_992 = (jc.dump_mutable(jp_gen, g_jp), sess.u_idx)
        if rel == 1195:
            snap_1195 = (jc.dump_mutable(jp_gen, g_jp), sess.u_idx, sj.coins)

    # Test A: Check SW Pokey kill from rel=992 with exact_fly_pad toward (-5366, 541, 3108) for 10..20f!
    jc.restore_mutable(jp_gen, g_jp, snap_992[0]); sj.refresh_base()
    print("=== Test A: SW Pokey head kill from rel=992 ===")
    for k in range(32):
        if k < 20:
            p = exact_fly_pad(sj, -5366.0, 541.0, 3108.0, min_y=200.0)
        else:
            p = us_pads[snap_992[1] + k]
        g_jp.step_game(p)
        sj.refresh_base()
        raw = ctypes.string_at(sj.base + jc.JP["gObjectPool"], 240 * jc.OBJECT_SIZE)
        hits = []
        for i in range(240):
            off = i * jc.OBJECT_SIZE
            if not (struct.unpack_from("<H", raw, off + jc.OBJ_activeFlags)[0] & 1): continue
            bhv = struct.unpack_from("<I", raw, off + jc.OBJ_behavior)[0]
            oact = struct.unpack_from("<I", raw, off + jc.OBJ_oAction)[0]
            if bhv == 0x007f9350 and oact == 101:
                x, y, z = struct.unpack_from("<fff", raw, off + jc.OBJ_oPosX)
                hits.append(("HEAD_HIT", i, (round(x), round(y), round(z))))
            if bhv == 0x007f5380:
                x, y, z = struct.unpack_from("<fff", raw, off + jc.OBJ_oPosX)
                if x < -2000 and z > 1500 and abs(y - 1200) > 50:
                    hits.append(("SW_BC", i, (round(x), round(y), round(z))))
        if hits or k in (18, 19, 20, 30):
            print(f"  k={k:2d} (rel={992+k}) Mario={[round(v) for v in sj.pos]} act={hex(sj.action)} hits={hits}")

    # Test B: Full desert loop from rel=1195 (c=28):
    # Waypoints: (-5920, 72, -760) -> (-5920, 72, -920) -> NW BC (-6939, 17, -3621) -> Red (3380, 10, -4900)
    #            -> E BC (4875, 141, 760) -> SE BC (4741, 0, 4232) -> Pyramid approach (-1976, 1353, -480)!
    jc.restore_mutable(jp_gen, g_jp, snap_1195[0]); sj.refresh_base()
    print(f"\n=== Test B: Full ACT_FLYING loop from rel=1195 (c={sj.coins}, pos={[round(v) for v in sj.pos]}) ===")
    wps = [
        ("static1", (-5920.0, 95.0, -760.0), 320.0, 120.0),
        ("NW_BC",   (-6939.0, 55.0, -3621.0), 260.0, 90.0),
        ("N_RED",   (3380.0,  55.0, -4900.0), 260.0, 150.0),
        ("E_BC",    (4875.0, 180.0,   760.0), 280.0, 220.0),
        ("SE_BC",   (4741.0,  45.0,  4232.0), 260.0, 120.0),
        ("PYR_PRE", (-1976.0, 1450.0, 500.0), 400.0, 400.0),
        ("PYR_TOP", (-1976.0, 1353.0, -480.0), 250.0, 400.0),
    ]
    wi = 0
    for k in range(160):
        if wi >= len(wps):
            break
        name, (tx, ty, tz), tol, my_min = wps[wi]
        p = exact_fly_pad(sj, tx, ty, tz, min_y=my_min)
        prev_c = sj.coins
        g_jp.step_game(p)
        fv = jc.read_f32(sj.base, sj.A["gMarioStates"] + jc.MARIO_forwardVel)
        d = math.dist(sj.pos, (tx, ty, tz))
        if sj.coins != prev_c:
            print(f"  k={k:3d} (rel={1195+k}) +{sj.coins-prev_c}c -> tot={sj.coins}c pos={[round(v) for v in sj.pos]} fv={fv:.1f} wp={name}")
        if sj.action != 0x10880899:
            print(f"  CRASH/LAND at k={k} (rel={1195+k}) act={hex(sj.action)} pos={[round(v) for v in sj.pos]} fv={fv:.1f} wp={name} d={d:.0f}")
            break
        if d < tol or (name == "NW_BC" and sj.coins > prev_c) or (name == "E_BC" and sj.coins > prev_c) or (name == "SE_BC" and sj.coins > prev_c):
            print(f"  REACHED {name} at k={k:3d} (rel={1195+k}) c={sj.coins} d={d:.0f} pos={[round(v) for v in sj.pos]} fv={fv:.1f}")
            wi += 1
    print(f"End Test B: wi={wi}/{len(wps)} c={sj.coins} act={hex(sj.action)} pos={[round(v) for v in sj.pos]}")

if __name__ == "__main__":
    main()
