import os, sys, math, ctypes, json, random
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
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

# Checkpoints at r=78, r=126 (landing on stone floor!)
for i in range(JP_L22A1 + 127):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 37: st38 = jp_gen.copy(g)
    elif r == 77: st78 = jp_gen.copy(g); rng78_0 = get_rng()
    elif r == 110: t110 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_rng())
    elif r == 126: t126 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(), get_rng())

idx110_0 = seen[t110[4]]; idx126_0 = seen[t126[5]]

# Wait: WHY did dstick=(-33,-23) on r=80..108 give dd110=-1?!
# Let's see on WHICH EXACT FRAME r in 78..110 dLFSR differed!
jp_gen.copy_to(st78, g); sj.refresh_base()
rp = get_rng()
drs_base = []
for r in range(78, 111):
    g.step_game(base_l22[r])
    rc = get_rng()
    drs_base.append((r, (seen[rc] - seen[rp]) % len(seq), sj.pos))
    rp = rc

jp_gen.copy_to(st78, g); sj.refresh_base()
rp = get_rng()
print("=== Frame-by-frame diff between base and dstick=(-33,-23) on r=78..110 ===")
for idx, r in enumerate(range(78, 111)):
    p = base_l22[r]
    if 80 <= r <= 108: p = GamePad(p.button, max(-127, min(127, p.stick_x - 33)), max(-127, min(127, p.stick_y - 23)))
    g.step_game(p)
    rc = get_rng()
    dr = (seen[rc] - seen[rp]) % len(seq)
    if dr != drs_base[idx][1]:
        bp = drs_base[idx][2]
        print(f"  DIFF r={r}: dr={dr} (base {drs_base[idx][1]}) pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) vs base=({bp[0]:.1f},{bp[1]:.1f},{bp[2]:.1f})")
    rp = rc

# Now test: what if we ONLY steer sideways (+Z / -Z) on r=78..110 (e.g. small stick tweaks on r=80..95, then steer BACK on 96..126 to lock JP[126]!)?
print("\n=== Scanning 2-segment stick on r=78..126 for dd126 != 0 AND small dp126! ===")
uniq = {}
for sx1 in (-127, -80, -40, 0, 40, 80, 127):
    for sy1 in (-127, -80, -40, 0, 40, 80, 127):
        for r_end1 in (93, 98, 105):
            jp_gen.copy_to(st78, g); sj.refresh_base()
            for r in range(78, 127):
                p = base_l22[r]
                if 78 <= r <= r_end1: p = GamePad(p.button, sx1, sy1)
                g.step_game(p)
            dp = math.dist(sj.pos, t126[0])
            dd = (seen[get_rng()] - idx126_0) % len(seq)
            if dd > 30000: dd -= len(seq)
            if dd != 0 and dp < 120.0 and sj.action == t126[3]:
                if dd not in uniq or dp < uniq[dd][0]:
                    uniq[dd] = (dp, abs(sj.fvel - t126[2]), sx1, sy1, r_end1)

print(f"Found {len(uniq)} unique dd126 with dp126<120u & same_act!")
for dd, info in sorted(uniq.items(), key=lambda kv: (0 if kv[0] % 4 in (2, 3) else 1, kv[1][0]))[:15]:
    print(f"  dd126={dd:+4d} (mod4={dd%4}) dp126={info[0]:5.2f} dfv={info[1]:.3f} s1=({info[2]:+4d},{info[3]:+4d}) r_end1={info[4]}")
