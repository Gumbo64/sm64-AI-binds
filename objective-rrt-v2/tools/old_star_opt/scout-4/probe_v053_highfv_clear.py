import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V053_BASE = f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64"
_, p53 = jp_core.load_m64(V053_BASE)
_, pus = jp_core.load_m64(jp_core.US_M64)

JP_L22A1 = 94659; US_L22A1 = 66235

us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1): gu.step_game(pus[i])
us_tr = {}
for rel in range(300):
    gu.step_game(pus[US_L22A1 + rel])
    if 265 <= rel <= 295:
        us_tr[rel] = (su.pos, su.fvel, su.yaw, su.action)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
for rel in range(265): g.step_game(pus[US_L22A1 + rel])
st265 = jp_gen.copy(g)

# Sweep tiny stick_x, stick_y offsets on rel=270..280 while keeping ORIGINAL rel=279 jump (and also jrel=278)!
best = []
for jrel in (279, 278):
    for w_start in (270, 274, 276):
        for dsx in range(-80, 81, 20):
            for dsy in range(-80, 81, 20):
                jp_gen.copy_to(st265, g); sj.refresh_base()
                for rel in range(265, 287):
                    orig = pus[US_L22A1 + rel]
                    btn = orig.button
                    if jrel == 278 and 277 <= rel <= 284:
                        btn = (btn & ~0x8000) | (0x8000 if 278 <= rel < 283 else 0)
                    sx, sy = orig.stick_x, orig.stick_y
                    if w_start <= rel <= 279:
                        sx = max(-128, min(127, sx + dsx))
                        sy = max(-128, min(127, sy + dsy))
                    g.step_game(GamePad(btn, sx, sy))
                if sj.fvel >= 60.0 and sj.pos[1] >= 300.0 and sj.action == 0x04000446:
                    up, ufv, uy, _ = us_tr[286]
                    d = math.hypot(sj.pos[0]-up[0], sj.pos[2]-up[2])
                    dy = abs(((sj.yaw - uy + 32768) % 65536) - 32768)
                    best.append((d, dy, round(sj.fvel, 2), jrel, w_start, dsx, dsy, tuple(round(v,1) for v in sj.pos), sj.yaw))

best.sort()
print(f"Found {len(best)} HIGH-SPEED (fv>=60.0) wall clears on y=307 at rel=286! Top 15:")
for b in best[:15]:
    print(" ", b)
