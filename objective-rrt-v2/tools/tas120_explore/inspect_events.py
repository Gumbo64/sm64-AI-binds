#!/usr/bin/env python3
"""Deep-dive inspect of trick phases in 7310M for HARD_STARS_AND_TRICKS.md."""
import json
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator


def main():
    with open(jc.ROUTE_JSON) as f:
        route = json.load(f)
    visits = route["visits"]
    _, pads = jc.load_m64(jc.US_M64)
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    game = gen.create_game()
    su = jc.FastState(game, jc.US)

    # Check specific visits for death-exits, dupes, clones, SBLJ, caps, water
    watch = {17, 29, 40, 43, 59, 69, 80, 81, 91, 94, 101}
    by_entry = {v["entry_frame"]: v for v in visits if v["visit_idx"] in watch}
    by_exit = {v["exit_frame"]: v for v in visits if v["visit_idx"] in watch}
    max_exit = max(by_exit.keys())

    active = None
    events = []
    prev_stars = 0
    prev_coins = 0
    prev_held = 0
    prev_area = 0
    prev_water = 0

    for f in range(1, max_exit + 5):
        game.step_game(pads[f - 1])
        if f in by_entry:
            active = by_entry[f]
            events = []
            prev_stars = su.stars
            prev_coins = su.coins
            prev_held = su.held_obj
            prev_area = su.area
            prev_water = jc.read_i16(su.base, jc.US["gMarioStates"] + 0)
            water_lvl = jc.read_i32(su.base, jc.US["gMarioStates"] + 0x5C) if False else 0
            # read floor_type at gMarioStates + 0x70? Let's just log area/coins/stars/held/act

        if active is not None:
            rel = f - active["entry_frame"]
            if su.area != prev_area:
                events.append(f"rel={rel}:area {prev_area}->{su.area} coins={su.coins} pos={tuple(round(v,0) for v in su.pos)}")
                prev_area = su.area
            if su.held_obj != prev_held:
                events.append(f"rel={rel}:held {prev_held:#x}->{su.held_obj:#x} coins={su.coins} rc={su.red_coins} pos={tuple(round(v,0) for v in su.pos)}")
                prev_held = su.held_obj
            if su.stars != prev_stars:
                events.append(f"rel={rel}:STAR {prev_stars}->{su.stars} act={su.action:#x} coins={su.coins} pos={tuple(round(v,0) for v in su.pos)}")
                prev_stars = su.stars
            if active["visit_idx"] == 81 and su.coins != prev_coins:
                if su.coins >= prev_coins + 5 or su.coins in (1, 10, 20, 50, 80, 100):
                    events.append(f"rel={rel}:coins {prev_coins}->{su.coins} pos={tuple(round(v,0) for v in su.pos)}")
            prev_coins = su.coins

        if f in by_exit:
            v = by_exit[f]
            print(f"\n=== V{v['visit_idx']:03d} {v['level_name']} (dur={v['duration']}f, exit={f}) ===")
            for e in events[:35]:
                print(" ", e)
            if len(events) > 35:
                print(f"  ... ({len(events)} total events)")
            active = None


if __name__ == "__main__":
    main()
