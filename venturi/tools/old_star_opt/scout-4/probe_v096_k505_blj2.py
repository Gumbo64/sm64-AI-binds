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
st470 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# First, check how Mario walks to (-1030, 1690, -240) and long-jumps facing aim_yaw (+25115 = SE) to land on s118 at k=505..512!
best = None
for lj_k in range(482, 504, 2):
    for start_z in (-260, -210, -160):
        for aim_yaw in (24800, 25000, 25120, 25260):
            jp_gen.copy_to(st470, g); sj.refresh_base()
            seq = []
            for k in range(470, lj_k):
                p = sj.pos
                if k < lj_k - 9:
                    # Walk to (-1015, start_z)
                    ang = int(round(math.atan2(-1015.0 - p[0], start_z - p[2]) * 32768.0 / math.pi))
                    sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
                    pad = GamePad(0, sx, sy)
                elif k < lj_k - 1:
                    # Run in aim_yaw to build fv > 15!
                    sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
                    pad = GamePad(0, sx, sy)
                else:
                    # Frame lj_k - 1: press Z (ACT_CROUCH_SLIDE) while moving in aim_yaw!
                    sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
                    pad = GamePad(0x2000, sx, sy)
                g.step_game(pad); seq.append(pad)
            # Frame lj_k: press Z+A!
            sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
            pad = GamePad(0xA000, sx, sy); g.step_game(pad); seq.append(pad)
            if sj.action != 0x03000888:
                continue
            # Hold backward (aim_yaw + 32768) in air until landing on s118, then BLJ!
            blj_hits = 0
            landed_k = None
            max_neg_fv = 0.0
            for f in range(45):
                k_now = lj_k + 1 + f
                sx, sy = stick_for_yaw(aim_yaw + 32768, sj.lakitu_yaw)
                if sj.action == 0x00000479:
                    if landed_k is None: landed_k = k_now
                    blj_hits += 1
                    btn = 0xA000
                elif sj.action == 0x03000888:
                    btn = 0x2000
                else:
                    btn = 0
                pad = GamePad(btn, sx, sy); g.step_game(pad); seq.append(pad)
                if sj.fvel < max_neg_fv: max_neg_fv = sj.fvel
                # If Mario already left the carpet with fv < -140, trace straight flight + GP!
                if sj.fvel < -140 and (sj.action & 0x00000800):
                    # Test both continuing (freefall!) and GP when near (-5850, 4950)
                    st_fly = jp_gen.copy(g)
                    seq_r = list(seq)
                    min_d = 99999.0; mp = None
                    for rf in range(55):
                        q = GamePad(0, 0, 0); g.step_game(q); seq_r.append(q)
                        if sj.stars > 91:
                            k_star = 470 + len(seq_r)
                            if best is None or k_star < best[0]:
                                best = (k_star, "FREEFALL_K505", lj_k, start_z, aim_yaw, blj_hits, round(max_neg_fv,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_r])
                                print(f"  *** OMG!! K505 FREEFALL GRAB!! k_star={k_star} (+{k_star-313}f!!) lj={lj_k} sz={start_z} yaw={aim_yaw} blj={blj_hits} fv={max_neg_fv:.1f} pos={best[7]} ***")
                            break
                        p = sj.pos
                        d2d = math.hypot(p[0]+5850, p[2]-4950)
                        if d2d < min_d: min_d = d2d; mp = p
                        if d2d < 150 and p[1] > -750 and (sj.action & 0x00000800):
                            st_gp = jp_gen.copy(g); seq_gp = list(seq_r)
                            for gf in range(55):
                                gq = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                                g.step_game(gq); seq_gp.append(gq)
                                if sj.stars > 91:
                                    k_star = 470 + len(seq_gp)
                                    if best is None or k_star < best[0]:
                                        best = (k_star, "GP_K505", lj_k, start_z, aim_yaw, blj_hits, round(d2d,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_gp])
                                        print(f"  *** OMG!! K505 GP GRAB!! k_star={k_star} (+{k_star-313}f!!) lj={lj_k} sz={start_z} yaw={aim_yaw} blj={blj_hits} d2d={d2d:.1f} pos={best[7]} ***")
                                    break
                                if sj.pos[1] < -1180: break
                            jp_gen.copy_to(st_gp, g); sj.refresh_base()
                        if p[0] < -7000 or p[2] > 6500 or p[1] < -1300: break
                    if min_d < 600:
                        print(f"    near fly: lj={lj_k} sz={start_z} yaw={aim_yaw} blj={blj_hits} fv={max_neg_fv:.1f} min_d={min_d:.0f} mp={tuple(round(v,1) for v in mp)}")
                    jp_gen.copy_to(st_fly, g); sj.refresh_base()
                if sj.pos[1] < 1300 or sj.pos[0] < -2200: break
            if blj_hits >= 2 and max_neg_fv < -40:
                print(f"  BLJ! lj={lj_k} sz={start_z} yaw={aim_yaw} land_k={landed_k} hits={blj_hits} max_fv={max_neg_fv:.1f} pos={tuple(round(v,1) for v in sj.pos)}")

if best:
    print("\n*** K505 EARLY BLJ WINNER ***:", best[:8])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_k505_win.json", "w") as fp:
        json.dump({"k_star": best[0], "mode": best[1], "meta": list(best[2:8]), "pads": best[8]}, fp)
