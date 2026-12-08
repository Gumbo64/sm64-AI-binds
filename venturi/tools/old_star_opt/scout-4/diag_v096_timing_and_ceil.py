import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, v95_pads = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v095.m64")
_, v96_pads = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)

# 1. Inspect coin100-runner v096_opt.m64 timeline from f=142786..end
for i in range(142786): g.step_game(v96_pads[i])
prev_la = (sj.level, sj.area)
prev_st = sj.stars
print(f"Start f=142786: L{sj.level}A{sj.area} stars={sj.stars} pos={tuple(round(v,1) for v in sj.pos)} act={sj.action:#010x}")
for i in range(142786, len(v96_pads)):
    g.step_game(v96_pads[i])
    la = (sj.level, sj.area)
    if la != prev_la:
        print(f"  f={i+1}: L{prev_la[0]}A{prev_la[1]} -> L{la[0]}A{la[1]} stars={sj.stars} pos={tuple(round(v,1) for v in sj.pos)} act={sj.action:#010x}")
        prev_la = la
    if sj.stars != prev_st:
        print(f"  f={i+1}: STAR {prev_st} -> {sj.stars} at L{la[0]}A{la[1]} pos={tuple(round(v,1) for v in sj.pos)} (k={i+1-143102})")
        prev_st = sj.stars
print(f"End f={len(v96_pads)}: L{sj.level}A{sj.area} stars={sj.stars} act={sj.action:#010x} rng={sj.rng:#06x}")

# 2. Check ceiling height along s118 carpet at k=310..530!
jp_gen2 = jp_gen
g2 = jp_gen.create_game()
sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(143102): g2.step_game(v96_pads[i])
print("\n=== Check s118 carpet position & ceiling height at k=410..535 ===")
for k in range(536):
    if k == 308:
        st308 = jp_gen.copy(g2)
    if 505 <= k <= 535:
        m = sj2.base + jp_core.JP["gMarioStates"]
        fh = ctypes.c_float.from_address(m + 0x70).value
        ch = ctypes.c_float.from_address(m + 0x74).value
        if k % 3 == 0:
            p = sj2.pos
            print(f"  v95 k={k:3d} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fh={fh:7.1f} ch={ch:7.1f} fv={sj2.fvel:6.1f} act={sj2.action:#010x}")
    g2.step_game(v95_pads[142044 + k])

# Check while standing on s118 from k=308..470
jp_gen.copy_to(st308, g2); sj2.refresh_base()
print("\n=== Standing on s118 k=308..470: check floor & ceiling height ===")
for f in range(165):
    g2.step_game(GamePad(0, 0, 0))
    k = 308 + f + 1
    m = sj2.base + jp_core.JP["gMarioStates"]
    fh = ctypes.c_float.from_address(m + 0x70).value
    ch = ctypes.c_float.from_address(m + 0x74).value
    if k >= 400 and (k % 5 == 0 or ch < 5000):
        p = sj2.pos
        print(f"  stand k={k:3d} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fh={fh:7.1f} ch={ch:7.1f} act={sj2.action:#010x}")
