import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V096_M64 = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"
_, jp_pads = jp_core.load_m64(V096_M64)
_, us_pads = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)
for i in range(143102): g.step_game(jp_pads[i])
states = {}
for k in range(138):
    if k >= 124: states[k] = jp_gen.copy(g)
    g.step_game(us_pads[116447 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# 1. Map exact (x0, z0) sweetspot for TRIPLE_JUMP (fv0=33) -> Frame-1 DIVE!
print("=== Sweetspot map (x0=420..470, z0=3840..3910) ===")
for z0 in (3850, 3865, 3880, 3895, 3910):
    ok_xs = []
    for x0 in range(420, 480, 5):
        for ys in range(-12150, -11750, 50):
            jp_gen.copy_to(states[134], g); sj.refresh_base()
            base = sj.base; m = jp_core.JP["gMarioStates"]
            yr = ys * math.pi / 32768.0
            ctypes.c_float.from_address(base + m + 0x3c).value = float(x0)
            ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
            ctypes.c_float.from_address(base + m + 0x44).value = float(z0)
            ctypes.c_float.from_address(base + m + 0x48).value = 33.0 * math.sin(yr)
            ctypes.c_float.from_address(base + m + 0x4c).value = 69.0
            ctypes.c_float.from_address(base + m + 0x50).value = 33.0 * math.cos(yr)
            ctypes.c_float.from_address(base + m + 0x54).value = 33.0
            ctypes.c_int16.from_address(base + m + 0x2e).value = ys
            ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x01000882
            ctypes.c_uint16.from_address(base + m + 0x18).value = 0
            ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
            hit = False
            for f in range(1, 40):
                sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
                btn = 0xc000 if f == 1 else 0x8000
                g.step_game(GamePad(btn, sx, sy))
                p = sj.pos
                fh = ctypes.c_float.from_address(base + m + 0x70).value
                if p[0] <= -1200 and fh > -1200 and p[1] <= fh + 5:
                    ok_xs.append((x0, ys, round(p[0],0), round(p[2],0)))
                    hit = True; break
                if p[1] < -1280 or sj.action == 0x10208b0: break
            if hit: break
    print(f"  z0={z0}: {len(ok_xs)} hits -> {ok_xs[:4]} ... {ok_xs[-2:] if len(ok_xs)>4 else ''}")

# 2. Real gamepad search from k=125..135!
# Wait: why didn't our earlier search hit? Let's print where ACT_DOUBLE_JUMP_LAND lands!
print("\n=== Diagnostic: Real-gamepad JUMP -> DOUBLE_JUMP landing positions from k=127..134 ===")
best_d = []
for k0 in range(127, 134):
    for turn_f in range(0, 6):
        for y1 in (-11900, -12000, -12100):
            for mag_j1 in (127, 90, 60, 0, -60):
                for mag_dj in (127, 90, 60, 0):
                    jp_gen.copy_to(states[k0], g); sj.refresh_base()
                    seq = []
                    # Turn in ACT_WALKING
                    for _ in range(turn_f):
                        sx, sy = stick_for_yaw(y1, sj.lakitu_yaw, 127)
                        p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
                    if sj.action != 0x04000440: continue
                    # Press A -> ACT_JUMP
                    sx, sy = stick_for_yaw(y1, sj.lakitu_yaw, 127)
                    p = GamePad(0x8000, sx, sy); g.step_game(p); seq.append(p)
                    if sj.action != 0x03000880: continue
                    # Short hop JUMP
                    for f in range(25):
                        if sj.action != 0x03000880: break
                        if mag_j1 >= 0:
                            sx, sy = stick_for_yaw(y1, sj.lakitu_yaw, mag_j1)
                        else:
                            sx, sy = stick_for_yaw(y1 + 32768, sj.lakitu_yaw, -mag_j1)
                        p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
                    if sj.action != 0x04000470: continue
                    # Press A -> ACT_DOUBLE_JUMP
                    sx, sy = stick_for_yaw(y1, sj.lakitu_yaw, 127)
                    p = GamePad(0x8000, sx, sy); g.step_game(p); seq.append(p)
                    if sj.action != 0x03000881: continue
                    # Short hop DOUBLE_JUMP
                    for f in range(28):
                        if sj.action != 0x03000881: break
                        sx, sy = stick_for_yaw(y1, sj.lakitu_yaw, mag_dj)
                        p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
                    if sj.action != 0x04000472: continue
                    px, py, pz = sj.pos
                    if abs(py - (-1116.0)) > 1.0 or sj.fvel <= 20.5: continue
                    d_sweet = math.hypot(px - 442.0, pz - 3875.0)
                    if d_sweet < 35.0:
                        # TRY TRIPLE_JUMP -> FRAME-1 DIVE RIGHT NOW!!
                        st_tj = jp_gen.copy(g)
                        for air_y in (sj.yaw, sj.yaw - 1000, sj.yaw + 1000, -11950, -12000):
                            jp_gen.copy_to(st_tj, g); sj.refresh_base()
                            seq2 = list(seq)
                            sx, sy = stick_for_yaw(air_y, sj.lakitu_yaw, 127)
                            p = GamePad(0x8000, sx, sy); g.step_game(p); seq2.append(p)
                            if sj.action != 0x01000882: continue
                            # Frame 1: Press B (0xc000) -> ACT_DIVE!
                            sx, sy = stick_for_yaw(air_y, sj.lakitu_yaw, 127)
                            p = GamePad(0xc000, sx, sy); g.step_game(p); seq2.append(p)
                            if sj.action != 0x0188088a: continue
                            for f in range(42):
                                sx, sy = stick_for_yaw(air_y, sj.lakitu_yaw, 127)
                                p = GamePad(0x8000, sx, sy); g.step_game(p); seq2.append(p)
                                pos = sj.pos
                                fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
                                if pos[0] <= -1200 and fh > -1200 and pos[1] <= fh + 5:
                                    k_arr = k0 + len(seq2)
                                    print(f"  *** JACKPOT!! REAL GAMEPAD LANDING!! k_arr={k_arr} (US=210, {k_arr-210:+d}f!!) djl=({px:.1f},{pz:.1f}) yaw={sj.yaw} land=({pos[0]:.1f},{pos[1]:.1f},{pos[2]:.1f}) act=0x{sj.action:x} fv={sj.fvel:.1f} params={(k0,turn_f,y1,mag_j1,mag_dj,air_y)} ***")
                                    sys.exit(0)
                                if pos[1] < -1280 or sj.action == 0x10208b0: break
                    best_d.append((d_sweet, k0+len(seq), round(px,1), round(pz,1), round(sj.fvel,1), sj.yaw, (k0,turn_f,y1,mag_j1,mag_dj)))
best_d.sort()
print("Closest DJL states to (442, 3875):")
for r in best_d[:10]:
    print(" ", r)
