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
def set_rng(v): ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = v
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value

# Run to JP_L22A1 and st189 and st263
for i in range(JP_L22A1): g.step_game(p53[i])
st0 = jp_gen.copy(g)
rng0 = get_rng(); idx0 = seen[rng0]
for r in range(264):
    g.step_game(base_l22[r])
    if r == 188: st189 = jp_gen.copy(g); rng189_0 = get_rng()
    elif r == 263:
        st263 = jp_gen.copy(g)
        t263_pos = sj.pos; t263_yaw = sj.yaw; t263_fv = sj.fvel; t263_act = sj.action; rng263_0 = get_rng()

# 1) Measure exact LFSR shift d_lfsr(jump_combo) on r=189..263 (Wait: does r=0..188 only shift rng by a constant LFSR offset?! Let's check!)
# First check if r=0..188 shifts LFSR by a constant regardless of rng0!
d0_189 = (seen[rng189_0] - idx0) % len(seq)
jp_gen.copy_to(st0, g); sj.refresh_base()
set_rng(seq[(idx0 + 12) % len(seq)])
for r in range(189): g.step_game(base_l22[r])
d0_189_test = (seen[get_rng()] - (idx0 + 12)) % len(seq)
print(f"LFSR shift 0->189: base={d0_189}, +12_test={d0_189_test} (CONSTANT? {d0_189 == d0_189_test})")

# Collect ALL jump combos on r=189..263 with same_act & dp < 200u, recording their LFSR delta from rng189_0!
# Include optional mini-hop on r=190..208 too!
combos = {}
for j0 in [None, 190, 192, 194, 196]:
    for j1_s in range(209, 219):
        for j1_l in (1, 6, 14, 24, 28):
            for j2_s in range(238, 250):
                for j2_l in (1, 4, 8):
                    if j2_s < j1_s + j1_l + 1: continue
                    jp_gen.copy_to(st189, g); sj.refresh_base()
                    for r in range(189, 264):
                        p = base_l22[r]
                        b = p.button & ~0x8000
                        if (j0 is not None and r == j0) or (j1_s <= r < j1_s + j1_l) or (j2_s <= r < j2_s + j2_l):
                            b |= 0x8000
                        g.step_game(GamePad(b, p.stick_x, p.stick_y))
                    dp = math.dist(sj.pos, t263_pos)
                    if sj.action == t263_act and dp < 180:
                        dlfsr = (seen[get_rng()] - seen[rng189_0]) % len(seq)
                        if dlfsr not in combos or dp < combos[dlfsr][0]:
                            combos[dlfsr] = (dp, abs(sj.fvel - t263_fv), j0, j1_s, j1_l, j2_s, j2_l)

print(f"Found {len(combos)} unique LFSR deltas from r=189..263 (dp<180u, same_act)!")
for dl, info in sorted(combos.items(), key=lambda kv: kv[1][0])[:10]:
    print(f"  dlfsr={dl:4d} (mod4={dl%4}) dp={info[0]:5.1f} dfv={info[1]:.2f} j={info[2:]}")

# Now cross ALL L6A3 walk offsets off in range(-16, 65, 4) (21 values, extra_hub = -4..+16f!) x ALL combos!
print(f"\nScanning {21 * len(combos)} (L6A3_off x r189_combo) pairs for DIRECT 92c JACKPOTS!")
tested = set()
jackpots = []
for hub_off in range(-16, 65, 4):
    extra_hub = (hub_off + 16) // 4 - 4  # p53 has 4 walk frames -> hub_off=0 -> extra_hub=0
    idx_189 = (idx0 + hub_off + d0_189) % len(seq)
    for dl, info in sorted(combos.items(), key=lambda kv: kv[1][0]):
        idx_263 = (idx_189 + dl) % len(seq)
        rr = seq[idx_263]
        if rr in tested: continue
        tested.add(rr)
        jp_gen.copy_to(st263, g); sj.refresh_base()
        set_rng(rr)
        c495 = c642 = 0; mri2 = -1
        for r in range(264, 1360):
            g.step_game(base_l22[r])
            if r == 495: c495 = sj.coins
            elif r == 642: c642 = sj.coins
            elif r == 978: mri2 = get_obj_act(28)
        if sj.coins >= 92 and sj.level == 22 and sj.area == 2:
            jackpots.append((extra_hub, hub_off, dl, rr, info, c495, c642, mri2, sj.coins))
            print(f"  *** JACKPOT 92c!! extra_hub={extra_hub:+2d}f (hub_off={hub_off:+3d}) dl={dl:4d} rng263=0x{rr:04x} dp263={info[0]:5.1f} dfv={info[1]:.2f} j={info[2:]} -> c495={c495} c642={c642} mri2={mri2} c1359={sj.coins} ***")
print(f"Tested {len(tested)} unique rng@263 -> Found {len(jackpots)} DIRECT 92c JACKPOTS!")
