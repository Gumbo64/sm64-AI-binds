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
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

for i in range(JP_L22A1 + 264):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    if i == JP_L22A1 + 188: st189 = jp_gen.copy(g)
t_pos = sj.pos; t_yaw = sj.yaw; t_fv = sj.fvel; t_act = sj.action; t_lak = get_lak(); rng263_0 = get_rng()
target_rng = seq[(seen[rng263_0] - 10) % len(seq)]
# Also allow off=-6 and off=+3 just in case!
good_rngs = {seq[(seen[rng263_0] + off) % len(seq)] for off in (-10, -6, 3)}
print(f"Target JP[263]: pos={t_pos} yaw={t_yaw} fv={t_fv:.4f} lak={t_lak} target_rng=0x{target_rng:04x} (good={sorted(hex(x) for x in good_rngs)})")

# Init pads from j=(None, 218, 6, 241, 4) over r=189..263 (len 75)
pads = []
for r in range(189, 264):
    p = base_l22[r]
    b = p.button & ~0x8000
    if (218 <= r < 224) or (241 <= r < 245): b |= 0x8000
    pads.append([b, p.stick_x, p.stick_y])

def eval_p(ps):
    jp_gen.copy_to(st189, g); sj.refresh_base()
    for b, sx, sy in ps: g.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj.pos, t_pos)
    dy = abs(s16diff(sj.yaw, t_yaw))
    dfv = abs(sj.fvel - t_fv)
    dlak = abs(s16diff(get_lak(), t_lak))
    rg = get_rng()
    pen = 0.0
    if sj.action != t_act: pen += 5000.0
    if rg not in good_rngs: pen += 50000.0
    return pen + dp + 0.1 * dy + 30.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, rg, sj.action == t_act

best = eval_p(pads)
print(f"Init: score={best[0]:.3f} dp={best[1]:.3f} dy={best[2]} dfv={best[3]:.4f} dlak={best[4]} rng=0x{best[5]:04x} act={best[6]}")

N = len(pads)
for step in (64, 32, 16, 8, 4, 2, 1):
    for _ in range(4):
        imp = False
        for i in range(N):
            for ch in (1, 2):
                orig = pads[i][ch]
                for d in (step, -step):
                    nv = max(-127, min(127, orig + d))
                    if nv == orig: continue
                    pads[i][ch] = nv
                    res = eval_p(pads)
                    if res[0] < best[0] - 1e-6:
                        best = res; orig = nv; imp = True
                    else:
                        pads[i][ch] = orig
        if not imp: break
    print(f"  step={step:2d}: dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} dlak={best[4]} rng=0x{best[5]:04x} act={best[6]}")

# Full verification r=189..1359!
jp_gen.copy_to(st189, g); sj.refresh_base()
for r in range(189, 1360):
    if r <= 263:
        b, sx, sy = pads[r - 189]
        g.step_game(GamePad(b, sx, sy))
    else:
        g.step_game(base_l22[r])
    if r in (263, 382, 495, 642, 708, 978, 1090, 1185, 1359):
        print(f"  FULL r={r:4d}: L{sj.level}A{sj.area} c={sj.coins:2d} mri2={get_obj_act(28)} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")

if sj.level == 22 and sj.area == 2 and sj.coins >= 87:
    out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_r189_87c_zero.json"
    json.dump({"r_start": 189, "r_end": 263, "pads": pads, "dp": best[1], "dy": best[2], "dfv": best[3], "rng263": best[5], "c_volcano": sj.coins}, open(out_path, "w"))
    print(f"*** SAVED +0f 87-COIN + DEAD MR.I #2 LINK 1: {out_path}!! ***")
