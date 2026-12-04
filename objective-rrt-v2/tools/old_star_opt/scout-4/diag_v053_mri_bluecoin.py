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

# Check where Mr. I #1's Blue Coin is on US seed=nom vs seed=0x0000 at r=330..500!
for label, seed in [("US nom", None), ("US 0x0000", 0x0000)]:
    us_gen.copy_to(st_us, gu); su.refresh_base()
    if seed is not None:
        ctypes.c_uint16.from_address(su.base + jp_core.US["gRandomSeed16"]).value = seed
    bc_spawn = None; bc_last = None; bc_pos494 = None
    for r in range(505):
        gu.step_game(pus[US_L22A1 + r])
        if r >= 330:
            pool = su.base + jp_core.US["gObjectPool"]
            found = None
            for i in range(240):
                o = pool + i * 0x260
                if not ctypes.c_uint16.from_address(o + 0x74).value: continue
                it = ctypes.c_uint32.from_address(o + 0x130).value
                if not (it & 0x10): continue
                ox = ctypes.c_float.from_address(o + 0xa0).value
                oy = ctypes.c_float.from_address(o + 0xa4).value
                oz = ctypes.c_float.from_address(o + 0xa8).value
                if abs(ox + 3199) < 350 and abs(oz - 3456) < 350:
                    dmg = ctypes.c_int32.from_address(o + 0x138).value
                    if dmg == 5:
                        found = (i, round(ox,1), round(oy,1), round(oz,1), ctypes.c_int32.from_address(o + 0x154).value)
                        break
            if found:
                if bc_spawn is None: bc_spawn = (r, found)
                bc_last = (r, found)
            if r == 494:
                bc_pos494 = (found, tuple(round(v,1) for v in su.pos), su.coins)
    print(f"[{label}] bc_spawn={bc_spawn} bc_last={bc_last} @r494={bc_pos494}")

# Also check JP v053_lock_r382_e0 around r=290..310 (y, d, ang, yaw) and check what US does at r=290..310!
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
us_gen.copy_to(st_us, gu); su.refresh_base()

print("\n=== JP_e0 vs US r=293..305 ===")
for r in range(306):
    p_jp = GamePad(*lk["pads"][r - 264]) if 264 <= r <= 382 else pus[US_L22A1 + r]
    g.step_game(p_jp); gu.step_game(pus[US_L22A1 + r])
    if 293 <= r <= 305:
        oj = sj.base + jp_core.JP["gObjectPool"] + 69 * 0x260
        ou = su.base + jp_core.US["gObjectPool"] + 69 * 0x260
        yj = ctypes.c_int32.from_address(oj + 0xd4).value
        yu = ctypes.c_int32.from_address(ou + 0xd4).value
        aj = ctypes.c_int32.from_address(oj + 0x14c).value
        au = ctypes.c_int32.from_address(ou + 0x14c).value
        dj = math.hypot(sj.pos[0]+3199, sj.pos[2]-3456)
        du = math.hypot(su.pos[0]+3199, su.pos[2]-3456)
        angj = int(math.atan2(sj.pos[0]+3199, sj.pos[2]-3456) * 32768 / math.pi)
        angu = int(math.atan2(su.pos[0]+3199, su.pos[2]-3456) * 32768 / math.pi)
        print(f"  r={r}: JP y={sj.pos[1]:5.1f} d={dj:5.1f} ang={angj:6d} my={yj:6d} act={aj} | US y={su.pos[1]:5.1f} d={du:5.1f} ang={angu:6d} my={yu:6d} act={au}")
