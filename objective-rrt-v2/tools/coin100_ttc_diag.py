#!/usr/bin/env python3
"""Diagnose TTC 100-coin (7310M V101, gTTCSpeedSetting=2 RANDOM) clock-hand entry,
RNG-over-time drift, and random-platform restitching behavior in SM64 US WASM.

Usage:
  /workspaces/sm64-combined/sm64-binds/python/.venv/bin/python3 tools/coin100_ttc_diag.py
"""
import ctypes
import json
import os
import sys

BASE_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE_DIR, "tools/jp_port"))

from sm64_binds import GamePad, SM64GameGenerator
from jp_core import (
    MARIO_numCoins,
    MARIO_numStars,
    US,
    US_ROM,
    FastState,
    load_m64,
    read_i16,
    read_u16,
    restore_mutable,
    dump_mutable,
)

MANIFEST = os.path.join(BASE_DIR, "runs/coin100_m64/manifest.json")
VISIT_M64 = os.path.join(BASE_DIR, "runs/coin100_m64/ttc_visit.m64")

IDLE = GamePad(0, 0, 0)


def read_rng(st: FastState) -> int:
    return read_u16(st.base, st.A["gRandomSeed16"])


def read_coins(st: FastState) -> int:
    return read_i16(st.base, st.A["gMarioStates"] + MARIO_numCoins)


def read_stars(st: FastState) -> int:
    return read_i16(st.base, st.A["gMarioStates"] + MARIO_numStars)


def main() -> int:
    with open(MANIFEST) as fp:
        info = json.load(fp)["courses"]["ttc"]
    _, pads = load_m64(VISIT_M64)
    entry_f = info["entry_frame"]
    exit_f = info["visit_m64_frames"]

    gen = SM64GameGenerator.from_file(US_ROM)
    game = gen.create_game()
    st = FastState(game, US)

    # 1. Trace exact clock-hand entry & first controllable frame inside TTC
    # Walk from 30f before entry_f through visit end
    for f in range(1, entry_f - 30):
        game.step_game(pads[f - 1])
    pre_clock_save = dump_mutable(gen, game)

    first_ctrl = None
    ref_trace = {}
    rng_changes_in_ttc = 0
    prev_rng = None
    for f in range(entry_f - 30, exit_f + 1):
        game.step_game(pads[f - 1])
        rng = read_rng(st)
        if f >= entry_f - 5 and f <= entry_f + 95:
            if f in (entry_f - 5, entry_f, entry_f + 1, entry_f + 44, entry_f + 45, entry_f + 85):
                x, y, z = st.pos
                print(
                    f"  entry trace f={f} (rel={f-entry_f:+d}): lv={st.level}.{st.area} act={st.act} "
                    f"ttc_spd={st.ttc_speed} action={st.action:#010x} rng={rng:#06x} pos=({x:.1f},{y:.1f},{z:.1f})"
                )
        if st.level == 14 and st.area == 1 and first_ctrl is None and (st.action & 0x1C0) != 0x100 and st.action != 0:
            first_ctrl = f
            x, y, z = st.pos
            print(
                f"  FIRST CONTROLLABLE IN TTC: f={f} (rel={f-entry_f:+d}) ttc_spd={st.ttc_speed} "
                f"rng={rng:#06x} pos=({x:.1f},{y:.1f},{z:.1f})"
            )
        if first_ctrl is not None and f >= first_ctrl:
            if prev_rng is not None and rng != prev_rng:
                rng_changes_in_ttc += 1
            prev_rng = rng
            ref_trace[f] = (st.level, st.area, st.pos, read_coins(st), read_stars(st), rng, st.action)

    print(
        f"Reference TTC V101: entry={entry_f} first_ctrl={first_ctrl} exit={exit_f} "
        f"dur={exit_f-entry_f}f rng_ticks_in_ttc={rng_changes_in_ttc} "
        f"final_stars={ref_trace[exit_f][4]} final_coins={ref_trace[exit_f-1][3]}"
    )

    # 2. Check sensitivity to inserting d idle frames at first_ctrl (and at mid-visit checkpoints!)
    # Save state at first_ctrl and at several mid-visit checkpoints (rel=+200, +500, +800)
    checkpoints = [
        ("first_ctrl", first_ctrl),
        ("post_blj_top", entry_f + 350),
        ("mid_blue_sw", entry_f + 720),
        ("late_reds", entry_f + 1020),
    ]
    restore_mutable(gen, game, pre_clock_save)
    ck_saves = {}
    for f in range(entry_f - 30, exit_f + 1):
        if any(f == cf for _, cf in checkpoints):
            ck_saves[f] = dump_mutable(gen, game)
        game.step_game(pads[f - 1])

    print("\n--- TTC_SPEED_RANDOM Restitch / Delay Sensitivity Probe ---")
    for label, cf in checkpoints:
        print(f"\nCheckpoint {label} (f={cf}, rel={cf-entry_f}, ref_coins={ref_trace[cf][3]}, ref_rng={ref_trace[cf][5]:#06x}):")
        for d in [0, 1, 2, 3, 5]:
            restore_mutable(gen, game, ck_saves[cf])
            for _ in range(d):
                game.step_game(IDLE)
            first_div = None
            max_coins = ref_trace[cf][3]
            final_stars = 0
            rng_match_at_div = None
            for f in range(cf, exit_f):
                game.step_game(pads[f - 1])
                c = read_coins(st)
                if c > max_coins:
                    max_coins = c
                r_lv, r_ar, r_pos, r_c, r_s, r_rng, _ = ref_trace[f + 1]
                pos = st.pos
                dist = ((pos[0]-r_pos[0])**2 + (pos[1]-r_pos[1])**2 + (pos[2]-r_pos[2])**2) ** 0.5
                if first_div is None and (st.level != r_lv or dist > 180.0):
                    first_div = (f + 1 - cf, f + 1 - entry_f, dist, read_rng(st), r_rng, c, r_c)
                    rng_match_at_div = (read_rng(st) == r_rng)
            final_stars = read_stars(st)
            if first_div is None:
                print(f"  d={d}f: NO DIVERGENCE! peak_coins={max_coins} final_stars={final_stars}")
            else:
                df, rel_f, dist, r1, r2, c1, c2 = first_div
                print(
                    f"  d={d}f: DIVERGED +{df}f (rel={rel_f}, dist={dist:.0f}u, rng={r1:#06x} vs ref {r2:#06x}, "
                    f"coins={c1} vs {c2}) -> peak_coins={max_coins}, final_stars={final_stars}"
                )

    # 3. Also check if pre-clock-entry wait changes gTTCSpeedSetting!
    print("\n--- Clock-Hand Entry Mode Sensitivity (pre-entry wait before jumping into clock) ---")
    for w in range(0, 6):
        restore_mutable(gen, game, pre_clock_save)
        for _ in range(w):
            game.step_game(IDLE)
        entered_spd = None
        for f in range(entry_f - 30, entry_f + 100):
            game.step_game(pads[f - 1])
            if st.level == 14 and entered_spd is None:
                entered_spd = (f + w, st.ttc_speed, read_rng(st))
                break
        print(f"  pre_clock_wait={w}f: entered={entered_spd}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
