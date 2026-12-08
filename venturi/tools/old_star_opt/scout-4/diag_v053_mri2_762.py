import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_ab.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])

for r in range(1360):
    if 264 <= r <= 382: p = GamePad(*lk["pads"][r - 264])
    elif 383 <= r <= 408: p = GamePad(*pab["pads_a"][r - 383])
    elif 685 <= r <= 708: p = GamePad(*pab["pads_b"][r - 685])
    elif r == 762:
        o = pus[US_L22A1 + r]; p = GamePad(o.button, o.stick_x, o.stick_y + 2)
    else: p = pus[US_L22A1 + r]
    g.step_game(p)
    if r in (932, 955, 970, 973, 975, 978, 982, 1085, 1090, 1092, 1095):
        ob = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
        al = ctypes.c_uint16.from_address(ob + 0x74).value
        act = ctypes.c_int32.from_address(ob + 0x14c).value
        f108 = ctypes.c_int32.from_address(ob + 0x108).value
        # Find any coin near (6673, -3060)
        bcs = []
        pool = sj.base + jp_core.JP["gObjectPool"]
        for i in range(240):
            bo = pool + i * 0x260
            if not ctypes.c_uint16.from_address(bo + 0x74).value: continue
            if not (ctypes.c_uint32.from_address(bo + 0x130).value & 0x10): continue
            ox = ctypes.c_float.from_address(bo + 0xa0).value
            oy = ctypes.c_float.from_address(bo + 0xa4).value
            oz = ctypes.c_float.from_address(bo + 0xa8).value
            if abs(ox - 6673) < 700 and abs(oz + 3060) < 700:
                bcs.append((i, round(ox,1), round(oy,1), round(oz,1)))
        print(f"r={r:4d}: c={sj.coins:2d} mri2=(al={al},act={act},f108={f108}) mpos={tuple(round(v,1) for v in sj.pos)} coins_near={bcs[:3]}")
print(f"Final: L{sj.level}A{sj.area} c={sj.coins}")
