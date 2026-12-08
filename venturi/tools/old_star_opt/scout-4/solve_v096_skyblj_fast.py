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
st_entry = jp_gen.copy(g)

# 1. Trace v95 k=0..555 every 25 frames + k=530..552 every frame to understand exact timing & BLJ buildup
print("=== V95 trajectory on V096 L15A1 ===")
sts = {}
for k in range(555):
    if 535 <= k <= 553:
        sts[k] = jp_gen.copy(g)
    if k % 25 == 0 or (535 <= k <= 553):
        p = sj.pos
        print(f"  k={k:3d} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fv={sj.fvel:7.1f} vy={sj.vel[1]:5.1f} yaw={sj.yaw:6d} act={sj.action:#010x}")
    g.step_game(v95_pads[142044 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# 2. Sweep ks in 538..552, idle_n in 0..5, fy in 24000..26500, and test BOTH:
#    (a) Direct freefall grab (no GP needed if y drops to ~-700 naturally!)
#    (b) Ground pound grab when passing within d2d < 260 (even if slightly off, GP -> land on -1116 -> jump into star!)
print("\n=== Sweeping ks=539..552 for direct / GP RR:S4 star grab ===")
best = None
for ks in range(539, 553):
    jp_gen.copy_to(sts[ks], g); sj.refresh_base()
    if sj.fvel > -150:
        continue
    for idle_n in range(0, 6):
        jp_gen.copy_to(sts[ks], g); sj.refresh_base()
        seq0 = []
        ok = True
        for _ in range(idle_n):
            p = GamePad(0, 0, 0); g.step_game(p); seq0.append(p)
        st0 = jp_gen.copy(g)
        for fy in range(24200, 26400, 100):
            jp_gen.copy_to(st0, g); sj.refresh_base()
            seq = list(seq0)
            best_d2d = 99999.0
            best_f = -1
            best_pos = None
            for f in range(45):
                if sj.action in (0x00000479, 0x04000440, 0x00000443, 0x04000445, 0x00020888, 0x03000888):
                    sx, sy = stick_for_yaw(fy, sj.lakitu_yaw)
                else:
                    sx, sy = 0, 0
                p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
                if sj.stars > 91:
                    k_star = ks + len(seq)
                    if best is None or k_star < best[0]:
                        best = (k_star, "FREEFALL", ks, idle_n, fy, f, 0.0, tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq])
                        print(f"  *** DIRECT FREEFALL GRAB!! k_star={k_star} (+{k_star-313}f) ks={ks} idle={idle_n} fy={fy} f={f} pos={best[7]} ***")
                    break
                pos = sj.pos
                d2d = math.hypot(pos[0] + 5850.0, pos[2] - 4950.0)
                if d2d < best_d2d:
                    best_d2d = d2d; best_f = f; best_pos = pos
                if d2d < 190 and pos[1] > -750 and (sj.action & 0x00000800):
                    # Try GP right here!
                    st_gp = jp_gen.copy(g)
                    seq2 = list(seq)
                    for gf in range(65):
                        q = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                        g.step_game(q); seq2.append(q)
                        if sj.stars > 91:
                            k_star = ks + len(seq2)
                            if best is None or k_star < best[0]:
                                best = (k_star, "GP", ks, idle_n, fy, f, round(d2d,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq2])
                                print(f"  *** GP GRAB!! k_star={k_star} (+{k_star-313}f) ks={ks} idle={idle_n} fy={fy} f={f} d2d={d2d:.1f} pos={best[7]} ***")
                            break
                        if sj.pos[1] < -1180: break
                    jp_gen.copy_to(st_gp, g); sj.refresh_base()
                if pos[0] < -7000 or pos[2] > 6500 or pos[1] < -1300:
                    break
            if best_d2d < 400 and (best is None or ks + idle_n + best_f < best[0]):
                if best_d2d < 260:
                    print(f"    near: ks={ks} idle={idle_n} fy={fy} f={best_f} d2d={best_d2d:.1f} pos=({best_pos[0]:.1f},{best_pos[1]:.1f},{best_pos[2]:.1f})")

if best:
    print("\n=== BEST FOUND ===")
    print(best[:8])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_skyblj_best.json", "w") as fp:
        json.dump({"k_star": best[0], "mode": best[1], "meta": list(best[2:8]), "pads": best[8]}, fp)
else:
    print("\nNo grab yet — inspect near hits above!")
