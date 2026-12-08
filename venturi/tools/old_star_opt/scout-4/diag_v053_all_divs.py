import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V053_BASE = f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64"
_, p53 = jp_core.load_m64(V053_BASE)
_, pus = jp_core.load_m64(jp_core.US_M64)

JP_L22A1 = 94659
US_L22A1 = 66235
US_L22A2 = 67595 # len = 1360

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])

us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1): gu.step_game(pus[i])

# Step both to rel=265 and print rel=265..286!
for rel in range(265):
    g.step_game(pus[US_L22A1 + rel])
    gu.step_game(pus[US_L22A1 + rel])
st_jp265 = jp_gen.copy(g)
st_us265 = us_gen.copy(gu)

print("=== rel=265..286 US vs JP inputs & state ===")
for rel in range(265, 287):
    pad = pus[US_L22A1 + rel]
    g.step_game(pad); gu.step_game(pad)
    jp_p = sj.pos; us_p = su.pos
    print(f"  rel={rel:3d} pad=({pad.button:#06x},{pad.stick_x:4d},{pad.stick_y:4d}) JP=({jp_p[0]:7.1f},{jp_p[1]:5.1f},{jp_p[2]:7.1f},fv={sj.fvel:5.1f},y={sj.yaw:6d},a={sj.action&0xfff:03x}) US=({us_p[0]:7.1f},{us_p[1]:5.1f},{us_p[2]:7.1f},fv={su.fvel:5.1f},y={su.yaw:6d},a={su.action&0xfff:03x})")

# Quick test: press A 1, 2, 3, 4 frames earlier (at rel=275..279) OR nudge stick_x/stick_y on rel=274..280 to clear the wall!
print("\n=== Testing early jump / tiny stick nudge to clear rel=281 wall on JP! ===")
# Also record US state at rel=288..320 for reconvergence target!
us_states = {}
jp_gen.copy_to(st_jp265, g); sj.refresh_base()
us_gen.copy_to(st_us265, gu); su.refresh_base()
for rel in range(265, 340):
    gu.step_game(pus[US_L22A1 + rel])
    us_states[rel] = (su.pos, su.fvel, su.yaw, su.action, su.coins)

for jump_rel in (276, 277, 278, 279, 280):
    for dsy in (0, -30, 30, -60, 60):
        jp_gen.copy_to(st_jp265, g); sj.refresh_base()
        for rel in range(265, 290):
            orig = pus[US_L22A1 + rel]
            btn = orig.button
            sx, sy = orig.stick_x, orig.stick_y
            if rel == jump_rel: btn |= 0x8000
            if rel == 280 and jump_rel < 280: btn &= ~0x8000
            if 274 <= rel <= 279:
                sy = max(-128, min(127, sy + dsy))
            g.step_game(GamePad(btn, sx, sy))
        if sj.fvel > 50 and sj.pos[1] > 290:
            up = us_states[289][0]
            d = math.hypot(sj.pos[0]-up[0], sj.pos[2]-up[2])
            print(f"  CLEARED!! jump_rel={jump_rel} dsy={dsy:+3d}: rel=289 pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} yaw={sj.yaw} act={sj.action&0xfff:03x} (d_vs_US={d:.1f}u)")

# ALSO: What happens if we TELEPORT JP Mario to US's exact state at rel=285 and replay US rel=286..1360 verbatim?
# (Pure diagnostic — tells us ALL other JP/US divergences in L22A1 in 1 second!!)
print("\n=== Diagnostic: Check ALL remaining US->JP divergences in L22A1 (rel=285..1360) ===")
us_gen.copy_to(st_us265, gu); su.refresh_base()
for rel in range(265, 286): gu.step_game(pus[US_L22A1 + rel])
jp_gen.copy_to(st_jp265, g); sj.refresh_base()
for rel in range(265, 286): g.step_game(pus[US_L22A1 + rel])
# Inject US rel=285 pos/vel/yaw/act into JP ONLY as diagnostic to scan rel=286..1360!
m = sj.base + jp_core.JP["gMarioStates"]
for idx, off in enumerate((0x3c, 0x40, 0x44)): ctypes.c_float.from_address(m + off).value = su.pos[idx]
for idx, off in enumerate((0x48, 0x4c, 0x50)): ctypes.c_float.from_address(m + off).value = su.vel[idx]
ctypes.c_float.from_address(m + 0x54).value = su.fvel
ctypes.c_int16.from_address(m + 0x2e).value = su.yaw
ctypes.c_uint32.from_address(m + 0x0c).value = su.action
divs = 0
for rel in range(286, 1360):
    pad = pus[US_L22A1 + rel]
    g.step_game(pad); gu.step_game(pad)
    d = math.sqrt(sum((a-b)**2 for a,b in zip(sj.pos, su.pos)))
    if (d > 2.0 or sj.coins != su.coins) and divs < 20:
        print(f"  rel={rel:4d} d={d:6.1f} JP=({sj.pos[0]:7.1f},{sj.pos[1]:5.1f},{sj.pos[2]:7.1f},fv={sj.fvel:5.1f},a={sj.action&0xfff:03x},c={sj.coins:2d}) US=({su.pos[0]:7.1f},{su.pos[1]:5.1f},{su.pos[2]:7.1f},fv={su.fvel:5.1f},a={su.action&0xfff:03x},c={su.coins:2d})")
        divs += 1
    if sj.level == 22 and sj.area == 2:
        print(f"  *** ENTERED L22A2 AT rel={rel}!! JP coins={sj.coins} (US={su.coins}) pos={tuple(round(v,1) for v in sj.pos)} ***")
        break
print(f"  End of scan rel={rel}: JP L{sj.level}A{sj.area} coins={sj.coins} (US={su.coins}) d={d:.1f}")
