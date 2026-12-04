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
def get_lak(s): return ctypes.c_int16.from_address(s.base + jp_core.JP["gLakituState"] + 0x5c).value

def lfsr_step(r):
    if r == 0x560a: r = 0
    s0 = (r & 0xff) << 8; s0 = s0 ^ r
    r = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xff80
    if (s0 & 1) == 0: r = 0 if s1 == 0xaa55 else (s1 ^ 0x1ff4)
    else: r = s1 ^ 0x8180
    return r & 0xffff

def lfsr_dist(a, b, maxd=200):
    x = a
    for k in range(maxd + 1):
        if x == b: return k
        x = lfsr_step(x)
    x = b
    for k in range(1, maxd + 1):
        if x == a: return -k
        x = lfsr_step(x)
    return None

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

for i in range(JP_L22A1): g.step_game(p53[i])
st0 = jp_gen.copy(g)
for r in range(579):
    g.step_game(base_l22[r])
    if r == 37: st38 = jp_gen.copy(g)
    elif r == 170: t170 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj), get_rng(sj)); st171 = jp_gen.copy(g)
    elif r == 511: st512 = jp_gen.copy(g)
    elif r == 578: t578 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))

# Build TIGHT pads1 (dp=0.00439)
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

# 1) Check ALL winning LFSR offsets at r=170 (BOTH negative -40..-1 AND positive +1..+40!!)
# Wait: compute -40..+40 LFSR from t170[5]!
# Build small inverse table around t170[5] by stepping forward from every seed? No, just step forward 65535 times to find -k!
seq_lfsr = [t170[5]]
x = t170[5]
for _ in range(65534):
    x = lfsr_step(x)
    seq_lfsr.append(x)
# Now seq_lfsr[k % 65511] is +k and seq_lfsr[-k] is -k! Let's check exact period first:
per = next(i for i in range(1, len(seq_lfsr)) if seq_lfsr[i] == t170[5])
print(f"LFSR period = {per}")

win_ks = set()
win_rngs = set()
for k in range(-40, 41):
    if k == 0: continue
    rg = seq_lfsr[k % per]
    jp_gen.copy_to(st171, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = rg
    for r in range(171, 512): g.step_game(base_l22[r])
    for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
    c642 = c785 = m2 = 0
    for r in range(579, 1096):
        o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g.step_game(o)
        if r == 642: c642 = sj.coins
        elif r == 785: c785 = sj.coins
        elif r == 978: m2 = get_obj_act(sj, 28)
    if c642 == 37 and c785 == 46 and m2 == 3 and sj.coins == 76:
        win_ks.add(k); win_rngs.add(rg)
print(f"Winning dLFSR170 in [-40..+40] (c642=37, c785=46, mri2=3, c1095=76): {sorted(win_ks)}")

# 2) Scan 1-frame stick-zero / button tweaks on r=38..170 that keep act170==t170[3] and dp170 < 120u and shift rng170!
good_1f = []
for r_t in range(38, 171):
    o0 = base_l22[r_t]
    for pad_t in (GamePad(o0.button, 0, 0), GamePad(o0.button, o0.stick_x // 2, o0.stick_y // 2), GamePad(o0.button ^ 0x4000, o0.stick_x, o0.stick_y), GamePad(o0.button ^ 0x2000, o0.stick_x, o0.stick_y), GamePad(o0.button ^ 0x8000, o0.stick_x, o0.stick_y)):
        jp_gen.copy_to(st38, g); sj.refresh_base()
        for r in range(38, 171):
            g.step_game(pad_t if r == r_t else base_l22[r])
        rg = get_rng(sj); dp = math.dist(sj.pos, t170[0])
        if rg != t170[5] and sj.action == t170[3] and dp < 120.0:
            dl = lfsr_dist(t170[5], rg, 100)
            is_w = (rg in win_rngs)
            good_1f.append((dp, r_t, pad_t, dl, rg, is_w))
            if is_w:
                print(f"  *** 1-FRAME WIN!! r_t={r_t:3d} pad=({pad_t.button:#x},{pad_t.stick_x:4d},{pad_t.stick_y:4d}) dp170={dp:5.2f} dLFSR170={dl} ***", flush=True)
print(f"Found {len(good_1f)} clean 1-frame RNG shifters in r=38..170 (showing top 15 by dp170):")
for dp, r_t, pad_t, dl, rg, is_w in sorted(good_1f, key=lambda x: x[0])[:15]:
    print(f"  r_t={r_t:3d} pad=({pad_t.button:#x},{pad_t.stick_x:4d},{pad_t.stick_y:4d}) dp170={dp:5.2f} dLFSR170={dl} win={is_w}")

# Pick best 1-frame winner (or best pair summing to a win_k!) and polish r=r_start..170 to lock t170!
chosen = None
winners = [x for x in good_1f if x[5]]
if winners:
    dp0, r_t, pad_t, dl, rg, _ = min(winners, key=lambda x: x[0])
    chosen = ([(r_t, pad_t)], rg, dl, max(38, r_t - 10))
else:
    # Try pairs of non-overlapping good_1f!
    top = sorted(good_1f, key=lambda x: x[0])[:20]
    for i in range(len(top)):
        for j in range(i + 1, len(top)):
            if top[i][1] == top[j][1]: continue
            if top[i][3] is not None and top[j][3] is not None and (top[i][3] + top[j][3]) in win_ks:
                r1, p1 = top[i][1], top[i][2]; r2, p2 = top[j][1], top[j][2]
                jp_gen.copy_to(st38, g); sj.refresh_base()
                for r in range(38, 171):
                    g.step_game(p1 if r == r1 else (p2 if r == r2 else base_l22[r]))
                rg = get_rng(sj); dp = math.dist(sj.pos, t170[0])
                if rg in win_rngs and sj.action == t170[3] and dp < 150.0:
                    chosen = ([(r1, p1), (r2, p2)], rg, lfsr_dist(t170[5], rg, 100), max(38, min(r1, r2) - 5))
                    print(f"  *** 2-FRAME PAIR WIN!! r={r1},{r2} dp170={dp:5.2f} dLFSR170={chosen[2]} ***", flush=True)
                    break
        if chosen: break

if chosen:
    mods, target_rg, dl, r_start = chosen
    jp_gen.copy_to(st0, g); sj.refresh_base()
    for r in range(r_start): g.step_game(base_l22[r])
    st_s = jp_gen.copy(g)
    ps_opt = [[base_l22[r].button, base_l22[r].stick_x, base_l22[r].stick_y] for r in range(r_start, 171)]
    for rr, ppd in mods:
        ps_opt[rr - r_start] = [ppd.button, ppd.stick_x, ppd.stick_y]
    def eval_lock(ps):
        jp_gen.copy_to(st_s, g); sj.refresh_base()
        for bb, sx, sy in ps: g.step_game(GamePad(bb, sx, sy))
        dp = math.dist(sj.pos, t170[0]); dy = abs(s16diff(sj.yaw, t170[1])); dfv = abs(sj.fvel - t170[2])
        dlak = abs(s16diff(get_lak(sj), t170[4]))
        rg_ok = (get_rng(sj) in win_rngs)
        pen = (0.0 if sj.action == t170[3] else 5000.0) + (0.0 if rg_ok else 10000.0)
        return pen + 5.0 * dp + 0.5 * dy + 50.0 * dfv + 0.2 * dlak, dp, dy, dfv, rg_ok, sj.action == t170[3]
    b = eval_lock(ps_opt)
    print(f"\nPolishing r={r_start}..170 ({len(ps_opt)}f) -> t170: init dp={b[1]:.2f} dy={b[2]} dfv={b[3]:.3f} rng_ok={b[4]} act_ok={b[5]}")
    for step in (32, 16, 8, 4, 2, 1):
        for _ in range(4):
            imp = False
            for i in range(len(ps_opt)):
                for ch in (1, 2):
                    orig = ps_opt[i][ch]
                    for d in (step, -step):
                        nv = max(-128, min(127, orig + d))
                        if nv == orig: continue
                        ps_opt[i][ch] = nv
                        res = eval_lock(ps_opt)
                        if res[0] < b[0] - 1e-7: b = res; orig = nv; imp = True
                        else: ps_opt[i][ch] = orig
            if not imp: break
        print(f"  step={step:2d}: dp170={b[1]:.5f} dy={b[2]} dfv={b[3]:.5f} rng_ok={b[4]} act_ok={b[5]}", flush=True)
    # FULL VERIFY TO r=1095!!
    jp_gen.copy_to(st_s, g); sj.refresh_base()
    for bb, sx, sy in ps_opt: g.step_game(GamePad(bb, sx, sy))
    for r in range(171, 512): g.step_game(base_l22[r])
    for bb, sx, sy in p: g.step_game(GamePad(bb, sx, sy))
    c642 = c785 = m2 = 0
    for r in range(579, 1096):
        o = base_l22[r]
        if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
        g.step_game(o)
        if r == 642: c642 = sj.coins
        elif r == 785: c785 = sj.coins
        elif r == 978: m2 = get_obj_act(sj, 28)
    print(f"\nFULL CHECK HUB+0f (ZERO HUB CHANGES, ZERO EXTRA FRAMES!!): c642={c642} c785={c785} mri2={m2} c1095={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} fv={sj.fvel:.2f} act=0x{sj.action:x}")
    if c642 == 37 and c785 == 46 and m2 == 3 and sj.coins == 76:
        out = f"{ROOT}/tools/old_star_opt/scout-4/v053_REAL_HALF1_76c.json"
        json.dump({
            "extra_hub": 0, "r_rng_start": r_start, "r_rng_end": 170, "pads_rng": ps_opt, "pads1": p,
            "st1096": {"pos": list(sj.pos), "yaw": sj.yaw, "fv": sj.fvel, "act": sj.action, "lak": get_lak(sj), "coins": sj.coins},
        }, open(out, "w"))
        print(f"*** BOOOOOOOOOOOOOOOM!! 100% REAL ZERO-RAM-EDIT HUB+0f 76-COIN HALF 1!! SAVED {out}!! ***")
