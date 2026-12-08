import os, sys, math, ctypes, json, time
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
h1 = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_half1_87c_e2.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_rng(): return ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
def set_rng(v): ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = v
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_obj_i32(idx, off): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + off).value

# CHECK 1: Why did ex1=+2f have mri2 != 3? Inspect obj[28] at r_us = 930..995!
for i in range(JP_L22A1 + 512):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
for b, sx, sy in h1["pads1"]: g.step_game(GamePad(b, sx, sy))
for r in range(579, 995):
    g.step_game(base_l22[r])
    if r in (930, 935, 940, 945, 955, 965, 974, 978, 985, 994):
        beh = ctypes.c_uint32.from_address(sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260 + 0x20c).value
        print(f"  ex1=+2f r_us={r}: obj[28] beh=0x{beh:x} act={get_obj_act(28)} tmr={get_obj_i32(28, 0x154)} mario=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")

# CHECK 2: Inspect base_l22 r=975..1095 (after Mr.I #2 dies at r=974!)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 975):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st975 = jp_gen.copy(g)
print("\n=== CHECK 2: base_l22 r=975..1095 ===")
for r in range(975, 1096):
    g.step_game(base_l22[r])
    p = base_l22[r]
    if r % 5 == 0 or (p.button & 0x8000) or r in (975, 1078, 1079, 1080, 1082, 1085, 1088, 1092):
        print(f"  r={r:4d}: btn=0x{p.button:04x} s=({p.stick_x:4d},{p.stick_y:4d}) c={sj.coins} act=0x{sj.action:8x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} mri2_t={get_obj_i32(28,0x154)}")

# CHECK 3: Test jump-shifts on r=975..1079 (locking JP[1080] at +0f OR +1f OR +2f!) to see how many unique rng@1080 auto-grab Mr.I #2 (+5 -> c=75) at r=1092!
jp_gen.copy_to(st975, g); sj.refresh_base()
for r in range(975, 1081): g.step_game(base_l22[r])
st1080 = jp_gen.copy(g)
t_pos = sj.pos; t_yaw = sj.yaw; t_fv = sj.fvel; t_act = sj.action; t_c = sj.coins
print(f"\nTarget JP[1080]: c={t_c} act=0x{t_act:x} pos={t_pos} yaw={t_yaw} fv={t_fv:.3f}")

# Find exact frame when Mr.I #2 spawns its blue coin!
jp_gen.copy_to(st975, g); sj.refresh_base()
for r in range(975, 1095):
    g.step_game(base_l22[r])
    if get_obj_act(28) != 3 or get_obj_i32(28, 0x154) >= 95:
        af28 = ctypes.c_int16.from_address(sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260 + 0x74).value
        if r in (1070, 1074, 1075, 1076, 1077, 1078, 1079, 1080, 1081, 1082):
            print(f"  r={r}: obj[28] af={af28} act={get_obj_act(28)} tmr={get_obj_i32(28,0x154)}")

# Oracle at r=1075 (BEFORE blue coin spawns!): test 200 random rng@1075 to confirm auto-grab rate!
jp_gen.copy_to(st975, g); sj.refresh_base()
for r in range(975, 1076): g.step_game(base_l22[r])
st1075 = jp_gen.copy(g)
hits = 0
for k in range(200):
    jp_gen.copy_to(st1075, g); sj.refresh_base()
    set_rng((0x1111 + k * 0x1237) & 0xffff)
    for r in range(1076, 1098): g.step_game(base_l22[r])
    if sj.coins >= 75: hits += 1
print(f"Oracle at r=1075: {hits}/200 ({100*hits/200:.1f}%) auto-grab Mr.I #2 +5 Blue Coin on verbatim base_l22!")
