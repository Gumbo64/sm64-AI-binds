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

# Find ALL A-button press intervals in r=496..1359 (each jump on the Koopa Shell!)
jumps = []
in_a = False; s = 0
for r in range(496, 1350):
    a = bool(base_l22[r].button & 0x8000)
    if a and not in_a: s = r; in_a = True
    elif not a and in_a: jumps.append((s, r - 1)); in_a = False
print("US Shell jumps in r=496..1350:", jumps)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 495):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st495 = jp_gen.copy(g)

# Helper: tweak A-hold length (add/remove 1..3 frames at start or end of a jump) or insert a 1-frame A tap on ground/lava!
def test_mod(mods, start_r=495, st=st495):
    jp_gen.copy_to(st, g); sj.refresh_base()
    for r in range(start_r, 1360):
        o = base_l22[r]
        if r in mods:
            nb = mods[r]
            g.step_game(GamePad(nb, o.stick_x, o.stick_y))
        else:
            g.step_game(o)
        if r == 785 and sj.level != 22: return None
        if r == 1120 and sj.level != 22: return None
    if sj.level == 22 and sj.area == 2:
        return sj.coins, tuple(round(v,1) for v in sj.pos)
    return None

# 1. Test ALL single-frame A toggles in r=496..1088 (592 tests -> ~6 seconds! Every single one is +0f!!)
print("\n=== TEST ALL SINGLE-FRAME A-BUTTON TOGGLES IN r=496..1088 (+0f!!) ===")
t0 = time.time()
hits_1 = []
good_r = []
for rn in range(496, 1089):
    o = base_l22[rn]
    res = test_mod({rn: o.button ^ 0x8000})
    if res is not None:
        c, pos = res
        good_r.append((rn, c))
        if c > 86:
            hits_1.append((c, rn))
            print(f"  *** 1-FRAME A-TOGGLE HIT!! c={c} rn={rn} (orig_A={bool(o.button&0x8000)}) ***")
print(f"Done 1-frame A-toggles in {time.time()-t0:.1f}s: clean_volc={len(good_r)}, >86c={len(hits_1)}")

# 2. Test pairs of clean A-toggles (one from r<633 to get c642=37 AND one from r>=633 to get Mr.I #2 @1092 -> 92 COINS AT +0f!!)
pre_633 = [rn for rn, c in good_r if rn < 633]
post_633 = [rn for rn, c in good_r if 633 <= rn <= 1088]
print(f"Clean A-toggles: pre_633={len(pre_633)}, post_633={len(post_633)}")
# Even better: check which pre_633 toggles give c642 >= 37!
c37_pre = []
for rn in pre_633:
    jp_gen.copy_to(st495, g); sj.refresh_base()
    for r in range(495, 643):
        o = base_l22[r]
        g.step_game(GamePad(o.button ^ 0x8000, o.stick_x, o.stick_y) if r == rn else o)
    if sj.coins >= 37:
        c37_pre.append(rn)
print(f"pre_633 A-toggles giving c642 >= 37: {c37_pre}")

# Test pairs from (pre_633 + post_633) up to 400 pairs!
hits_2 = []
pair_cands = []
# Prioritize c37_pre x post_633, then all pre_633 x post_633
for r1 in c37_pre:
    for r2 in post_633:
        pair_cands.append((r1, r2))
if len(pair_cands) < 400:
    for r1 in pre_633[:25]:
        for r2 in post_633[:25]:
            if (r1, r2) not in pair_cands:
                pair_cands.append((r1, r2))
for r1, r2 in pair_cands[:400]:
    res = test_mod({r1: base_l22[r1].button ^ 0x8000, r2: base_l22[r2].button ^ 0x8000})
    if res is not None and res[0] >= 87:
        hits_2.append((res[0], r1, r2))
        if res[0] >= 91:
            print(f"  *** 2-FRAME A-TOGGLE JACKPOT!! c={res[0]} r1={r1} r2={r2} ***")
hits_2.sort(reverse=True)
print(f"Top 10 from 2-frame A-toggles: {hits_2[:10]}")
if hits_1 or (hits_2 and hits_2[0][0] >= 92):
    json.dump({"hits_1": sorted(hits_1, reverse=True), "hits_2": hits_2[:20]},
              open(f"{ROOT}/tools/old_star_opt/scout-4/v053_atoggle_hits.json", "w"))
