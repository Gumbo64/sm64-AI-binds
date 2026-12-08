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

print("=== Exact JP V096 replay of US V095 (u=115388) k=0..410 ===")
st_sky = None; k_sky = None
for k in range(415):
    p = us_pads[115388 + k]
    g.step_game(p)
    pos = sj.pos
    if k % 25 == 0 or (pos[1] > 1800 and st_sky is None):
        print(f"  k={k:3d} pos=({pos[0]:7.1f},{pos[1]:7.1f},{pos[2]:7.1f}) fv={sj.fvel:5.1f} yaw={sj.yaw:6d} act=0x{sj.action:08x}")
    if pos[1] > 2000 and st_sky is None:
        st_sky = jp_gen.copy(g); k_sky = k
        print(f"  >>> REACHED SKY PLATFORM AT k={k}!! pos={tuple(round(v,1) for v in pos)} act=0x{sj.action:x}")

# ALSO check if we can dive straight from (-2575, +2970, 5886) into RR:S4 (-5850, -700, 4950)!!
# Wait: what is the EXACT flight distance of ACT_DIVE / ACT_TRIPLE_JUMP->DIVE / ACT_DOUBLE_JUMP->DIVE from (-2575, 2970, 5886) to (-5850, -700, 4950)?!
def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Wait until Mario exits warp cutscene (act != 0x1325 / 0x20460? No, let's check what 0x20460 is!)
print("\n=== Check frames around k_sky..k_sky+60 ===")
jp_gen.copy_to(st_sky, g); sj.refresh_base()
for f in range(80):
    g.step_game(us_pads[115388 + k_sky + f])
    if f % 5 == 0:
        pos = sj.pos
        print(f"  k={k_sky+f:3d} pos=({pos[0]:7.1f},{pos[1]:7.1f},{pos[2]:7.1f}) fv={sj.fvel:5.1f} yaw={sj.yaw:6d} act=0x{sj.action:08x}")

# Test jumping straight from (-2575, 2970, 5886) toward RR:S4 (-5850, -700, 4950)!!
dx, dz = -5850.0 - (-2575.0), 4950.0 - 5886.0
ys = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
yr = ys * math.pi / 32768.0
print(f"\n=== Test JUMP->DIVE from (-2575, 2970, 5886) straight into RR:S4 (-5850, -700, 4950)! yaw={ys} dist={math.hypot(dx,dz):.0f}u ===")
jp_gen.copy_to(st_sky, g); sj.refresh_base()
base = sj.base; m = jp_core.JP["gMarioStates"]
ctypes.c_float.from_address(base + m + 0x3c).value = -2575.0
ctypes.c_float.from_address(base + m + 0x40).value = 2970.0
ctypes.c_float.from_address(base + m + 0x44).value = 5886.0
ctypes.c_float.from_address(base + m + 0x48).value = 48.0 * math.sin(yr)
ctypes.c_float.from_address(base + m + 0x4c).value = 42.0
ctypes.c_float.from_address(base + m + 0x50).value = 48.0 * math.cos(yr)
ctypes.c_float.from_address(base + m + 0x54).value = 48.0
ctypes.c_int16.from_address(base + m + 0x2e).value = ys
ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0188088a # ACT_DIVE (from single jump vy=42, fv=48!)
for f in range(1, 80):
    sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
    g.step_game(GamePad(0x8000, sx, sy))
    p = sj.pos
    d_star = math.sqrt((p[0]+5850)**2 + (p[1]+700)**2 + (p[2]-4950)**2)
    if f % 10 == 0 or d_star < 300 or sj.stars > 91:
        print(f"  f={f:2d}: pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fv={sj.fvel:5.1f} vy={sj.vel[1]:5.1f} d_star={d_star:6.1f} stars={sj.stars} act=0x{sj.action:x}")
    if sj.stars > 91 or p[1] < -1250: break
