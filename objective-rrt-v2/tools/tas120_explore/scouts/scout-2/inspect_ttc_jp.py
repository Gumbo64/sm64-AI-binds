#!/usr/bin/env python3
"""Inspect JP TTC seeds, objects, stars, and STOPPED(3) vs SLOW(0) vs RANDOM(2) object behavior."""
import os
import sys
import struct
import json
from collections import defaultdict

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def inspect_seed(path, label):
    hdr, pads = jc.load_m64(path)
    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    game = gen.create_game()
    sj = jc.FastState(game, jc.JP)
    transitions = []
    last_lv = -1
    for i, pad in enumerate(pads):
        game.step_game(pad)
        lv = sj.level
        if lv != last_lv:
            transitions.append((i+1, last_lv, lv, sj.area, sj.act, sj.ttc_speed, sj.stars, sj.coins, tuple(round(v, 1) for v in sj.pos), hex(sj.rng)))
            last_lv = lv
    print(f"=== {label} ({path}, {len(pads)}f) ===")
    print("  Last 8 transitions:")
    for t in transitions[-8:]:
        print("   ", t)
    print(f"  End: f={len(pads)} L{sj.level}A{sj.area} act={sj.act} ttc_spd={sj.ttc_speed} stars={sj.stars} coins={sj.coins} rc={sj.red_coins} pos={tuple(round(v,1) for v in sj.pos)} mact={hex(sj.action)} rng={hex(sj.rng)} gt={sj.gt}")
    # Check TTC stars mask
    # Read course 14 stars byte if available
    return pads, transitions

if __name__ == "__main__":
    p = os.path.join(ROOT, "runs/coin100_ttc_jp_stopped_seed.m64")
    if os.path.exists(p):
        inspect_seed(p, "coin100_ttc_jp_stopped_seed")
    p2 = os.path.join(ROOT, "runs/coin100_ttc_jp_blue_done.m64")
    if os.path.exists(p2):
        inspect_seed(p2, "coin100_ttc_jp_blue_done")
