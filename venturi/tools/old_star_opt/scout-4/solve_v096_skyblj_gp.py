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

# 1. Verify 0.000u EXACT replay of v95_pads[142044:] onto V096 L15A1 entry (143102 in v96_opt.m64)!
for i in range(143102): g.step_game(v96_pads[i])
sts = {}
print("=== Verifying v95_pads[142044:] on V096 (143102) ===")
for k in range(556):
    if k in (415, 420, 545, 546, 547, 548, 549, 550, 551, 552):
        sts[k] = jp_gen.copy(g)
    g.step_game(v95_pads[142044 + k])
    if k in (100, 300, 415, 450, 480, 500, 520, 540, 548, 550):
        # Also track slot 118 (moving carpet/platform)
        s118 = [o["pos"] for o in jp_core.scan_jp_objects(sj) if o["slot"] == 118]
        s118_str = f"s118=({s118[0][0]:.0f},{s118[0][1]:.0f},{s118[0][2]:.0f})" if s118 else ""
        print(f"  k={k:3d}: pos=({sj.pos[0]:7.1f},{sj.pos[1]:6.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:8.1f} yaw={sj.yaw:6d} act=0x{sj.action:08x} {s118_str}")

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# 2. Sweep (ks, idle_f, tgt_y, air_brake/gp_f) to grab RR:S4 (-5850, -700, 4950) directly!!
print("\n=== Sweeping exact BLJ release -> Ground Pound directly into RR:S4 (-5850, -700, 4950)! ===")
best_star = None
for ks in (547, 548, 549, 550, 551, 552):
    for idle_f in (4, 5, 6):
        for tgt_y in range(23600, 26000, 150):
            jp_gen.copy_to(sts[ks], g); sj.refresh_base()
            seq = []
            for _ in range(idle_f):
                p = GamePad(0, 0, 0); g.step_game(p); seq.append(p)
            for f in range(22):
                sx, sy = stick_for_yaw(tgt_y, sj.lakitu_yaw)
                p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
                pos = sj.pos
                d2d = math.hypot(pos[0] - (-5850.0), pos[2] - 4950.0)
                if d2d < 420 and sj.action == 0x0100088c:
                    # Try ground pound right now (and also holding slight stick during GP? GP stops horizontal vel!)
                    st_gp = jp_gen.copy(g)
                    for gp_wait in (0, 1):
                        jp_gen.copy_to(st_gp, g); sj.refresh_base()
                        seq2 = list(seq)
                        if gp_wait == 1:
                            p = GamePad(0, sx, sy); g.step_game(p); seq2.append(p)
                        # Check d2d right at GP!
                        d_now = math.hypot(sj.pos[0] - (-5850.0), sj.pos[2] - 4950.0)
                        if d_now > 250: continue
                        # Press Z (0x2000) to GROUND POUND!
                        for gf in range(52):
                            q = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                            g.step_game(q); seq2.append(q)
                            if sj.stars > 91:
                                k_star = ks + len(seq2)
                                if best_star is None or k_star < best_star[0]:
                                    best_star = (k_star, ks, idle_f, tgt_y, f, gp_wait, d_now,
                                                 tuple(round(v,1) for v in sj.pos),
                                                 [(z.button, z.stick_x, z.stick_y) for z in seq2])
                                    print(f"  *** DIRECT STAR GRAB!! k_star={k_star} (US=313, +{k_star-313}f!!) ks={ks} idle={idle_f} tgt_y={tgt_y} d_gp={d_now:.1f} star_pos={best_star[7]} ***")
                                break
                            if sj.pos[1] < -1180: break
                    break
                if pos[0] < -6500 or pos[2] > 5800: break

if best_star:
    print("\nBEST DIRECT SKY-BLJ -> GP STAR GRAB:", best_star[:8])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_skyblj_best.json", "w") as fp:
        json.dump({"k_star": best_star[0], "ks": best_star[1], "meta": list(best_star[1:8]), "pads": best_star[8]}, fp)
