import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V096_M64 = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"
US_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64"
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

# Check wall pointer & wall normal at k=146 on JP vs US!
def check_wall(yaw_val, z_off=0.0):
    jp_gen.copy_to(st145, g)
    sj.refresh_base()
    base = sj.base
    m = jp_core.JP["gMarioStates"]
    if yaw_val is not None:
        ctypes.c_int16.from_address(base + m + 0x2e).value = yaw_val
    if z_off != 0.0:
        ctypes.c_float.from_address(base + m + 0x44).value += z_off
    out = []
    for f in range(146, 165):
        g.step_game(us_pads[116447 + f])
        if f in (146, 147, 150, 155, 160, 163, 164):
            p = sj.pos
            out.append((f, round(p[0],1), round(p[1],1), round(p[2],1), round(sj.fvel,1), hex(sj.action)))
    return out

print("JP default (yaw=-10788):")
for row in check_wall(None): print(" ", row)

for yv in (-8192, -8191, -8193, -8000, -8500, -10000, -10788):
    r = check_wall(yv)
    print(f"JP yaw={yv:6d}: k146={r[0]} k163={r[5]} k164={r[6]}")

# Also check if sticking slightly different at k=134..137 (BEFORE rollout!) achieves yaw=-8192 or hits z=3929 wall first!
print("\n=== Check US vs JP exact wall at k=146 ===")
us_gen = SM64GameGenerator.from_file(US_ROM)
gu = us_gen.create_game()
su = jp_core.FastState(gu, jp_core.US)
for i in range(116447 + 146):
    gu.step_game(us_pads[i])
gu.step_game(us_pads[116447 + 146])
# Read m->wall (+0x60) -> normal (+0x1c, +0x20, +0x24)
def wall_info(s, addr_m):
    wptr = ctypes.c_uint32.from_address(s.base + addr_m + 0x60).value
    if wptr == 0:
        return None
    nx = ctypes.c_float.from_address(s.base + wptr + 0x1c).value
    ny = ctypes.c_float.from_address(s.base + wptr + 0x20).value
    nz = ctypes.c_float.from_address(s.base + wptr + 0x24).value
    return (hex(wptr), round(nx,3), round(ny,3), round(nz,3))

print("US k=146 pos=", su.pos, "fv=", su.fvel, "wall=", wall_info(su, jp_core.US["gMarioStates"]))
jp_gen.copy_to(st145, g)
sj.refresh_base()
g.step_game(us_pads[116447 + 145])
g.step_game(us_pads[116447 + 146])
print("JP k=146 pos=", sj.pos, "fv=", sj.fvel, "wall=", wall_info(sj, jp_core.JP["gMarioStates"]))
