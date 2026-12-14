#!/usr/bin/env python3
"""Deep SSL B-Only Mechanics Probe:
1. Culprit & yaw-steering map after Crazy Box #1 (Fly Guy / Bob-omb knockback).
2. Can Mario turn via slopes + B-dive-recover, wall-bonk, Crazy Box wall reflection?
3. Exact Tweester lift height, Crazy Box #2 -> Pyramid/Klepto geometry, and Klepto swoop map.
4. Exact Small Cork Box (5900, 51, 3440) B-only grab/drop/throw/frame-900 respawn mechanics.
5. Exact ambient RNG consumers per frame in SSL Area 1.

Pure diagnostic script (NO search algorithm).
"""
from __future__ import annotations

import math
import os
import struct
import sys
from collections import Counter

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
HOST_VENTURI = "/workspaces/sm64-combined/sm64-AI-binds/venturi"
sys.path.insert(0, os.path.join(HOST_VENTURI, "tools", "jp_port"))
sys.path.insert(0, SCRIPT_DIR)

from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402
import jp_core as jc  # noqa: E402
import ssl_bonly_physics_scout as scout  # noqa: E402

B_PAD = GamePad(jc.B_BTN, 0, 0)
N_PAD = GamePad(0, 0, 0)


def yaw_deg(y: int) -> float:
    return y * 360.0 / 65536.0


def optimal_b_press(st: dict) -> bool:
    """Optimal 1-bit B-only forward advance: tap B when IDLE or rolling out of slide."""
    a = st["action"]
    if a == 0x0C400201:  # IDLE
        return True
    if a in (0x00880456, 0x0088045C):  # DIVE_SLIDE / STOMACH_SLIDE -> forward rollout
        return True
    return False


def nearest_enemy(objs, mpos, exclude=("bhvMario", "bhvSpinAirborneWarp", "bhvStaticObject")):
    mx, my, mz = mpos
    best = None
    for o in objs:
        if o["name"] in exclude:
            continue
        ox, oy, oz = o["pos"]
        d = math.sqrt((ox - mx) ** 2 + (oy - my) ** 2 + (oz - mz) ** 2)
        if best is None or d < best[0]:
            best = (d, o)
    return best


def main():
    bhv_names = scout.load_bhv_names()
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    game = gen.create_game()
    inputs = scout.load_m64_inputs(scout.ALT_ACT1_M64)
    for b, sx, sy in inputs:
        game.step_game(GamePad(b, sx, sy))
    snap_spawn = jc.dump_mutable(gen, game)

    # Advance to IDLE on spawn platform
    for _ in range(39):
        game.step_game(N_PAD)
    snap_idle = jc.dump_mutable(gen, game)

    # ------------------------------------------------------------------
    # 1. Trace Crazy Box #1 launch + exact knockback culprits
    # ------------------------------------------------------------------
    print("=== 1. CRAZY BOX #1 + OPTIMAL PUNCH CADENCE TRACE (identifying exact turn culprits) ===")
    jc.restore_mutable(gen, game, snap_idle)
    last_yaw = scout.read_mario(game)["yaw"]
    last_act = None
    for f in range(900):
        st = scout.read_mario(game)
        if st["action"] != last_act and st["action"] not in (0x0C400201, 0x00800380):
            objs = scout.scan_objects(game, bhv_names)
            ne = nearest_enemy(objs, st["pos"])
            ne_s = f"{ne[1]['name']}@{ne[0]:.0f}u({ne[1]['pos'][0]:.0f},{ne[1]['pos'][1]:.0f},{ne[1]['pos'][2]:.0f})" if ne else "none"
            print(
                f"  f={f:4d} {scout.act_name(st['action']):22s} pos=({st['pos'][0]:6.0f},{st['pos'][1]:5.0f},{st['pos'][2]:6.0f}) "
                f"fv={st['fv']:5.1f} vy={st['vel'][1]:+5.1f} yaw={st['yaw']:6d}({yaw_deg(st['yaw']):+6.1f}d) hp=0x{st['health']:x} near={ne_s}"
            )
            last_act = st["action"]
        elif st["action"] in (0x0C400201, 0x00800380) and last_act not in (0x0C400201, 0x00800380):
            last_act = st["action"]
        if abs(((st["yaw"] - last_yaw + 32768) % 65536) - 32768) > 100:
            objs = scout.scan_objects(game, bhv_names)
            ne = nearest_enemy(objs, st["pos"])
            ne_s = f"{ne[1]['name']}@{ne[0]:.0f}u" if ne else "none"
            print(f"  >>> YAW CHANGE @ f={f}: {last_yaw}->{st['yaw']} ({yaw_deg(st['yaw']):+.1f}d) act={scout.act_name(st['action'])} near={ne_s}")
            last_yaw = st["yaw"]
        game.step_game(B_PAD if optimal_b_press(st) else N_PAD)

    # ------------------------------------------------------------------
    # 2. Sweep initial wait w=0..60f before optimal punch -> Crazy Box #1
    #    Map exact yaw range unlocked by Fly Guy / Bob-omb knockback!
    # ------------------------------------------------------------------
    print("\n=== 2. YAW STEERING SPECTRUM VIA 1-BIT INITIAL WAIT (w=0..59f) + OPTIMAL PUNCH ===")
    yaws_unlocked = []
    for w in range(60):
        jc.restore_mutable(gen, game, snap_idle)
        first_kb = None
        second_kb = None
        last_yaw = 16384
        for f in range(900):
            st = scout.read_mario(game)
            if abs(((st["yaw"] - last_yaw + 32768) % 65536) - 32768) > 100:
                if first_kb is None:
                    first_kb = (f, st["yaw"], st["pos"], scout.act_name(st["action"]), st["health"])
                elif second_kb is None:
                    second_kb = (f, st["yaw"], st["pos"], scout.act_name(st["action"]), st["health"])
                last_yaw = st["yaw"]
            if st["health"] <= 0xFF:
                break
            press = (f >= w) and optimal_b_press(st)
            game.step_game(B_PAD if press else N_PAD)
        st_end = scout.read_mario(game)
        yaws_unlocked.append((w, first_kb, second_kb, st_end))
        if w < 20 or (first_kb and (first_kb[1] < -8000 or first_kb[1] > 24000)) or (second_kb and (second_kb[1] < -12000 or second_kb[1] > 24000)):
            kb1 = f"f={first_kb[0]} yaw={first_kb[1]:+6d}({yaw_deg(first_kb[1]):+6.1f}d)" if first_kb else "none"
            kb2 = f"f={second_kb[0]} yaw={second_kb[1]:+6d}({yaw_deg(second_kb[1]):+6.1f}d)" if second_kb else "none"
            print(f"  w={w:2d}f: kb1=[{kb1}] kb2=[{kb2}] end=({st_end['pos'][0]:.0f},{st_end['pos'][2]:.0f}) yaw={yaw_deg(st_end['yaw']):+6.1f}d hp=0x{st_end['health']:x}")

    all_yaws = [yaw_deg(x[1][1]) for x in yaws_unlocked if x[1]] + [yaw_deg(x[2][1]) for x in yaws_unlocked if x[2]]
    if all_yaws:
        bins = Counter(int(((y + 180) % 360) // 45) for y in all_yaws)
        print(f"  45-deg yaw octants hit across w=0..59 (0=[-180,-135], ..., 7=[135,180]): {dict(sorted(bins.items()))}")

    # ------------------------------------------------------------------
    # 3. Can Mario SKIP Crazy Box #1 and use Bob-omb #1 / Spawn Lip?
    #    Test holding vs waiting at x~1000..1150 so Crazy Box jumps over or misses
    # ------------------------------------------------------------------
    print("\n=== 3. CAN MARIO BYPASS CRAZY BOX #1? (wait timing at x=1040..1070) ===")
    jc.restore_mutable(gen, game, snap_idle)
    # Punch until x >= 1030
    f_near = 0
    while scout.read_mario(game)["pos"][0] < 1030 and f_near < 300:
        st = scout.read_mario(game)
        game.step_game(B_PAD if optimal_b_press(st) else N_PAD)
        f_near += 1
    snap_box1 = jc.dump_mutable(gen, game)
    st_b1 = scout.read_mario(game)
    print(f"  Reached x={st_b1['pos'][0]:.1f} at f={f_near}. Probing wait=0..80f before next punches:")
    bypassed = []
    for bw in range(0, 80, 4):
        jc.restore_mutable(gen, game, snap_box1)
        grabbed = False
        for k in range(200):
            st = scout.read_mario(game)
            if st["heldObj"] != 0:
                grabbed = True
                break
            press = (k >= bw) and optimal_b_press(st)
            game.step_game(B_PAD if press else N_PAD)
        st_e = scout.read_mario(game)
        if not grabbed and st_e["pos"][0] > 1200:
            bypassed.append((bw, st_e["pos"], st_e["yaw"], scout.act_name(st_e["action"])))
    print(f"  Bypassed Crazy Box #1: {len(bypassed)}/20 wait timings! Samples: {bypassed[:4]}")

    # ------------------------------------------------------------------
    # 4. Pure diagnostic physics tests via state-poke (DIAGNOSIS ONLY, never exported!):
    #    A) Slope slide + B dive-recover yaw locking
    #    B) Wall bonk yaw flip
    #    C) Tweester (-3600, -200, 2940) lift height & drift
    #    D) Crazy Box #2 (-5200, 0, 1700) bounce arc toward Star 2 & Klepto
    #    E) Small Cork Box (5900, 51, 3440) grab, drop, throw, frame-900 break+respawn
    # ------------------------------------------------------------------
    print("\n=== 4. DIAGNOSTIC PHYSICS PROBES (RAM-POKE TELEPORT FOR MECHANIC DISCOVERY ONLY!) ===")
    base = jc._base_ptr(game)
    U = jc.US
    m = U["gMarioStates"]

    def teleport_mario(x, y, z, yaw):
        jc.restore_mutable(gen, game, snap_idle)
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + m + jc.MARIO_pos), 0, x, y, z)
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + m + jc.MARIO_vel), 0, 0.0, 0.0, 0.0)
        struct.pack_into("<f", (jc.ctypes.c_uint8 * 4).from_address(base + m + jc.MARIO_forwardVel), 0, 0.0)
        struct.pack_into("<h", (jc.ctypes.c_uint8 * 2).from_address(base + m + jc.MARIO_faceAngle + 2), 0, yaw)
        struct.pack_into("<I", (jc.ctypes.c_uint8 * 4).from_address(base + m + jc.MARIO_action), 0, 0x0C400201)

    # 4A: Slope slide + B dive-recover on very-slippery bank near (1280, 205, 5632)
    print("\n  [4A] Very-slippery sand slope slide + B dive-recover:")
    teleport_mario(1000.0, 300.0, 5400.0, 16384)
    for f in range(90):
        st = scout.read_mario(game)
        if f in (0, 5, 10, 15, 20, 25, 30, 35, 40, 50, 60, 75, 89):
            print(
                f"    f={f:2d} {scout.act_name(st['action']):18s} pos=({st['pos'][0]:6.1f},{st['pos'][1]:5.1f},{st['pos'][2]:6.1f}) "
                f"fv={st['fv']:5.1f} yaw={st['yaw']:+6d}({yaw_deg(st['yaw']):+6.1f}d) slideYaw={st['slideYaw']:+6d}({yaw_deg(st['slideYaw']):+6.1f}d)"
            )
        # Press B at f=25 to see if B locks new yaw!
        game.step_game(B_PAD if f in (25, 45, 65) else N_PAD)

    # 4B: Punching into a vertical wall (e.g. pyramid pillar base or ruin wall)
    print("\n  [4B] Punching into a pillar wall (SE pillar at (1800, 0, 800)):")
    teleport_mario(1400.0, 20.0, 800.0, 16384)
    for f in range(120):
        st = scout.read_mario(game)
        if st["action"] not in (0x0C400201, 0x00800380) or f in (0, 60, 119):
            print(
                f"    f={f:3d} {scout.act_name(st['action']):18s} pos=({st['pos'][0]:6.1f},{st['pos'][1]:5.1f},{st['pos'][2]:6.1f}) "
                f"fv={st['fv']:5.1f} yaw={st['yaw']:+6d}({yaw_deg(st['yaw']):+6.1f}d)"
            )
        game.step_game(B_PAD if optimal_b_press(st) else N_PAD)

    # 4C: Tweester at (-3600, -200, 2940) — approach & enter Tweester
    print("\n  [4C] Tweester (-3600, -200, 2940) lift test:")
    teleport_mario(-3200.0, 100.0, 3200.0, -24576)
    max_y = -9999.0
    max_y_st = None
    twirl_frames = 0
    for f in range(450):
        st = scout.read_mario(game)
        if st["pos"][1] > max_y:
            max_y = st["pos"][1]
            max_y_st = (f, st["pos"], st["yaw"], scout.act_name(st["action"]), st["fv"], st["vel"][1])
        if st["action"] == 0x010008A2:  # TWIRLING
            twirl_frames += 1
        game.step_game(B_PAD if optimal_b_press(st) else N_PAD)
    print(f"    Tweester twirl_frames={twirl_frames}, max_y={max_y:.1f} @ {max_y_st}")

    # 4D: Crazy Box #2 (-5200, 0, 1700) bounce arc aimed at:
    #     (i) Star 2 (-2050, 1200, -580): yaw = atan2(-2050 - (-5200), -580 - 1700) = atan2(+3150, -2280) = +125.9 deg = +22919
    #     (ii) Klepto T2 (-6200, 1250, 1150) / SW Pillar (-5896, 1024, 773): yaw = atan2(-696, -927) = -143.1 deg = -26051
    print("\n  [4D] Crazy Box #2 (-5200, 0, 1700) bounce arcs:")
    for tgt_name, aim_yaw in [
        ("Star2_Pyramid", int(math.atan2(-2050 - (-5200), -580 - 1700) * 32768 / math.pi)),
        ("SW_Pillar_Klepto", int(math.atan2(-5896 - (-5200), 773 - 1700) * 32768 / math.pi)),
    ]:
        # Place Mario 120u behind Crazy Box #2 facing aim_yaw
        rad = aim_yaw * math.pi / 32768.0
        sx = -5200.0 - 120.0 * math.sin(rad)
        sz = 1700.0 - 120.0 * math.cos(rad)
        teleport_mario(sx, 20.0, sz, aim_yaw)
        peak_y = -9999.0
        peak_pos = None
        min_d_s2 = 99999.0
        min_d_kl = 99999.0
        for f in range(300):
            st = scout.read_mario(game)
            x, y, z = st["pos"]
            if y > peak_y:
                peak_y = y
                peak_pos = (f, x, y, z, scout.act_name(st["action"]))
            d_s2 = math.sqrt((x + 2050) ** 2 + (y - 1200) ** 2 + (z + 580) ** 2)
            if d_s2 < min_d_s2:
                min_d_s2 = d_s2
            d_kl = math.sqrt((x + 5896) ** 2 + (y - 1150) ** 2 + (z - 773) ** 2)
            if d_kl < min_d_kl:
                min_d_kl = d_kl
            game.step_game(B_PAD if optimal_b_press(st) else N_PAD)
        st_e = scout.read_mario(game)
        print(
            f"    Aim {tgt_name:18s} (yaw={aim_yaw:+6d}/{yaw_deg(aim_yaw):+6.1f}d): "
            f"peak={peak_pos}, min_dist_Star2={min_d_s2:.0f}u, min_dist_SWPillar={min_d_kl:.0f}u, "
            f"end=({st_e['pos'][0]:.0f},{st_e['pos'][1]:.0f},{st_e['pos'][2]:.0f}) stars={st_e['stars']}"
        )

    # 4E: Small Cork Box (5900, 51, 3440) grab, drop, throw, wall-break & frame-900 check
    print("\n  [4E] Small Cork Box (5900, 51, 3440) B-only interaction probe:")
    teleport_mario(5750.0, 60.0, 3440.0, 16384)
    grab_f = None
    for f in range(120):
        st = scout.read_mario(game)
        if st["heldObj"] != 0 and grab_f is None:
            grab_f = f
            print(f"    Grabbed Small Cork Box at f={f}: act={scout.act_name(st['action'])} pos=({st['pos'][0]:.0f},{st['pos'][1]:.0f},{st['pos'][2]:.0f})")
        if grab_f is not None and f == grab_f + 20:
            print(f"    After holding 20f: act={scout.act_name(st['action'])} fv={st['fv']:.1f} -> pressing B now!")
            game.step_game(B_PAD)
            continue
        if grab_f is not None and grab_f + 20 < f <= grab_f + 50:
            objs = scout.scan_objects(game, bhv_names)
            box = next((o for o in objs if o["name"] == "bhvBreakableBoxSmall"), None)
            if f in (grab_f + 21, grab_f + 25, grab_f + 35, grab_f + 50):
                bs = f"pos=({box['pos'][0]:.0f},{box['pos'][1]:.0f},{box['pos'][2]:.0f}) fv={box['fv']:.1f} held={box['held']}" if box else "BROKEN/GONE"
                print(f"    f={f} Mario={scout.act_name(st['action'])} box={bs} coins={st['coins']}")
            game.step_game(N_PAD)
            continue
        game.step_game(B_PAD if (grab_f is None and optimal_b_press(st)) else N_PAD)

    # ------------------------------------------------------------------
    # 5. Identify exact ambient RNG consumers in SSL Area 1
    #    Check object timers / animations / RNG calls during idle
    # ------------------------------------------------------------------
    print("\n=== 5. KLEPTO FULL 3,000f MINIMUM-AGL WINDOWS & TARGET CYCLES ===")
    jc.restore_mutable(gen, game, snap_spawn)
    _, tris, _ = scout.parse_ssl_a1_collision()
    low_windows = []
    for f in range(3000):
        objs = scout.scan_objects(game, bhv_names)
        kl = next((o for o in objs if o["name"] == "bhvKlepto"), None)
        if kl and f % 5 == 0:
            kx, ky, kz = kl["pos"]
            fy, ft = scout.floor_at_xz(tris, kx, kz, max_y=ky + 100)
            if fy is not None and (ky - fy) < 350:
                low_windows.append((f, kx, ky, kz, fy, ky - fy, ft["surf"]))
        game.step_game(N_PAD)
    print(f"  Frames (sampled /5f) where Klepto AGL < 350u: {len(low_windows)}")
    for w in low_windows[:15]:
        print(f"    f={w[0]:4d} klepto=({w[1]:6.0f},{w[2]:5.0f},{w[3]:6.0f}) floor_y={w[4]:5.0f} AGL={w[5]:5.1f}u ({w[6]})")


if __name__ == "__main__":
    main()
