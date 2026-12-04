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
for k in range(130): g.step_game(us_pads[116447 + k])
st130 = jp_gen.copy(g)

print("=== Big House Roof & z=5600..6600 exact map (probe y=-1150) ===")
for z in range(5600, 6650, 100):
    row = []
    for x in range(100, 1200, 100):
        jp_gen.copy_to(st130, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
        ctypes.c_float.from_address(base + m + 0x40).value = -1150.0
        ctypes.c_float.from_address(base + m + 0x44).value = float(z)
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = 0.0
        ctypes.c_float.from_address(base + m + 0x54).value = 0.0
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
        g.step_game(GamePad(0, 0, 0))
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        if fh > -2500: row.append(f"{x}:{int(fh)}")
    if row: print(f"  z={z:4d}: " + " ".join(row))

# ALSO check: from k=123..126 ((922,-1116,3287) -> (866,-1116,3458), yaw=-1022, fv=45.3 -> ACT_FREEFALL_LAND!!),
# Can we simply run straight SOUTH (yaw=0!), do DOUBLE_JUMP -> TRIPLE_JUMP -> Frame-1 DIVE from (600..800, -1116, 3850..3900)
# straight onto the Big House roof (z=6200..6500, y=-1526..-1900)?!
def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

print("\n=== REAL GAMEPAD TEST: k=123..126 straight SOUTH -> DJ -> TJ -> Frame-1 DIVE onto Big House Roof! ===")
jp_gen.copy_to(st130, g); sj.refresh_base()
# Reload from entry to k=123..127
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(143102): g2.step_game(jp_pads[i])
sts = {}
for k in range(132):
    if k >= 122: sts[k] = jp_gen.copy(g2)
    g2.step_game(us_pads[116447 + k])

# From k=124 (ACT_FREEFALL_LAND at (871,-1116,3414), yaw=-1022, fv=44.4) or k=125 ((866.7,-1116,3458.2), fv=43.5):
# Short-hop ACT_DOUBLE_JUMP straight south -> lands at (830, -1116, 3840) in ACT_DOUBLE_JUMP_LAND with fv=36+!
# -> ACT_TRIPLE_JUMP -> Frame-1 ACT_DIVE -> fly straight SOUTH to Big House roof (z=6200+, y=-1526..-1900)!!
for k0 in (123, 124, 125, 126):
    for hold_dj in (0, 1, 2, 3):
        for mag_dj in (127, 60, 0, -60):
            jp_gen.copy_to(sts[k0], g2); sj2.refresh_base()
            seq = []
            # Launch DOUBLE_JUMP straight south!
            p = GamePad(0x8000, 0, -127); g2.step_game(p); seq.append(p)
            if sj2.action != 0x03000881: continue
            for f in range(25):
                if sj2.action != 0x03000881: break
                btn = 0x8000 if f < hold_dj else 0
                sy = -mag_dj if mag_dj >= 0 else -mag_dj
                p = GamePad(btn, 0, max(-128, min(127, -mag_dj))); g2.step_game(p); seq.append(p)
            if sj2.action != 0x04000472: continue
            px, py, pz = sj2.pos
            if abs(py - (-1116.0)) > 1.0 or sj2.fvel < 20.5: continue
            # Launch TRIPLE_JUMP -> Frame-1 DIVE!
            p = GamePad(0x8000, 0, -127); g2.step_game(p); seq.append(p)
            if sj2.action != 0x01000882: continue
            p = GamePad(0xc000, 0, -127); g2.step_game(p); seq.append(p)
            if sj2.action != 0x0188088a: continue
            for f in range(60):
                p = GamePad(0x8000, 0, -127); g2.step_game(p); seq.append(p)
                pos = sj2.pos
                fh = ctypes.c_float.from_address(sj2.base + jp_core.JP["gMarioStates"] + 0x70).value
                if pos[2] >= 5900 and fh > -2500 and pos[1] <= fh + 15:
                    print(f"  ROOF LANDING!! k0={k0} h={hold_dj} m={mag_dj} k_arr={k0+len(seq)} djl=({px:.0f},{pz:.0f}) land=({pos[0]:.1f},{pos[1]:.1f},{pos[2]:.1f}) fh={fh:.0f} act=0x{sj2.action:x} fv={sj2.fvel:.1f}")
                    break
                if pos[1] < -2600 or sj2.action == 0x10208b0:
                    if pos[2] > 5600:
                        print(f"  near roof: k0={k0} h={hold_dj} m={mag_dj} djl=({px:.0f},{pz:.0f}) end=({pos[0]:.0f},{pos[1]:.0f},{pos[2]:.0f}) fh={fh:.0f} act=0x{sj2.action:x}")
                    break
