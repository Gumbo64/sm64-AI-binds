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

for i in range(143102): g.step_game(v96_pads[i])
sts = {}
for k in range(554):
    if 545 <= k <= 553: sts[k] = jp_gen.copy(g)
    g.step_game(v95_pads[142044 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Sweep ks=548..552, fine fy in 23600..26400, plus 0..4f of stick braking/accelerating in air -> GP right onto (-5850, -700, 4950)!
# Notice: if Mario ground-pounds at d2d <= 120u, he grabs RR:S4 IN MIDAIR at y=-700 (6 frames faster than landing on y=-1116)!
# If he lands on y=-1116 at d2d <= 350u, jump/run into (-5850, -700, 4950)!
best = None
for ks in (548, 550, 552):
    jp_gen.copy_to(sts[ks], g); sj.refresh_base()
    if sj.action != 0x00000479: continue
    for idle_f in (4, 5):
        jp_gen.copy_to(sts[ks], g); sj.refresh_base()
        seq0 = [GamePad(0,0,0) for _ in range(idle_f)]
        for q in seq0: g.step_game(q)
        if sj.action != 0x00000479: continue
        st0 = jp_gen.copy(g)
        for fy in range(23800, 26000, 40):
            jp_gen.copy_to(st0, g); sj.refresh_base()
            seq = list(seq0)
            for f in range(24):
                sx, sy = stick_for_yaw(fy, sj.lakitu_yaw)
                p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
                pos = sj.pos
                d2d = math.hypot(pos[0] + 5850.0, pos[2] - 4950.0)
                if d2d < 400 and pos[1] > -750 and (sj.action & 0x00000800):
                    # Try GP here! Also try 1f of sideways/brake steer before GP if needed!
                    st_ov = jp_gen.copy(g)
                    seq2 = list(seq)
                    for gf in range(55):
                        if gf == 0:
                            q = GamePad(0x2000, 0, 0)
                        elif sj.action in (0x008008a9, 0x00800477): # GP air / GP land
                            q = GamePad(0, 0, 0)
                        else:
                            # Steer straight toward (-5850, 4950) and jump!
                            ty = int(round(math.atan2(-5850.0 - sj.pos[0], 4950.0 - sj.pos[2]) * 32768.0 / math.pi))
                            sx2, sy2 = stick_for_yaw(ty, sj.lakitu_yaw)
                            btn = 0x8000 if (sj.action & 0x00000800) == 0 and gf % 2 == 0 else 0
                            q = GamePad(btn, sx2, sy2)
                        g.step_game(q); seq2.append(q)
                        if sj.stars > 91:
                            k_star = ks + len(seq2)
                            if best is None or k_star < best[0]:
                                best = (k_star, ks, idle_f, fy, f, round(d2d,1),
                                        tuple(round(v,1) for v in sj.pos),
                                        [(z.button,z.stick_x,z.stick_y) for z in seq2])
                                print(f"  *** STAR GRABBED!! k_star={k_star} (+{k_star-313}f vs US!!) ks={ks} idle={idle_f} fy={fy} ov_f={f} d2d={d2d:.1f} star_pos={best[6]} ***")
                            break
                        if sj.pos[1] < -1220: break
                    break
                if pos[0] < -6600 or pos[2] > 5700: break

if best:
    print("\n*** WINNER ***:", best[:7])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_skyblj_win.json", "w") as fp:
        json.dump({"k_star": best[0], "ks": best[1], "meta": list(best[1:7]), "pads": best[7]}, fp)
