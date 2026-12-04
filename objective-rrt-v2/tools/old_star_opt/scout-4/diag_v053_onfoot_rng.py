import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
l2v = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_link2_92c_VOLCANO.json"))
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

for i in range(JP_L22A1 + 190):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 37: st38 = jp_gen.copy(g)
    elif r == 77: t77 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_rng())
    elif r == 189: t189 = (sj.pos, sj.yaw, sj.fvel, sj.action, get_rng())

idx77_0 = seen[t77[4]]
idx189_0 = seen[t189[4]]

# 1) Check per-frame dLFSR on r=38..189!
print("=== Per-frame dLFSR on r=38..78 (non-mod-4 highlighted!) ===")
jp_gen.copy_to(st38, g); sj.refresh_base()
rp = get_rng()
for r in range(38, 190):
    g.step_game(base_l22[r])
    rc = get_rng()
    dr = (seen[rc] - seen[rp]) % len(seq)
    if dr % 4 != 0 or r in (38, 39, 40, 41, 42, 62, 64, 67, 72, 77, 144, 161, 170, 173, 189):
        print(f"  r={r:3d}: act=0x{sj.action:8x} dLFSR={dr:3d} (mod4={dr%4}) pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f}")
    rp = rc

# 2) Test single-frame tweaks on r=38..188 (toggle B/Z/A or zero stick on 1 frame) to see which give dd189 % 4 != 0 AND small dp189!
print("\n=== Single-frame tweaks on r=38..188 -> dd189 & dp189 ===")
hits = []
for r0 in range(38, 185):
    for kind in ("no_btn", "tog_B", "tog_Z", "tog_A", "zero_s"):
        jp_gen.copy_to(st38, g); sj.refresh_base()
        for r in range(38, 190):
            p = base_l22[r]
            if r == r0:
                if kind == "no_btn": p = GamePad(0, p.stick_x, p.stick_y)
                elif kind == "tog_B": p = GamePad(p.button ^ 0x4000, p.stick_x, p.stick_y)
                elif kind == "tog_Z": p = GamePad(p.button ^ 0x2000, p.stick_x, p.stick_y)
                elif kind == "tog_A": p = GamePad(p.button ^ 0x8000, p.stick_x, p.stick_y)
                elif kind == "zero_s": p = GamePad(p.button, 0, 0)
            g.step_game(p)
        dp = math.dist(sj.pos, t189[0])
        dd = (seen[get_rng()] - idx189_0) % len(seq)
        if dd > 30000: dd -= len(seq)
        if dd != 0 and dp < 80.0 and sj.action == t189[3]:
            hits.append((dp, dd, r0, kind, abs(sj.fvel - t189[2])))
hits.sort(key=lambda x: (0 if x[1] % 4 in (2, 3) else 1, x[0]))
print(f"Found {len(hits)} hits (dp189 < 80u, same_act, dd != 0)! Top 15:")
for h in hits[:15]:
    print(f"  r={h[2]:3d} {h[3]:6s}: dp189={h[0]:5.2f} dfv={h[4]:.3f} dd189={h[1]:+4d} (mod4={h[1]%4})")
