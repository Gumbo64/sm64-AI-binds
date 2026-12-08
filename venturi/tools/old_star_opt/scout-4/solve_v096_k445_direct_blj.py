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
for k in range(470): g.step_game(v95_pads[142044 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Start from k=470 on y=1690, walk off onto s118 at k=470..483, land at k=486.
# To snap to aim_yaw (~+25150) cleanly without walking off the west edge:
# Wait on s118 until ACT_IDLE (k=492), wait 1 more frame? No: earlier at k=496 Mario was ACT_FREEFALL_LAND_STOP (0x0c000232),
# and in SM64, ACT_FREEFALL_LAND_STOP -> ACT_WALKING does NOT snap yaw if you turn >90deg? Let's just use ACT_IDLE (wait until act == 0x0c400201)
# OR walk off at k=470 facing +25150! Wait: let's jump ONTO s118 at k=478 -> land at k=485 -> reach ACT_IDLE -> test instant snap!
seq_base = []
for k in range(470, 483):
    p = sj.pos
    ang = int(round(math.atan2(-1150.0 - p[0], -160.0 - p[2]) * 32768.0 / math.pi))
    sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
    pad = GamePad(0, sx, sy)
    g.step_game(pad); seq_base.append(pad)
# Wait until ACT_IDLE? Check what frame ACT_IDLE happens!
# Even faster: press A+stick or wait! Let's check exact frame Mario hits ACT_IDLE on s118!
for k in range(483, 505):
    pad = GamePad(0, 0, 0); g.step_game(pad); seq_base.append(pad)
    if sj.action == 0x0c400201:
        print(f"Reached ACT_IDLE at k={k+1}: pos={tuple(round(v,1) for v in sj.pos)} yaw={sj.yaw}")
        k_idle = k + 1
        break
st_idle = jp_gen.copy(g)

# WAIT A SECOND! If we start from k=485 on y=1690 (where v95 is ALREADY at (-1034, 1690, -186) yaw=+509!),
# we can simply do a LONG JUMP at k=490..495 from y=1690 (where yaw=+25150 is reached in 6f from k=485 if we turn from k=445!)
# Let's test BOTH: (A) from k=445 on y=1690 (ALREADY yaw=+20480!!), walk to (-1020, 1690, -250) and LJ directly onto s118 at k=505!!
g2 = jp_gen.create_game()
sj2 = jp_core.FastState(g2, jp_core.JP)
for i in range(143102): g2.step_game(v96_pads[i])
for k in range(445): g2.step_game(v95_pads[142044 + k])
st445 = jp_gen.copy(g2)

# Check how fast we can get to (-1020, 1690, -200) facing +25150, then LJ off the west edge onto s118 at k=505!
# Wait: at k=445 Mario is at (-990.8, 1690.0, -456.5) yaw=20480.
# Walk NORTH (yaw=0) to (-1020, 1690, -140) by k=472, stop to ACT_IDLE (or turn +0 -> +12000 -> +25150 while walking SE to (-950, -220)),
# then at k=lj_k (484..496), Z -> Z+A LONG JUMP facing aim_yaw (~25150) -> reverse fv < 0 in air -> LAND ON s118 at k=505!!
best = None
for lj_k in range(482, 499, 2):
    for aim_yaw in range(24400, 25800, 140):
        jp_gen.copy_to(st445, g2); sj2.refresh_base()
        seq = []
        for k in range(445, lj_k):
            p = sj2.pos
            if k < lj_k - 14:
                # Walk to (-1020, -100) so we have room to run SE (+x, -z) before LJ!
                ang = int(round(math.atan2(-1015.0 - p[0], -100.0 - p[2]) * 32768.0 / math.pi))
                sx, sy = stick_for_yaw(ang, sj2.lakitu_yaw)
                pad = GamePad(0, sx, sy)
            elif k < lj_k - 10:
                # Stop/slow down or turn smoothly via +12000 -> aim_yaw
                sx, sy = stick_for_yaw(14000, sj2.lakitu_yaw)
                pad = GamePad(0, sx, sy)
            elif k < lj_k - 1:
                sx, sy = stick_for_yaw(aim_yaw, sj2.lakitu_yaw)
                pad = GamePad(0, sx, sy)
            else:
                sx, sy = stick_for_yaw(aim_yaw, sj2.lakitu_yaw)
                pad = GamePad(0x2000, sx, sy)
            g2.step_game(pad); seq.append(pad)
        sx, sy = stick_for_yaw(aim_yaw, sj2.lakitu_yaw)
        pad = GamePad(0xA000, sx, sy); g2.step_game(pad); seq.append(pad)
        if sj2.action != 0x03000888:
            continue
        # Hold backward (aim_yaw + 32768) in air! Whenever ACT_LONG_JUMP_LAND (0x0479), press Z+A!
        blj_hits = 0; min_fv = 0.0; first_land = None
        for f in range(50):
            k_now = lj_k + 1 + f
            sx, sy = stick_for_yaw(aim_yaw + 32768, sj2.lakitu_yaw)
            if sj2.action == 0x00000479:
                if first_land is None: first_land = k_now
                blj_hits += 1
                btn = 0xA000
            elif sj2.action == 0x03000888:
                btn = 0x2000
            else:
                btn = 0
            pad = GamePad(btn, sx, sy); g2.step_game(pad); seq.append(pad)
            if sj2.fvel < min_fv: min_fv = sj2.fvel
            if sj2.fvel < -120 and (sj2.action & 0x00000800):
                st_fly = jp_gen.copy(g2); seq_r = list(seq)
                min_d = 99999.0; mp = None; mf = -1
                for rf in range(55):
                    q = GamePad(0, 0, 0); g2.step_game(q); seq_r.append(q)
                    if sj2.stars > 91:
                        k_star = 445 + len(seq_r)
                        if best is None or k_star < best[0]:
                            best = (k_star, "FREEFALL_K505", lj_k, aim_yaw, first_land, blj_hits, round(min_fv,1), tuple(round(v,1) for v in sj2.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_r])
                            print(f"  *** OMG!! K505 DIRECT FREEFALL GRAB!! k_star={k_star} (+{k_star-313}f!!) lj={lj_k} yaw={aim_yaw} land={first_land} blj={blj_hits} fv={min_fv:.1f} pos={best[7]} ***")
                        break
                    p = sj2.pos
                    d2d = math.hypot(p[0]+5850, p[2]-4950)
                    if d2d < min_d: min_d = d2d; mp = p; mf = rf
                    if d2d < 150 and p[1] > -750 and (sj2.action & 0x00000800):
                        st_gp = jp_gen.copy(g2); seq_gp = list(seq_r)
                        for gf in range(56):
                            gq = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                            g2.step_game(gq); seq_gp.append(gq)
                            if sj2.stars > 91:
                                k_star = 445 + len(seq_gp)
                                if best is None or k_star < best[0]:
                                    best = (k_star, "GP_K505", lj_k, aim_yaw, first_land, blj_hits, round(d2d,1), tuple(round(v,1) for v in sj2.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_gp])
                                    print(f"  *** OMG!! K505 GP GRAB!! k_star={k_star} (+{k_star-313}f!!) lj={lj_k} yaw={aim_yaw} land={first_land} blj={blj_hits} fv={min_fv:.1f} d2d={d2d:.1f} pos={best[7]} ***")
                                break
                            if sj2.pos[1] < -1180: break
                        jp_gen.copy_to(st_gp, g2); sj2.refresh_base()
                    if p[0] < -7200 or p[2] > 6600 or p[1] < -1300: break
                if min_d < 800:
                    print(f"    near: lj={lj_k} yaw={aim_yaw} land={first_land} blj={blj_hits} fv={min_fv:.1f} min_d={min_d:.0f} rf={mf} mp={tuple(round(v,1) for v in mp)}")
                jp_gen.copy_to(st_fly, g2); sj2.refresh_base()
            if sj2.pos[1] < 1300 or sj2.pos[0] < -2500: break
        if blj_hits >= 2:
            print(f"  BLJ! lj={lj_k} yaw={aim_yaw} land_k={first_land} hits={blj_hits} min_fv={min_fv:.1f} end={tuple(round(v,1) for v in sj2.pos)}")

if best:
    print("\n*** K505 EARLY BLJ WINNER ***:", best[:8])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_k505_win.json", "w") as fp:
        json.dump({"k_star": best[0], "mode": best[1], "meta": list(best[2:8]), "pads": best[8]}, fp)
