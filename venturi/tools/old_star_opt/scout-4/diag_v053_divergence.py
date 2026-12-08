import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V052_M64 = f"{ROOT}/tools/jp_port/chain/v052.m64"
V053_BASE = f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64"
US_M64 = jp_core.US_M64

hdr52, p52 = jp_core.load_m64(V052_M64)
hdr53, p53 = jp_core.load_m64(V053_BASE)
_, pus = jp_core.load_m64(US_M64)

print(f"len(v052)={len(p52)}, len(v053_base)={len(p53)}, prefix_match={all(p52[i]==p53[i] for i in range(len(p52)))}")

# 1. Inspect v053_base transitions on JP WASM
jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)

for i in range(len(p52)): g.step_game(p53[i])
prev_la = (sj.level, sj.area); prev_st = sj.stars
print(f"Start v052 end f={len(p52)}: L{sj.level}A{sj.area} st={sj.stars} act={sj.action:#010x} pos={tuple(round(v,1) for v in sj.pos)} rng={sj.rng:#06x}")
f_l22a1 = None; f_l22a2 = None; f_exit = None
for i in range(len(p52), len(p53)):
    g.step_game(p53[i])
    la = (sj.level, sj.area)
    if la != prev_la:
        print(f"  JP f={i+1}: L{prev_la[0]}A{prev_la[1]} -> L{la[0]}A{la[1]} st={sj.stars} coins={sj.coins} pos={tuple(round(v,1) for v in sj.pos)} act={sj.action:#010x} rng={sj.rng:#06x}")
        if la == (22, 1) and f_l22a1 is None: f_l22a1 = i + 1
        if la == (22, 2) and f_l22a2 is None: f_l22a2 = i + 1
        if la == (6, 3) and f_l22a2 is not None and f_exit is None: f_exit = i + 1
        prev_la = la
    if sj.stars != prev_st:
        print(f"  JP f={i+1}: STAR {prev_st}->{sj.stars} at L{la[0]}A{la[1]} coins={sj.coins} pos={tuple(round(v,1) for v in sj.pos)}")
        prev_st = sj.stars
print(f"End JP f={len(p53)}: L{sj.level}A{sj.area} st={sj.stars} act={sj.action:#010x} rng={sj.rng:#06x}")
print(f"JP L22A1={f_l22a2-f_l22a1}f, L22A2={f_exit-f_l22a2}f, total_course={f_exit-f_l22a1}f")

# 2. Find US V053 in 7310M (L22A1 -> L22A2 -> L6A3, 56->58 stars!)
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game()
su = jp_core.FastState(gu, jp_core.US)
prev_la = (0, 0); prev_st = 0
us_l22a1 = None; us_l22a2 = None; us_exit = None
for i, p in enumerate(pus):
    gu.step_game(p)
    la = (su.level, su.area)
    if su.stars >= 55 and la == (22, 1) and prev_la != (22, 1) and us_l22a1 is None:
        us_l22a1 = i + 1
        print(f"\nUS V053 L22A1 entry u={us_l22a1}: st={su.stars} pos={tuple(round(v,1) for v in su.pos)} act={su.action:#010x} rng={su.rng:#06x}")
    if us_l22a1 is not None and la != prev_la:
        print(f"  US u={i+1} (rel={i+1-us_l22a1}): L{prev_la[0]}A{prev_la[1]} -> L{la[0]}A{la[1]} st={su.stars} coins={su.coins} pos={tuple(round(v,1) for v in su.pos)} act={su.action:#010x} rng={su.rng:#06x}")
        if la == (22, 2) and us_l22a2 is None: us_l22a2 = i + 1
        if la == (6, 3) and us_l22a2 is not None and us_exit is None:
            us_exit = i + 1
            break
    if us_l22a1 is not None and su.stars != prev_st:
        print(f"  US u={i+1} (rel={i+1-us_l22a1}): STAR {prev_st}->{su.stars} at L{la[0]}A{la[1]} coins={su.coins} pos={tuple(round(v,1) for v in su.pos)}")
    prev_la = la; prev_st = su.stars
print(f"US L22A1={us_l22a2-us_l22a1}f, L22A2={us_exit-us_l22a2}f, total_course={us_exit-us_l22a1}f")

# 3. Replay US L22A1 inputs verbatim on JP from f_l22a1 to see EXACT divergence point(s)!
g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(f_l22a1): g2.step_game(p53[i])
gu2 = us_gen.create_game(); su2 = jp_core.FastState(gu2, jp_core.US)
for i in range(us_l22a1): gu2.step_game(pus[i])

print(f"\n=== Verbatim US->JP L22A1 lockstep check (f_l22a1={f_l22a1}, us_l22a1={us_l22a1}) ===")
print(f"  Entry diff: JP pos={tuple(round(v,2) for v in sj2.pos)} act={sj2.action:#x} vs US pos={tuple(round(v,2) for v in su2.pos)} act={su2.action:#x}")
first_div = None
for rel in range(us_l22a2 - us_l22a1):
    pad = pus[us_l22a1 + rel]
    g2.step_game(pad); gu2.step_game(pad)
    jp_p = sj2.pos; us_p = su2.pos
    d = math.sqrt(sum((a-b)**2 for a,b in zip(jp_p, us_p)))
    if (d > 0.05 or sj2.action != su2.action) and first_div is None:
        first_div = rel
    if first_div is not None and rel <= first_div + 35:
        print(f"  rel={rel:4d} d={d:6.2f} JP=({jp_p[0]:7.1f},{jp_p[1]:6.1f},{jp_p[2]:7.1f},fv={sj2.fvel:5.1f},y={sj2.yaw:6d},a={sj2.action&0xfff:03x},c={sj2.coins:2d}) US=({us_p[0]:7.1f},{us_p[1]:6.1f},{us_p[2]:7.1f},fv={su2.fvel:5.1f},y={su2.yaw:6d},a={su2.action&0xfff:03x},c={su2.coins:2d})")
    if first_div is not None and rel > first_div + 40:
        break
