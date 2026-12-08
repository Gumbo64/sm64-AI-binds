import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V096_M64 = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"
US_ROM = "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64"
_, jp_pads = jp_core.load_m64(V096_M64)
_, us_pads = jp_core.load_m64(jp_core.US_M64)

# Find exact L15A1 entry of V095 in US_M64 (around 115345..115420)
us_gen = SM64GameGenerator.from_file(US_ROM)
gu = us_gen.create_game()
su = jp_core.FastState(gu, jp_core.US)
v095_entry = None
for i in range(115450):
    gu.step_game(us_pads[i])
    if i >= 115345 and su.level == 15 and su.area == 1 and v095_entry is None:
        v095_entry = i
        print(f"US V095 L15A1 entry at u={i}: pos={su.pos}")
        break

# Replay US V095 on JP V096 L15A1 entry (143102)!
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)
for i in range(143102): g.step_game(jp_pads[i])

print("\n=== Replaying US V095 on JP V096 (k=0..565) ===")
sts = {}
for k in range(570):
    p = us_pads[v095_entry + k]
    g.step_game(p)
    if k in (400, 425, 450, 500, 525, 535, 540, 545, 550, 555):
        sts[k] = jp_gen.copy(g)
    if (k >= 400 and k <= 565 and (k % 10 == 0 or (520 <= k <= 556))):
        pos = sj.pos
        print(f"  k={k:3d} pad=({p.button:04x},{p.stick_x:4d},{p.stick_y:4d}) pos=({pos[0]:7.1f},{pos[1]:7.1f},{pos[2]:7.1f}) fv={sj.fvel:9.1f} yaw={sj.yaw:6d} act=0x{sj.action:08x}")

# Check angle from (-1576, +1954, -30) to RR:S4 (-5850, -700, 4950)!
dx = -5850.0 - (-1576.0)
dz = 4950.0 - (-30.0)
trav = math.atan2(dx, dz)
face_s16 = int(round((trav + math.pi) * 32768.0 / math.pi))
if face_s16 > 32767: face_s16 -= 65536
print(f"\nTarget RR:S4 (-5850,-700,4950) from (-1576,+1954,-30): dist={math.hypot(dx,dz):.0f}u, travel_deg={math.degrees(trav):.1f}, BLJ face_yaw={face_s16}")
print(f"V095 BLJ face_yaw at k=540: {sts[540] and 15784} (ONLY {abs(face_s16 - 15784)} yaw units = {abs(face_s16 - 15784)*180/32768:.1f} deg away!!)")
