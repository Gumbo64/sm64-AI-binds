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
for k in range(445): g.step_game(v95_pads[142044 + k])
st445 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Drop onto s118 at k=466 (exact proven GP drop from solve_v096_k505_east_runway.py -> lands at (-1105, 1541, -253) at k=488!)
seq_s118 = []
k_idle_s118 = 505
for k in range(445, 505):
    p = sj.pos
    if k < 462:
        ang = int(round(math.atan2(-1032.0 - p[0], -250.0 - p[2]) * 32768.0 / math.pi))
        sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
        pad = GamePad(0, sx, sy)
    elif k < 466:
        sx, sy = stick_for_yaw(-16384, sj.lakitu_yaw, 90)
        pad = GamePad(0, sx, sy)
    elif k == 466:
        pad = GamePad(0x2000, 0, 0)
    else:
        pad = GamePad(0, 0, 0)
    g.step_game(pad); seq_s118.append(pad)
    if sj.action in (0x0c400201, 0x0c00023d) and k >= 488:
        k_idle_s118 = k + 1
        print(f"s118 IDLE at k={k_idle_s118}: pos={tuple(round(v,1) for v in sj.pos)} yaw={sj.yaw} act={sj.action:#010x}")
        break
st_s118 = jp_gen.copy(g)

# Also prepare y=1690 ACT_IDLE at k=474 ((-968, 1690, -243))!
jp_gen.copy_to(st445, g); sj.refresh_base()
seq_1690 = []
for k in range(445, 480):
    p = sj.pos
    if k < 458:
        ang = int(round(math.atan2(-1027.0 - p[0], -246.0 - p[2]) * 32768.0 / math.pi))
        sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
        pad = GamePad(0, sx, sy)
    else:
        pad = GamePad(0, 0, 0)
    g.step_game(pad); seq_1690.append(pad)
    if sj.action == 0x0c400201 and k >= 460:
        k_idle_1690 = k + 1
        print(f"y1690 ACT_IDLE at k={k_idle_1690}: pos={tuple(round(v,1) for v in sj.pos)} yaw={sj.yaw}")
        break
st_1690 = jp_gen.copy(g)

# Sweep BOTH setups with aim_yaw=16384 (straight west into x=-1576 wall!) and find the EARLIEST k where fv <= -650!
best_k700 = None
for label, st0, k0, seq0, lj_range in [
    ("s118", st_s118, k_idle_s118, seq_s118, range(k_idle_s118 + 5, 506)),
    ("y1690", st_1690, k_idle_1690, seq_1690, range(k_idle_1690 + 5, 496)),
]:
    for lj_k in lj_range:
        for run_n in (4, 6):
            if lj_k - run_n - 1 < k0: continue
            jp_gen.copy_to(st0, g); sj.refresh_base()
            seq = list(seq0)
            for k in range(k0, lj_k):
                if k < lj_k - run_n - 1: pad = GamePad(0, 0, 0)
                elif k < lj_k - 1:
                    sx, sy = stick_for_yaw(16384, sj.lakitu_yaw)
                    pad = GamePad(0, sx, sy)
                else:
                    sx, sy = stick_for_yaw(16384, sj.lakitu_yaw)
                    pad = GamePad(0x2000, sx, sy)
                g.step_game(pad); seq.append(pad)
            sx, sy = stick_for_yaw(16384, sj.lakitu_yaw)
            pad = GamePad(0xA000, sx, sy); g.step_game(pad); seq.append(pad)
            if sj.action != 0x03000888: continue
            ay = sj.yaw
            prev_a = True; hits = 0; first_land = None
            for f in range(52):
                k_now = lj_k + 1 + f
                sx, sy = stick_for_yaw(ay + 32768, sj.lakitu_yaw)
                if sj.action == 0x00000479 and not prev_a:
                    if first_land is None: first_land = k_now
                    hits += 1
                    btn = 0xA000; prev_a = True
                else:
                    btn = 0x2000; prev_a = False
                pad = GamePad(btn, sx, sy); g.step_game(pad); seq.append(pad)
                if sj.fvel <= -650 and sj.action == 0x00000479:
                    if best_k700 is None or k_now < best_k700[0]:
                        best_k700 = (k_now, label, lj_k, run_n, first_land, hits, round(sj.fvel,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq])
                        print(f"  *** EARLIEST fv<=-650!! k={k_now} ({label}) lj={lj_k} r={run_n} land={first_land} hits={hits} fv={sj.fvel:.1f} pos={best_k700[7]} ***")
                    break
                if sj.pos[1] < 1300 or sj.pos[0] < -2500: break

if best_k700:
    print("\n=== BEST EARLY WALL-BLJ READY STATE ===", best_k700[:8])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_early_k700.json", "w") as fp:
        json.dump({"k": best_k700[0], "meta": list(best_k700[:8]), "pads": best_k700[8]}, fp)
