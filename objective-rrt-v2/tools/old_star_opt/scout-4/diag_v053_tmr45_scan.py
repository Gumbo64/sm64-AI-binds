import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
l2v = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_link2_92c_VOLCANO.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

def lfsr_next(r):
    if r == 0x560a: r = 0
    s0 = ((r & 0xff) << 8) ^ r
    r = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xff80
    if (s0 & 1) == 0: r = 0 if s1 == 0xaa55 else (s1 ^ 0x1ff4)
    else: r = s1 ^ 0x8180
    return r & 0xffff

seq = []; seen = {}; r = 0
while r not in seen:
    seen[r] = len(seq); seq.append(r); r = lfsr_next(r)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_rng(): return ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
def set_rng(v): ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = v
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_obj_tmr(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x154).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

for i in range(JP_L22A1 + 383):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 188: st189 = jp_gen.copy(g); rng189_0 = get_rng()
    elif r == 264: c264_pos = sj.pos
    elif r == 275: t275 = (sj.pos, sj.yaw, sj.fvel, sj.action)
    elif r == 382:
        t382 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(), get_obj_tmr(69), get_rng())

idx382_0 = seen[t382[6]]

# STEP 1 (3 seconds!): Scan j1_s in 211..216, j1_e in 218..241, j2_s in 242..246, j2_l in 1..6 + verbatim lk[264..382]
# Find ones with mri1==3, tmr==45, c==9 (or >=7), small dp382, and dd382 != 0!
print("=== Fast scan of r=189..263 jumps -> verbatim r=264..382 ===")
cands = []
for j1_s in range(211, 217):
    for j1_e in range(218, 242, 3):
        for j2_s in range(242, 247):
            if j2_s <= j1_e: continue
            for j2_l in (1, 2, 3, 4, 5):
                jp_gen.copy_to(st189, g); sj.refresh_base()
                for r in range(189, 383):
                    p = base_l22[r]
                    if r < 264:
                        b = p.button & ~0x8000
                        if (j1_s <= r < j1_e) or (j2_s <= r < j2_s + j2_l): b |= 0x8000
                        p = GamePad(b, p.stick_x, p.stick_y)
                    g.step_game(p)
                dp = math.dist(sj.pos, t382[0])
                mri1 = get_obj_act(69); tmr = get_obj_tmr(69)
                dd = (seen[get_rng()] - idx382_0) % len(seq)
                if dd > 30000: dd -= len(seq)
                if mri1 == 3 and tmr == 45 and dp < 50.0 and dd != 0:
                    cands.append((dp, abs(sj.coins - 9), sj.coins, dd, j1_s, j1_e, j2_s, j2_l))

cands.sort(key=lambda x: (x[1], x[0]))
print(f"Found {len(cands)} candidates with mri1==3, tmr==45, dp<50u, dd!=0! Top 15:")
for c in cands[:15]:
    print(f"  dp382={c[0]:5.2f} c={c[2]} dd382={c[3]:+4d} (mod4={c[3]%4}) j=({c[4]}..{c[5]}, {c[6]}+{c[7]})")

# Also check if ANY single-frame A-toggle in r=264..360 (inside lk itself!) shifts dd382 by mod4 != 0 while keeping mri1_tmr == 45 and dp382 < 10u!!
print("\n=== BONUS: Single-frame A-toggle in r=264..320 (keeping r=189..263 EXACT!) ===")
for t_tog in range(264, 320):
    jp_gen.copy_to(st189, g); sj.refresh_base()
    for r in range(189, 383):
        p = base_l22[r]
        if r == t_tog: p = GamePad(p.button ^ 0x8000, p.stick_x, p.stick_y)
        g.step_game(p)
    dp = math.dist(sj.pos, t382[0])
    mri1 = get_obj_act(69); tmr = get_obj_tmr(69)
    dd = (seen[get_rng()] - idx382_0) % len(seq)
    if dd > 30000: dd -= len(seq)
    if mri1 == 3 and tmr == 45 and dp < 80.0 and dd != 0:
        print(f"  togA r={t_tog}: dp382={dp:5.2f} c={sj.coins} dd382={dd:+4d} (mod4={dd%4})")

# Also check single-frame A-toggle in r=200..263 (keeping everything else EXACT!)
print("\n=== BONUS 2: Single/2-frame A-toggle in r=200..263 ===")
for t_tog in range(200, 263):
    for ln in (1, 2):
        jp_gen.copy_to(st189, g); sj.refresh_base()
        for r in range(189, 383):
            p = base_l22[r]
            if t_tog <= r < t_tog + ln: p = GamePad(p.button ^ 0x8000, p.stick_x, p.stick_y)
            g.step_game(p)
        dp = math.dist(sj.pos, t382[0])
        mri1 = get_obj_act(69); tmr = get_obj_tmr(69)
        dd = (seen[get_rng()] - idx382_0) % len(seq)
        if dd > 30000: dd -= len(seq)
        if mri1 == 3 and tmr == 45 and dp < 80.0 and dd != 0:
            print(f"  togA r={t_tog}+{ln}: dp382={dp:5.2f} c={sj.coins} dd382={dd:+4d} (mod4={dd%4})")
