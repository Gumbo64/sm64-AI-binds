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

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_rng(): return ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

# 1) Inspect r=39..90 on base_l22 (when does Mario grab the Koopa Shell?)
for i in range(JP_L22A1): g.step_game(p53[i])
st0 = jp_gen.copy(g)
print("=== CHECK 1: base_l22 r=38..95 (on-foot before shell) ===")
for r in range(96):
    g.step_game(base_l22[r])
    if r in (38, 39, 40, 45, 50, 55, 60, 65, 70, 75, 80, 82, 84, 85, 86, 88, 90, 95):
        p = base_l22[r]
        print(f"  r={r:2d}: btn=0x{p.button:04x} s=({p.stick_x:4d},{p.stick_y:4d}) act=0x{sj.action:8x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} rng=0x{get_rng():04x}")

# 2) Check WHY off=+11 had mri2@978=1 vs off=+3 mri2@978=3!
print("\n=== CHECK 2: Inspect Mr.I #2 (obj[28]) on off=0 vs off=+11 (0x1665) ===")
for label, rng_inj in [("off=0 (base)", None), ("off=+11 (0x1665)", 0x1665)]:
    jp_gen.copy_to(st0, g); sj.refresh_base()
    if rng_inj is not None:
        ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rng_inj
    for r in range(990):
        g.step_game(base_l22[r])
        if r in (935, 945, 955, 965, 974, 978, 985):
            beh = ctypes.c_uint32.from_address(sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260 + 0x20c).value
            tmr = ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260 + 0x154).value
            print(f"  {label} r={r}: obj[28] beh=0x{beh:x} act={get_obj_act(28)} tmr={tmr} mario=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")

# 3) Check base_l22 r=1080..1190 AND test steer_1084_60_60 -> lock JP[1185] at ex2 = 0, 1, 2, 3, 4!
jp_gen.copy_to(st0, g); sj.refresh_base()
for r in range(1186):
    g.step_game(base_l22[r])
    if r == 1079: st1080 = jp_gen.copy(g)
t1185_pos = sj.pos; t1185_yaw = sj.yaw; t1185_fv = sj.fvel; t1185_act = sj.action; t1185_c = sj.coins; t1185_lak = get_lak()
print(f"\n=== CHECK 3: Target JP[1185]: c={t1185_c} act=0x{t1185_act:x} pos={t1185_pos} yaw={t1185_yaw} fv={t1185_fv:.3f} ===")

# Also check if steer_1084_60_60 grabs Mr.I #2 on off=0 (base_l22)!
jp_gen.copy_to(st1080, g); sj.refresh_base()
for r in range(1080, 1105):
    p = base_l22[r]
    if 1084 <= r <= 1092: p = GamePad(p.button, 60, 60)
    g.step_game(p)
    if r in (1090, 1091, 1092, 1093, 1094, 1095):
        print(f"  off=0 steer_1084_60_60 r={r}: c={sj.coins} act=0x{sj.action:8x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f}")
