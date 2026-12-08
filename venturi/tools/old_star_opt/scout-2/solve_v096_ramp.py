#!/usr/bin/env python3
"""Prototype Leg 1 + Leg 2 of V096 RR:S4 Lower Donut-Ramp Route on baserom.jp.z64 (ZERO RAM edits!)."""
import sys, math
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

def main():
    _, p96 = C.load_m64(f"{BASE}/runs/old_star_opt/scout-4/v096_rr_s4_onpace.m64")
    _, pus = C.load_m64(C.US_M64)
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    g = gen.create_game(); s = C.FastState(g, C.JP)
    for p in p96[:143102]: g.step_game(p)
    sts = {}
    for r in range(1, 134):
        g.step_game(pus[116446 + r])
        if r >= 122: sts[r] = gen.copy(g)

    # Leg 1: Land ON TOP (ACT_LONG_JUMP_LAND 0x00000479 or similar, NOT ACT_LEDGE_GRAB 0x0800034b!)
    # of Donut Block (-179, -1935, 6564) or (25, -1935, 6564) or (230, -1935, 6564)!
    # Notice earlier: launch=(771.9, -1116, 3792.7) hit z=6268 (the front edge of the donut block!).
    # So launching 2-4 frames LATER (closer to z=3900) OR higher (Double Jump!) lands ON TOP (z~6400..6600)!
    top_hits = []
    for r0 in (124, 126, 128, 130):
        for sx in range(-72, -20, 4):
            for run_f in range(6, 18):
                gen.copy_to(sts[r0], g); s.refresh_base()
                for _ in range(run_f): g.step_game(GamePad(0, sx, -128))
                if (s.action & 0x800) != 0 or s.pos[1] < -1120: continue
                g.step_game(GamePad(0x2000, sx, -128))
                g.step_game(GamePad(0xA000, sx, -128))
                if s.action != 0x03000888: continue
                for k in range(2, 65):
                    g.step_game(GamePad(0x8000, sx, -128))
                    if k > 30 and (s.action & 0x800) == 0 and s.pos[2] > 6000 and s.pos[1] > -2100:
                        is_ledge = (s.action == 0x0800034b)
                        top_hits.append((1 if is_ledge else 0, s.pos[0], r0+run_f+k, tuple(round(v,1) for v in s.pos), round(s.fvel,1), hex(s.action), r0, run_f, sx))
                        break
                    if s.pos[1] < -2100: break
    top_hits.sort()
    print(f"Leg 1 Donut/Platform landings: {len(top_hits)} (clean top landings: {sum(1 for h in top_hits if h[0]==0)})")
    for h in top_hits[:20]:
        print(f"  {'LEDGE' if h[0] else 'TOP!!'} x={h[1]:7.1f} r={h[2]:3d} pos={h[3]} fv={h[4]} act={h[5]} (r0={h[6]} run={h[7]} sx={h[8]})")

if __name__ == "__main__":
    main()
