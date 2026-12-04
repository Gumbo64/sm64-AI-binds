#!/usr/bin/env python3
"""Test Leg 2 of V096 lower Donut-Ramp route: (-13.1, -1935, 6268) at r=186 -> (-1202, -1935, 6257) -> up tri[412..413] ramp to (-1400, -1116, 5233) on baserom.jp.z64!"""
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
    for r in range(1, 125): g.step_game(pus[116446 + r])
    # Leg 1: run 11f (-44, -128), LJ -> lands at (-13.1, -1935.0, 6268.0) at r=186!
    for _ in range(11): g.step_game(GamePad(0, -44, -128))
    g.step_game(GamePad(0x2000, -44, -128))
    g.step_game(GamePad(0xA000, -44, -128))
    for k in range(2, 52):
        g.step_game(GamePad(0x8000, -44, -128))
        if k > 25 and (s.action & 0x800) == 0:
            break
    print(f"End Leg 1 (r={124+11+k}): pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:08x} yaw={s.yaw}")
    st_ledge = gen.copy(g)

    # 1) Fast climb up ledge (press A when actionTimer allows, i.e., hold A or press A on frame 1..11) and check when Mario is free to move!
    # Wait: in SM64 ACT_LEDGE_GRAB, pressing A immediately triggers ACT_LEDGE_CLIMB_FAST after ~10f, OR pressing A+stick!
    # Actually let's check: holding stick forward + pressing A each frame until action != 0x0800034b and != 0x0000054c!
    for btn_pat in ("A_once_1", "A_alt", "A_10"):
        gen.copy_to(st_ledge, g); s.refresh_base()
        free_k = None
        for j in range(1, 30):
            if btn_pat == "A_once_1": btn = 0x8000 if j == 1 else 0
            elif btn_pat == "A_alt": btn = 0x8000 if (j % 2 == 1) else 0
            else: btn = 0x8000 if j == 10 else 0
            g.step_game(GamePad(btn, 0, -128))
            if s.action not in (0x0800034b, 0x0000054c, 0x0000054d):
                free_k = j; break
        print(f"  climb {btn_pat}: free at +{free_k}f pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:08x} fv={s.fvel:.1f}")

    # 2) From free state after ledge climb, check stick directions and Jump/Dive-Rollout/Long-Jump WEST to (-1202, -1935, 6257)!
    gen.copy_to(st_ledge, g); s.refresh_base()
    # Wait: can we drop + wall-kick OR fast-climb -> run/LJ west?
    for j in range(1, 25):
        g.step_game(GamePad(0x8000 if j == 1 else 0, 0, -128))
        if s.action not in (0x0800034b, 0x0000054c, 0x0000054d):
            break
    r_free = 186 + j
    st_free = gen.copy(g)
    print(f"\nFree on Donut Block at r={r_free}: pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:08x}")
    # Check what stick direction moves WEST (-X) here!
    for sx, sy in [(-128, 0), (127, 0), (0, 127), (0, -128), (-128, 64), (-128, -64)]:
        gen.copy_to(st_free, g); s.refresh_base()
        for _ in range(5): g.step_game(GamePad(0, sx, sy))
        print(f"  stick=({sx:4d},{sy:4d}) -> pos={tuple(round(v,1) for v in s.pos)} yaw={s.yaw} fv={s.fvel:.1f}")

    # Now test jumping / diving / LJ WEST from st_free onto (-690..-1816, -1935, 6257..6871)!
    print("\n=== TEST: Jump/LJ/Dive WEST from Donut Block onto (-690..-1816, -1935, 6257..6871) ===")
    best = []
    for sx, sy in [(-128, 0), (-128, -32), (-128, -64), (-128, 32), (-128, 64)]:
        for run_f in (2, 4, 6, 8, 10, 12):
            for move in ("LJ", "DIVE_RO", "JUMP_DIVE"):
                gen.copy_to(st_free, g); s.refresh_base()
                for _ in range(run_f): g.step_game(GamePad(0, sx, sy))
                if s.pos[1] < -1960: continue
                for k in range(50):
                    if move == "LJ":
                        btn = 0x2000 if k == 0 else (0xA000 if k == 1 else 0x8000)
                    elif move == "DIVE_RO":
                        btn = 0x4000 if k == 0 else (0x8000 if k == 2 else 0)
                    else:
                        btn = 0x8000 if k == 0 else (0x4000 if k == 4 else 0)
                    g.step_game(GamePad(btn, sx, sy))
                    if k > 8 and (s.action & 0x800) == 0 and s.pos[0] < -690 and abs(s.pos[1] - (-1935.0)) < 15.0:
                        best.append((r_free + run_f + k, s.pos[0], move, tuple(round(v,1) for v in s.pos), round(s.fvel,1), hex(s.action), (sx, sy), run_f))
                        break
                    if s.pos[1] < -2050: break
    best.sort()
    print(f"Landings on (-690..-1816, -1935, 6257..6871): {len(best)}")
    for b in best[:15]:
        print(f"  *** r={b[0]:3d} {b[2]:9s} pos={b[3]} fv={b[4]} act={b[5]} stk={b[6]} run={b[7]} ***")

if __name__ == "__main__":
    main()
