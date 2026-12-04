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

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

def lfsr_next(r):
    if r == 0x560a: r = 0
    s0 = ((r & 0xff) << 8) ^ r
    r = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xff80
    if (s0 & 1) == 0:
        r = 0 if s1 == 0xaa55 else (s1 ^ 0x1ff4)
    else:
        r = s1 ^ 0x8180
    return r & 0xffff

seq = []; seen = {}; r = 0
while r not in seen:
    seen[r] = len(seq); seq.append(r); r = lfsr_next(r)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_rng(): return ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
def set_rng(v): ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = v

# 1) Inspect L6A3 f=94371..94545 for ALL non-zero dLFSR frames!
for i in range(94371):
    g.step_game(p53[i])
st_94371 = jp_gen.copy(g)
print("=== PART 1: L6A3 f=94371..94545 non-zero dLFSR frames ===")
r_prev = get_rng()
for f in range(94371, 94545):
    g.step_game(p53[f])
    r_cur = get_rng()
    dr = (seen[r_cur] - seen[r_prev]) % len(seq)
    if dr > 30000: dr -= len(seq)
    if dr != 0 or f in (94371, 94430, 94460, 94490, 94510, 94525, 94537):
        p = p53[f]
        print(f"  f={f}: pad=({p.button:5d},{p.stick_x:4d},{p.stick_y:4d}) act=0x{sj.action:8x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) rng=0x{r_cur:04x} dLFSR={dr:+d}")
    r_prev = r_cur

# Also check f=94537..94659 non-zero dLFSR frames!
print("=== L6A3 warp + star select f=94545..94659 non-zero dLFSR frames ===")
for f in range(94545, JP_L22A1):
    g.step_game(p53[f])
    r_cur = get_rng()
    dr = (seen[r_cur] - seen[r_prev]) % len(seq)
    if dr > 30000: dr -= len(seq)
    if dr != 0:
        print(f"  f={f}: L{sj.level}A{sj.area} act=0x{sj.action:8x} rng=0x{r_cur:04x} dLFSR={dr:+d}")
    r_prev = r_cur
st_entry = jp_gen.copy(g)
rng0 = get_rng(); idx0 = seen[rng0]

# 2) Test EVERY action in L6A3 at f=94526..94536 to see what dLFSR steps (mod 4!) are reachable!
# Wait: at f=94526, act=0xc400201 (idle), Mario can jump (A), punch (B), crouch (Z), sideflip, dive, walk!
# Also what about waiting 1..10 frames during L6A3 BEFORE painting? Does ANY idle frame call RNG? No, dLFSR=0 when idle.
# What calls dLFSR = +1, +2, +3 in L6A3? Let's test!
jp_gen.copy_to(st_94371, g); sj.refresh_base()
for f in range(94371, 94526): g.step_game(p53[f])
st_94526 = jp_gen.copy(g)

print("\n=== PART 2: What actions from f=94526 give dLFSR mod 4 != 0? ===")
# Test 2-frame and 3-frame combos from f=94526
actions = [
    ("0", (0,0,0)),
    ("W", (0,-33,70)),
    ("W2", (0,0,127)),
    ("Wb", (0,0,-127)),
    ("A", (0x8000,0,0)),
    ("AW", (0x8000,-33,70)),
    ("B", (0x4000,0,0)),
    ("BW", (0x4000,-33,70)),
    ("Z", (0x2000,0,0)),
    ("ZW", (0x2000,-33,70)),
    ("ZA", (0xA000,0,0)),
    ("ZB", (0x6000,0,0)),
]
mod_hits = {}
for n1, p1 in actions:
    for n2, p2 in actions:
        jp_gen.copy_to(st_94526, g); sj.refresh_base()
        r0 = get_rng()
        g.step_game(GamePad(*p1))
        g.step_game(GamePad(*p2))
        for _ in range(8): g.step_game(GamePad(0, 0, 0))
        dr = (seen[get_rng()] - seen[r0]) % len(seq)
        if dr not in mod_hits:
            mod_hits[dr] = f"{n1}->{n2} (act=0x{sj.action:x})"
print("Reachable dLFSR from st_94526 (2-action + 8 idle):", sorted(mod_hits.items()))

# 3) Test steering r=1084..1092 on off=-10 (c=71 -> 76 at r=1092!) and see how close we are to JP[1095..1185]!
print("\n=== PART 3: off=-10 + steer_1084_60_60 -> continue base_l22 ===")
rr = seq[(idx0 - 10) % len(seq)]
jp_gen.copy_to(st_entry, g); sj.refresh_base()
set_rng(rr)
for t in range(1360):
    p = base_l22[t]
    if 1084 <= t <= 1092:
        p = GamePad(p.button, 60, 60)
    g.step_game(p)
    if t in (1091, 1092, 1095, 1110, 1130, 1150, 1160, 1185, 1213, 1250, 1300, 1359):
        print(f"  r={t:4d}: L{sj.level}A{sj.area} c={sj.coins:2d} act=0x{sj.action:8x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f}")
