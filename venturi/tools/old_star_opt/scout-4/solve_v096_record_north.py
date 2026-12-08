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
for k in range(425): g.step_game(v95_pads[142044 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Walk north to (-950, 1690, -70) until z >= -75, then settle to ACT_IDLE!
seq_idle = []
reached_z = False
k_idle = 472
for k in range(425, 476):
    p = sj.pos
    if not reached_z and p[2] < -78.0:
        ang = int(round(math.atan2(-960.0 - p[0], -60.0 - p[2]) * 32768.0 / math.pi))
        sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
        pad = GamePad(0, sx, sy)
    else:
        reached_z = True
        pad = GamePad(0, 0, 0)
    g.step_game(pad); seq_idle.append(pad)
    if reached_z and sj.action == 0x0c400201:
        k_idle = k + 1
        print(f"y1690 NORTH ACT_IDLE at k={k_idle}: pos={tuple(round(v,1) for v in sj.pos)} yaw={sj.yaw}")
        break
st_idle = jp_gen.copy(g)

# 1. Sweep lj_k in 478..495, run_n in (4, 6, 8) with aim_yaw=15784/16384 to reach x=-1576, z~-70 with fv <= -620!
cands = []
for lj_k in range(478, 496):
    for run_n in (4, 6, 8):
        if lj_k - run_n - 1 < k_idle: continue
        for aim_yaw in (15784, 16384):
            jp_gen.copy_to(st_idle, g); sj.refresh_base()
            seq = list(seq_idle)
            for k in range(k_idle, lj_k):
                if k < lj_k - run_n - 1: pad = GamePad(0, 0, 0)
                elif k < lj_k - 1:
                    sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
                    pad = GamePad(0, sx, sy)
                else:
                    sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
                    pad = GamePad(0x2000, sx, sy)
                g.step_game(pad); seq.append(pad)
            sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
            pad = GamePad(0xA000, sx, sy); g.step_game(pad); seq.append(pad)
            if sj.action != 0x03000888: continue
            ay = sj.yaw
            prev_a = True; hits = 0; first_land = None
            for f in range(56):
                k_now = lj_k + 1 + f
                sx, sy = stick_for_yaw(ay + 32768, sj.lakitu_yaw)
                if sj.action == 0x00000479 and not prev_a:
                    if first_land is None: first_land = k_now
                    hits += 1
                    btn = 0xA000; prev_a = True
                else:
                    btn = 0x2000; prev_a = False
                pad = GamePad(btn, sx, sy); g.step_game(pad); seq.append(pad)
                if -1200 <= sj.fvel <= -600 and sj.action == 0x00000479 and abs(sj.pos[0] + 1576.0) < 2.0:
                    cands.append((k_now, lj_k, run_n, aim_yaw, first_land, hits, sj.fvel, sj.pos, jp_gen.copy(g), list(seq)))
                if sj.fvel <= -1300 or sj.pos[1] < 1300 or sj.pos[0] < -2500: break

cands.sort(key=lambda x: x[0])
print(f"Found {len(cands)} early NORTH wall-BLJ launch states! Top 10:")
for c in cands[:10]:
    print(f"  k={c[0]} lj={c[1]} r={c[2]} ay={c[3]} land={c[4]} hits={c[5]} fv={c[6]:.1f} pos={tuple(round(v,1) for v in c[7])}")

# 2. Dial exact launch -> GP grab of RR:S4!
best = None
for (ks, lj_k, run_n, aim_yaw, first_land, hits, fv0, pos0, st_k, seq_k) in cands[:35]:
    if best is not None and ks + 55 >= best[0]: continue
    jp_gen.copy_to(st_k, g); sj.refresh_base()
    seq0 = list(seq_k)
    for _ in range(5):
        p = GamePad(0, 0, 0); g.step_game(p); seq0.append(p)
    st0 = jp_gen.copy(g)
    for fy in range(25200, 26000, 30):
        jp_gen.copy_to(st0, g); sj.refresh_base()
        seq_l = list(seq0)
        launched = False
        for lf in range(7):
            sx, sy = stick_for_yaw(fy, sj.lakitu_yaw)
            p = GamePad(0, sx, sy); g.step_game(p); seq_l.append(p)
            if sj.action & 0x00000800:
                launched = True; break
        if not launched: continue
        if not (24000 <= sj.yaw <= 27500 and sj.fvel < -550): continue
        st_l = jp_gen.copy(g)
        for air_ang in (-28672, -26624, -30720, -24576, 0, 25600, -16384):
            jp_gen.copy_to(st_l, g); sj.refresh_base()
            seq_a = list(seq_l)
            for af in range(13):
                sx, sy = stick_for_yaw(air_ang, sj.lakitu_yaw) if air_ang != 0 else (0, 0)
                p = GamePad(0, sx, sy); g.step_game(p); seq_a.append(p)
                pos = sj.pos
                d2d = math.hypot(pos[0] + 5850.0, pos[2] - 4950.0)
                if d2d < 130 and pos[1] > -750:
                    st_gp = jp_gen.copy(g); seq_gp = list(seq_a)
                    for gf in range(62):
                        q = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                        g.step_game(q); seq_gp.append(q)
                        if sj.stars > 91:
                            k_star = 425 + len(seq_gp)
                            if best is None or k_star < best[0] or (k_star == best[0] and d2d < best[6]):
                                best = (k_star, ks, lj_k, run_n, fy, air_ang, round(d2d,1), round(fv0,1), tuple(round(v,1) for v in pos), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_gp])
                                print(f"  *** BOOM!! SUB-605 RECORD GRAB!! k_star={k_star} (+{k_star-313}f vs US, -{1144-k_star}f vs coin100!) ks={ks} lj={lj_k} fv0={fv0:.1f} fy={fy} ang={air_ang} d2d={d2d:.1f} star={best[9]} ***")
                            break
                        if sj.pos[1] < -1180: break
                    jp_gen.copy_to(st_gp, g); sj.refresh_base()
                if pos[0] < -6800 or pos[2] > 6000: break

if best:
    print("\n*** NEW RECORD V096 EARLY SKY-BLJ WINNER ***:", best[:10])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_early_record.json", "w") as fp:
        json.dump({"k_star": best[0], "start_k": 425, "meta": list(best[:10]), "pads": best[10]}, fp)
