#!/usr/bin/env python3
"""Fresh-eyes V096 RR:S4 lower-route Triple Jump / alternative gap-crossing test on baserom.jp.z64."""
import sys, math, ctypes, struct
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
    for r in range(1, 148):
        g.step_game(pus[116446 + r])
        if r in (117, 120, 124, 128, 130, 132, 134, 136, 146, 147):
            sts[r] = gen.copy(g)
        if r in (144, 145, 146, 147):
            print(f"JP US-pad r={r}: pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) fv={s.fvel:.1f} yaw={s.yaw} act=0x{s.action:08x}")

    # 1. Inspect ALL static surfaces touching x in [250, 420], z in [3850, 4050]
    gen.copy_to(sts[136], g); s.refresh_base()
    base_ptr = 0x00ca54d0
    print("\n=== Surfaces near (307..400, *, 3850..4050) ===")
    for i in range(1019):
        a = s.base + base_ptr + i * 0x30
        nx = ctypes.c_float.from_address(a + 0x1c).value
        ny = ctypes.c_float.from_address(a + 0x20).value
        nz = ctypes.c_float.from_address(a + 0x24).value
        vs = [tuple(ctypes.c_int16.from_address(a + 0x0a + 6*k + 2*j).value for j in range(3)) for k in range(3)]
        xs = [v[0] for v in vs]; ys = [v[1] for v in vs]; zs = [v[2] for v in vs]
        if max(xs) >= 280 and min(xs) <= 400 and max(zs) >= 3880 and min(zs) <= 4050 and max(ys) >= -1200 and min(ys) <= -700:
            if abs(ny) < 0.5:
                print(f"  surf[{i:4d}] x=[{min(xs)},{max(xs)}] y=[{min(ys)},{max(ys)}] z=[{min(zs)},{max(zs)}] n=({nx:+.2f},{ny:+.2f},{nz:+.2f})")

    # Also check Mario stick mapping at r=136!
    print("\n=== Stick -> Mario velocity mapping at r=136 ===")
    for sx, sy in [(0, 127), (127, 0), (-127, 0), (0, -127), (-127, 127), (-127, -127), (-108, -67)]:
        gen.copy_to(sts[136], g); s.refresh_base()
        # step 3 frames of walking/running
        for _ in range(3): g.step_game(GamePad(0, sx, sy))
        print(f"  stick=({sx:4d},{sy:4d}) -> yaw={s.yaw:6d} v=({s.vel[0]:5.1f},{s.vel[2]:5.1f})")

    # 2. Pure physics reachability of ACT_TRIPLE_JUMP (0x01000882) from (360, -1116, 3925) at yaw=-10788!
    # Check what fv0 is needed for Triple Jump (+ Jump Kick / Dive) to land on (-1202..-2482, -1116, 4619..5233)!
    print("\n=== PHYSICS CHECK: ACT_TRIPLE_JUMP from (365, -1116, 3925), yaw=-10788 ===")
    mb_off = C.JP["gMarioStates"]
    for fv0 in (28.0, 32.0, 36.0, 40.0, 44.0, 48.0):
        best = None
        for launch_y_ok in [0]:
            for stick_air in [(-127, -60), (-127, -40), (-127, -20), (-127, 0), (-127, 40), (-127, 80), (-127, 127)]:
                for kick_f in (None, 32, 36, 40, 44):
                    gen.copy_to(sts[136], g); s.refresh_base()
                    mb = s.base + mb_off
                    # Set pos=(365,-1116,3925), yaw=-10788, fvel=fv0, action=ACT_DOUBLE_JUMP_LAND (0x04000472) -> press A for Triple Jump!
                    ctypes.c_float.from_address(mb + 0x3c).value = 365.0
                    ctypes.c_float.from_address(mb + 0x40).value = -1116.0
                    ctypes.c_float.from_address(mb + 0x44).value = 3925.0
                    ctypes.c_int16.from_address(mb + 0x2e).value = -10788
                    ctypes.c_float.from_address(mb + 0x54).value = fv0
                    ctypes.c_uint32.from_address(mb + 0x0c).value = 0x04000472  # ACT_DOUBLE_JUMP_LAND
                    ctypes.c_uint16.from_address(mb + 0x18).value = 0
                    ctypes.c_uint16.from_address(mb + 0x1a).value = 0
                    hit_act = None
                    for k in range(65):
                        btn = 0x8000
                        if kick_f is not None and k == kick_f:
                            btn = 0xC000
                        elif kick_f is not None and k > kick_f:
                            btn = 0x8000
                        g.step_game(GamePad(btn, stick_air[0], stick_air[1]))
                        if k == 0: hit_act = s.action
                        if k > 5 and s.pos[1] <= -1115.5:
                            landed = (abs(s.pos[1] - (-1116.0)) < 1.0 and s.pos[0] < -1190.0 and s.pos[2] >= 4600.0)
                            cand = (1 if landed else 0, -s.pos[0], round(s.pos[0],1), round(s.pos[1],1), round(s.pos[2],1), k, hex(hit_act), stick_air, -1 if kick_f is None else kick_f)
                            if best is None or cand[:2] > best[:2]: best = cand
                            break
        print(f"  fv0={fv0:4.1f} -> {best}")

if __name__ == "__main__":
    main()
