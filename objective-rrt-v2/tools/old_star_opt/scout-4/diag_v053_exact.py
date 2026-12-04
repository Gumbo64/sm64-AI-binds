import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V053_BASE = f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64"
_, p53 = jp_core.load_m64(V053_BASE)
_, pus = jp_core.load_m64(jp_core.US_M64)

# 1. Find US V053 (L22A1 -> L22A2 -> L6A3!)
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
prev_la = (0, 0); prev_st = 0
u_l22a1 = None; u_l22a2 = None; u_exit = None
for i, p in enumerate(pus):
    gu.step_game(p)
    la = (su.level, su.area)
    if i >= 65500 and la != prev_la:
        if la == (22, 1):
            u_l22a1 = i + 1; u_l22a2 = None
            print(f"US L22A1 entry u={u_l22a1}: st={su.stars} pos={tuple(round(v,1) for v in su.pos)} rng={su.rng:#06x}")
        elif la == (22, 2) and u_l22a1 is not None and (i + 1 - u_l22a1) > 100:
            u_l22a2 = i + 1
            print(f"US L22A2 entry u={u_l22a2} (L22A1={u_l22a2-u_l22a1}f): st={su.stars} coins={su.coins} pos={tuple(round(v,1) for v in su.pos)} rng={su.rng:#06x}")
        elif la == (6, 3) and u_l22a2 is not None:
            u_exit = i + 1
            print(f"US L6A3 exit u={u_exit} (L22A2={u_exit-u_l22a2}f, total={u_exit-u_l22a1}f): st={su.stars} coins={su.coins} rng={su.rng:#06x}")
            break
    if u_l22a1 is not None and su.stars != prev_st and (i + 1 - u_l22a1) > 100:
        print(f"  US STAR {prev_st}->{su.stars} at u={i+1} (rel={i+1-u_l22a1}) L{la[0]}A{la[1]} coins={su.coins} pos={tuple(round(v,1) for v in su.pos)}")
    prev_la = la; prev_st = su.stars

# 2. Replay US L22A1 verbatim on JP from f_l22a1=94659!
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(94659): g.step_game(p53[i])

gu2 = us_gen.create_game(); su2 = jp_core.FastState(gu2, jp_core.US)
for i in range(u_l22a1): gu2.step_game(pus[i])

print(f"\n=== US->JP Verbatim Lockstep L22A1 (JP f=94659 vs US u={u_l22a1}, len={u_l22a2-u_l22a1}f) ===")
print(f"  JP entry: pos={tuple(round(v,2) for v in sj.pos)} act={sj.action:#x} rng={sj.rng:#06x}")
print(f"  US entry: pos={tuple(round(v,2) for v in su2.pos)} act={su2.action:#x} rng={su2.rng:#06x}")
first_div = None
for rel in range(u_l22a2 - u_l22a1):
    pad = pus[u_l22a1 + rel]
    g.step_game(pad); gu2.step_game(pad)
    jp_p = sj.pos; us_p = su2.pos
    d = math.sqrt(sum((a-b)**2 for a,b in zip(jp_p, us_p)))
    if (d > 0.1 or sj.action != su2.action) and first_div is None:
        first_div = rel
    if first_div is not None and rel <= first_div + 35:
        print(f"  rel={rel:4d} d={d:6.2f} JP=({jp_p[0]:7.1f},{jp_p[1]:6.1f},{jp_p[2]:7.1f},fv={sj.fvel:5.1f},y={sj.yaw:6d},a={sj.action&0xfff:03x},c={sj.coins:2d}) US=({us_p[0]:7.1f},{us_p[1]:6.1f},{us_p[2]:7.1f},fv={su2.fvel:5.1f},y={su2.yaw:6d},a={su2.action&0xfff:03x},c={su2.coins:2d})")
    if first_div is not None and rel > first_div + 40:
        break
