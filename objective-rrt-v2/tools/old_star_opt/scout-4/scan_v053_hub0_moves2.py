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
def get_gt(s): return ctypes.c_uint32.from_address(s.base + jp_core.JP["gGlobalTimer"]).value
def get_obj_act(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(s): return ctypes.c_int16.from_address(s.base + jp_core.JP["gLakituState"] + 0x5c).value

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

for i in range(JP_L22A1):
    g.step_game(p53[i])
    if i == 94525: st94526 = jp_gen.copy(g)
for r in range(579):
    g.step_game(base_l22[r])
    if r == 511: st512 = jp_gen.copy(g)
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

seen = set()
def try_seq(seq, desc):
    jp_gen.copy_to(st94526, g); sj.refresh_base()
    hit_k = None
    for k, pd in enumerate(seq):
        g.step_game(pd)
        if sj.action == 0x1300:
            hit_k = k
            break
    if hit_k is None: return False
    ex_h = hit_k - 11
    if ex_h > 1: return False
    hub_pads = seq[:hit_k + 1] + list(p53[94538:JP_L22A1])
    jp_gen.copy_to(st94526, g); sj.refresh_base()
    for pd in hub_pads: g.step_game(pd)
    if not (sj.level == 22 and sj.area == 1): return False
    r0 = get_rng(sj); gt0 = get_gt(sj)
    key = (ex_h, r0)
    if key in seen: return False
    seen.add(key)
    if ex_h == 0:
        for r in range(512): g.step_game(base_l22[r])
        for b0, sx, sy in p: g.step_game(GamePad(b0, sx, sy))
        c642 = c785 = m2 = 0
        for r in range(579, 1096):
            o = base_l22[r]
            if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
            g.step_game(o)
            if r == 642: c642 = sj.coins
            elif r == 785: c785 = sj.coins
            elif r == 978: m2 = get_obj_act(sj, 28)
        print(f"  [HUB+0f] {desc:38s}: rng0=0x{r0:04x} c642={c642} c785={c785} mri2={m2} c1095={sj.coins}", flush=True)
        if c642 == 37 and c785 == 46 and m2 == 3 and sj.coins == 76:
            out = f"{ROOT}/tools/old_star_opt/scout-4/v053_REAL_HALF1_76c.json"
            json.dump({
                "extra_hub": 0, "hub_start": 94526,
                "hub_pads": [[pd.button, pd.stick_x, pd.stick_y] for pd in hub_pads],
                "pads1": p,
                "st1096": {"pos": list(sj.pos), "yaw": sj.yaw, "fv": sj.fvel, "act": sj.action, "lak": get_lak(sj), "coins": sj.coins},
            }, open(out, "w"))
            print(f"\n*** BOOOOOOOOOOOOM!! ZERO-EXTRA-FRAME HUB+0f 76-COIN REAL HALF 1!! SAVED {out}!! ***")
            return True
    else:
        print(f"  [ex_h={ex_h:+d}f gt={gt0}] {desc:38s}: rng0=0x{r0:04x}", flush=True)
    return False

# Sweep combinations of walk stick w_s, walk len w, crouch stick c_s, slide-kick stick sk_s, and jump-dive/LJ/SK!
for w_s in ((-33, 70), (-33, 127), (-60, 127), (-100, 127), (0, 127), (-80, 80), (-127, 60)):
    for sk_s in ((58, 61), (0, 127), (-33, 127), (80, 80), (-80, 100), (127, 0), (-127, 0)):
        for w in range(1, 6):
            # Slide kick: walk w, Z 1f, Z+B 1f, Z...
            seq = [GamePad(0, *w_s)] * w + [GamePad(0x2000, -86, 126), GamePad(0x6000, *sk_s)] + [GamePad(0x2000, *sk_s)] * 10
            if try_seq(seq, f"SK w={w} ws={w_s} sk={sk_s}"): sys.exit(0)
            # Jump-dive: walk w, A 1f, B 1f, hold sk_s
            seq = [GamePad(0, *w_s)] * w + [GamePad(0x8000, *w_s), GamePad(0x4000, *sk_s)] + [GamePad(0, *sk_s)] * 10
            if try_seq(seq, f"JD w={w} ws={w_s} sk={sk_s}"): sys.exit(0)
            # Long-jump: walk w, Z 1f, Z+A 1f, hold sk_s
            seq = [GamePad(0, *w_s)] * w + [GamePad(0x2000, -86, 126), GamePad(0xA000, *sk_s)] + [GamePad(0, *sk_s)] * 10
            if try_seq(seq, f"LJ w={w} ws={w_s} sk={sk_s}"): sys.exit(0)
            # Dive from ground!
            seq = [GamePad(0, *w_s)] * w + [GamePad(0x4000, *sk_s)] + [GamePad(0, *sk_s)] * 11
            if try_seq(seq, f"DV w={w} ws={w_s} sk={sk_s}"): sys.exit(0)
            # Neutral wait 1f then SK/JD/LJ!
            seq = [GamePad(0, 0, 0)] + [GamePad(0, *w_s)] * w + [GamePad(0x2000, -86, 126), GamePad(0x6000, *sk_s)] + [GamePad(0x2000, *sk_s)] * 10
            if try_seq(seq, f"N1+SK w={w} ws={w_s} sk={sk_s}"): sys.exit(0)
            # Punch/kick on frame 0 then walk + SK/JD!
            seq = [GamePad(0x4000, *w_s)] + [GamePad(0, *w_s)] * w + [GamePad(0x2000, -86, 126), GamePad(0x6000, *sk_s)] + [GamePad(0x2000, *sk_s)] * 10
            if try_seq(seq, f"B0+SK w={w} ws={w_s} sk={sk_s}"): sys.exit(0)

print(f"Done! Tested {len(seen)} distinct (ex_h, rng0) pairs.")
