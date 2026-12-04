import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
l2 = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_link2_e10_1185.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

# Record base_l22 trajectory 1185..1359
ref = {}
for i in range(JP_L22A1 + 1360):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r >= 1185:
        ref[r] = (sj.pos, sj.coins, sj.action, sj.fvel, sj.level, sj.area)

# Run off=-10 with known_adrop + l2["pads"] to r_us=1185 -> st1185_l2!
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(JP_L22A1): g2.step_game(p53[i])
ctypes.c_uint16.from_address(sj2.base + jp_core.JP["gRandomSeed16"]).value = 0xc35c
for r in range(1096):
    o = base_l22[r]
    if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
    g2.step_game(o)
for b, sx, sy in l2["pads"]: g2.step_game(GamePad(b, sx, sy))
st1185_l2 = jp_gen.copy(g2)

print("=== Divergences r_us=1186..1359 (ref vs l2) ===")
for r in range(1186, 1360):
    g2.step_game(base_l22[r])
    rp, rc, ract, rfv, rlv, rar = ref[r]
    dp = math.dist(sj2.pos, rp)
    if r % 10 == 0 or (dp > 5.0 and r % 3 == 0) or r in (1220, 1230, 1240, 1245, 1250, 1255, 1260, 1265, 1270, 1275, 1280, 1300, 1335, 1359):
        print(f"  r={r:4d}: dp={dp:6.1f} c={sj2.coins:2d}({rc+6:2d}) act=0x{sj2.action:8x}(0x{ract:8x}) pos=({sj2.pos[0]:.1f},{sj2.pos[1]:.1f},{sj2.pos[2]:.1f}) vs ({rp[0]:.1f},{rp[1]:.1f},{rp[2]:.1f}) fv={sj2.fvel:.1f}({rfv:.1f})")
