import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V095_M64 = f"{ROOT}/tools/jp_port/chain/v095.m64"
V096_M64 = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"
_, v95_pads = jp_core.load_m64(V095_M64)
_, v96_pads = jp_core.load_m64(V096_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)

# Find exact alignment between v95 L15A1 entry (142043) and v96 L15A1 entry (143101 or 143102)!
for off in (-2, -1, 0, 1, 2):
    g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
    for i in range(143102 + off): g2.step_game(v96_pads[i])
    for k in range(120): g2.step_game(v95_pads[142043 + k])
    print(f"off={off:+d}: at k=120 pos={tuple(round(v,1) for v in sj2.pos)} act=0x{sj2.action:x}")

# Also inspect why v95 waited from k=420..520 in chain/v095.m64!
for i in range(142043 + 415): g.step_game(v95_pads[i])
print("\n=== Inspecting v95 k=415..555 in chain/v095.m64 (what is Mario on at k=520..550?) ===")
sts = {}
for k in range(415, 560):
    g.step_game(v95_pads[142043 + k])
    if k in (538, 540, 542, 545, 548, 550): sts[k] = jp_gen.copy(g)
    if k in (415, 420, 450, 480, 500, 510, 515, 520, 525, 530, 535, 540, 545, 550):
        # Find nearest active object!
        mp = sj.pos
        near = sorted([(math.dist(mp, o["pos"]), o["slot"], hex(o["bhv"]), tuple(round(v,0) for v in o["pos"])) for o in jp_core.scan_jp_objects(sj)])[:2]
        print(f"  k={k:3d} pos=({mp[0]:7.1f},{mp[1]:6.1f},{mp[2]:6.1f}) fv={sj.fvel:8.1f} yaw={sj.yaw:6d} act=0x{sj.action:08x} near={near[1] if len(near)>1 else near}")

# Test turning IN PLACE at k=540..550 in ACT_WALKING and flying straight into RR:S4 (-5850, -700, 4950)!!
def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

print("\n=== Test exiting BLJ at k=540..550 -> ACT_WALKING turn -> fly to RR:S4 (-5850, -700, 4950)! ===")
for ks in (540, 542, 545, 548, 550):
    jp_gen.copy_to(sts[ks], g); sj.refresh_base()
    # Idle 5f (stick=0, btn=0) to see if Mario stays frozen on the slope!
    for f in range(6):
        sx, sy = (0, 0) if f < 5 else stick_for_yaw(25370, sj.lakitu_yaw)
        g.step_game(GamePad(0, sx, sy))
    print(f"  ks={ks}: after 5f idle+1f turn -> pos=({sj.pos[0]:7.1f},{sj.pos[1]:6.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:8.1f} yaw={sj.yaw:6d} act=0x{sj.action:08x}")
