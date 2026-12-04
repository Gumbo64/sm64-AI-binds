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

# Test DOUBLE_JUMP from (357, -1116, 3929) on JP with optimal sidewaysSpeed!
# Remember: when fv <= 32 (during ACT_JUMP_KICK!), holding stick at dyaw = +-76 deg (~ +-13800) gives:
# cos(76 deg)*1.5 = 0.36 > 0.35 (ZERO fv loss!) AND sidewaysSpeed = sin(76 deg)*10.0 = 9.70 u/f!
# Total speed = sqrt(32^2 + 9.70^2) = 33.44 u/f!
# And during DOUBLE_JUMP (fv > 32), dyaw = +-24 deg (~ +-4360) gives cos(24)*1.5 = 1.37 > 1.35 (ZERO fv loss!)
# AND sidewaysSpeed = sin(24)*10.0 = 4.07 u/f -> total speed = sqrt(40^2 + 4.07^2) = 40.21 u/f!
print("=== Test DOUBLE_JUMP + OPTIMAL SIDEWAYS + BRAKE + JUMP_KICK from (357, -1116, 3929) ===")
for fv_g in (47.0, 48.0, 48.5, 49.0, 49.5, 50.0, 50.5, 51.0):
    found = None; best = None
    for ys in (-10400, -10800, -11200, -11600, -12000):
        for dj_side in (-4300, -2500, 0, 2500, 4300):
            for bf in (24, 25, 26, 27, 28):
                for jk_side in (-13500, -11000, -8000, 8000, 11000, 13500):
                    jp_gen.copy_to(st134, g); sj.refresh_base()
                    base = sj.base; m = jp_core.JP["gMarioStates"]
                    yr = ys * math.pi / 32768.0
                    ctypes.c_float.from_address(base + m + 0x3c).value = 357.0
                    ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
                    ctypes.c_float.from_address(base + m + 0x44).value = 3929.0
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
                    kicked = False
                    for f in range(1, 56):
                        if not kicked and f >= bf:
                            if sj.fvel <= 28.5:
                                sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
                                btn = 0xc000; kicked = True
                            else:
                                sx, sy = stick_for_yaw(ys + 32768, sj.lakitu_yaw)
                                btn = 0x8000
                        elif kicked:
                            # Accelerate to 32 first, then hold max sideways at +-13500!
                            d_use = 0 if sj.fvel < 31.8 else jk_side
                            sx, sy = stick_for_yaw(ys + d_use, sj.lakitu_yaw)
                            btn = 0x8000
                        else:
                            sx, sy = stick_for_yaw(ys + dj_side, sj.lakitu_yaw)
                            btn = 0x8000
                        g.step_game(GamePad(btn, sx, sy))
                        p = sj.pos
                        fh = ctypes.c_float.from_address(base + m + 0x70).value
                        if p[0] <= -1195 and fh > -1200 and p[1] <= fh + 5:
                            found = (ys, dj_side, bf, jk_side, f, (round(p[0],1), round(p[1],1), round(p[2],1)), round(sj.fvel,1))
                            break
                        if p[1] >= -1160 and p[2] >= 4615 and (best is None or p[0] < best[0]):
                            best = (p[0], f, (round(p[0],1), round(p[1],1), round(p[2],1)), round(sj.fvel,1))
                        if p[1] < -1250 or sj.action == 0x10208b0: break
                    if found: break
                if found: break
            if found: break
        if found: break
    print(f"  fv_g={fv_g:4.1f}: {'LAND!! '+str(found) if found else 'best '+str(best)}")
