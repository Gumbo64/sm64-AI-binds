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
for k in range(134): g.step_game(us_pads[116447 + k])
st134 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Test A: From (440, -1116, 3830) (60u north of z=3929 wall!), TRIPLE_JUMP (fv_djl=25..36) -> Frame-1 DIVE aiming at z=5200..6000 ramp!
print("=== Test A: TRIPLE_JUMP -> Frame-1 DIVE from (440, -1116, 3830) to z=5200..6000 ramp ===")
for fv_djl in (24.0, 28.0, 32.0, 34.0, 36.0):
    hits = []
    for ys in range(-6500, -11500, -250):
        jp_gen.copy_to(st134, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        yr = ys * math.pi / 32768.0
        ctypes.c_float.from_address(base + m + 0x3c).value = 440.0
        ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
        ctypes.c_float.from_address(base + m + 0x44).value = 3830.0
        ctypes.c_float.from_address(base + m + 0x48).value = fv_djl * math.sin(yr)
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = fv_djl * math.cos(yr)
        ctypes.c_float.from_address(base + m + 0x54).value = fv_djl
        ctypes.c_int16.from_address(base + m + 0x2e).value = ys
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x04000472
        ctypes.c_uint16.from_address(base + m + 0x18).value = 0
        ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
        sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
        g.step_game(GamePad(0x8000, sx, sy))
        if sj.action != 0x01000882: continue
        g.step_game(GamePad(0xc000, sx, sy))
        for f in range(2, 65):
            g.step_game(GamePad(0x8000, sx, sy))
            p = sj.pos
            fh = ctypes.c_float.from_address(base + m + 0x70).value
            if p[0] <= -1150 and fh > -2500 and p[1] <= fh + 10:
                hits.append((ys, f, (round(p[0],0), round(p[1],0), round(p[2],0)), round(fh,0), hex(sj.action), round(sj.fvel,1)))
                break
            if p[1] < -2500 or sj.action == 0x10208b0: break
    print(f"  fv_djl={fv_djl:4.1f}: {len(hits)} hits -> {hits[:3]}")

# Test B: EVEN SIMPLER!! Normal DOUBLE_JUMP (fv_g=34..48) -> Frame-1 DIVE from (440, -1116, 3830) to z=5400..6000 ramp!!
print("\n=== Test B: DOUBLE_JUMP -> Frame-1 DIVE from (440, -1116, 3830) to z=5400..6000 ramp ===")
for fv_g in (34.0, 40.0, 44.0, 48.0):
    hits = []
    for ys in range(-6500, -11500, -250):
        jp_gen.copy_to(st134, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        yr = ys * math.pi / 32768.0
        ctypes.c_float.from_address(base + m + 0x3c).value = 440.0
        ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
        ctypes.c_float.from_address(base + m + 0x44).value = 3830.0
        ctypes.c_float.from_address(base + m + 0x48).value = fv_g * math.sin(yr)
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = fv_g * math.cos(yr)
        ctypes.c_float.from_address(base + m + 0x54).value = fv_g
        ctypes.c_int16.from_address(base + m + 0x2e).value = ys
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x04000471
        ctypes.c_uint16.from_address(base + m + 0x18).value = 0
        ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
        sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
        g.step_game(GamePad(0x8000, sx, sy))
        if sj.action != 0x03000881: continue
        g.step_game(GamePad(0xc000, sx, sy))
        for f in range(2, 65):
            g.step_game(GamePad(0x8000, sx, sy))
            p = sj.pos
            fh = ctypes.c_float.from_address(base + m + 0x70).value
            if p[0] <= -1150 and fh > -2500 and p[1] <= fh + 10:
                hits.append((ys, f, (round(p[0],0), round(p[1],0), round(p[2],0)), round(fh,0), hex(sj.action), round(sj.fvel,1)))
                break
            if p[1] < -2500 or sj.action == 0x10208b0: break
    print(f"  fv_g={fv_g:4.1f}: {len(hits)} hits -> {hits[:3]}")
