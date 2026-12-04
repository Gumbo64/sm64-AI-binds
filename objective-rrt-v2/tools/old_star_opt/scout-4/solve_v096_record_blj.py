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
# Start at k=425 where v95 is ALREADY on y=1690 at (-1030.4, 1690.0, -253.2)!!
for k in range(425): g.step_game(v95_pads[142044 + k])
print(f"k=425: pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.1f} yaw={sj.yaw} act={sj.action:#010x}")

# Let Mario hit ACT_IDLE right on (-1030, 1690, -253) — takes ~6 frames!
seq_idle = []
for k in range(425, 450):
    pad = GamePad(0, 0, 0); g.step_game(pad); seq_idle.append(pad)
    if sj.action == 0x0c400201:
        k_idle = k + 1
        print(f"y1690 ACT_IDLE at k={k_idle}: pos={tuple(round(v,1) for v in sj.pos)} yaw={sj.yaw}")
        break
st_idle = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# 1. Find ALL early wall-BLJ states (lj_k in 470..488) that reach fv <= -620 at x=-1576!
cands = []
for lj_k in range(470, 489):
    for run_n in (4, 6, 8):
        if lj_k - run_n - 1 < k_idle: continue
        jp_gen.copy_to(st_idle, g); sj.refresh_base()
        seq = list(seq_idle)
        for k in range(k_idle, lj_k):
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
            if sj.fvel <= -600 and sj.action == 0x00000479 and abs(sj.pos[0] + 1576.0) < 2.0:
                cands.append((k_now, lj_k, run_n, first_land, hits, sj.fvel, sj.pos, jp_gen.copy(g), list(seq)))
                if sj.fvel <= -1300: break
            if sj.pos[1] < 1300 or sj.pos[0] < -2500: break

cands.sort(key=lambda x: x[0])
print(f"Found {len(cands)} early wall-BLJ launch states! Top 10 earliest:")
for c in cands[:10]:
    print(f"  k={c[0]} lj={c[1]} r={c[2]} land={c[3]} hits={c[4]} fv={c[5]:.1f} pos={tuple(round(v,1) for v in c[6])}")

# 2. From the top 25 earliest wall-BLJ states (with fv in [-1200..-600]), dial exact launch -> GP grab of RR:S4!
best = None
for (ks, lj_k, run_n, first_land, hits, fv0, pos0, st_k, seq_k) in cands[:30]:
    if not (-1300 <= fv0 <= -600): continue
    if best is not None and ks + 55 >= best[0]: continue
    jp_gen.copy_to(st_k, g); sj.refresh_base()
    # Wait 5 idle frames to enter ACT_WALKING
    seq0 = list(seq_k)
    for _ in range(5):
        p = GamePad(0, 0, 0); g.step_game(p); seq0.append(p)
    st0 = jp_gen.copy(g)
    # Note: from (-1576, z=-253) to (-5850, 4950): dx=-4274, dz=+5203 -> target yaw = atan2(+4274, -5203) = 25667!!
    # EVEN BETTER!! AT z=-253, THE TARGET YAW IS 25667 — RIGHT AT THE NATURAL LAUNCH YAW 25633!!
    for fy in range(24800, 26300, 40):
        jp_gen.copy_to(st0, g); sj.refresh_base()
        seq_l = list(seq0)
        launched = False
        for lf in range(8):
            sx, sy = stick_for_yaw(fy, sj.lakitu_yaw)
            p = GamePad(0, sx, sy); g.step_game(p); seq_l.append(p)
            if sj.action & 0x00000800:
                launched = True; break
        if not launched: continue
        if not (24000 <= sj.yaw <= 27500 and sj.fvel < -550): continue
        st_l = jp_gen.copy(g)
        for air_ang in (-28672, -26624, -30720, -24576, 0, 25600, -7500):
            jp_gen.copy_to(st_l, g); sj.refresh_base()
            seq_a = list(seq_l)
            for af in range(13):
                sx, sy = stick_for_yaw(air_ang, sj.lakitu_yaw) if air_ang != 0 else (0, 0)
                p = GamePad(0, sx, sy); g.step_game(p); seq_a.append(p)
                pos = sj.pos
                d2d = math.hypot(pos[0] + 5850.0, pos[2] - 4950.0)
                if d2d < 135 and pos[1] > -750:
                    st_gp = jp_gen.copy(g); seq_gp = list(seq_a)
                    for gf in range(62):
                        q = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                        g.step_game(q); seq_gp.append(q)
                        if sj.stars > 91:
                            k_star = 425 + len(seq_gp)
                            if best is None or k_star < best[0] or (k_star == best[0] and d2d < best[6]):
                                best = (k_star, ks, lj_k, run_n, fy, air_ang, round(d2d,1), round(fv0,1), tuple(round(v,1) for v in pos), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_gp])
                                print(f"  *** BOOM!! EARLY SKY-BLJ GRAB!! k_star={k_star} (+{k_star-313}f vs US, -{1144-k_star}f vs coin100!) ks={ks} lj={lj_k} fv0={fv0:.1f} fy={fy} ang={air_ang} d2d={d2d:.1f} star={best[9]} ***")
                            break
                        if sj.pos[1] < -1180: break
                    jp_gen.copy_to(st_gp, g); sj.refresh_base()
                if pos[0] < -6800 or pos[2] > 6000: break

if best:
    print("\n*** NEW RECORD V096 EARLY SKY-BLJ WINNER ***:", best[:10])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_early_record.json", "w") as fp:
        json.dump({"k_star": best[0], "start_k": 425, "meta": list(best[:10]), "pads": best[10]}, fp)
