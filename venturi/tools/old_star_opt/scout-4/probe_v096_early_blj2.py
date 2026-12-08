import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, v95_pads = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v095.m64")
_, v96_pads = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)

for i in range(143102): g.step_game(v96_pads[i])
st_entry = jp_gen.copy(g)

# 1. Print V95 k=0..308 every 10f to see if v95 has ANY slack or detour before touching s118 at k=300!
print("=== V95 climb k=0..308 (every 10f) ===")
for k in range(309):
    if k % 10 == 0 or k in (295, 298, 300, 305, 308):
        p = sj.pos
        print(f"  k={k:3d} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fv={sj.fvel:5.1f} vy={sj.vel[1]:5.1f} act={sj.action:#010x}")
    g.step_game(v95_pads[142044 + k])

# 2. Test PROPER ACT_LONG_JUMP (run east +x until fv > 15, then Z+A, then hold -x + mash A+Z) on s118 at k=415..450!
st309 = jp_gen.copy(g)
for k in range(309, 415): g.step_game(GamePad(0, 0, 0))
st415 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

print("\n=== Test PROPER ACT_LONG_JUMP on s118 at k=415..465 ===")
jp_gen.copy_to(st415, g); sj.refresh_base()
# Run +x for 12 frames to build fv > 15!
for f in range(12):
    sx, sy = stick_for_yaw(16384, sj.lakitu_yaw)
    g.step_game(GamePad(0, sx, sy))
print(f"After run +x: k={415+12} pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.1f} yaw={sj.yaw} act={sj.action:#010x}")
# Now press Z+A (long jump!) and trace 25 frames holding -x + mashing Z+A!
for f in range(25):
    if f == 0:
        sx, sy = stick_for_yaw(16384, sj.lakitu_yaw)
        g.step_game(GamePad(0xA000, sx, sy))
    else:
        sx, sy = stick_for_yaw(-16384, sj.lakitu_yaw)
        btn = 0xA000 if (sj.action == 0x00000479) else 0x2000
        g.step_game(GamePad(btn, sx, sy))
    p = sj.pos
    fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
    print(f"  lj f={f:2d} k={427+f} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fh={fh:7.1f} fv={sj.fvel:6.1f} vy={sj.vel[1]:5.1f} act={sj.action:#010x}")

# 3. Also check WHY v95 BLJ'd at k=528..535: check mario.ceil pointer & ceilHeight (inspect gMarioStates floats around 0x60..0x80)!
jp_gen.copy_to(st_entry, g); sj.refresh_base()
for k in range(535): g.step_game(v95_pads[142044 + k])
m = sj.base + jp_core.JP["gMarioStates"]
print("\n=== Inspect gMarioStates at k=535 (during v95 BLJ) ===")
for off in range(0x60, 0x84, 4):
    fv_val = ctypes.c_float.from_address(m + off).value
    u_val = ctypes.c_uint32.from_address(m + off).value
    print(f"  +0x{off:02x}: u32={u_val:#010x} f32={fv_val:.2f}")
