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

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
TGT = 1170
for i in range(US_L22A1 + TGT + 1): gu.step_game(pus[i])
t_pos = su.pos; t_yaw = su.yaw; t_fv = su.fvel; t_act = su.action
t_lak = ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 1070):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st1070 = jp_gen.copy(g)
c1069 = sj.coins

# Print US r=1082..1091 exact stick & yaw to see how US turned north!
for r in range(1070, 1092):
    o = base_l22[r]; g.step_game(o)
    if r >= 1081:
        print(f"US r={r}: pos=({sj.pos[0]:6.1f},{sj.pos[1]:5.1f},{sj.pos[2]:7.1f}) yaw={sj.yaw:6d} fv={sj.fvel:4.1f} btn={o.button:#x} st=({o.stick_x:4d},{o.stick_y:4d})")

# Now scan delaying the turn at r=1085 (keep going east for k=1..5 frames, THEN turn north with (-111,-116), THEN jump at rj!)
# AND check Mario's position at r=1112 (when US lands on lava at (6604, 0, -1587), yaw=689, fv=64)!
print("\n=== SCAN CLEAN NORTHBOUND JUMP THROUGH bc88 (6672, 535, -3067) ===")
hits = []
for k_east in range(1, 6):
    for k_north in range(1, 5):
        rj = 1085 + k_east + k_north
        if rj > 1094: continue
        jp_gen.copy_to(st1070, g); sj.refresh_base()
        got_bc = False; r_got = None
        for r in range(1070, 1118):
            o = base_l22[r]
            b = o.button & ~0x8000
            if rj <= r <= rj + 4: b |= 0x8000
            if 1085 <= r < 1085 + k_east:
                sx, sy = 118, -16 # keep going east
            elif 1085 + k_east <= r < rj:
                sx, sy = -111, -116 # turn north
            else:
                sx, sy = o.stick_x, o.stick_y
            g.step_game(GamePad(b, sx, sy))
            if not got_bc and sj.coins >= c1069 + 5:
                got_bc = True; r_got = r
            if r == 1112:
                st_1112 = (sj.pos, sj.yaw, sj.fvel, sj.action)
        if got_bc:
            p1112 = st_1112[0]
            d1112 = math.hypot(p1112[0] - 6604.6, p1112[2] + 1587.4)
            print(f"  k_east={k_east} k_north={k_north} rj={rj}: GOT BC@r={r_got}! @1112 pos=({p1112[0]:6.1f},{p1112[1]:5.1f},{p1112[2]:7.1f}) d1112={d1112:5.1f} yaw={st_1112[1]:6d} fv={st_1112[2]:4.1f}")
            hits.append((d1112, k_east, k_north, rj))
hits.sort()
print("Top 5 closest to US[1112]:", hits[:5])
