import os, sys, math, ctypes, json, time
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 495):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st495 = jp_gen.copy(g)

# === PART 1: Find where gRandomSeed16 changes in r=495..635 when we wiggle stick by ±10..±40 on 1 frame, and hit c642 >= 37! ===
print("=== PART 1: SCAN STICK WIGGLES (±10..±40) IN r=496..630 FOR c642 >= 37 (5/5 obj[76]) ===")
g_ref = jp_gen.copy(g)
for r in range(495, 643): g.step_game(base_l22[r])
p642_ref = sj.pos
rng_seen = set(); hits_37 = []
for rn in range(496, 631, 2):
    o = base_l22[rn]
    for dsx, dsy in [(10,0),(-10,0),(0,10),(0,-10),(25,0),(-25,0),(0,25),(0,-25),(50,0),(-50,0)]:
        nx = max(-128, min(127, o.stick_x + dsx)); ny = max(-128, min(127, o.stick_y + dsy))
        if nx == o.stick_x and ny == o.stick_y: continue
        jp_gen.copy_to(st495, g); sj.refresh_base()
        for r in range(495, 643):
            p = GamePad(o.button, nx, ny) if r == rn else base_l22[r]
            g.step_game(p)
            if r == 632:
                rng632 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
        rng_seen.add(rng632)
        if sj.coins >= 37 and (sj.action & 0xfff) in (0x446, 0x89a):
            dp = math.sqrt(sum((a-b)**2 for a,b in zip(sj.pos, p642_ref)))
            hits_37.append((dp, -sj.coins, rn, dsx, dsy, rng632))
hits_37.sort()
print(f"Unique rng@632 generated: {len(rng_seen)} | hits with c642>=37: {len(hits_37)}")
for h in hits_37[:10]:
    print(f"  dp642={h[0]:6.2f} c={-h[1]} rn={h[2]} d=({h[3]:+d},{h[4]:+d}) rng632={h[5]:#06x}")

# === PART 2: Solve Patch E onto US[1136] (with extra = +14, +15, +16 and proper US-style hop so fv == 68.76!) ===
TGT = 1136
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1 + TGT + 1): gu.step_game(pus[i])
t_pos = su.pos; t_yaw = su.yaw; t_fv = su.fvel; t_act = su.action
t_lak = ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value

jp_gen.copy_to(st495, g); sj.refresh_base()
for r in range(495, 1070): g.step_game(base_l22[r])
st1070 = jp_gen.copy(g)
c1069 = sj.coins

print("\n=== PART 2: SOLVE PATCH E WITH HOP (extra = +12, +14, +16) -> LOCK US[1136] -> VOLCANO 91c ===")
# Wait: why was fv=57.36 when we added a hop in task-2163? Let's check Mario's fv BEFORE the hop!
# On flat lava, shell speed caps at 64.0 — how did US get fv=68.76 at r=1136?
# Check US fv at r=1108..1136!
us_gen.copy_to(us_gen.create_game(), gu) # ignore
gu2 = us_gen.create_game(); su2 = jp_core.FastState(gu2, jp_core.US)
for i in range(US_L22A1 + 1137):
    gu2.step_game(pus[i])
    r = i - US_L22A1
    if r in (1108, 1112, 1113, 1120, 1130, 1135, 1136):
        print(f"  US r={r}: y={su2.pos[1]:5.1f} fv={su2.fvel:5.2f} act={su2.action:#x}")
