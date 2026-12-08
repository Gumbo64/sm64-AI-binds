import os, sys, math, ctypes, json, time, random
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
JP_V052 = 94371; JP_L22A1 = 94659; US_L22A1 = 66235

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
# Advance to f=94525 (2 frames before Mario gets control in L6A3!)
for i in range(94525): g.step_game(p53[i])
st94525 = jp_gen.copy(g)

# Inspect exact p53 pads from f=94525..94545 so we know how p53 enters the LLL painting!
print("=== p53 f=94525..94545 ===")
for f in range(94525, 94546):
    g.step_game(p53[f])
    rng = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
    print(f"  f={f}: act={sj.action:#10x} pos=({sj.pos[0]:6.1f},{sj.pos[1]:6.1f},{sj.pos[2]:6.1f}) btn={p53[f].button:#x} st=({p53[f].stick_x:4d},{p53[f].stick_y:4d}) rng={rng:#06x}")

# Generate diverse L6A3 entry sequences (costing 0..+14 extra frames max!) by prepending 0..14 frames of
# dust-generating actions (walk/skid/dive/roll/crouch/jump/turn) before entering the LLL painting!
# Remember: painting is at z ~ -3974 (straight -z from (-1382, -1177, -3702)), and star-select pads follow once L22A2 starts!
# Let's check exact offset from L22A2 start to L22A1 start in p53: L22A2 starts at f=94614, L22A1 starts at f=94658 (44 frames!).
star_sel_pads = p53[94614:94659] # 45 frames of star-select -> L22A1!

rng_to_hub = {} # rng_a1 -> (extra_f, hub_pads)
rng_py = random.Random(42)

# Try systematic + random short dust-generating pre-moves at f=94525..94545, then run/long-jump straight into painting!
def try_hub(pre_pads):
    jp_gen.copy_to(st94525, g); sj.refresh_base()
    used = []
    # Execute pre_pads, then replay p53's painting-entry pads (94527..94613) or walk straight north (-86, 126) + LJ!
    for p in pre_pads:
        g.step_game(p); used.append(p)
        if sj.level == 22: break
    if sj.level != 22:
        # Finish walking/long-jumping straight into painting (-86, 126) -> Z+A LJ -> dive into painting!
        for k in range(35):
            # Mirror p53[94527 + k] or steer toward (-1370, -3974)
            if k < 12:
                p = p53[94527 + k]
            else:
                p = GamePad(0x8000 if (k % 8 == 0) else 0, -86, 126)
            g.step_game(p); used.append(p)
            if sj.level == 22: break
            if len(used) > 105: return
    if sj.level != 22 or sj.area != 2: return
    # Now step star select until L22A1!
    for p in star_sel_pads:
        g.step_game(p); used.append(p)
        if sj.level == 22 and sj.area == 1:
            break
    if sj.level != 22 or sj.area != 1: return
    # Step 1 more frame to match JP_L22A1=94659 (pos=(-3835, 1150, 6272))
    g.step_game(GamePad(0, 0, 0)); used.append(GamePad(0, 0, 0))
    total_f = 94525 + len(used)
    extra = total_f - JP_L22A1
    if extra > 14: return
    rng_a1 = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
    if rng_a1 not in rng_to_hub or extra < rng_to_hub[rng_a1][0]:
        rng_to_hub[rng_a1] = (extra, used)

# Test ~1500 quick short dust-producing pre_pads (walking/turning/punching/crouching/skidding/jumping for 0..14f!)
# Notice each try_hub only simulates ~100 frames (~1.5ms)! 1500 tries = ~2.5 seconds!
t0 = time.time()
try_hub([]) # nominal
moves = [
    GamePad(0, -86, 126), GamePad(0, 86, -126), GamePad(0, 127, 0), GamePad(0, -128, 0),
    GamePad(0, 0, 127), GamePad(0, 0, -128), GamePad(0x2000, -86, 126), GamePad(0x4000, -86, 126),
    GamePad(0x8000, -86, 126), GamePad(0x2000, 0, 0), GamePad(0x4000, 0, 0), GamePad(0, 0, 0),
    GamePad(0x8000, 127, 0), GamePad(0x8000, -128, 0), GamePad(0x4000, 86, -126),
]
for trial in range(1800):
    L = rng_py.randint(1, 14)
    pre = []
    # Mix bursts of 1..4 frames of same input (creates skids, dust, punches, dives, landings!)
    while len(pre) < L:
        m = rng_py.choice(moves)
        rep = rng_py.randint(1, min(4, L - len(pre)))
        pre.extend([m] * rep)
    try_hub(pre)
print(f"Generated {len(rng_to_hub)} unique rng_a1 (extra <= +14f) in {time.time()-t0:.1f}s!")

# Now test ALL unique rng_a1 on our +0f base_l22 with ultra-fast 3-stage filter!
t1 = time.time()
winners_92 = []; winners_87 = []
for rng_a1, (extra, used) in sorted(rng_to_hub.items(), key=lambda kv: kv[1][0]):
    jp_gen.copy_to(st94525, g); sj.refresh_base()
    for p in used: g.step_game(p)
    for r in range(496): g.step_game(base_l22[r])
    c495 = sj.coins
    if c495 < 29: continue
    for r in range(496, 643): g.step_game(base_l22[r])
    c642 = sj.coins
    if c642 < 37: continue
    for r in range(643, 1360): g.step_game(base_l22[r])
    if sj.level == 22 and sj.area == 2:
        if sj.coins >= 92:
            print(f"  *** JACKPOT >=92c!! coins={sj.coins} extra_hub={extra:+d}f (total delta={12+extra:+d}f!!) c495={c495} c642={c642} rng_a1={rng_a1:#06x} ***")
            winners_92.append((extra, sj.coins, rng_a1, [(p.button, p.stick_x, p.stick_y) for p in used]))
        elif sj.coins >= 87:
            winners_87.append((extra, sj.coins, rng_a1, [(p.button, p.stick_x, p.stick_y) for p in used]))
print(f"Filtered {len(rng_to_hub)} unique RNGs in {time.time()-t1:.1f}s: >=92c={len(winners_92)}, >=87c={len(winners_87)}")
if winners_92:
    winners_92.sort(key=lambda x: (x[0], -x[1]))
    json.dump({"extra": winners_92[0][0], "coins": winners_92[0][1], "rng_a1": winners_92[0][2], "hub_pads": winners_92[0][3]},
              open(f"{ROOT}/tools/old_star_opt/scout-4/v053_jackpot_92_hub.json", "w"))
    print("SAVED v053_jackpot_92_hub.json!! Best:", winners_92[0][:3])
elif winners_87:
    winners_87.sort(key=lambda x: (x[0], -x[1]))
    json.dump({"extra": winners_87[0][0], "coins": winners_87[0][1], "rng_a1": winners_87[0][2], "hub_pads": winners_87[0][3]},
              open(f"{ROOT}/tools/old_star_opt/scout-4/v053_best_87_hub.json", "w"))
    print("Saved v053_best_87_hub.json! Best:", winners_87[0][:3])
