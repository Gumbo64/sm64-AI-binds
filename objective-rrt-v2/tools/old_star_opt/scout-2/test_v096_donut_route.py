#!/usr/bin/env python3
"""Test V096 RR:S4 lower-route jump from y=-1116 platform directly onto (-690,-1935,6257) OR Donut Blocks (230/25/-179, -2089, 6564) OR (332..844, -1935..-1526, 6257) on baserom.jp.z64!"""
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

    # Save states from r=117..136 on y=-1116 platform!
    sts = {}
    for r in range(1, 137):
        g.step_game(pus[116446 + r])
        if r >= 117: sts[r] = gen.copy(g)

    # First: from r=125 (871, -1116, 3414, yaw=-1022, fv=44.4) running STRAIGHT SOUTH (+Z) toward z=3979!
    # In SM64 at r=125..130, check what stick moves Mario along +Z (toward z=3979..6564) and -X/+Z!
    gen.copy_to(sts[125], g); s.refresh_base()
    print(f"r=125: pos={tuple(round(v,1) for v in s.pos)} fv={s.fvel:.1f} yaw={s.yaw} act=0x{s.action:08x}")
    # Step 10 frames holding various sticks to reach z~3929 with high fv and yaw near 0..-6000!
    hits = []
    for r0 in (124, 126, 128, 130, 132):
        for steer_run in [(0, -128), (-32, -128), (-64, -128), (-96, -128), (-128, -128), (32, -128)]:
            for run_f in (6, 10, 14, 18):
                gen.copy_to(sts[r0], g); s.refresh_base()
                for _ in range(run_f):
                    g.step_game(GamePad(0, steer_run[0], steer_run[1]))
                if (s.action & 0x800) != 0 or s.pos[1] < -1120: continue
                st_launch = gen.copy(g)
                # Try 1) Long Jump (Z then Z+A) clearing z=3979 fence? Remember z=3979 fence is y=-963 (153u tall)!
                # So Long Jump only clears if launched back ~100u OR use Double Jump / Jump+Kick / Sideflip!
                # Let's test: (a) LJ, (b) Jump -> Jump-Kick, (c) Dive -> Rollout -> Double Jump -> Kick, (d) Jump -> Dive!
                for mode in ("LJ", "J_DIVE", "J_KICK"):
                    gen.copy_to(st_launch, g); s.refresh_base()
                    kicked = False
                    for k in range(105):
                        if mode == "LJ":
                            btn = 0x2000 if k == 0 else (0xA000 if k == 1 else 0x8000)
                        elif mode == "J_DIVE":
                            btn = 0x8000 if k == 0 else (0xC000 if k == 20 else 0x8000)
                        else:
                            if k == 0: btn = 0x8000
                            elif not kicked and k >= 28 and s.fvel < 28.0:
                                btn = 0xC000; kicked = True
                            else: btn = 0x8000
                        stk = steer_run
                        if mode == "J_KICK" and not kicked and 24 <= k <= 38 and s.fvel >= 28.0:
                            stk = (-steer_run[0], -steer_run[1])
                        g.step_game(GamePad(btn, stk[0], stk[1]))
                        if k > 25 and (s.action & 0x800) == 0 and s.pos[2] > 5000 and s.pos[1] > -2200:
                            hits.append((s.pos[0], s.pos[1], -(r0+run_f+k), r0+run_f+k, mode, tuple(round(v,1) for v in s.pos), round(s.fvel,1), hex(s.action), r0, steer_run, run_f))
                            break
                        if s.pos[1] < -2300: break
    # Sort by most negative x (closest to -1202!), then highest y!
    hits.sort(key=lambda h: (h[0], -h[1], -h[2]))
    print(f"\nTOTAL ZERO-EDIT LANDINGS ON LOWER PLATFORMS / DONUTS (z>5000, y>-2200): {len(hits)}")
    for h in hits[:20]:
        print(f"  *** r={h[3]:3d} {h[4]:6s} pos={h[5]} fv={h[6]} act={h[7]} (r0={h[8]} run={h[10]} stk={h[9]}) ***")

if __name__ == "__main__":
    main()
