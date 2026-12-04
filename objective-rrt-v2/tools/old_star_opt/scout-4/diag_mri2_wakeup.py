import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
h1 = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_half1_87c_e2.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d
def get_rng(s): return ctypes.c_uint16.from_address(s.base + jp_core.JP["gRandomSeed16"]).value
def get_obj_act(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_obj_yaw(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0xc8).value
def get_obj_108(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x108).value
def get_lak(s): return ctypes.c_int16.from_address(s.base + jp_core.JP["gLakituState"] + 0x5c).value

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

for i in range(JP_L22A1): g.step_game(p53[i])
for r in range(579):
    g.step_game(base_l22[r])
    if r == 511: st512 = jp_gen.copy(g)
    elif r == 578: t578 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))

p = [list(x) for x in h1["pads1"]]
def eval1(pp):
    jp_gen.copy_to(st512, g); sj.refresh_base()
    for b, sx, sy in pp: g.step_game(GamePad(b, sx, sy))
    dp = math.dist(sj.pos, t578[0]); dy = abs(s16diff(sj.yaw, t578[1])); dfv = abs(sj.fvel - t578[2])
    dlak = abs(s16diff(get_lak(sj), t578[5]))
    pen = (5000.0 if (sj.action & 0xfff) != (t578[3] & 0xfff) else 0.0) + (500.0 * max(0, t578[4] - sj.coins))
    return dp + dy * 0.25 + dfv * 50.0 + dlak * 0.2 + pen, dp
b1 = eval1(p)
for step in (10, 5, 2, 1):
    for _ in range(5):
        imp = False
        for idx in range(len(p)):
            for ci in (1, 2):
                orig = p[idx][ci]
                for delta in (step, -step):
                    nv = max(-128, min(127, orig + delta))
                    if nv == orig: continue
                    p[idx][ci] = nv
                    res = eval1(p)
                    if res[0] < b1[0] - 1e-7: b1 = res; orig = nv; imp = True
                    else: p[idx][ci] = orig
        if not imp: break

jp_gen.copy_to(st512, g); sj.refresh_base()
for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
for r in range(579, 955):
    g.step_game(base_l22[r])
    if r == 884: st885 = jp_gen.copy(g)
    if r == 950: t950 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))

# Check when Mr.I #2 wakes up (act==1) and its yaw at wakeup+5 for:
# 1) Inserting d=0..5 extra frames at r=885..890 (before jumping off y=554!)
# 2) Drive-off ledge (no jump at 891!)
for mode, extra in [("base", 0), ("driveoff", 0), ("delay+1f", 1), ("delay+2f", 2), ("delay+3f", 3), ("delay+4f", 4), ("delay+5f", 5)]:
    jp_gen.copy_to(st885, g); sj.refresh_base()
    seq = []
    if mode == "driveoff":
        for r in range(885, 960):
            o = base_l22[r]
            seq.append(GamePad(o.button & ~0x8000 if (891 <= r <= 914) else o.button, o.stick_x, o.stick_y))
    else:
        for _ in range(extra):
            seq.append(GamePad(0, base_l22[885].stick_x, base_l22[885].stick_y))
        for r in range(885, 960):
            seq.append(base_l22[r])
    wake_r = None; y5 = None; u108 = None; r_lava = None
    for idx, pd in enumerate(seq):
        g.step_game(pd)
        if idx > 15 and r_lava is None and sj.pos[1] < 5.0: r_lava = 885 + idx
        if wake_r is None and get_obj_act(sj, 28) == 1: wake_r = 885 + idx
        if wake_r is not None and 885 + idx == wake_r + 5:
            y5 = get_obj_yaw(sj, 28); u108 = get_obj_108(sj, 28); r_wake = get_rng(sj)
    print(f"  {mode:10s}: r_lava={str(r_lava):4s} wake_r={wake_r} y5={str(y5):6s} u108={str(u108):3s} pos_end=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})")
