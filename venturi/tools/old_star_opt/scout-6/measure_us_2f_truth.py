#!/usr/bin/env python3
"""Measure exact US 7310M ground-truth timeline for V066..V092 (all of 2F),
plus diagnose V074/V075/V079/V080/V087 RNG vs GT sensitivity.
"""
import json
import struct
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools" / "jp_port"))
import jp_core as jc

def main():
    # 1. Measure US 7310M V066..V092 exact timeline
    gen_us = jc.SM64GameGenerator.from_file(jc.US_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    g = gen_us.create_game()
    su = jc.FastState(g, jc.US)

    # Replay US up to frame 113000 (just past V092)
    prev_stars = 0
    prev_lv = 0
    prev_cs = bytes(25)
    prev_sf = 0
    events = []
    # Track L6A2 idle/exit frames right after each star gain
    waiting_l6 = False
    last_star_ev = None

    for f in range(113000):
        g.step_game(us_pads[f])
        if f < 85000:
            prev_stars = su.stars
            prev_lv = su.level
            prev_cs = su.course_stars
            prev_sf = su.save_flags
            continue
        cur_stars = su.stars
        cur_lv = su.level
        cur_cs = su.course_stars
        cur_sf = su.save_flags
        if cur_stars != prev_stars:
            # Find which course/sf changed
            diff = []
            for ci in range(25):
                d = cur_cs[ci] ^ prev_cs[ci]
                if d:
                    diff.append(f"c{ci}:0x{d:02x}->0x{cur_cs[ci]:02x}")
            dsf = cur_sf ^ prev_sf
            if dsf:
                diff.append(f"sf:0x{dsf:08x}")
            ev = {
                "star_f": f + 1,
                "stars": int(cur_stars),
                "lv": int(cur_lv),
                "area": int(su.area),
                "diff": ",".join(diff),
                "l6_exit_f": None,
                "l6_exit_act": None,
                "l6_exit_pos": None,
                "l6_exit_rng": None,
            }
            events.append(ev)
            last_star_ev = ev
            waiting_l6 = (cur_lv != 6)
        if waiting_l6 and cur_lv == 6 and su.area == 2 and int(su.action) in (0x1926, 0x192d):
            last_star_ev["l6_exit_f"] = f + 1
            last_star_ev["l6_exit_act"] = f"0x{int(su.action):x}"
            last_star_ev["l6_exit_pos"] = [round(float(x), 1) for x in su.pos]
            last_star_ev["l6_exit_rng"] = f"0x{int(su.rng):04x}"
            waiting_l6 = False
        prev_stars = cur_stars
        prev_lv = cur_lv
        prev_cs = cur_cs
        prev_sf = cur_sf

    print("=== US 7310M 2F Timeline (f=85000..113000) ===")
    prev_exit = None
    for i, ev in enumerate(events):
        ex = ev["l6_exit_f"] or ev["star_f"]
        dur = (ex - prev_exit) if prev_exit is not None else 0
        print(
            f"  #{i:2d} star={ev['stars']:3d} star_f={ev['star_f']:6d} l6_f={str(ev['l6_exit_f']):>6s} "
            f"dur={dur:4d} lv={ev['lv']:2d}A{ev['area']} {ev['diff']:24s} "
            f"exit={ev['l6_exit_act']} {ev['l6_exit_pos']} rng={ev['l6_exit_rng']}"
        )
        if ev["l6_exit_f"] is not None:
            prev_exit = ev["l6_exit_f"]

    out_path = ROOT / "runs/old_star_opt/scout-6/2f_onpace/us_2f_timeline.json"
    out_path.write_text(json.dumps(events, indent=2))
    print(f"Saved {out_path}")

if __name__ == "__main__":
    main()
