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
for k in range(552):
    if k in (541, 543, 546, 548, 550): sts[k] = jp_gen.copy(g)
    g.step_game(v95_pads[142044 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Check what happens on ks=546 (fv=-490.8) and ks=548 (fv=-733.0) when turning to ~25200..25700!
# First print ks=546 for 25 frames with tgt_y=25250!
print("=== Trace ks=546 with tgt_y=25250 ===")
jp_gen.copy_to(sts[546], g); sj.refresh_base()
for _ in range(5): g.step_game(GamePad(0, 0, 0))
for f in range(25):
    sx, sy = stick_for_yaw(25250, sj.lakitu_yaw)
    g.step_game(GamePad(0, sx, sy))
    p = sj.pos
    d2d = math.hypot(p[0] + 5850.0, p[2] - 4950.0)
    if f in (3, 4, 8, 10, 12, 14, 16, 18, 20, 22, 24) or d2d < 600:
        print(f"  f={f:2d}: pos=({p[0]:7.1f},{p[1]:6.1f},{p[2]:7.1f}) fv={sj.fvel:7.1f} yaw={sj.yaw:6d} d2d={d2d:6.1f} act=0x{sj.action:08x}")

# Also test pressing A (0x8000) on f=4 of ks=546 (fv=-485) -> does ACT_JUMP launch immediately at fv=-388?!
print("\n=== Trace ks=546 pressing A on f=4 (launch immediately at fv=-388!) ===")
jp_gen.copy_to(sts[546], g); sj.refresh_base()
for _ in range(5): g.step_game(GamePad(0, 0, 0))
for f in range(25):
    sx, sy = stick_for_yaw(25250, sj.lakitu_yaw)
    btn = 0x8000 if f == 4 else 0
    g.step_game(GamePad(btn, sx, sy))
    p = sj.pos
    d2d = math.hypot(p[0] + 5850.0, p[2] - 4950.0)
    if f in (3, 4, 5, 6, 10, 14, 18, 20, 22, 24) or d2d < 600:
        print(f"  f={f:2d}: pos=({p[0]:7.1f},{p[1]:6.1f},{p[2]:7.1f}) fv={sj.fvel:7.1f} yaw={sj.yaw:6d} d2d={d2d:6.1f} act=0x{sj.action:08x}")

# NOW SWEEP ks in (546, 548) x launch_mode (natural vs A on f=4..8) x fy in 24400..26000 x brake_f (0..10f stick forward/back in air)
# to hit d2d < 120u -> GROUND POUND (or direct air grab!) directly into RR:S4 (-5850, -700, 4950)!!
print("\n=== FULL SWEEP: Direct Sky-BLJ -> RR:S4 Star Grab!! ===")
best = None
for ks in (546, 548):
    for idle_f in (4, 5):
        jp_gen.copy_to(sts[ks], g); sj.refresh_base()
        seq0 = [GamePad(0,0,0) for _ in range(idle_f)]
        for q in seq0: g.step_game(q)
        if sj.action != 0x00000479: continue
        st0 = jp_gen.copy(g)
        for fy in range(24500, 26000, 100):
            for jump_at in (None, 4, 5, 6):
                for air_stick_dir in (0, 1, -1): # 0=neutral, 1=same as fy (slows neg fv), -1=opposite fy (speeds/less decay)
                    jp_gen.copy_to(st0, g); sj.refresh_base()
                    seq = list(seq0)
                    for f in range(30):
                        if sj.action in (0x00000479, 0x04000440):
                            sx, sy = stick_for_yaw(fy, sj.lakitu_yaw)
                            btn = 0x8000 if (jump_at is not None and f == jump_at) else 0
                        else:
                            if air_stick_dir == 0: sx, sy = 0, 0
                            elif air_stick_dir == 1: sx, sy = stick_for_yaw(fy, sj.lakitu_yaw)
                            else: sx, sy = stick_for_yaw(fy + 32768, sj.lakitu_yaw)
                            btn = 0
                        p = GamePad(btn, sx, sy); g.step_game(p); seq.append(p)
                        pos = sj.pos
                        if sj.stars > 91:
                            k_star = ks + len(seq)
                            if best is None or k_star < best[0]:
                                best = (k_star, "DIRECT", ks, idle_f, fy, jump_at, air_stick_dir, tuple(round(v,1) for v in pos), [(z.button,z.stick_x,z.stick_y) for z in seq])
                                print(f"  *** DIRECT STAR GRAB!! k_star={k_star} (+{k_star-313}f!!) ks={ks} fy={fy} ja={jump_at} pos={best[7]} ***")
                            break
                        d2d = math.hypot(pos[0] + 5850.0, pos[2] - 4950.0)
                        if d2d < 220 and pos[1] > -750 and (sj.action & 0x00000800):
                            # Ground Pound!
                            st_gp = jp_gen.copy(g)
                            seq2 = list(seq)
                            for gf in range(52):
                                q = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                                g.step_game(q); seq2.append(q)
                                if sj.stars > 91:
                                    k_star = ks + len(seq2)
                                    if best is None or k_star < best[0]:
                                        best = (k_star, "GP", ks, idle_f, fy, jump_at, air_stick_dir, tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq2])
                                        print(f"  *** GP STAR GRAB!! k_star={k_star} (+{k_star-313}f vs US!!) ks={ks} idle={idle_f} fy={fy} ja={jump_at} asd={air_stick_dir} d2d={d2d:.1f} pos={best[7]} ***")
                                    break
                                if sj.pos[1] < -1180: break
                            break
                        if pos[0] < -6500 or pos[2] > 5600 or pos[1] < -1200: break

if best:
    print("\n*** WINNER ***:", best[:8])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_skyblj_win.json", "w") as fp:
        json.dump({"k_star": best[0], "mode": best[1], "ks": best[2], "meta": list(best[2:8]), "pads": best[8]}, fp)
