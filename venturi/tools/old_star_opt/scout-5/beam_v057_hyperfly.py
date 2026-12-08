#!/usr/bin/env python3
"""Exact av0-stabilized (sx, target_y) Beam Search over 355 u/f ACT_FLYING in V057 SSL L8A1!
Starts from Lockstep rel=1190 (jlen=1189, 28c, fv=360.8, ACT_FLYING).
Uses exact mario_actions_airborne.c:308-353 av0 equilibrium to hold chosen target_y rock-steady
while beaming over sx ∈ {-127, -50, +15, +75, +127} x target_y ∈ {60, 140, 260, 420} in 4f chunks!
"""
import json, math, os, struct, sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BHV_POKEY = 0x7F9310
BHV_POKEY_PART = 0x7F6E70
BHV_RED_COIN = 0x7F8A90
BHV_FLY_GUY = 0x7F93D0
BHV_COIN_FORM = 0x7F5350


def exact_sy_for_y(sj, target_y):
    """Compute exact stickY to smoothly hold Mario at target_y in ACT_FLYING using exact av0 physics."""
    py = sj.pos[1]
    fv = sj.fvel
    pitch = C.read_i16(sj.base, C.JP["gMarioStates"] + 44)
    av0   = C.read_i16(sj.base, C.JP["gMarioStates"] + 50)
    floor_y = C.read_f32(sj.base, C.JP["gMarioStates"] + 112)
    if not (-500.0 <= floor_y <= 1500.0):
        floor_y = 0.0
    aim_y = max(target_y, floor_y + 38.0)

    eq_av0 = -(fv - 32.0) * 6.0
    dy = aim_y - py
    vy_des = max(-42.0, min(55.0, dy / 5.0))
    pitch_des = max(-1200.0, min(1800.0, vy_des * 10430.0 / max(50.0, fv)))
    net_dp = av0 - eq_av0
    brake_pitch = 0.5 * net_dp * abs(net_dp) / 42.0
    err_pitch = pitch_des - (pitch + brake_pitch)
    net_dp_des = max(-450.0, min(450.0, 0.38 * err_pitch))
    av0_des = eq_av0 + net_dp_des
    if av0 > av0_des + 24:
        return 127
    elif av0 < av0_des - 24:
        return -127
    else:
        # controller->stickY ≈ (raw_sy - 7) * (64/73) ≈ raw_sy / 1.15? Wait: raw_sy in [-80..80] -> [-64..64] (factor ~1.25 + deadzone 7!)
        ctrl_sy = -av0_des / max(1.0, fv / 5.0)
        raw_sy = ctrl_sy * 1.25 + (7.0 if ctrl_sy > 0 else -7.0)
        return int(round(max(-127.0, min(127.0, raw_sy))))


def score_state(sj, coins_now):
    px, py, pz = sj.pos
    pen = 0.0
    if abs(px) > 7600 or abs(pz) > 7600:
        pen -= 9000.0
    if coins_now < 57 and py > 700:
        pen -= (py - 700.0) * 6.0
    if coins_now >= 57:
        d_pyr = math.hypot(px + 1951.0, pz + 902.0) + abs(py - 1350.0) * 1.2
        return 1_000_000.0 + coins_now * 1000.0 - d_pyr + pen

    yaw = C.read_i16(sj.base, C.JP["gMarioStates"] + 46) * math.pi / 32768.0
    fx, fz = math.sin(yaw), math.cos(yaw)
    best_prox = -1e9
    objs = C.scan_jp_objects(sj)
    for o in objs:
        bhv = o["bhv"]
        val = 0
        if bhv == BHV_POKEY_PART:
            val = 5
        elif bhv == BHV_POKEY and o["action"] == 0:
            val = 5
        elif bhv == BHV_COIN_FORM and o["pos"][0] < -4000:
            val = 5
        elif bhv == BHV_RED_COIN:
            val = 2
        elif bhv == BHV_FLY_GUY:
            val = 2
        elif o["interact_type"] == 0x10:
            val = 1
        if val == 0:
            continue
        ox, oy, oz = o["pos"]
        dx, dz = ox - px, oz - pz
        d_xz = math.hypot(dx, dz)
        d = d_xz + abs(oy + 50.0 - py) * 1.5
        dot = (dx * fx + dz * fz) / max(1.0, d_xz)
        # Strongly prefer targets in front of Mario (dot > 0.3) so Mario sweeps forward cleanly!
        prox = val * 1600.0 - d + dot * 1200.0
        if prox > best_prox:
            best_prox = prox
    return coins_now * 15000.0 + best_prox + pen


def main():
    os.makedirs(OUT_TOOLS, exist_ok=True)
    os.makedirs(OUT_RUNS, exist_ok=True)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    hdr56, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))

    gu = us_gen.create_game()
    for p in us_pads[:71021]: gu.step_game(p)
    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in pads56: gj.step_game(p)
    sess = C.LockstepSession(gu, 71021, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
    while sess.u_idx < 71021 + 1190:
        sess.step_once()
    base_tail = list(sess.jp_pads)
    snap0 = C.dump_mutable(jp_gen, gj)
    print(f"BEAM START rel=1190 (jlen={len(base_tail)}): c={sj.coins} fv={sj.fvel:.1f} pos={tuple(round(v) for v in sj.pos)}", flush=True)

    # (sx, target_y) pairs with exact av0-stabilized sy!
    actions = [
        (sx, ty)
        for sx in (-127, -55, 10, 75, 127)
        for ty in (65.0, 155.0, 320.0)
    ]
    CHUNK = 4
    BEAM_W = 24
    MAX_STEPS = 75  # 300 frames of 355 u/f hyper-flight!

    beam = [(score_state(sj, sj.coins), sj.coins, snap0, [], sj.pos, sj.fvel)]
    best_57 = None
    best_any = (sj.coins, 0, [])

    for step in range(MAX_STEPS):
        cands = []
        u_off = 71021 + 1190 + step * CHUNK
        for _, c_prev, snap, tail, _, _ in beam:
            for sx, ty in actions:
                C.restore_mutable(jp_gen, gj, snap); sj.refresh_base()
                chunk_pads = []
                ok = True
                got57_k = None
                for k in range(CHUNK):
                    sy = exact_sy_for_y(sj, ty)
                    pad = GamePad(0, sx, sy)
                    gj.step_game(pad)
                    chunk_pads.append(pad)
                    if sj.action != 0x10880899 or sj.fvel < 180.0 or sj.pos[1] > 1800.0:
                        ok = False
                        break
                    if sj.coins >= 57 and got57_k is None:
                        got57_k = k + 1
                if not ok:
                    continue
                if got57_k is not None:
                    new_tail = tail + chunk_pads[:got57_k]
                    jlen_57 = len(base_tail) + len(new_tail)
                    print(f"  *** HIT {sj.coins}c AT step={step} jlen={jlen_57}f fv={sj.fvel:.1f} pos={tuple(round(v) for v in sj.pos)} ***", flush=True)
                    if best_57 is None or jlen_57 < best_57[0]:
                        C.restore_mutable(jp_gen, gj, snap); sj.refresh_base()
                        for p in chunk_pads[:got57_k]: gj.step_game(p)
                        best_57 = (jlen_57, sj.coins, C.dump_mutable(jp_gen, gj), new_tail, sj.pos, sj.fvel)
                if sj.coins > best_any[0]:
                    best_any = (sj.coins, len(base_tail) + len(tail) + CHUNK, tail + chunk_pads)
                sc = score_state(sj, sj.coins)
                cands.append((sc, sj.coins, C.dump_mutable(jp_gen, gj), tail + chunk_pads, sj.pos, sj.fvel))

            # Also try verbatim US chunk!
            if u_off + CHUNK < len(us_pads):
                C.restore_mutable(jp_gen, gj, snap); sj.refresh_base()
                up = us_pads[u_off:u_off + CHUNK]
                ok = True
                for p in up:
                    gj.step_game(p)
                    if sj.action != 0x10880899 or sj.fvel < 180.0:
                        ok = False; break
                if ok:
                    sc = score_state(sj, sj.coins)
                    cands.append((sc, sj.coins, C.dump_mutable(jp_gen, gj), tail + list(up), sj.pos, sj.fvel))

        if not cands:
            print(f"Step {step}: beam died!", flush=True)
            break
        cands.sort(key=lambda x: -x[0])
        new_beam = []
        seen = set()
        for item in cands:
            _, cc, _, _, pos, _ = item
            key = (cc, int(pos[0]) // 500, int(pos[2]) // 500)
            if key in seen:
                continue
            seen.add(key)
            new_beam.append(item)
            if len(new_beam) >= BEAM_W:
                break
        beam = new_beam
        top_c = max(x[1] for x in beam)
        b0 = beam[0]
        if step % 5 == 0 or top_c >= 48:
            print(f"step={step:2d} (jlen={len(base_tail)+(step+1)*CHUNK:4d}): max_c={top_c:2d} top=(c={b0[1]}, fv={b0[5]:.0f}, pos=({b0[4][0]:.0f},{b0[4][1]:.0f},{b0[4][2]:.0f}))", flush=True)
        if best_57 is not None and step >= (best_57[0] - len(base_tail)) // CHUNK + 2:
            break

    if best_57:
        jlen_57, cc, snap57, tail57, pos57, fv57 = best_57
        out_m64 = os.path.join(OUT_TOOLS, "v057_57c_flying.m64")
        C.save_m64(out_m64, hdr56, list(pads56) + base_tail + tail57)
        print(f"\n*** SAVED 57c HYPER-FLIGHT SEED: {out_m64} (jlen={jlen_57}f, c={cc}, fv={fv57:.1f}, pos={tuple(round(v) for v in pos57)}) ***", flush=True)
    else:
        print(f"\nMax coins reached: {best_any[0]} at jlen={best_any[1]}f", flush=True)
        if best_any[2]:
            out_m64 = os.path.join(OUT_TOOLS, "v057_best_flying.m64")
            C.save_m64(out_m64, hdr56, list(pads56) + base_tail + best_any[2])
            print(f"Saved partial best ({best_any[0]}c) to {out_m64}", flush=True)


if __name__ == "__main__":
    main()
