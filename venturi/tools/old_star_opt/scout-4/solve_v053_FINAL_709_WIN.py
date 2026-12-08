import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
l1 = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_e2_tight.json"))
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

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_rng(): return ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
def set_rng(v): ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = v
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value

coins_709 = []; prev_c = 0
for i in range(JP_L22A1 + 786):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if 709 <= r <= 785 and sj.coins > prev_c: coins_709.append((r, sj.pos))
    if r == 785:
        st785_ref = jp_gen.copy(g)
        t785 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(), sj.coins)
    prev_c = sj.coins

# Run up to r_us=708 with l1["pads1"] -> st708!
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
for r in range(512): g.step_game(base_l22[r])
for b, sx, sy in l1["pads1"]: g.step_game(GamePad(b, sx, sy))
for r in range(579, 709): g.step_game(base_l22[r])
st708 = jp_gen.copy(g)

rng785_cache = {}
def is_good_rng785(rg):
    if rg in rng785_cache: return rng785_cache[rg]
    jp_gen.copy_to(st785_ref, g); sj.refresh_base()
    set_rng(rg)
    for r in range(786, 1096):
        o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g.step_game(o)
        if r == 978 and get_obj_act(28) != 3:
            rng785_cache[rg] = False
            return False
    ok = (sj.coins >= 75)
    rng785_cache[rg] = ok
    return ok

def polish_709(pads_init, req_good_rng=False):
    ps = [list(x) for x in pads_init]
    def eval785(p):
        jp_gen.copy_to(st708, g); sj.refresh_base()
        min_ds = [1e9] * len(coins_709)
        for b0, sx, sy in p:
            g.step_game(GamePad(b0, sx, sy))
            mp = sj.pos
            for ci, (_, cp) in enumerate(coins_709):
                d = math.dist(mp, cp)
                if d < min_ds[ci]: min_ds[ci] = d
        dp = math.dist(sj.pos, t785[0]); dy = abs(s16diff(sj.yaw, t785[1])); dfv = abs(sj.fvel - t785[2])
        dlak = abs(s16diff(get_lak(), t785[4]))
        rg = get_rng()
        pen = (5000.0 if sj.action != t785[3] else 0.0)
        if sj.coins < 46:
            pen += 1500.0 * (46 - sj.coins) + sum(min_ds) * 4.0
        if req_good_rng and not is_good_rng785(rg):
            pen += 50000.0
        return pen + 5.0 * dp + 0.5 * dy + 50.0 * dfv + 0.1 * dlak, dp, dy, dfv, dlak, sj.coins, rg, sj.action == t785[3]

    b = eval785(ps)
    for cycle in range(2):
        for step in (32, 16, 8, 4, 2, 1):
            for _ in range(3):
                imp = False
                for i in range(len(ps)):
                    for ch in (1, 2):
                        orig = ps[i][ch]
                        for d in (step, -step):
                            nv = max(-128, min(127, orig + d))
                            if nv == orig: continue
                            ps[i][ch] = nv
                            res = eval785(ps)
                            if res[0] < b[0] - 1e-6: b = res; orig = nv; imp = True
                            else: ps[i][ch] = orig
                if not imp: break
        if b[5] >= 46 and b[1] < 0.005 and b[2] == 0: break
    return ps, b

# Try base + small 1-frame A-toggles in 725..770 until we get c==46, dp<0.01, dy==0, AND ok_rng==True!
base_709 = [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(709, 786)]
# Print A-frames in 709..785 first
print("A-frames in 709..785:", [r for r in range(709, 786) if base_l22[r].button & 0x8000])

trials = [("base", None)] + [(f"tog_{r}", r) for r in (726, 727, 728, 745, 746, 750, 755, 760, 765, 770)]
for label, tog_r in trials:
    init_p = [list(x) for x in base_709]
    if tog_r is not None:
        init_p[tog_r - 709][0] ^= 0x8000
    ps, b = polish_709(init_p, req_good_rng=False)
    ok_r = is_good_rng785(b[6])
    print(f"Trial {label:8s}: dp={b[1]:.5f} dy={b[2]} dfv={b[3]:.5f} c={b[5]} rng=0x{b[6]:04x} ok_rng={ok_r} act={b[7]}")
    if b[5] >= 46 and b[1] < 0.05 and ok_r:
        # FULL END-TO-END ROLLOUT TO L6A3 58★!!
        jp_gen.copy_to(st708, g); sj.refresh_base()
        for b0, sx, sy in ps: g.step_game(GamePad(b0, sx, sy))
        for r in range(786, 1096):
            o = base_l22[r]
            if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
            g.step_game(o)
            if r in (885, 978, 1050, 1090, 1095):
                print(f"  ROLL r_us={r:4d}: c={sj.coins:2d} mri2={get_obj_act(28)} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} fv={sj.fvel:.2f}")
        for b0, sx, sy in l2v["pads"]: g.step_game(GamePad(b0, sx, sy))
        print(f"  VOLCANO ENTRY: L{sj.level}A{sj.area} coins={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
        if sj.level == 22 and sj.area == 2 and sj.coins >= 92:
            max_c = sj.coins
            for f_v in range(96391, 96988):
                g.step_game(p53[f_v])
                if sj.coins > max_c: max_c = sj.coins
            lll_mask = ctypes.c_uint8.from_address(sj.base + jp_core.JP["gSaveBuffer"] + 0x0b + 7).value
            print(f"\n*** BOOOOOOOOOOM!! FULL V053 VICTORY!! L{sj.level}A{sj.area} stars={sj.stars} max_c={max_c} LLL=0x{lll_mask:02x} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) rng=0x{get_rng():04x} ***")
            json.dump({"label": label, "r_start": 709, "r_end": 785, "pads": ps, "dp": b[1], "dy": b[2], "dfv": b[3], "rng785": b[6]}, open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_709_785_WIN.json", "w"))
            print("SAVED v053_patch_709_785_WIN.json!!")
            break
