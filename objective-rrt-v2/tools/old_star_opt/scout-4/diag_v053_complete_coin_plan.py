import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_e0.json"))
JP_L22A1 = 94659; US_L22A1 = 66235; US_L22A2 = 67595; US_EXIT = 68179
S1_L22A2 = 96391; S1_EXIT = 96988

jp_l22 = []
for r in range(1360):
    if 264 <= r <= 382:
        b, sx, sy = lk["pads"][r - 264]
        jp_l22.append(GamePad(b, sx, sy))
    elif r == 731:
        o = pus[US_L22A1 + r]
        jp_l22.append(GamePad(o.button, o.stick_x + 1, o.stick_y))
    else:
        jp_l22.append(pus[US_L22A1 + r])

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1): g.step_game(p53[i])
st_a1 = jp_gen.copy(g)

# 1. Trace L22A1 and dump ALL objects with coins / red coins / bullies / Mr.I near r=1270..1358 AND full run
pool_off = jp_core.JP["gObjectPool"]
path_pos = []
for r in range(1360):
    g.step_game(jp_l22[r])
    path_pos.append((r, sj.pos, sj.coins, sj.action))
    if r == 1358:
        st_pre_volc = jp_gen.copy(g)
st_a2 = jp_gen.copy(g)
print(f"After +0f L22A1: L{sj.level}A{sj.area} coins={sj.coins} stars={sj.stars} pos={tuple(round(v,1) for v in sj.pos)}")

# 2. Test L22A2 replay (with coins forced to 92 at A2 entry) for BOTH US pads (584f) and scout-1 pads (597f)!
def test_a2(name, pads, n_seeds=10):
    seeds = [0x0000, 0x1234, 0x5678, 0x9abc, 0xdef0, 0x4242, 0xdead, 0xbeef, 0x7fff, 0xffff][:n_seeds]
    ok = 0; results = []
    for si, s in enumerate([None] + seeds):
        jp_gen.copy_to(st_a2, g); sj.refresh_base()
        # Force coins = 92 just to test L22A2 geometry & replay!
        ctypes.c_int16.from_address(sj.base + jp_core.JP["gMarioStates"] + 0xa8).value = 92
        if s is not None:
            ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = s
        f100 = None; fs5 = None; fexit = None
        for k, p in enumerate(pads):
            g.step_game(p)
            if f100 is None and sj.stars >= 57: f100 = k + 1
            if fs5 is None and sj.stars >= 58: fs5 = k + 1
            if fexit is None and sj.level == 6:
                fexit = k + 1
                break
        if si == 0:
            print(f"  [{name}] nominal (len={len(pads)}): f100={f100} fs5={fs5} fexit={fexit} L{sj.level}A{sj.area} stars={sj.stars} coins={sj.coins} act={sj.action:#x} pos={tuple(round(v,1) for v in sj.pos)}")
        else:
            good = (sj.level == 6 and sj.stars == 58)
            if good: ok += 1
            results.append((f"{s:#06x}", fexit, sj.stars, sj.coins))
    print(f"  [{name}] RNG invariance: {ok}/{n_seeds}  sample={results[:4]}")

print("\n=== TEST L22A2 VOLCANO REPLAY FROM OUR +0f ENTRY (coins=92) ===")
test_a2("US 584f", pus[US_L22A2:US_EXIT + 20])
test_a2("S1 597f", p53[S1_L22A2:S1_EXIT + 20])

# 3. Inspect ALL remaining active objects at r=1358 (right before Volcano entry!) — find ALL uncollected coins, coin formations, red coins, bullies, boxes!
jp_gen.copy_to(st_pre_volc, g); sj.refresh_base()
pool = sj.base + pool_off
print("\n=== ALL ACTIVE COIN / RED COIN / BULLY / BOX / FORMATION OBJECTS AT r=1358 ===")
objs = []
for i in range(240):
    o = pool + i * 0x260
    if not ctypes.c_uint16.from_address(o + 0x74).value: continue
    ox = ctypes.c_float.from_address(o + 0xa0).value
    oy = ctypes.c_float.from_address(o + 0xa4).value
    oz = ctypes.c_float.from_address(o + 0xa8).value
    itype = ctypes.c_uint32.from_address(o + 0x130).value
    bhv = ctypes.c_uint32.from_address(o + 0x20c).value
    bp = ctypes.c_uint32.from_address(o + 0x144).value
    # Min dist to Mario over r=1270..1358 and over r=0..1358
    d_late = min((math.sqrt((ox-p[0])**2 + (oz-p[2])**2), r) for r, p, _, _ in path_pos[1270:1359])
    d_all  = min((math.sqrt((ox-p[0])**2 + (oz-p[2])**2), r) for r, p, _, _ in path_pos[:1359])
    d_volc = math.sqrt(ox**2 + oz**2)
    # Include coins (itype & 0x10), bullies (itype & 0x2000), boxes/spawners (near path or volcano)
    if (itype & 0x10) or (itype & 0x2000) or d_late[0] < 1600 or d_volc < 1600:
        objs.append((d_late[0], d_all[0], d_all[1], i, itype, bhv, bp, (round(ox), round(oy), round(oz))))
objs.sort()
for dl, da, ra, i, it, bhv, bp, pos in objs[:45]:
    tag = "COIN" if (it & 0x10) else ("BULLY" if (it & 0x2000) else f"it={it:#x}")
    print(f"  d_late={dl:6.0f} d_all={da:6.0f}@r={ra:4d} obj[{i:3d}] {tag:10s} bhv={bhv:#010x} bp={bp:#010x} pos={pos}")

# 4. Also trace Mr. I #1 (obj[69]) at r=264..340 on JP vs US!
print("\n=== MR. I #1 (near -3199, 307, 3456) JP vs US ===")
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1): gu.step_game(pus[i])
jp_gen.copy_to(st_a1, g); sj.refresh_base()

def find_mri1(base, po):
    pl = base + po
    for i in range(240):
        o = pl + i * 0x260
        if not ctypes.c_uint16.from_address(o + 0x74).value: continue
        ox = ctypes.c_float.from_address(o + 0xa0).value
        oz = ctypes.c_float.from_address(o + 0xa8).value
        if abs(ox + 3199) < 80 and abs(oz - 3456) < 80:
            act = ctypes.c_int32.from_address(o + 0x14c).value
            f100 = ctypes.c_int32.from_address(o + 0x100).value # oMrIUnk100 (spin counter!)
            f104 = ctypes.c_int32.from_address(o + 0x104).value
            f108 = ctypes.c_int32.from_address(o + 0x108).value
            yaw = ctypes.c_int32.from_address(o + 0xd4).value
            return (i, act, f100, f104, f108, yaw)
    return None

for r in range(345):
    g.step_game(jp_l22[r]); gu.step_game(pus[US_L22A1 + r])
    if r in (265, 280, 290, 300, 310, 320, 330, 336, 340):
        mj = find_mri1(sj.base, jp_core.JP["gObjectPool"])
        mu = find_mri1(su.base, jp_core.US["gObjectPool"])
        dj = math.hypot(sj.pos[0] + 3199, sj.pos[2] - 3456)
        du = math.hypot(su.pos[0] + 3199, su.pos[2] - 3456)
        print(f"  r={r:3d}: JP d={dj:5.0f} mri={mj} | US d={du:5.0f} mri={mu}")
