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

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

def sm64_rng(s):
    if s == 0x560a: s = 0
    s0 = (s & 0xff) << 8; s0 = (s0 ^ s) & 0xffff
    s = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ s; s1 = (s0 >> 1) ^ 0xff80
    if (s0 & 1) == 0: s = 0 if s1 == 0xaa55 else (s1 ^ 0x1ff4)
    else: s = s1 ^ 0x8180
    return s & 0xffff

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

# FIRST (1s): Verify hit rate of Mr.I #2 auto-grab at r=1092 when we vary rng@980 (AFTER Mr.I #2 is dead at r=974!)
for i in range(JP_L22A1 + 980):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st980 = jp_gen.copy(g)
r980_nom = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
cur = r980_nom; bc_hits = []
for step in range(200):
    jp_gen.copy_to(st980, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = cur
    for r in range(980, 1096): g.step_game(base_l22[r])
    if sj.coins >= 75:
        bc_hits.append((step, cur, sj.coins))
    cur = sm64_rng(cur)
print(f"=== @r=980 (Mr.I #2 ALREADY DEAD!): {len(bc_hits)}/200 LFSR steps AUTO-GRAB +5 BC @r=1092!! ===")
print("  First 10 steps:", bc_hits[:10])

# SECOND (3s): Test shifting the 4 jumps in r=982..1065: (982,983), (1000,1000), (1043,1043), (1058,1065)
# to see how many unique rng@1079 we get AND whether ANY ALREADY AUTO-GRABS Mr.I #2 +5 BC -> 91c AT +0f!!
j_late = [(982,983), (1000,1000), (1043,1043), (1058,1065)]
cands = []
for i in range(4):
    for d in [-3, -2, -1, 1, 2, 3]: cands.append({i: d})
for i in range(4):
    for j in range(i + 1, 4):
        for d1 in [-2, -1, 1, 2]:
            for d2 in [-2, -1, 1, 2]: cands.append({i: d1, j: d2})
# Also test holding A 1..2f longer/shorter on (982,983) and (1058,1065)!
seen_1079 = set(); late_bc_hits = []
for sh in cands:
    mod_a = {}
    for ji, d in sh.items():
        s, e = j_late[ji]
        for r in range(s, e + 1): mod_a[r] = False
        for r in range(s + d, e + d + 1): mod_a[r] = True
    jp_gen.copy_to(st980, g); sj.refresh_base()
    for r in range(980, 1096):
        o = base_l22[r]
        if r in mod_a:
            b = (o.button | 0x8000) if mod_a[r] else (o.button & ~0x8000)
            g.step_game(GamePad(b, o.stick_x, o.stick_y))
        else: g.step_game(o)
        if r == 1078:
            seen_1079.add(ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value)
    if sj.coins >= 75:
        # Run to Volcano!
        for r in range(1096, 1360): g.step_game(base_l22[r])
        late_bc_hits.append((sj.level == 22 and sj.area == 2, sj.coins, sh, tuple(round(v,1) for v in sj.pos)))
        if sj.level == 22 and sj.area == 2 and sj.coins >= 91:
            print(f"  *** DIRECT +0f MR.I #2 AUTO-GRAB -> {sj.coins}c VOLCANO!! sh={sh} ***")
print(f"Late jump shifts ({len(cands)}): unique rng@1078={len(seen_1079)}, auto-grab >=75c={len(late_bc_hits)}")
for x in late_bc_hits[:8]: print(" ", x)
