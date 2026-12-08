import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 383):
    if i < JP_L22A1: g.step_game(p53[i])
    else:
        r = i - JP_L22A1
        g.step_game(GamePad(*lk["pads"][r - 264]) if r >= 264 else pus[US_L22A1 + r])
st383 = jp_gen.copy(g)

# 1. Inspect Mr.I #2 on rn=716 (0,1)
def inspect_mri2(rn=716, dsx=0, dsy=1):
    jp_gen.copy_to(st383, g); sj.refresh_base()
    for r in range(383, 1360):
        o = pus[US_L22A1 + r]
        if r == rn: o = GamePad(o.button, o.stick_x + dsx, o.stick_y + dsy)
        g.step_game(o)
        if r in (932, 955, 973, 1091, 1093):
            ob = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
            act = ctypes.c_int32.from_address(ob + 0x14c).value
            yaw = ctypes.c_int32.from_address(ob + 0xd4).value
            al = ctypes.c_uint16.from_address(ob + 0x74).value
            # Also check any blue coin near (6673, -3060)
            bc = None
            pool = sj.base + jp_core.JP["gObjectPool"]
            for i in range(240):
                bo = pool + i * 0x260
                if not ctypes.c_uint16.from_address(bo + 0x74).value: continue
                if not (ctypes.c_uint32.from_address(bo + 0x130).value & 0x10): continue
                ox = ctypes.c_float.from_address(bo + 0xa0).value
                oy = ctypes.c_float.from_address(bo + 0xa4).value
                oz = ctypes.c_float.from_address(bo + 0xa8).value
                if abs(ox - 6673) < 600 and abs(oz + 3060) < 600:
                    bc = (i, round(ox,1), round(oy,1), round(oz,1))
            print(f"  r={r:4d}: c={sj.coins:2d} mri2=(al={al}, act={act}, yaw={yaw}) bc={bc} mpos={tuple(round(v,1) for v in sj.pos)}")

print("=== INSPECT MR.I #2 ON rn=716 (0,1) ===")
inspect_mri2(716, 0, 1)

# 2. Test grabbing obj[1] RED COIN (-5100, 220, 250) at r=397 (currently d2=136.9u!) via tiny 1-2f nudge in r=383..396
# AND keeping US[402] locked! Check if a tiny 1-frame nudge at r=390..396 grabs obj[1] AND still reaches L22A2!
print("\n=== SCAN TINY NUDGE AT r=383..396 TO GRAB obj[1] RED (+2 STATIC) ===")
for rn in range(383, 397):
    o = pus[US_L22A1 + rn]
    for dsx, dsy in [(1,0),(-1,0),(0,1),(0,-1),(2,0),(-2,0),(0,2),(0,-2),(4,0),(-4,0),(0,4),(0,-4)]:
        nx = max(-128, min(127, o.stick_x + dsx)); ny = max(-128, min(127, o.stick_y + dsy))
        if nx == o.stick_x and ny == o.stick_y: continue
        jp_gen.copy_to(st383, g); sj.refresh_base()
        for r in range(383, 405):
            p = GamePad(o.button, nx, ny) if r == rn else pus[US_L22A1 + r]
            g.step_game(p)
        if sj.coins >= 13:
            # Check if obj[1] is dead!
            o1 = sj.base + jp_core.JP["gObjectPool"] + 1 * 0x260
            al1 = ctypes.c_uint16.from_address(o1 + 0x74).value
            if al1 == 0:
                print(f"  GRABBED obj[1]! rn={rn} d=({dsx:+d},{dsy:+d}) c404={sj.coins} pos404={tuple(round(v,2) for v in sj.pos)}")
                break
