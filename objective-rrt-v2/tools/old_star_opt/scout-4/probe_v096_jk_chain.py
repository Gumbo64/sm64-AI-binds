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

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# First verify how to chain N jump kicks at (357, 3929) with yaw=-8192 on JP!
def build_at_corner(n_kicks):
    jp_gen.copy_to(st145, g); sj.refresh_base()
    base = sj.base; m = jp_core.JP["gMarioStates"]
    yaw = -8192
    yr = yaw * math.pi / 32768.0
    ctypes.c_float.from_address(base + m + 0x3c).value = 357.0
    ctypes.c_float.from_address(base + m + 0x40).value = -996.0
    ctypes.c_float.from_address(base + m + 0x44).value = 3929.0
    ctypes.c_float.from_address(base + m + 0x48).value = 49.3 * math.sin(yr)
    ctypes.c_float.from_address(base + m + 0x4c).value = -10.0
    ctypes.c_float.from_address(base + m + 0x50).value = 49.3 * math.cos(yr)
    ctypes.c_float.from_address(base + m + 0x54).value = 49.3
    ctypes.c_int16.from_address(base + m + 0x2e).value = yaw
    ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x010008a6

    f_tot = 0
    while sj.action == 0x010008a6 and f_tot < 20:
        sx, sy = stick_for_yaw(yaw, sj.lakitu_yaw)
        g.step_game(GamePad(0x8000, sx, sy)) # hold A so landing frame has A already down!
        f_tot += 1

    # Now in 0x0c000232 (ACT_FREEFALL_LAND_STOP) with A held!
    for ki in range(n_kicks):
        # Press B (with A still held = 0xc000, small stick mag=55) -> ACT_JUMP_KICK (0x018008ac)!
        # Wait: on 2nd kick we're in ACT_FREEFALL_LAND (0x04000471) -> check if 0x4000 (B only) or 0xc000 gives ACT_JUMP_KICK!
        if sj.action == 0x0c000232:
            sx, sy = stick_for_yaw(yaw, sj.lakitu_yaw, mag=55)
            g.step_game(GamePad(0xc000, sx, sy))
            f_tot += 1
        elif sj.action == 0x04000471:
            # In ACT_FREEFALL_LAND, pressing B triggers ACT_DIVE if fv>=29!
            # Instead, wait until ACT_FREEFALL_LAND_STOP (3 frames) OR press A for jump?
            # Let's see what happens if we release stick/press B or hold A!
            while sj.action == 0x04000471 and f_tot < 200:
                sx, sy = stick_for_yaw(yaw, sj.lakitu_yaw, mag=0)
                g.step_game(GamePad(0x8000, sx, sy))
                f_tot += 1
            sx, sy = stick_for_yaw(yaw, sj.lakitu_yaw, mag=55)
            g.step_game(GamePad(0xc000, sx, sy))
            f_tot += 1
        else:
            break
        if sj.action != 0x018008ac:
            return None, f_tot, f"kick {ki} failed act=0x{sj.action:x} fv={sj.fvel:.2f}"
        # Ride ACT_JUMP_KICK until landing in ACT_FREEFALL_LAND (0x04000471)!
        while sj.action == 0x018008ac and f_tot < 200:
            sx, sy = stick_for_yaw(yaw, sj.lakitu_yaw, mag=127)
            btn = 0x8000 if ki < n_kicks - 1 else 0x0000 # release A before final landing so we can press A for DOUBLE_JUMP!
            g.step_game(GamePad(btn, sx, sy))
            f_tot += 1
    return jp_gen.copy(g), f_tot, f"OK act=0x{sj.action:x} fv={sj.fvel:.2f} pos={tuple(round(v,1) for v in sj.pos)} yaw={sj.yaw}"

for nk in (1, 2, 3, 4, 5):
    st_k, ft, msg = build_at_corner(nk)
    print(f"n_kicks={nk}: f={ft:2d} {msg}")

# Now test jumping from st_k (n_kicks=1..5) with yaw=-8192 across the void!
print("\n=== Testing DOUBLE_JUMP + SIDEWAYS + BRAKE + JUMP_KICK from corner (yaw=-8192) ===")
for nk in (1, 2, 3, 4, 5):
    st_k, ft0, msg = build_at_corner(nk)
    if st_k is None: continue
    found = None
    best_m = None
    for djd in (-3000, -4500, -6000, -7500, -9000):
        for bat in (22, 24, 26, 28, 30):
            for kat in (bat+4, bat+5, bat+6, bat+7):
                for jkd in (-9000, -11000, -13000, -15000):
                    jp_gen.copy_to(st_k, g); sj.refresh_base()
                    base = sj.base; m = jp_core.JP["gMarioStates"]
                    # Launch DOUBLE JUMP at yaw=-8192!
                    sx, sy = stick_for_yaw(-8192, sj.lakitu_yaw, mag=127)
                    g.step_game(GamePad(0x8000, sx, sy))
                    if sj.action != 0x03000881:
                        continue
                    ok = None
                    bm = None
                    for f in range(1, 60):
                        if f >= bat and f < kat:
                            sx, sy = stick_for_yaw(sj.yaw + 32768, sj.lakitu_yaw, mag=127)
                            btn = 0x8000
                        elif f == kat:
                            sx, sy = stick_for_yaw(sj.yaw + jkd, sj.lakitu_yaw, mag=127)
                            btn = 0xc000
                        elif f > kat:
                            sx, sy = stick_for_yaw(sj.yaw + jkd, sj.lakitu_yaw, mag=127)
                            btn = 0x8000
                        else:
                            sx, sy = stick_for_yaw(sj.yaw + djd, sj.lakitu_yaw, mag=127)
                            btn = 0x8000
                        g.step_game(GamePad(btn, sx, sy))
                        p = sj.pos
                        fh = ctypes.c_float.from_address(base + m + 0x70).value
                        act = sj.action
                        if p[0] <= -1195 and fh > -1200 and p[1] <= fh + 5:
                            ok = (ft0 + 1 + f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(act), round(sj.fvel,1))
                            break
                        if p[1] >= -1260 and (bm is None or p[0] < bm[0]):
                            bm = (p[0], f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(act), round(sj.fvel,1))
                        if p[1] < -1400:
                            break
                    if ok:
                        found = (djd, bat, kat, jkd, ok); break
                    if bm and (best_m is None or bm[0] < best_m[4][0]):
                        best_m = (djd, bat, kat, jkd, bm)
                if found: break
            if found: break
        if found: break
    if found:
        print(f"  nk={nk}: LANDED!! tot_f_from_146={found[4][0]} params={found[:4]} -> {found[4]}")
    else:
        print(f"  nk={nk}: miss -> params={best_m[:4] if best_m else None} -> {best_m[4] if best_m else None}")
