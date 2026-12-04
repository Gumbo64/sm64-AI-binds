import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_e0.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

# Build full 1360-frame legal +0f L22A1 pad sequence!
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
st_entry = jp_gen.copy(g)

us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1): gu.step_game(pus[i])

print("=== EXACT COIN DIFF LOG OF OUR 100% LEGAL +0f L22A1 (JP vs US) ===")
pjc = 0; puc = 0
for r in range(1360):
    g.step_game(jp_l22[r]); gu.step_game(pus[US_L22A1 + r])
    dj = sj.coins - pjc; du = su.coins - puc
    if dj != du:
        d = math.sqrt(sum((a-b)**2 for a,b in zip(sj.pos, su.pos)))
        print(f"  r={r:4d}: JP {pjc:2d}->{sj.coins:2d} ({dj:+d}) | US {puc:2d}->{su.coins:2d} ({du:+d}) | d={d:5.2f} pos=({sj.pos[0]:6.0f},{sj.pos[1]:4.0f},{sj.pos[2]:6.0f})")
    pjc = sj.coins; puc = su.coins
print(f"Final L22A2 entry: JP L{sj.level}A{sj.area} coins={sj.coins} (US={su.coins}) pos={tuple(round(v,1) for v in sj.pos)}")

# Check 10 RNG seeds at L22A1 entry to see physics + coin stability!
print("\n=== 10-seed RNG check on our +0f L22A1 ===")
for s in [0x0000, 0x1234, 0x5678, 0x9abc, 0xdef0, 0x4242, 0xdead, 0xbeef, 0x7fff, 0xffff]:
    jp_gen.copy_to(st_entry, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = s
    for p in jp_l22: g.step_game(p)
    print(f"  seed={s:#06x}: L{sj.level}A{sj.area} coins={sj.coins} pos={tuple(round(v,1) for v in sj.pos)}")
