#!/usr/bin/env python3
"""Export & strictly audit upgraded hp=0x3ba (12-coin, +0x20a HP over 0x1b0)
100% literal 1-bit B-button-only SSL:2 (Act 2, alt rng=0x3de8, gt=69,383)
milestones from us_ssl_act2_alt_rng_gt.m64 with ZERO RAM edits and ZERO Act-4 Tweester:

  1. us_ssl_s2_bonly_se_pillar_summit_hp3ba_alt.m64
     - Kills Pokey #1 (+5 coins) and smashes BreakableBox #14 (+3 coins) via timed
       Goomba #8 / Goomba #6 knockbacks to arrive at (5828.5, 51.0, 2410.6) with
       FULL health hp=0x880 and 12 coins (vs Neon #2's 0x680 / 4 coins).
     - Takes 1 timed Fire Fly Guy #2 knockback (hp=0x880 -> 0x680, yaw=-60.13 deg),
       catches 1 Fire Fly Guy #2 fireball (ACT_BURNING_GROUND 0x00020449), sprints up
       the 87-deg SE Pillar face, and stands ALIVE on SE Pillar Summit
       (1832.8, 1024.0, 688.5) with hp=0x3ba and 12 coins (+0x20a = +522 HP gain!).

  2. us_ssl_s2_bonly_pyramid_ledge_hp3ba_alt.m64
     - Extends Milestone 1 (wt=2, dt=19): mid-air 1-bit B-dive onto Fire Fly Guy #2
       -> ACT_TWIRLING across instant-death quicksand moat -> lands ALIVE on
       Pyramid South Ledge (-1262.6, 256.0, 794.9, yaw=-147.43 deg) with hp=0x3ba!

  3. us_ssl_s2_bonly_pyramid_sw_ffg3_hp3ba_alt.m64
     - Branches cleanly from Milestone 1 (wt=66, dt=26 -> yaw=-113.68 deg on Pyramid
       South Ledge), punches onto the 45-deg Pyramid South Face -> ACT_STOMACH_SLIDE
       -> 1-frame B rollout yaw lock at b_at=8 (yaw=-88.36 deg West), traverses
       1,700u West to SW Pyramid Corner (-2884.3, 256.0, 581.9) actively aggroing
       Fire Fly Guy #3 (FLY_GUY_ACT_SHOOT_FIRE = 3) ALIVE with hp=0x3ba and 12 coins!
"""
from __future__ import annotations

import os
import shutil
import struct
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
HOST_VENTURI = "/workspaces/sm64-combined/sm64-AI-binds/venturi"
sys.path.insert(0, os.path.join(HOST_VENTURI, "tools", "jp_port"))
sys.path.insert(0, SCRIPT_DIR)

from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402
import jp_core as jc  # noqa: E402
import ssl_bonly_make_alt_seeds as seeds  # noqa: E402
import ssl_bonly_physics_scout as scout  # noqa: E402
import ssl_bonly_s2_pyramid_milestones as pm  # noqa: E402

B_PAD = pm.B_PAD
N_PAD = pm.N_PAD


def step_rec(game, suffix: list[tuple[int, int, int]], press_b: bool) -> None:
    suffix.append((jc.B_BTN, 0, 0) if press_b else (0, 0, 0))
    game.step_game(B_PAD if press_b else N_PAD)


def audit_m64_1bit(path: str, seed_frames: int) -> tuple[int, int, int]:
    """Byte-for-byte audit of exported .m64 post-seed inputs."""
    data = open(path, "rb").read()
    total = (len(data) - 0x400) // 4
    assert total >= seed_frames, f"{path}: total {total} < seed {seed_frames}"
    b_presses = 0
    illegal = 0
    for i in range(seed_frames, total):
        btn, sx, sy = struct.unpack_from(">Hbb", data, 0x400 + i * 4)
        if sx != 0 or sy != 0 or (btn & ~jc.B_BTN) != 0:
            illegal += 1
        elif btn == jc.B_BTN:
            b_presses += 1
    assert illegal == 0, f"{path}: found {illegal} illegal post-seed frames!"
    return total, total - seed_frames, b_presses


def build_to_summit(gen: SM64GameGenerator, base_inputs: list[tuple[int, int, int]]):
    game = gen.create_game()
    for b, sx, sy in base_inputs:
        game.step_game(GamePad(b, sx, sy))
    suffix: list[tuple[int, int, int]] = []

    # Phase 1: 1,478f strict 1-bit opening prefix (Crazy Box #1 -> Fly Guy #1 -> 3 coins)
    for i in range(pm.PREFIX_LEN):
        step_rec(game, suffix, i in pm.PREFIX_B_FRAMES)

    # Phase 2: Pokey #1 kill (+5 coins) + Goomba #8 / Goomba #6 knockbacks ->
    #          BreakableBox #14 (+3 coins) -> FULL hp=0x880, 12 coins, yaw=-135.25 deg!
    for _ in range(97):
        step_rec(game, suffix, pm.optimal_b(scout.read_mario(game)))
    for _ in range(345):
        step_rec(game, suffix, False)
    for _ in range(1690):
        step_rec(game, suffix, pm.optimal_b(scout.read_mario(game)))

    hp0 = scout.read_mario(game)["health"]
    for _ in range(600):
        step_rec(game, suffix, False)
        if scout.read_mario(game)["health"] < hp0:
            break
    for _ in range(35):
        step_rec(game, suffix, False)

    for _ in range(1200):
        st = scout.read_mario(game)
        step_rec(game, suffix, pm.optimal_b(st) or st["action"] == 0x08000207)
    for _ in range(740):
        step_rec(game, suffix, False)
    for _ in range(100):
        st = scout.read_mario(game)
        step_rec(game, suffix, pm.optimal_b(st) or st["action"] == 0x08000207)

    hp0 = scout.read_mario(game)["health"]
    for _ in range(250):
        step_rec(game, suffix, False)
        st = scout.read_mario(game)
        if st["health"] < hp0 or st["action"] in (0x00020462, 0x00020463):
            break
    for _ in range(35):
        step_rec(game, suffix, False)

    st_box = scout.read_mario(game)
    assert st_box["health"] == 0x880 and st_box["coins"] == 12, f"Bad BreakableBox state: {st_box}"

    # Phase 3: Walk NW 2,345f -> 21f wait -> 1 timed FFG2 KB (f_ex=8 -> yaw=-60.13 deg, hp=0x680)
    for _ in range(2345):
        step_rec(game, suffix, pm.optimal_b(scout.read_mario(game)))
    for _ in range(21):
        step_rec(game, suffix, False)
    for f in range(1, 40):
        st = scout.read_mario(game)
        step_rec(game, suffix, pm.optimal_b(st) or f == 8)
        if scout.read_mario(game)["health"] < 0x880:
            break
    for _ in range(40):
        st = scout.read_mario(game)
        step_rec(game, suffix, st["action"] in (0x0002020D, 0x0002020E))

    # Phase 4: Catch FFG2 fireball -> ACT_BURNING_GROUND up 87-deg SE Pillar -> Summit ALIVE (hp=0x3ba)!
    saw_burn = False
    for step in range(1, 250):
        st = scout.read_mario(game)
        if st["action"] in (0x00020449, 0x010208B4, 0x010208B5):
            saw_burn = True
        press = (not saw_burn) and (
            (step <= 120 and pm.optimal_b(st)) or st["action"] in (0x0002020D, 0x0002020E)
        )
        step_rec(game, suffix, press)
        st = scout.read_mario(game)
        if saw_burn and st["action"] in (0x0C400201, 0x0C400205) and st["pos"][1] > 1000.0:
            break

    st_sum = scout.read_mario(game)
    assert saw_burn and st_sum["pos"][1] >= 1023.5 and st_sum["health"] >= 0x3B0, f"Bad summit: {st_sum}"
    pm.assert_strict_1bit(suffix, "SE Pillar Summit hp=0x3ba")
    return game, suffix, st_sum


def main() -> None:
    seed_path = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_act2_alt_rng_gt.m64")
    hdr, base_inputs = seeds.load_m64(seed_path)
    seed_len = len(base_inputs)
    gen = SM64GameGenerator.from_file(jc.US_ROM)

    # Milestone 1: SE Pillar Summit (hp=0x3ba, 12 coins)
    game, suffix_sum, st_sum = build_to_summit(gen, base_inputs)
    snap_sum = jc.dump_mutable(gen, game)

    out_dir = os.path.join(HOST_VENTURI, "runs/ssl_bonly")
    shared_dir = os.path.join(HOST_VENTURI, "runs/ds_swarm/shared_notes")
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(shared_dir, exist_ok=True)

    out_m1 = os.path.join(out_dir, "us_ssl_s2_bonly_se_pillar_summit_hp3ba_alt.m64")
    seeds.save_m64(out_m1, hdr, base_inputs + suffix_sum)
    tot, suf, bp = audit_m64_1bit(out_m1, seed_len)
    print(
        f"[MILESTONE 1 hp=0x3ba] {out_m1}\n"
        f"  total={tot}f (SSL={suf}f, B_presses={bp}, illegal=0)\n"
        f"  pos=({st_sum['pos'][0]:.1f}, {st_sum['pos'][1]:.1f}, {st_sum['pos'][2]:.1f}) "
        f"yaw={st_sum['yaw']*180/32768:.2f}deg hp=0x{st_sum['health']:x} coins={st_sum['coins']} stars={st_sum['stars']}"
    )

    # Milestone 2: Pyramid South Ledge (wt=2, dt=19 -> yaw=-147.43 deg, hp=0x3ba, 12 coins)
    suffix_m2 = list(suffix_sum)
    for _ in range(2):
        step_rec(game, suffix_m2, False)
    for _ in range(180):
        st = scout.read_mario(game)
        if st["pos"][1] < 1020.0:
            break
        step_rec(game, suffix_m2, pm.optimal_b(st))
    saw_tw2 = False
    peak_y2 = 0.0
    for t in range(175):
        st = scout.read_mario(game)
        peak_y2 = max(peak_y2, st["pos"][1])
        if st["action"] == 0x108008A4:
            saw_tw2 = True
        step_rec(game, suffix_m2, t == 19)
        st2 = scout.read_mario(game)
        if saw_tw2 and st2["action"] in (0x0C400201, 0x0C400205):
            break
    st_m2 = scout.read_mario(game)
    assert saw_tw2 and st_m2["pos"][0] < -1000.0 and st_m2["pos"][1] >= 255.0 and st_m2["health"] >= 0x3B0
    pm.assert_strict_1bit(suffix_m2, "Pyramid Ledge hp=0x3ba")

    out_m2 = os.path.join(out_dir, "us_ssl_s2_bonly_pyramid_ledge_hp3ba_alt.m64")
    seeds.save_m64(out_m2, hdr, base_inputs + suffix_m2)
    tot, suf, bp = audit_m64_1bit(out_m2, seed_len)
    print(
        f"[MILESTONE 2 hp=0x3ba] {out_m2}\n"
        f"  total={tot}f (SSL={suf}f, B_presses={bp}, illegal=0) twirl_peak_y={peak_y2:.1f}\n"
        f"  pos=({st_m2['pos'][0]:.1f}, {st_m2['pos'][1]:.1f}, {st_m2['pos'][2]:.1f}) "
        f"yaw={st_m2['yaw']*180/32768:.2f}deg hp=0x{st_m2['health']:x} coins={st_m2['coins']} stars={st_m2['stars']}"
    )

    # Milestone 3: SW Pyramid Corner FFG3 Aggro (wt=66, dt=26 -> yaw=-113.68 deg ->
    #              0-dmg ACT_STOMACH_SLIDE rollout lock b_at=8 -> yaw=-88.36 deg ->
    #              SW Pyramid Corner (-2884.3, 256.0, 581.9) aggroing FFG3 (fact=3), hp=0x3ba!)
    jc.restore_mutable(gen, game, snap_sum)
    suffix_m3 = list(suffix_sum)
    for _ in range(66):
        step_rec(game, suffix_m3, False)
    for _ in range(180):
        st = scout.read_mario(game)
        if st["pos"][1] < 1020.0:
            break
        step_rec(game, suffix_m3, pm.optimal_b(st))
    saw_tw3 = False
    for t in range(175):
        st = scout.read_mario(game)
        if st["action"] == 0x108008A4:
            saw_tw3 = True
        step_rec(game, suffix_m3, t == 26)
        st2 = scout.read_mario(game)
        if saw_tw3 and st2["action"] in (0x0C400201, 0x0C400205):
            break
    assert saw_tw3 and st2["pos"][0] < -1000.0 and st2["health"] >= 0x3B0

    # Walk NW onto 45-deg Pyramid South Face until slide begins -> 1-frame B rollout at b_at=8
    for _ in range(550):
        st = scout.read_mario(game)
        if abs(st["yaw"] * 180.0 / 32768.0 - (-113.68)) > 0.5:
            break
        step_rec(game, suffix_m3, pm.optimal_b(st))
    for t in range(45):
        step_rec(game, suffix_m3, t == 8)

    # Traverse West to SW Pyramid Corner until Fire Fly Guy #3 actively aggros (fact in {2, 3})
    ffg3_addr = jc.US["gObjectPool"] + 45 * jc.OBJECT_SIZE
    base = jc._base_ptr(game)
    ffg3_aggro = False
    ffg3_act = 0
    for _ in range(1100):
        st = scout.read_mario(game)
        fact = jc.read_u32(base, ffg3_addr + jc.OBJ_oAction)
        if fact in (2, 3) and st["action"] in (0x0C400201, 0x0C400205) and st["pos"][0] < -2850.0:
            ffg3_aggro = True
            ffg3_act = fact
            break
        step_rec(game, suffix_m3, pm.optimal_b(st))

    st_m3 = scout.read_mario(game)
    assert ffg3_aggro and st_m3["health"] >= 0x3B0 and st_m3["pos"][1] >= 255.0, f"Bad M3: {st_m3}"
    pm.assert_strict_1bit(suffix_m3, "SW Pyramid FFG3 Aggro hp=0x3ba")

    out_m3 = os.path.join(out_dir, "us_ssl_s2_bonly_pyramid_sw_ffg3_hp3ba_alt.m64")
    out_m3_shared = os.path.join(shared_dir, "us_ssl_s2_bonly_pyramid_sw_ffg3_hp3ba_alt.m64")
    seeds.save_m64(out_m3, hdr, base_inputs + suffix_m3)
    shutil.copy2(out_m3, out_m3_shared)
    tot, suf, bp = audit_m64_1bit(out_m3, seed_len)
    audit_m64_1bit(out_m3_shared, seed_len)
    print(
        f"[MILESTONE 3 hp=0x3ba] {out_m3}\n"
        f"  shared copy: {out_m3_shared}\n"
        f"  total={tot}f (SSL={suf}f, B_presses={bp}, illegal=0)\n"
        f"  pos=({st_m3['pos'][0]:.1f}, {st_m3['pos'][1]:.1f}, {st_m3['pos'][2]:.1f}) "
        f"yaw={st_m3['yaw']*180/32768:.2f}deg hp=0x{st_m3['health']:x} coins={st_m3['coins']} "
        f"stars={st_m3['stars']} ffg3_act={ffg3_act} rng=0x{st_m3['rng']:04x}"
    )


if __name__ == "__main__":
    main()
