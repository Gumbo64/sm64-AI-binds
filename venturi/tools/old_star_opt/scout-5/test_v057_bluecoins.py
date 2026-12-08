#!/usr/bin/env python3
"""Verify:
1. Exact coin value (+5c?) of JP slot=153 (NW), slot=196 (E), slot=137 (SE) by steering Mario's ACT_FLYING into slot=153 at rel=1225!
2. Exact why US spawned SW Pokey blue coin at rel=1022 and how small a nudge in rel=995..1015 spawns SW Pokey blue coin on JP!
3. Exact coin values of Oasis Goombas (slot=6,7,8 -> +1c each?) and static coins (-5920,72,-760..-920) and (-2290..-1970,768,-2180).
"""
import ctypes, math, os, struct, sys
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def fly_state(sj):
    b = sj.base
    m = sj.A["gMarioStates"]
    fv = jc.read_f32(b, m + jc.MARIO_forwardVel)
    fa0 = jc.read_i16(b, m + jc.MARIO_faceAngle)
    fa1 = jc.read_i16(b, m + jc.MARIO_faceAngle + 2)
    av0 = jc.read_i16(b, m + 50)
    av1 = jc.read_i16(b, m + 52)
    return fv, fa0, fa1, av0, av1

def fly_pad_toward(sj, tx, ty, tz, max_yaw_stick=127, pitch_gain=1.0):
    """Exact ACT_FLYING closed-loop controller toward 3D target (tx, ty, tz)."""
    mx, my, mz = sj.pos
    fv, fa0, fa1, av0, av1 = fly_state(sj)
    dx, dy, dz = tx - mx, ty - my, tz - mz
    dh = math.hypot(dx, dz)

    # Yaw: SM64 faceAngle[1] = atan2s(dz, dx) (0 = +Z, +16384 = +X)
    # In ACT_FLYING: angleVel[1] approaches (-stick_x * 4) or (+stick_x * 4)?
    # Let's check exact sign empirically! In mario_actions_airborne.c:
    # targetYawVel = -(s16)(m->controller->stickX * (m->forwardVel / 4.0f)); -> wait: stickX > 0 turns RIGHT (decreases yaw)!
    des_yaw = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
    err_yaw = ((des_yaw - fa1 + 32768) % 65536) - 32768
    # Desired yaw rate per frame ~ err_yaw / 2, clamped
    # In SM64 ACT_FLYING, stickX > 0 turns RIGHT (negative yaw change), so sx = -k * err_yaw
    sx = int(round(-err_yaw / 32.0))
    sx = max(-max_yaw_stick, min(max_yaw_stick, sx))

    # Pitch: in SM64 ACT_FLYING, vel[1] = fv * sin(faceAngle[0]) (positive pitch = UP!)
    # faceAngle[0] += (fv - 32)*6 + angleVel[0]
    # angleVel[0] approaches (stick_y_scaled * ...): stick_y > 0 pulls nose DOWN (negative pitch rate)!
    # Equilibrium: stick_y ~ +62 holds level (dy=0)!
    des_pitch = int(round(math.atan2(dy, max(dh, 1.0)) * 32768.0 / math.pi))
    des_pitch = max(-10000, min(10000, des_pitch))
    err_pitch = des_pitch - fa0
    # Need d_fa0 = clamp(err_pitch, -1500, 1500)
    # d_fa0 = (fv - 32)*6 + av0_next -> want av0_next = d_fa0 - (fv - 32)*6
    # From mario_actions_airborne.c: targetPitchVel = -(s16)(stick_y_f * (fv / 4.0f))? Wait: stick_y > 0 pushes nose DOWN -> negative av0!
    # Wait: in SM64 stick_y_f = stick_y / 64 * 64 (rawStickY -> stickMag/Y in [-64, 64]).
    # Actually at fv=355: eq_av0 = -(355-32)*6 = -1938. Since rawStickY=+62 held level, targetPitchVel ~ -31.2 * rawStickY!
    want_d_fa0 = max(-1600, min(1600, err_pitch * 0.65 * pitch_gain))
    want_av0 = want_d_fa0 - (fv - 32.0) * 6.0
    # av0 moves toward targetPitchVel with step ~ 256/frame; overshoot slightly for fast response
    target_av0 = want_av0 + (want_av0 - av0) * 1.2
    sy = int(round(-target_av0 / 31.0))
    sy = max(-127, min(127, sy))
    return GamePad(0, sx, sy)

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
    snap_1215 = None
    snap_1265 = None
    snap_1000 = None
    while sess.u_idx < 72350:
        sess.step_once()
        rel = sess.u_idx - 71022
        if rel == 1000:
            snap_1000 = (jc.dump_mutable(jp_gen, g_jp), sess.u_idx, sj.coins)
        if rel == 1215:
            snap_1215 = (jc.dump_mutable(jp_gen, g_jp), sess.u_idx, sj.coins)
        if rel == 1265:
            snap_1265 = (jc.dump_mutable(jp_gen, g_jp), sess.u_idx, sj.coins)

    # Test 1: From rel=1215, steer directly into NW blue coin (-6939, 17, -3621)!
    jc.restore_mutable(jp_gen, g_jp, snap_1215[0]); sj.refresh_base()
    c0 = sj.coins
    print(f"Test 1 (NW blue coin from rel=1215, c0={c0}, pos={[round(v,1) for v in sj.pos]}):")
    for k in range(20):
        p = fly_pad_toward(sj, -6939.0, 25.0, -3621.0)
        g_jp.step_game(p)
        if sj.coins != c0 or k in (0, 5, 9, 10, 11, 12):
            fv, fa0, fa1, av0, av1 = fly_state(sj)
            print(f"  k={k:2d} c={sj.coins} (+{sj.coins-c0}) pos={[round(v,1) for v in sj.pos]} fv={fv:.1f} p={fa0} y={fa1} act={hex(sj.action)} pad=({p.stick_x},{p.stick_y})")
            if sj.coins != c0:
                break

    # Test 2: From rel=1265, steer into E blue coin (4875, 141, 760) then SE blue coin (4741, 0, 4232)!
    jc.restore_mutable(jp_gen, g_jp, snap_1265[0]); sj.refresh_base()
    c0 = sj.coins
    print(f"\nTest 2 (E -> SE blue coins from rel=1265, c0={c0}, pos={[round(v,1) for v in sj.pos]}):")
    stage = 0
    for k in range(40):
        tgt = (4875.0, 145.0, 760.0) if stage == 0 else (4741.0, 25.0, 4232.0)
        p = fly_pad_toward(sj, *tgt)
        prev_c = sj.coins
        g_jp.step_game(p)
        if sj.coins != prev_c:
            print(f"  k={k:2d} COIN GAIN +{sj.coins-prev_c} -> tot={sj.coins} pos={[round(v,1) for v in sj.pos]} stage={stage}")
            if stage == 0 and sj.coins >= prev_c + 5:
                stage = 1
            elif stage == 1 and sj.coins >= prev_c + 5:
                break
        elif k % 6 == 0:
            fv, fa0, fa1, _, _ = fly_state(sj)
            print(f"  k={k:2d} c={sj.coins} pos={[round(v,1) for v in sj.pos]} fv={fv:.1f} act={hex(sj.action)} d={math.dist(sj.pos, tgt):.0f}")

    # Test 3: From rel=1000, steer into SW Pokey (-5372, 65, 3083) head (y~540) and check if it spawns a +5c blue coin!
    jc.restore_mutable(jp_gen, g_jp, snap_1000[0]); sj.refresh_base()
    print(f"\nTest 3 (SW Pokey kill at rel=1000, pos={[round(v,1) for v in sj.pos]}):")
    for k in range(25):
        tgt = (-5372.0, 450.0, 3083.0) if k < 13 else (-7000.0, 400.0, -500.0)
        p = fly_pad_toward(sj, *tgt)
        g_jp.step_game(p)
        # Check for new 0x7f5380 in SW region (x<-2000, z>0)
        sj.refresh_base()
        raw = ctypes.string_at(sj.base + jc.JP["gObjectPool"], 240 * jc.OBJECT_SIZE)
        sw_bc = []
        for i in range(240):
            off = i * jc.OBJECT_SIZE
            if not (struct.unpack_from("<H", raw, off + jc.OBJ_activeFlags)[0] & 1): continue
            if struct.unpack_from("<I", raw, off + jc.OBJ_behavior)[0] == 0x007f5380:
                x, y, z = struct.unpack_from("<fff", raw, off + jc.OBJ_oPosX)
                if x < -2000 and z > 0:
                    sw_bc.append((i, (round(x,1), round(y,1), round(z,1))))
        if sw_bc or k in (5, 10, 12, 15, 20, 24):
            print(f"  k={k:2d} pos={[round(v,1) for v in sj.pos]} act={hex(sj.action)} sw_bc={sw_bc}")
            if sw_bc:
                break

if __name__ == "__main__":
    main()
