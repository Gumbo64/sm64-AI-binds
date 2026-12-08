import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 125): gj.step_game(pus[116446 + r])
st124 = jp_gen.copy(gj)

# 1) Pure test: FROM which x0 (at z0=3929, y=-1116, yaw=-8192, fv=49.5, ACT_DIVE_SLIDE) does Rollout stay INSIDE the corner (not clip over y=-990) and land at (357,-1116,3929)?!
print("=== Pure test: min x0 for Rollout @ yaw=-8192 to stay pinned inside (357,3929) corner! ===")
for x0 in range(420, 720, 20):
    jp_gen.copy_to(st124, gj); sj.refresh_base()
    gj.step_game(GamePad(0, 0, 0))
    mb = sj.base + jp_core.JP["gMarioStates"]
    ctypes.c_float.from_address(mb + 0x3c).value = float(x0)
    ctypes.c_float.from_address(mb + 0x40).value = -1116.0
    ctypes.c_float.from_address(mb + 0x44).value = 3900.0
    ctypes.c_float.from_address(mb + 0x54).value = 49.5
    ctypes.c_int16.from_address(mb + 0x2e).value = -8192
    ctypes.c_uint32.from_address(mb + 0x0c).value = 0x00880456
    gj.step_game(GamePad(0x8000, -128, -128))  # Rollout!
    land = None
    for k in range(2, 22):
        gj.step_game(GamePad(0, -128, -128))
        if sj.action == 0x0c000232:
            land = (k, round(sj.pos[0],1), round(sj.pos[2],1), round(sj.fvel,2))
            break
    if land:
        print(f"  x0={x0}: STAYED PINNED!! land@+{land[0]}f pos=({land[1]},-1116,{land[2]}) fv={land[3]}")

# 2) Pure test: CAN YOU JUST DO MULTIPLE ACT_JUMP_KICKs (starting from normal walk/jump fv=32) inside the (357,3929) corner at yaw=-8192?!
# Wait: Jump-Kick (0x018008ac) sets fv = max(fv, 20) and gains +0.15/f -> no, Jump-Kick only gains +1.5/hop!
# What about ACT_DIVE (0x188088a) -> lands in ACT_DIVE_SLIDE at x0=580..620 -> Rollout -> lands in (357,3929) -> Jump-Kick -> Double Jump?!
# Check where (x0, z0) = (600, 3900) comes from via Dive from (940, 3560)!
print("\nChecking floor_y around (x=800..980, z=3500..3950):")
for x in (820, 860, 900, 940, 980):
    row = []
    for z in (3500, 3600, 3700, 3800, 3900):
        jp_gen.copy_to(st124, gj); sj.refresh_base()
        mb = sj.base + jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(mb + 0x3c).value = float(x)
        ctypes.c_float.from_address(mb + 0x40).value = -1116.0
        ctypes.c_float.from_address(mb + 0x44).value = float(z)
        gj.step_game(GamePad(0, 0, 0))
        fy = ctypes.c_float.from_address(mb + 0x70).value
        row.append(f"{int(fy):5d}")
    print(f"  x={x}: z=[3500..3900] -> {' '.join(row)}")
