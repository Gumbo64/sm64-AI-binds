#!/usr/bin/env python3
"""Inspect Basement 6.3 frames between chain/v040 (75203) and HMC entry (75513) in chain/v042.m64."""
import ctypes, json, os, sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, pads40 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v040.m64"))
    _, pads42 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v042.m64"))

    gj = jp_gen.create_game()
    sj = C.FastState(gj, C.JP)
    for p in pads40:
        gj.step_game(p)

    print(f"Start @ {len(pads40)}: lvl={sj.level}.{sj.area} rng=0x{sj.rng:04x} gt={sj.gt} act=0x{sj.action:x} pos={sj.pos}")
    prev_rng = sj.rng
    idle_start = None
    for i in range(len(pads40), 75515):
        p = pads42[i]
        gj.step_game(p)
        dr = (sj.rng != prev_rng)
        if sj.level == 6 and not sj.busy() and not sj.in_save_menu() and not sj.in_blocking_dialog() and idle_start is None:
            idle_start = i
        if i < len(pads40) + 5 or i > 75455 or (i % 15 == 0) or dr or sj.act_select:
            print(f"  f={i:5d} lvl={sj.level}.{sj.area} act_sel={int(sj.act_select)} save={int(sj.in_save_menu())} busy={int(sj.busy())} rng=0x{sj.rng:04x}{'*' if dr else ' '} gt={sj.gt} act=0x{sj.action:08x} pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:7.1f}) pad=(0x{p.button:04x},{p.stick_x:4d},{p.stick_y:4d})")
        prev_rng = sj.rng
    print(f"First controllable hub frame: {idle_start}")


if __name__ == "__main__":
    main()
