#!/usr/bin/env python3
"""SSL Painting-Entry Spawning Displacement & Alt-Seed Generator (US ROM).

Inspects Castle Basement (L6A3) painting-entry kinematics from the 60-star
prefix (`us_ssl_act2_alt_rng_gt.m64` @ f=69199, `ACT_IDLE` outside SSL door)
and systematically sweeps entry position across all three SSL painting-warp
strips (E8 left, E9 center, EA right), approach actions/velocities
(walk, jump, double-jump, dive, dive-slide, long-jump, kick, dust-brake),
and Star-Select A-press frame offsets.

Documents and empirically verifies:
  1. Why true `gMarioPlatform` Spawning Displacement is JP-only on N64/WASM
     (`clear_mario_platform()` in `object_list_processor.c:476` `#ifndef VERSION_JP`,
     plus `init_mario()` zeroing `pos/vel/fv/faceAngle` and `ACT_SPAWN_SPIN_AIRBORNE`
     overwriting `fv=2.0`, `slideVelX/Z`, `vel[0/2]`), leaving Frame-1 SSL
     spawn `(655.0, 1038.0, 6566.0), yaw=+90.0 deg` and first `ACT_IDLE`
     `(699.5, 38.0, 6566.0)` strictly invariant across all US painting entries.
  2. How Castle Basement kinematics + Star-Select timing DO generate distinct
     Frame-0-valid `(rng, gt)` Act-2 seeds (`stars=60, ssl_mask=0x01, cf=4`)
     with ZERO RAM edits, and tests whether any reachable `(rng, gt)` alters
     `Crazy Box #1` grab or initial `FFG2` height (`y=787.9`).
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import struct
import sys
from typing import Callable

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
HOST_VENTURI = "/workspaces/sm64-combined/sm64-AI-binds/venturi"
sys.path.insert(0, os.path.join(HOST_VENTURI, "tools", "jp_port"))
sys.path.insert(0, os.path.join(HOST_VENTURI, "tools"))

from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402
import jp_core as jc  # noqa: E402
import ssl_bonly_make_alt_seeds as seeds  # noqa: E402
import ssl_bonly_physics_scout as scout  # noqa: E402

DOOR_IDLE_FRAME = 69199  # First ACT_IDLE frame in L6A3 (-2918, -1177, -1291)
DEFAULT_REF = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_act2_alt_rng_gt.m64")

# Offsets in struct MarioState (verified from include/types.h)
MARIO_slideVelX = 0x58
MARIO_slideVelZ = 0x5C
MARIO_floor = 0x68


def read_full_spawn_state(game) -> dict:
    base = jc._base_ptr(game)
    U = jc.US
    m = U["gMarioStates"]
    st = seeds.read_state(game)
    st["vel"] = (
        jc.read_f32(base, m + jc.MARIO_vel),
        jc.read_f32(base, m + jc.MARIO_vel + 4),
        jc.read_f32(base, m + jc.MARIO_vel + 8),
    )
    st["slide_vel"] = (
        jc.read_f32(base, m + MARIO_slideVelX),
        jc.read_f32(base, m + MARIO_slideVelZ),
    )
    return st


def run_entry_recipe(
    gen: SM64GameGenerator,
    game,
    snap_door,
    prefix_inputs: list[tuple[int, int, int]],
    name: str,
    build_approach: Callable[[], list[tuple[int, int, int]]],
    act_wait: int = 22,
) -> dict | None:
    jc.restore_mutable(gen, game, snap_door)
    tail: list[tuple[int, int, int]] = []
    approach = build_approach()

    entered_wall = False
    wall_enter_state = None
    for inp in approach:
        st = read_full_spawn_state(game)
        if st["action"] == 0x00001300:  # ACT_DISAPPEARED
            entered_wall = True
            wall_enter_state = st
            break
        tail.append(inp)
        game.step_game(GamePad(*inp))
        st2 = read_full_spawn_state(game)
        if st2["action"] == 0x00001300:
            entered_wall = True
            wall_enter_state = st
            break

    if not entered_wall:
        # Finish pushing north into SSL wall if approach got close
        for j in range(60):
            st = read_full_spawn_state(game)
            if st["action"] == 0x00001300:
                entered_wall = True
                wall_enter_state = st
                break
            inp = (jc.A_BTN if (j % 12 < 6) else 0, 0, 127)
            tail.append(inp)
            game.step_game(GamePad(*inp))
            st2 = read_full_spawn_state(game)
            if st2["action"] == 0x00001300:
                entered_wall = True
                wall_enter_state = st
                break

    if not entered_wall:
        return None

    # Wait neutrally until Level 8 (Star Select loads)
    reached_l8 = False
    for _ in range(130):
        st = seeds.read_state(game)
        if st["level"] == 8:
            reached_l8 = True
            break
        tail.append((0, 0, 0))
        game.step_game(GamePad(0, 0, 0))
    if not reached_l8:
        return None

    # Star Select: wait act_wait frames, press A, wait for L8A1 spawn (0x00001924)
    pressed_a = False
    for _ in range(300):
        st = seeds.read_state(game)
        if st["level"] == 8 and st["area"] == 1 and st["action"] == 0x00001924:
            break
        if not pressed_a and st["act_timer"] >= act_wait:
            tail.append((jc.A_BTN, 0, 0))
            game.step_game(GamePad(jc.A_BTN, 0, 0))
            pressed_a = True
        else:
            tail.append((0, 0, 0))
            game.step_game(GamePad(0, 0, 0))

    spawn_st = read_full_spawn_state(game)
    if not (
        spawn_st["level"] == 8
        and spawn_st["area"] == 1
        and spawn_st["action"] == 0x00001924
        and spawn_st["act"] == 2
        and spawn_st["stars"] == 60
        and spawn_st["ssl_mask"] == 0x01
        and spawn_st["cf"] == 4
    ):
        return None

    # Step neutrally to first ACT_IDLE frame and inspect FFG2 + Crazy Box #1
    bhv_names = scout.load_bhv_names()
    ffg2_y0 = None
    for o in scout.scan_objects(game, bhv_names):
        if o["name"] == "bhvFlyGuy" and 1000.0 < o["pos"][0] < 2000.0:
            ffg2_y0 = round(o["pos"][1], 2)

    idle_frames = 0
    for _ in range(60):
        st = read_full_spawn_state(game)
        if st["action"] == 0x0C400201:
            break
        tail.append((0, 0, 0))
        game.step_game(GamePad(0, 0, 0))
        idle_frames += 1
    idle_st = read_full_spawn_state(game)

    # Probe Crazy Box #1 grab under 1-bit optimal_b punches
    snap_idle = jc.dump_mutable(gen, game)
    cbox_grab_f = None
    for f in range(250):
        st_m = scout.read_mario(game)
        press = st_m["action"] in (0x0C400201, 0x0C400205)
        game.step_game(GamePad(jc.B_BTN if press else 0, 0, 0))
        st_m2 = scout.read_mario(game)
        if st_m2["action"] == 0x00000383:
            cbox_grab_f = f
            cbox_grab_x = round(st_m2["pos"][0], 2)
            break
    else:
        cbox_grab_x = None

    # Re-truncate tail right at L8A1 spawn (before idle_frames)
    spawn_tail = tail[: len(tail) - idle_frames] if idle_frames else tail
    return {
        "name": name,
        "act_wait": act_wait,
        "total_frames": len(prefix_inputs) + len(spawn_tail),
        "wall_enter_pos": [round(v, 2) for v in wall_enter_state["pos"]],
        "wall_enter_fv": round(wall_enter_state["fv"], 2),
        "wall_enter_yaw_deg": round(wall_enter_state["yaw"] * 180.0 / 32768.0, 2),
        "wall_enter_act": f"0x{wall_enter_state['action']:08x}",
        "spawn_pos": [round(v, 2) for v in spawn_st["pos"]],
        "spawn_vel": [round(v, 2) for v in spawn_st["vel"]],
        "spawn_slide_vel": [round(v, 2) for v in spawn_st["slide_vel"]],
        "spawn_fv": round(spawn_st["fv"], 2),
        "spawn_yaw_deg": round(spawn_st["yaw"] * 180.0 / 32768.0, 2),
        "idle_pos": [round(v, 2) for v in idle_st["pos"]],
        "idle_yaw_deg": round(idle_st["yaw"] * 180.0 / 32768.0, 2),
        "rng": f"0x{spawn_st['rng']:04x}",
        "gt": spawn_st["gt"],
        "ffg2_y0": ffg2_y0,
        "crazy_box_grab_f": cbox_grab_f,
        "crazy_box_grab_x": cbox_grab_x,
        "inputs": prefix_inputs + spawn_tail,
    }


def build_recipes() -> list[tuple[str, Callable[[], list[tuple[int, int, int]]], int]]:
    recipes: list[tuple[str, Callable[[], list[tuple[int, int, int]]], int]] = []

    # 1. Sweep horizontal painting strips (E8 left, E9 center, EA right)
    for sx in (-60, -30, 0, 30, 60):
        recipes.append((
            f"walk_jump_sx{sx:+d}",
            lambda sx=sx: [(0, sx, 127)] * 22 + [(jc.A_BTN, sx, 127)] * 6 + [(0, sx, 127)] * 20,
            22,
        ))

    # 2. High-speed dive / dive-slide into SSL painting wall
    for sx in (-40, 0, 40):
        recipes.append((
            f"dive_in_sx{sx:+d}",
            lambda sx=sx: [(0, sx, 127)] * 16 + [(jc.B_BTN, sx, 127)] * 2 + [(0, sx, 127)] * 30,
            22,
        ))

    # 3. Long jump (Z + A while moving) into SSL painting wall (high forwardVel ~48)
    for wait_walk in (12, 16, 20):
        recipes.append((
            f"long_jump_w{wait_walk}",
            lambda w=wait_walk: [(0, 0, 127)] * w + [(jc.Z_TRIG, 0, 127)] * 2 + [(jc.Z_TRIG | jc.A_BTN, 0, 127)] * 4 + [(0, 0, 127)] * 25,
            22,
        ))

    # 4. Dust-spawning turnaround / brake / punch before jumping in (varies rng!)
    for wait_n in (0, 2, 4, 6, 8):
        recipes.append((
            f"punch_dust_w{wait_n}",
            lambda w=wait_n: [(0, 0, 0)] * w + [(jc.B_BTN, 0, 0)] + [(0, 0, 0)] * 12 + [(0, 0, 127)] * 16 + [(jc.A_BTN, 0, 127)] * 6 + [(0, 0, 127)] * 20,
            22,
        ))

    for brake_len in (14, 18, 22):
        recipes.append((
            f"brake_turn_b{brake_len}",
            lambda b=brake_len: [(0, -40, 127)] * 16 + [(0, 0, -127)] * b + [(0, 0, 127)] * 35 + [(jc.A_BTN, 0, 127)] * 6 + [(0, 0, 127)] * 20,
            22,
        ))

    # 5. Star-Select wait sweep (varies gt)
    for aw in (18, 20, 22, 24, 26, 30, 35, 42):
        recipes.append((
            f"star_select_aw{aw}",
            lambda: [(0, -40, 127)] * 18 + [(jc.A_BTN, 0, 127)] * 6 + [(0, 0, 127)] * 20,
            aw,
        ))

    return recipes


def main() -> None:
    ap = argparse.ArgumentParser(description="SSL Painting-Entry Spawning Displacement & Alt-Seed Generator")
    ap.add_argument("--ref", default=DEFAULT_REF, help="60-star SSL Act-2 reference .m64")
    ap.add_argument("--export-dir", default="", help="Optional directory to export unique (rng, gt) Act-2 .m64 seeds")
    ap.add_argument("--json-out", default="", help="Optional JSON summary output path")
    args = ap.parse_args()

    hdr, ref_inputs = seeds.load_m64(args.ref)
    prefix_inputs = ref_inputs[:DOOR_IDLE_FRAME]
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    game = gen.create_game()
    for inp in prefix_inputs:
        game.step_game(GamePad(*inp))
    snap_door = jc.dump_mutable(gen, game)

    results = []
    for name, fn, aw in build_recipes():
        res = run_entry_recipe(gen, game, snap_door, prefix_inputs, name, fn, act_wait=aw)
        if res is not None:
            results.append(res)
            print(
                f"[ENTRY] {name:22s} | wall={res['wall_enter_pos']} fv={res['wall_enter_fv']:5.2f} "
                f"-> L8A1 spawn={res['spawn_pos']} yaw={res['spawn_yaw_deg']:6.2f} "
                f"idle={res['idle_pos']} rng={res['rng']} gt={res['gt']} "
                f"ffg2_y0={res['ffg2_y0']} cbox_f={res['crazy_box_grab_f']}@{res['crazy_box_grab_x']}"
            )
        else:
            print(f"[MISS ] {name:22s} did not reach L8A1 Act 2")

    unique_spawns = {(tuple(r["spawn_pos"]), r["spawn_yaw_deg"], tuple(r["idle_pos"])) for r in results}
    unique_rng_gt = {(r["rng"], r["gt"]) for r in results}
    cbox_skips = [r["name"] for r in results if r["crazy_box_grab_f"] is None]
    print("\n=== SUMMARY ===")
    print(f"Successful Act-2 entries : {len(results)}")
    print(f"Unique (spawn_pos, yaw, idle_pos) states: {len(unique_spawns)} -> {unique_spawns}")
    print(f"Unique (rng, gt) pairs   : {len(unique_rng_gt)}")
    print(f"Crazy Box #1 skips       : {len(cbox_skips)} {cbox_skips}")

    if args.export_dir:
        os.makedirs(args.export_dir, exist_ok=True)
        seen = set()
        for r in results:
            key = (r["rng"], r["gt"])
            if key in seen:
                continue
            seen.add(key)
            fname = f"us_ssl_act2_disp_{r['name']}_{r['rng']}_gt{r['gt']}.m64"
            out_p = os.path.join(args.export_dir, fname)
            seeds.save_m64(out_p, hdr, r["inputs"])
        print(f"Exported {len(seen)} unique (rng, gt) seeds to {args.export_dir}")

    if args.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
        slim = [{k: v for k, v in r.items() if k != "inputs"} for r in results]
        with open(args.json_out, "w") as f:
            json.dump(
                {
                    "ref": args.ref,
                    "door_idle_frame": DOOR_IDLE_FRAME,
                    "unique_spawns": [
                        {"spawn_pos": list(u[0]), "spawn_yaw_deg": u[1], "idle_pos": list(u[2])}
                        for u in unique_spawns
                    ],
                    "unique_rng_gt_count": len(unique_rng_gt),
                    "entries": slim,
                },
                f,
                indent=2,
            )
        print(f"Wrote JSON summary to {args.json_out}")


if __name__ == "__main__":
    main()
