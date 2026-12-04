import os, sys, math, ctypes, json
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

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 495):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st495 = jp_gen.copy(g)

# 1. Check r=495..515 (y=307 platform) and r=980..1088 (ground/lava frames!)
print("=== r=980..1088 GROUND/LAVA & JUMP FRAMES ===")
for r in range(495, 1089):
    g.step_game(base_l22[r])
    if r == 980: st980 = jp_gen.copy(g)
    if r >= 980 and ((sj.action & 0xfff) == 0x446 or (base_l22[r].button & 0x8000)):
        print(f"  r={r:4d}: y={sj.pos[1]:5.1f} act={sj.action:#10x} fv={sj.fvel:4.1f} btn={base_l22[r].button:#x}")

# 2. Check inserting a 1-frame A tap on ground/lava at r=980..1085 (how many unique rng@1078 + any direct +5 BC grab?!)
print("\n=== TEST 1-FRAME & 2-FRAME A-HOPS ON GROUND/LAVA IN r=980..1085 ===")
seen = set(); hits = []
for ra in range(980, 1075):
    for dur in [1, 2, 3]:
        jp_gen.copy_to(st980, g); sj.refresh_base()
        for r in range(980, 1096):
            o = base_l22[r]
            if ra <= r < ra + dur:
                b = o.button | 0x8000
                g.step_game(GamePad(b, o.stick_x, o.stick_y))
            else: g.step_game(o)
            if r == 1078:
                seen.add(ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value)
        if sj.coins >= 75:
            hits.append((ra, dur, sj.coins, tuple(round(v,1) for v in sj.pos), hex(sj.action)))
print(f"Unique rng@1078 from 1-3f A-hops in r=980..1074: {len(seen)}, >=75c hits: {len(hits)}")
for h in hits[:10]: print(" ", h)

# 3. Also test 1-3f A-hops in r=496..514 (y=307 platform!) — check c642 >= 37 AND dp at r=580!
print("\n=== TEST 1-3f A-HOPS ON y=307 PLATFORM (r=496..514) ===")
seen632 = set(); hits37 = []
for ra in range(496, 515):
    for dur in [1, 2, 3]:
        jp_gen.copy_to(st495, g); sj.refresh_base()
        for r in range(495, 643):
            o = base_l22[r]
            if ra <= r < ra + dur:
                g.step_game(GamePad(o.button | 0x8000, o.stick_x, o.stick_y))
            else: g.step_game(o)
            if r == 632:
                seen632.add(ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value)
        if sj.coins >= 37 and (sj.action & 0xfff) in (0x446, 0x89a):
            hits37.append((ra, dur, sj.coins, tuple(round(v,1) for v in sj.pos)))
print(f"Unique rng@632 from 1-3f A-hops on r=496..514: {len(seen632)}, c642>=37 hits: {len(hits37)}")
for h in hits37[:10]: print(" ", h)
