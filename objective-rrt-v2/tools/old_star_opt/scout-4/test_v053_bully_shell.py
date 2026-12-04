import os, sys, math, ctypes, json, time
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
for i in range(JP_L22A1 + 1152):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st1152 = jp_gen.copy(g)

# 1. Test steering straight into obj[64] Small Bully (7057, 307, 1557) on the Koopa Shell at r=1155..1175!
print("=== TEST SHELL-HITTING obj[64] SMALL BULLY AT r=1155..1185 ===")
for ang in range(0, 360, 20):
    sx = int(round(127 * math.cos(ang * math.pi / 180)))
    sy = int(round(127 * math.sin(ang * math.pi / 180)))
    jp_gen.copy_to(st1152, g); sj.refresh_base()
    hit_f = None; max_c = sj.coins
    for r in range(1152, 1190):
        o = base_l22[r]
        p = GamePad(o.button & ~0x8000, sx, sy) if 1155 <= r <= 1170 else o
        g.step_game(p)
        o64 = sj.base + jp_core.JP["gObjectPool"] + 64 * 0x260
        bact = ctypes.c_int32.from_address(o64 + 0x14c).value
        by = ctypes.c_float.from_address(o64 + 0xa4).value
        if hit_f is None and bact >= 2:
            hit_f = (r, bact, round(by,1), hex(sj.action), sj.coins)
        if sj.coins > max_c: max_c = sj.coins
    if hit_f:
        o64 = sj.base + jp_core.JP["gObjectPool"] + 64 * 0x260
        print(f"  ang={ang:3d}: HIT bully64 @{hit_f} -> @1189 b_al={ctypes.c_uint16.from_address(o64+0x74).value} bact={ctypes.c_int32.from_address(o64+0x14c).value} by={ctypes.c_float.from_address(o64+0xa4).value:.1f} c={sj.coins} (max_c={max_c}) mario_act={sj.action:#x}")
