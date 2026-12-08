import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])

for r in range(1160):
    g.step_game(base_l22[r])
    if r == 397:
        o1 = sj.base + jp_core.JP["gObjectPool"] + 1 * 0x260
        print(f"r=397 obj[1]: al={ctypes.c_uint16.from_address(o1+0x74).value} pos=({ctypes.c_float.from_address(o1+0xa0).value:.1f},{ctypes.c_float.from_address(o1+0xa4).value:.1f},{ctypes.c_float.from_address(o1+0xa8).value:.1f}) hbox=({ctypes.c_float.from_address(o1+0x1f8).value:.0f},{ctypes.c_float.from_address(o1+0x1fc).value:.0f}) | Mario={tuple(round(v,1) for v in sj.pos)}")
    if r == 553:
        o42 = sj.base + jp_core.JP["gObjectPool"] + 42 * 0x260
        print(f"r=553 obj[42]: al={ctypes.c_uint16.from_address(o42+0x74).value} pos=({ctypes.c_float.from_address(o42+0xa0).value:.1f},{ctypes.c_float.from_address(o42+0xa4).value:.1f},{ctypes.c_float.from_address(o42+0xa8).value:.1f}) hbox=({ctypes.c_float.from_address(o42+0x1f8).value:.0f},{ctypes.c_float.from_address(o42+0x1fc).value:.0f}) | Mario={tuple(round(v,1) for v in sj.pos)}")
    if r in (636, 638, 640):
        pool = sj.base + jp_core.JP["gObjectPool"]
        cs = []
        for i in range(240):
            o = pool + i * 0x260
            if not ctypes.c_uint16.from_address(o + 0x74).value: continue
            if not (ctypes.c_uint32.from_address(o + 0x130).value & 0x10): continue
            ox = ctypes.c_float.from_address(o + 0xa0).value; oy = ctypes.c_float.from_address(o + 0xa4).value; oz = ctypes.c_float.from_address(o + 0xa8).value
            d = math.sqrt((ox-sj.pos[0])**2 + (oy-sj.pos[1])**2 + (oz-sj.pos[2])**2)
            if d < 500: cs.append((round(d,1), i, (round(ox),round(oy),round(oz))))
        cs.sort()
        print(f"r={r} (c={sj.coins}) Mario={tuple(round(v,1) for v in sj.pos)} near_coins={cs[:5]}")
    if 1084 <= r <= 1140 and (r % 4 == 0 or r in (1088, 1089, 1090, 1092, 1110, 1115)):
        # Also print obj[88] (Mr.I #2 Blue Coin) pos!
        o88 = sj.base + jp_core.JP["gObjectPool"] + 88 * 0x260
        al88 = ctypes.c_uint16.from_address(o88+0x74).value
        bc = (round(ctypes.c_float.from_address(o88+0xa0).value,1), round(ctypes.c_float.from_address(o88+0xa4).value,1), round(ctypes.c_float.from_address(o88+0xa8).value,1)) if al88 else None
        print(f"r={r:4d}: Mario=({sj.pos[0]:6.1f},{sj.pos[1]:5.1f},{sj.pos[2]:7.1f}) act={sj.action:#x} bc88={bc}")
