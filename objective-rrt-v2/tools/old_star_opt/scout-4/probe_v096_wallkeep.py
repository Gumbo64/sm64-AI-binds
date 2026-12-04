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
for i in range(143102):
    g.step_game(jp_pads[i])
for k in range(145):
    g.step_game(us_pads[116447 + k])
st145 = jp_gen.copy(g)

def wall_info(s):
    wptr = ctypes.c_uint32.from_address(s.base + jp_core.JP["gMarioStates"] + 0x60).value
    if wptr == 0: return None
    nx = ctypes.c_float.from_address(s.base + wptr + 0x1c).value
    ny = ctypes.c_float.from_address(s.base + wptr + 0x20).value
    nz = ctypes.c_float.from_address(s.base + wptr + 0x24).value
    return (round(nx,3), round(ny,3), round(nz,3))

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Test holding ACT_FORWARD_ROLLOUT at (357, -1000, 3929) or (357, -1000, 3910) or (370, -1000, 3929)
# with different yaws to see EXACT wallDYaw speed preservation on JP!
def test_wall_keep(x0, y0, z0, yaw_s16, fv0=49.2, vy0=-6.0):
    jp_gen.copy_to(st145, g)
    sj.refresh_base()
    base = sj.base
    m = jp_core.JP["gMarioStates"]
    yr = yaw_s16 * math.pi / 32768.0
    ctypes.c_float.from_address(base + m + 0x3c).value = x0
    ctypes.c_float.from_address(base + m + 0x40).value = y0
    ctypes.c_float.from_address(base + m + 0x44).value = z0
    ctypes.c_float.from_address(base + m + 0x48).value = fv0 * math.sin(yr)
    ctypes.c_float.from_address(base + m + 0x4c).value = vy0
    ctypes.c_float.from_address(base + m + 0x50).value = fv0 * math.cos(yr)
    ctypes.c_float.from_address(base + m + 0x54).value = fv0
    ctypes.c_int16.from_address(base + m + 0x2e).value = yaw_s16
    ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x010008a6 # ACT_FORWARD_ROLLOUT
    res = []
    for f in range(1, 20):
        sx, sy = stick_for_yaw(yaw_s16, sj.lakitu_yaw)
        g.step_game(GamePad(0, sx, sy))
        p = sj.pos
        res.append((f, round(p[0],1), round(p[1],1), round(p[2],1), round(sj.fvel,2), hex(sj.action), wall_info(sj)))
        if sj.action != 0x010008a6:
            break
    return res

print("=== Test A: Against corner (357, -1000, 3929) ===")
for yv in (-8192, -8191, -8193, -8000, -7500, -9000, -10788):
    r = test_wall_keep(357.0, -1000.0, 3929.0, yv)
    print(f"  yaw={yv:6d}: f1={r[0]} last={r[-1]}")

print("\n=== Test B: Against x=357 wall only (357, -1000, 3850) ===")
for yv in (-8192, -8000, -7000, -6000, -10788):
    r = test_wall_keep(357.0, -1000.0, 3850.0, yv)
    print(f"  yaw={yv:6d}: f1={r[0]} last={r[-1]}")

print("\n=== Test C: Against z=3929 wall only (450, -1000, 3929) ===")
for yv in (-8192, -9000, -10788, -12000):
    r = test_wall_keep(450.0, -1000.0, 3929.0, yv)
    print(f"  yaw={yv:6d}: f1={r[0]} last={r[-1]}")
