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
    if 539 <= k <= 551:
        sts[k] = jp_gen.copy(g)
    g.step_game(v95_pads[142044 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# 1. Map which yaws launch naturally (into ACT_FREEFALL) for ks in 540..550!
print("=== Scanning natural launch yaws & closest approach to (-5850, 4950) ===")
best = None
for ks in (540, 541, 542, 543, 544, 546, 548, 550):
    jp_gen.copy_to(sts[ks], g); sj.refresh_base()
    seq0 = [GamePad(0, 0, 0) for _ in range(5)]
    for p in seq0: g.step_game(p)
    st0 = jp_gen.copy(g)
    launched_any = []
    for fy in range(25000, 27200, 100):
        jp_gen.copy_to(st0, g); sj.refresh_base()
        seq = list(seq0)
        launched = False
        min_d = 99999.0; best_f = -1; best_p = None; best_st = None; best_seq = None
        for f in range(45):
            if not launched:
                sx, sy = stick_for_yaw(fy, sj.lakitu_yaw)
            else:
                # Steer toward (-5850, 4950) in air!
                p = sj.pos
                ang = int(round(math.atan2(-5850.0 - p[0], 4950.0 - p[2]) * 32768.0 / math.pi))
                sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
            pad = GamePad(0, sx, sy); g.step_game(pad); seq.append(pad)
            if not launched and (sj.action & 0x00000800):
                launched = True
                l_yaw = sj.yaw; l_fv = sj.fvel; l_f = f
            if launched:
                if sj.stars > 91:
                    k_star = ks + len(seq)
                    if best is None or k_star < best[0]:
                        best = (k_star, "DIRECT", ks, fy, l_yaw, round(l_fv,1), f, 0.0, tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq])
                        print(f"  *** DIRECT GRAB!! k_star={k_star} (+{k_star-313}f) ks={ks} fy={fy} l_yaw={l_yaw} l_fv={l_fv:.1f} ***")
                    break
                p = sj.pos
                d2d = math.hypot(p[0] + 5850.0, p[2] - 4950.0)
                if d2d < min_d:
                    min_d = d2d; best_f = f; best_p = p
                    if d2d < 350 and p[1] > -750:
                        best_st = jp_gen.copy(g); best_seq = list(seq)
                if p[0] < -7200 or p[2] > 6600 or p[1] < -1300:
                    break
        if launched:
            launched_any.append((fy, l_yaw, round(l_fv,0), round(min_d,0), best_f, None if best_p is None else (round(best_p[0]), round(best_p[1]), round(best_p[2]))))
            if best_st is not None:
                # Test GP from best_st -> if lands on -1116, run+jump to star!
                jp_gen.copy_to(best_st, g); sj.refresh_base()
                seq2 = list(best_seq)
                for gf in range(110):
                    if gf == 0:
                        q = GamePad(0x2000, 0, 0)
                    elif sj.action == 0x008008a9: # ACT_GROUND_POUND
                        q = GamePad(0, 0, 0)
                    else:
                        # Landed! Run & jump toward (-5850, -700, 4950)
                        p = sj.pos
                        ang = int(round(math.atan2(-5850.0 - p[0], 4950.0 - p[2]) * 32768.0 / math.pi))
                        sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
                        d_now = math.hypot(p[0] + 5850.0, p[2] - 4950.0)
                        btn = 0x8000 if (d_now < 140 and (sj.action & 0x00000800) == 0) else 0
                        q = GamePad(btn, sx, sy)
                    g.step_game(q); seq2.append(q)
                    if sj.stars > 91:
                        k_star = ks + len(seq2)
                        if best is None or k_star < best[0]:
                            best = (k_star, "GP", ks, fy, l_yaw, round(l_fv,1), best_f, round(min_d,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq2])
                            print(f"  *** BOOM!! GP GRAB!! k_star={k_star} (+{k_star-313}f) ks={ks} fy={fy} l_yaw={l_yaw} l_fv={l_fv:.1f} d2d={min_d:.1f} pos={best[8]} ***")
                        break
                    if sj.pos[1] < -1250: break
    if launched_any:
        launched_any.sort(key=lambda x: x[3])
        print(f"  ks={ks}: {len(launched_any)} launches, best={launched_any[0]}")
    else:
        print(f"  ks={ks}: 0 launches in 25000..27100")

if best:
    print("\n=== BEST BANKED SKY-BLJ ===", best[:9])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_skyblj_best.json", "w") as fp:
        json.dump({"k_star": best[0], "mode": best[1], "meta": list(best[2:9]), "pads": best[9]}, fp)
