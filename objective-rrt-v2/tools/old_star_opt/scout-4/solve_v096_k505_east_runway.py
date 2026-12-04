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
# Start at k=445: Mario is on y=1690 at (-990.8, 1690.0, -456.5), yaw=20480.
# Walk onto s118 at k=460..476 (aiming for s118's CENTER/EAST side (-980, -240) instead of west side (-1150)!)
for k in range(445): g.step_game(v95_pads[142044 + k])
st445 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Drop from (-1038, 1690, -250) with TINY west speed so Mario drops straight down onto s118's EAST-SOUTH corner at k=478!
seq_base = []
for k in range(445, 488):
    p = sj.pos
    if k < 462:
        # Walk to (-1032, -250)
        ang = int(round(math.atan2(-1032.0 - p[0], -250.0 - p[2]) * 32768.0 / math.pi))
        sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
        pad = GamePad(0, sx, sy)
    elif k < 466:
        # Gently step off west edge (-x) so we drop straight onto s118's EAST half!
        sx, sy = stick_for_yaw(-16384, sj.lakitu_yaw, 90)
        pad = GamePad(0, sx, sy)
    elif k == 466:
        # Ground pound straight down onto s118's SE corner!
        pad = GamePad(0x2000, 0, 0)
    else:
        # Stop! Wait to land on s118 and hit ACT_IDLE!
        pad = GamePad(0, 0, 0)
    g.step_game(pad); seq_base.append(pad)
    if k in (465, 472, 478, 483, 487):
        fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
        print(f"  k={k+1}: pos={tuple(round(v,1) for v in sj.pos)} fh={fh:.1f} fv={sj.fvel:.1f} yaw={sj.yaw} act={sj.action:#010x}")
st488 = jp_gen.copy(g)

# Now from k=488 (ACT_IDLE on s118's EAST-SOUTH side!), walk SE (aim_yaw) for se_walk frames (4..14f), Z (1f), Z+A -> LJ!
# Reverse in air -> land on s118 at k=505..522 with FULL 500u diagonal runway -> BLJ straight into RR:S4!!
best = None
for se_walk in (5, 8, 11, 14):
    for wait_f in (0, 2, 4, 6, 8):
        lj_k = 488 + wait_f + se_walk + 1
        if lj_k > 506: continue
        for aim_yaw in range(24900, 25550, 75):
            jp_gen.copy_to(st488, g); sj.refresh_base()
            seq = list(seq_base)
            for k in range(488, lj_k):
                if k < 488 + wait_f:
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
                # Check flying off carpet with negative speed!
                if sj.fvel < -135 and (sj.action & 0x00000800):
                    st_fly = jp_gen.copy(g); seq_r = list(seq)
                    min_d = 99999.0; mp = None; mf = -1
                    for rf in range(55):
                        q = GamePad(0, 0, 0); g.step_game(q); seq_r.append(q)
                        if sj.stars > 91:
                            k_star = 445 + len(seq_r)
                            if best is None or k_star < best[0]:
                                best = (k_star, "FREEFALL_K505", se_walk, lj_k, actual_yaw, first_land, blj_hits, round(min_fv,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_r])
                                print(f"  *** OMG!! DIRECT FREEFALL GRAB!! k_star={k_star} (+{k_star-313}f!!) se={se_walk} lj={lj_k} yaw={actual_yaw} land={first_land} blj={blj_hits} fv={min_fv:.1f} pos={best[8]} ***")
                            break
                        p = sj.pos
                        d2d = math.hypot(p[0]+5850, p[2]-4950)
                        if d2d < min_d: min_d = d2d; mp = p; mf = rf
                        if d2d < 150 and p[1] > -750 and (sj.action & 0x00000800):
                            st_gp = jp_gen.copy(g); seq_gp = list(seq_r)
                            for gf in range(56):
                                gq = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                                g.step_game(gq); seq_gp.append(gq)
                                if sj.stars > 91:
                                    k_star = 445 + len(seq_gp)
                                    if best is None or k_star < best[0]:
                                        best = (k_star, "GP_K505", se_walk, lj_k, actual_yaw, first_land, blj_hits, round(d2d,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_gp])
                                        print(f"  *** OMG!! EARLY GP GRAB!! k_star={k_star} (+{k_star-313}f!!) se={se_walk} lj={lj_k} yaw={actual_yaw} land={first_land} blj={blj_hits} fv={min_fv:.1f} d2d={d2d:.1f} pos={best[8]} ***")
                                    break
                                if sj.pos[1] < -1180: break
                            jp_gen.copy_to(st_gp, g); sj.refresh_base()
                        if p[0] < -7200 or p[2] > 6600 or p[1] < -1300: break
                    if min_d < 700:
                        print(f"    fly: se={se_walk} lj={lj_k} yaw={actual_yaw} land={first_land} blj={blj_hits} fv={min_fv:.1f} min_d={min_d:.0f} rf={mf} mp={tuple(round(v,1) for v in mp)}")
                    jp_gen.copy_to(st_fly, g); sj.refresh_base()
                    break
                if sj.pos[1] < 1300 or sj.pos[0] < -2500: break
            if blj_hits >= 5 and min_fv < -100:
                print(f"  BLJ! se={se_walk} lj={lj_k} yaw={actual_yaw} land={first_land} hits={blj_hits} min_fv={min_fv:.1f}")

if best:
    print("\n*** K505 EARLY BLJ WINNER ***:", best[:9])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_k505_win.json", "w") as fp:
        json.dump({"k_star": best[0], "mode": best[1], "meta": list(best[2:9]), "pads": best[9]}, fp)
