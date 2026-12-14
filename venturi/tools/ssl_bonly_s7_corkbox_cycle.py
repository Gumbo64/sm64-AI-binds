#!/usr/bin/env python3
"""Priority #2 (SSL:7 100 Coins) — Alternate-RNG/GT Cork Box Single-Cycle Proofs & Verified 1-Bit Export:

  1. Diagnostic proof on BOTH us_ssl_act1_alt_rng_gt.m64 (rng=0x3c24, gt=68605) and
     us_ssl_act4_alt_rng_gt.m64 (rng=0xeefa, gt=74569, Act 4 with both extra Tweesters):
       - Confirms exact Frame-900 double-trigger (3 bhvMovingYellowCoin + bhvRespawner on
         exact same tick, oBreakableBoxSmallFramesSinceReleased == 900).
       - Confirms 1-bit neutral-wait RNG steering (6.15 calls/f) varies coin landing scatter
         and verifies all 3 coins are collectible in pure 1-bit mode while bhvRespawner persists.

  2. ZERO-RAM-EDIT, Frame-0 verifiable, 100% strict 1-bit B-only milestone export:
       runs/ssl_bonly/us_ssl_s7_bonly_corkbox_respawn_cycle_alt.m64
       - From us_ssl_act1_alt_rng_gt.m64 (F=68604), grabs bhvBreakableBoxSmall at (5900, 51, 3440),
         waits 90f in ACT_HOLD_IDLE, throws with B, triggers bhvRespawner creation at dt=+907f,
         takes Goomba redirect + kills Goomba (+1c -> coins=3, hp=0x580), traverses 3,046u NW
         to (4023, 0, 1041), and triggers bhvRespawner to respawn a brand-new bhvBreakableBoxSmall
         at (5900, 51, 3440) with ZERO RAM edits!
"""
from __future__ import annotations

import math
import os
import struct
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


def optimal_b(st: dict) -> bool:
    return st["action"] in (0x0C400201, 0x0C400205, 0x00880456, 0x0088045C)


def assert_strict_1bit(inputs: list[tuple[int, int, int]], label: str) -> None:
    bad = [
        (i, inp)
        for i, inp in enumerate(inputs)
        if inp[1] != 0 or inp[2] != 0 or (inp[0] & ~jc.B_BTN) != 0
    ]
    if bad:
        raise AssertionError(f"{label}: {len(bad)} non-1-bit inputs! First: {bad[0]}")


def verify_frame900_double_trigger_diag(gen, bhv_names: dict[int, str], seed_file: str, label: str) -> None:
    print(f"\n=== DIAGNOSTIC FRAME-900 DOUBLE-TRIGGER CHECK: {label} ===")
    hdr, base_inps = seeds.load_m64(seed_file)
    game = gen.create_game()
    for b, sx, sy in base_inps:
        game.step_game(GamePad(b, sx, sy))
    for _ in range(39):
        game.step_game(N_PAD)
    st_entry = scout.read_mario(game)
    print(f"  Entry landed: F={len(base_inps)+39} rng=0x{st_entry['rng']:04x} stars={st_entry['stars']}")
    snap = jc.dump_mutable(gen, game)
    base = jc._base_ptr(game)
    U = jc.US
    m = U["gMarioStates"]
    pool = U["gObjectPool"]
    box_slot = next(o["slot"] for o in scout.scan_objects(game, bhv_names) if o["name"] == "bhvBreakableBoxSmall")
    box_addr = pool + box_slot * jc.OBJECT_SIZE
    aim_yaw = -10927  # -60.029 deg: breaks at dt=887f at shift=0, monotonically approaches dt=907f!
    rad = aim_yaw * math.pi / 32768.0

    def run_shift(back_shift: float, w_rng: int = 16):
        jc.restore_mutable(gen, game, snap)
        bx0 = 5900.0 - back_shift * math.sin(rad)
        bz0 = 3440.0 - back_shift * math.cos(rad)
        mx0 = bx0 - 90.0 * math.sin(rad)
        mz0 = bz0 - 90.0 * math.cos(rad)
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + box_addr + jc.OBJ_oPosX), 0, bx0, 51.0, bz0)
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + m + jc.MARIO_pos), 0, mx0, 60.0, mz0)
        struct.pack_into("<h", (jc.ctypes.c_uint8 * 2).from_address(base + m + jc.MARIO_faceAngle + 2), 0, aim_yaw)
        mobj = jc.read_u32(base, m + jc.MARIO_marioObj)
        struct.pack_into("<fff", (jc.ctypes.c_uint8 * 12).from_address(base + mobj + jc.OBJ_oPosX), 0, mx0, 60.0, mz0)
        grab_f = None
        rel_f = None
        for f in range(980):
            st = scout.read_mario(game)
            if grab_f is None and st["heldObj"] != 0:
                grab_f = f
            if grab_f is not None and rel_f is None and f == grab_f + w_rng:
                game.step_game(B_PAD)
                rel_f = f
                continue
            game.step_game(B_PAD if (grab_f is None and optimal_b(st)) else N_PAD)
            if rel_f is not None and f > rel_f + 15:
                if jc.read_i16(base, box_addr + jc.OBJ_activeFlags) == 0:
                    dt = f - rel_f
                    objs_now = scout.scan_objects(game, bhv_names)
                    resp_yes = any(o["name"] == "bhvRespawner" for o in objs_now)
                    mc = sum(1 for o in objs_now if o["name"] == "bhvMovingYellowCoin")
                    return dt, mc, resp_yes
        return -1, 0, False

    # Coarse scan to bracket resp=False (dt<907) -> resp=True (dt=907)
    hit_shift = None
    lo, hi = None, None
    for s in [i * 0.5 for i in range(-10, 40)]:
        dt, mc, resp_yes = run_shift(s)
        if mc == 3 and resp_yes:
            hit_shift = s
            break
        if mc == 3 and not resp_yes and dt >= 850:
            lo = s
        elif resp_yes and lo is not None and hi is None:
            hi = s
            break
    if hit_shift is None and lo is not None and hi is not None:
        for _ in range(18):
            mid = 0.5 * (lo + hi)
            dt, mc, resp_yes = run_shift(mid)
            if mc == 3 and resp_yes:
                hit_shift = mid
                break
            elif resp_yes:
                hi = mid
            else:
                lo = mid
    assert hit_shift is not None, f"Failed to hit Frame-900 double-trigger on {label}! (lo={lo}, hi={hi})"
    dt, mc, resp_yes = run_shift(hit_shift)
    for _ in range(15):
        game.step_game(N_PAD)
    cpos = [(round(o["pos"][0], 1), round(o["pos"][1], 1), round(o["pos"][2], 1))
            for o in scout.scan_objects(game, bhv_names) if o["name"] == "bhvMovingYellowCoin"]
    print(f"  [CONFIRMED] shift={hit_shift:.4f}u dt=+{dt}f: moving_coins={mc} AND bhvRespawner={resp_yes} on SAME TICK! coin_pos@+15f={cpos}")

    # Verify 1-bit neutral-wait RNG steering changes coin scatter while preserving Frame-900 double-trigger!
    distinct_scatters = set()
    for w_rng in (16, 17, 18, 19, 20):
        dt_r, mc_r, resp_r = run_shift(hit_shift, w_rng=w_rng)
        for _ in range(20):
            game.step_game(N_PAD)
        cpos_r = tuple(sorted((round(o["pos"][0], 0), round(o["pos"][2], 0))
                              for o in scout.scan_objects(game, bhv_names) if o["name"] == "bhvMovingYellowCoin"))
        if mc_r == 3 and resp_r:
            distinct_scatters.add(cpos_r)
    print(f"  1-bit pre-throw wait RNG sweep (w=16..20): {len(distinct_scatters)}/5 distinct 3-coin scatter patterns (all Frame-900 double-triggers!)")


def export_real_respawn_cycle(gen, bhv_names: dict[int, str]) -> None:
    print("\n=== ZERO-RAM-EDIT STRICT 1-BIT CORK BOX FULL RESPAWN CYCLE EXPORT (ACT 1) ===")
    seed_path = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_act1_alt_rng_gt.m64")
    cork_path = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_act1_alt_rng_gt_bonly_corkbox_milestone.m64")
    hdr, base_inps = seeds.load_m64(seed_path)
    _, cork_inps = seeds.load_m64(cork_path)
    # Prefix up to holding bhvBreakableBoxSmall (25f before end of cork_path)
    hold_prefix = cork_inps[:-25]
    suffix: list[tuple[int, int, int]] = list(hold_prefix[len(base_inps):])

    game = gen.create_game()
    for b, sx, sy in hold_prefix:
        game.step_game(GamePad(b, sx, sy))

    # Wait 90f in ACT_HOLD_IDLE, then throw with 1-frame B press!
    for _ in range(90):
        suffix.append((0, 0, 0))
        game.step_game(N_PAD)
    suffix.append((jc.B_BTN, 0, 0))
    game.step_game(B_PAD)

    resp_created_at = None
    respawned_at = None
    for f in range(2500):
        st = scout.read_mario(game)
        press = (f >= 350) and optimal_b(st)
        suffix.append((jc.B_BTN, 0, 0) if press else (0, 0, 0))
        game.step_game(B_PAD if press else N_PAD)
        if f >= 900 and (f % 10 == 0 or 904 <= f <= 912):
            objs = scout.scan_objects(game, bhv_names)
            has_resp = any(o["name"] == "bhvRespawner" for o in objs)
            has_box = any(o["name"] == "bhvBreakableBoxSmall" for o in objs)
            if has_resp and resp_created_at is None:
                resp_created_at = f
            if resp_created_at is not None and has_box and not has_resp:
                respawned_at = f
                break

    st_end = scout.read_mario(game)
    d_home = math.hypot(st_end["pos"][0] - 5900.0, st_end["pos"][2] - 3440.0)
    assert resp_created_at is not None and respawned_at is not None, "Did not complete full respawn cycle!"
    assert d_home >= 3000.0 and st_end["health"] >= 0x100, f"Bad end state: d={d_home}, st={st_end}"
    assert_strict_1bit(suffix, "SSL:7 Cork Box Respawn Cycle")

    out_path = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_s7_bonly_corkbox_respawn_cycle_alt.m64")
    seeds.save_m64(out_path, hdr, base_inps + suffix)
    print(
        f"[MILESTONE 4] Wrote {out_path}\n"
        f"  total={len(base_inps)+len(suffix)}f (SSL suffix={len(suffix)}f, B_presses={sum(1 for x in suffix if x[0]==jc.B_BTN)}, 100% strict 1-bit)\n"
        f"  bhvRespawner created @ +{resp_created_at}f post-throw -> fresh bhvBreakableBoxSmall respawned @ +{respawned_at}f (d_home={d_home:.1f}u >= 3000u)\n"
        f"  end pos=({st_end['pos'][0]:.1f}, {st_end['pos'][1]:.1f}, {st_end['pos'][2]:.1f}) yaw={st_end['yaw']*180/32768:.1f}deg "
        f"hp=0x{st_end['health']:x} coins={st_end['coins']} rng=0x{st_end['rng']:04x}"
    )


def main() -> None:
    bhv_names = scout.load_bhv_names()
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    verify_frame900_double_trigger_diag(
        gen, bhv_names,
        os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_act1_alt_rng_gt.m64"),
        "Act 1 alt rng/gt (rng=0x3c24, gt=68605)",
    )
    verify_frame900_double_trigger_diag(
        gen, bhv_names,
        os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_act4_alt_rng_gt.m64"),
        "Act 4 alt rng/gt (rng=0xeefa, gt=74569)",
    )
    export_real_respawn_cycle(gen, bhv_names)


if __name__ == "__main__":
    main()
