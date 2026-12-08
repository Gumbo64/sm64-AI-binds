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

# Walk off onto s118 at k=445..464 -> wait to ACT_IDLE by k=480!
seq_idle = []
for k in range(445, 480):
    p = sj.pos
    if k < 464:
        ang = int(round(math.atan2(-1020.0 - p[0], -230.0 - p[2]) * 32768.0 / math.pi))
        sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
        pad = GamePad(0, sx, sy)
    else:
        pad = GamePad(0, 0, 0)
    g.step_game(pad); seq_idle.append(pad)
st480 = jp_gen.copy(g)

best = None
# Sweep lj_k in 486..502 and aim_yaw in 24800..25600!
for lj_k in range(486, 503, 2):
    for aim_yaw in range(24850, 25600, 75):
        jp_gen.copy_to(st480, g); sj.refresh_base()
        seq = list(seq_idle)
        for k in range(480, lj_k):
            if k < lj_k - 5:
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
        if sj.action != 0x03000888:
            continue
        actual_yaw = sj.yaw
        # Proper rising-edge A mash on ACT_LONG_JUMP_LAND (0x0479)!!
        prev_a = True
        blj_hits = 0; min_fv = 0.0; first_land = None
        for f in range(45):
            k_now = lj_k + 1 + f
            sx, sy = stick_for_yaw(actual_yaw + 32768, sj.lakitu_yaw)
            if sj.action == 0x00000479 and not prev_a:
                if first_land is None: first_land = k_now
                blj_hits += 1
                btn = 0xA000; prev_a = True
            else:
                btn = 0x2000; prev_a = False
            pad = GamePad(btn, sx, sy); g.step_game(pad); seq.append(pad)
            if sj.fvel < min_fv: min_fv = sj.fvel
            # Whenever fv < -135, test releasing into freefall / air-steer / GP right from HERE!
            if sj.fvel < -135:
                st_rel = jp_gen.copy(g); seq_r = list(seq)
                min_d = 99999.0; mp = None; mf = -1
                for rf in range(52):
                    # Try neutral stick (pure ballistic flight straight along actual_yaw!)
                    q = GamePad(0, 0, 0); g.step_game(q); seq_r.append(q)
                    if sj.stars > 91:
                        k_star = 445 + len(seq_r)
                        if best is None or k_star < best[0]:
                            best = (k_star, "FREEFALL_K505", lj_k, actual_yaw, first_land, blj_hits, round(sj.fvel,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_r])
                            print(f"  *** BOOM!! DIRECT FREEFALL GRAB!! k_star={k_star} (+{k_star-313}f!!) lj={lj_k} yaw={actual_yaw} land={first_land} blj={blj_hits} fv={min_fv:.1f} pos={best[7]} ***")
                        break
                    p = sj.pos
                    d2d = math.hypot(p[0]+5850, p[2]-4950)
                    if d2d < min_d: min_d = d2d; mp = p; mf = rf
                    if d2d < 140 and p[1] > -750 and (sj.action & 0x00000800):
                        st_gp = jp_gen.copy(g); seq_gp = list(seq_r)
                        for gf in range(56):
                            gq = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                            g.step_game(gq); seq_gp.append(gq)
                            if sj.stars > 91:
                                k_star = 445 + len(seq_gp)
                                if best is None or k_star < best[0]:
                                    best = (k_star, "GP_K505", lj_k, actual_yaw, first_land, blj_hits, round(d2d,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_gp])
                                    print(f"  *** BOOM!! EARLY GP GRAB!! k_star={k_star} (+{k_star-313}f!!) lj={lj_k} yaw={actual_yaw} land={first_land} blj={blj_hits} fv={min_fv:.1f} d2d={d2d:.1f} pos={best[7]} ***")
                                break
                            if sj.pos[1] < -1180: break
                        jp_gen.copy_to(st_gp, g); sj.refresh_base()
                    if p[0] < -7200 or p[2] > 6600 or p[1] < -1300: break
                if min_d < 400:
                    print(f"    near: lj={lj_k} yaw={actual_yaw} land={first_land} blj={blj_hits} fv={min_fv:.1f} min_d={min_d:.0f} rf={mf} mp={tuple(round(v,1) for v in mp)}")
                jp_gen.copy_to(st_rel, g); sj.refresh_base()
            if sj.pos[1] < 1300 or sj.pos[0] < -2500: break
        if blj_hits >= 2 and min_fv < -50:
            print(f"  BLJ! lj={lj_k} yaw={actual_yaw} land_k={first_land} hits={blj_hits} min_fv={min_fv:.1f} end={tuple(round(v,1) for v in sj.pos)}")

if best:
    print("\n*** K505 EARLY BLJ WINNER ***:", best[:8])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_k505_win.json", "w") as fp:
        json.dump({"k_star": best[0], "mode": best[1], "meta": list(best[2:8]), "pads": best[8]}, fp)
