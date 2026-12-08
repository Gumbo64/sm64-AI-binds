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

for i in range(JP_L22A1 + 190):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 37: st38 = jp_gen.copy(g)
    elif r == 110: t110 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_rng())
    elif r == 126: t126 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_rng())
    elif r == 189: t189 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_rng())

idx110_0 = seen[t110[4]]; idx126_0 = seen[t126[4]]; idx189_0 = seen[t189[4]]

# Check what small stick tweaks on r=39..109 (before r=110!) do to dd110 and dp110!
# Remember: at r=92..109 Mario crosses draw-distance boundary (dLFSR=3 per frame!)
print("=== Perturbing r=39..109 stick -> checking dd110 (mod4!) and dp110 ===")
py_rng = random.Random(7)
uniq = {}
for trial in range(400):
    jp_gen.copy_to(st38, g); sj.refresh_base()
    mods = {}
    # Perturb stick on 3-8 frames in 40..108
    r_lo = py_rng.choice([40, 62, 75, 80])
    r_hi = py_rng.choice([78, 95, 108])
    sx_d = py_rng.randint(-80, 80)
    sy_d = py_rng.randint(-80, 80)
    for rr in range(r_lo, r_hi + 1):
        p = base_l22[rr]
        mods[rr] = (p.button, max(-127, min(127, p.stick_x + sx_d)), max(-127, min(127, p.stick_y + sy_d)))
    for r in range(38, 111):
        p = GamePad(*mods[r]) if r in mods else base_l22[r]
        g.step_game(p)
    dp = math.dist(sj.pos, t110[0])
    dd = (seen[get_rng()] - idx110_0) % len(seq)
    if dd > 30000: dd -= len(seq)
    if dd != 0 and dp < 80.0 and sj.action == t110[3]:
        if dd not in uniq or dp < uniq[dd][0]:
            uniq[dd] = (dp, abs(sj.fvel - t110[2]), r_lo, r_hi, sx_d, sy_d)

print(f"Found {len(uniq)} unique non-zero dd110 values with dp110<80u & same_act!")
for dd, info in sorted(uniq.items(), key=lambda kv: (0 if kv[0] % 4 in (2, 3) else 1, kv[1][0]))[:20]:
    print(f"  dd110={dd:+4d} (mod4={dd%4}) dp110={info[0]:5.2f} dfv={info[1]:.3f} range=({info[2]}..{info[3]}) dstick=({info[4]:+d},{info[5]:+d})")
