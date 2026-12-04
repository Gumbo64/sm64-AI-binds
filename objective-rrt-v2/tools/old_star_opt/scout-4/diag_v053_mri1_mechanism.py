import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_e0.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1): gu.step_game(pus[i])
st_us = us_gen.copy(gu)

def mri_info(base, po, idx=69):
    o = base + po + idx * 0x260
    alive = ctypes.c_uint16.from_address(o + 0x74).value
    act = ctypes.c_int32.from_address(o + 0x14c).value
    f100 = ctypes.c_int32.from_address(o + 0x100).value
    f108 = ctypes.c_int32.from_address(o + 0x108).value
    yaw = ctypes.c_int32.from_address(o + 0xd4).value
    ox = ctypes.c_float.from_address(o + 0xa0).value
    oz = ctypes.c_float.from_address(o + 0xa8).value
    return alive, act, f100, f108, yaw, ox, oz

print("=== US MR. I #1 ACROSS 6 RNG SEEDS ===")
for s in [None, 0x0000, 0x1234, 0x5678, 0x9abc, 0xdef0]:
    us_gen.copy_to(st_us, gu); su.refresh_base()
    if s is not None:
        ctypes.c_uint16.from_address(su.base + jp_core.US["gRandomSeed16"]).value = s
    first_act2 = None; first_act3 = None; yaw280 = None; c495 = None
    for r in range(500):
        gu.step_game(pus[US_L22A1 + r])
        al, act, f100, f108, yaw, ox, oz = mri_info(su.base, jp_core.US["gObjectPool"], 69)
        if r == 280: yaw280 = yaw
        if first_act2 is None and act == 2: first_act2 = (r, round(math.hypot(su.pos[0]-ox, su.pos[2]-oz),1), yaw)
        if first_act3 is None and act == 3: first_act3 = (r, f108)
        if r == 495: c495 = su.coins
    tag = "nom  " if s is None else f"{s:#06x}"
    print(f"  seed={tag}: yaw280={yaw280:6d} act2@{first_act2} act3@{first_act3} c495={c495}")

# Print US Mario path around Mr. I #1 (-3199, 3456) for r=285..340 vs JP v053_lock_r382_e0!
us_gen.copy_to(st_us, gu); su.refresh_base()
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])

print("\n=== MARIO PATH AROUND MR. I #1 (-3199, 3456) r=280..340 (US vs JP_e0) ===")
for r in range(342):
    p_jp = GamePad(*lk["pads"][r - 264]) if 264 <= r <= 382 else pus[US_L22A1 + r]
    g.step_game(p_jp); gu.step_game(pus[US_L22A1 + r])
    if 280 <= r <= 340 and (r % 4 == 0 or r in (304, 305, 306, 307, 308, 309, 310)):
        du = math.hypot(su.pos[0] + 3199, su.pos[2] - 3456)
        dj = math.hypot(sj.pos[0] + 3199, sj.pos[2] - 3456)
        au = int(math.atan2(su.pos[0] + 3199, su.pos[2] - 3456) * 32768 / math.pi)
        aj = int(math.atan2(sj.pos[0] + 3199, sj.pos[2] - 3456) * 32768 / math.pi)
        _, act_u, _, f108_u, yaw_u, _, _ = mri_info(su.base, jp_core.US["gObjectPool"], 69)
        _, act_j, _, f108_j, yaw_j, _, _ = mri_info(sj.base, jp_core.JP["gObjectPool"], 69)
        print(f"  r={r:3d}: US d={du:5.1f} ang={au:6d} act={act_u} f108={f108_u:3d} y={yaw_u:6d} | JP d={dj:5.1f} ang={aj:6d} act={act_j} y={yaw_j:6d}")
