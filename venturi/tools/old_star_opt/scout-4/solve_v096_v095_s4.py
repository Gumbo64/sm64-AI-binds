import os, sys, math, ctypes, json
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

# Check why off=-1 had pos=(1971,-930,639) instead of matching v95!
# Print v95 L15A1 entry frame-by-frame vs v96 L15A1 entry frame-by-frame!
for i in range(142043): g.step_game(v95_pads[i])
print("v95 around 142043:")
for k in range(5):
    print(f"  f={142043+k}: L{sj.level}A{sj.area} pos={sj.pos} act=0x{sj.action:x} timer={sj.action_timer} pad={v95_pads[142043+k]}")
    g.step_game(v95_pads[142043+k])

g2 = jp_gen.create_game(); sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(143100): g2.step_game(v96_pads[i])
print("v96 around 143100:")
for k in range(5):
    print(f"  f={143100+k}: L{sj2.level}A{sj2.area} pos={sj2.pos} act=0x{sj2.action:x} timer={sj2.action_timer} pad={v96_pads[143100+k]}")
    g2.step_game(v96_pads[143100+k])

# Also check: in v95, what happens if we replay v95 from f=142043..142043+555 onto v96 starting at exact matching frame (when L15A1 begins)?
# Wait: v95 is RR:S2 (Act 1!) and v96 is RR:S4 (Act 1!) - check gCurrActNum & camera!
print(f"v95 act={sj.act} lakyaw={sj.lakitu_yaw} | v96 act={sj2.act} lakyaw={sj2.lakitu_yaw}")

# Now test turning in ACT_WALKING at ks=546..552 in chain/v095.m64 and flying straight into RR:S4 (-5850, -700, 4950)!!
def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

g3 = jp_gen.create_game(); sj3 = jp_core.FastState(g3, jp_core.JP)
for i in range(142043 + 544): g3.step_game(v95_pads[i])
sts = {}
for k in range(544, 554):
    sts[k] = jp_gen.copy(g3)
    g3.step_game(v95_pads[142043 + k])

print("\n=== Testing flight from V095 k=546..552 BLJ -> ACT_WALKING turn -> RR:S4 (-5850, -700, 4950)!! ===")
for ks in (546, 547, 548, 549, 550, 551):
    # Target RR:S4 (-5850, -700, 4950) -> wait: we want Mario to hit (-5850, -700, 4950) OR land on (-5850, -1116, 4950) platform!
    # Notice: when Mario walks off the carpet at fv = -730..-1094, he travels 6,563u in ONLY 6..9 FRAMES!
    # At f=6..9, y is still +1900 (2,600u ABOVE RR:S4)!
    # If we press Z (GROUND POUND) right above (-5850, 4950) -> Mario stops horizontal movement IMMEDIATELY and drops straight down onto RR:S4 (-5850, -700, 4950)!!
    for tgt_y in (25100, 25370, 25600):
        jp_gen.copy_to(sts[ks], g3); sj3.refresh_base()
        # 5f idle -> turn toward tgt_y!
        for _ in range(5): g3.step_game(GamePad(0, 0, 0))
        trace = []
        for f in range(25):
            sx, sy = stick_for_yaw(tgt_y, sj3.lakitu_yaw)
            g3.step_game(GamePad(0, sx, sy))
            p = sj3.pos
            d2d = math.hypot(p[0] - (-5850.0), p[2] - 4950.0)
            if d2d < 700 or (f < 8 and ks == 550 and tgt_y == 25370):
                trace.append((f, round(p[0],0), round(p[1],0), round(p[2],0), round(sj3.fvel,0), sj3.yaw, hex(sj3.action), round(d2d,0)))
            if d2d < 500:
                print(f"  >>> OVERHEAD RR:S4!! ks={ks} tgt_y={tgt_y} f={f} pos=({p[0]:.0f},{p[1]:.0f},{p[2]:.0f}) d2d={d2d:.0f} fv={sj3.fvel:.0f} act=0x{sj3.action:x}")
                # PRESS Z (GROUND POUND) RIGHT NOW!!
                st_gp = jp_gen.copy(g3)
                for gf in range(50):
                    g3.step_game(GamePad(0x2000 if gf == 0 else 0, 0, 0))
                    if sj3.stars > 90: # in v95 stars starts at 90!
                        print(f"      *** STAR GRABBED!! k_star={ks + 5 + f + gf + 1} pos={tuple(round(v,1) for v in sj3.pos)} act=0x{sj3.action:x} ***")
                        break
                    if sj3.pos[1] < -1200: break
                break
        if ks == 550 and tgt_y == 25370 and trace:
            for r in trace[:12]: print("    dbg:", r)
