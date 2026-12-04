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

# Target US[580] (on solid slope right before r=581 jump!) — shifting r=515 jump by +1..+2f or r=536 by -1..-2f
# happens BEFORE r=580, so locking US[580] gives exact US replay from r=581..1359 with a brand-new rng@632!!
TGT = 580; START_P1 = 512
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1 + TGT + 1): gu.step_game(pus[i])
t_pos = su.pos; t_yaw = su.yaw; t_fv = su.fvel; t_act = su.action
t_lak = ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value
t_c = su.coins
print(f"Target US[{TGT}]: pos={tuple(round(v,2) for v in t_pos)} yaw={t_yaw} fv={t_fv:.3f} act={t_act:#x} us_c={t_c}")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + START_P1):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st512 = jp_gen.copy(g)

# Try several small jump shifts in r=514..558, lock US[580] (takes ~2s each!), and check full L22A1 replay for:
# coins >= 87 AND mri2 == 3 (or EVEN coins >= 92 directly!!)!
j_cands = [
    ("515+1",  [(515, 515, 516, 516)]),
    ("515-1",  [(515, 515, 514, 514)]),
    ("515+2",  [(515, 515, 517, 517)]),
    ("536-1",  [(536, 537, 535, 536)]),
    ("536+1",  [(536, 537, 537, 538)]),
    ("536_len1", [(536, 537, 536, 536)]),
    ("536_len3", [(536, 537, 536, 538)]),
    ("556+1",  [(556, 556, 557, 557)]),
    ("556-1",  [(556, 556, 555, 555)]),
    ("515+1_556+1", [(515,515,516,516), (556,556,557,557)]),
    ("515-1_536+1", [(515,515,514,514), (536,537,537,538)]),
    ("515+1_536-1", [(515,515,516,516), (536,537,535,536)]),
]

N = TGT - START_P1 + 1
best_87 = None
for name, mods in j_cands:
    pads = [[base_l22[START_P1 + i].button, base_l22[START_P1 + i].stick_x, base_l22[START_P1 + i].stick_y] for i in range(N)]
    for os_, oe_, ns_, ne_ in mods:
        for r in range(os_, oe_ + 1):
            if START_P1 <= r <= TGT: pads[r - START_P1][0] &= ~0x8000
        for r in range(ns_, ne_ + 1):
            if START_P1 <= r <= TGT: pads[r - START_P1][0] |= 0x8000
    def eval_p1(pads):
        jp_gen.copy_to(st512, g); sj.refresh_base()
        for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
        p = sj.pos
        dp = math.sqrt((p[0]-t_pos[0])**2 + (p[1]-t_pos[1])**2 + (p[2]-t_pos[2])**2)
        dy = abs(s16diff(sj.yaw, t_yaw))
        dfv = abs(sj.fvel - t_fv)
        lak = ctypes.c_int16.from_address(sj.base + jp_core.JP["gLakituState"] + 0x5c).value
        dlak = abs(s16diff(lak, t_lak))
        act_pen = 0.0 if (sj.action & 0xfff) == (t_act & 0xfff) else 5000.0
        c_pen = 0.0 if sj.coins >= t_c else 300.0 * (t_c - sj.coins)
        return dp + dy * 0.05 + dfv * 10.0 + dlak * 0.1 + act_pen + c_pen, dp, dy, dfv, sj.coins
    best = eval_p1(pads)
    for step in [20, 10, 5, 2, 1]:
        for rnd in range(3):
            imp = False
            for idx in range(N):
                for ci in (1, 2):
                    orig = pads[idx][ci]
                    for delta in (step, -step):
                        nv = max(-128, min(127, orig + delta))
                        if nv == orig: continue
                        pads[idx][ci] = nv
                        res = eval_p1(pads)
                        if res[0] < best[0] - 1e-6:
                            best = res; orig = nv; imp = True
                        else:
                            pads[idx][ci] = orig
            if not imp: break
    if best[1] > 1.0:
        print(f"  [{name:12s}] failed lock: dp={best[1]:.2f} dy={best[2]} c={best[4]}")
        continue
    # Replay r=581..1359!
    jp_gen.copy_to(st512, g); sj.refresh_base()
    for b, sx, sy in pads: g.step_game(GamePad(b, sx, sy))
    c642 = 0; mri2 = 0
    for r in range(TGT + 1, 1360):
        g.step_game(base_l22[r])
        if r == 642: c642 = sj.coins
        if r == 978:
            o28 = sj.base + jp_core.JP["gObjectPool"] + 28 * 0x260
            mri2 = ctypes.c_int32.from_address(o28 + 0x14c).value
    ok_v = (sj.level == 22 and sj.area == 2)
    print(f"  [{name:12s}] dp580={best[1]:.4f} dy={best[2]} | c642={c642} mri2={mri2} | Volc={ok_v} coins={sj.coins}")
    if ok_v and sj.coins >= 92:
        print(f"  *** UNBELIEVABLE!! DIRECT +0f 92c JACKPOT FROM PATCH 1 ALONE ({name})!! ***")
        json.dump({"name": name, "start_rel": START_P1, "tgt": TGT, "pads": pads, "coins": sj.coins, "mri2": mri2},
                  open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch1_winner.json", "w"))
        break
    if ok_v and sj.coins >= 87 and mri2 == 3 and best_87 is None:
        best_87 = {"name": name, "start_rel": START_P1, "tgt": TGT, "pads": pads, "coins": sj.coins, "mri2": mri2}
        json.dump(best_87, open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch1_87_mri2.json", "w"))
        print(f"  -> BANKED 87c + mri2==3 AT +0f ({name})!!")
