#!/usr/bin/env python3
"""NASA-grade exact_sy_for_y + yaw/roll autopilot for V057 SSL L8A1 (355 u/f hyper-flight)!
Sweeps all 4 live JP Pokeys (+20c) + 5-coin line (-5920,200,-920) (+5c) + RC#7 (+2c) + FlyGuy/coins -> >=57c!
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
    py = sj.pos[1]
    fv = sj.fvel
    pitch = C.read_i16(sj.base, C.JP["gMarioStates"] + 44)
    av0   = C.read_i16(sj.base, C.JP["gMarioStates"] + 50)
    floor_y = C.read_f32(sj.base, C.JP["gMarioStates"] + 112)
    if not (-500.0 <= floor_y <= 1500.0):
        floor_y = 0.0
    aim_y = max(target_y, floor_y + 155.0)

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
        ctrl_sy = -av0_des / max(1.0, fv / 5.0)
        raw_sy = ctrl_sy * 1.25 + (7.0 if ctrl_sy > 0 else -7.0)
        return int(round(max(-127.0, min(127.0, raw_sy))))


def fly_to(sj, tx, ty, tz, k_roll=1.8, max_roll=25000):
    px, py, pz = sj.pos
    yaw  = C.read_i16(sj.base, C.JP["gMarioStates"] + 46)
    roll = C.read_i16(sj.base, C.JP["gMarioStates"] + 48)
    dx, dz = tx - px, tz - pz
    yaw_des = math.atan2(dx, dz) * 32768.0 / math.pi
    yaw_pred = yaw - 0.16 * roll
    dyaw = ((yaw_des - yaw_pred + 32768.0) % 65536.0) - 32768.0
    roll_des = max(-max_roll, min(max_roll, -k_roll * dyaw))
    sx = int(round(max(-127.0, min(127.0, 0.032 * (roll_des - roll)))))
    sy = exact_sy_for_y(sj, ty)
    return GamePad(0, sx, sy)


def scan_live_targets(sj):
    objs = C.scan_jp_objects(sj)
    targets = []
    pokey_parts = [o for o in objs if o["bhv"] == BHV_POKEY_PART]
    pokey_spawners = [o for o in objs if o["bhv"] == BHV_POKEY]
    used_parts = set()
    for sp in pokey_spawners:
        sx, sy, sz = sp["pos"]
        near_p = [p for p in pokey_parts if math.hypot(p["pos"][0] - sx, p["pos"][2] - sz) < 1400]
        if near_p:
            # Pokeys are 488u tall! Aim at head/upper body (y ~ 280..360) so we clear all sand dunes!
            p0 = min(near_p, key=lambda o: abs(o["pos"][1] - 320.0))
            targets.append(("pokey", 5, (p0["pos"][0], max(240.0, p0["pos"][1]), p0["pos"][2])))
            for p in near_p: used_parts.add(p["slot"])
        elif sp["action"] == 0:
            targets.append(("pokey", 5, (sx, max(260.0, sy + 240.0), sz)))
    rem_parts = [p for p in pokey_parts if p["slot"] not in used_parts]
    if rem_parts:
        clusters = []
        for p in rem_parts:
            placed = False
            for cl in clusters:
                if math.hypot(p["pos"][0] - cl[0]["pos"][0], p["pos"][2] - cl[0]["pos"][2]) < 900:
                    cl.append(p); placed = True; break
            if not placed:
                clusters.append([p])
        for cl in clusters:
            p0 = min(cl, key=lambda o: abs(o["pos"][1] - 320.0))
            targets.append(("pokey", 5, (p0["pos"][0], max(240.0, p0["pos"][1]), p0["pos"][2])))

    for o in objs:
        if o["interact_type"] == 0x10:
            x, y, z = o["pos"]
            if o["bhv"] == BHV_RED_COIN:
                targets.append(("red", 2, (x, max(120.0, y + 60.0), z)))
            else:
                targets.append(("coin", 1, (x, max(120.0, y + 60.0), z)))
        elif o["bhv"] == BHV_FLY_GUY:
            x, y, z = o["pos"]
            targets.append(("flyguy", 2, (x, max(240.0, y), z)))
        elif o["bhv"] == BHV_COIN_FORM:
            x, y, z = o["pos"]
            if x < -4000:
                targets.append(("cform", 5, (x, max(200.0, y), z)))
    return targets


def main():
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
    print(f"START rel=1190 (jlen={len(base_tail)}): c={sj.coins} fv={sj.fvel:.1f} pos={tuple(round(v) for v in sj.pos)}", flush=True)

    waypoints = [
        ("zone", -5372,  3083, 5, 1600, "pokey_SW"),
        ("zone", -5920,  -920, 1, 1400, "cform_W"),
        ("zone", -6854, -3715, 5, 1600, "pokey_NW"),
        ("pt",   -2000, -6100, 160, 1000, "N_arc"),
        ("zone",  3380, -4900, 2, 1400, "rc7_NE"),
        ("zone",  5057,   256, 5, 1600, "pokey_E"),
        ("zone",  4602,  4622, 5, 1600, "pokey_SE"),
        ("zone",  3450,  6210, 2, 1600, "flyguy_SE"),
        ("pt",   -1500,  5800, 220, 1200, "S_arc"),
        ("zone", -5372,  3083, 1, 2200, "cleanup_SW"),
        ("zone", -5920,  -920, 1, 1800, "cleanup_W"),
        ("zone", -6854, -3715, 1, 2200, "cleanup_NW"),
        ("pt",   -2000, -6100, 160, 1000, "N_arc2"),
        ("zone",  3380, -4900, 1, 1600, "cleanup_NE"),
        ("zone",  5057,   256, 1, 2200, "cleanup_E"),
        ("zone",  4602,  4622, 1, 2200, "cleanup_SE"),
    ]

    best = None
    for k_roll in (1.4, 2.0, 2.8):
        for lead_us in (0, 6, 10):
            C.restore_mutable(jp_gen, gj, snap0); sj.refresh_base()
            tail = []
            for k in range(lead_us):
                p = us_pads[71021 + 1190 + k]
                gj.step_game(p); tail.append(p)
            wp_idx = 0; wp_timer = 0
            prev_c = sj.coins
            coin_events = []
            hit_57 = None
            for f in range(420):
                if sj.action != 0x10880899:
                    break
                if sj.coins >= 57:
                    hit_57 = len(base_tail) + len(tail)
                    break
                if wp_idx >= len(waypoints):
                    wp_idx = 0
                kind, ax, az, p3, rad, lbl = waypoints[wp_idx]
                if kind == "pt":
                    tx, ty, tz = float(ax), float(p3), float(az)
                    if math.hypot(tx - sj.pos[0], tz - sj.pos[2]) < rad or wp_timer > 45:
                        wp_idx += 1; wp_timer = 0
                        continue
                else:
                    live = scan_live_targets(sj)
                    cands = [t for t in live if t[1] >= p3 and math.hypot(t[2][0] - ax, t[2][2] - az) < rad]
                    if not cands:
                        wp_idx += 1; wp_timer = 0
                        continue
                    cands.sort(key=lambda t: (-t[1], math.hypot(t[2][0] - sj.pos[0], t[2][2] - sj.pos[2])))
                    tx, ty, tz = cands[0][2]
                    if math.hypot(tx - sj.pos[0], tz - sj.pos[2]) < 320 or wp_timer > 55:
                        wp_idx += 1; wp_timer = 0
                pad = fly_to(sj, tx, ty, tz, k_roll=k_roll)
                gj.step_game(pad); tail.append(pad); wp_timer += 1
                if sj.coins > prev_c:
                    coin_events.append((len(base_tail) + len(tail), sj.coins - prev_c, sj.coins))
                    prev_c = sj.coins
            print(f"[kr={k_roll} lead={lead_us:2d}] f={len(tail):3d} jlen={len(base_tail)+len(tail):4d} coins={sj.coins:2d} hit57={hit_57} fv={sj.fvel:5.1f} act=0x{sj.action:x} pos={tuple(round(v) for v in sj.pos)} ev={coin_events}", flush=True)
            if hit_57 is not None and (best is None or hit_57 < best[0]):
                best = (hit_57, list(pads56) + base_tail + tail, k_roll, lead_us)

    if best:
        hit_57, full_pads, kr, lu = best
        out_m64 = os.path.join(OUT_TOOLS, "v057_57c_flying.m64")
        C.save_m64(out_m64, hdr56, full_pads)
        print(f"\n*** HIT 57c IN HYPER-FLIGHT AT jlen={hit_57}f (kr={kr}, lead={lu})!! Saved {out_m64} ***", flush=True)


if __name__ == "__main__":
    main()
