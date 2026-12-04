#!/usr/bin/env python3
"""Inspect JP seeds and object lists for Slice 5 (HMC:S2, SSL:S6, JRB:S4, JRB:S2)."""
import os
import sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator

COURSE_NAMES = ["BoB","WF","JRB","CCM","BBH","HMC","LLL","SSL","DDD","SL","WDW","TTM","THI","TTC","RR"]

def inspect_file(gen, path):
    full = os.path.join(OBRRT_ROOT, path) if not os.path.isabs(path) else path
    if not os.path.exists(full):
        print(f"MISSING: {path}")
        return
    hdr, pads = C.load_m64(full)
    g = gen.create_game()
    s = C.FastState(g, C.JP)
    for p in pads:
        g.step_game(p)
    miss = {}
    for i, nm in enumerate(COURSE_NAMES):
        b = s.course_stars[i]
        if nm in ("HMC", "SSL", "JRB"):
            miss[nm] = [f"S{k+1}" if k < 6 else "100c" for k in range(7) if not (b & (1 << k))]
    pos = s.pos
    print(f"=== {path} ({len(pads)}f) ===")
    print(f"  lvl={s.level}.{s.area} act={s.act} stars={s.stars} coins={s.coins} rc={s.red_coins} action=0x{s.action:x} pos=({pos[0]:.1f},{pos[1]:.1f},{pos[2]:.1f})")
    print(f"  missing HMC/SSL/JRB: {miss}")

def main():
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    targets = [
        "tools/jp_port/chain/v040.m64",
        "tools/jp_port/chain/v056.m64",
        "tools/jp_port/chain/stuck_v062_seed.m64",
        "tools/jp_port/chain/stuck_v063_seed.m64",
        "runs/jp120_cleanup/blitz_02_jrb_s2/course_entry.m64",
        "runs/jp120_cleanup/blitz_01b_jrb_s4/seed_99_8rc.m64",
        "runs/jp120_cleanup/b103_unlocked_basement_99star.m64",
    ]
    for t in targets:
        inspect_file(gen, t)

if __name__ == "__main__":
    main()
