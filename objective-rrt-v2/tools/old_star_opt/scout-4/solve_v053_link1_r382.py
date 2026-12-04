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

def s16diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d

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
def get_obj_act(idx): return ctypes.c_int32.from_address(sj.base + jp_core.JP["gObjectPool"] + idx * 0x260 + 0x14c).value
def get_lak(): return ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
def get_obj_pos(idx):
    b = sj.base + jp_core.JP["gObjectPool"] + idx * 0x260
    return (ctypes.c_float.from_address(b + 0xa0).value,
            ctypes.c_float.from_address(b + 0xa4).value,
            ctypes.c_float.from_address(b + 0xa8).value)

# Get st189 and target JP[382]
for i in range(JP_L22A1 + 383):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
    r = i - JP_L22A1
    if r == 188: st189 = jp_gen.copy(g); rng189_0 = get_rng()
    elif r == 382:
        t382_pos = sj.pos; t382_yaw = sj.yaw; t382_fv = sj.fvel; t382_act = sj.action; t382_c = sj.coins; t382_lak = get_lak(); rng382_0 = get_rng()

print(f"Target JP[382]: c={t382_c} act=0x{t382_act:x} pos={t382_pos} yaw={t382_yaw} fv={t382_fv:.4f} lak={t382_lak} rng382_0=0x{rng382_0:04x}")

# Try (1) j=(218, 6, 241, 4) (extra_walk=0, dd=-10!) and (2) j=(216, 10, 237, 1) (extra_walk=+6, dd=-34!)
for label, ew, j1_s, j1_l, j2_s, j2_l in [
    ("ZERO_HUB_dd-10", 0, 218, 6, 241, 4),
    ("HUB+6_dd-34",    6, 216, 10, 237, 1),
]:
    print(f"\n=== TRYING {label}: ew={ew:+d}f j=({j1_s}+{j1_l}, {j2_s}+{j2_l}) ===")
    # Build st264 from st189 with simulated hub_off = 4*ew!
    jp_gen.copy_to(st189, g); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value = seq[(seen[rng189_0] + 4 * ew) % len(seq)]
    pads_189 = []
    for r in range(189, 264):
        p = base_l22[r]
        b = p.button & ~0x8000
        if (j1_s <= r < j1_s + j1_l) or (j2_s <= r < j2_s + j2_l): b |= 0x8000
        pads_189.append([b, p.stick_x, p.stick_y])
        g.step_game(GamePad(b, p.stick_x, p.stick_y))
    st264 = jp_gen.copy(g)
    print(f"  At r=263: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} rng=0x{get_rng():04x}")

    # Polish r=264..382 (len 119) starting from lk["pads"] to lock JP[382] + mri1==3 + c>=t382_c!
    # Also check smooth hinge distance to Red Coin #2 obj[5] if c < t382_c!
    pads_264 = [list(x) for x in lk["pads"]]
    N = len(pads_264)

    def eval382(ps):
        jp_gen.copy_to(st264, g); sj.refresh_base()
        min_d_rc2 = 1e9
        for idx, (b, sx, sy) in enumerate(ps):
            g.step_game(GamePad(b, sx, sy))
            if 100 <= idx <= 118:
                rcp = get_obj_pos(5)
                d = math.dist(sj.pos, rcp)
                if d < min_d_rc2: min_d_rc2 = d
        dp = math.dist(sj.pos, t382_pos)
        dy = abs(s16diff(sj.yaw, t382_yaw))
        dfv = abs(sj.fvel - t382_fv)
        dlak = abs(s16diff(get_lak(), t382_lak))
        mri1 = get_obj_act(69)
        pen = 0.0
        if sj.action != t382_act: pen += 5000.0
        if mri1 != 3: pen += 2000.0
        if sj.coins < t382_c:
            pen += 200.0 * (t382_c - sj.coins) + max(0.0, min_d_rc2 - 80.0) * 5.0
        return pen + dp + 0.1 * dy + 30.0 * dfv + 0.05 * dlak, dp, dy, dfv, dlak, sj.coins, mri1, get_rng()

    best = eval382(pads_264)
    print(f"  Init382: dp={best[1]:.2f} dy={best[2]} dfv={best[3]:.3f} c={best[5]} mri1={best[6]} rng=0x{best[7]:04x}")
    for step in (64, 32, 16, 8, 4, 2, 1):
        for _ in range(3):
            imp = False
            for i in range(N):
                for ch in (1, 2):
                    orig = pads_264[i][ch]
                    for d in (step, -step):
                        nv = max(-127, min(127, orig + d))
                        if nv == orig: continue
                        pads_264[i][ch] = nv
                        res = eval382(pads_264)
                        if res[0] < best[0] - 1e-6:
                            best = res; orig = nv; imp = True
                        else:
                            pads_264[i][ch] = orig
            if not imp: break
        print(f"    step={step:2d}: dp={best[1]:.5f} dy={best[2]} dfv={best[3]:.5f} c={best[5]} mri1={best[6]} rng=0x{best[7]:04x}")

    # Verify full rollout 264..1359!
    jp_gen.copy_to(st264, g); sj.refresh_base()
    for r in range(264, 1360):
        if r <= 382:
            b, sx, sy = pads_264[r - 264]
            g.step_game(GamePad(b, sx, sy))
        else:
            g.step_game(base_l22[r])
        if r in (382, 495, 642, 708, 978, 1090, 1185, 1359):
            print(f"    FULL r={r:4d}: L{sj.level}A{sj.area} c={sj.coins:2d} mri2={get_obj_act(28)} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")

    if sj.level == 22 and sj.area == 2 and sj.coins >= 87:
        # Check mri2!
        jp_gen.copy_to(st264, g); sj.refresh_base()
        for r in range(264, 979):
            g.step_game(GamePad(*pads_264[r - 264]) if r <= 382 else base_l22[r])
        mri2_978 = get_obj_act(28)
        if mri2_978 == 3:
            out_path = f"{ROOT}/tools/old_star_opt/scout-4/v053_link1_87c_mri2dead.json"
            json.dump({"label": label, "extra_walk": ew, "pads_189_263": pads_189, "pads_264_382": pads_264, "dp382": best[1], "dy382": best[2], "dfv382": best[3]}, open(out_path, "w"))
            print(f"  *** JACKPOT LINK 1 SAVED: {out_path} (ew={ew:+d}f, 87c + mri2==3!) ***")
            break
