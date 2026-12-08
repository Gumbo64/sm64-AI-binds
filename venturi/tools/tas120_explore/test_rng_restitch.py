#!/usr/bin/env python3
"""Test controllable-frame wait restitching (d=0,1,2,3,5,10f at first controllable frame) across all 15 100c + TTC + bosses."""
import json
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def main():
    with open(jc.ROUTE_JSON) as f:
        route = json.load(f)
    visits = route["visits"]
    target_indices = [
        2, 14, 19, 27, 30, 41, 53, 57, 62, 70, 77, 81, 91, 94, 101,
        100, 102, 103, 104, 105,
        37, 59, 69, 80,
    ]
    target_set = set(target_indices)
    _, pads = jc.load_m64(jc.US_M64)
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    game = gen.create_game()
    su = jc.FastState(game, jc.US)

    # entry_frame in route.json is 1-based frame index AFTER pads[entry_frame - 1]
    by_entry = {v["entry_frame"]: v for v in visits if v["visit_idx"] in target_set}
    max_exit = max(v["exit_frame"] for v in by_entry.values())
    neutral = GamePad(0, 0, 0)

    def controllable(s):
        return s.play_mode == 0 and (s.action & 0x000001C0) != 0x00000100 and s.action != 0 and s.transition == 0

    for f in range(1, max_exit + 5):
        game.step_game(pads[f - 1])
        if f in by_entry:
            v = by_entry[f]
            vi = v["visit_idx"]
            save_entry = jc.dump_mutable(gen, game)
            su.refresh_base()
            # Find first controllable frame inside the visit
            ctrl_offset = None
            for rel in range(0, min(200, v["duration"])):
                if controllable(su):
                    ctrl_offset = rel
                    break
                game.step_game(pads[f + rel])
            if ctrl_offset is None:
                ctrl_offset = 0
            save_ctrl = jc.dump_mutable(gen, game)
            su.refresh_base()
            rng_ctrl = su.rng
            gt_ctrl = su.gt
            ttc_ctrl = su.ttc_speed
            start_stars = su.stars

            rest_pads = pads[f + ctrl_offset : v["exit_frame"] + 30]
            outcomes = {}
            for d in (0, 1, 2, 3, 5, 10):
                jc.restore_mutable(gen, game, save_ctrl)
                su.refresh_base()
                for _ in range(d):
                    game.step_game(neutral)
                max_c = 0
                gained = 0
                for p in rest_pads:
                    game.step_game(p)
                    max_c = max(max_c, su.coins)
                    gained = max(gained, su.stars - start_stars)
                outcomes[d] = (gained, max_c)

            jc.restore_mutable(gen, game, save_entry)
            su.refresh_base()
            exp = len(v["stars_collected"])
            s_out = " ".join(f"d={d}:{st}/{mc}c" for d, (st, mc) in outcomes.items())
            ok = sum(1 for d in (1, 2, 3, 5, 10) if outcomes[d][0] >= exp)
            print(f"V{vi:03d} {v['level_name']:7s} ctrl=+{ctrl_offset:3d}f exp={exp}* ttc={ttc_ctrl} rng={rng_ctrl:#06x} gt={gt_ctrl:6d} ok={ok}/5 | {s_out}")


if __name__ == "__main__":
    main()
