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
for k in range(140):
    g.step_game(us_pads[116447 + k])
st140 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# 1. Map the z=3929 wall from x=350..1300
print("=== z=3929 wall eastern extent (y=-1050, z=3950) ===")
for x in range(360, 1250, 40):
    jp_gen.copy_to(st140, g); sj.refresh_base()
    base = sj.base; m = jp_core.JP["gMarioStates"]
    ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
    ctypes.c_float.from_address(base + m + 0x40).value = -1050.0
    ctypes.c_float.from_address(base + m + 0x44).value = 3950.0
    ctypes.c_float.from_address(base + m + 0x48).value = 0.0
    ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
    ctypes.c_float.from_address(base + m + 0x50).value = 0.0
    ctypes.c_float.from_address(base + m + 0x54).value = 0.0
    ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
    g.step_game(GamePad(0, 0, 0))
    fh = ctypes.c_float.from_address(base + m + 0x70).value
    print(f"  x={x:4d}: out=({sj.pos[0]:6.1f},{sj.pos[2]:6.1f}) fh={fh:.0f}")

# 2. Test launching ACT_DOUBLE_JUMP from (x0, -1116, 3929) on JP with fv_ground=51.2..53.0!
print("\n=== Test DOUBLE_JUMP from (x0, -1116, 3929) on JP ===")
for x0 in (390.0, 395.0, 400.0, 410.0, 420.0):
    for fv_g in (51.2, 51.8, 52.5):
        found = None
        for ys in (-10788, -11200, -11600, -12000):
            for bat in (25, 26, 27, 28, 29):
                for kat in (bat+4, bat+5, bat+6):
                    jp_gen.copy_to(st140, g); sj.refresh_base()
                    base = sj.base; m = jp_core.JP["gMarioStates"]
                    yr = ys * math.pi / 32768.0
                    # Start in ACT_FREEFALL_LAND (0x04000471) at (x0, -1116, 3929) with fv_g
                    ctypes.c_float.from_address(base + m + 0x3c).value = x0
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
                    # Frame 1: Press A -> ACT_DOUBLE_JUMP!
                    sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
                    g.step_game(GamePad(0x8000, sx, sy))
                    if sj.action != 0x03000881:
                        continue
                    for f in range(1, 55):
                        if f >= bat and f < kat:
                            sx, sy = stick_for_yaw(ys + 32768, sj.lakitu_yaw)
                            btn = 0x8000
                        elif f == kat:
                            sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
                            btn = 0xc000
                        else:
                            sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
                            btn = 0x8000
                        g.step_game(GamePad(btn, sx, sy))
                        p = sj.pos
                        fh = ctypes.c_float.from_address(base + m + 0x70).value
                        if p[0] <= -1195 and fh > -1200 and p[1] <= fh + 5:
                            found = (ys, bat, kat, f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(sj.action), round(sj.fvel,1))
                            break
                        if p[1] < -1300 or sj.action == 0x10208b0:
                            break
                    if found: break
                if found: break
            if found: break
        if found:
            print(f"  x0={x0:.0f} fv_g={fv_g:.1f}: LANDED!! {found}")
            break
    else:
        print(f"  x0={x0:.0f}: miss up to 52.5")
