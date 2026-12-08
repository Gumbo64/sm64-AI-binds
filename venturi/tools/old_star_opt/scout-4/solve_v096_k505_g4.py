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

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Reach (-1027, 1690, -246) ACT_IDLE as early as possible (by k=468!)
seq_base = []
for k in range(445, 470):
    p = sj.pos
    if k < 458:
        ang = int(round(math.atan2(-1027.0 - p[0], -246.0 - p[2]) * 32768.0 / math.pi))
        sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
        pad = GamePad(0, sx, sy)
    else:
        pad = GamePad(0, 0, 0)
    g.step_game(pad); seq_base.append(pad)
st470 = jp_gen.copy(g)
print(f"k=470: pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.1f} yaw={sj.yaw} act={sj.action:#010x}")

best = None
# Sweep lj_k in 478..497, run_n in (4, 6, 8, 10), aim_yaw in 24900..25600!
for lj_k in range(478, 498, 2):
    for run_n in (5, 7, 9):
        if lj_k - run_n - 1 < 470: continue
        for aim_yaw in range(25050, 25550, 60):
            jp_gen.copy_to(st470, g); sj.refresh_base()
            seq = list(seq_base)
            for k in range(470, lj_k):
                if k < lj_k - run_n - 1:
                    pad = GamePad(0, 0, 0)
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
            actual_yaw = sj.yaw
            if not (24800 <= actual_yaw <= 25800): continue
            prev_a = True
            blj_hits = 0; min_fv = 0.0; first_land = None
            for f in range(48):
                k_now = lj_k + 1 + f
                sx, sy = stick_for_yaw(actual_yaw + 32768, sj.lakitu_yaw)
                if sj.action == 0x00000479 and not prev_a:
                    if first_land is None: first_land = k_now
                    blj_hits += 1
                    # Also test RELEASING into ACT_FREEFALL (g=-4.0!) right here if fv < -140!
                    if sj.fvel < -140:
                        st_ff = jp_gen.copy(g); seq_ff = list(seq)
                        # Wait 5 idle frames -> ACT_WALKING with aim_yaw -> slides off into ACT_FREEFALL (g=-4.0)!
                        for wf in range(5):
                            q = GamePad(0, 0, 0); g.step_game(q); seq_ff.append(q)
                        for rf in range(58):
                            if sj.action in (0x00000479, 0x04000440):
                                rsx, rsy = stick_for_yaw(actual_yaw, sj.lakitu_yaw)
                            else:
                                # Air steer gently toward (-5850, 4950)
                                p = sj.pos
                                rsx, rsy = (0, 0)
                            q = GamePad(0, rsx, rsy); g.step_game(q); seq_ff.append(q)
                            if sj.stars > 91:
                                k_star = 445 + len(seq_ff)
                                if best is None or k_star < best[0]:
                                    best = (k_star, "FREEFALL_G4", lj_k, run_n, actual_yaw, first_land, blj_hits, round(sj.fvel,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_ff])
                                    print(f"  *** BOOM!! G4 FREEFALL GRAB!! k_star={k_star} (+{k_star-313}f!!) lj={lj_k} r={run_n} yaw={actual_yaw} land={first_land} blj={blj_hits} pos={best[8]} ***")
                                break
                            p = sj.pos
                            d2d = math.hypot(p[0]+5850, p[2]-4950)
                            if d2d < 140 and p[1] > -750 and (sj.action & 0x00000800):
                                st_gp = jp_gen.copy(g); seq_gp = list(seq_ff)
                                for gf in range(55):
                                    gq = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                                    g.step_game(gq); seq_gp.append(gq)
                                    if sj.stars > 91:
                                        k_star = 445 + len(seq_gp)
                                        if best is None or k_star < best[0]:
                                            best = (k_star, "FF_THEN_GP", lj_k, run_n, actual_yaw, first_land, blj_hits, round(d2d,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_gp])
                                            print(f"  *** BOOM!! FF+GP GRAB!! k_star={k_star} (+{k_star-313}f!!) lj={lj_k} r={run_n} yaw={actual_yaw} land={first_land} blj={blj_hits} d2d={d2d:.1f} pos={best[8]} ***")
                                        break
                                    if sj.pos[1] < -1180: break
                                jp_gen.copy_to(st_gp, g); sj.refresh_base()
                            if p[0] < -7200 or p[2] > 6600 or p[1] < -1300: break
                        jp_gen.copy_to(st_ff, g); sj.refresh_base()
                    btn = 0xA000; prev_a = True
                else:
                    btn = 0x2000; prev_a = False
                pad = GamePad(btn, sx, sy); g.step_game(pad); seq.append(pad)
                if sj.fvel < min_fv: min_fv = sj.fvel
                # Also check natural fly-off in ACT_LONG_JUMP with air steer + GP!
                if sj.fvel < -150 and (sj.action & 0x00000800):
                    st_fly = jp_gen.copy(g)
                    for air_mode in (0, -28672, 25260, -7500):
                        jp_gen.copy_to(st_fly, g); sj.refresh_base()
                        seq_r = list(seq)
                        for rf in range(55):
                            if air_mode == 0: q = GamePad(0, 0, 0)
                            else:
                                asx, asy = stick_for_yaw(air_mode, sj.lakitu_yaw)
                                q = GamePad(0, asx, asy)
                            g.step_game(q); seq_r.append(q)
                            if sj.stars > 91:
                                k_star = 445 + len(seq_r)
                                if best is None or k_star < best[0]:
                                    best = (k_star, "LJ_DIRECT", lj_k, run_n, actual_yaw, first_land, blj_hits, round(min_fv,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_r])
                                    print(f"  *** BOOM!! LJ DIRECT GRAB!! k_star={k_star} (+{k_star-313}f!!) lj={lj_k} r={run_n} yaw={actual_yaw} land={first_land} blj={blj_hits} fv={min_fv:.1f} ***")
                                break
                            p = sj.pos
                            d2d = math.hypot(p[0]+5850, p[2]-4950)
                            if d2d < 135 and p[1] > -750 and (sj.action & 0x00000800):
                                st_gp = jp_gen.copy(g); seq_gp = list(seq_r)
                                for gf in range(56):
                                    gq = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                                    g.step_game(gq); seq_gp.append(gq)
                                    if sj.stars > 91:
                                        k_star = 445 + len(seq_gp)
                                        if best is None or k_star < best[0]:
                                            best = (k_star, "LJ_GP", lj_k, run_n, actual_yaw, first_land, blj_hits, round(d2d,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_gp])
                                            print(f"  *** BOOM!! LJ+GP GRAB!! k_star={k_star} (+{k_star-313}f!!) lj={lj_k} r={run_n} yaw={actual_yaw} land={first_land} blj={blj_hits} fv={min_fv:.1f} d2d={d2d:.1f} pos={best[8]} ***")
                                        break
                                    if sj.pos[1] < -1180: break
                                jp_gen.copy_to(st_gp, g); sj.refresh_base()
                            if p[0] < -7200 or p[2] > 6600 or p[1] < -1300: break
                    jp_gen.copy_to(st_fly, g); sj.refresh_base()
                if sj.pos[1] < 1300 or sj.pos[0] < -2500: break
            if blj_hits >= 7:
                print(f"  7+BLJ! lj={lj_k} r={run_n} yaw={actual_yaw} land={first_land} hits={blj_hits} min_fv={min_fv:.1f}")

if best:
    print("\n*** BEST EARLY BLJ WINNER ***:", best[:9])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_early_best.json", "w") as fp:
        json.dump({"k_star": best[0], "mode": best[1], "meta": list(best[2:9]), "pads": best[9]}, fp)
