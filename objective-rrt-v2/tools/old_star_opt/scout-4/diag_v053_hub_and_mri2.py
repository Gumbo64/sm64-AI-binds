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
    if (s0 & 1) == 0:
        r = 0 if s1 == 0xaa55 else (s1 ^ 0x1ff4)
    else:
        r = s1 ^ 0x8180
    return r & 0xffff

seq = []
seen = {}
r = 0
while r not in seen:
    seen[r] = len(seq)
    seq.append(r)
    r = lfsr_next(r)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)

def get_rng():
    return ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
def set_rng(v):
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = v
def get_obj_u32(idx, off):
    return ctypes.c_uint32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + off).value
def get_obj_f32(idx, off):
    return ctypes.c_float.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + off).value

for i in range(94526):
    g.step_game(p53[i])
st_94526 = jp_gen.copy(g)
for i in range(94526, JP_L22A1):
    g.step_game(p53[i])
st_entry = jp_gen.copy(g)
rng0 = get_rng()
idx0 = seen[rng0]

# PART A: Inspect Mr. I #2 Blue Coin on off = -10, -6, +3 AND test A-drop / steer on r=1050..1095!
print("=== PART A: Inspect Mr. I #2 Blue Coin on off = -10, -6, +3 ===")
for off in (-10, -6, 3):
    rr = seq[(idx0 + off) % len(seq)]
    jp_gen.copy_to(st_entry, g); sj.refresh_base()
    set_rng(rr)
    for t in range(1050):
        g.step_game(base_l22[t])
    st1050 = jp_gen.copy(g)
    # Run base_l22 to 1105 and find Mr. I #2 blue coin (nearby (6672, y, -3067) with active flags != 0)
    bc_idx = -1
    for t in range(1050, 1105):
        g.step_game(base_l22[t])
        if t in (1085, 1088, 1090, 1092, 1094, 1096, 1098):
            if bc_idx == -1:
                for idx in range(240):
                    af = ctypes.c_int16.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x74).value
                    if af == 0: continue
                    x = get_obj_f32(idx, 0xa0); y = get_obj_f32(idx, 0xa4); z = get_obj_f32(idx, 0xa8)
                    if abs(x - 6672) < 400 and abs(z - (-3067)) < 400 and y > 100:
                        beh = get_obj_u32(idx, 0x20c)
                        if idx != 28:
                            print(f"  off={off:+d} r={t} obj[{idx}] beh=0x{beh:x} pos=({x:.1f},{y:.1f},{z:.1f}) mario=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) c={sj.coins}")
                            if bc_idx == -1 and abs(x - 6672) < 350:
                                bc_idx = idx
            else:
                af = ctypes.c_int16.from_address(sj.base + jp_core.JP["gObjectPool"] + bc_idx * 0x260 + 0x74).value
                x = get_obj_f32(bc_idx, 0xa0); y = get_obj_f32(bc_idx, 0xa4); z = get_obj_f32(bc_idx, 0xa8)
                d = math.hypot(x - sj.pos[0], z - sj.pos[2])
                print(f"  off={off:+d} r={t} bc[{bc_idx}] af={af} pos=({x:.1f},{y:.1f},{z:.1f}) mario=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) dXZ={d:.1f} dy={y-sj.pos[1]:.1f} c={sj.coins}")

    # Quick test: try dropping A on combinations in 1055..1075 AND test steering toward bc on 1080..1098!
    hits = []
    # 1) exact known A-drop 1058, 1064, 1065
    jp_gen.copy_to(st1050, g); sj.refresh_base()
    for t in range(1050, 1110):
        p = base_l22[t]
        if t in (1058, 1064, 1065): p = GamePad(p.button & ~0x8000, p.stick_x, p.stick_y)
        g.step_game(p)
        if sj.coins >= 76:
            hits.append(("known_adrop", t, sj.coins, sj.pos))
            break
    # 2) test single & range A-drops in 1055..1075 (fast!)
    for a0 in range(1055, 1072):
        for a1 in range(a0, min(a0 + 6, 1073)):
            jp_gen.copy_to(st1050, g); sj.refresh_base()
            for t in range(1050, 1105):
                p = base_l22[t]
                if a0 <= t <= a1: p = GamePad(p.button & ~0x8000, p.stick_x, p.stick_y)
                g.step_game(p)
                if sj.coins >= 76:
                    hits.append((f"drop_{a0}_{a1}", t, sj.coins, tuple(round(v,1) for v in sj.pos)))
                    break
            if len(hits) >= 5: break
        if len(hits) >= 5: break
    # 3) test slight yaw steer on r=1080..1098 (with or without A at 1085..1092)
    for sx in (-127, -60, 0, 60, 127):
        for sy in (-127, -60, 0, 60, 127):
            for t_start in (1078, 1084):
                jp_gen.copy_to(st1050, g); sj.refresh_base()
                for t in range(1050, 1105):
                    p = base_l22[t]
                    if t_start <= t <= 1098:
                        p = GamePad(p.button, sx, sy)
                    g.step_game(p)
                    if sj.coins >= 76:
                        hits.append((f"steer_{t_start}_{sx}_{sy}", t, sj.coins, tuple(round(v,1) for v in sj.pos)))
                        break
    print(f"  off={off:+d} hits (c>=76): {hits[:8]}")

# PART B: Search L6A3 (f=94526..) for painting entries reaching off in (-10, -6, 3) within extra <= +8f!
print("\n=== PART B: L6A3 search for off in (-10, -6, 3) ===")
# What actions from f=94526 can advance RNG by +0..+32 before diving/jumping into the painting at z=-3974?
# Note: p53 enters warp (act=0x1300) at f=94537 (11 frames from 94526!) and loads L22A1 at f=94659 (+122f after warp trigger).
# Wait: does the painting warp animation call any RNG? Let's check!
# At f=94537, rng=0xc201; at f=94659, rng=0xf4c4.
d_warp = (seen[rng0] - seen[0xc201]) % len(seq)
print(f"dLFSR during painting warp+star select (94537 -> 94659): +{d_warp}")
# So we want rng at warp trigger (act=0x1300) to be at LFSR(0xc201) + off!
idx_warp0 = seen[0xc201]
targets = {seq[(idx_warp0 + off) % len(seq)]: off for off in (-10, -6, 3)}
print("Target warp RNGs:", {f"0x{k:04x}": v for k, v in targets.items()})

# Notice f=94526 has rng=0xd48e which is idx_warp0 - 16!
print(f"f=94526 rng=0xd48e is idx_warp0 {(seen[0xd48e] - idx_warp0):+d}!")
# So relative to f=94526 (rng=0xd48e):
#   off = -10 needs +6 LFSR steps total before entering painting!
#   off = -6  needs +10 LFSR steps total before entering painting!
#   off = +3  needs +19 LFSR steps total before entering painting!
# Let's test what buttons/sticks from f=94526 give +1, +2, +3, +4 LFSR per frame and reach the painting (act=0x1300)!
found_hub = []
# Try combinations: 0..6 frames of (walk/crouch/jump/punch/idle) then dive/jump toward painting!
# First check dLFSR of single actions from st_94526
for name, pad in [
    ("idle", (0,0,0)),
    ("walk_slow", (0,-10,20)),
    ("walk_med", (0,-33,70)),
    ("walk_fast", (0,-60,110)),
    ("A_jump", (0x8000,-33,70)),
    ("B_dive", (0x4000,-33,70)),
    ("Z_crouch", (0x2000,-33,70)),
    ("Z_only", (0x2000,0,0)),
    ("A_only", (0x8000,0,0)),
    ("B_only", (0x4000,0,0)),
]:
    jp_gen.copy_to(st_94526, g); sj.refresh_base()
    r0 = get_rng()
    dr_seq = []
    for k in range(5):
        g.step_game(GamePad(*pad))
        r1 = get_rng()
        dr_seq.append((seen[r1] - seen[r0]) % len(seq))
    print(f"  action {name:10s}: cum_dLFSR={dr_seq} act=0x{sj.action:x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
