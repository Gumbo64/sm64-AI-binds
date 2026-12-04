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
for k in range(548): g.step_game(v95_pads[142044 + k])
st548 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

best = None
for idle_n in (0, 1, 2, 3, 4, 5):
    for fy in (25450, 25500, 25550, 25600, 25650, 25700):
        jp_gen.copy_to(st548, g); sj.refresh_base()
        seq0 = [GamePad(0, 0, 0) for _ in range(idle_n)]
        for p in seq0: g.step_game(p)
        launched = False
        for f in range(12):
            sx, sy = stick_for_yaw(fy, sj.lakitu_yaw)
            p = GamePad(0, sx, sy); g.step_game(p); seq0.append(p)
            if sj.action & 0x00000800:
                launched = True; break
        if not launched: continue
        if not (24000 <= sj.yaw <= 27000 and sj.fvel < -600): continue
        st_l = jp_gen.copy(g)
        for air_ang in range(-32768, 32768, 2048):
            jp_gen.copy_to(st_l, g); sj.refresh_base()
            seq = list(seq0)
            for f in range(13):
                sx, sy = stick_for_yaw(air_ang, sj.lakitu_yaw)
                p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
                pos = sj.pos
                d2d = math.hypot(pos[0] + 5850.0, pos[2] - 4950.0)
                if d2d < 130 and pos[1] > -750:
                    st_gp = jp_gen.copy(g)
                    seq2 = list(seq)
                    for gf in range(65):
                        q = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                        g.step_game(q); seq2.append(q)
                        if sj.stars > 91:
                            k_star = 548 + len(seq2)
                            if best is None or k_star < best[0] or (k_star == best[0] and d2d < best[4]):
                                best = (k_star, idle_n, fy, air_ang, round(d2d,1), tuple(round(v,1) for v in pos), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq2])
                                print(f"  *** BOOM!! MIDAIR GP RR:S4 GRAB!! k_star={k_star} (+{k_star-313}f vs US, -{1147-k_star}f vs coin100!) idle={idle_n} fy={fy} ang={air_ang} d2d={d2d:.1f} gp={best[5]} star={best[6]} ***")
                            break
                        if sj.pos[1] < -1180: break
                    jp_gen.copy_to(st_gp, g); sj.refresh_base()

if best:
    print("\n=== BANKED SKY-BLJ RR:S4 WINNER!! ===", best[:7])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_skyblj_win.json", "w") as fp:
        json.dump({"k_star": best[0], "ks": 548, "meta": list(best[:7]), "pads": best[7]}, fp)
else:
    print("No hit — check closest d2d per idle_n!")
    for idle_n in (0, 1, 2, 3, 4, 5):
        jp_gen.copy_to(st548, g); sj.refresh_base()
        for _ in range(idle_n): g.step_game(GamePad(0,0,0))
        for f in range(12):
            sx, sy = stick_for_yaw(25600, sj.lakitu_yaw)
            g.step_game(GamePad(0, sx, sy))
            if sj.action & 0x00000800: break
        print(f"  idle={idle_n}: launch yaw={sj.yaw} fv={sj.fvel:.1f} pos={tuple(round(v,1) for v in sj.pos)} act={sj.action:#010x}")
