import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V053_BASE = f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64"
_, p53 = jp_core.load_m64(V053_BASE)
_, pus = jp_core.load_m64(jp_core.US_M64)

JP_L22A1 = 94659; US_L22A1 = 66235

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1): gu.step_game(pus[i])

for rel in range(265):
    g.step_game(pus[US_L22A1 + rel])
    gu.step_game(pus[US_L22A1 + rel])
st_jp265 = jp_gen.copy(g)
st_us265 = us_gen.copy(gu)

# 1. Properly test jumping 1..6 frames earlier (clearing A on rel=279..283!) + yaw adjustment to clear rel=280 wall on JP!
print("=== PART 1: Clearing rel=280 wall on JP cleanly! ===")
# Get US target at rel=285..295
us_ref = {}
for rel in range(265, 296):
    gu.step_game(pus[US_L22A1 + rel])
    us_ref[rel] = (su.pos, su.fvel, su.yaw, su.action)

for jrel in range(273, 279):
    for hold_a in (1, 3, 5):
        jp_gen.copy_to(st_jp265, g); sj.refresh_base()
        for rel in range(265, 287):
            orig = pus[US_L22A1 + rel]
            btn = orig.button & ~0x8000
            if jrel <= rel < jrel + hold_a: btn |= 0x8000
            g.step_game(GamePad(btn, orig.stick_x, orig.stick_y))
        if sj.fvel > 50 and sj.pos[1] > 290:
            up = us_ref[286][0]
            d = math.hypot(sj.pos[0]-up[0], sj.pos[2]-up[2])
            print(f"  CLEARED!! jrel={jrel} hold={hold_a}: rel=286 pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} y={sj.yaw} a={sj.action&0xfff:03x} d_vs_US={d:.1f}")

# 2. Scan coin events across rel=286..1360 in JP vs US (where did JP lose 6 coins vs US?)
print("\n=== PART 2: Coin diff log rel=286..1360 (JP vs US) ===")
us_gen.copy_to(st_us265, gu); su.refresh_base()
for rel in range(265, 286): gu.step_game(pus[US_L22A1 + rel])
jp_gen.copy_to(st_jp265, g); sj.refresh_base()
for rel in range(265, 286): g.step_game(pus[US_L22A1 + rel])
m = sj.base + jp_core.JP["gMarioStates"]
for idx, off in enumerate((0x3c, 0x40, 0x44)): ctypes.c_float.from_address(m + off).value = su.pos[idx]
for idx, off in enumerate((0x48, 0x4c, 0x50)): ctypes.c_float.from_address(m + off).value = su.vel[idx]
ctypes.c_float.from_address(m + 0x54).value = su.fvel
ctypes.c_int16.from_address(m + 0x2e).value = su.yaw
ctypes.c_uint32.from_address(m + 0x0c).value = su.action

prev_jc = sj.coins; prev_uc = su.coins
for rel in range(286, 1360):
    pad = pus[US_L22A1 + rel]
    g.step_game(pad); gu.step_game(pad)
    if sj.coins != prev_jc or su.coins != prev_uc:
        dj = sj.coins - prev_jc; du = su.coins - prev_uc
        if dj != du:
            print(f"  rel={rel:4d} COIN DIFF! JP:{prev_jc}->{sj.coins} ({dj:+d}) vs US:{prev_uc}->{su.coins} ({du:+d}) pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})")
        prev_jc = sj.coins; prev_uc = su.coins
print(f"Final L22A1 coins: JP={sj.coins}, US={su.coins}")
