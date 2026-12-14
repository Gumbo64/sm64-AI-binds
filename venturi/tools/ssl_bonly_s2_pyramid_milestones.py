#!/usr/bin/env python3
"""Export & verify strict 1-bit literal B-button-only SSL:2 (Act 2, alt rng/gt)
milestones from us_ssl_act2_alt_rng_gt.m64 with ZERO RAM edits and ZERO Act-4 Tweester:

  1. us_ssl_s2_bonly_se_pillar_summit_alt.m64
     - Reaches SE Pillar east/north approach with hp=0x680 via moving-quicksand + coin #4,
       takes 1 timed Fire Fly Guy #2 knockback (yaw=-68.4 deg, hp=0x480), catches fire
       (ACT_BURNING_GROUND 0x00020449), sprints straight up the 87-deg SE Pillar face
       (ny=0.055), and survives ALIVE standing on the SE Pillar summit (1657.9, 1024.0, 743.6).

  2. us_ssl_s2_bonly_pyramid_ledge_alt.m64
     - Extends Milestone 1: punches off the SE Pillar west edge, executes a mid-air 1-bit
       B-dive (ACT_DIVE) onto Fire Fly Guy #2, launches into ACT_TWIRLING (peak y=1291.0)
       across the instant-death quicksand moat, and lands ALIVE on the Pyramid South Ledge
       (-1339.6, 256.0, 748.3, yaw=+88.8 deg) with Fire Fly Guy #2 actively chasing Mario
       on the pyramid (d3=337u)!
"""
from __future__ import annotations

import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
HOST_VENTURI = "/workspaces/sm64-combined/sm64-AI-binds/venturi"
sys.path.insert(0, os.path.join(HOST_VENTURI, "tools", "jp_port"))
sys.path.insert(0, SCRIPT_DIR)

from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402
import jp_core as jc  # noqa: E402
import ssl_bonly_physics_scout as scout  # noqa: E402
import ssl_bonly_make_alt_seeds as seeds  # noqa: E402

B_PAD = GamePad(jc.B_BTN, 0, 0)
N_PAD = GamePad(0, 0, 0)

# Strict 1-bit B-press frame indices for frames [0..1478) after us_ssl_act2_alt_rng_gt.m64 (F=69382..70860):
# Crazy Box #1 -> Fly Guy #1 knockback turns -> 3 coins collected -> reaches (4445, 0, 6010) yaw=-147.5 hp=0x580.
PREFIX_LEN = 1478
PREFIX_B_FRAMES = frozenset([
    39, 55, 71, 87, 103, 119, 135, 151, 167, 183, 199, 215, 231,
    361, 362, 363, 369, 370, 371, 372, 373, 374, 375, 376, 377, 378, 379, 380, 381, 382, 383, 384,
    406, 407, 408, 410, 411, 412, 413, 414, 415, 417, 418, 419, 420, 421, 422, 423, 424, 425, 426,
    427, 428, 429, 430, 431, 432, 433, 434, 435, 436, 437, 438, 439,
    470, 471, 472, 473, 474, 475, 476, 477, 478, 479, 480,
    634, 650, 666, 682, 698, 719, 764, 780, 831, 862,
    959, 975, 991, 1007, 1023, 1039, 1055, 1071, 1087, 1103, 1119, 1135, 1151, 1167, 1183, 1200,
    1216, 1232, 1248, 1264, 1280, 1296, 1312, 1328, 1344, 1349, 1350, 1352, 1353, 1354, 1355, 1356,
    1357, 1358, 1359, 1373, 1374, 1375, 1394, 1395, 1396, 1397, 1398, 1399, 1400, 1401, 1402, 1403,
    1409, 1410, 1413, 1414, 1417, 1418, 1419, 1420, 1421, 1422, 1423, 1424, 1425, 1426, 1427, 1428,
    1429, 1430, 1431, 1432, 1433, 1434, 1435, 1436, 1448, 1449, 1458, 1459, 1460, 1461, 1467, 1468,
    1469, 1470, 1473, 1474, 1475, 1476,
])


def optimal_b(st: dict) -> bool:
    return st["action"] in (
        0x0C400201,  # ACT_IDLE
        0x0C400205,  # ACT_PANTING
        0x00880456,  # ACT_DIVE_SLIDE
        0x0088045C,  # ACT_STOMACH_SLIDE
        0x0002020D,  # ACT_IN_QUICKSAND
        0x0002020E,  # ACT_MOVING_IN_QUICKSAND
    )


def assert_strict_1bit(inputs: list[tuple[int, int, int]], label: str) -> None:
    bad = [
        (i, inp)
        for i, inp in enumerate(inputs)
        if inp[1] != 0 or inp[2] != 0 or (inp[0] & ~jc.B_BTN) != 0
    ]
    if bad:
        raise AssertionError(f"{label}: {len(bad)} non-1-bit inputs! First: {bad[0]}")


def step_record(game, suffix: list[tuple[int, int, int]], press_b: bool) -> None:
    inp = (jc.B_BTN, 0, 0) if press_b else (0, 0, 0)
    suffix.append(inp)
    game.step_game(B_PAD if press_b else N_PAD)


def main() -> None:
    seed_path = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_act2_alt_rng_gt.m64")
    hdr, base_inputs = seeds.load_m64(seed_path)
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    game = gen.create_game()
    for b, sx, sy in base_inputs:
        game.step_game(GamePad(b, sx, sy))

    suffix: list[tuple[int, int, int]] = []

    # Phase 1: 1,478f strict 1-bit opening prefix (Crazy Box #1 -> Fly Guy #1 -> 3 coins -> hp=0x580)
    for i in range(PREFIX_LEN):
        step_record(game, suffix, i in PREFIX_B_FRAMES)

    # Phase 2: Wait 60f neutral -> optimal-B 3,235f north across moving quicksand + 4th coin (hp=0x680)
    for _ in range(60):
        step_record(game, suffix, False)
    for _ in range(3180 + 55):
        st = scout.read_mario(game)
        step_record(game, suffix, optimal_b(st))

    # Phase 3: Timed B-tap at t=16 -> Fire Fly Guy #2 knockback to yaw=-68.4 deg (hp=0x480) aimed at SE Pillar
    for t in range(45):
        step_record(game, suffix, t == 16)

    # Phase 4: Optimal-B with 20f pause at [145..165) -> catch Fire Fly Guy #2 fireball ->
    #          ACT_BURNING_GROUND climbs 87-deg SE Pillar face to y=1024.0 -> settles ALIVE in ACT_PANTING!
    saw_burn = False
    for f in range(285):
        st = scout.read_mario(game)
        if st["action"] == 0x00020449:
            saw_burn = True
        in_pause = 145 <= f < 165
        press = (not in_pause) and (st["pos"][0] > 1950.0) and optimal_b(st)
        step_record(game, suffix, press)

    st_summit = scout.read_mario(game)
    assert saw_burn, "Did not enter ACT_BURNING_GROUND during SE Pillar climb!"
    assert st_summit["pos"][1] >= 1023.5 and st_summit["health"] >= 0x100, f"Bad summit state: {st_summit}"
    assert_strict_1bit(suffix, "SE Pillar Summit")

    out_summit = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_s2_bonly_se_pillar_summit_alt.m64")
    seeds.save_m64(out_summit, hdr, base_inputs + suffix)
    print(
        f"[MILESTONE 1] Wrote {out_summit}\n"
        f"  total={len(base_inputs)+len(suffix)}f (SSL suffix={len(suffix)}f, B_presses={sum(1 for x in suffix if x[0]==jc.B_BTN)}, 100% strict 1-bit)\n"
        f"  pos=({st_summit['pos'][0]:.1f}, {st_summit['pos'][1]:.1f}, {st_summit['pos'][2]:.1f}) "
        f"yaw={st_summit['yaw']*180/32768:.1f}deg act=0x{st_summit['action']:08x} hp=0x{st_summit['health']:x} coins={st_summit['coins']} rng=0x{st_summit['rng']:04x}"
    )

    # Phase 5: Wait 78f on SE Pillar summit -> punch off west edge -> mid-air B-dive at t=26 onto Fire Fly Guy #2
    #          -> ACT_TWIRLING across instant-death quicksand moat -> land ALIVE on Pyramid South Ledge (-1339.6, 256.0, 748.3)
    #          with Fire Fly Guy #2 actively chasing Mario ON the pyramid!
    for _ in range(78):
        step_record(game, suffix, False)
    for _ in range(40):
        st = scout.read_mario(game)
        if st["pos"][1] < 1020.0:
            break
        step_record(game, suffix, optimal_b(st))

    saw_twirl = False
    peak_y = 0.0
    for t in range(155):
        st = scout.read_mario(game)
        if st["pos"][1] > peak_y:
            peak_y = st["pos"][1]
        if st["action"] == 0x108008A4:
            saw_twirl = True
        step_record(game, suffix, t == 26)
        st_after = scout.read_mario(game)
        if saw_twirl and st_after["action"] in (0x0C400201, 0x0C400205):
            break

    st_pyr = scout.read_mario(game)
    assert saw_twirl, "Did not enter ACT_TWIRLING!"
    assert st_pyr["pos"][0] < -1000.0 and st_pyr["pos"][1] >= 255.0 and st_pyr["health"] >= 0x100, f"Bad pyramid state: {st_pyr}"
    assert_strict_1bit(suffix, "Pyramid Ledge")

    out_pyr = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_s2_bonly_pyramid_ledge_alt.m64")
    seeds.save_m64(out_pyr, hdr, base_inputs + suffix)
    print(
        f"[MILESTONE 2] Wrote {out_pyr}\n"
        f"  total={len(base_inputs)+len(suffix)}f (SSL suffix={len(suffix)}f, B_presses={sum(1 for x in suffix if x[0]==jc.B_BTN)}, 100% strict 1-bit)\n"
        f"  twirl_peak_y={peak_y:.1f} -> pos=({st_pyr['pos'][0]:.1f}, {st_pyr['pos'][1]:.1f}, {st_pyr['pos'][2]:.1f}) "
        f"yaw={st_pyr['yaw']*180/32768:.1f}deg act=0x{st_pyr['action']:08x} hp=0x{st_pyr['health']:x} coins={st_pyr['coins']} rng=0x{st_pyr['rng']:04x}"
    )

    # Milestone 3: Re-branch cleanly from SE Pillar Summit (wait_top=59, dive_dt=31 -> yaw=-113.7 deg on Pyramid South Ledge)
    # -> punch onto 45-deg Pyramid South Face -> ACT_BUTT_SLIDE -> 1-frame B rollout yaw lock (-113.7 -> -88.4 deg West!)
    # -> traverse 1,800u West across entire Pyramid South Ledge to SW Pyramid Corner (-2898, 256.0, 588.0)
    # -> actively aggro Fire Fly Guy #3 (-3400, 1170, -1120) (FLY_GUY_ACT_SHOOT_FIRE = 3) ON the pyramid!
    game3 = gen.create_game()
    summit_inps = base_inputs + suffix[: len(suffix) - (len(suffix) - (PREFIX_LEN + 60 + 3180 + 55 + 45 + 285))]
    # Rebuild cleanly from out_summit
    _, summit_all = seeds.load_m64(out_summit)
    for b, sx, sy in summit_all:
        game3.step_game(GamePad(b, sx, sy))
    suffix3: list[tuple[int, int, int]] = list(summit_all[len(base_inputs):])

    for _ in range(59):
        step_record(game3, suffix3, False)
    for _ in range(40):
        st = scout.read_mario(game3)
        if st["pos"][1] < 1020.0:
            break
        step_record(game3, suffix3, optimal_b(st))

    saw_twirl3 = False
    for t in range(175):
        st = scout.read_mario(game3)
        if st["action"] == 0x108008A4:
            saw_twirl3 = True
        step_record(game3, suffix3, t == 31)
        st_after = scout.read_mario(game3)
        if saw_twirl3 and st_after["action"] in (0x0C400201, 0x0C400205):
            break

    # Punch NW 300f onto Pyramid South Face -> ACT_BUTT_SLIDE -> 1-frame B rollout at f=30 locking yaw=-88.4 deg!
    for _ in range(300):
        st = scout.read_mario(game3)
        step_record(game3, suffix3, optimal_b(st))
    for f in range(55):
        st = scout.read_mario(game3)
        press = (st["action"] in (0x0C400201, 0x0C400205)) if f < 25 else (f == 30)
        step_record(game3, suffix3, press)

    # Walk West along y=256 South Ledge until Fire Fly Guy #3 (-3400, 1170, -1120) actively aggros (fact in {2, 3})!
    bhv_names = scout.load_bhv_names()
    ffg3 = next(o for o in scout.scan_objects(game3, bhv_names) if o["name"] == "bhvFlyGuy" and o["pos"][0] < -2000)
    ffg3_addr = jc.US["gObjectPool"] + ffg3["slot"] * jc.OBJECT_SIZE
    base3 = jc._base_ptr(game3)
    ffg3_aggro = False
    for _ in range(700):
        st = scout.read_mario(game3)
        fact = jc.read_u32(base3, ffg3_addr + jc.OBJ_oAction)
        if fact in (2, 3) and st["action"] in (0x0C400201, 0x0C400205):
            ffg3_aggro = True
            break
        step_record(game3, suffix3, optimal_b(st))

    st_sw = scout.read_mario(game3)
    assert ffg3_aggro, f"Fire Fly Guy #3 did not aggro! end={st_sw}"
    assert st_sw["pos"][0] < -2850.0 and st_sw["pos"][1] >= 255.0 and st_sw["health"] >= 0x100, f"Bad SW state: {st_sw}"
    assert_strict_1bit(suffix3, "Pyramid SW FFG3 Aggro")

    out_sw = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_s2_bonly_pyramid_sw_ffg3_alt.m64")
    seeds.save_m64(out_sw, hdr, base_inputs + suffix3)
    print(
        f"[MILESTONE 3] Wrote {out_sw}\n"
        f"  total={len(base_inputs)+len(suffix3)}f (SSL suffix={len(suffix3)}f, B_presses={sum(1 for x in suffix3 if x[0]==jc.B_BTN)}, 100% strict 1-bit)\n"
        f"  pos=({st_sw['pos'][0]:.1f}, {st_sw['pos'][1]:.1f}, {st_sw['pos'][2]:.1f}) "
        f"yaw={st_sw['yaw']*180/32768:.1f}deg act=0x{st_sw['action']:08x} hp=0x{st_sw['health']:x} coins={st_sw['coins']} rng=0x{st_sw['rng']:04x} ffg3_aggro={ffg3_aggro}"
    )


if __name__ == "__main__":
    main()
