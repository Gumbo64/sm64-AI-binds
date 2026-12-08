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

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 625):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st625 = jp_gen.copy(g)

# === PART 1: Inspect r=628..642 (buttons, action, coins) and find a +0f way to get c642 >= 37 (+1..+2 coins from obj[76]!) ===
print("=== BASE r=628..642 ===")
for r in range(625, 643):
    o = base_l22[r]; g.step_game(o)
    if r >= 628:
        print(f"  r={r}: c={sj.coins:2d} act={sj.action:#x} y={sj.pos[1]:5.1f} btn={o.button:#x} st=({o.stick_x:4d},{o.stick_y:4d})")

# Test shifting jump at r=633..638 by ±1..2f or nudging stick on r=625..637 for c642 >= 37!
print("\n=== TEST GETTING c642 >= 37 (obj[76] 5-coin box) ===")
box_hits = []
for dj in [-2, -1, 0, 1, 2]:
    for sx_b in [-80, -40, 0, 40, 80]:
        for sy_b in [-80, -40, 0, 40, 80]:
            jp_gen.copy_to(st625, g); sj.refresh_base()
            for r in range(625, 645):
                o = base_l22[r]
                b = o.button & ~0x8000
                # Shift A button by dj
                src_r = r - dj
                if 625 <= src_r < 645 and (base_l22[src_r].button & 0x8000): b |= 0x8000
                if 631 <= r <= 637:
                    sx = max(-128, min(127, o.stick_x + sx_b))
                    sy = max(-128, min(127, o.stick_y + sy_b))
                else:
                    sx, sy = o.stick_x, o.stick_y
                g.step_game(GamePad(b, sx, sy))
            if sj.coins >= 37 and (sj.action & 0xfff) in (0x446, 0x89a):
                box_hits.append((sj.coins, dj, sx_b, sy_b, tuple(round(v,1) for v in sj.pos), hex(sj.action)))
box_hits.sort(reverse=True)
print(f"Found {len(box_hits)} hits with c644 >= 37! Top 10:")
for h in box_hits[:10]: print(" ", h)

# === PART 2: Test Patch E (r=1070..1170+extra -> lock US[1170]) with extra in [2, 4, 6, 8, 10, 12] ===
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
TGT = 1170
for i in range(US_L22A1 + TGT + 1): gu.step_game(pus[i])
t_pos = su.pos; t_yaw = su.yaw; t_fv = su.fvel; t_act = su.action
t_lak = ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value

jp_gen.copy_to(st625, g); sj.refresh_base()
for r in range(625, 1070): g.step_game(base_l22[r])
st1070 = jp_gen.copy(g)
c1069 = sj.coins

print(f"\n=== TEST PATCH E WITH EXTRA FRAMES (+4, +8, +12) TO LOCK US[1170] AFTER GRABBING bc88 ===")
# Check where US[1170] is and what simple steering from r=1086 (bc88 grab!) gives at r=1170+extra!
# Wait: on rj=1086, Mario landed at r=1109 pos=(7140, 0, -2205) yaw=6833 fv=52.2.
# From (7140, 0, -2205) to (7355, 307, 1683) is dx=+215, dz=+3888 (dist=3894u!).
# At 64 u/f, 3894u takes 61 frames! From r=1109 + 61 = r=1170 -> LITERALLY +0f IF WE JUST GO STRAIGHT NORTH (NOT EAST TO x=7935)!!
# Let's check why task-2128 went to x=7935! Because after r=1109, base_l22 had stick=(120, -88) which steered EAST!
# Let's test steering straight toward (7355, 1683) after r=1108 using a simple closed-loop yaw controller!
for extra in [0, 4, 8, 12]:
    jp_gen.copy_to(st1070, g); sj.refresh_base()
    # Find camera yaw? No, even simpler: test constant stick angles on r=1108..1170+extra!
    best_ang = None
    for ang_deg in range(0, 360, 15):
        rad = ang_deg * math.pi / 180.0
        sx0 = int(round(127 * math.cos(rad))); sy0 = int(round(127 * math.sin(rad)))
        jp_gen.copy_to(st1070, g); sj.refresh_base()
        for r in range(1070, TGT + extra + 1):
            o = base_l22[min(r, 1359)]
            b = o.button & ~0x8000
            if 1086 <= r <= 1090: b |= 0x8000
            # Jump onto the y=307 platform around 14 frames before target!
            if (TGT + extra - 22) <= r <= (TGT + extra - 16): b |= 0x8000
            if r >= 1106:
                sx, sy = sx0, sy0
            else:
                sx, sy = o.stick_x, o.stick_y
            g.step_game(GamePad(b, sx, sy))
        p = sj.pos
        dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
        if sj.coins >= c1069 + 5 and (best_ang is None or dp < best_ang[0]):
            best_ang = (dp, ang_deg, tuple(round(v,1) for v in p), sj.yaw, round(sj.fvel,1), hex(sj.action))
    print(f"  extra=+{extra:2d}f: best const-stick -> {best_ang}")
