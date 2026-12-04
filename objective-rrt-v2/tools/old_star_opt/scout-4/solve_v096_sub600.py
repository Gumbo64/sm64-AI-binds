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

# Same exact z=-38.3 setup as task-1794!
seq_idle = []
reached_z = False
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
        break
st_idle = jp_gen.copy(g)

# Collect best (ks, fv0) per (fv_bucket) for lj_k in 480..486!
cands = []
for lj_k in range(480, 487):
    for run_n in (4, 6, 8):
        jp_gen.copy_to(st_idle, g); sj.refresh_base()
        seq = list(seq_idle)
        for k in range(k_idle, lj_k):
            if k < lj_k - run_n - 1: pad = GamePad(0, 0, 0)
            elif k < lj_k - 1:
                sx, sy = stick_for_yaw(15784, sj.lakitu_yaw); pad = GamePad(0, sx, sy)
            else:
                sx, sy = stick_for_yaw(15784, sj.lakitu_yaw); pad = GamePad(0x2000, sx, sy)
            g.step_game(pad); seq.append(pad)
        sx, sy = stick_for_yaw(15784, sj.lakitu_yaw)
        pad = GamePad(0xA000, sx, sy); g.step_game(pad); seq.append(pad)
        if sj.action != 0x03000888: continue
        ay = sj.yaw; prev_a = True
        for f in range(56):
            k_now = lj_k + 1 + f
            sx, sy = stick_for_yaw(ay + 32768, sj.lakitu_yaw)
            if sj.action == 0x00000479 and not prev_a:
                btn = 0xA000; prev_a = True
            else:
                btn = 0x2000; prev_a = False
            pad = GamePad(btn, sx, sy); g.step_game(pad); seq.append(pad)
            if -1600 <= sj.fvel <= -580 and sj.action == 0x00000479 and abs(sj.pos[0] + 1576.0) < 2.0:
                cands.append((k_now, lj_k, run_n, sj.fvel, jp_gen.copy(g), list(seq)))
            if sj.fvel < -1700 or sj.pos[1] < 1300: break

# Deduplicate to top 24 unique (k_now, int(fv/50)) prioritizing fastest ks + highest speed!
seen = set(); filt = []
cands.sort(key=lambda x: (x[0] + 6600.0/abs(x[3]), x[0]))
for c in cands:
    key = (c[0], int(c[3] // 40))
    if key in seen: continue
    seen.add(key); filt.append(c)
print(f"Testing {len(filt[:24])} top speed-ranked wall-BLJ states (est earliest first):")
for c in filt[:8]:
    print(f"  ks={c[0]} lj={c[1]} r={c[2]} fv0={c[3]:.1f} est_flight={6600/abs(c[3]):.1f}f")

best = None
for (ks, lj_k, run_n, fv0, st_k, seq_k) in filt[:24]:
    for idle_n in (3, 4, 5):
        jp_gen.copy_to(st_k, g); sj.refresh_base()
        seq0 = list(seq_k)
        for _ in range(idle_n):
            p = GamePad(0, 0, 0); g.step_game(p); seq0.append(p)
        st0 = jp_gen.copy(g)
        for fy in range(25050, 25850, 40):
            jp_gen.copy_to(st0, g); sj.refresh_base()
            seq_l = list(seq0)
            launched = False
            for lf in range(7):
                sx, sy = stick_for_yaw(fy, sj.lakitu_yaw)
                p = GamePad(0, sx, sy); g.step_game(p); seq_l.append(p)
                if sj.action & 0x00000800:
                    launched = True; break
            if not launched: continue
            if not (24000 <= sj.yaw <= 27500 and sj.fvel < -500): continue
            st_l = jp_gen.copy(g)
            for air_ang in (-28672, -24576, -32768, 0, 25400, -16384):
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
                                    best = (k_star, ks, lj_k, run_n, idle_n, fy, round(d2d,1), round(fv0,1), tuple(round(v,1) for v in pos), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_gp])
                                    print(f"  *** SUB-600!! k_star={k_star} (+{k_star-313}f vs US, -{1144-k_star}f vs coin100!) ks={ks} i={idle_n} fv0={fv0:.1f} fy={fy} ang={air_ang} d2d={d2d:.1f} star={best[9]} ***")
                                break
                            if sj.pos[1] < -1180: break
                        jp_gen.copy_to(st_gp, g); sj.refresh_base()
                    if pos[0] < -6800 or pos[2] > 6000: break

if best:
    print("\n*** ABSOLUTE BEST V096 SKY-BLJ WINNER ***:", best[:10])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_best_sub600.json", "w") as fp:
        json.dump({"k_star": best[0], "start_k": 425, "meta": list(best[:10]), "pads": best[10]}, fp)
