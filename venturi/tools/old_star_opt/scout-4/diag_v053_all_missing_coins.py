import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_e0.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

jp_l22 = []
for r in range(1360):
    if 264 <= r <= 382:
        b, sx, sy = lk["pads"][r - 264]
        jp_l22.append(GamePad(b, sx, sy))
    elif r == 731:
        o = pus[US_L22A1 + r]
        jp_l22.append(GamePad(o.button, o.stick_x + 1, o.stick_y))
    else:
        jp_l22.append(pus[US_L22A1 + r])

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
st_a1 = jp_gen.copy(g)

# 1. List EVERY coin formation (0x7f5350), yellow coin (0x7f5380), red coin (0x7f8a90), exclamation box (0x7f6c10?), blue coin switch, Mr.I (0x7f49e0) in L22A1!
g.step_game(jp_l22[0])
pool = sj.base + jp_core.JP["gObjectPool"]
init = {}
for i in range(240):
    o = pool + i * 0x260
    if not ctypes.c_uint16.from_address(o + 0x74).value: continue
    bhv = ctypes.c_uint32.from_address(o + 0x20c).value
    ox = ctypes.c_float.from_address(o + 0xa0).value
    oy = ctypes.c_float.from_address(o + 0xa4).value
    oz = ctypes.c_float.from_address(o + 0xa8).value
    bp = ctypes.c_uint32.from_address(o + 0x144).value
    init[i] = (bhv, (round(ox), round(oy), round(oz)), bp)

path = [sj.pos]
for r in range(1, 1359):
    g.step_game(jp_l22[r])
    path.append(sj.pos)
pool = sj.base + jp_core.JP["gObjectPool"]

print("=== ALL COIN FORMATIONS (0x7f5350) ===")
for i, (bhv, pos, bp) in init.items():
    if bhv == 0x007f5350:
        o = pool + i * 0x260
        f4 = ctypes.c_uint32.from_address(o + 0xf4).value
        d, ra = min((math.hypot(pos[0]-p[0], pos[2]-p[2]), r) for r, p in enumerate(path))
        print(f"  obj[{i:3d}] bp={bp:#010x} f4={f4:#04x} d={d:5.0f}@r={ra:4d} pos={pos}")

print("\n=== ALL UNCOLLECTED STATIC YELLOW COINS (0x7f5380) & RED COINS (0x7f8a90) ===")
for i, (bhv, pos, bp) in init.items():
    if bhv in (0x007f5380, 0x007f8a90):
        o = pool + i * 0x260
        alive = ctypes.c_uint16.from_address(o + 0x74).value
        if alive:
            d, ra = min((math.hypot(pos[0]-p[0], pos[2]-p[2]), r) for r, p in enumerate(path))
            kind = "RED(+2)" if bhv == 0x007f8a90 else "YEL(+1)"
            print(f"  obj[{i:3d}] {kind} d={d:5.0f}@r={ra:4d} pos={pos}")

print("\n=== ALL EXCLAMATION / COIN BLOCKS (0x7f6c10 / 0x7f7e20 / etc) & MR.I (0x7f49e0) ===")
for i, (bhv, pos, bp) in init.items():
    if bhv in (0x007f49e0, 0x007f6c10, 0x007f6be0, 0x007f8a70, 0x007f8150):
        if bhv == 0x007f6be0: continue # puzzle pieces
        o = pool + i * 0x260
        alive = ctypes.c_uint16.from_address(o + 0x74).value
        f4 = ctypes.c_uint32.from_address(o + 0xf4).value
        d, ra = min((math.hypot(pos[0]-p[0], pos[2]-p[2]), r) for r, p in enumerate(path))
        print(f"  obj[{i:3d}] bhv={bhv:#010x} alive={alive} f4={f4:#x} d={d:5.0f}@r={ra:4d} pos={pos}")

# 2. Check US exact L22A1 across 10 RNG seeds to see WHY US Mr.I #1 was 10/10 and Mr.I #2 was 5/10, and what Mr.I #2's state is at r=932..975!
print("\n=== MR.I #2 (obj[28]) TRACE ACROSS 6 RNG SEEDS ON JP ===")
for s in [None, 0x0000, 0x1234, 0x5678, 0x9abc, 0xdef0]:
    jp_gen.copy_to(st_a1, g); sj.refresh_base()
    if s is not None:
        ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = s
    info = {}
    for r in range(1100):
        g.step_game(jp_l22[r])
        if r in (916, 932, 945, 960, 973, 1092):
            o = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
            alive = ctypes.c_uint16.from_address(o + 0x74).value
            act = ctypes.c_int32.from_address(o + 0x14c).value
            f100 = ctypes.c_int32.from_address(o + 0x100).value
            f104 = ctypes.c_int32.from_address(o + 0x104).value
            f108 = ctypes.c_int32.from_address(o + 0x108).value
            yaw = ctypes.c_int32.from_address(o + 0xd4).value
            info[r] = (alive, act, f100, f108, yaw, sj.coins)
    tag = "nom  " if s is None else f"{s:#06x}"
    print(f"  seed={tag}: r932={info[932][:5]} r960={info[960][:5]} r973={info[973][:5]} r1092_c={info[1092][5]}")
