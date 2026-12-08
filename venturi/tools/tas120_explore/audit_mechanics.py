#!/usr/bin/env python3
"""Audit exact mechanics of all hard 120-star visits in 7310M (US) + sync_report.json (JP)."""
import json
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator


def main():
    with open(jc.ROUTE_JSON) as f:
        route = json.load(f)
    visits = route["visits"]
    with open("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/sync_report.json") as f:
        sr = json.load(f)
    sr_map = {v["visit_idx"]: v for v in sr["per_visit_audit"]}

    _, pads = jc.load_m64(jc.US_M64)
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    game = gen.create_game()
    su = jc.FastState(game, jc.US)

    watch = {17, 18, 29, 30, 36, 37, 38, 40, 43, 47, 55, 57, 59, 62, 69, 70, 77, 80, 81, 91, 94, 96, 101, 106, 107}
    by_entry = {v["entry_frame"]: v for v in visits if v["visit_idx"] in watch}
    by_exit = {v["exit_frame"]: v for v in visits if v["visit_idx"] in watch}
    max_exit = max(by_exit.keys())

    active = None
    max_fv = 0.0
    areas = []
    held_frames = 0
    wing_frames = 0
    metal_frames = 0
    vanish_frames = 0

    for f in range(1, max_exit + 5):
        game.step_game(pads[f - 1])
        if f in by_entry:
            active = by_entry[f]
            max_fv = 0.0
            areas = [su.area]
            held_frames = 0
            wing_frames = 0
            metal_frames = 0
            vanish_frames = 0
            entry_rng = su.rng
            entry_ttc = su.ttc_speed
            entry_water = jc.read_i16(su.base, jc.US["gMarioStates"] + 0)  # ignore, check water_level below
            entry_pos = su.pos
            entry_lives = jc.read_i8(su.base, jc.US["gMarioStates"] + jc.MARIO_numLives)

        if active is not None:
            if su.area not in areas:
                areas.append(su.area)
            if abs(su.fvel) > abs(max_fv):
                max_fv = su.fvel
            if su.held_obj != 0:
                held_frames += 1
            fl = su.flags
            if fl & 0x08: wing_frames += 1
            if fl & 0x04: metal_frames += 1
            if fl & 0x02: vanish_frames += 1

        if f in by_exit:
            v = by_exit[f]
            vi = v["visit_idx"]
            srv = sr_map[vi]
            exit_lives = jc.read_i8(su.base, jc.US["gMarioStates"] + jc.MARIO_numLives)
            print(
                f"V{vi:03d} {v['level_name']:7s} act={v['act']} dur={v['duration']:4d}f "
                f"areas={areas} max_fv={max_fv:9.1f} held={held_frames:3d}f "
                f"caps(W/M/V)=({wing_frames},{metal_frames},{vanish_frames}) "
                f"lives={entry_lives}->{exit_lives} ttc={entry_ttc} rng={entry_rng:#06x} "
                f"jp_status={srv['status']:15s} jp_delta={srv.get('stage1_delta_frames')} "
                f"stars={[s['star_label'] for s in v['stars_collected']]}"
            )
            active = None


if __name__ == "__main__":
    main()
