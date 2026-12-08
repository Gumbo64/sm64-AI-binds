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

# 1. Track Mr. I #1 blue coin on US nom vs US 0x0000!
for label, seed in [("US nom", None), ("US 0x0000", 0x0000)]:
    us_gen.copy_to(st_us, gu); su.refresh_base()
    if seed is not None:
        ctypes.c_uint16.from_address(su.base + jp_core.US["gRandomSeed16"]).value = seed
    bc_spawn = None; bc_494 = None; bc_495 = None
    for r in range(505):
        gu.step_game(pus[US_L22A1 + r])
        if r >= 330:
            pool = su.base + jp_core.US["gObjectPool"]
            found = []
            for i in range(240):
                o = pool + i * 0x260
                if not ctypes.c_uint16.from_address(o + 0x74).value: continue
                it = ctypes.c_uint32.from_address(o + 0x130).value
                if not (it & 0x10): continue
                ox = ctypes.c_float.from_address(o + 0xa0).value
                oy = ctypes.c_float.from_address(o + 0xa4).value
                oz = ctypes.c_float.from_address(o + 0xa8).value
                if abs(ox + 3199) < 600 and abs(oz - 3456) < 600:
                    bhv = ctypes.c_uint32.from_address(o + 0x20c).value
                    found.append((i, f"{bhv:#x}", (round(ox,1), round(oy,1), round(oz,1))))
            if found and bc_spawn is None: bc_spawn = (r, found)
            if r == 493: bc_494 = (found, tuple(round(v,1) for v in su.pos), su.coins)
            if r == 495: bc_495 = (found, tuple(round(v,1) for v in su.pos), su.coins)
    print(f"[{label}] bc_spawn={bc_spawn}")
    print(f"  @493={bc_494}")
    print(f"  @495={bc_495}")

# 2. Check why JP_e0 did not trigger act=2 at r=298 vs US nom at r=304 (check all Mr.I fields!)
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
us_gen.copy_to(st_us, gu); su.refresh_base()

print("\n=== MR.I #1 FULL FIELDS JP_e0 @ r=297..299 vs US nom @ r=303..305 ===")
def dump_mri(base, po, idx=69):
    o = base + po + idx * 0x260
    vals = {}
    for off in [0xc4, 0xc8, 0xcc, 0xd0, 0xd4, 0xd8, 0xf4, 0xf8, 0xfc, 0x100, 0x104, 0x108, 0x10c, 0x110, 0x14c, 0x154]:
        vals[f"{off:#x}"] = ctypes.c_int32.from_address(o + off).value
    return vals

for r in range(306):
    p_jp = GamePad(*lk["pads"][r - 264]) if 264 <= r <= 382 else pus[US_L22A1 + r]
    g.step_game(p_jp); gu.step_game(pus[US_L22A1 + r])
    if r in (297, 298, 299):
        print(f"JP r={r}:", dump_mri(sj.base, jp_core.JP["gObjectPool"]))
    if r in (303, 304, 305):
        print(f"US r={r}:", dump_mri(su.base, jp_core.US["gObjectPool"]))
