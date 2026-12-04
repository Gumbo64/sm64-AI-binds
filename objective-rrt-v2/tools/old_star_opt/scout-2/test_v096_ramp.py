#!/usr/bin/env python3
"""Test V096 RR:S4 JP-legal lower-route landing on tri[412..413] ramp (-1816..-1202, -1935..-1116, 5233..6257) with ZERO RAM edits!"""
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

    # First check: build scout-4's ZERO-EDIT r=164 yaw=-8192 state at (357,-1116,3929) fv=51.1 AND also test earlier direct Long Jump / Double Jump from r=125..140!
    sts = {}
    for r in range(1, 138):
        g.step_game(pus[116446 + r])
        if r >= 124: sts[r] = gen.copy(g)

    # 1) Build exact ZERO-EDIT yaw=-8192 state at r=164 (from scout-4 diag_v096_check_all_options.py)
    gen.copy_to(sts[128], g); s.refresh_base()
    for r in range(129, 138): g.step_game(GamePad(pus[116446 + r].button, -128, -128))
    for r in range(138, 154):
        p = pus[116446 + r]
        g.step_game(GamePad(p.button, -108, -67) if r <= 146 else GamePad(p.button, -128, -128))
    g.step_game(GamePad(0xc000, -48, -29))
    for r in range(155, 165): g.step_game(GamePad(0xc000 if r < 164 else 0x0000, -128, -128))
    st164 = gen.copy(g)
    print(f"ZERO-EDIT st164: pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) fv={s.fvel:.2f} yaw={s.yaw} act=0x{s.action:08x}")

    print("\n=== TEST A: ZERO-EDIT st164 (yaw=-8192, fv=51.1) -> Double Jump + Kick -> LAND ON tri[412..413] RAMP!! ===")
    hits = []
    for s1 in [(-128, -128), (-128, -64), (-128, 0), (-128, 64), (-128, 127), (-80, 127), (-40, 127)]:
        for r_b in range(14, 34, 2):
            for s2 in [(127, 127), (127, 64), (64, 127), (0, 127)]:
                gen.copy_to(st164, g); s.refresh_base()
                for k in range(r_b): g.step_game(GamePad(0x8000, s1[0], s1[1]))
                k_cur = r_b
                while s.fvel >= 27.9 and k_cur < 48:
                    g.step_game(GamePad(0x8000, s2[0], s2[1]))
                    k_cur += 1
                if s.fvel >= 27.9: continue
                g.step_game(GamePad(0xc000, s1[0], s1[1]))
                if s.action != 0x018008ac: continue
                for k2 in range(1, 35):
                    g.step_game(GamePad(0x8000, s1[0], s1[1]))
                    # Check if Mario landed on floor (not airborne!) at y > -2000 and x < -600!
                    if (s.action & 0x800) == 0 and s.pos[0] < -600 and s.pos[1] > -2000:
                        hits.append((s.pos[1], -(164 + k_cur + k2), 164 + k_cur + k2, tuple(round(v,1) for v in s.pos), round(s.fvel,1), hex(s.action), s1, r_b, s2))
                        break
                    if s.pos[1] < -2000: break
    hits.sort(reverse=True)
    print(f"  TOTAL ZERO-EDIT LANDINGS ON RAMP/PLATFORM FROM st164: {len(hits)}")
    for h in hits[:12]:
        print(f"    y={h[0]:7.1f} r={h[2]:3d} pos={h[3]} fv={h[4]} act={h[5]} s1={h[6]} r_b={h[7]} s2={h[8]}")

    print("\n=== TEST B: ZERO-EDIT DIRECT LONG JUMP / DOUBLE JUMP FROM r=128..137 (NO WALL-BONK AT ALL!) ===")
    hits_b = []
    for r0 in range(128, 138):
        for sx, sy in [(-127, -127), (-127, -90), (-127, -60), (-127, -30), (-127, 0), (-100, -127), (-60, -127)]:
            for move in ("LJ", "DJ_KICK", "TJ"):
                gen.copy_to(sts[r0], g); s.refresh_base()
                for k in range(85):
                    if move == "LJ":
                        if k == 0: pd = GamePad(0x2000, sx, sy)
                        elif k == 1: pd = GamePad(0xA000, sx, sy)
                        else: pd = GamePad(0x8000, sx, sy)
                    elif move == "DJ_KICK":
                        if k == 0: pd = GamePad(0x8000, sx, sy)
                        elif k < 25: pd = GamePad(0x8000, sx, sy)
                        elif s.fvel >= 27.9 and k < 45: pd = GamePad(0x8000, -sx, -sy)
                        elif s.action != 0x018008ac and s.fvel < 27.9 and k < 48: pd = GamePad(0xC000, sx, sy)
                        else: pd = GamePad(0x8000, sx, sy)
                    else:
                        pd = GamePad(0x8000, sx, sy)
                    g.step_game(pd)
                    if k > 20 and (s.action & 0x800) == 0 and s.pos[0] < -600 and s.pos[1] > -2000:
                        hits_b.append((s.pos[1], -(r0 + k), r0 + k, move, tuple(round(v,1) for v in s.pos), round(s.fvel,1), hex(s.action), (sx, sy)))
                        break
                    if s.pos[1] < -2000: break
    hits_b.sort(reverse=True)
    print(f"  TOTAL ZERO-EDIT DIRECT LANDINGS FROM r=128..137: {len(hits_b)}")
    for h in hits_b[:12]:
        print(f"    y={h[0]:7.1f} r={h[2]:3d} {h[3]:7s} pos={h[4]} fv={h[5]} act={h[6]} stk={h[7]}")

if __name__ == "__main__":
    main()
