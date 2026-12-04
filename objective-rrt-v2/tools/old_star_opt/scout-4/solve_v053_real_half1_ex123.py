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
def get_obj_tmr(s, idx): return ctypes.c_int32.from_address(s.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x154).value
def get_lak(s): return ctypes.c_int16.from_address(s.base + jp_core.JP["gLakituState"] + 0x5c).value

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

# Reference targets on base_l22 (gt=94660)
for i in range(JP_L22A1):
    g.step_game(p53[i])
    if i == 94525: st94526 = jp_gen.copy(g)
for r in range(579):
    g.step_game(base_l22[r])
    if r == 368: c368_pos = sj.pos
    elif r == 377: c377_pos = sj.pos
    elif r == 382: t382 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_lak(sj), get_obj_tmr(sj, 69))
    elif r == 511: st512_ref = jp_gen.copy(g)
    elif r == 578: t578 = (sj.pos, sj.yaw, sj.fvel, sj.action, sj.coins, get_lak(sj))

# Build TIGHT pads1 (dp=0.00439)
p = [list(x) for x in h1["pads1"]]
def eval1(pp):
    jp_gen.copy_to(st512_ref, g); sj.refresh_base()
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

# Gather real L6A3 hub entries for ex_h = +1f, +2f (and +3f if needed) with distinct rng0!
hub_cands = {}  # (ex_h, rng0) -> (desc, hub_pads)
def reg_seq(seq, desc):
    jp_gen.copy_to(st94526, g); sj.refresh_base()
    hit_k = None
    for k, pd in enumerate(seq):
        g.step_game(pd)
        if sj.action == 0x1300:
            hit_k = k; break
    if hit_k is None: return
    ex_h = hit_k - 11
    if ex_h < 0 or ex_h > 3: return
    hub_pads = seq[:hit_k + 1] + list(p53[94538:JP_L22A1])
    jp_gen.copy_to(st94526, g); sj.refresh_base()
    for pd in hub_pads: g.step_game(pd)
    if not (sj.level == 22 and sj.area == 1): return
    key = (ex_h, get_rng(sj))
    if key not in hub_cands:
        hub_cands[key] = (desc, hub_pads)

# Generate hub variations (neutral waits 0..3 + walk 2..7 + Z/Z+B slide kick!)
for n0 in range(0, 4):
    for w in range(2, 8):
        seq = [GamePad(0, 0, 0)] * n0 + [GamePad(0, -33, 70)] * w + [GamePad(0x2000, -86, 126), GamePad(0x6000, 58, 61)] + [GamePad(0x2000, 70, 73)] * 10
        reg_seq(seq, f"N{n0}+SK w={w}")
        seq2 = list(p53[94526:94529]) + [GamePad(0, 0, 0)] * n0 + [GamePad(0, -33, 70)] * w + list(p53[94529:94545])
        reg_seq(seq2, f"P53+N{n0}+W{w}")
        seq3 = list(p53[94526:94529]) + [GamePad(0, -33, 70)] * w + [GamePad(0, 0, 0)] * n0 + list(p53[94529:94545])
        reg_seq(seq3, f"P53+W{w}+N{n0}")

print(f"Collected {len(hub_cands)} distinct REAL (ex_h, rng0) hub entries:")
for (eh, r0), (desc, _) in sorted(hub_cands.items()):
    print(f"  ex_h={eh:+d}f rng0=0x{r0:04x} ({desc})")

# Polish pads_264 ONCE per ex_h in (1, 2, 3)!
pads_264_by_eh = {0: [list(x) for x in lk["pads"]]}
for eh in (1, 2, 3):
    entries = [(r0, desc, hp) for (e, r0), (desc, hp) in sorted(hub_cands.items()) if e == eh]
    if not entries: continue
    # Polish pads_264 on first entry for this ex_h (physics depends ONLY on gt = 94660 + eh!)
    r0_0, desc_0, hp_0 = entries[0]
    jp_gen.copy_to(st94526, g); sj.refresh_base()
    for pd in hp_0: g.step_game(pd)
    for r in range(264): g.step_game(base_l22[r])
    st264 = jp_gen.copy(g)
    ps264 = [list(x) for x in lk["pads"]]
    def eval382(ps):
        jp_gen.copy_to(st264, g); sj.refresh_base()
        d368 = 1e9; d377 = 1e9
        for idx, (bb, sx, sy) in enumerate(ps):
            g.step_game(GamePad(bb, sx, sy))
            r = 264 + idx
            if 365 <= r <= 371:
                d = math.dist(sj.pos, c368_pos)
                if d < d368: d368 = d
            elif 374 <= r <= 380:
                d = math.dist(sj.pos, c377_pos)
                if d < d377: d377 = d
        dp = math.dist(sj.pos, t382[0]); dy = abs(s16diff(sj.yaw, t382[1])); dfv = abs(sj.fvel - t382[2])
        dlak = abs(s16diff(get_lak(sj), t382[4]))
        mri1 = get_obj_act(sj, 69); tmr = get_obj_tmr(sj, 69)
        pen = (5000.0 if sj.action != t382[3] else 0.0) + (5000.0 if mri1 != 3 else 0.0) + 5000.0 * abs(tmr - t382[5])
        if sj.coins < 9: pen += 1000.0 * (9 - sj.coins) + 3.0 * (d368 + d377)
        return pen + 5.0 * dp + 0.5 * dy + 50.0 * dfv + 0.1 * dlak, dp, dy, dfv, sj.coins, mri1, tmr
    bA = eval382(ps264)
    for step in (64, 32, 16, 8, 4, 2, 1):
        for _ in range(4):
            imp = False
            for i in range(len(ps264)):
                for ch in (1, 2):
                    orig = ps264[i][ch]
                    for d in (step, -step):
                        nv = max(-128, min(127, orig + d))
                        if nv == orig: continue
                        ps264[i][ch] = nv
                        res = eval382(ps264)
                        if res[0] < bA[0] - 1e-6: bA = res; orig = nv; imp = True
                        else: ps264[i][ch] = orig
            if not imp: break
    print(f"\nPolished pads_264 for ex_h=+{eh}f (gt={94660+eh}): dp={bA[1]:.5f} dy={bA[2]} dfv={bA[3]:.5f} c={bA[4]} mri1={bA[5]} tmr={bA[6]}", flush=True)
    # Test ALL rng0 entries for this ex_h!
    for r0, desc, hp in entries:
        jp_gen.copy_to(st94526, g); sj.refresh_base()
        for pd in hp: g.step_game(pd)
        for r in range(264): g.step_game(base_l22[r])
        for bb, sx, sy in ps264: g.step_game(GamePad(bb, sx, sy))
        for r in range(383, 512): g.step_game(base_l22[r])
        for bb, sx, sy in p: g.step_game(GamePad(bb, sx, sy))
        c642 = c785 = m2 = 0
        for r in range(579, 1096):
            o = base_l22[r]
            if r in (1058, 1064, 1065): o = GamePad(o.button & ~0x8000, o.stick_x, o.stick_y)
            g.step_game(o)
            if r == 642: c642 = sj.coins
            elif r == 785: c785 = sj.coins
            elif r == 978: m2 = get_obj_act(sj, 28)
        print(f"  [ex_h=+{eh}f] {desc:18s} rng0=0x{r0:04x}: c642={c642} c785={c785} mri2={m2} c1095={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw}", flush=True)
        if c642 == 37 and c785 == 46 and m2 == 3 and sj.coins == 76:
            out = f"{ROOT}/tools/old_star_opt/scout-4/v053_REAL_HALF1_76c.json"
            json.dump({
                "extra_hub": eh, "hub_start": 94526,
                "hub_pads": [[pd.button, pd.stick_x, pd.stick_y] for pd in hp],
                "pads_264": ps264,
                "pads1": p,
                "st1096": {"pos": list(sj.pos), "yaw": sj.yaw, "fv": sj.fvel, "act": sj.action, "lak": get_lak(sj), "coins": sj.coins},
            }, open(out, "w"))
            print(f"\n*** BOOOOOOOOOOOOM!! 100% REAL ZERO-RAM-EDIT HALF 1 AT ex_h=+{eh}f -> c1095=76!! SAVED {out}!! ***")
            sys.exit(0)
