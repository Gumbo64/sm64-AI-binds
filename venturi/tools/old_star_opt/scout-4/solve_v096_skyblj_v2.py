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
    if 537 <= k <= 553:
        sts[k] = jp_gen.copy(g)
        if sj.action == 0x00000479:
            print(f"  k={k}: ACT_LONG_JUMP_LAND pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} timer={sj.action_timer}")
    g.step_game(v95_pads[142044 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Sweep ks in 538..552, wait idle_f frames (stick=0, btn=0) to enter ACT_WALKING cleanly,
# then turn toward tgt_y (fine grid!), and either:
# (A) Hit star DIRECTLY in freefall, OR
# (B) Press Z (Ground Pound) when overhead (-5850, 4950) within d2d <= 140, OR
# (C) Fine-tune the final yaw on the last turn frame by varying turn_mag / final_yaw so d2d < 50u right above (-5850, 4950)!
print("\n=== Sweeping exact BLJ release (k=538..552) -> Direct Freefall OR Ground Pound into RR:S4! ===")
best_hit = None
near_gp = []

for ks in range(538, 553):
    jp_gen.copy_to(sts[ks], g); sj.refresh_base()
    if sj.action != 0x00000479: continue
    for idle_f in (4, 5, 6):
        # First verify we enter ACT_WALKING with high negative fv!
        jp_gen.copy_to(sts[ks], g); sj.refresh_base()
        seq0 = []
        for _ in range(idle_f):
            p = GamePad(0, 0, 0); g.step_game(p); seq0.append(p)
        if sj.action != 0x00000479: continue
        st_pre = jp_gen.copy(g)
        for tgt_y in range(23000, 26800, 80):
            jp_gen.copy_to(st_pre, g); sj.refresh_base()
            seq = list(seq0)
            for f in range(50):
                sx, sy = stick_for_yaw(tgt_y, sj.lakitu_yaw)
                p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
                if sj.stars > 91:
                    k_star = ks + len(seq)
                    if best_hit is None or k_star < best_hit[0]:
                        best_hit = (k_star, "FREEFALL", ks, idle_f, tgt_y, f, tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq])
                        print(f"  *** DIRECT FREEFALL STAR GRAB!! k_star={k_star} (+{k_star-313}f vs US!!) ks={ks} idle={idle_f} tgt_y={tgt_y} pos={best_hit[6]} ***")
                    break
                pos = sj.pos
                d2d = math.hypot(pos[0] - (-5850.0), pos[2] - 4950.0)
                if d2d < 220 and pos[1] > -650 and sj.action == 0x0100088c:
                    near_gp.append((d2d, ks, idle_f, tgt_y, f, pos))
                    if d2d < 145:
                        # Try Ground Pound right here!
                        st_gp = jp_gen.copy(g)
                        seq2 = list(seq)
                        for gf in range(50):
                            q = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                            g.step_game(q); seq2.append(q)
                            if sj.stars > 91:
                                k_star = ks + len(seq2)
                                if best_hit is None or k_star < best_hit[0]:
                                    best_hit = (k_star, "GROUND_POUND", ks, idle_f, tgt_y, f, tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq2])
                                    print(f"  *** GROUND POUND STAR GRAB!! k_star={k_star} (+{k_star-313}f vs US!!) ks={ks} idle={idle_f} tgt_y={tgt_y} d2d={d2d:.1f} pos={best_hit[6]} ***")
                                break
                            if sj.pos[1] < -1180: break
                        break
                if pos[1] < -1200 or pos[0] < -7000 or pos[2] > 6200: break

if best_hit:
    print("\nFASTEST STAR GRAB:", best_hit[:7])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_skyblj_best.json", "w") as fp:
        json.dump({"k_star": best_hit[0], "mode": best_hit[1], "ks": best_hit[2], "meta": list(best_hit[2:7]), "pads": best_hit[7]}, fp)
else:
    near_gp.sort()
    print(f"No direct hit yet; closest overhead ({len(near_gp)}):")
    for r in near_gp[:10]: print(" ", r)
