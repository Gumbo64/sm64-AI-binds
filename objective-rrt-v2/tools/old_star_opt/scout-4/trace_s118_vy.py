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

# Find the s118 carpet object in gObjectPool!
# We know at k=530 Mario is standing on it at (-1050, 1868, -11), and at k=315 Mario is on it at (480, 892, -220).
# Let's step to k=315 and find all active objects near (480, 892, -220)!
st_entry = jp_gen.copy(g)
for k in range(315): g.step_game(v95_pads[142044 + k])
pool_addr = sj.base + jp_core.JP["gObjectPool"]
OBJ_SIZE = 0x260
carpet_idx = []
for idx in range(240):
    o = pool_addr + idx * OBJ_SIZE
    active = ctypes.c_uint16.from_address(o + 0x74).value
    if not active: continue
    ox = ctypes.c_float.from_address(o + 0xa0).value
    oy = ctypes.c_float.from_address(o + 0xa4).value
    oz = ctypes.c_float.from_address(o + 0xa8).value
    if math.hypot(ox - 500, oz + 220) < 400 and abs(oy - 890) < 200:
        carpet_idx.append((idx, round(ox,1), round(oy,1), round(oz,1)))
print("Objects near s118 at k=315:", carpet_idx)

# Now trace that object from k=300..555!
jp_gen.copy_to(st_entry, g); sj.refresh_base()
pool_addr = sj.base + jp_core.JP["gObjectPool"]
cidx = carpet_idx[0][0]
prev_y = None
for k in range(556):
    o = pool_addr + cidx * OBJ_SIZE
    ox = ctypes.c_float.from_address(o + 0xa0).value
    oy = ctypes.c_float.from_address(o + 0xa4).value
    oz = ctypes.c_float.from_address(o + 0xa8).value
    dy = 0.0 if prev_y is None else oy - prev_y
    prev_y = oy
    if k >= 300 and (k % 10 == 0 or (465 <= k <= 535 and k % 2 == 0) or dy > 7.4):
        if k < 465 and k % 10 != 0 and dy <= 7.4: pass
        elif 465 <= k <= 535 or k % 10 == 0:
            print(f"  k={k:3d} s118=({ox:7.1f},{oy:7.1f},{oz:7.1f}) dy={dy:+6.2f}")
    g.step_game(v95_pads[142044 + k])
