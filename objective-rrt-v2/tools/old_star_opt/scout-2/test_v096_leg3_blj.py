#!/usr/bin/env python3
"""Test Leg 3 of V096 lower Donut-Ramp route: BLJ up tri[412..413] ramp from (-1418.7, -1935.0, 6282.0) at r=247 to (-1400..-2400, -1116, 4619..5233) OR straight to Star 4 (-5850, -700, 4950)!"""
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
    # Leg 1: r=124 -> r=186 (-13.1, -1935.0, 6268.0)
    for _ in range(11): g.step_game(GamePad(0, -44, -128))
    g.step_game(GamePad(0x2000, -44, -128))
    g.step_game(GamePad(0xA000, -44, -128))
    for k in range(2, 52):
        g.step_game(GamePad(0x8000, -44, -128))
        if k > 25 and (s.action & 0x800) == 0: break
    # Fast ledge climb to r=205
    for j in range(1, 25):
        btn = 0x8000 if (j % 2 == 1 and s.action == 0x0800034b) else 0
        g.step_game(GamePad(btn, -128, -32))
        if s.action in (0x04000440, 0x0c400201): break
    # Leg 2: run 11f (-128, 0), LJ -> lands at (-1418.7, -1935.0, 6282.0) at r=247!
    for _ in range(11): g.step_game(GamePad(0, -128, 0))
    g.step_game(GamePad(0x2000, -128, 0))
    g.step_game(GamePad(0xA000, -128, 0))
    for k in range(2, 45):
        g.step_game(GamePad(0x8000, -128, 0))
        if k > 8 and (s.action & 0x800) == 0: break
    print(f"End Leg 2 (r={205+11+k}): pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:08x} fv={s.fvel:.1f} yaw={s.yaw}")
    st_base = gen.copy(g)

    # Check stick directions at st_base!
    for sx, sy in [(0, 127), (0, -128), (127, 0), (-128, 0), (90, -90), (64, -128)]:
        gen.copy_to(st_base, g); s.refresh_base()
        for _ in range(8): g.step_game(GamePad(0, sx, sy))
        print(f"  base stick=({sx:4d},{sy:4d}) -> pos={tuple(round(v,1) for v in s.pos)} yaw={s.yaw} fv={s.fvel:.1f}")

    # Test 1: Simple climb up tri[412..413] ramp (running/jumping north -Z, i.e., stick=(0, 127)?) to y=-1116!
    print("\n=== TEST 1: Walk/Jump/Wallkick/BLJ up tri[412..413] ramp to y=-1116 (z<=5233) ===")
    # Also test BLJ backwards up the ramp: face +Z (yaw~0) or +X/+Z (yaw~4000..12000), crouch Z, spam A+Z while holding stick toward -Z!
    for turn_stk in [(0, -128), (32, -128), (64, -128), (96, -128), (127, -128), (127, -64)]:
        for turn_f in (3, 6, 9, 12):
            for blj_stk in [(0, 127), (-32, 127), (-64, 127), (-96, 127), (-128, 127), (-128, 64), (0, 0)]:
                gen.copy_to(st_base, g); s.refresh_base()
                # Step onto ramp base first (z < 6257) or turn around!
                for _ in range(3): g.step_game(GamePad(0, 0, 127)) # nudge north onto ramp
                for _ in range(turn_f): g.step_game(GamePad(0, turn_stk[0], turn_stk[1]))
                # Initiate LJ facing south/east, then pull stick north/west for BLJ!
                g.step_game(GamePad(0x2000, turn_stk[0], turn_stk[1]))
                g.step_game(GamePad(0xA000, turn_stk[0], turn_stk[1]))
                min_fv = 0.0; top_hit = None; star_hit = None
                for k in range(1, 95):
                    # Reactive BLJ: whenever on ground (not airborne) press Z+A, else Z!
                    on_g = (s.action & 0x800) == 0
                    btn = 0xA000 if (on_g or k % 2 == 0) else 0x2000
                    g.step_game(GamePad(btn, blj_stk[0], blj_stk[1]))
                    if s.fvel < min_fv: min_fv = s.fvel
                    if top_hit is None and s.pos[1] >= -1120 and s.pos[2] <= 5260 and -2600 <= s.pos[0] <= -1180:
                        top_hit = (k, tuple(round(v,1) for v in s.pos), round(s.fvel,1), hex(s.action))
                    if s.stars >= 92:
                        star_hit = (k, tuple(round(v,1) for v in s.pos))
                        break
                    if s.pos[1] < -2400: break
                if star_hit or (top_hit and min_fv < -65.0):
                    print(f"  turn={turn_stk}({turn_f}f) blj={blj_stk} -> min_fv={min_fv:.1f} top={top_hit} STAR={star_hit}")

if __name__ == "__main__":
    main()
