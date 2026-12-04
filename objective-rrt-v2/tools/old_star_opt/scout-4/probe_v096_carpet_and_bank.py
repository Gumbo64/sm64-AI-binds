import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, v95_pads = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v095.m64")
_, v96_pads = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)

for i in range(143102): g.step_game(v96_pads[i])
sts = {}
for k in range(553):
    if k in (295, 300, 305, 310, 539, 540, 541, 542, 543, 544, 546, 548, 550):
        sts[k] = jp_gen.copy(g)
    g.step_game(v95_pads[142044 + k])

# PART 1: Find ALL carpets / moving platforms near Mario at k=300 and trace the carpet from k=300..530!
print("=== PART 1: Carpet / platform positions at k=300..530 (standing on carpet from k=305) ===")
jp_gen.copy_to(sts[300], g); sj.refresh_base()
for f in range(240):
    if f < 8:
        g.step_game(v95_pads[142044 + 300 + f])
    else:
        g.step_game(GamePad(0, 0, 0))
    if f % 10 == 0 or f < 12:
        p = sj.pos
        fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
        print(f"  k={300+f:3d} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fh={fh:7.1f} act={sj.action:#010x}")
    if sj.pos[1] < -2000:
        print(f"  fell at k={300+f}")
        break

# PART 2: Bank immediate Sky-BLJ RR:S4 grab from ks=539..550 by turning to fy then pressing A (or walking off)!
def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

print("\n=== PART 2: Dial exact Sky-BLJ -> A-launch -> Freefall / GP RR:S4 grab from ks=539..550 ===")
best = None
for ks in (539, 540, 541, 542, 543, 544, 546, 548, 550):
    jp_gen.copy_to(sts[ks], g); sj.refresh_base()
    # Wait until ACT_WALKING (5 frames for 0x479 -> 0x440)
    seq0 = []
    for _ in range(5):
        p = GamePad(0, 0, 0); g.step_game(p); seq0.append(p)
    st0 = jp_gen.copy(g)
    for fy in range(24600, 25800, 80):
        for wait_a in (4, 5, 6, 7): # frame to press A after turning to fy
            jp_gen.copy_to(st0, g); sj.refresh_base()
            seq = list(seq0)
            for f in range(55):
                btn = 0x8000 if f == wait_a else 0
                if f <= wait_a:
                    sx, sy = stick_for_yaw(fy, sj.lakitu_yaw)
                else:
                    sx, sy = 0, 0
                p = GamePad(btn, sx, sy); g.step_game(p); seq.append(p)
                if sj.stars > 91:
                    k_star = ks + len(seq)
                    if best is None or k_star < best[0]:
                        best = (k_star, "FREEFALL", ks, fy, wait_a, f, 0.0, tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq])
                        print(f"  *** DIRECT FREEFALL GRAB!! k_star={k_star} (+{k_star-313}f) ks={ks} fy={fy} wait_a={wait_a} f={f} pos={best[7]} ***")
                    break
                pos = sj.pos
                d2d = math.hypot(pos[0] + 5850.0, pos[2] - 4950.0)
                if d2d < 160 and pos[1] > -750 and (sj.action & 0x00000800):
                    st_gp = jp_gen.copy(g)
                    seq2 = list(seq)
                    for gf in range(68):
                        q = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                        g.step_game(q); seq2.append(q)
                        if sj.stars > 91:
                            k_star = ks + len(seq2)
                            if best is None or k_star < best[0]:
                                best = (k_star, "GP", ks, fy, wait_a, f, round(d2d,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq2])
                                print(f"  *** GP GRAB!! k_star={k_star} (+{k_star-313}f) ks={ks} fy={fy} wait_a={wait_a} f={f} d2d={d2d:.1f} pos={best[7]} ***")
                            break
                        if sj.pos[1] < -1180: break
                    jp_gen.copy_to(st_gp, g); sj.refresh_base()
                if pos[0] < -7200 or pos[2] > 6500 or pos[1] < -1300:
                    break

if best:
    print("\n=== BEST BANKED SKY-BLJ ===", best[:8])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_skyblj_best.json", "w") as fp:
        json.dump({"k_star": best[0], "mode": best[1], "meta": list(best[2:8]), "pads": best[8]}, fp)
