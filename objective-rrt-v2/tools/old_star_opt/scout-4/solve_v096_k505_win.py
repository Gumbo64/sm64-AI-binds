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

# Drop onto s118's SE corner using GP at k=460..466, wait to recover from GP land, then turn smoothly to EXACT aim_yaw (~+25200)!
# Notice: at k=445 Mario is at (-991, 1690, -456) yaw=+20480.
# Walk directly to (-1032, -250), step off (-16384), GP onto s118!
# Wait: during GP land at k=488, Mario recovers to ACT_IDLE at k=494 (where pressing aim_yaw SNAPS yaw to +25200 in 1 frame!!).
# Even better: drop 10 frames earlier (at k=456 instead of 466!) -> lands at k=478 -> ACT_IDLE at k=484 -> INSTANT SNAP to +25200 at k=484!!
seq_base = []
for k in range(445, 486):
    p = sj.pos
    if k < 458:
        ang = int(round(math.atan2(-1032.0 - p[0], -250.0 - p[2]) * 32768.0 / math.pi))
        sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
        pad = GamePad(0, sx, sy)
    elif k < 462:
        sx, sy = stick_for_yaw(-16384, sj.lakitu_yaw, 90)
        pad = GamePad(0, sx, sy)
    elif k == 462:
        pad = GamePad(0x2000, 0, 0)
    else:
        pad = GamePad(0, 0, 0)
    g.step_game(pad); seq_base.append(pad)
    if k in (461, 474, 480, 485):
        fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
        print(f"  k={k+1}: pos={tuple(round(v,1) for v in sj.pos)} fh={fh:.1f} fv={sj.fvel:.1f} yaw={sj.yaw} act={sj.action:#010x}")
st486 = jp_gen.copy(g)

# Now wait until ACT_IDLE (so 1-frame snap works!), then run aim_yaw for run_n frames (4..12) to SE edge, Z (1f), Z+A -> LJ at EXACT aim_yaw!
best = None
for wait_f in range(0, 14, 2):
    for run_n in (4, 6, 8, 10):
        lj_k = 486 + wait_f + run_n + 1
        if lj_k > 506: continue
        for aim_yaw in range(24850, 25550, 70):
            jp_gen.copy_to(st486, g); sj.refresh_base()
            seq = list(seq_base)
            for k in range(486, lj_k):
                if k < 486 + wait_f:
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
            if not (24000 <= actual_yaw <= 26500): continue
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
                # Check flying off carpet with fv < -130!
                if sj.fvel < -130 and (sj.action & 0x00000800):
                    st_fly = jp_gen.copy(g); seq_r = list(seq)
                    min_d = 99999.0; mp = None; mf = -1
                    for rf in range(55):
                        q = GamePad(0, 0, 0); g.step_game(q); seq_r.append(q)
                        if sj.stars > 91:
                            k_star = 445 + len(seq_r)
                            if best is None or k_star < best[0]:
                                best = (k_star, "FREEFALL_K505", wait_f, run_n, lj_k, actual_yaw, first_land, blj_hits, round(min_fv,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_r])
                                print(f"  *** OMG!! DIRECT FREEFALL GRAB!! k_star={k_star} (+{k_star-313}f!!) w={wait_f} r={run_n} lj={lj_k} yaw={actual_yaw} land={first_land} blj={blj_hits} fv={min_fv:.1f} pos={best[9]} ***")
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
                                        best = (k_star, "GP_K505", wait_f, run_n, lj_k, actual_yaw, first_land, blj_hits, round(d2d,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_gp])
                                        print(f"  *** OMG!! EARLY GP GRAB!! k_star={k_star} (+{k_star-313}f!!) w={wait_f} r={run_n} lj={lj_k} yaw={actual_yaw} land={first_land} blj={blj_hits} fv={min_fv:.1f} d2d={d2d:.1f} pos={best[9]} ***")
                                    break
                                if sj.pos[1] < -1180: break
                            jp_gen.copy_to(st_gp, g); sj.refresh_base()
                        if p[0] < -7200 or p[2] > 6600 or p[1] < -1300: break
                    if min_d < 800:
                        print(f"    fly: w={wait_f} r={run_n} lj={lj_k} yaw={actual_yaw} land={first_land} blj={blj_hits} fv={min_fv:.1f} min_d={min_d:.0f} rf={mf} mp={tuple(round(v,1) for v in mp)}")
                    jp_gen.copy_to(st_fly, g); sj.refresh_base()
                    break
                if sj.pos[1] < 1300 or sj.pos[0] < -2500: break
            if blj_hits >= 5 and min_fv < -100:
                print(f"  BLJ! w={wait_f} r={run_n} lj={lj_k} yaw={actual_yaw} land={first_land} hits={blj_hits} min_fv={min_fv:.1f}")

if best:
    print("\n*** K505 EARLY BLJ WINNER ***:", best[:10])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_k505_win.json", "w") as fp:
        json.dump({"k_star": best[0], "mode": best[1], "meta": list(best[2:10]), "pads": best[10]}, fp)
